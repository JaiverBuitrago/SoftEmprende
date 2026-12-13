"""Pruebas para P2-03: Unidades de Medida Básicas (UoM).

Criterios de aceptación:
1. Dimensiones: count, mass, volume, length (catálogo global)
2. UoM: código, símbolo, factor_to_base, rounding_increment, allow_fraction
3. Una unidad base por dimensión (factor_to_base=1)
4. Conversiones entre UoM de la misma dimensión usando factor_to_base
4. Redondeo según rounding_increment
5. No conversión entre dimensiones distintas
6. Aislamiento: catálogo global (sin business_id)
7. CRUD completo con validaciones
"""

import pytest
from app.core.migrations import migrate_db
from app.core.unit_of_work import UnitOfWork
from app.core.services.uom_service import UomService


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
def uom_service(uow):
    return UomService(uow)


class TestDimensions:
    """Catálogo global de dimensiones."""

    def test_migration_creates_standard_dimensions(self, uow):
        """Migración V1 crea count, mass, volume, length."""
        for code in ("count", "mass", "volume", "length"):
            dim = uow.uom.get_dimension_by_code(code)
            assert dim is not None, f"Falta dimensión {code}"
            assert dim.code == code

    def test_create_new_dimension(self, uom_service):
        dim = uom_service.create_dimension("temperature")
        assert dim.id is not None
        assert dim.code == "temperature"

    def test_create_dimension_normalizes_code(self, uom_service):
        dim = uom_service.create_dimension("  AREA  ")
        assert dim.code == "area"

    def test_rejects_duplicate_dimension(self, uom_service):
        with pytest.raises(ValueError, match="ya existe"):
            uom_service.create_dimension("mass")  # ya existe de migración

    def test_rejects_empty_dimension(self, uom_service):
        with pytest.raises(ValueError, match="no puede estar vacío"):
            uom_service.create_dimension("")

    def test_list_dimensions(self, uom_service):
        dims = uom_service.list_dimensions()
        codes = {d.code for d in dims}
        assert {"count", "mass", "volume", "length"} <= codes


class TestUomCreation:
    """Creación de unidades de medida."""

    def test_migration_creates_base_uoms(self, uom_service):
        """Migración crea unit (count), g (mass), ml (volume), mm (length)."""
        unit = uom_service.get_uom("unit")
        assert unit.factor_to_base == 1
        assert unit.allow_fraction is False

        g = uom_service.get_uom("g")
        assert g.factor_to_base == 1
        assert g.allow_fraction is True

        ml = uom_service.get_uom("ml")
        assert ml.factor_to_base == 1
        assert ml.allow_fraction is True

        mm = uom_service.get_uom("mm")
        assert mm.factor_to_base == 1
        assert mm.allow_fraction is True

    def test_create_uom_basic(self, uom_service):
        uom = uom_service.create_uom("count", "dozen", "dz", factor_to_base=12)
        assert uom.id is not None
        assert uom.code == "dozen"
        assert uom.symbol == "dz"
        assert uom.factor_to_base == 12
        assert uom.rounding_increment == 1
        assert uom.allow_fraction is False
        assert uom.is_active is True

    def test_create_uom_with_fraction(self, uom_service):
        uom = uom_service.create_uom("mass", "kg", "kg", factor_to_base=1000,
                                     allow_fraction=True)
        assert uom.allow_fraction is True

    def test_create_uom_with_rounding(self, uom_service):
        uom = uom_service.create_uom("volume", "L", "L", factor_to_base=1000,
                                     rounding_increment=50)
        assert uom.rounding_increment == 50

    def test_rejects_duplicate_uom_code(self, uom_service):
        uom_service.create_uom("mass", "ton", "t", factor_to_base=1000000)
        with pytest.raises(ValueError, match="ya existe"):
            uom_service.create_uom("mass", "ton", "tonelada")

    def test_rejects_unknown_dimension(self, uom_service):
        with pytest.raises(ValueError, match="no encontrada"):
            uom_service.create_uom("unknown_dim", "xyz", "x")

    def test_rejects_invalid_factor(self, uom_service):
        with pytest.raises(ValueError, match="factor_to_base debe ser > 0"):
            uom_service.create_uom("mass", "bad", "b", factor_to_base=0)

    def test_rejects_invalid_rounding(self, uom_service):
        with pytest.raises(ValueError, match="rounding_increment debe ser > 0"):
            uom_service.create_uom("mass", "bad", "b", rounding_increment=0)


