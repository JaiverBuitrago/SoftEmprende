"""Tarea 1.2/1.7: atomicidad (rollback ante fallo en cada escritura) y cierre
de recursos también ante errores."""

import sqlite3

import pytest

from app.core.scales import to_minor_units
from app.core.services.sale_service import SaleService
from app.core.unit_of_work import UnitOfWork


def _stock(uow, business_id, sku="COCA-1L"):
    return uow.product.get_variant_by_sku(business_id, sku).stock


def test_uow_shares_one_connection(uow, business_id):
    # 1.2: venta + detalles + stock usan la MISMA conexión
    assert uow.sale.conn is uow.conn
    assert uow.product.conn is uow.conn
    assert uow.category.conn is uow.conn
    assert uow.business.conn is uow.conn
    assert uow.capability.conn is uow.conn


def test_transaction_commits_on_success(uow, stocked_product):
    svc = SaleService(uow, stocked_product)
    result = svc.create_sale([{"sku": "COCA-1L", "quantity": 2}])
    assert result["sale"] is not None
    assert _stock(uow, stocked_product) == 3
    assert uow.sale.count_sales(stocked_product) == 1
    assert uow.sale.count_items(stocked_product) == 1


def test_transaction_rolls_back_on_error(uow, stocked_product):
    svc = SaleService(uow, stocked_product)
    with pytest.raises(RuntimeError):
        with uow.transaction():
            uow.sale.conn.execute(
                "INSERT INTO sale (business_id, date, total, currency) VALUES (?, 'x', 0, 'COP')",
                (stocked_product,))
            raise RuntimeError("fallo a mitad de la operación")
    assert uow.sale.count_sales(stocked_product) == 0


@pytest.mark.parametrize("fail_at", ["add_sale", "add_item", "decrement_stock", "update_total"])
def test_sale_atomic_rollback_after_each_write(uow, stocked_product, monkeypatch, fail_at):
    """Fallo después de CADA escritura posible -> rollback completo de la venta."""
    svc = SaleService(uow, stocked_product)
    original = {
        "add_sale": uow.sale.add_sale,
        "add_item": uow.sale.add_item,
        "decrement_stock_if_available": uow.product.decrement_stock_if_available,
        "update_total": uow.sale.update_total,
    }

    def boom(*args, **kwargs):
        raise RuntimeError(f"fallo simulado en {fail_at}")

    target = {
        "add_sale": (uow.sale, "add_sale"),
        "add_item": (uow.sale, "add_item"),
        "decrement_stock": (uow.stock_ledger, "decrement_and_get_balance"),
        "update_total": (uow.sale, "update_total"),
    }[fail_at]
    monkeypatch.setattr(target[0], target[1], boom)

    with pytest.raises(RuntimeError):
        svc.create_sale([{"sku": "COCA-1L", "quantity": 2}])

    # Rollback completo: ni venta, ni ítems, ni descuento de stock
    assert uow.sale.count_sales(stocked_product) == 0
    assert uow.sale.count_items(stocked_product) == 0
    assert _stock(uow, stocked_product) == 5
    # La conexión sigue usable tras el rollback
    assert uow.sale.list_sales(stocked_product) == []


def test_close_happens_on_success(db_path):
    with UnitOfWork(db_path) as uow:
        assert not uow.closed
    assert uow.closed


def test_close_happens_on_error(db_path):
    """Cierre de la conexión también ante errores."""
    uow = UnitOfWork(db_path)
    with pytest.raises(RuntimeError):
        with uow:
            raise RuntimeError("boom")
    assert uow.closed
    with pytest.raises(sqlite3.ProgrammingError):
        uow.conn.execute("SELECT 1")


def test_service_transaction_rolls_back_and_connection_survives(uow, stocked_product, monkeypatch):
    """Fallo dentro del servicio: rollback, pero el UoW compartido no se cierra
    (quien lo abrió lo cierra)."""
    svc = SaleService(uow, stocked_product)
    monkeypatch.setattr(uow.sale, "add_item",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("fallo item")))
    with pytest.raises(RuntimeError):
        svc.create_sale([{"sku": "COCA-1L", "quantity": 1}])
    assert not uow.closed
    assert uow.sale.count_sales(stocked_product) == 0
    assert _stock(uow, stocked_product) == 5


def test_nested_transactions_single_commit(uow, stocked_product):
    svc = SaleService(uow, stocked_product)
    with uow.transaction():
        with uow.transaction():
            pass
        assert uow.conn.in_transaction  # la externa sigue abierta
    assert not uow.conn.in_transaction
    # sigue operativa
    assert svc.preview_sale([{"sku": "COCA-1L", "quantity": 1}])["total"] == to_minor_units(3500)
