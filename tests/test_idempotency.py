"""Tarea 1.7: reintento idempotente no duplica la venta ni los movimientos."""

import threading

from app.core.services.sale_service import SaleService
from app.core.unit_of_work import UnitOfWork


def test_retry_same_idempotency_key_returns_same_sale(uow, sale_service, stocked_product):
    items = [{"sku": "COCA-1L", "quantity": 2}]
    r1 = sale_service.create_sale(items, idempotency_key="pedido-123")
    r2 = sale_service.create_sale(items, idempotency_key="pedido-123")  # reintento

    assert r1["sale"] is not None and r2["sale"] is not None
    assert r1["sale"].id == r2["sale"].id
    assert r2["warnings"] == []
    # no se duplicaron movimientos: 1 venta, 1 ítem, stock descontado una sola vez
    assert uow.sale.count_sales(stocked_product) == 1
    assert uow.sale.count_items(stocked_product) == 1
    assert uow.product.get_variant_by_sku(stocked_product, "COCA-1L").stock == 3


def test_different_keys_create_different_sales(sale_service, stocked_product, uow):
    sale_service.create_sale([{"sku": "COCA-1L", "quantity": 1}], idempotency_key="k1")
    sale_service.create_sale([{"sku": "COCA-1L", "quantity": 1}], idempotency_key="k2")
    assert uow.sale.count_sales(stocked_product) == 2
    assert uow.product.get_variant_by_sku(stocked_product, "COCA-1L").stock == 3


def test_concurrent_same_idempotency_key_single_sale(db_path, stocked_product):
    """Dos hilos con la MISMA clave idempotente: exactamente una venta."""
    barrier = threading.Barrier(2)
    results = []

    def worker():
        uow = UnitOfWork(db_path)
        try:
            svc = SaleService(uow, stocked_product)
            barrier.wait(timeout=30)
            results.append(svc.create_sale([{"sku": "COCA-1L", "quantity": 1}],
                                           idempotency_key="misma-clave"))
        finally:
            uow.close()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)

    assert all(r["sale"] is not None for r in results)
    assert results[0]["sale"].id == results[1]["sale"].id
    uow = UnitOfWork(db_path)
    try:
        assert uow.sale.count_sales(stocked_product) == 1
        assert uow.sale.count_items(stocked_product) == 1
        assert uow.product.get_variant_by_sku(stocked_product, "COCA-1L").stock == 4
    finally:
        uow.close()
