"""Pruebas para P2-04: Categorías Jerárquicas (parent_id + CTE recursiva).

Criterios de aceptación:
1. Categorías forman árbol por negocio (tree_id = business_id)
2. parent_id permite jerarquía multinivel
3. CTE recursiva para obtener árbol completo, ancestros, descendientes
4. Validación max_depth desde configuración catalog.max_category_depth (default 5)
5. No ciclos en jerarquía (validar al mover/crear)
6. Al borrar categoría: productos quedan con category_id = NULL (FK ON DELETE SET NULL)
7. Aislamiento por business_id
8. sort_order para ordenamiento hermanos
"""

import pytest
from app.core.migrations import migrate_db
from app.core.unit_of_work import UnitOfWork
from app.core.services.business_service import BusinessService
from app.core.services.capability_service import CapabilityService
from app.core.services.category_service import CategoryService
from app.core.services.configuration_service import ConfigurationService


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "test.db"
    migrate_db(path, backup=False)
    return path


@pytest.fixture
def uow(db_path):
    uow = UnitOfWork(db_path)
    yield uow
    uow.close()


@pytest.fixture
def business_id(uow):
    bid = BusinessService(uow).create_business("Test Biz", "Test").id
    CapabilityService(uow, bid).enable("inventory", reason="setup")
    return bid


@pytest.fixture
def cat_service(uow, business_id):
    return CategoryService(uow, business_id)


@pytest.fixture
def config_service(uow, business_id):
    return ConfigurationService(uow, business_id)


class TestCategoryHierarchyBasics:
    """Operaciones básicas de jerarquía."""

    def test_create_root_category(self, cat_service):
        cat = cat_service.create(name="Bebidas")
        assert cat.id is not None
        assert cat.name == "Bebidas"
        assert cat.parent_id is None
        assert cat.tree_id == cat_service.business_id

    def test_create_child_category(self, cat_service):
        parent = cat_service.create(name="Bebidas")
        child = cat_service.create(name="Gaseosas", parent_id=parent.id)
        assert child.parent_id == parent.id
        assert child.tree_id == cat_service.business_id

    def test_create_grandchild_category(self, cat_service):
        root = cat_service.create(name="Alimentos")
        child = cat_service.create(name="Snacks", parent_id=root.id)
        grandchild = cat_service.create(name="Papas", parent_id=child.id)
        assert grandchild.parent_id == child.id

    def test_rejects_empty_name(self, cat_service):
        with pytest.raises(ValueError, match="no puede estar vacío"):
            cat_service.create(name="  ")

    def test_rejects_duplicate_name_same_business(self, cat_service):
        cat_service.create(name="Bebidas")
        with pytest.raises(ValueError, match="Ya existe"):
            cat_service.create(name="Bebidas")

    def test_allows_same_name_different_business(self, uow):
        from app.core.services.business_service import BusinessService
        from app.core.services.capability_service import CapabilityService
        
        bid1 = BusinessService(uow).create_business("Biz 1", "B1").id
        bid2 = BusinessService(uow).create_business("Biz 2", "B2").id
        CapabilityService(uow, bid1).enable("inventory", reason="setup")
        CapabilityService(uow, bid2).enable("inventory", reason="setup")

        svc1 = CategoryService(uow, bid1)
        svc2 = CategoryService(uow, bid2)

        svc1.create(name="Bebidas")
        svc2.create(name="Bebidas")  # Debe permitirse

    def test_rejects_nonexistent_parent(self, cat_service):
        with pytest.raises(ValueError, match="padre no existe"):
            cat_service.create(name="Hijo", parent_id=99999)

    def test_sort_order_default_zero(self, cat_service):
        cat = cat_service.create(name="Test")
        assert cat.sort_order == 0

    def test_custom_sort_order(self, cat_service):
        cat = cat_service.create(name="Test", code="TST")
        cat.sort_order = 5
        cat_service.category_repo.update(cat)
        
        updated = cat_service.category_repo.get_by_id(cat_service.business_id, cat.id)
        assert updated.sort_order == 5


