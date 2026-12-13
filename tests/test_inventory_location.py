"""Pruebas para P3-01: Ubicaciones de inventario (inventory_location).

Criterios de aceptación:
1. CRUD completo de ubicaciones por negocio
2. Aislamiento por business_id
3. Código único por negocio
4. Nombre único por negocio
5. Borrado lógico reversible (is_active)
6. Ubicación por defecto (código 'PRINCIPAL') creada en migración V6
7. Validaciones de entrada
"""

import pytest
from app.core.migrations import migrate_db
from app.core.unit_of_work import UnitOfWork
from app.core.services.business_service import BusinessService
from app.core.services.capability_service import CapabilityService
from app.core.services.inventory_location_service import InventoryLocationService
from app.core.models import InventoryLocation


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "test.db"
    migrate_db(path, backup=False)
    return path


@pytest.fixture
def uow(db_path):
    uow = UnitOfWork(db_path)
    yield uow
    uow.close()


@pytest.fixture
def business_id(uow):
    bid = BusinessService(uow).create_business("Test Biz", "Test").id
    CapabilityService(uow, bid).enable("inventory", reason="setup")
    return bid


@pytest.fixture
def location_service(uow, business_id):
    return InventoryLocationService(uow, business_id)


class TestInventoryLocationCRUD:
    """Operaciones CRUD básicas."""

    def test_create_location(self, location_service):
        location = location_service.create(name="Almacén Principal", code="ALM01", address="Calle 123")
        assert location.id is not None
        assert location.name == "Almacén Principal"
        assert location.code == "ALM01"
        assert location.address == "Calle 123"
        assert location.is_active is True

    def test_create_location_without_code(self, location_service):
        location = location_service.create(name="Bodega Secundaria", address="Av. Principal")
        assert location.code is None

    def test_reject_empty_name(self, location_service):
        with pytest.raises(ValueError, match="no puede estar vacío"):
            location_service.create(name="  ")

    def test_reject_duplicate_name(self, location_service):
        location_service.create(name="Almacén A", code="A01")
        with pytest.raises(ValueError, match="Ya existe"):
            location_service.create(name="Almacén A", code="A02")

    def test_reject_duplicate_code(self, location_service):
        location_service.create(name="Almacén A", code="COD01")
        with pytest.raises(ValueError, match="Ya existe"):
            location_service.create(name="Almacén B", code="COD01")

    def test_get_by_id(self, location_service):
        created = location_service.create(name="Test", code="T01")
        found = location_service.get(created.id)
        assert found.id == created.id
        assert found.name == "Test"

    def test_get_by_code(self, location_service):
        location_service.create(name="Test", code="TST")
        found = location_service.get_by_code("TST")
        assert found.code == "TST"

    def test_list_locations(self, location_service):
        location_service.create(name="Loc 1", code="L01")
        location_service.create(name="Loc 2", code="L02")
        location_service.create(name="Loc 3", code="L03")
        locations = location_service.list_locations()
        assert len(locations) == 3
        names = [l.name for l in locations]
        assert "Loc 1" in names and "Loc 2" in names and "Loc 3" in names

    def test_list_only_active(self, location_service):
        l1 = location_service.create(name="Activa", code="A01")
        l2 = location_service.create(name="Inactiva", code="I01")
        location_service.deactivate(l2.id)
        active = location_service.list_locations(active_only=True)
        all_locs = location_service.list_locations(active_only=False)
        assert len(active) == 1
        assert len(all_locs) == 2


