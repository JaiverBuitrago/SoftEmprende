"""Repositorio de ventas y detalles (comparte conexión del UnitOfWork).

La atomicidad venta+detalles+stock la gobierna UnitOfWork.transaction();
este repositorio sólo ejecuta sentencias dentro de esa conexión compartida.
"""

from datetime import datetime

from app.core.models import Sale, SaleItem


class SQLiteSaleRepository:
    def __init__(self, conn):
        self.conn = conn

    def add_sale(self, sale: Sale) -> Sale:
        cur = self.conn.execute(
            "INSERT INTO sale (business_id, date, total, currency, idempotency_key)"
            " VALUES (?, ?, ?, ?, ?)",
            (sale.business_id, sale.date.isoformat(), sale.total, sale.currency,
             sale.idempotency_key),
        )
        sale.id = cur.lastrowid
        return sale

    def add_item(self, item: SaleItem) -> SaleItem:
        cur = self.conn.execute(
            "INSERT INTO sale_item (business_id, sale_id, variant_id, sku_snapshot, description_snapshot,"
            " entered_quantity, entered_uom_id, conversion_factor_snapshot, stock_quantity, unit_price)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (item.business_id, item.sale_id, item.variant_id, item.sku_snapshot,
             item.description_snapshot, item.entered_quantity, item.entered_uom_id,
             item.conversion_factor_snapshot, item.stock_quantity, item.unit_price),
        )
        item.id = cur.lastrowid
        return item

    def update_total(self, business_id: int, sale_id: int, total: int):
        self.conn.execute(
            "UPDATE sale SET total = ? WHERE business_id = ? AND id = ?",
            (total, business_id, sale_id),
        )

    def _sale_from_row(self, row) -> Sale:
        return Sale(id=row["id"], business_id=row["business_id"],
                    date=datetime.fromisoformat(row["date"]), total=row["total"],
                    currency=row["currency"], idempotency_key=row["idempotency_key"])

    def get_sale(self, business_id: int, sale_id: int) -> Sale | None:
        row = self.conn.execute(
            "SELECT * FROM sale WHERE business_id = ? AND id = ?",
            (business_id, sale_id)).fetchone()
        return self._sale_from_row(row) if row else None

    def find_by_idempotency_key(self, business_id: int, key: str) -> Sale | None:
        row = self.conn.execute(
            "SELECT * FROM sale WHERE business_id = ? AND idempotency_key = ?",
            (business_id, key)).fetchone()
        return self._sale_from_row(row) if row else None

    def list_sales(self, business_id: int) -> list[Sale]:
        rows = self.conn.execute(
            "SELECT * FROM sale WHERE business_id = ? ORDER BY id", (business_id,)).fetchall()
        return [self._sale_from_row(r) for r in rows]

    def _item_from_row(self, row) -> SaleItem:
        return SaleItem(id=row["id"], business_id=row["business_id"], sale_id=row["sale_id"],
                        variant_id=row["variant_id"], sku_snapshot=row["sku_snapshot"],
                        description_snapshot=row["description_snapshot"],
                        entered_quantity=row["entered_quantity"],
                        entered_uom_id=row["entered_uom_id"],
                        conversion_factor_snapshot=row["conversion_factor_snapshot"],
                        stock_quantity=row["stock_quantity"], unit_price=row["unit_price"])

    def list_items(self, business_id: int, sale_id: int) -> list[SaleItem]:
        rows = self.conn.execute(
            "SELECT * FROM sale_item WHERE business_id = ? AND sale_id = ? ORDER BY id",
            (business_id, sale_id)).fetchall()
        return [self._item_from_row(r) for r in rows]

    def count_sales(self, business_id: int) -> int:
        return self.conn.execute(
            "SELECT COUNT(*) AS c FROM sale WHERE business_id = ?", (business_id,)).fetchone()["c"]

    def count_items(self, business_id: int) -> int:
        return self.conn.execute(
            "SELECT COUNT(*) AS c FROM sale_item WHERE business_id = ?", (business_id,)).fetchone()["c"]