class TestCategoryTreeCTE:
    """CTE recursiva para árbol, ancestros, descendientes."""

    def test_get_full_tree(self, cat_service):
        """get_tree() retorna todas las categorías en orden jerárquico."""
        root = cat_service.create(name="Raíz")
        c1 = cat_service.create(name="Hijo 1", parent_id=root.id)
        c2 = cat_service.create(name="Hijo 2", parent_id=root.id)
        gc1 = cat_service.create(name="Nieto 1", parent_id=c1.id)

        tree = cat_service.get_tree()
        assert len(tree) == 4
        # Verificar que padres vienen antes que hijos
        ids = [c.id for c in tree]
        assert ids.index(root.id) < ids.index(c1.id)
        assert ids.index(c1.id) < ids.index(gc1.id)

    def test_get_ancestors(self, cat_service):
        """get_ancestors() retorna camino a la raíz."""
        root = cat_service.create(name="Raíz")
        c1 = cat_service.create(name="Hijo", parent_id=root.id)
        gc1 = cat_service.create(name="Nieto", parent_id=c1.id)

        ancestors = cat_service.get_ancestors(gc1.id)
        assert len(ancestors) == 2
        assert ancestors[0].id == c1.id  # padre inmediato primero
        assert ancestors[1].id == root.id

    def test_get_descendants(self, cat_service):
        """get_descendants() retorna todos los descendientes."""
        root = cat_service.create(name="Raíz")
        c1 = cat_service.create(name="Hijo 1", parent_id=root.id)
        c2 = cat_service.create(name="Hijo 2", parent_id=root.id)
        gc1 = cat_service.create(name="Nieto", parent_id=c1.id)

        descendants = cat_service.get_descendants(root.id)
        assert len(descendants) == 3
        desc_ids = {c.id for c in descendants}
        assert desc_ids == {c1.id, c2.id, gc1.id}

    def test_get_siblings(self, cat_service):
        """get_siblings() retorna hermanos (mismo padre)."""
        parent = cat_service.create(name="Padre")
        c1 = cat_service.create(name="Hijo 1", parent_id=parent.id)
        c2 = cat_service.create(name="Hijo 2", parent_id=parent.id)
        c3 = cat_service.create(name="Hijo 3", parent_id=parent.id)

        siblings = cat_service.get_siblings(c1.id)
        assert len(siblings) == 2
        sib_ids = {c.id for c in siblings}
        assert sib_ids == {c2.id, c3.id}

    def test_get_path_string(self, cat_service):
        """get_path() retorna string 'Raíz > Hijo > Nieto'."""
        root = cat_service.create(name="Bebidas")
        c1 = cat_service.create(name="Gaseosas", parent_id=root.id)
        gc1 = cat_service.create(name="Cola", parent_id=c1.id)

        path = cat_service.get_path(gc1.id)
        assert path == "Bebidas > Gaseosas > Cola"

    def test_root_category_ancestors_empty(self, cat_service):
        """Raíz no tiene ancestros."""
        root = cat_service.create(name="Raíz")
        ancestors = cat_service.get_ancestors(root.id)
        assert ancestors == []

    def test_root_category_descendants(self, cat_service):
        """Raíz tiene todos como descendientes."""
        root = cat_service.create(name="Raíz")
        c1 = cat_service.create(name="Hijo", parent_id=root.id)
        gc1 = cat_service.create(name="Nieto", parent_id=c1.id)

        descendants = cat_service.get_descendants(root.id)
        assert len(descendants) == 2


