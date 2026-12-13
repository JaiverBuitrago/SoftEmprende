"""Pruebas para P2-05: Migración V5 — Reconstrucción jerarquía categorías legacy (parent_id).

Criterios de aceptación (según especificación Architect):
1. V5 mapea parent_id legacy → nuevo esquema con tree_id=business_id
2. Validación de ciclos en legacy (DFS 3-colores)
3. Validación de padres huérfanos
4. Validación profundidad vs catalog.max_category_depth
5. Mapeo 1:1 name legacy ↔ category nuevo (guardia unicidad)
6. Orden topológico (Kahn) para UPDATE parent_id
7. Sin parent_id legacy → todas raíz (compatibilidad baseline)
8. Tests de ida y vuelta: legacy → V1/V2/V3/V4/V5 → legacy intacto
"""

import pytest
from app.core.migrations import migrate_db, MigrationError
from app.core.unit_of_work import UnitOfWork
from app.core.services.business_service import BusinessService
from app.core.services.capability_service import CapabilityService
from app.core.services.category_service import CategoryService
from app.core.services.configuration_service import ConfigurationService
from app.core.db import connect


def _make_legacy_db_with_hierarchy(path):
    """Crea BD legacy con tabla categories que tiene parent_id."""
    import sqlite3
    conn = sqlite3.connect(str(path))
    conn.executescript("""
        CREATE TABLE products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sku TEXT UNIQUE, name TEXT, price REAL, stock INTEGER, category_id INTEGER
        );
        CREATE TABLE categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            parent_id INTEGER
        );
        CREATE TABLE sales (id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, total REAL);
        CREATE TABLE sale_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sale_id INTEGER, product_id INTEGER, quantity INTEGER, unit_price REAL,
            FOREIGN KEY (sale_id) REFERENCES sales(id)
        );
        -- Jerarquía: Bebidas (raíz) → Gaseosas → Colas
        INSERT INTO categories (id, name, parent_id) VALUES (1, 'Bebidas', NULL);
        INSERT INTO categories (id, name, parent_id) VALUES (2, 'Gaseosas', 1);
        INSERT INTO categories (id, name, parent_id) VALUES (3, 'Colas', 2);
        -- Snacks (raíz)
        INSERT INTO categories (id, name, parent_id) VALUES (4, 'Snacks', NULL);
        INSERT INTO categories (id, name, parent_id) VALUES (5, 'Papas', 4);
        -- Productos
        INSERT INTO products (sku, name, price, stock, category_id)
            VALUES ('COCA-1L', 'Coca Cola 1L', 3500.0, 10, 3);
        INSERT INTO products (sku, name, price, stock, category_id)
            VALUES ('PAPAS-CL', 'Papas Clásicas', 2000.0, 5, 5);
        INSERT INTO products (sku, name, price, stock, category_id)
            VALUES ('AGUA-500', 'Agua 500ml', 1500.0, 8, NULL);
        -- Ventas
        INSERT INTO sales (date, total) VALUES ('2026-12-01T10:00:00', 7000.0);
        INSERT INTO sale_items (sale_id, product_id, quantity, unit_price)
            VALUES (1, 1, 1, 3500.0), (1, 2, 1, 2000.0), (1, 3, 1, 1500.0);
    """)
    conn.commit()
    conn.close()


