"""Política de venta con inventario trazable (Fase 3, Sprint 3: P3-04).

Implementa la política de venta que usa el libro de movimientos (stock_ledger)
y saldos (stock_balance) en lugar del stock interim de la variante.

NOTA: Esta clase es un wrapper de conveniencia. La lógica real de venta
con inventario trazable está en SaleService.create_sale, que usa stock_ledger directamente.
Esta clase se mantiene por compatibilidad y se delega a SaleService.
"""

from app.core.models import Sale, SaleItem


class InventorySalePolicy:
    """Política de venta que usa inventario trazable (stock_ledger + stock_balance).

    NOTA: Esta clase es un wrapper de conveniencia. La lógica real de venta
    con inventario trazable está en SaleService.create_sale, que usa stock_ledger directamente.
    Esta clase se mantiene por compatibilidad y se delega a SaleService.
    """

    def __init__(self, uow, business_id: int):
        self.uow = uow
        self.business_id = business_id
        self._product_service = ProductService(uow, business_id)
        self._location_service = InventoryLocationService(uow, business_id)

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
            variant = self._product_service.get_variant(item["sku"])
            variant_id = variant.id
        else:
            raise ValueError("Item debe contener 'sku' o 'variant_id'")

        # Resolver ubicación
        if "location_id" in item:
            location_id = item["location_id"]
        elif "location_code" in item:
            location = self._location_service.get_by_code(item["location_code"])
            location_id = location.id
        else:
            # Usar ubicación por defecto
            default_loc = self._location_service.get_default()
            location_id = default_loc.id

        return variant_id, location_id

    @property
    def _product_service(self):
        """Lazy load para evitar importación circular."""
        if not hasattr(self, '_product_service_instance'):
            from app.core.services.product_service import ProductService
            self._product_service_instance = ProductService(self.uow, self.business_id)
        return self._product_service_instance

    @property
    def _location_service(self):
        """Lazy load para evitar importación circular."""
        if not hasattr(self, '_location_service_instance'):
            from app.core.services.inventory_location_service import InventoryLocationService
            self._location_service_instance = InventoryLocationService(self.uow, self.business_id)
        return self._location_service_instance

    def check_availability(self, items: list[dict]) -> dict:
        """Verifica disponibilidad para una lista de items.

        Retorna dict con información de disponibilidad por item.
        """
        from app.core.services.stock_ledger_service import StockLedgerService
        stock_service = StockLedgerService(self.uow, self.business_id)

        results = []
        for item in items:
            variant_id, location_id = self._resolve_location_and_variant(item)
            quantity = item.get("quantity", 0)
            available = stock_service.get_available(variant_id, location_id)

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

        Delega a SaleService que maneja la lógica completa con stock_ledger.
        """
        # Delegate to SaleService to avoid circular import
        from app.core.services.sale_service import SaleService

        sale_service = SaleService(self.uow, self.business_id)
        result = sale_service.create_sale(items, force=force, idempotency_key=idempotency_key)
        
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