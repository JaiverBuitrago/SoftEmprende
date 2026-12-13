"""Repositorio de configuración por negocio (Fase 2, Sprint 1).

Comparte la conexión del UnitOfWork. Todas las operaciones filtran por
business_id para impedir accesos cruzados entre negocios (requisito A).
"""

from app.core.models import BusinessSetting, SettingDefinition


class SQLiteSettingRepository:
    def __init__(self, conn):
        self.conn = conn

    # ------------------------------------------------------------------
    # SettingDefinition (catálogo global de opciones de configuración)
    # ------------------------------------------------------------------
    def add_definition(self, definition: SettingDefinition) -> SettingDefinition:
        self.conn.execute(
            """INSERT OR IGNORE INTO setting_definition
               (key, value_type, default_json, allowed_values_json, version, owner_capability)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (definition.key, definition.value_type, definition.default_json,
             definition.allowed_values_json, definition.version,
             definition.owner_capability),
        )
        return definition

    def get_definition(self, key: str) -> SettingDefinition | None:
        row = self.conn.execute(
            "SELECT * FROM setting_definition WHERE key = ?", (key,)).fetchone()
        if not row:
            return None
        return SettingDefinition(
            key=row["key"], value_type=row["value_type"],
            default_json=row["default_json"],
            allowed_values_json=row["allowed_values_json"],
            version=row["version"], owner_capability=row["owner_capability"],
        )

    def list_definitions(self) -> list[SettingDefinition]:
        rows = self.conn.execute(
            "SELECT * FROM setting_definition ORDER BY key").fetchall()
        return [
            SettingDefinition(
                key=r["key"], value_type=r["value_type"],
                default_json=r["default_json"],
                allowed_values_json=r["allowed_values_json"],
                version=r["version"], owner_capability=r["owner_capability"],
            ) for r in rows
        ]

    # ------------------------------------------------------------------
    # BusinessSetting (valor por negocio)
    # ------------------------------------------------------------------
    def get_setting(self, business_id: int, key: str) -> BusinessSetting | None:
        row = self.conn.execute(
            "SELECT * FROM business_setting WHERE business_id = ? AND key = ?",
            (business_id, key)).fetchone()
        if not row:
            return None
        return BusinessSetting(
            business_id=row["business_id"], key=row["key"],
            value_json=row["value_json"], revision=row["revision"],
            updated_at=row["updated_at"], updated_by=row["updated_by"],
        )

    def set_setting(self, business_id: int, key: str, value_json: str,
                    updated_by: str | None = None) -> BusinessSetting:
        """Upsert: crea o actualiza el valor de configuración para un negocio."""
        now = datetime.now().isoformat()
        existing = self.get_setting(business_id, key)
        if existing:
            self.conn.execute(
                """UPDATE business_setting
                   SET value_json = ?, revision = revision + 1,
                       updated_at = ?, updated_by = ?
                   WHERE business_id = ? AND key = ?""",
                (value_json, now, updated_by, business_id, key),
            )
            revision = existing.revision + 1
        else:
            self.conn.execute(
                """INSERT INTO business_setting
                   (business_id, key, value_json, revision, updated_at, updated_by)
                   VALUES (?, ?, ?, 1, ?, ?)""",
                (business_id, key, value_json, now, updated_by),
            )
            revision = 1
        return BusinessSetting(
            business_id=business_id, key=key, value_json=value_json,
            revision=revision, updated_at=now, updated_by=updated_by,
        )

    def list_settings(self, business_id: int) -> list[BusinessSetting]:
        rows = self.conn.execute(
            "SELECT * FROM business_setting WHERE business_id = ? ORDER BY key",
            (business_id,)).fetchall()
        return [
            BusinessSetting(
                business_id=r["business_id"], key=r["key"],
                value_json=r["value_json"], revision=r["revision"],
                updated_at=r["updated_at"], updated_by=r["updated_by"],
            ) for r in rows
        ]

    def delete_setting(self, business_id: int, key: str) -> bool:
        cur = self.conn.execute(
            "DELETE FROM business_setting WHERE business_id = ? AND key = ?",
            (business_id, key),
        )
        return cur.rowcount > 0


from datetime import datetime  # noqa: E402  (se usa en set_setting)