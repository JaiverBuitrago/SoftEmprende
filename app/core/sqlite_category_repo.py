"""Repositorio de categorías (jerarquía simple vía parent_id, Fase 1 un árbol por negocio).

Comparte la conexión del UnitOfWork. Al borrar una categoría, la FK compuesta
(business_id, category_id) ON DELETE SET NULL desvincula los productos sin
romperlos (igual que baseline, ahora garantizado por la BD).
"""

from app.core.models import Category


class SQLiteCategoryRepository:
    def __init__(self, conn):
        self.conn = conn

    def add(self, category: Category) -> Category:
        cur = self.conn.execute(
            "INSERT INTO category (business_id, tree_id, parent_id, code, name, sort_order, is_active)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (category.business_id, category.tree_id, category.parent_id, category.code,
             category.name, category.sort_order, int(category.is_active)),
        )
        category.id = cur.lastrowid
        return category

    def _from_row(self, row) -> Category:
        return Category(id=row["id"], business_id=row["business_id"], tree_id=row["tree_id"],
                        parent_id=row["parent_id"], code=row["code"], name=row["name"],
                        sort_order=row["sort_order"], is_active=bool(row["is_active"]))

    def get_by_id(self, business_id: int, category_id: int) -> Category | None:
        row = self.conn.execute(
            "SELECT * FROM category WHERE business_id = ? AND id = ?",
            (business_id, category_id)).fetchone()
        return self._from_row(row) if row else None

    def get_by_name(self, business_id: int, name: str) -> Category | None:
        row = self.conn.execute(
            "SELECT * FROM category WHERE business_id = ? AND name = ?",
            (business_id, name)).fetchone()
        return self._from_row(row) if row else None

    def list(self, business_id: int) -> list[Category]:
        rows = self.conn.execute(
            "SELECT * FROM category WHERE business_id = ? ORDER BY sort_order, name",
            (business_id,)).fetchall()
        return [self._from_row(r) for r in rows]

    def update(self, category: Category) -> Category:
        self.conn.execute(
            "UPDATE category SET parent_id = ?, code = ?, name = ?, sort_order = ?, is_active = ?"
            " WHERE business_id = ? AND id = ?",
            (category.parent_id, category.code, category.name, category.sort_order,
             int(category.is_active), category.business_id, category.id),
        )
        return category

    def delete(self, business_id: int, category_id: int):
        # Los productos quedan con category_id = NULL por ON DELETE SET NULL (FK compuesta)
        self.conn.execute(
            "DELETE FROM category WHERE business_id = ? AND id = ?",
            (business_id, category_id),
        )
