"""Requisito A: aislamiento entre negocios.

- Cada registro lleva business_id; repositorios y servicios siempre filtran
  por él (no sólo validación de interfaz).
- UNIQUE(business_id, sku): el mismo SKU puede existir en dos negocios.
- FKs compuestas impiden referencias cruzadas a nivel de base de datos.
"""

import sqlite3

import pytest

from app.core.scales import to_minor_units
from app.core.services.business_service import BusinessService
from app.core.services.capability_service import CapabilityService
from app.core.services.product_service import ProductService
from app.core.services.sale_service import SaleService


@pytest.fixture
def both_businesses(uow):
    svc = BusinessService(uow)
    a = svc.create_business("A S.A.S.", "A")
    b = svc.create_business("B S.A.S.", "B")
    CapabilityService(uow, a.id).enable("inventory")
    # B sin inventory activa a propósito
    ProductService(uow, a.id).create(name="Coca A", sku="X-1", price_minor=to_minor_units(100), stock=5, record_initial_stock=True)
    ProductService(uow, b.id).create(name="Coca B", sku="X-1", price_minor=to_minor_units(200), stock=50, record_initial_stock=True)
    return a.id, b.id


def test_same_sku_allowed_per_business_but_distinct_rows(uow, both_businesses):
    a, b = both_businesses
    va = uow.product.get_variant_by_sku(a, "X-1")
    vb = uow.product.get_variant_by_sku(b, "X-1")
    assert va is not None and vb is not None
    assert va.id != vb.id
    assert va.default_price == to_minor_units(100)
    assert vb.default_price == to_minor_units(200)


def test_repo_never_sees_other_business_records(uow, both_businesses):
    a, b = both_businesses
    names_a = {p.name for p in uow.product.list_products(a)}
    names_b = {p.name for p in uow.product.list_products(b)}
    assert names_a == {"Coca A"}
    assert names_b == {"Coca B"}
    # get por id cruzado devuelve None
    vb = uow.product.get_variant_by_sku(b, "X-1")
    assert uow.product.get_variant(a, vb.id) is None


def test_service_scoped_to_its_business(uow, both_businesses):
    a, b = both_businesses
    ps_a = ProductService(uow, a)
    ps_b = ProductService(uow, b)
    assert ps_a.get_variant("X-1").default_price == to_minor_units(100)
    assert ps_b.get_variant("X-1").default_price == to_minor_units(200)
    assert [p.name for p in ps_a.get_all()] == ["Coca A"]
    with pytest.raises(ValueError):
        ps_a.get("999999")  # id inexistente en A


def test_sales_are_isolated_per_business(uow, both_businesses):
    a, b = both_businesses
    SaleService(uow, a).create_sale([{"sku": "X-1", "quantity": 2}])
    SaleService(uow, b).create_sale([{"sku": "X-1", "quantity": 10}], force=True)

    assert uow.sale.count_sales(a) == 1
    assert uow.sale.count_sales(b) == 1
    sale_a = uow.sale.list_sales(a)[0]
    sale_b = uow.sale.list_sales(b)[0]
    assert uow.sale.get_sale(b, sale_a.id) is None  # la venta de A no es visible en B
    assert uow.sale.get_sale(a, sale_b.id) is None
    # totales por negocio usando sus propios precios
    assert sale_a.total == 2 * to_minor_units(100)
    assert sale_b.total == 10 * to_minor_units(200)
    # stock independiente: A (inventory activa) descuenta; B (inventory off) no toca stock
    assert uow.product.get_variant_by_sku(a, "X-1").stock == 3
    assert uow.product.get_variant_by_sku(b, "X-1").stock == 50


def test_cross_business_fk_blocked_at_database_level(uow, both_businesses):
    """Ni siquiera SQL directo puede colar una referencia cruzada."""
    a, b = both_businesses
    vb = uow.product.get_variant_by_sku(b, "X-1")
    from datetime import datetime, timezone
    from app.core.models import Sale
    with uow.transaction():
        sale = uow.sale.add_sale(Sale(business_id=a, date=datetime.now(timezone.utc),
                                       total=0, currency="COP"))
        with pytest.raises(sqlite3.IntegrityError):
            uow.conn.execute(
                "INSERT INTO sale_item (business_id, sale_id, variant_id, sku_snapshot,"
                " description_snapshot, entered_quantity, conversion_factor_snapshot,"
                " stock_quantity, unit_price) VALUES (?, ?, ?, 's', 'd', 1, 1, 1, 1)",
                (a, sale.id, vb.id))


def test_capabilities_are_per_business(uow, both_businesses):
    a, b = both_businesses
    assert CapabilityService(uow, a).is_enabled("inventory") is True
    assert CapabilityService(uow, b).is_enabled("inventory") is False
    # desactivar en A no afecta a B
    CapabilityService(uow, a).disable("inventory", reason="prueba")
    assert CapabilityService(uow, a).is_enabled("inventory") is False
    caps_b = CapabilityService(uow, b).list_capabilities()
    assert all(c.business_id == b for c in caps_b)