class TestMaxDepthValidation:
    """Validación de profundidad máxima desde configuración."""

    def test_default_max_depth_5(self, cat_service, config_service):
        """Por defecto max_category_depth = 5."""
        setting = config_service.get_setting("catalog.max_category_depth")
        assert setting["value"] == 5

    def test_create_within_max_depth(self, cat_service):
        """Crear hasta profundidad 5 debe funcionar."""
        # Profundidad 1 (raíz)
        c1 = cat_service.create(name="Nivel 1")
        # Profundidad 2
        c2 = cat_service.create(name="Nivel 2", parent_id=c1.id)
        # Profundidad 3
        c3 = cat_service.create(name="Nivel 3", parent_id=c2.id)
        # Profundidad 4
        c4 = cat_service.create(name="Nivel 4", parent_id=c3.id)
        # Profundidad 5
        c5 = cat_service.create(name="Nivel 5", parent_id=c4.id)
        assert c5.id is not None

    def test_rejects_beyond_max_depth(self, cat_service):
        """Crear profundidad 6 debe fallar con max_depth=5."""
        c1 = cat_service.create(name="Nivel 1")
        c2 = cat_service.create(name="Nivel 2", parent_id=c1.id)
        c3 = cat_service.create(name="Nivel 3", parent_id=c2.id)
        c4 = cat_service.create(name="Nivel 4", parent_id=c3.id)
        c5 = cat_service.create(name="Nivel 5", parent_id=c4.id)
        
        with pytest.raises(ValueError, match="Profundidad|profundidad|max|depth|excedida"):
            cat_service.create(name="Nivel 6", parent_id=c5.id)

    def test_custom_max_depth(self, cat_service, config_service):
        """Cambiar max_depth permite más o menos niveles."""
        config_service.set_setting("catalog.max_category_depth", 3, updated_by="admin")
        
        c1 = cat_service.create(name="Nivel 1")
        c2 = cat_service.create(name="Nivel 2", parent_id=c1.id)
        c3 = cat_service.create(name="Nivel 3", parent_id=c2.id)
        
        with pytest.raises(ValueError):
            cat_service.create(name="Nivel 4", parent_id=c3.id)


class TestNoCycles:
    """Validación anti-ciclos en jerarquía."""

    def test_rejects_self_parent(self, cat_service):
        """Una categoría no puede ser su propio padre."""
        cat = cat_service.create(name="Test")
        with pytest.raises(ValueError, match="ciclo|propio|mismo"):
            cat_service.move_category(cat.id, cat.id)

    def test_rejects_descendant_as_parent(self, cat_service):
        """No se puede mover un padre bajo su descendiente."""
        root = cat_service.create(name="Raíz")
        child = cat_service.create(name="Hijo", parent_id=root.id)
        grandchild = cat_service.create(name="Nieto", parent_id=child.id)
        
        # Intentar mover root bajo grandchild -> crearía ciclo
        with pytest.raises(ValueError, match="ciclo|descendiente"):
            cat_service.move_category(root.id, grandchild.id)

    def test_rejects_moving_under_own_descendant_via_grandchild(self, cat_service):
        """Mover abuelo bajo nieto crea ciclo."""
        a = cat_service.create(name="A")
        b = cat_service.create(name="B", parent_id=a.id)
        c = cat_service.create(name="C", parent_id=b.id)
        
        with pytest.raises(ValueError):
            cat_service.move_category(a.id, c.id)

    def test_allows_moving_to_sibling(self, cat_service):
        """Mover a hermano debe funcionar."""
        parent = cat_service.create(name="Padre")
        c1 = cat_service.create(name="Hijo 1", parent_id=parent.id)
        c2 = cat_service.create(name="Hijo 2", parent_id=parent.id)
        
        # Mover c1 para que sea hijo de c2 (ya no es descendiente de c1)
        cat_service.move_category(c1.id, c2.id)
        assert cat_service.category_repo.get_by_id(cat_service.business_id, c1.id).parent_id == c2.id


