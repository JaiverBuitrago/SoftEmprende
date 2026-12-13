"""Tareas 1.5 + requisito C: migraciones versionadas, seguras y probadas desde
una base de datos existente (esquema legacy de baseline) sin pérdida de datos."""

import sqlite3

import pytest

from app.core.db import connect
from app.core.migrations import MIGRATIONS, Migration, MigrationRunner, migrate_db
from app.core.scales import MONEY_SCALE


def _make_legacy_db(path):
    """Recrea el esquema EXACTO de baseline (tablas legacy plural) con datos."""
    conn = sqlite3.connect(str(path))
    conn.executescript("""
        CREATE TABLE products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sku TEXT UNIQUE, name TEXT, price REAL, stock INTEGER, category_id INTEGER
        );
        CREATE TABLE categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL
        );
        CREATE TABLE sales (id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, total REAL);
        CREATE TABLE sale_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sale_id INTEGER, product_id INTEGER, quantity INTEGER, unit_price REAL,
            FOREIGN KEY (sale_id) REFERENCES sales(id)
        );
        INSERT INTO categories (name) VALUES ('Bebidas');
        INSERT INTO products (sku, name, price, stock, category_id)
            VALUES ('COCA-1L', 'Coca Cola 1L', 3500.0, 10, 1);
        INSERT INTO products (sku, name, price, stock, category_id)
            VALUES ('AGUA-500', 'Agua 500ml', 1500.0, 5, NULL);
        INSERT INTO sales (date, total) VALUES ('2026-12-01T10:00:00', 5000.0);
        INSERT INTO sale_items (sale_id, product_id, quantity, unit_price)
            VALUES (1, 1, 1, 3500.0), (1, 2, 1, 1500.0);
    """)
    conn.commit()
    conn.close()


def test_schema_migration_table_records_versions_with_checksum(tmp_path):
    path = tmp_path / "new.db"
    runner = migrate_db(path, backup=False)
    applied = runner.applied()
    assert set(applied.keys()) == {m.version for m in MIGRATIONS}
    assert all(len(c) == 64 for c in applied.values())  # sha256 hex

    conn = connect(path)
    try:
        rows = conn.execute(
            "SELECT version, applied_at, checksum, execution_time_ms FROM schema_migration ORDER BY version"
        ).fetchall()
        assert [r["version"] for r in rows] == [1, 2, 3, 4, 5, 6, 7]
        assert all(r["applied_at"] and r["execution_time_ms"] >= 0 for r in rows)
    finally:
        conn.close()


def test_migrate_existing_legacy_db_without_data_loss(tmp_path):
    """Requisito C: migrar desde la BD existente (baseline) sin perder datos."""
    path = tmp_path / "legacy.db"
    _make_legacy_db(path)

    runner = migrate_db(path, backup=True)

    # backup creado para recuperación ante fallos
    backups = list(tmp_path.glob("legacy.db.bak-*"))
    assert len(backups) == 1

    conn = connect(path)
    try:
        # negocio predeterminado creado e inventory activo (herencia legacy)
        businesses = conn.execute("SELECT * FROM business").fetchall()
        assert len(businesses) == 1
        bid = businesses[0]["id"]
        assert conn.execute(
            "SELECT enabled FROM business_capability WHERE business_id=? AND capability_id='inventory'",
            (bid,)).fetchone()["enabled"] == 1

        # categorías: 1, vinculada al negocio
        cats = conn.execute("SELECT * FROM category WHERE business_id=?", (bid,)).fetchall()
        assert len(cats) == 1 and cats[0]["name"] == "Bebidas"

        # productos: 2, cada uno con su variante predeterminada
        products = conn.execute("SELECT * FROM product WHERE business_id=?", (bid,)).fetchall()
        assert len(products) == 2
        variants = conn.execute(
            "SELECT * FROM product_variant WHERE business_id=? ORDER BY sku", (bid,)).fetchall()
        assert len(variants) == 2
        by_sku = {v["sku"]: v for v in variants}
        assert by_sku["COCA-1L"]["default_price"] == 3500 * MONEY_SCALE  # REAL -> enteros mínimos
        assert by_sku["COCA-1L"]["stock"] == 10
        assert by_sku["COCA-1L"]["is_default"] == 1
        assert by_sku["AGUA-500"]["default_price"] == 1500 * MONEY_SCALE
        # categoría migrada apuntando al id nuevo
        coca = conn.execute("SELECT category_id FROM product WHERE business_id=? AND name='Coca Cola 1L'",
                            (bid,)).fetchone()
        assert coca["category_id"] == cats[0]["id"]

        # ventas: 1 con total en unidades mínimas; 2 ítems con snapshots
        sales = conn.execute("SELECT * FROM sale WHERE business_id=?", (bid,)).fetchall()
        assert len(sales) == 1
        assert sales[0]["total"] == 5000 * MONEY_SCALE
        items = conn.execute("SELECT * FROM sale_item WHERE business_id=?", (bid,)).fetchall()
        assert len(items) == 2
        assert {i["sku_snapshot"] for i in items} == {"COCA-1L", "AGUA-500"}
        assert {i["unit_price"] for i in items} == {3500 * MONEY_SCALE, 1500 * MONEY_SCALE}
        assert all(i["stock_quantity"] == 1 for i in items)

        # tablas legacy conservadas (migración no destructiva)
        tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"products", "categories", "sales", "sale_items"} <= tables

        # integridad referencial verificada
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

        # versiones registradas
        versions = [r["version"] for r in conn.execute(
            "SELECT version FROM schema_migration ORDER BY version")]
        assert versions == [1, 2, 3, 4, 5, 6, 7]
    finally:
        conn.close()