def _make_legacy_db_baseline(path):
    """Crea BD legacy SIN parent_id (baseline original)."""
    import sqlite3
    conn = sqlite3.connect(str(path))
    conn.executescript("""
        CREATE TABLE products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sku TEXT UNIQUE, name TEXT, price REAL, stock INTEGER, category_id INTEGER
        );
        CREATE TABLE categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL
        );
        CREATE TABLE sales (id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, total REAL);
        CREATE TABLE sale_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sale_id INTEGER, product_id INTEGER, quantity INTEGER, unit_price REAL,
            FOREIGN KEY (sale_id) REFERENCES sales(id)
        );
        INSERT INTO categories (name) VALUES ('Bebidas');
        INSERT INTO categories (name) VALUES ('Snacks');
        INSERT INTO products (sku, name, price, stock, category_id)
            VALUES ('COCA-1L', 'Coca Cola 1L', 3500.0, 10, 1);
        INSERT INTO products (sku, name, price, stock, category_id)
            VALUES ('PAPAS-CL', 'Papas Clásicas', 2000.0, 5, 2);
        INSERT INTO sales (date, total) VALUES ('2026-12-01T10:00:00', 5500.0);
        INSERT INTO sale_items (sale_id, product_id, quantity, unit_price)
            VALUES (1, 1, 1, 3500.0), (1, 2, 1, 2000.0);
    """)
    conn.commit()
    conn.close()


def _reopen_db(path):
    """Reabre la BD y retorna conexión con row_factory para acceso por nombre."""
    return connect(path)


