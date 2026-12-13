"""Repositorio de Business. Comparte la conexión del UnitOfWork (sin commit propio)."""

from datetime import datetime, timezone

from app.core.models import Business


class SQLiteBusinessRepository:
    def __init__(self, conn):
        self.conn = conn

    def add(self, business: Business) -> Business:
        if business.created_at is None:
            business.created_at = datetime.now(timezone.utc)
        cur = self.conn.execute(
            "INSERT INTO business (legal_name, display_name, base_currency, timezone, is_active, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (business.legal_name, business.display_name, business.base_currency,
             business.timezone, int(business.is_active), business.created_at.isoformat()),
        )
        business.id = cur.lastrowid
        return business

    def _row_to_model(self, row) -> Business:
        return Business(
            id=row["id"], legal_name=row["legal_name"], display_name=row["display_name"],
            base_currency=row["base_currency"], timezone=row["timezone"],
            is_active=bool(row["is_active"]),
            created_at=datetime.fromisoformat(row["created_at"]),
        )

    def get(self, business_id: int) -> Business | None:
        row = self.conn.execute("SELECT * FROM business WHERE id = ?", (business_id,)).fetchone()
        return self._row_to_model(row) if row else None

    def list(self) -> list[Business]:
        rows = self.conn.execute("SELECT * FROM business ORDER BY id").fetchall()
        return [self._row_to_model(r) for r in rows]

    def set_active(self, business_id: int, active: bool) -> None:
        self.conn.execute("UPDATE business SET is_active = ? WHERE id = ?",
                          (int(active), business_id))
