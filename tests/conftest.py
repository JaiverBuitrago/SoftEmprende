import pytest

from app.core.migrations import migrate_db
from app.core.scales import to_minor_units
from app.core.services.business_service import BusinessService
from app.core.services.capability_service import CapabilityService
from app.core.services.product_service import ProductService
from app.core.services.sale_service import SaleService
from app.core.unit_of_work import UnitOfWork


@pytest.fixture
def db_path(tmp_path):
    """Base de datos nueva ya migrada (V1+V2, sin datos legacy)."""
    path = tmp_path / "test.db"
    migrate_db(path, backup=False)
    return path


@pytest.fixture
def uow(db_path):
    u = UnitOfWork(db_path)
    yield u
    u.close()


@pytest.fixture
def business_id(uow):
    return BusinessService(uow).create_business("Negocio A S.A.S.", "Negocio A").id


@pytest.fixture
def business_b_id(uow):
    return BusinessService(uow).create_business("Negocio B S.A.S.", "Negocio B").id


@pytest.fixture
def stocked_product(uow, business_id):
    """Negocio con inventory activa y un producto COCA-1L con stock=5."""
    CapabilityService(uow, business_id).enable("inventory", reason="setup")
    ProductService(uow, business_id).create(
        name="Coca Cola 1L", sku="COCA-1L", price_minor=to_minor_units(3500), stock=5, record_initial_stock=True)
    return business_id


@pytest.fixture
def sale_service(uow, stocked_product):
    return SaleService(uow, stocked_product)
