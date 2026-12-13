"""Pruebas de negocio inactivo bloquea ventas — Fase 1.6.

Verifica INV-08 e INV-09:
- INV-08: create_sale rechaza negocio inactivo (ValueError, sin venta ni ítems)
- INV-09: comprobación de negocio activo dentro de la misma transacción
"""
import pytest

from app.core.migrations import migrate_db
from app.core.scales import to_minor_units
from app.core.services.business_service import BusinessService
from app.core.services.capability_service import CapabilityService
from app.core.services.product_service import ProductService
from app.core.services.sale_service import SaleService
from app.core.unit_of_work import UnitOfWork


@pytest.fixture
def uow(tmp_path):
    path = tmp_path / "test.db"
    migrate_db(path, backup=False)
    u = UnitOfWork(path)
    yield u
    u.close()


@pytest.fixture
def active_business_id(uow):
    return BusinessService(uow).create_business("Negocio Activo", "Activo").id


@pytest.fixture
def inactive_business_id(uow):
    bid = BusinessService(uow).create_business("Negocio Inactivo", "Inactivo").id
    BusinessService(uow).set_active(bid, False)
    return bid


@pytest.fixture
def product_in_active(uow, active_business_id):
    CapabilityService(uow, active_business_id).enable("inventory", reason="setup")
    svc = ProductService(uow, active_business_id)
    p = svc.create(
        name="Producto Activo", sku="ACT-001", price_minor=to_minor_units(1000),
        stock=10, inventory_policy="tracked",
    )
    return p.id


@pytest.fixture
def product_in_inactive(uow, inactive_business_id):
    CapabilityService(uow, inactive_business_id).enable("inventory", reason="setup")
    svc = ProductService(uow, inactive_business_id)
    p = svc.create(
        name="Producto Inactivo", sku="INA-001", price_minor=to_minor_units(1000),
        stock=10, inventory_policy="tracked",
    )
    return p.id


# --- INV-08: negocio inactivo rechaza venta ---
def test_sale_rejects_inactive_business(uow, inactive_business_id, product_in_inactive):
    svc = SaleService(uow, inactive_business_id)
    with pytest.raises(ValueError, match="Negocio inactivo"):
        svc.create_sale(
            [{"sku": "INA-001", "quantity": 1}], force=False
        )
    # No hay venta ni ítems persistidos
    count = uow.sale.conn.execute(
        "SELECT COUNT(*) FROM sale WHERE business_id = ?", (inactive_business_id,)
    ).fetchone()[0]
    assert count == 0


# --- INV-09: comprobación dentro de transacción (carrera simulada) ---
def test_inactive_check_inside_transaction(uow, active_business_id, product_in_active):
    """Desactivar el negocio dentro de la misma transacción debe bloquear la venta."""
    svc = SaleService(uow, active_business_id)
    business_service = BusinessService(uow)

    # Desactivar el negocio antes de intentar la venta
    business_service.set_active(active_business_id, False)

    with pytest.raises(ValueError, match="Negocio inactivo"):
        svc.create_sale(
            [{"sku": "ACT-001", "quantity": 1}], force=False
        )


# --- preview_sale es informativo (no bloquea por negocio inactivo) ---
def test_preview_sale_informative_for_inactive(uow, inactive_business_id, product_in_inactive):
    """preview_sale es informativo: no valida is_active (documentado en contrato)."""
    svc = SaleService(uow, inactive_business_id)
    preview = svc.preview_sale([{"sku": "INA-001", "quantity": 1}])
    assert preview["sale"] is None
    assert preview["total"] == to_minor_units(1000)
    # preview puede tener warnings de stock pero no de "negocio inactivo"
    assert not any("inactivo" in w.lower() for w in preview["warnings"])