def test_migration_is_idempotent(tmp_path):
    path = tmp_path / "legacy.db"
    _make_legacy_db(path)
    migrate_db(path, backup=False)
    runner2 = migrate_db(path, backup=False)  # segunda ejecución: no-op
    assert set(runner2.applied().keys()) == {1, 2, 3, 4, 5, 6, 7}
    conn = connect(path)
    try:
        assert conn.execute("SELECT COUNT(*) c FROM product").fetchone()["c"] == 2  # no se duplicó
        assert conn.execute("SELECT COUNT(*) c FROM sale").fetchone()["c"] == 1
    finally:
        conn.close()


def test_failing_migration_rolls_back_completely(tmp_path):
    """Si una migración falla, no queda registrada ni dato parcial; la BD previa intacta."""
    path = tmp_path / "x.db"
    migrate_db(path, backup=False)

    def bad_apply(conn):
        conn.execute("INSERT INTO business (legal_name, display_name, created_at)"
                     " VALUES ('roto', 'roto', '2026-01-01T00:00:00')")
        raise RuntimeError("fallo a mitad de la migración")

    bad = Migration(version=99, name="bad", checksum_source="bad-source", apply=bad_apply)
    conn = connect(path)
    try:
        runner = MigrationRunner(conn, migrations=MIGRATIONS + [bad])
        with pytest.raises(RuntimeError):
            runner.migrate_all()
        # la migración 99 NO quedó registrada y no dejó datos parciales
        versions = [r["version"] for r in conn.execute("SELECT version FROM schema_migration")]
        assert 99 not in versions
        assert conn.execute("SELECT COUNT(*) c FROM business WHERE legal_name='roto'").fetchone()["c"] == 0
        # la conexión sigue operativa y las migraciones válidas siguen ahí
        assert set(versions) == {1, 2, 3, 4, 5, 6, 7}
    finally:
        conn.close()


def test_checksum_tampering_detected(tmp_path):
    path = tmp_path / "y.db"
    migrate_db(path, backup=False)
    conn = connect(path)
    try:
        conn.execute("UPDATE schema_migration SET checksum='0'*64 WHERE version=1")
        runner = MigrationRunner(conn)
        with pytest.raises(Exception):
            runner.migrate_all()
    finally:
        conn.close()


def test_fresh_db_gets_schema_and_seeds(tmp_path):
    path = tmp_path / "fresh.db"
    migrate_db(path, backup=False)
    conn = connect(path)
    try:
        assert conn.execute("SELECT COUNT(*) c FROM uom WHERE code='unit'").fetchone()["c"] == 1
        assert conn.execute(
            "SELECT COUNT(*) c FROM capability_definition WHERE capability_id='inventory'"
        ).fetchone()["c"] == 1
    finally:
        conn.close()