class TestInventoryLocationUpdates:
    """Actualizaciones y borrado lógico."""

    def test_update_name(self, location_service):
        location = location_service.create(name="Original", code="ORG")
        updated = location_service.update(location.id, name="Actualizado")
        assert updated.name == "Actualizado"
        assert updated.code == "ORG"

    def test_update_code(self, location_service):
        location = location_service.create(name="Test", code="OLD")
        updated = location_service.update(location.id, code="NEW")
        assert updated.code == "NEW"

    def test_update_address(self, location_service):
        location = location_service.create(name="Test", code="T01", address="Dir 1")
        updated = location_service.update(location.id, address="Dir 2")
        assert updated.address == "Dir 2"

    def test_reject_update_to_duplicate_name(self, location_service):
        location_service.create(name="A", code="A01")
        loc2 = location_service.create(name="B", code="B01")
        with pytest.raises(ValueError, match="Ya existe"):
            location_service.update(loc2.id, name="A")

    def test_reject_update_to_duplicate_code(self, location_service):
        location_service.create(name="A", code="COD1")
        loc2 = location_service.create(name="B", code="COD2")
        with pytest.raises(ValueError, match="Ya existe"):
            location_service.update(loc2.id, code="COD1")

    def test_deactivate_reactivate(self, location_service):
        location = location_service.create(name="Test", code="T01")
        location_service.deactivate(location.id)
        inactive = location_service.get(location.id)
        assert inactive.is_active is False

        location_service.activate(location.id)
        active = location_service.get(location.id)
        assert active.is_active is True

    def test_cannot_deactivate_already_inactive(self, location_service):
        location = location_service.create(name="Test", code="T01")
        location_service.deactivate(location.id)
        with pytest.raises(ValueError, match="ya está inactiva"):
            location_service.deactivate(location.id)

    def test_cannot_activate_already_active(self, location_service):
        location = location_service.create(name="Test", code="T01")
        with pytest.raises(ValueError, match="ya está activa"):
            location_service.activate(location.id)


class TestDefaultLocation:
    """Ubicación por defecto (migración V6)."""

    def test_default_location_created_by_migration(self, location_service):
        """Migración V6 crea ubicación 'Principal' con código 'PRINCIPAL'."""
        default = location_service.get_default()
        assert default is not None
        assert default.name == "Principal"
        assert default.code == "PRINCIPAL"
        assert default.is_active is True

    def test_get_default_or_raise(self, location_service):
        loc = location_service.get_default_location_or_raise()
        assert loc.code == "PRINCIPAL"


class TestIsolation:
    """Aislamiento por business_id."""

    def test_locations_isolated_per_business(self, uow, business_id):
        from app.core.services.business_service import BusinessService
        from app.core.services.capability_service import CapabilityService

        bid2 = BusinessService(uow).create_business("Biz 2", "B2").id
        CapabilityService(uow, bid2).enable("inventory", reason="setup")

        svc1 = InventoryLocationService(uow, business_id)
        svc2 = InventoryLocationService(uow, bid2)

        svc1 = InventoryLocationService(uow, business_id)
        svc2 = InventoryLocationService(uow, bid2)

        # Ensure default locations are created
        svc1.get_default()
        svc2.get_default()

        svc1.create(name="Loc A", code="LA")
        svc2.create(name="Loc B", code="LB")

        locs1 = svc1.list_locations()
        locs2 = svc2.list_locations()
        assert len(locs1) == 2  # Principal + Loc A
        assert len(locs2) == 2  # Principal + Loc B
        # Verify both locations exist (order may vary)
        names1 = {l.name for l in locs1}
        names2 = {l.name for l in locs2}
        assert "Principal" in names1 and "Loc A" in names1
        assert "Principal" in names2 and "Loc B" in names2


class TestRepositoryOperations:
    """Operaciones directas del repositorio."""

    def test_repo_get_by_code(self, uow, business_id):
        from app.core.sqlite_inventory_location_repo import SQLiteInventoryLocationRepository
        repo = SQLiteInventoryLocationRepository(uow.conn)
        repo.add(InventoryLocation(business_id=business_id, name="Test", code="TC"))
        found = repo.get_by_code(business_id, "TC")
        assert found is not None
        assert found.code == "TC"

    def test_repo_get_default_location(self, uow, business_id):
        from app.core.sqlite_inventory_location_repo import SQLiteInventoryLocationRepository
        from app.core.services.inventory_location_service import InventoryLocationService
        
        # Use service to ensure default location is created
        svc = InventoryLocationService(uow, business_id)
        svc.get_default()
        
        repo = SQLiteInventoryLocationRepository(uow.conn)
        default = repo.get_default_location(business_id)
        assert default is not None
        assert default.code == "PRINCIPAL"

    def test_repo_set_active(self, uow, business_id):
        from app.core.sqlite_inventory_location_repo import SQLiteInventoryLocationRepository
        repo = SQLiteInventoryLocationRepository(uow.conn)
        loc = repo.add(InventoryLocation(business_id=business_id, name="Test", code="TC"))
        repo.set_active(business_id, loc.id, False)
        inactive = repo.get_by_id(business_id, loc.id)
        assert inactive.is_active is False
        repo.set_active(business_id, loc.id, True)
        active = repo.get_by_id(business_id, loc.id)
        assert active.is_active is True


if __name__ == "__main__":
    pytest.main([__file__, "-v"])