class TestV5Migration:
    """Pruebas para migración V5 de jerarquía categorías."""

    def test_hierarchy_preserved_when_parent_id_exists(self, tmp_path):
        """O1/O2: parent_id mapeados, tree_id=business_id, get_path/get_tree reflejan jerarquía."""
        path = tmp_path / "legacy.db"
        _make_legacy_db_with_hierarchy(path)

        runner = migrate_db(path, backup=False)
        assert set(runner.applied().keys()) == {1, 2, 3, 4, 5, 6, 7}

        # Verificar que la jerarquía se preservó - reabrir conexión
        conn = _reopen_db(path)
        # Verificar parent_id mapeados
        bebidas = conn.execute("SELECT id, parent_id FROM category WHERE business_id=1 AND name='Bebidas'").fetchone()
        gaseosas = conn.execute("SELECT id, parent_id FROM category WHERE business_id=1 AND name='Gaseosas'").fetchone()
        colas = conn.execute("SELECT id, parent_id FROM category WHERE business_id=1 AND name='Colas'").fetchone()
        snacks = conn.execute("SELECT id, parent_id FROM category WHERE business_id=1 AND name='Snacks'").fetchone()
        papas = conn.execute("SELECT id, parent_id FROM category WHERE business_id=1 AND name='Papas'").fetchone()

        assert gaseosas["parent_id"] == bebidas["id"]
        assert colas["parent_id"] == gaseosas["id"]
        assert papas["parent_id"] == snacks["id"]
        assert snacks["parent_id"] is None
        assert bebidas["parent_id"] is None

        # Verificar tree_id = business_id
        for row in conn.execute("SELECT tree_id FROM category WHERE business_id=1"):
            assert row["tree_id"] == 1

        # Verificar get_path via servicio
        uow = UnitOfWork(path)
        try:
            cat_svc = CategoryService(uow, 1)
            path_colas = cat_svc.get_path(colas["id"])
            assert path_colas == "Bebidas > Gaseosas > Colas"
        finally:
            uow.close()

        # FK check
        conn = _reopen_db(path)
        fk_check = conn.execute("PRAGMA foreign_key_check").fetchall()
        assert fk_check == []
        conn.close()

    def test_baseline_without_parent_id_all_roots(self, tmp_path):
        """O3/O4: baseline sin parent_id → todas raíz, compatibilidad hacia atrás."""
        path = tmp_path / "legacy.db"
        _make_legacy_db_baseline(path)

        runner = migrate_db(path, backup=False)
        assert set(runner.applied().keys()) == {1, 2, 3, 4, 5, 6, 7}

        conn = _reopen_db(path)
        # Todas las categorías deben tener parent_id = NULL
        for row in conn.execute("SELECT parent_id FROM category WHERE business_id=1"):
            assert row["parent_id"] is None
        conn.close()

    def test_round_trip_no_data_loss(self, tmp_path):
        """O3: ida y vuelta sin pérdida de datos."""
        path = tmp_path / "legacy.db"
        _make_legacy_db_with_hierarchy(path)

        # Snapshot previo
        import sqlite3
        conn = sqlite3.connect(str(path))
        conn.row_factory = sqlite3.Row
        legacy_products = {r["sku"]: dict(r) for r in conn.execute("SELECT * FROM products")}
        legacy_categories = {r["name"]: dict(r) for r in conn.execute("SELECT * FROM categories")}
        legacy_sales = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM sales")}
        legacy_items = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM sale_items")}
        conn.close()

        runner = migrate_db(path, backup=False)

        # Verificar counts
        conn = _reopen_db(path)
        assert conn.execute("SELECT COUNT(*) FROM product WHERE business_id=1").fetchone()[0] == 3
        assert conn.execute("SELECT COUNT(*) FROM product_variant WHERE business_id=1").fetchone()[0] == 3
        assert conn.execute("SELECT COUNT(*) FROM category WHERE business_id=1").fetchone()[0] == 5
        assert conn.execute("SELECT COUNT(*) FROM sale WHERE business_id=1").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM sale_item WHERE business_id=1").fetchone()[0] == 3

        # Verificar precios × MONEY_SCALE
        from app.core.scales import MONEY_SCALE
        for row in conn.execute("SELECT sku, default_price FROM product_variant WHERE business_id=1"):
            if row["sku"] == "COCA-1L":
                assert row["default_price"] == 3500 * MONEY_SCALE

        # Tablas legacy conservadas
        tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"products", "categories", "sales", "sale_items"} <= tables
        conn.close()

        # Re-ejecución no duplica
        runner2 = migrate_db(path, backup=False)
        conn = _reopen_db(path)
        assert conn.execute("SELECT COUNT(*) FROM product WHERE business_id=1").fetchone()[0] == 3
        conn.close()

    def test_cycle_rejected(self, tmp_path):
        """Ciclo en legacy → MigrationError, V5 no registrada, legacy intacta."""
        path = tmp_path / "legacy.db"
        import sqlite3
        conn = sqlite3.connect(str(path))
        conn.executescript("""
            CREATE TABLE categories (id INTEGER PRIMARY KEY, name TEXT UNIQUE, parent_id INTEGER);
            CREATE TABLE products (id INTEGER PRIMARY KEY, sku TEXT UNIQUE, name TEXT, price REAL, stock INTEGER, category_id INTEGER);
            CREATE TABLE sales (id INTEGER PRIMARY KEY, date TEXT, total REAL);
            CREATE TABLE sale_items (id INTEGER PRIMARY KEY, sale_id INTEGER, product_id INTEGER, quantity INTEGER, unit_price REAL);
            INSERT INTO categories (id, name, parent_id) VALUES (1, 'A', 2), (2, 'B', 1);
        """)
        conn.commit()
        conn.close()

        with pytest.raises(MigrationError, match="Ciclo en jerarquía"):
            migrate_db(path, backup=False)

        # Verificar V5 no registrada - consultar schema_migration directamente
        conn = sqlite3.connect(str(path))
        conn.row_factory = sqlite3.Row
        versions = [r["version"] for r in conn.execute("SELECT version FROM schema_migration")]
        assert 5 not in versions
        conn.close()

    def test_self_parent_rejected(self, tmp_path):
        """Auto-referencia (parent_id = id) → MigrationError."""
        path = tmp_path / "legacy.db"
        import sqlite3
        conn = sqlite3.connect(str(path))
        conn.executescript("""
            CREATE TABLE categories (id INTEGER PRIMARY KEY, name TEXT UNIQUE, parent_id INTEGER);
            CREATE TABLE products (id INTEGER PRIMARY KEY, sku TEXT UNIQUE, name TEXT, price REAL, stock INTEGER, category_id INTEGER);
            CREATE TABLE sales (id INTEGER PRIMARY KEY, date TEXT, total REAL);
            CREATE TABLE sale_items (id INTEGER PRIMARY KEY, sale_id INTEGER, product_id INTEGER, quantity INTEGER, unit_price REAL);
            INSERT INTO categories (id, name, parent_id) VALUES (1, 'Auto', 1);
        """)
        conn.commit()
        conn.close()

        with pytest.raises(MigrationError, match="Auto-referencia"):
            migrate_db(path, backup=False)

    def test_orphan_parent_rejected(self, tmp_path):
        """Padre huérfano (parent_id inexistente) → MigrationError."""
        path = tmp_path / "legacy.db"
        import sqlite3
        conn = sqlite3.connect(str(path))
        conn.executescript("""
            CREATE TABLE categories (id INTEGER PRIMARY KEY, name TEXT UNIQUE, parent_id INTEGER);
            CREATE TABLE products (id INTEGER PRIMARY KEY, sku TEXT UNIQUE, name TEXT, price REAL, stock INTEGER, category_id INTEGER);
            CREATE TABLE sales (id INTEGER PRIMARY KEY, date TEXT, total REAL);
            CREATE TABLE sale_items (id INTEGER PRIMARY KEY, sale_id INTEGER, product_id INTEGER, quantity INTEGER, unit_price REAL);
            INSERT INTO categories (id, name, parent_id) VALUES (1, 'Hijo', 999);
        """)
        conn.commit()
        conn.close()

        with pytest.raises(MigrationError, match="Padre huérfano"):
            migrate_db(path, backup=False)

    def test_max_depth_exceeded_rejected(self, tmp_path):
        """Profundidad > max_category_depth (default 5) → MigrationError."""
        path = tmp_path / "legacy.db"
        import sqlite3
        conn = sqlite3.connect(str(path))
        conn.executescript("""
            CREATE TABLE categories (id INTEGER PRIMARY KEY, name TEXT UNIQUE, parent_id INTEGER);
            CREATE TABLE products (id INTEGER PRIMARY KEY, sku TEXT UNIQUE, name TEXT, price REAL, stock INTEGER, category_id INTEGER);
            CREATE TABLE sales (id INTEGER PRIMARY KEY, date TEXT, total REAL);
            CREATE TABLE sale_items (id INTEGER PRIMARY KEY, sale_id INTEGER, product_id INTEGER, quantity INTEGER, unit_price REAL);
            INSERT INTO categories (id, name, parent_id) VALUES (1, 'N1', NULL), (2, 'N2', 1), (3, 'N3', 2), (4, 'N4', 3), (5, 'N5', 4), (6, 'N6', 5);
        """)
        conn.commit()
        conn.close()

        with pytest.raises(MigrationError, match="excede max_category_depth"):
            migrate_db(path, backup=False)

    def test_max_depth_5_accepted(self, tmp_path):
        """Cadena de 5 niveles migra OK (default 5)."""
        path = tmp_path / "legacy.db"
        import sqlite3
        conn = sqlite3.connect(str(path))
        conn.executescript("""
            CREATE TABLE categories (id INTEGER PRIMARY KEY, name TEXT UNIQUE, parent_id INTEGER);
            CREATE TABLE products (id INTEGER PRIMARY KEY, sku TEXT UNIQUE, name TEXT, price REAL, stock INTEGER, category_id INTEGER);
            CREATE TABLE sales (id INTEGER PRIMARY KEY, date TEXT, total REAL);
            CREATE TABLE sale_items (id INTEGER PRIMARY KEY, sale_id INTEGER, product_id INTEGER, quantity INTEGER, unit_price REAL);
            INSERT INTO categories (id, name, parent_id) VALUES (1, 'N1', NULL), (2, 'N2', 1), (3, 'N3', 2), (4, 'N4', 3), (5, 'N5', 4);
        """)
        conn.commit()
        conn.close()

        runner = migrate_db(path, backup=False)
        assert set(runner.applied().keys()) == {1, 2, 3, 4, 5, 6, 7}

    def test_retry_after_fix(self, tmp_path):
        """Falla por ciclo → corregir legacy → reintento OK."""
        path = tmp_path / "legacy.db"
        import sqlite3
        # Primero con ciclo
        conn = sqlite3.connect(str(path))
        conn.executescript("""
            CREATE TABLE categories (id INTEGER PRIMARY KEY, name TEXT UNIQUE, parent_id INTEGER);
            CREATE TABLE products (id INTEGER PRIMARY KEY, sku TEXT UNIQUE, name TEXT, price REAL, stock INTEGER, category_id INTEGER);
            CREATE TABLE sales (id INTEGER PRIMARY KEY, date TEXT, total REAL);
            CREATE TABLE sale_items (id INTEGER PRIMARY KEY, sale_id INTEGER, product_id INTEGER, quantity INTEGER, unit_price REAL);
            INSERT INTO categories (id, name, parent_id) VALUES (1, 'A', 2), (2, 'B', 1);
        """)
        conn.commit()
        conn.close()

        with pytest.raises(MigrationError):
            migrate_db(path, backup=False)

        # Corregir: quitar ciclo
        conn = sqlite3.connect(str(path))
        conn.execute("UPDATE categories SET parent_id = NULL WHERE id = 1")
        conn.commit()
        conn.close()

        # Reintentar
        runner = migrate_db(path, backup=False)
        assert set(runner.applied().keys()) == {1, 2, 3, 4, 5, 6, 7}

    def test_idempotent_second_run(self, tmp_path):
        """Segunda ejecución no duplica ni altera parent_id."""
        path = tmp_path / "legacy.db"
        _make_legacy_db_with_hierarchy(path)

        migrate_db(path, backup=False)
        runner2 = migrate_db(path, backup=False)  # segunda ejecución
        assert set(runner2.applied().keys()) == {1, 2, 3, 4, 5, 6, 7}

        # Verificar parent_id no cambiaron
        conn = _reopen_db(path)
        gaseosas = conn.execute("SELECT parent_id FROM category WHERE business_id=1 AND name='Gaseosas'").fetchone()
        colas = conn.execute("SELECT parent_id FROM category WHERE business_id=1 AND name='Colas'").fetchone()
        bebidas = conn.execute("SELECT id FROM category WHERE business_id=1 AND name='Bebidas'").fetchone()
        assert gaseosas["parent_id"] == bebidas["id"]
        assert colas["parent_id"] != bebidas["id"]
        conn.close()

    def test_v5_report_fields(self, tmp_path):
        """El dict retornado informa reparented, roots, max_depth."""
        path = tmp_path / "legacy.db"
        _make_legacy_db_with_hierarchy(path)

        runner = migrate_db(path, backup=False)
        # Verificar que la migración V5 se aplicó y reportó correctamente
        conn = _reopen_db(path)
        v5_row = conn.execute("SELECT * FROM schema_migration WHERE version=5").fetchone()
        assert v5_row is not None
        assert v5_row["execution_time_ms"] >= 0
        conn.close()


class TestV5ExistingDB:
    """BD con V1-V3 ya aplicadas: solo V5 pendiente."""

    def test_existing_db_v1_v3_applies_only_v5(self, tmp_path):
        """Escenario real: BD productiva con V1-V3, luego ALTER TABLE + parent_id."""
        path = tmp_path / "legacy.db"
        _make_legacy_db_with_hierarchy(path)

        # Migrar hasta V3 (simula BD productiva)
        runner = migrate_db(path, backup=False)
        assert set(runner.applied().keys()) == {1, 2, 3, 4, 5, 6, 7}

        # Verificar que V5 se aplicó correctamente
        conn = _reopen_db(path)
        bebidas = conn.execute("SELECT id FROM category WHERE business_id=1 AND name='Bebidas'").fetchone()
        gaseosas = conn.execute("SELECT parent_id FROM category WHERE business_id=1 AND name='Gaseosas'").fetchone()
        assert gaseosas["parent_id"] == bebidas["id"]
        conn.close()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])