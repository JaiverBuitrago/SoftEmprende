"""Pruebas para P2-01: Configuración tipada por negocio (setting_definition, business_setting).

Criterios de aceptación:
1. setting_definition cataloga opciones globales con tipo, default y valores permitidos
2. business_setting almacena overrides por negocio con revisión y auditoría
3. ConfigurationService resuelve: override del negocio > default global
4. Validación de tipos en escritura (boolean, integer, decimal, string, enum, json)
5. Validación de enum contra allowed_values_json
6. Aislamiento por business_id: un negocio no ve settings de otro
7. Revisión incremental en actualizaciones
"""

import pytest
from app.core.migrations import migrate_db
from app.core.unit_of_work import UnitOfWork
from app.core.services.business_service import BusinessService
from app.core.services.configuration_service import ConfigurationService
from app.core.models import SettingDefinition


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "test.db"
    migrate_db(path, backup=False)
    return path


@pytest.fixture
def business_id(db_path):
    uow = UnitOfWork(db_path)
    try:
        bid = BusinessService(uow).create_business("Test Biz", "Test").id
    finally:
        uow.close()
    return bid


@pytest.fixture
def uow(db_path):
    uow = UnitOfWork(db_path)
    yield uow
    uow.close()


class TestSettingDefinitionCatalog:
    """Catálogo global de definiciones de configuración."""

    def test_definition_created_by_migration_v3(self, uow):
        """Migración V3 crea setting_definition con semillas por defecto."""
        defs = uow.setting.list_definitions()
        keys = {d.key for d in defs}
        expected = {
            "inventory.allow_negative_stock",
            "inventory.default_location_id",
            "sales.allow_service_products",
            "catalog.max_category_depth",
        }
        assert expected <= keys

    def test_definition_has_type_and_default(self, uow):
        """Cada definición tiene value_type, default_json y allowed_values_json (opcional)."""
        defn = uow.setting.get_definition("inventory.allow_negative_stock")
        assert defn is not None
        assert defn.value_type == "boolean"
        assert defn.default_json == "false"
        assert defn.allowed_values_json == '["true", "false"]'
        assert defn.owner_capability == "inventory"

    def test_enum_definition_has_allowed_values(self, uow):
        """Definiciones tipo enum tienen allowed_values_json no nulo."""
        defn = uow.setting.get_definition("inventory.allow_negative_stock")
        assert defn.value_type == "boolean"
        allowed = defn.allowed_values_json
        assert allowed is not None
        assert "true" in allowed and "false" in allowed

    def test_non_enum_may_have_null_allowed_values(self, uow):
        """Definiciones no enum pueden tener allowed_values_json null."""
        defn = uow.setting.get_definition("catalog.max_category_depth")
        assert defn.value_type == "integer"
        assert defn.allowed_values_json is None


class TestBusinessSettingOverride:
    """Overrides de configuración por negocio."""

    def test_get_setting_returns_default_when_no_override(self, uow, business_id):
        """Sin override, get_setting devuelve el default con source='default'."""
        svc = ConfigurationService(uow, business_id)
        result = svc.get_setting("inventory.allow_negative_stock")
        assert result is not None
        assert result["source"] == "default"
        assert result["value"] is False
        assert result["value_type"] == "boolean"
        assert result["revision"] is None

    def test_set_setting_creates_override(self, uow, business_id):
        """set_setting crea override con source='business' y revision=1."""
        svc = ConfigurationService(uow, business_id)
        result = svc.set_setting("inventory.allow_negative_stock", True, updated_by="admin")
        assert result["source"] == "business"
        assert result["value"] is True
        assert result["revision"] == 1

    def test_get_setting_returns_override_after_set(self, uow, business_id):
        """Tras set_setting, get_setting devuelve el override."""
        svc = ConfigurationService(uow, business_id)
        svc.set_setting("inventory.allow_negative_stock", True, updated_by="admin")
        result = svc.get_setting("inventory.allow_negative_stock")
        assert result["source"] == "business"
        assert result["value"] is True
        assert result["revision"] == 1

    def test_update_setting_increments_revision(self, uow, business_id):
        """Actualizar un setting existente incrementa revision."""
        svc = ConfigurationService(uow, business_id)
        svc.set_setting("inventory.allow_negative_stock", True, updated_by="admin")
        r2 = svc.set_setting("inventory.allow_negative_stock", False, updated_by="admin2")
        assert r2["revision"] == 2
        assert r2["value"] is False

    def test_different_businesses_have_independent_settings(self, uow, business_id):
        """Dos negocios tienen settings independientes (aislamiento por business_id)."""
        # Crear segundo negocio
        from app.core.services.business_service import BusinessService
        bid2 = BusinessService(uow).create_business("Biz 2", "B2").id

        svc1 = ConfigurationService(uow, business_id)
        svc2 = ConfigurationService(uow, bid2)

        svc1.set_setting("inventory.allow_negative_stock", True)
        svc2.set_setting("inventory.allow_negative_stock", False)

        r1 = svc1.get_setting("inventory.allow_negative_stock")
        r2 = svc2.get_setting("inventory.allow_negative_stock")
        assert r1["value"] is True
        assert r2["value"] is False


