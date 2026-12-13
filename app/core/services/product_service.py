"""Servicio de productos. Todo producto simple crea su variante predeterminada
(Decisión 4): el SKU, precio y stock viven en la variante; las ventas siempre
referencian la variante.

Precios y stock son ENTEROS (unidades mínimas / unidad base, ver scales.py).
El stock es saldo interim de la variante en Fase 1 (Fase 3 lo migra al libro
de movimientos sin pérdida).
"""

import sqlite3
from app.core.models import Product, ProductVariant
from app.core.services.capability_service import CapabilityService


def _validate_product_fields(name: str | None, price_minor: int | None,
                             stock: int | None, inventory_policy: str | None,
                             current_name: str, current_price: int,
                             current_stock: int, current_policy: str) -> tuple[str, int, int, str]:
    """Valida el estado final del producto combinando valores existentes con
    campos recibidos. Devuelve (nombre, precio, stock, política) ya
    normalizados. Lanza ValueError si el estado final es inválido.

    Las actualizaciones parciales son legítimas: si un campo es None se conserva
    el valor actual. Si el estado final resultante es inválido, se rechaza TODO
    sin modificaciones parciales en la base de datos.
    """
    final_name = (name.strip() if name is not None else current_name)
    if not final_name:
        raise ValueError("El nombre no puede estar vacío")

    final_price = int(price_minor) if price_minor is not None else current_price
    if final_price < 0:
        raise ValueError("El precio no puede ser negativo")

    final_stock = int(stock) if stock is not None else current_stock
    if final_stock < 0:
        raise ValueError("El stock no puede ser negativo")

    final_policy = inventory_policy if inventory_policy is not None else current_policy
    if final_policy not in ("tracked", "untracked"):
        raise ValueError("Política de inventario inválida: use 'tracked' o 'untracked'")

    return final_name, final_price, final_stock, final_policy


