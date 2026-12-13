"""Pruebas para P2-02: Producto con variante predeterminada y variantes adicionales.

Criterios de aceptación:
1. create() crea producto + UNA variante predeterminada (is_default=1)
2. add_variant() permite agregar variantes adicionales al mismo producto
3. Solo una variante por producto puede tener is_default=1
4. Cambiar variante predeterminada: la anterior pasa a is_default=0
5. SKU único por negocio (constraint UNIQUE business_id, sku)
6. Precio y stock viven en la variante (no en el producto)
7. Ventas referencian siempre la variante (SKU snapshot)
8. Aislamiento por business_id en todas las operaciones
"""

import pytest
from app.core.migrations import migrate_db
from app.core.unit_of_work import UnitOfWork
from app.core.services.business_service import BusinessService
from app.core.services.capability_service import CapabilityService
from app.core.services.product_service import ProductService
from app.core.models import ProductVariant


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
def product_service(uow, business_id):
    return ProductService(uow, business_id)


@pytest.fixture
def product_service_fixture(uow, business_id):
    """Alias para compatibilidad con tests que usan product_service.business_id."""
    return ProductService(uow, business_id)


class TestCreateProductWithDefaultVariant:
    """create() debe crear producto + variante predeterminada."""

    def test_create_creates_product_and_default_variant(self, product_service):
        product = product_service.create(
            name="Coca Cola 1L", sku="COCA-1L", price_minor=350000, stock=10
        )
        assert product.id is not None
        assert product.name == "Coca Cola 1L"

        # Verificar variante predeterminada creada
        variant = product_service.repo.get_default_variant(product_service.business_id, product.id)
        assert variant is not None
        assert variant.sku == "COCA-1L"
        assert variant.default_price == 350000
        assert variant.stock == 10
        assert variant.is_default is True
        assert variant.is_active is True

    def test_create_with_category(self, product_service, uow):
        from app.core.services.category_service import CategoryService
        cat_svc = CategoryService(uow, product_service.business_id)
        cat = cat_svc.create(name="Bebidas")

        product = product_service.create(
            name="Coca Cola 1L", sku="COCA-1L", price_minor=350000, stock=10,
            category_id=cat.id
        )
        assert product.category_id == cat.id

    def test_create_rejects_empty_sku(self, product_service):
        with pytest.raises(ValueError, match="SKU no puede estar vacío"):
            product_service.create(name="Test", sku="", price_minor=1000)

    def test_create_rejects_duplicate_sku_same_business(self, product_service):
        product_service.create(name="Prod 1", sku="SKU-001", price_minor=1000, stock=5)
        with pytest.raises(ValueError, match="Ya existe un producto con SKU SKU-001"):
            product_service.create(name="Prod 2", sku="SKU-001", price_minor=2000, stock=3)

    def test_create_allows_same_sku_different_business(self, uow, business_id):
        from app.core.services.business_service import BusinessService
        from app.core.services.capability_service import CapabilityService

        bid2 = BusinessService(uow).create_business("Biz 2", "B2").id
        CapabilityService(uow, bid2).enable("inventory", reason="setup")

        svc1 = ProductService(uow, business_id)
        svc2 = ProductService(uow, bid2)

        svc1.create(name="Prod A", sku="SKU-001", price_minor=1000)
        svc2.create(name="Prod B", sku="SKU-001", price_minor=2000)  # Debe permitirse