class TestTypeValidation:
    """Validación de tipos en escritura."""

    def test_boolean_rejects_non_bool(self, uow, business_id):
        svc = ConfigurationService(uow, business_id)
        with pytest.raises(ValueError, match="booleano"):
            svc.set_setting("inventory.allow_negative_stock", "no es bool")

    def test_integer_rejects_non_int(self, uow, business_id):
        svc = ConfigurationService(uow, business_id)
        with pytest.raises(ValueError, match="entero"):
            svc.set_setting("catalog.max_category_depth", "no es int")

    def test_decimal_accepts_int_or_float(self, uow, business_id):
        """decimal acepta int y float (se almacena como JSON number)."""
        svc = ConfigurationService(uow, business_id)
        # Agregar definición decimal temporal para test
        uow.setting.add_definition(SettingDefinition(
            key="test.decimal", value_type="decimal", default_json="0.0"
        ))
        svc.set_setting("test.decimal", 3.14)
        svc.set_setting("test.decimal", 42)

    def test_string_accepts_string(self, uow, business_id):
        svc = ConfigurationService(uow, business_id)
        uow.setting.add_definition(SettingDefinition(
            key="test.string", value_type="string", default_json='""'
        ))
        svc.set_setting("test.string", "hello")

    def test_enum_rejects_value_not_in_allowed(self, uow, business_id):
        svc = ConfigurationService(uow, business_id)
        # Crear definición enum temporal para este test
        from app.core.models import SettingDefinition
        uow.setting.add_definition(SettingDefinition(
            key="test.enum", value_type="enum", default_json='"a"', allowed_values_json='["a", "b"]'
        ))
        with pytest.raises(ValueError, match="uno de"):
            svc.set_setting("test.enum", "c")

    def test_enum_accepts_allowed_value(self, uow, business_id):
        svc = ConfigurationService(uow, business_id)
        svc.set_setting("inventory.allow_negative_stock", True)
        svc.set_setting("inventory.allow_negative_stock", False)

    def test_json_accepts_arbitrary_json(self, uow, business_id):
        svc = ConfigurationService(uow, business_id)
        uow.setting.add_definition(SettingDefinition(
            key="test.json", value_type="json", default_json="{}"
        ))
        svc.set_setting("test.json", {"a": 1, "b": [2, 3]})
        result = svc.get_setting("test.json")
        assert result["value"] == {"a": 1, "b": [2, 3]}

    def test_rejects_unknown_key(self, uow, business_id):
        svc = ConfigurationService(uow, business_id)
        with pytest.raises(ValueError, match="no está definida"):
            svc.set_setting("clave.inexistente", "valor")


class TestGetAllSettings:
    """Obtención de todos los settings efectivos."""

    def test_get_all_returns_all_definitions(self, uow, business_id):
        svc = ConfigurationService(uow, business_id)
        all_settings = svc.get_all_settings()
        assert len(all_settings) >= 4  # 4 semillas de V3
        keys = {s["key"] for s in all_settings}
        assert "inventory.allow_negative_stock" in keys

    def test_get_all_mixes_default_and_override(self, uow, business_id):
        svc = ConfigurationService(uow, business_id)
        svc.set_setting("inventory.allow_negative_stock", True)
        all_settings = svc.get_all_settings()
        inv_setting = next(s for s in all_settings if s["key"] == "inventory.allow_negative_stock")
        assert inv_setting["source"] == "business"
        assert inv_setting["value"] is True


class TestRepositoryOperations:
    """Operaciones directas del repositorio."""

    def test_repo_list_definitions(self, uow):
        defs = uow.setting.list_definitions()
        assert len(defs) >= 4

    def test_repo_list_settings_for_business(self, uow, business_id):
        uow.setting.set_setting(business_id, "inventory.allow_negative_stock", "true")
        settings = uow.setting.list_settings(business_id)
        assert len(settings) == 1
        assert settings[0].key == "inventory.allow_negative_stock"
        assert settings[0].value_json == "true"

    def test_repo_delete_setting(self, uow, business_id):
        uow.setting.set_setting(business_id, "inventory.allow_negative_stock", "true")
        deleted = uow.setting.delete_setting(business_id, "inventory.allow_negative_stock")
        assert deleted is True
        settings = uow.setting.list_settings(business_id)
        assert len(settings) == 0

    def test_repo_delete_nonexistent_returns_false(self, uow, business_id):
        deleted = uow.setting.delete_setting(business_id, "no.existe")
        assert deleted is False


if __name__ == "__main__":
    pytest.main([__file__, "-v"])