"""Tarea 1.3/1.7: FK respetadas (no huérfanos) en cada conexión.

- PRAGMA foreign_keys=ON en cada conexión (ver también test_environment.py).
- sale_items.product/variant sin FK en baseline ahora está cubierto por la FK
  compuesta (business_id, variant_id) -> product_variant(business_id, id).
- products.category_id -> category (ON DELETE SET NULL).
- Borrar una variante referenciada por una venta queda bloqueado (RESTRICT):
  el historial de ventas no genera huérfanos.
"""

import sqlite3

import pytest

from app.core.scales import to_minor_units
from app.core.services.product_service import ProductService


def test_foreign_keys_pragma_on(uow):
    assert uow.conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_sale_item_cannot_reference_variant_of_other_business(uow, stocked_product, business_b_id):
    """FK compuesta: una venta del negocio A no puede referenciar la variante de B."""
    ps_b = ProductService(uow, business_b_id)
    ps_b.create(name="Producto B", sku="B-1", price_minor=to_minor_units(100), stock=10)
    variant_b = ps_b.get_variant("B-1")

    # Inserción directa cruzada: debe fallar por la FK compuesta
    from datetime import datetime, timezone
    from app.core.models import Sale
    with uow.transaction():
        sale = uow.sale.add_sale(Sale(business_id=stocked_product,
                                       date=datetime.now(timezone.utc),
                                       total=0, currency="COP"))
        with pytest.raises(sqlite3.IntegrityError):
            uow.conn.execute(
                "INSERT INTO sale_item (business_id, sale_id, variant_id, sku_snapshot,"
                " description_snapshot, entered_quantity, entered_uom_id,"
                " conversion_factor_snapshot, stock_quantity, unit_price)"
                " VALUES (?, ?, ?, 'x', 'x', 1, NULL, 1, 1, 100)",
                (stocked_product, sale.id, variant_b.id),  # variant_id pertenece a B
            )


def test_sale_item_cannot_reference_nonexistent_variant(uow, stocked_product):
    from datetime import datetime, timezone
    from app.core.models import Sale
    with uow.transaction():
        sale = uow.sale.add_sale(Sale(business_id=stocked_product,
                                       date=datetime.now(timezone.utc),
                                       total=0, currency="COP"))
        with pytest.raises(sqlite3.IntegrityError):
            uow.conn.execute(
                "INSERT INTO sale_item (business_id, sale_id, variant_id, sku_snapshot,"
                " description_snapshot, entered_quantity, entered_uom_id,"
                " conversion_factor_snapshot, stock_quantity, unit_price)"
                " VALUES (?, ?, 999999, 'x', 'x', 1, NULL, 1, 1, 100)",
                (stocked_product, sale.id),
            )


def test_delete_referenced_variant_is_restricted(uow, sale_service, stocked_product):
    """No se puede borrar (hard) una variante con ventas: RESTRICT preserva historial."""
    result = sale_service.create_sale([{"sku": "COCA-1L", "quantity": 1}])
    variant = uow.product.get_variant_by_sku(stocked_product, "COCA-1L")
    with uow.transaction():
        with pytest.raises(sqlite3.IntegrityError):
            uow.conn.execute(
                "DELETE FROM product_variant WHERE business_id = ? AND id = ?",
                (stocked_product, variant.id))
    # el borrado lógico sí es viable y conserva el historial
    ProductService(uow, stocked_product).deactivate(variant.product_id)
    assert uow.sale.count_items(stocked_product) == 1


def test_category_delete_sets_null_not_orphan(uow, stocked_product):
    from app.core.services.category_service import CategoryService
    cats = CategoryService(uow, stocked_product)
    cat = cats.create("Bebidas")
    ps = ProductService(uow, stocked_product)
    product = ps.get("COCA-1L")
    ps.assign_category(product.id, cat.id)
    cats.delete_category(cat.id)
    reloaded = ps.get("COCA-1L")
    assert reloaded.category_id is None  # SET NULL, producto intacto


def test_foreign_key_check_clean_after_operations(uow, sale_service, stocked_product):
    sale_service.create_sale([{"sku": "COCA-1L", "quantity": 2}])
    sale_service.create_sale([{"sku": "COCA-1L", "quantity": 1}], force=True)
    violations = uow.conn.execute("PRAGMA foreign_key_check").fetchall()
    assert violations == []
