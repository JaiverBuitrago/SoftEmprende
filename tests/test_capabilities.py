"""Tarea 1.6 + requisito B: registro de capacidades y desactivación reversible.

- Desactivar 'inventory' NO elimina datos ni historial.
- Reactivar recupera la configuración anterior (la fila nunca se borra).
- Operaciones restringidas con inventory off: la venta no valida ni descuenta
  stock (las ventas siguen funcionando, independientes de inventario/caja).
"""

import pytest

from app.core.scales import to_minor_units
from app.core.services.capability_service import INVENTORY, RESTRICTED_OPERATIONS, CapabilityService
from app.core.services.product_service import ProductService
from app.core.services.sale_service import SaleService


def test_inventory_capability_registered_by_default(uow, business_id):
    caps = CapabilityService(uow, business_id)
    definitions = caps.list_definitions()
    assert any(d.capability_id == INVENTORY for d in definitions)
    # sin registro explícito => desactivada (seguro por defecto)
    assert caps.is_enabled(INVENTORY) is False


def test_enable_disable_is_reversible_and_keeps_data(uow, stocked_product):
    caps = CapabilityService(uow, stocked_product)
    assert caps.is_enabled(INVENTORY)  # el fixture la activó

    caps.disable(INVENTORY, reason="pausa de inventario")
    row = caps.repo.get(stocked_product, INVENTORY)
    assert row is not None and row.enabled is False
    assert row.change_reason == "pausa de inventario"
    # los datos siguen ahí
    assert uow.product.get_variant_by_sku(stocked_product, "COCA-1L").stock == 5

    caps.enable(INVENTORY, reason="reanudación")
    row2 = caps.repo.get(stocked_product, INVENTORY)
    assert row2.enabled is True
    assert row2.change_reason == "reanudación"   # recupera el registro previo (misma fila)
    assert row2.business_id == row.business_id and row2.capability_id == INVENTORY


def test_disabled_inventory_blocks_stock_ops_but_sales_still_work(uow, stocked_product):
    caps = CapabilityService(uow, stocked_product)
    svc = SaleService(uow, stocked_product)

    # con inventory activa, vender 99 falla
    assert svc.create_sale([{"sku": "COCA-1L", "quantity": 99}])["sale"] is None

    caps.disable(INVENTORY, reason="sin control de stock")
    # venta de 99 unidades: se crea SIN warnings de stock y el stock NO se toca
    result = svc.create_sale([{"sku": "COCA-1L", "quantity": 99}])
    assert result["sale"] is not None
    assert result["warnings"] == []
    assert uow.product.get_variant_by_sku(stocked_product, "COCA-1L").stock == 5

    # reactivar: vuelve la validación de stock, los datos (venta incluida) intactos
    caps.enable(INVENTORY)
    assert svc.create_sale([{"sku": "COCA-1L", "quantity": 99}])["sale"] is None
    assert uow.sale.count_sales(stocked_product) == 1
    assert uow.sale.count_items(stocked_product) == 1


def test_disable_does_not_delete_history(uow, stocked_product):
    caps = CapabilityService(uow, stocked_product)
    svc = SaleService(uow, stocked_product)
    r = svc.create_sale([{"sku": "COCA-1L", "quantity": 2}])
    sale_id = r["sale"].id

    caps.disable(INVENTORY, reason="cierre temporal")
    caps.enable(INVENTORY, reason="reapertura")

    # venta e ítems siguen existiendo tras desactivar y reactivar
    assert uow.sale.get_sale(stocked_product, sale_id) is not None
    assert len(uow.sale.list_items(stocked_product, sale_id)) == 1
    assert uow.product.get_variant_by_sku(stocked_product, "COCA-1L").stock == 3


def test_unknown_capability_rejected(uow, business_id):
    caps = CapabilityService(uow, business_id)
    with pytest.raises(ValueError):
        caps.enable("no-existe")


def test_restricted_operations_documented():
    assert "descontar stock en ventas" in RESTRICTED_OPERATIONS[INVENTORY]