class TestUomQueries:
    """Consultas de UoM."""

    def test_get_uom_by_code(self, uom_service):
        uom = uom_service.get_uom("g")
        assert uom.code == "g"
        assert uom.factor_to_base == 1

    def test_get_uom_by_id(self, uom_service):
        g = uom_service.get_uom("g")
        found = uom_service.get_uom_by_id(g.id)
        assert found.code == "g"

    def test_list_uoms_by_dimension(self, uom_service):
        # mass ya tiene g (base), agregar kg y t
        uom_service.create_uom("mass", "kg", "kg", factor_to_base=1000)
        uom_service.create_uom("mass", "t", "t", factor_to_base=1000000)

        mass_uoms = uom_service.list_uoms("mass")
        assert len(mass_uoms) == 3
        codes = {u.code for u in mass_uoms}
        assert codes == {"g", "kg", "t"}

    def test_list_uoms_active_only(self, uom_service):
        # length ya tiene mm (base), agregar cm
        uom_service.create_uom("length", "cm", "cm", factor_to_base=10)
        cm = uom_service.get_uom("cm")
        uom_service.deactivate_uom(cm.id)

        active = uom_service.list_uoms("length", active_only=True)
        assert len(active) == 1
        assert active[0].code == "mm"

        all_uoms = uom_service.list_uoms("length", active_only=False)
        assert len(all_uoms) == 2


class TestConversions:
    """Conversiones entre UoM de la misma dimensión."""

    def test_convert_mass_g_to_kg(self, uom_service):
        """1000 g = 1 kg (g ya existe como base, crear kg)"""
        uom_service.create_uom("mass", "kg", "kg", factor_to_base=1000)

        result = uom_service.convert(1000, "g", "kg")
        assert result == 1

    def test_convert_mass_kg_to_g(self, uom_service):
        """2 kg = 2000 g"""
        uom_service.create_uom("mass", "kg", "kg", factor_to_base=1000)

        result = uom_service.convert(2, "kg", "g")
        assert result == 2000

    def test_convert_length_cm_to_m(self, uom_service):
        """150 cm = 1 m (redondeo a unidad base)"""
        uom_service.create_uom("length", "cm", "cm", factor_to_base=10)
        uom_service.create_uom("length", "m", "m", factor_to_base=1000)

        result = uom_service.convert(150, "cm", "m")
        # 150 * 10 = 1500 base -> 1500 / 1000 = 1
        assert result == 1

    def test_convert_volume_ml_to_L(self, uom_service):
        """2500 ml = 2 L (con redondeo)"""
        uom_service.create_uom("volume", "L", "L", factor_to_base=1000)

        result = uom_service.convert(2500, "ml", "L")
        assert result == 2

    def test_convert_with_rounding_increment(self, uom_service):
        """Redondeo según rounding_increment."""
        uom_service.create_uom("length", "cm", "cm", factor_to_base=10, rounding_increment=5)

        # 23 mm -> 2.3 cm -> redondeado a 0 (más cercano a 0 que a 5)
        result = uom_service.convert(23, "mm", "cm")
        assert result == 0  # 23*1/10 = 2 -> redondeado a 0

        # 27 mm -> 2.7 cm -> redondeado a 5
        result = uom_service.convert(27, "mm", "cm")
        assert result == 5

    def test_rejects_cross_dimension_conversion(self, uom_service):
        # mass:g y length:mm ya existen de migración
        with pytest.raises(ValueError, match="dimensiones distintas"):
            uom_service.convert(100, "g", "mm")

    def test_convert_to_base(self, uom_service):
        uom_service.create_uom("mass", "kg", "kg", factor_to_base=1000)

        result = uom_service.convert_to_base(2, "kg")
        assert result == 2000  # 2 kg = 2000 g (base)

    def test_convert_from_base(self, uom_service):
        uom_service.create_uom("mass", "kg", "kg", factor_to_base=1000)

        result = uom_service.convert_from_base(5000, "kg")
        assert result == 5  # 5000 g = 5 kg