class TestMoveCategory:
    """Mover categorías (cambiar parent_id)."""

    def test_move_category_changes_parent(self, cat_service):
        old_parent = cat_service.create(name="Padre Viejo")
        new_parent = cat_service.create(name="Padre Nuevo")
        child = cat_service.create(name="Hijo", parent_id=old_parent.id)

        cat_service.move_category(child.id, new_parent.id)
        
        updated = cat_service.category_repo.get_by_id(cat_service.business_id, child.id)
        assert updated.parent_id == new_parent.id

    def test_move_category_to_root(self, cat_service):
        """Mover a raíz (parent_id = None)."""
        parent = cat_service.create(name="Padre")
        child = cat_service.create(name="Hijo", parent_id=parent.id)

        cat_service.move_category(child.id, None)
        
        updated = cat_service.category_repo.get_by_id(cat_service.business_id, child.id)
        assert updated.parent_id is None

    def test_move_subtree_moves_children_too(self, cat_service):
        """Mover una rama mueve toda la subrama."""
        root = cat_service.create(name="Raíz")
        parent = cat_service.create(name="Padre", parent_id=root.id)
        child = cat_service.create(name="Hijo", parent_id=parent.id)
        grandchild = cat_service.create(name="Nieto", parent_id=child.id)

        new_parent = cat_service.create(name="Nuevo Padre")
        cat_service.move_category(parent.id, new_parent.id)

        # Verificar que parent y sus descendientes se movieron
        moved_parent = cat_service.category_repo.get_by_id(cat_service.business_id, parent.id)
        assert moved_parent.parent_id == new_parent.id
        
        moved_child = cat_service.category_repo.get_by_id(cat_service.business_id, child.id)
        assert moved_child.parent_id == parent.id  # estructura interna se mantiene


class TestDeleteCategory:
    """Borrado de categoría (productos quedan con NULL)."""

    def test_delete_category_sets_products_null(self, uow, business_id, cat_service):
        from app.core.services.product_service import ProductService
        
        prod_svc = ProductService(uow, business_id)
        cat = cat_service.create(name="Test Cat")
        prod = prod_svc.create(name="Prod", sku="SKU-1", price_minor=1000, category_id=cat.id)

        cat_service.delete_category(cat.id)

        # Producto debe seguir existiendo pero con category_id = NULL
        updated = prod_svc.get(prod.id)
        assert updated.category_id is None

    def test_delete_category_with_children(self, cat_service):
        """Borrar categoría con hijos: los hijos pasan a raíz (parent_id = NULL)."""
        parent = cat_service.create(name="Padre")
        child = cat_service.create(name="Hijo", parent_id=parent.id)

        cat_service.delete_category(parent.id)

        # Hijo debe quedar en raíz
        updated = cat_service.category_repo.get_by_id(cat_service.business_id, child.id)
        assert updated.parent_id is None


class TestCategoryIsolation:
    """Aislamiento por business_id."""

    def test_tree_isolated_per_business(self, uow):
        from app.core.services.business_service import BusinessService
        from app.core.services.capability_service import CapabilityService

        bid1 = BusinessService(uow).create_business("Biz 1", "B1").id
        bid2 = BusinessService(uow).create_business("Biz 2", "B2").id
        CapabilityService(uow, bid1).enable("inventory", reason="setup")
        CapabilityService(uow, bid2).enable("inventory", reason="setup")

        svc1 = CategoryService(uow, bid1)
        svc2 = CategoryService(uow, bid2)

        root1 = svc1.create(name="Raíz 1")
        child1 = svc1.create(name="Hijo 1", parent_id=root1.id)

        root2 = svc2.create(name="Raíz 2")
        child2 = svc2.create(name="Hijo 2", parent_id=root2.id)

        tree1 = svc1.get_tree()
        tree2 = svc2.get_tree()
        
        assert len(tree1) == 2
        assert len(tree2) == 2
        assert tree1[0].name == "Raíz 1"
        assert tree2[0].name == "Raíz 2"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])