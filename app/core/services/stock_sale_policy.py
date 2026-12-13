"""Política de venta con inventario trazable (Fase 3, Sprint 3: P3-04).

Implementa la política de venta que usa el libro de movimientos (stock_ledger)
y saldos (stock_balance) en lugar del stock interim de la variante.
"""

from app.core.models import Sale, SaleItem
from app.core.services.stock_ledger_service import StockLedgerService
from app.core.services.product_service import ProductService
from app.core.services.inventory_location_service import InventoryLocationService


class InventorySalePolicy:
    """Política de venta que usa inventario trazable (stock_ledger + stock_balance).

    Reemplaza la política anterior que usaba variant.stock (interim).
    """

    def __init__(self, uow, business_id: int):
        self.uow = uow
        self.business_id = business_id
        self.stock_service = StockLedgerService(uow, business_id)
        self.product_service = ProductService(uow, business_id)
        self.location_service = InventoryLocationService(uow, business_id)

    def _resolve_location_and_variant(self, item: dict) -> tuple[int, int]:
        """Resuelve variant_id y location_id a partir del item de venta.

        El item puede contener:
        - 'sku': para buscar la variante
        - 'variant_id': directo
        - 'location_id': directo o 'location_code'
        - Si no hay location, usa la ubicación por defecto
        """
        # Resolver variante
        if "variant_id" in item:
            variant_id = item["variant_id"]
        elif "sku" in item:
            variant = self.product_service.get_variant(item["sku"])
            variant_id = variant.id
        else:
            raise ValueError("Item debe contener 'sku' o 'variant_id'")

        # Resolver ubicación
        if "location_id" in item:
            location_id = item["location_id"]
        elif "location_code" in item:
            location = self.location_service.get_by_code(item["location_code"])
            location_id = location.id
        else:
            # Usar ubicación por defecto
            default_loc = self.location_service.get_default()
            location_id = default_loc.id

        return variant_id, location_id

    def check_availability(self, items: list[dict]) -> dict:
        """Verifica disponibilidad para una lista de items.

        Retorna dict con información de disponibilidad por item.
        """
        results = []
        for item in items:
            variant_id, location_id = self._resolve_location_and_variant(item)
            quantity = item.get("quantity", 0)
            available = self.stock_service.get_available(variant_id, location_id)

            results.append({
                "variant_id": variant_id,
                "location_id": location_id,
                "requested": quantity,
                "available": available,
                "sufficient": available >= quantity,
            })

        return {
            "all_sufficient": all(r["sufficient"] for r in results),
            "items": results,
        }

    def create_sale(self, items: list[dict], force: bool = False, idempotency_key: str | None = None) -> dict:
        """Crea una venta usando inventario trazable.

        - Valida disponibilidad (salvo force=True)
        - Registra salidas en stock_ledger
        - Crea Sale + SaleItem con snapshots
        - Todo en una transacción atómica
        """
        from app.core.services.sale_service import SaleService

        # Verificar disponibilidad
        availability = self.check_availability(items)
        if not availability["all_sufficient"] and not force:
            warnings = []
            for item in availability["items"]:
                if not item["sufficient"]:
                    warnings.append(
                        f"Stock insuficiente para variant_id={item['variant_id']} "
                        f"en location_id={item['location_id']} "
                        f"(disponible {item['available']}, solicitado {item['requested']})"
                    )
            return {"sale": None, "warnings": warnings, "total": 0}

        with self.uow.transaction():
            sale_service = SaleService(self.uow, self.business_id)

            # Construir items para SaleService (usando sku de variante)
            sale_items = []
            for item in items:
                variant_id, location_id = self._resolve_location_and_variant(item)
                quantity = item.get("quantity", 0)
                # Obtener variante para SKU y precio
                variant = self.product_service.repo.get_variant(self.business_id, variant_id)
                sale_items.append({
                    "sku": variant.sku,
                    "quantity": quantity,
                })

            # Crear venta (usa SaleService que registra en stock_ledger)
            result = sale_service.create_sale(sale_items, force=force, idempotency_key=idempotency_key)

            # Si la venta fue exitosa, registrar movimientos en stock_ledger
            if result["sale"]:
                sale = result["sale"]
                for i, item in enumerate(items):
                    variant_id, location_id = self._resolve_location_and_variant(item)
                    quantity = item.get("quantity", 0)

                    # Registrar salida en stock_ledger
                    self.stock_service.record_out(
                        variant_id=variant_id,
                        location_id=location_id,
                        quantity=item["quantity"],
                        reference=f"venta:{sale.id}",
                        user_id=None,
                    )

            return result

    def preview_sale(self, items: list[dict]) -> dict:
        """Vista previa de venta usando inventario trazable."""
        from app.core.services.sale_service import SaleService

        availability = self.check_availability(items)

        # Construir items para preview
        sale_items = []
        for item in items:
            variant_id, _ = self._resolve_location_and_variant(item)
            variant = self.product_service.repo.get_variant(self.business_id, variant_id)
            sale_items.append({
                "sku": variant.sku,
                "quantity": item.get("quantity", 0),
            })

        sale_service = SaleService(self.uow, self.business_id)
        preview = sale_service.preview_sale(sale_items)

        # Agregar info de disponibilidad
        preview["availability"] = availability

        return preview