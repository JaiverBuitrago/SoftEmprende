"""Repositorio de categorías (jerarquía simple vía parent_id, Fase 1 un árbol por negocio).

Comparte la conexión del UnitOfWork. Al borrar una categoría, la FK compuesta
(business_id, category_id) ON DELETE SET NULL desvincula los productos sin
romperlos (igual que baseline, ahora garantizado por la BD).
"""

from __future__ import annotations
from typing import TYPE_CHECKING, List, Optional

if TYPE_CHECKING:
    from app.core.models import Category


class SQLiteCategoryRepository:
    def __init__(self, conn):
        self.conn = conn

    def add(self, category: "Category") -> "Category":
        cur = self.conn.execute(
            "INSERT INTO category (business_id, tree_id, parent_id, code, name, sort_order, is_active)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (category.business_id, category.tree_id, category.parent_id, category.code,
             category.name, category.sort_order, int(category.is_active)),
        )
        category.id = cur.lastrowid
        return category

    def _from_row(self, row) -> "Category":
        from app.core.models import Category
        return Category(id=row["id"], business_id=row["business_id"], tree_id=row["tree_id"],
                        parent_id=row["parent_id"], code=row["code"], name=row["name"],
                        sort_order=row["sort_order"], is_active=bool(row["is_active"]))

    def get_by_id(self, business_id: int, category_id: int) -> Optional["Category"]:
        row = self.conn.execute(
            "SELECT * FROM category WHERE business_id = ? AND id = ?",
            (business_id, category_id)).fetchone()
        return self._from_row(row) if row else None

    def get_by_name(self, business_id: int, name: str) -> Optional["Category"]:
        row = self.conn.execute(
            "SELECT * FROM category WHERE business_id = ? AND name = ?",
            (business_id, name)).fetchone()
        return self._from_row(row) if row else None

    def list(self, business_id: int) -> List["Category"]:
        rows = self.conn.execute(
            "SELECT * FROM category WHERE business_id = ? ORDER BY sort_order, name",
            (business_id,)).fetchall()
        return [self._from_row(r) for r in rows]

    def update(self, category: "Category") -> "Category":
        self.conn.execute(
            "UPDATE category SET parent_id = ?, code = ?, name = ?, sort_order = ?, is_active = ?"
            " WHERE business_id = ? AND id = ?",
            (category.parent_id, category.code, category.name, category.sort_order,
             int(category.is_active), category.business_id, category.id),
        )
        return category

    def delete(self, business_id: int, category_id: int):
        # Primero mover hijos a raíz (parent_id = NULL) para evitar FK constraint
        self.conn.execute(
            "UPDATE category SET parent_id = NULL WHERE business_id = ? AND parent_id = ?",
            (business_id, category_id),
        )
        # Luego borrar la categoría (productos quedan con category_id = NULL por ON DELETE SET NULL)
        self.conn.execute(
            "DELETE FROM category WHERE business_id = ? AND id = ?",
            (business_id, category_id),
        )

    # ------------------------------ CTE RECURSIVA ------------------------------
    def get_tree(self, business_id: int) -> List["Category"]:
        """CTE recursiva: retorna todas las categorías en orden jerárquico (padres antes que hijos)."""
        rows = self.conn.execute("""
            WITH RECURSIVE cat_tree AS (
                -- Raíces (parent_id IS NULL)
                SELECT id, business_id, tree_id, parent_id, code, name, sort_order, is_active, 0 as level
                FROM category
                WHERE business_id = ? AND parent_id IS NULL
                UNION ALL
                -- Hijos recursivos
                SELECT c.id, c.business_id, c.tree_id, c.parent_id, c.code, c.name, c.sort_order, c.is_active, ct.level + 1
                FROM category c
                JOIN cat_tree ct ON c.parent_id = ct.id
                WHERE c.business_id = ?
            )
            SELECT * FROM cat_tree ORDER BY level, sort_order, name
        """, (business_id, business_id)).fetchall()
        return [self._from_row(r) for r in rows]

    def get_ancestors(self, business_id: int, category_id: int) -> List["Category"]:
        """CTE recursiva: ancestros de una categoría (padre inmediato primero)."""
        rows = self.conn.execute("""
            WITH RECURSIVE ancestors AS (
                SELECT id, business_id, tree_id, parent_id, code, name, sort_order, is_active, 1 as level
                FROM category
                WHERE business_id = ? AND id = ?
                UNION ALL
                SELECT c.id, c.business_id, c.tree_id, c.parent_id, c.code, c.name, c.sort_order, c.is_active, a.level + 1
                FROM category c
                JOIN ancestors a ON c.id = a.parent_id
                WHERE c.business_id = ?
            )
            SELECT * FROM ancestors WHERE level > 1 ORDER BY level
        """, (business_id, category_id, business_id)).fetchall()
        return [self._from_row(r) for r in rows]

    def get_descendants(self, business_id: int, category_id: int) -> List["Category"]:
        """CTE recursiva: todos los descendientes de una categoría."""
        rows = self.conn.execute("""
            WITH RECURSIVE descendants AS (
                SELECT id, business_id, tree_id, parent_id, code, name, sort_order, is_active, 1 as level
                FROM category
                WHERE business_id = ? AND parent_id = ?
                UNION ALL
                SELECT c.id, c.business_id, c.tree_id, c.parent_id, c.code, c.name, c.sort_order, c.is_active, d.level + 1
                FROM category c
                JOIN descendants d ON c.parent_id = d.id
                WHERE c.business_id = ?
            )
            SELECT * FROM descendants ORDER BY level, sort_order, name
        """, (business_id, category_id, business_id)).fetchall()
        return [self._from_row(r) for r in rows]

    def get_siblings(self, business_id: int, category_id: int) -> List["Category"]:
        """Hermanos: categorías con mismo padre (excluyendo la propia)."""
        cat = self.get_by_id(business_id, category_id)
        if not cat or cat.parent_id is None:
            return []
        rows = self.conn.execute(
            "SELECT * FROM category WHERE business_id = ? AND parent_id = ? AND id != ? ORDER BY sort_order, name",
            (business_id, cat.parent_id, category_id)
        ).fetchall()
        return [self._from_row(r) for r in rows]

    def get_path(self, business_id: int, category_id: int) -> str:
        """Retorna ruta como string 'Raíz > Hijo > Nieto'."""
        ancestors = self.get_ancestors(business_id, category_id)
        # ancestors viene padre inmediato primero, necesitamos invertir
        names = [a.name for a in reversed(ancestors)]
        cat = self.get_by_id(business_id, category_id)
        if cat:
            names.append(cat.name)
        return " > ".join(names)

    def get_depth(self, business_id: int, category_id: int) -> int:
        """Calcula profundidad de una categoría (raíz = 1)."""
        ancestors = self.get_ancestors(business_id, category_id)
        return len(ancestors) + 1

    def is_descendant_of(self, business_id: int, category_id: int, ancestor_id: int) -> bool:
        """Verifica si category_id es descendiente de ancestor_id."""
        if category_id == ancestor_id:
            return True
        current = self.get_by_id(business_id, category_id)
        while current and current.parent_id is not None:
            if current.parent_id == ancestor_id:
                return True
            current = self.get_by_id(business_id, current.parent_id)
        return False
