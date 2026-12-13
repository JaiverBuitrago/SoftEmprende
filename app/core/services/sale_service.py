"""Servicio de ventas — contrato ÚNICO y estable (Tarea 1.4).

preview_sale(items) y create_sale(items, ...) devuelven EXACTAMENTE las mismas
claves: {"sale", "warnings", "total"}.

- "sale" siempre está presente como clave: None en preview y cuando la venta
  se rechaza; objeto Sale cuando se crea.
- Productos inexistentes: SIEMPRE generan warning explícito
  ("Producto <sku> no existe"), se excluyen del total y nunca se ignoran en
  silencio. Mismo comportamiento en preview y en create (resolución coherente,
  corrige E4/E5 de baseline).
- La venta es ATÓMICA (UnitOfWork, BEGIN IMMEDIATE): venta + detalles + stock
  confirman o revierten juntos.
- Idempotencia: create_sale(idempotency_key=...) reintentado no duplica la
  venta ni los movimientos.
- Inventario: si la capacidad 'inventory' del negocio está desactivada, la
  venta NO valida ni descuenta stock (requisito B). Si está activa y el
  producto es 'tracked', sin force no se permite sobreventa; force=True es la
  política explícita que permite stock negativo.
- total: entero en unidades mínimas (MONEY_SCALE).
"""

import sqlite3
from datetime import datetime, timezone

from app.core.models import Sale, SaleItem
from app.core.scales import to_base_quantity
from app.core.services.capability_service import INVENTORY, CapabilityService

SALE_CONTRACT_KEYS = {"sale", "warnings", "total"}


class InsufficientStockError(RuntimeError):
    """Se lanza dentro de la transacción para forzar ROLLBACK completo si la
    barrera condicional de stock falla tras haber empezado a escribir."""


class SaleService:
    def __init__(self, uow, business_id: int):
        self.uow = uow
        self.business_id = business_id
        self.sale_repo = uow.sale
        self.product_repo = uow.product
        self.capabilities = CapabilityService(uow, business_id)

    # ------------------------------------------------------------------
    def _resolve_items(self, items: list) -> tuple[list, list]:
        """Resuelve SKUs a variantes del negocio. Devuelve (resueltos, warnings)."""
        resolved, warnings = [], []
        for it in items:
            sku = str(it["sku"])
            qty = int(it["quantity"])
            variant = self.product_repo.get_variant_by_sku(self.business_id, sku)
            product = (self.product_repo.get_product(self.business_id, variant.product_id)
                       if variant else None)
            if variant is None or product is None or not product.is_active:
                warnings.append(f"Producto {sku} no existe")
                continue
            if qty <= 0:
                warnings.append(f"Cantidad inválida para {sku}")
                continue
            resolved.append((variant, product, qty))
        return resolved, warnings

    def _inventory_active(self) -> bool:
        return self.capabilities.is_enabled(INVENTORY)

    def _stock_warnings(self, resolved: list) -> list:
        """Warnings de stock insuficiente (sólo si inventory activa y tracked)."""
        warnings = []
        if not self._inventory_active():
            return warnings
        for variant, product, qty in resolved:
            if product.inventory_policy == "tracked" and variant.stock < qty:
                warnings.append(
                    f"Stock insuficiente para {product.name} (hay {variant.stock})")
        return warnings

    # ------------------------------------------------------------------
    def preview_sale(self, items: list) -> dict:
        """Valida SIN guardar. Contrato: {"sale": None, "warnings": [...], "total": int}."""
        resolved, warnings = self._resolve_items(items)
        warnings += self._stock_warnings(resolved)
        total = sum(v.default_price * qty for v, _p, qty in resolved)
        return {"sale": None, "warnings": warnings, "total": total}

    # ------------------------------------------------------------------
    def create_sale(self, items: list, force: bool = False,
                    idempotency_key: str | None = None) -> dict:
        """Crea la venta atómicamente. Contrato: {"sale", "warnings", "total"}.

        - Reintento con el mismo idempotency_key devuelve la venta existente
          (no duplica movimientos).
        - Si hay warnings y force=False, no se vende: sale=None.
        - Si ningún ítem resuelve, no se crea venta vacía: sale=None.
        """
        warnings: list = []
        try:
            with self.uow.transaction():
                # Idempotencia: reintento dentro de la transacción (BEGIN IMMEDIATE
                # serializa escritores, así que la lectura es consistente).
                if idempotency_key is not None:
                    existing = self.sale_repo.find_by_idempotency_key(self.business_id, idempotency_key)
                    if existing is not None:
                        return {"sale": existing, "warnings": [], "total": existing.total}

                resolved, warnings = self._resolve_items(items)
                warnings += self._stock_warnings(resolved)

                if warnings and not force:
                    return {"sale": None, "warnings": warnings, "total": 0}
                if not resolved:
                    return {"sale": None, "warnings": warnings or ["Sin ítems válidos"], "total": 0}

                # Comprobación de negocio activo DENTRO de la misma transacción
                # (BEGIN IMMEDIATE) para evitar carrera entre desactivación y venta.
                business = self.uow.business.get(self.business_id)
                if business is None:
                    raise ValueError(f"Negocio {self.business_id} no existe")
                if not business.is_active:
                    raise ValueError("Negocio inactivo: no se permiten ventas")

                sale = Sale(business_id=self.business_id, date=datetime.now(timezone.utc),
                            total=0, currency=business.base_currency,
                            idempotency_key=idempotency_key)
                try:
                    sale = self.sale_repo.add_sale(sale)
                except sqlite3.IntegrityError:
                    # Colisión de idempotency_key (defensivo): devolver la existente
                    if idempotency_key is not None:
                        existing = self.sale_repo.find_by_idempotency_key(self.business_id, idempotency_key)
                        if existing is not None:
                            return {"sale": existing, "warnings": [], "total": existing.total}
                    raise

                total = 0
                inventory_on = self._inventory_active()
                for variant, product, qty in resolved:
                    stock_quantity = to_base_quantity(qty, factor_to_base=1)
                    if inventory_on and product.inventory_policy == "tracked":
                        # Dentro de BEGIN IMMEDIATE no hay otro escritor: el pre-cheque
                        # de _stock_warnings es válido. El UPDATE condicional es la
                        # segunda barrera anti-sobreventa; si falla, la excepción
                        # revierte la transacción completa (venta incluida).
                        if force:
                            self.product_repo.decrement_stock(self.business_id, variant.id, stock_quantity)
                        elif not self.product_repo.decrement_stock_if_available(
                                self.business_id, variant.id, stock_quantity):
                            raise InsufficientStockError(
                                f"Stock insuficiente para {product.name} (hay {variant.stock})")
                        variant.stock -= stock_quantity

                    subtotal = variant.default_price * qty
                    total += subtotal
                    self.sale_repo.add_item(SaleItem(
                        business_id=self.business_id, sale_id=sale.id, variant_id=variant.id,
                        sku_snapshot=variant.sku, description_snapshot=product.name,
                        entered_quantity=qty, entered_uom_id=None,
                        conversion_factor_snapshot=1, stock_quantity=stock_quantity,
                        unit_price=variant.default_price,
                    ))

                sale.total = total
                self.sale_repo.update_total(self.business_id, sale.id, total)
                return {"sale": sale, "warnings": warnings, "total": total}
        except InsufficientStockError as exc:
            # Rollback completo ya ejecutado por el UoW; contrato estable.
            return {"sale": None, "warnings": warnings + [str(exc)], "total": 0}