class ProductService:
    def __init__(self, uow, business_id: int):
        self.uow = uow
        self.business_id = business_id
        self.repo = uow.product
        self.capabilities = CapabilityService(uow, business_id)

    def create(self, name: str, sku: str, price_minor: int, stock: int = 0,
               category_id: int | None = None, kind: str = "good",
               inventory_policy: str = "tracked", **kwargs) -> Product:
        """Crea producto + variante predeterminada en una transacción.

        Manejo de concurrencia: confía en el constraint UNIQUE(business_id, sku)
        de la BD. Si hay colisión, captura IntegrityError y lanza ValueError limpio.
        Esto evita race conditions TOCTOU entre procesos.
        """
        if not sku or not sku.strip():
            raise ValueError("El SKU no puede estar vacío")
        if category_id is not None and not self.uow.category.get_by_id(self.business_id, category_id):
            raise ValueError("La categoría no existe en este negocio")
        final_name, final_price, final_stock, final_policy = _validate_product_fields(
            name, price_minor, stock, inventory_policy,
            current_name="", current_price=0, current_stock=0, current_policy="tracked"
        )
        with self.uow.transaction():
            product = self.repo.add_product(Product(
                business_id=self.business_id, name=final_name, kind=kind,
                category_id=category_id, inventory_policy=final_policy,
                stock_uom_id=self._default_uom_id(),
            ))
            try:
                variant = self.repo.add_variant(ProductVariant(
                    business_id=self.business_id, product_id=product.id, sku=sku.strip(),
                    default_price=final_price, stock=final_stock, is_default=True,
                ))
            except sqlite3.IntegrityError as e:
                if "UNIQUE constraint failed: product_variant.business_id, product_variant.sku" in str(e):
                    raise ValueError(f"Ya existe un producto con SKU {sku}")
                raise
            
            # Registrar stock inicial en stock_ledger si inventory está activa y el producto es tracked
            # NOTA: El parámetro record_initial_stock permite controlar si se registra el stock inicial
            # en el stock_ledger. Por defecto es False para evitar duplicación en tests.
            record_initial_stock = kwargs.pop('record_initial_stock', False)
            if final_stock > 0 and self.capabilities.is_enabled("inventory") and final_policy == "tracked" and record_initial_stock:
                # Asegurar ubicación por defecto
                default_location = self.uow.inventory_location.get_default_location(self.business_id)
                if not default_location:
                    from app.core.services.inventory_location_service import InventoryLocationService
                    location_service = InventoryLocationService(self.uow, self.business_id)
                    default_location = location_service.get_default()
                
                # Registrar entrada inicial en stock_ledger
                from app.core.models import StockLedgerEntry
                from datetime import datetime, timezone
                self.uow.stock_ledger.add_entry(StockLedgerEntry(
                    business_id=self.business_id,
                    date=datetime.now(timezone.utc).isoformat(),
                    type="in",
                    variant_id=variant.id,
                    location_id=default_location.id,
                    quantity=final_stock,
                    reference="stock inicial",
                    user_id=None,
                ))
                # Ajustar saldo
                self.uow.stock_ledger.adjust_balance(
                    self.business_id, variant.id, default_location.id,
                    delta_available=final_stock)
        return product

    def _default_uom_id(self) -> int:
        row = self.uow.conn.execute("SELECT id FROM uom WHERE code = 'unit'").fetchone()
        return row["id"]

    # ------------------------------ VARIANT MANAGEMENT ------------------------------
    def add_variant(self, product_id: int, sku: str, price_minor: int, stock: int = 0) -> ProductVariant:
        """Agrega una variante adicional a un producto existente.

        La nueva variante NO es predeterminada (is_default=0).
        Valida SKU único por negocio y que el producto exista.
        """
        if not sku or not sku.strip():
            raise ValueError("El SKU no puede estar vacío")
        if self.repo.get_variant_by_sku(self.business_id, sku.strip()):
            raise ValueError(f"Ya existe un producto con SKU {sku}")

        product = self.repo.get_product(self.business_id, product_id)
        if product is None:
            raise ValueError("Product not found")

        final_price, final_stock = int(price_minor), int(stock)
        if final_price < 0:
            raise ValueError("El precio no puede ser negativo")
        if final_stock < 0:
            raise ValueError("El stock no puede ser negativo")

        with self.uow.transaction():
            try:
                variant = self.repo.add_variant(ProductVariant(
                    business_id=self.business_id, product_id=product_id, sku=sku.strip(),
                    default_price=final_price, stock=final_stock, is_default=False,
                ))
            except sqlite3.IntegrityError as e:
                if "UNIQUE constraint failed: product_variant.business_id, product_variant.sku" in str(e):
                    raise ValueError(f"Ya existe un producto con SKU {sku}")
                raise
        return variant

    def set_default_variant(self, product_id: int, variant_id: int) -> ProductVariant:
        """Establece una variante como predeterminada (is_default=1).

        Solo una variante por producto puede ser predeterminada.
        La variante debe existir, estar activa y pertenecer al producto.
        """
        with self.uow.transaction():
            # Verificar producto existe
            product = self.repo.get_product(self.business_id, product_id)
            if product is None:
                raise ValueError("Product not found")

            # Verificar variante existe y pertenece al producto
            variant = self.repo.get_variant(self.business_id, variant_id)
            if variant is None or variant.product_id != product_id:
                raise ValueError("La variante no pertenece a este producto")
            if not variant.is_active:
                raise ValueError("No se puede establecer como predeterminada una variante inactiva")

            # Desactivar default actual
            current_default = self.repo.get_default_variant(self.business_id, product_id)
            if current_default and current_default.id != variant_id:
                current_default.is_default = False
                self.repo.update_variant(current_default)

            # Activar nueva default
            variant.is_default = True
            self.repo.update_variant(variant)

        return variant

    def deactivate_variant(self, variant_id: int):
        """Desactiva una variante (borrado lógico reversible)."""
        variant = self.repo.get_variant(self.business_id, variant_id)
        if variant is None:
            raise ValueError("Variant not found")
        self.repo.set_variant_active(self.business_id, variant_id, False)

    def activate_variant(self, variant_id: int):
        """Reactivar una variante desactivada."""
        variant = self.repo.get_variant(self.business_id, variant_id)
        if variant is None:
            raise ValueError("Variant not found")
        self.repo.set_variant_active(self.business_id, variant_id, True)

    # ------------------------------ READ ------------------------------
    def get_all(self) -> list[Product]:
        return self.repo.list_products(self.business_id)

    def get(self, value: str) -> Product:
        """Busca por id numérico o por SKU de su variante predeterminada."""
        if str(value).isdigit():
            product = self.repo.get_product(self.business_id, int(value))
            if product:
                return product
        variant = self.repo.get_variant_by_sku(self.business_id, str(value))
        if variant:
            return self.repo.get_product(self.business_id, variant.product_id)
        raise ValueError("Product not found")

    def get_variant(self, sku: str) -> ProductVariant:
        variant = self.repo.get_variant_by_sku(self.business_id, str(sku))
        if variant is None:
            raise ValueError(f"No existe variante con SKU {sku}")
        return variant

    def get_by_category(self, category_id: int) -> list[Product]:
        return self.repo.list_by_category(self.business_id, category_id)

    # ------------------------------ UPDATE ------------------------------
    def update(self, product_id: int, name: str | None = None, price_minor: int | None = None,
               stock: int | None = None, category_id: int | None = None,
               inventory_policy: str | None = None) -> Product:
        """Actualiza producto validando el ESTADO FINAL resultante.

        Combina los valores existentes con los campos recibidos (actualizaciones
        parciales legítimas). Si el estado final es inválido, rechaza TODO sin
        modificaciones parciales en la base de datos.
        """
        with self.uow.transaction():
            product = self.repo.get_product(self.business_id, product_id)
            if product is None:
                raise ValueError("Product not found")

            # Obtener variante predeterminada para conocer valores actuales
            variant = self.repo.get_default_variant(self.business_id, product_id)
            current_price = variant.default_price if variant else 0
            current_stock = variant.stock if variant else 0

            # Validar categoría antes de combinar (si se recibe nueva categoría)
            if category_id is not None:
                if not self.uow.category.get_by_id(self.business_id, category_id):
                    raise ValueError("La categoría no existe en este negocio")

            # Validar estado final combinando valores existentes con recibidos
            final_name, final_price, final_stock, final_policy = _validate_product_fields(
                name, price_minor, stock, inventory_policy,
                current_name=product.name,
                current_price=current_price,
                current_stock=current_stock,
                current_policy=product.inventory_policy,
            )

            # Aplicar cambios solo si todo es válido (sin modificaciones parciales)
            product.name = final_name
            product.inventory_policy = final_policy
            if category_id is not None:
                product.category_id = category_id
            self.repo.update_product(product)

            if variant is not None:
                old_stock = variant.stock
                variant.default_price = final_price
                variant.stock = final_stock
                self.repo.update_variant(variant)
                
                # Actualizar stock_ledger si el stock cambió y inventory está activa
                if final_stock != old_stock and self.capabilities.is_enabled("inventory"):
                    # Asegurar ubicación por defecto
                    default_location = self.uow.inventory_location.get_default_location(self.business_id)
                    if not default_location:
                        from app.core.services.inventory_location_service import InventoryLocationService
                        location_service = InventoryLocationService(self.uow, self.business_id)
                        default_location = location_service.get_default()
                    
                    delta = final_stock - old_stock
                    if delta != 0:
                        from app.core.models import StockLedgerEntry
                        from datetime import datetime, timezone
                        ref = f"ajuste stock: {old_stock} -> {final_stock}"
                        self.uow.stock_ledger.add_entry(StockLedgerEntry(
                            business_id=self.business_id,
                            date=datetime.now(timezone.utc).isoformat(),
                            type="in" if delta > 0 else "out",
                            variant_id=variant.id,
                            location_id=default_location.id,
                            quantity=final_stock - old_stock,  # positivo para entrada, negativo para salida
                            reference=f"ajuste stock: {old_stock} -> {final_stock}",
                            user_id=None,
                        ))
                        # Usar force=True para permitir ajuste aunque no haya stock previo en ledger
                        self.uow.stock_ledger.adjust_balance(
                            self.business_id, variant.id, default_location.id,
                            delta_available=final_stock - old_stock, force=True)

        return product

    def assign_category(self, product_id: int, category_id: int):
        self.repo.update_product_category(self.business_id, product_id, category_id)

    def remove_category(self, product_id: int):
        self.repo.update_product_category(self.business_id, product_id, None)

    # ------------------------------ DELETE (lógico) ------------------------------
    def deactivate(self, product_id: int):
        """Borrado lógico reversible: is_active=0 conserva historial de ventas."""
        with self.uow.transaction():
            self.repo.set_product_active(self.business_id, product_id, False)
