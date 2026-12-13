"""Servicio de configuración por negocio (Fase 2, Sprint 1).

Provee lectura/escritura de opciones tipadas por negocio con validación
de tipos y valores permitidos. Toda operación filtra por business_id
para impedir accesos cruzados (requisito A).

No usa motor de reglas genérico: es un servicio directo sobre repositorio
con validación de tipos en la aplicación.
"""

import json
from app.core.models import BusinessSetting, SettingDefinition
from app.core.sqlite_setting_repo import SQLiteSettingRepository


class ConfigurationService:
    def __init__(self, uow, business_id: int):
        self.uow = uow
        self.business_id = business_id
        self.repo = uow.setting

    # ------------------------------------------------------------------
    # Lectura con resolución: override del negocio ?? valor por defecto
    # ------------------------------------------------------------------
    def get_setting(self, key: str) -> dict | None:
        """Devuelve el valor efectivo para este negocio.

        Retorna un dict con: key, value_type, value (tipado), source
        ('business' o 'default'), revision.
        Retorna None si no hay definición ni valor por defecto.
        """
        definition = self.repo.get_definition(key)
        if not definition:
            return None

        # Valor del negocio (override)
        business_setting = self.repo.get_setting(self.business_id, key)
        if business_setting:
            value = self._parse_value(definition.value_type, business_setting.value_json)
            return {
                "key": key,
                "value_type": definition.value_type,
                "value": value,
                "source": "business",
                "revision": business_setting.revision,
            }

        # Valor por defecto
        value = self._parse_value(definition.value_type, definition.default_json)
        return {
            "key": key,
            "value_type": definition.value_type,
            "value": value,
            "source": "default",
            "revision": None,
        }

    def get_all_settings(self) -> list[dict]:
        """Devuelve todos los valores efectivos para este negocio."""
        definitions = self.repo.list_definitions()
        return [self.get_setting(d.key) for d in definitions if d.key]

    # ------------------------------------------------------------------
    # Escritura con validación
    # ------------------------------------------------------------------
    def set_setting(self, key: str, value, updated_by: str | None = None) -> dict:
        """Establece el valor de una opción para este negocio.

        Valida que el valor sea compatible con value_type y, si es enum,
        que esté en allowed_values_json. Lanza ValueError si no.
        La validación ocurre ANTES de serializar para dar errores claros.
        """
        definition = self.repo.get_definition(key)
        if not definition:
            raise ValueError(f"Configuración '{key}' no está definida")

        # Validar tipo ANTES de serializar
        self._validate_type(definition, value)

        value_json = self._serialize_value(definition.value_type, value)
        self._validate_value(definition, value_json)

        setting = self.repo.set_setting(
            self.business_id, key, value_json, updated_by=updated_by,
        )
        return {
            "key": key,
            "value_type": definition.value_type,
            "value": value,
            "source": "business",
            "revision": setting.revision,
        }

    # ------------------------------------------------------------------
    # Helpers internos
    # ------------------------------------------------------------------
    def _parse_value(self, value_type: str, json_str: str):
        """Convierte un JSON string al tipo Python correspondiente."""
        if json_str is None or json_str == "null":
            return None
        raw = json.loads(json_str)
        if value_type == "boolean":
            return bool(raw)
        if value_type == "integer":
            return int(raw)
        if value_type == "decimal":
            return float(raw)  # se almacena como entero escalado; se lee como float
        if value_type == "string":
            return str(raw)
        if value_type == "enum":
            return raw
        if value_type == "json":
            return raw
        return raw

    def _serialize_value(self, value_type: str, value) -> str:
        """Convierte un valor Python a JSON string para almacenar."""
        if value is None:
            return "null"
        if value_type == "boolean":
            return json.dumps(bool(value))
        if value_type == "integer":
            return json.dumps(int(value))
        if value_type == "decimal":
            return json.dumps(float(value))
        if value_type == "string":
            return json.dumps(str(value))
        if value_type in ("enum", "json"):
            return json.dumps(value)
        return json.dumps(value)

    def _validate_type(self, definition: SettingDefinition, value):
        """Valida el tipo del valor ANTES de serializar. Lanza ValueError si no coincide."""
        if definition.value_type == "boolean":
            if not isinstance(value, bool):
                raise ValueError(f"'{definition.key}' debe ser booleano (true/false), no {type(value).__name__}")
        elif definition.value_type == "integer":
            if not isinstance(value, int) or isinstance(value, bool):  # bool es subclass de int
                raise ValueError(f"'{definition.key}' debe ser entero, no {type(value).__name__}")
        elif definition.value_type == "decimal":
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise ValueError(f"'{definition.key}' debe ser numérico, no {type(value).__name__}")
        elif definition.value_type == "string":
            if not isinstance(value, str):
                raise ValueError(f"'{definition.key}' debe ser string, no {type(value).__name__}")
        elif definition.value_type == "enum":
            if definition.allowed_values_json:
                allowed = json.loads(definition.allowed_values_json)
                if value not in allowed:
                    raise ValueError(f"'{definition.key}' debe ser uno de: {allowed}")
        # json: acepta cualquier valor serializable

    def _validate_value(self, definition: SettingDefinition, value_json: str):
        """Valida tipo y valores permitidos DESPUÉS de serializar (defensa en profundidad)."""
        raw = json.loads(value_json)

        if definition.value_type == "boolean" and not isinstance(raw, bool):
            raise ValueError(f"'{definition.key}' debe ser booleano")
        if definition.value_type == "integer" and not isinstance(raw, int):
            raise ValueError(f"'{definition.key}' debe ser entero")
        if definition.value_type == "decimal" and not isinstance(raw, (int, float)):
            raise ValueError(f"'{definition.key}' debe ser numérico")

        if definition.value_type == "enum" and definition.allowed_values_json:
            allowed = json.loads(definition.allowed_values_json)
            if raw not in allowed:
                raise ValueError(
                    f"'{definition.key}' debe ser uno de: {allowed}"
                )