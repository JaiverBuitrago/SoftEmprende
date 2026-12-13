"""Pruebas de diagnóstico de migración V2 — Fase 1.6.

Verifica INV-10 a INV-14:
- INV-10: migración V2 diagnostica SKU NULL
- INV-11: migración V2 diagnostica SKU duplicados
- INV-12: migración reintentable tras corrección de datos
- INV-13: sin migraciones parciales (no se registra versión si falla pre-validación)
- INV-14: backup creado antes de migrar
"""
import os
import shutil
import sqlite3
import tempfile

import pytest

from app.core.migrations import migrate_db, MigrationRunner, MigrationError
from app.core.scales import MONEY_SCALE


def _create_legacy_db(db_path, with_sku_null=False, with_dup_sku=False,
                      with_neg_stock=False, with_neg_price=False,
                      with_orphan_category=False):
    """Crea una BD legacy tipo baseline para pruebas de migración.

    La tabla products se crea SIN restricción UNIQUE en sku para poder
    insertar duplicados en pruebas de diagnóstico (la restricción original de
    baseline no impide que existan duplicados en datos previos a una migración
    mal diseñada).
    """
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("""CREATE TABLE IF NOT EXISTS products (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sku TEXT,
        name TEXT,
        price REAL,
        stock INTEGER,
        category_id INTEGER
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS categories (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT UNIQUE NOT NULL
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS sales (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT,
        total REAL
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS sale_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sale_id INTEGER,
        product_id INTEGER,
        quantity INTEGER,
        unit_price REAL,
        FOREIGN KEY (sale_id) REFERENCES sales(id)
    )""")

    # Categoría válida
    conn.execute("INSERT INTO categories (name) VALUES ('Bebidas')")
    cat_id = conn.execute("SELECT id FROM categories WHERE name='Bebidas'").fetchone()[0]

    # Producto normal
    conn.execute(
        "INSERT INTO products (sku, name, price, stock, category_id) VALUES (?, ?, ?, ?, ?)",
        ("NORMAL-001", "Producto Normal", 1000.0, 5, cat_id),
    )

    if with_sku_null:
        conn.execute(
            "INSERT INTO products (sku, name, price, stock, category_id) VALUES (NULL, ?, ?, ?, ?)",
            ("SKU Nulo", 500.0, 3, cat_id),
        )

    if with_dup_sku:
        conn.execute(
            "INSERT INTO products (sku, name, price, stock, category_id) VALUES (?, ?, ?, ?, ?)",
            ("DUP-001", "Duplicado 1", 200.0, 2, cat_id),
        )
        conn.execute(
            "INSERT INTO products (sku, name, price, stock, category_id) VALUES (?, ?, ?, ?, ?)",
            ("DUP-001", "Duplicado 2", 300.0, 4, cat_id),
        )

    if with_neg_stock:
        conn.execute(
            "INSERT INTO products (sku, name, price, stock, category_id) VALUES (?, ?, ?, ?, ?)",
            ("NEG-STOCK", "NEG-STOCK", 100.0, -5, cat_id),
        )

    if with_neg_price:
        conn.execute(
            "INSERT INTO products (sku, name, price, stock, category_id) VALUES (?, ?, ?, ?, ?)",
            ("NEG-PRICE", -100.0, 1, cat_id),
        )

    if with_orphan_category:
        conn.execute(
            "INSERT INTO products (sku, name, price, stock, category_id) VALUES (?, ?, ?, ?, ?)",
            ("ORPHAN-001", "Huérfano", 100.0, 1, 99999),
        )

    conn.commit()
    conn.close()


# --- INV-10: SKU NULL ---
def test_migration_rejects_sku_null(tmp_path):
    db = tmp_path / "legacy.db"
    _create_legacy_db(db, with_sku_null=True)
    with pytest.raises(MigrationError, match="SKU NULL o vacío"):
        migrate_db(db, backup=False)

    # No se registró versión V2 (migración parcial rechazada); V1 puede estar registrada
    conn = sqlite3.connect(db)
    versions = [r[0] for r in conn.execute("SELECT version FROM schema_migration").fetchall()]
    conn.close()
    assert 2 not in versions, f"V2 no debe estar registrada tras fallo de pre-validación: {versions}"


# --- INV-11: SKU duplicados ---
def test_migration_rejects_dup_sku(tmp_path):
    db = tmp_path / "legacy.db"
    _create_legacy_db(db, with_dup_sku=True)
    with pytest.raises(MigrationError, match="SKU duplicado"):
        migrate_db(db, backup=False)

    conn = sqlite3.connect(db)
    versions = [r[0] for r in conn.execute("SELECT version FROM schema_migration").fetchall()]
    conn.close()
    assert 2 not in versions, f"V2 no debe estar registrada: {versions}"


# --- INV-13: sin migraciones parciales ---
def test_migration_no_partial_on_validation_fail(tmp_path):
    db = tmp_path / "legacy.db"
    _create_legacy_db(db, with_sku_null=True, with_neg_stock=True)
    try:
        migrate_db(db, backup=False)
    except MigrationError:
        pass

    conn = sqlite3.connect(db)
    # V1 puede estar registrada, pero V2 no debe estarlo (sin migración parcial de V2)
    versions = [r[0] for r in conn.execute("SELECT version FROM schema_migration").fetchall()]
    conn.close()
    assert 2 not in versions, f"V2 no debe estar registrada: {versions}"
    assert 1 in versions, f"V1 debe estar registrada (migración independiente exitosa): {versions}"


# --- INV-12: reintentable tras corrección ---
def test_migration_retry_after_fix(tmp_path):
    db = tmp_path / "legacy.db"
    _create_legacy_db(db, with_sku_null=True)

    # Primer intento: falla
    with pytest.raises(MigrationError):
        migrate_db(db, backup=False)

    # Corregir: asignar SKU al producto nulo
    conn = sqlite3.connect(db)
    conn.execute("UPDATE products SET sku='CORREGIDO-001' WHERE sku IS NULL")
    conn.commit()
    conn.close()

    # Segundo intento: debe tener éxito
    runner = migrate_db(db, backup=False)
    applied = runner.applied()
    assert 1 in applied
    assert 2 in applied

    # Verificar que los datos se migraron
    conn = sqlite3.connect(db)
    products = conn.execute("SELECT COUNT(*) FROM product").fetchone()[0]
    variants = conn.execute("SELECT COUNT(*) FROM product_variant").fetchone()[0]
    conn.close()
    assert products == 2  # NORMAL-001 + CORREGIDO-001
    assert variants == 2


# --- INV-14: backup creado ---
def test_migration_creates_backup(tmp_path):
    db = tmp_path / "legacy.db"
    _create_legacy_db(db)
    # Ejecutar migración exitosa
    migrate_db(db, backup=True)

    backups = list(tmp_path.glob("legacy.db.bak-*"))
    assert len(backups) == 1
    assert backups[0].exists()
    assert backups[0].stat().st_size > 0


# --- Migración exitosa sin problemas legacy ---
def test_migration_success_clean_legacy(tmp_path):
    db = tmp_path / "legacy.db"
    _create_legacy_db(db)
    runner = migrate_db(db, backup=False)
    applied = runner.applied()
    assert 1 in applied
    assert 2 in applied

    conn = sqlite3.connect(db)
    assert conn.execute("SELECT COUNT(*) FROM product").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM product_variant").fetchone()[0] == 1
    conn.close()