"""Tarea 1.4: contrato único de venta.

preview_sale y create_sale devuelven las MISMAS claves {"sale", "warnings",
"total"}; "sale" siempre presente; productos inexistentes resueltos de forma
coherente (warning explícito en ambos métodos, nunca ignorados en silencio).
"""

from app.core.scales import to_minor_units
from app.core.services.sale_service import SALE_CONTRACT_KEYS, SaleService


def test_preview_contract_keys(sale_service):
    result = sale_service.preview_sale([{"sku": "COCA-1L", "quantity": 2}])
    assert set(result.keys()) == SALE_CONTRACT_KEYS == {"sale", "warnings", "total"}
    assert result["sale"] is None
    assert result["warnings"] == []
    assert result["total"] == 2 * to_minor_units(3500)


def test_create_sale_success_contract(sale_service):
    result = sale_service.create_sale([{"sku": "COCA-1L", "quantity": 2}])
    assert set(result.keys()) == SALE_CONTRACT_KEYS
    assert result["sale"] is not None
    assert result["sale"].total == result["total"] == 2 * to_minor_units(3500)
    assert result["warnings"] == []


def test_unknown_product_coherent_in_preview_and_create(sale_service):
    items = [{"sku": "NO-EXISTE", "quantity": 1}, {"sku": "COCA-1L", "quantity": 1}]
    preview = sale_service.preview_sale(items)
    created = sale_service.create_sale(items)  # sin force: hay warnings -> no vende
    assert set(preview.keys()) == set(created.keys()) == SALE_CONTRACT_KEYS
    assert any("NO-EXISTE" in w for w in preview["warnings"])
    assert preview["warnings"] == created["warnings"]  # misma resolución coherente
    assert created["sale"] is None
    # el total sólo incluye el producto que existe
    assert preview["total"] == to_minor_units(3500)


def test_force_creates_sale_and_skips_unknown_with_warning(sale_service):
    items = [{"sku": "NO-EXISTE", "quantity": 1}, {"sku": "COCA-1L", "quantity": 1}]
    result = sale_service.create_sale(items, force=True)
    assert result["sale"] is not None
    assert any("NO-EXISTE" in w for w in result["warnings"])
    assert result["total"] == to_minor_units(3500)


def test_all_items_unknown_never_creates_empty_sale(sale_service):
    result = sale_service.create_sale([{"sku": "NO-EXISTE", "quantity": 3}], force=True)
    assert result["sale"] is None
    assert set(result.keys()) == SALE_CONTRACT_KEYS
    assert sale_service.sale_repo.count_sales(sale_service.business_id) == 0


def test_insufficient_stock_rejected_without_force(sale_service):
    result = sale_service.create_sale([{"sku": "COCA-1L", "quantity": 99}])
    assert result["sale"] is None
    assert any("Stock insuficiente" in w for w in result["warnings"])
    assert sale_service.sale_repo.count_sales(sale_service.business_id) == 0


def test_force_is_explicit_policy_allowing_negative_stock(sale_service, uow, stocked_product):
    result = sale_service.create_sale([{"sku": "COCA-1L", "quantity": 99}], force=True)
    assert result["sale"] is not None
    assert uow.product.get_variant_by_sku(stocked_product, "COCA-1L").stock == 5 - 99


def test_preview_matches_created_sale(sale_service):
    items = [{"sku": "COCA-1L", "quantity": 3}]
    preview = sale_service.preview_sale(items)
    created = sale_service.create_sale(items)
    assert preview["total"] == created["total"]
    assert preview["warnings"] == created["warnings"]
    assert created["sale"].total == preview["total"]


def test_sale_items_have_snapshots(sale_service, uow, stocked_product):
    result = sale_service.create_sale([{"sku": "COCA-1L", "quantity": 1}])
    items = uow.sale.list_items(stocked_product, result["sale"].id)
    assert len(items) == 1
    item = items[0]
    assert item.sku_snapshot == "COCA-1L"
    assert item.description_snapshot == "Coca Cola 1L"
    assert item.entered_quantity == 1
    assert item.stock_quantity == 1
    assert item.unit_price == to_minor_units(3500)
    assert item.conversion_factor_snapshot == 1
