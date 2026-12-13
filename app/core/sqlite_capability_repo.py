"""Repositorio de definiciones y activación de capacidades por negocio (Tarea 1.6).

Desactivar una capacidad (enabled=0) NO borra la fila ni ningún dato: la
reactivación recupera la configuración anterior (requisito B).
"""

from datetime import datetime, timezone

from app.core.models import BusinessCapability, CapabilityDefinition


class SQLiteCapabilityRepository:
    def __init__(self, conn):
        self.conn = conn

    # ---------- definiciones (catálogo global) ----------
    def add_definition(self, definition: CapabilityDefinition) -> CapabilityDefinition:
        self.conn.execute(
            "INSERT OR REPLACE INTO capability_definition (capability_id, version, dependencies, default_values)"
            " VALUES (?, ?, ?, ?)",
            (definition.capability_id, definition.version, definition.dependencies, definition.default_values),
        )
        return definition

    def get_definition(self, capability_id: str) -> CapabilityDefinition | None:
        row = self.conn.execute(
            "SELECT * FROM capability_definition WHERE capability_id = ?", (capability_id,)).fetchone()
        if not row:
            return None
        return CapabilityDefinition(capability_id=row["capability_id"], version=row["version"],
                                    dependencies=row["dependencies"], default_values=row["default_values"])

    def list_definitions(self) -> list[CapabilityDefinition]:
        rows = self.conn.execute("SELECT * FROM capability_definition ORDER BY capability_id").fetchall()
        return [CapabilityDefinition(r["capability_id"], r["version"], r["dependencies"], r["default_values"])
                for r in rows]

    # ---------- activación por negocio ----------
    def set_enabled(self, business_id: int, capability_id: str, enabled: bool, reason: str | None = None):
        """Inserta o actualiza el registro; nunca borra (desactivación reversible)."""
        self.conn.execute(
            "INSERT INTO business_capability (business_id, capability_id, enabled, changed_at, change_reason)"
            " VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT (business_id, capability_id) DO UPDATE SET"
            "   enabled = excluded.enabled, changed_at = excluded.changed_at,"
            "   change_reason = excluded.change_reason",
            (business_id, capability_id, int(enabled),
             datetime.now(timezone.utc).isoformat(), reason),
        )

    def get(self, business_id: int, capability_id: str) -> BusinessCapability | None:
        row = self.conn.execute(
            "SELECT * FROM business_capability WHERE business_id = ? AND capability_id = ?",
            (business_id, capability_id)).fetchone()
        if not row:
            return None
        return BusinessCapability(
            business_id=row["business_id"], capability_id=row["capability_id"],
            enabled=bool(row["enabled"]),
            changed_at=datetime.fromisoformat(row["changed_at"]),
            change_reason=row["change_reason"],
        )

    def is_enabled(self, business_id: int, capability_id: str) -> bool:
        row = self.get(business_id, capability_id)
        return bool(row and row.enabled)

    def list_for_business(self, business_id: int) -> list[BusinessCapability]:
        rows = self.conn.execute(
            "SELECT * FROM business_capability WHERE business_id = ? ORDER BY capability_id",
            (business_id,)).fetchall()
        return [BusinessCapability(r["business_id"], r["capability_id"], bool(r["enabled"]),
                                   datetime.fromisoformat(r["changed_at"]), r["change_reason"])
                for r in rows]