class TestUomUpdates:
    """Actualización y borrado lógico de UoM."""

    def test_update_uom_symbol(self, uom_service):
        g = uom_service.get_uom("g")
        updated = uom_service.update_uom(g.id, symbol="gr")
        assert updated.symbol == "gr"

    def test_update_uom_factor(self, uom_service):
        kg = uom_service.create_uom("mass", "kg", "kg", factor_to_base=1000)
        updated = uom_service.update_uom(kg.id, factor_to_base=1000)
        assert updated.factor_to_base == 1000

    def test_deactivate_uom(self, uom_service):
        ton = uom_service.create_uom("mass", "ton", "t", factor_to_base=1000000)
        uom_service.deactivate_uom(ton.id)
        
        # No debe aparecer en listados activos
        active = uom_service.list_uoms("mass", active_only=True)
        codes = {u.code for u in active}
        assert "ton" not in codes

    def test_activate_uom(self, uom_service):
        ton = uom_service.create_uom("mass", "ton", "t", factor_to_base=1000000)
        uom_service.deactivate_uom(ton.id)
        uom_service.activate_uom(ton.id)

        active = uom_service.list_uoms("mass", active_only=True)
        codes = {u.code for u in active}
        assert "ton" in codes


class TestBaseUom:
    """Unidad base por dimensión (factor_to_base=1)."""

    def test_get_base_uom(self, uom_service):
        g = uom_service.get_uom("g")
        base = uom_service.repo.get_base_uom(g.dimension_id)
        assert base is not None
        assert base.code == "g"
        assert base.factor_to_base == 1

    def test_only_one_base_per_dimension(self, uom_service):
        # length ya tiene mm como base (de migración)
        base = uom_service.repo.get_base_uom(uom_service.get_uom("mm").dimension_id)
        assert base.code == "mm"
        assert base.factor_to_base == 1

        # Agregar cm no cambia la base
        uom_service.create_uom("length", "cm", "cm", factor_to_base=10)
        base2 = uom_service.repo.get_base_uom(uom_service.get_uom("mm").dimension_id)
        assert base2.code == "mm"

    def test_reject_second_base_unit(self, uom_service):
        """ALTO-2: No se puede crear una segunda unidad base en la misma dimensión."""
        with pytest.raises(ValueError, match="ya tiene una unidad base activa"):
            uom_service.create_uom("mass", "kg", "kg", factor_to_base=1)

    def test_reject_update_base_to_non_base(self, uom_service):
        """ALTO-2: No se puede cambiar una unidad base a no base."""
        g = uom_service.get_uom("g")
        with pytest.raises(ValueError, match="No se puede cambiar una unidad base"):
            uom_service.update_uom(g.id, factor_to_base=1000)

    def test_reject_non_base_to_base(self, uom_service):
        """ALTO-2: No se puede crear otra unidad base si ya existe una."""
        uom_service.create_uom("mass", "ton", "t", factor_to_base=1000000)
        with pytest.raises(ValueError, match="ya tiene una unidad base activa"):
            uom_service.update_uom(uom_service.get_uom("ton").id, factor_to_base=1)

    def test_reject_deactivate_base_unit(self, uom_service):
        """ALTO-2: No se puede desactivar la unidad base."""
        with pytest.raises(ValueError, match="No se puede desactivar la unidad base"):
            uom_service.deactivate_uom(uom_service.get_uom("g").id)

    def test_reject_activate_second_base(self, uom_service):
        """ALTO-2: No se puede activar una segunda base."""
        # Crear una unidad inactiva con factor_to_base=1
        from app.core.models import Uom
        # Primero crear una unidad normal
        uom_service.create_uom("mass", "lb", "lb", factor_to_base=454)
        lb = uom_service.get_uom("lb")
        # Desactivarla
        uom_service.deactivate_uom(lb.id)
        # Cambiar a factor_to_base=1 (simulando intentar hacerla base)
        # Esto debería fallar porque g ya es base
        with pytest.raises(ValueError, match="ya tiene una unidad base activa"):
            uom_service.update_uom(lb.id, factor_to_base=1, is_active=True)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])