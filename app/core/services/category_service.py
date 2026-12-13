"""Servicio de categorías (árbol por negocio vía parent_id en Fase 1).

Corrige el defecto E1 de baseline (rename usaba un método inexistente):
aquí rename_category usa category_repo.update.
Al borrar, la FK compuesta ON DELETE SET NULL desvincula los productos.
"""

from app.core.models import Category


class CategoryService:
    def __init__(self, uow, business_id: int):
        self.uow = uow
        self.business_id = business_id
        self.category_repo = uow.category
        self.product_repo = uow.product

    def create(self, name: str, parent_id: int | None = None, code: str | None = None) -> Category:
        name = name.strip()
        if not name:
            raise ValueError("El nombre de la categoría no puede estar vacío")
        if self.category_repo.get_by_name(self.business_id, name):
            raise ValueError("Ya existe una categoría con ese nombre")
        if parent_id is not None and not self.category_repo.get_by_id(self.business_id, parent_id):
            raise ValueError("La categoría padre no existe en este negocio")
        with self.uow.transaction():
            return self.category_repo.add(Category(
                business_id=self.business_id, tree_id=self.business_id,
                parent_id=parent_id, code=code, name=name))

    def list_categories(self) -> list[Category]:
        return self.category_repo.list(self.business_id)

    def rename_category(self, category_id: int, new_name: str) -> Category:
        new_name = new_name.strip()
        if not new_name:
            raise ValueError("El nombre no puede estar vacío")
        existing = self.category_repo.get_by_name(self.business_id, new_name)
        if existing and existing.id != category_id:
            raise ValueError("Ya existe otra categoría con ese nombre")
        with self.uow.transaction():
            category = self.category_repo.get_by_id(self.business_id, category_id)
            if category is None:
                raise ValueError("Categoría no encontrada")
            category.name = new_name
            return self.category_repo.update(category)

    def delete_category(self, category_id: int):
        """Elimina la categoría; los productos quedan con category_id = NULL
        por ON DELETE SET NULL (no se rompe el producto)."""
        with self.uow.transaction():
            self.category_repo.delete(self.business_id, category_id)

    def get_products(self, category_id: int):
        return self.product_repo.list_by_category(self.business_id, category_id)

    def add_product_to_category(self, product_id: int, category_id: int):
        if not self.category_repo.get_by_id(self.business_id, category_id):
            raise ValueError("La categoría no existe en este negocio")
        self.product_repo.update_product_category(self.business_id, product_id, category_id)

    def remove_product_from_category(self, product_id: int):
        self.product_repo.update_product_category(self.business_id, product_id, None)
