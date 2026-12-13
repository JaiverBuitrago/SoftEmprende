"""Servicio de categorías (árbol por negocio vía parent_id + CTE recursiva).

Soporta jerarquía multinivel con validación de max_depth desde configuración.
Al borrar, la FK compuesta ON DELETE SET NULL desvincula los productos.
"""

from app.core.models import Category


class CategoryService:
    def __init__(self, uow, business_id: int):
        self.uow = uow
        self.business_id = business_id
        self.category_repo = uow.category
        self.product_repo = uow.product

    # ------------------------------ CREATE / VALIDACIÓN ------------------------------
    def create(self, name: str, parent_id: int | None = None, code: str | None = None) -> Category:
        name = name.strip()
        if not name:
            raise ValueError("El nombre de la categoría no puede estar vacío")
        if self.category_repo.get_by_name(self.business_id, name):
            raise ValueError("Ya existe una categoría con ese nombre")
        if parent_id is not None:
            parent = self.category_repo.get_by_id(self.business_id, parent_id)
            if not parent:
                raise ValueError("La categoría padre no existe en este negocio")
            # Validar profundidad máxima
            self._validate_max_depth(parent_id)

        with self.uow.transaction():
            return self.category_repo.add(Category(
                business_id=self.business_id, tree_id=self.business_id,
                parent_id=parent_id, code=code, name=name))

    def _validate_max_depth(self, parent_id: int):
        """Valida que agregar un hijo a parent_id no exceda max_depth."""
        # Obtener max_depth de configuración (default 5)
        max_depth = 5
        try:
            from app.core.services.configuration_service import ConfigurationService
            config_svc = ConfigurationService(self.uow, self.business_id)
            setting = config_svc.get_setting("catalog.max_category_depth")
            if setting and setting["value"] is not None:
                max_depth = int(setting["value"])
        except Exception:
            pass  # Usar default 5

        current_depth = self.category_repo.get_depth(self.business_id, parent_id)
        if current_depth + 1 > max_depth:
            raise ValueError(f"Profundidad máxima excedida ({max_depth} niveles)")

    # ------------------------------ TREE QUERIES (CTE) ------------------------------
    def get_tree(self) -> list[Category]:
        """Retorna árbol completo en orden jerárquico."""
        return self.category_repo.get_tree(self.business_id)

    def get_ancestors(self, category_id: int) -> list[Category]:
        """Retorna ancestros (padre inmediato primero)."""
        return self.category_repo.get_ancestors(self.business_id, category_id)

    def get_descendants(self, category_id: int) -> list[Category]:
        """Retorna todos los descendientes."""
        return self.category_repo.get_descendants(self.business_id, category_id)

    def get_siblings(self, category_id: int) -> list[Category]:
        """Retorna hermanos (mismo padre)."""
        return self.category_repo.get_siblings(self.business_id, category_id)

    def get_path(self, category_id: int) -> str:
        """Retorna path string 'Raíz > Hijo > Nieto'."""
        return self.category_repo.get_path(self.business_id, category_id)

    # ------------------------------ MOVE / REORGANIZE ------------------------------
    def move_category(self, category_id: int, new_parent_id: int | None):
        """Cambia el padre de una categoría.
        
        Valida:
        - Categoría existe
        - Nuevo padre existe (si no es None)
        - No se crea ciclo (categoría no puede ser padre de sí misma ni de sus ancestros)
        - No excede max_depth
        """
        with self.uow.transaction():
            cat = self.category_repo.get_by_id(self.business_id, category_id)
            if not cat:
                raise ValueError("Categoría no encontrada")

            # No mover a sí mismo
            if category_id == new_parent_id:
                raise ValueError("Una categoría no puede ser su propio padre")

            # Validar nuevo padre
            if new_parent_id is not None:
                new_parent = self.category_repo.get_by_id(self.business_id, new_parent_id)
                if not new_parent:
                    raise ValueError("La categoría padre destino no existe")
                
                # Detectar ciclo: nuevo padre no puede ser descendiente de la categoría
                if self.category_repo.is_descendant_of(self.business_id, new_parent_id, category_id):
                    raise ValueError("No se puede mover: crearía un ciclo en la jerarquía")
                
                # Validar max_depth
                self._validate_max_depth(new_parent_id)

            # Actualizar parent_id
            cat.parent_id = new_parent_id
            self.category_repo.update(cat)

    # ------------------------------ DELETE ------------------------------
    def delete_category(self, category_id: int):
        """Elimina la categoría; los productos quedan con category_id = NULL.
        
        Los hijos de la categoría pasan a raíz (parent_id = NULL).
        """
        with self.uow.transaction():
            self.category_repo.delete(self.business_id, category_id)

    # ------------------------------ PRODUCTS ------------------------------
    def get_products(self, category_id: int):
        return self.product_repo.list_by_category(self.business_id, category_id)

    def add_product_to_category(self, product_id: int, category_id: int):
        if not self.category_repo.get_by_id(self.business_id, category_id):
            raise ValueError("La categoría no existe en este negocio")
        self.product_repo.update_product_category(self.business_id, product_id, category_id)

    def remove_product_from_category(self, product_id: int):
        self.product_repo.update_product_category(self.business_id, product_id, None)
