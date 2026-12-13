"""Pruebas de validación de ProductService.update() — Fase 1.6.

Verifica INV-02 a INV-07:
- INV-02: update() rechaza precio negativo
- INV-03: update() rechaza stock negativo
- INV-04: update() rechaza nombre vacío
- INV-05: update() rechaza política de inventario inválida
- INV-06: update() preserva campos no recibidos (actualización parcial legítima)
- INV-07: update() falla atómicamente (sin modificaciones parciales en BD)
"""
import pytest

from app.core.migrations import migrate_db
from app.core.scales import to_minor_units
from app.core.services.business_service import BusinessService
from app.core.services.capability_service import CapabilityService
from app.core.services.product_service import ProductService
from app.core.unit_of_work import UnitOfWork


@pytest.fixture
def uow(tmp_path):
    path = tmp_path / "test.db"
    migrate_db(path, backup=False)
    u = UnitOfWork(path)
    yield u
    u.close()


@pytest.fixture
def business_id(uow):
    return BusinessService(uow).create_business("Negocio Test", "Test").id


@pytest.fixture
def product(uow, business_id):
    CapabilityService(uow, business_id).enable("inventory", reason="setup")
    svc = ProductService(uow, business_id)
    p = svc.create(
        name="Producto Test", sku="TEST-001", price_minor=to_minor_units(1000),
        stock=10, inventory_policy="tracked",
    )
    return p.id


# --- INV-02: precio negativo rechazado ---
def test_update_rejects_negative_price(uow, business_id, product):
    svc = ProductService(uow, business_id)
    with pytest.raises(ValueError, match="precio no puede ser negativo"):
        svc.update(product_id=product, price_minor=-500)
    # Sin modificaciones parciales: precio sigue igual
    p = svc.get(product)
    variant = svc.repo.get_default_variant(business_id, product)
    assert variant.default_price == to_minor_units(1000)


# --- INV-03: stock negativo rechazado ---
def test_update_rejects_negative_stock(uow, business_id, product):
    svc = ProductService(uow, business_id)
    with pytest.raises(ValueError, match="stock no puede ser negativo"):
        svc.update(product_id=product, stock=-5)
    variant = svc.repo.get_default_variant(business_id, product)
    assert variant.stock == 10


# --- INV-04: nombre vacío rechazado ---
def test_update_rejects_empty_name(uow, business_id, product):
    svc = ProductService(uow, business_id)
    with pytest.raises(ValueError, match="nombre no puede estar vacío"):
        svc.update(product_id=product, name="   ")
    p = svc.get(product)
    assert p.name == "Producto Test"


# --- INV-05: política inválida rechazada ---
def test_update_rejects_invalid_policy(uow, business_id, product):
    svc = ProductService(uow, business_id)
    with pytest.raises(ValueError, match="Política de inventario inválida"):
        svc.update(product_id=product, inventory_policy="TRACKED")
    p = svc.get(product)
    assert p.inventory_policy == "tracked"


# --- INV-06: actualización parcial legítima preserva campos ---
def test_update_preserves_unchanged_fields(uow, business_id, product):
    svc = ProductService(uow, business_id)
    # Actualizar solo precio
    svc.update(product_id=product, price_minor=to_minor_units(2000))
    p = svc.get(product)
    variant = svc.repo.get_default_variant(business_id, product)
    assert p.name == "Producto Test"
    assert variant.default_price == to_minor_units(2000)
    assert variant.stock == 10  # stock no tocado
    assert p.inventory_policy == "tracked"  # política no tocada

    # Actualizar solo stock
    svc.update(product_id=product, stock=3)
    variant = svc.repo.get_default_variant(business_id, product)
    assert variant.stock == 3
    assert variant.default_price == to_minor_units(2000)  # precio no tocado


# --- INV-07: validación falla atómicamente ---
def test_update_fails_atomically(uow, business_id, product):
    svc = ProductService(uow, business_id)
    # Intentar actualizar con precio negativo Y stock válido: debe fallar TODO
    with pytest.raises(ValueError, match="precio no puede ser negativo"):
        svc.update(product_id=product, price_minor=-100, stock=20)
    # Verificar que NADA cambió
    p = svc.get(product)
    variant = svc.repo.get_default_variant(business_id, product)
    assert p.name == "Producto Test"
    assert variant.default_price == to_minor_units(1000)
    assert variant.stock == 10