class TestAddAdditionalVariants:
    """add_variant() para crear variantes adicionales."""

    def test_add_variant_creates_new_variant(self, product_service):
        product = product_service.create(name="Camisa", sku="CAM-M", price_minor=50000, stock=10)

        variant = product_service.add_variant(
            product_id=product.id, sku="CAM-L", price_minor=55000, stock=5
        )
        assert variant.id is not None
        assert variant.product_id == product.id
        assert variant.sku == "CAM-L"
        assert variant.default_price == 55000
        assert variant.stock == 5
        assert variant.is_default is False  # NO es predeterminada
        assert variant.is_active is True

    def test_add_multiple_variants(self, product_service):
        product = product_service.create(name="Zapato", sku="ZAP-40", price_minor=120000, stock=3)

        v1 = product_service.add_variant(product.id, "ZAP-41", 120000, 2)
        v2 = product_service.add_variant(product.id, "ZAP-42", 120000, 1)
        v3 = product_service.add_variant(product.id, "ZAP-43", 125000, 4)

        variants = product_service.repo.list_variants(product_service.business_id, product.id)
        assert len(variants) == 4  # 1 default + 3 adicionales

        skus = {v.sku for v in variants}
        assert skus == {"ZAP-40", "ZAP-41", "ZAP-42", "ZAP-43"}

    def test_add_variant_rejects_duplicate_sku(self, product_service):
        product = product_service.create(name="Test", sku="SKU-1", price_minor=1000)
        with pytest.raises(ValueError, match="Ya existe un producto con SKU SKU-1"):
            product_service.add_variant(product.id, "SKU-1", 2000, 5)

    def test_add_variant_rejects_nonexistent_product(self, product_service):
        with pytest.raises(ValueError, match="Product not found"):
            product_service.add_variant(99999, "SKU-NEW", 1000, 5)


class TestDefaultVariantManagement:
    """Gestión de variante predeterminada (solo una por producto)."""

    def test_only_one_default_per_product(self, product_service):
        product = product_service.create(name="Base", sku="BASE-1", price_minor=1000)
        # La creada por create() es default
        default = product_service.repo.get_default_variant(product_service.business_id, product.id)
        assert default.is_default is True

        # Agregar otra NO debe ser default
        v2 = product_service.add_variant(product.id, "BASE-2", 2000, 5)
        assert v2.is_default is False

        # Verificar que solo hay una default
        defaults = product_service.repo.list_variants(product_service.business_id, product.id)
        default_count = sum(1 for v in defaults if v.is_default)
        assert default_count == 1

    def test_set_default_variant_changes_previous(self, product_service):
        product = product_service.create(name="Prod", sku="SKU-1", price_minor=1000)
        v2 = product_service.add_variant(product.id, "SKU-2", 2000, 5)

        # Cambiar default a v2
        product_service.set_default_variant(product.id, v2.id)

        # Verificar
        new_default = product_service.repo.get_default_variant(product_service.business_id, product.id)
        assert new_default.id == v2.id
        assert new_default.is_default is True

        # La anterior ya no es default
        old_default = product_service.repo.get_variant(product_service.business_id, product.id)  # primer variant
        # Necesito obtener la primera por SKU original
        first = product_service.repo.get_variant_by_sku(product_service.business_id, "SKU-1")
        assert first.is_default is False

    def test_set_default_rejects_inactive_variant(self, product_service):
        product = product_service.create(name="Prod", sku="SKU-1", price_minor=1000)
        v2 = product_service.add_variant(product.id, "SKU-2", 2000, 5)

        # Desactivar v2 usando el servicio
        product_service.deactivate_variant(v2.id)

        with pytest.raises(ValueError, match="inactiva"):
            product_service.set_default_variant(product.id, v2.id)

    def test_set_default_rejects_other_product_variant(self, product_service):
        product1 = product_service.create(name="P1", sku="SKU-1", price_minor=1000)
        product2 = product_service.create(name="P2", sku="SKU-2", price_minor=2000)

        with pytest.raises(ValueError, match="no pertenece"):
            product_service.set_default_variant(product1.id, product2.id)


