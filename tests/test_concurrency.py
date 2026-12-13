"""Tarea 1.7: dos ventas concurrentes contra el último saldo SIN sobreventa
(salvo política explícita force). BEGIN IMMEDIATE + busy_timeout serializan
escritores; el UPDATE condicional de stock es la segunda barrera."""

import threading

from app.core.services.product_service import ProductService
from app.core.services.sale_service import SaleService
from app.core.unit_of_work import UnitOfWork


def _run_concurrent_sales(db_path, business_id, sku, quantity, n_threads, force=False):
    barrier = threading.Barrier(n_threads)
    results = []
    errors = []

    def worker():
        try:
            uow = UnitOfWork(db_path)          # cada hilo, su propia conexión
            try:
                svc = SaleService(uow, business_id)
                barrier.wait(timeout=30)
                results.append(svc.create_sale([{"sku": sku, "quantity": quantity}],
                                               force=force))
            finally:
                uow.close()
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not errors, errors
    return results


def test_two_concurrent_sales_against_last_unit_no_oversell(db_path, stocked_product):
    # stock = 1: dos hilos intentan vender 1 unidad cada uno sin force
    uow = UnitOfWork(db_path)
    try:
        ProductService(uow, stocked_product).update(
            ProductService(uow, stocked_product).get("COCA-1L").id, stock=1)
    finally:
        uow.close()

    results = _run_concurrent_sales(db_path, stocked_product, "COCA-1L", 1, n_threads=2)

    created = [r for r in results if r["sale"] is not None]
    rejected = [r for r in results if r["sale"] is None]
    assert len(created) == 1, f"esperaba 1 venta creada, hay {len(created)}"
    assert len(rejected) == 1
    assert any("Stock insuficiente" in w for w in rejected[0]["warnings"])

    uow = UnitOfWork(db_path)
    try:
        assert uow.product.get_variant_by_sku(stocked_product, "COCA-1L").stock == 0
        assert uow.sale.count_sales(stocked_product) == 1
        assert uow.sale.count_items(stocked_product) == 1
    finally:
        uow.close()


def test_many_concurrent_sales_never_exceed_stock(db_path, stocked_product):
    # stock = 2, 5 hilos venden 1 unidad: exactamente 2 ventas, stock en 0
    uow = UnitOfWork(db_path)
    try:
        product = ProductService(uow, stocked_product).get("COCA-1L")
        ProductService(uow, stocked_product).update(product.id, stock=2)
    finally:
        uow.close()

    results = _run_concurrent_sales(db_path, stocked_product, "COCA-1L", 1, n_threads=5)
    assert sum(1 for r in results if r["sale"] is not None) == 2

    uow = UnitOfWork(db_path)
    try:
        assert uow.product.get_variant_by_sku(stocked_product, "COCA-1L").stock == 0
        assert uow.sale.count_sales(stocked_product) == 2
        assert uow.sale.count_items(stocked_product) == 2
    finally:
        uow.close()


def test_force_policy_allows_oversell_explicitly(db_path, stocked_product):
    # force=True es la política explícita que permite sobreventa
    uow = UnitOfWork(db_path)
    try:
        product = ProductService(uow, stocked_product).get("COCA-1L")
        ProductService(uow, stocked_product).update(product.id, stock=1)
    finally:
        uow.close()

    results = _run_concurrent_sales(db_path, stocked_product, "COCA-1L", 1,
                                    n_threads=3, force=True)
    assert all(r["sale"] is not None for r in results)
    uow = UnitOfWork(db_path)
    try:
        assert uow.product.get_variant_by_sku(stocked_product, "COCA-1L").stock == 1 - 3
    finally:
        uow.close()
