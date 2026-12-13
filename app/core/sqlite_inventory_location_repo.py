"""Repositorio de ubicaciones de inventario (Fase 3, Sprint 1: P3-01).

Comparte la conexión del UnitOfWork. Aislamiento por business_id.
"""

from app.core.models import InventoryLocation


class SQLiteInventoryLocationRepository:
    def __init__(self, conn):
        self.conn = conn

    def add(self, location: InventoryLocation) -> InventoryLocation:
        cur = self.conn.execute(
            "INSERT INTO inventory_location (business_id, name, code, address, is_active)"
            " VALUES (?, ?, ?, ?, ?)",
            (location.business_id, location.name, location.code, location.address, int(location.is_active)),
        )
        location.id = cur.lastrowid
        return location

    def _from_row(self, row) -> InventoryLocation:
        return InventoryLocation(
            id=row["id"],
            business_id=row["business_id"],
            name=row["name"],
            code=row["code"],
            address=row["address"],
            is_active=bool(row["is_active"]),
        )

    def get_by_id(self, business_id: int, location_id: int) -> InventoryLocation | None:
        row = self.conn.execute(
            "SELECT * FROM inventory_location WHERE business_id = ? AND id = ?",
            (business_id, location_id),
        ).fetchone()
        return self._from_row(row) if row else None

    def get_by_code(self, business_id: int, code: str) -> InventoryLocation | None:
        row = self.conn.execute(
            "SELECT * FROM inventory_location WHERE business_id = ? AND code = ?",
            (business_id, code),
        ).fetchone()
        return self._from_row(row) if row else None

    def get_by_name(self, business_id: int, name: str) -> InventoryLocation | None:
        row = self.conn.execute(
            "SELECT * FROM inventory_location WHERE business_id = ? AND name = ?",
            (business_id, name),
        ).fetchone()
        return self._from_row(row) if row else None

    def list(self, business_id: int, active_only: bool = True) -> list[InventoryLocation]:
        sql = "SELECT * FROM inventory_location WHERE business_id = ?"
        params = [business_id]
        if active_only:
            sql += " AND is_active = 1"
        sql += " ORDER BY name"
        rows = self.conn.execute(sql, params).fetchall()
        return [self._from_row(r) for r in rows]

    def update(self, location: InventoryLocation) -> InventoryLocation:
        self.conn.execute(
            "UPDATE inventory_location SET name = ?, code = ?, address = ?, is_active = ?"
            " WHERE business_id = ? AND id = ?",
            (location.name, location.code, location.address, int(location.is_active),
             location.business_id, location.id),
        )
        return location

    def set_active(self, business_id: int, location_id: int, active: bool):
        """Borrado lógico reversible: is_active=0/1."""
        self.conn.execute(
            "UPDATE inventory_location SET is_active = ? WHERE business_id = ? AND id = ?",
            (int(active), business_id, location_id),
        )

    def get_default_location(self, business_id: int) -> InventoryLocation | None:
        """Obtiene la ubicación por defecto (code='PRINCIPAL')."""
        row = self.conn.execute(
            "SELECT * FROM inventory_location WHERE business_id = ? AND code = 'PRINCIPAL' AND is_active = 1",
            (business_id,),
        ).fetchone()
        return self._from_row(row) if row else None