class TestVariantPriceAndStock:
    """Precio y stock viven en la variante."""

    def test_variant_has_independent_price_and_stock(self, product_service):
        product = product_service.create(name="Producto", sku="SKU-1", price_minor=10000, stock=10)
        v2 = product_service.add_variant(product.id, "SKU-2", 15000, 5)

        assert product_service.get_variant("SKU-1").default_price == 10000
        assert product_service.get_variant("SKU-1").stock == 10
        assert v2.default_price == 15000
        assert v2.stock == 5

    def test_update_variant_price_and_stock(self, product_service):
        product = product_service.create(name="Prod", sku="SKU-1", price_minor=1000, stock=10)

        # Actualizar precio y stock de la variante default
        variant = product_service.repo.get_default_variant(product_service.business_id, product.id)
        variant.default_price = 2000
        variant.stock = 20
        product_service.repo.update_variant(variant)

        updated = product_service.get_variant("SKU-1")
        assert updated.default_price == 2000
        assert updated.stock == 20

    def test_product_update_changes_default_variant(self, product_service):
        """update() del producto actualiza la variante predeterminada."""
        product = product_service.create(name="Original", sku="SKU-1", price_minor=1000, stock=5)

        product_service.update(product.id, price_minor=2000, stock=15)

        variant = product_service.repo.get_default_variant(product_service.business_id, product.id)
        assert variant.default_price == 2000
        assert variant.stock == 15


class TestVariantIsolation:
    """Aislamiento por business_id."""

    def test_variants_isolated_per_business(self, uow):
        from app.core.services.business_service import BusinessService
        from app.core.services.capability_service import CapabilityService

        bid1 = BusinessService(uow).create_business("Biz 1", "B1").id
        bid2 = BusinessService(uow).create_business("Biz 2", "B2").id
        CapabilityService(uow, bid1).enable("inventory", reason="setup")
        CapabilityService(uow, bid2).enable("inventory", reason="setup")

        svc1 = ProductService(uow, bid1)
        svc2 = ProductService(uow, bid2)

        p1 = svc1.create(name="Prod 1", sku="SHARED", price_minor=1000)
        p2 = svc2.create(name="Prod 2", sku="SHARED", price_minor=2000)  # Mismo SKU, distinto negocio

        v1 = svc1.get_variant("SHARED")
        v2 = svc2.get_variant("SHARED")
        assert v1.default_price == 1000
        assert v2.default_price == 2000
        assert v1.id != v2.id

    def test_list_variants_only_own_business(self, uow, business_id, product_service):
        from app.core.services.business_service import BusinessService
        from app.core.services.capability_service import CapabilityService

        bid2 = BusinessService(uow).create_business("Biz 2", "B2").id
        CapabilityService(uow, bid2).enable("inventory", reason="setup")
        svc2 = ProductService(uow, bid2)

        product_service.create(name="P1", sku="SKU-A", price_minor=1000)
        svc2.create(name="P2", sku="SKU-B", price_minor=2000)

        variants1 = product_service.repo.list_variants(business_id, product_service.get_all()[0].id)
        assert len(variants1) == 1
        assert variants1[0].sku == "SKU-A"


class TestVariantDeactivation:
    """Desactivación de variantes (borrado lógico)."""

    def test_deactivate_variant_keeps_history(self, product_service):
        product = product_service.create(name="Prod", sku="SKU-1", price_minor=1000)
        variant_id = product_service.repo.get_default_variant(product_service.business_id, product.id).id

        # Desactivar usando el servicio
        product_service.deactivate_variant(variant_id)

        # La variante inactiva no debe aparecer en get_variant_by_sku (filtra is_active=1)
        with pytest.raises(ValueError, match="No existe variante"):
            product_service.get_variant("SKU-1")

        # Pero sigue existiendo en BD (borrado lógico)
        variant_in_db = product_service.repo.get_variant(product_service.business_id, variant_id)
        assert variant_in_db is not None
        assert variant_in_db.is_active is False

    def test_activate_variant_restores_it(self, product_service):
        product = product_service.create(name="Prod", sku="SKU-1", price_minor=1000)
        variant_id = product_service.repo.get_default_variant(product_service.business_id, product.id).id

        product_service.deactivate_variant(variant_id)
        product_service.activate_variant(variant_id)

        # Debe volver a aparecer
        variant = product_service.get_variant("SKU-1")
        assert variant.is_active is True


if __name__ == "__main__":
    pytest.main([__file__, "-v"])