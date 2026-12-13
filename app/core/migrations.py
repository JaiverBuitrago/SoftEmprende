"""Migraciones versionadas — Tareas 1.5 y requisito C.

- Tabla `schema_migration(version, applied_at, checksum, execution_time_ms)`.
- Cada migración se aplica en SU PROPIA transacción (BEGIN IMMEDIATE ... COMMIT).
  Si falla, se revierte completa y no queda registrada.
- Checksum SHA-256 del contenido de la migración; se verifica al releer para
  detectar alteraciones.
- Antes de migrar un archivo existente se crea copia de seguridad
  (`<db>.bak-<timestamp>`). Ver docs/MIGRACIONES.md para recuperación ante fallos.
- No hay migraciones destructivas: las tablas legacy (products, sales, ...) se
  conservan; V2 sólo COPIA datos al esquema nuevo.
- Al finalizar se verifica integridad referencial (`PRAGMA foreign_key_check`).
"""

import hashlib
import inspect
import shutil
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, List, Optional

from app.core.db import connect
from app.core.scales import MONEY_SCALE

SCHEMA_MIGRATION_DDL = """
CREATE TABLE IF NOT EXISTS schema_migration (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL,
    checksum TEXT NOT NULL,
    execution_time_ms INTEGER NOT NULL
)
"""

# ---------------------------------------------------------------------------
# V1 — Esquema núcleo de Fase 1
# ---------------------------------------------------------------------------
V1_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS business (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        legal_name TEXT NOT NULL,
        display_name TEXT NOT NULL,
        base_currency TEXT NOT NULL DEFAULT 'COP',
        timezone TEXT NOT NULL DEFAULT 'UTC',
        is_active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS capability_definition (
        capability_id TEXT PRIMARY KEY,
        version INTEGER NOT NULL DEFAULT 1,
        dependencies TEXT NOT NULL DEFAULT '[]',
        default_values TEXT NOT NULL DEFAULT '{}'
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS business_capability (
        business_id INTEGER NOT NULL REFERENCES business(id) ON DELETE CASCADE,
        capability_id TEXT NOT NULL REFERENCES capability_definition(capability_id) ON DELETE RESTRICT,
        enabled INTEGER NOT NULL DEFAULT 0,
        changed_at TEXT NOT NULL,
        change_reason TEXT,
        PRIMARY KEY (business_id, capability_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS uom_dimension (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT UNIQUE NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS uom (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        dimension_id INTEGER NOT NULL REFERENCES uom_dimension(id),
        code TEXT UNIQUE NOT NULL,
        symbol TEXT NOT NULL,
        factor_to_base INTEGER NOT NULL DEFAULT 1,
        rounding_increment INTEGER NOT NULL DEFAULT 1,
        allow_fraction INTEGER NOT NULL DEFAULT 0,
        is_active INTEGER NOT NULL DEFAULT 1
    )
    """,
    # UNIQUE(business_id, id) habilita FKs compuestas (aislamiento por negocio a nivel de BD)
    """
    CREATE TABLE IF NOT EXISTS category (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        business_id INTEGER NOT NULL REFERENCES business(id),
        tree_id INTEGER NOT NULL,
        parent_id INTEGER REFERENCES category(id) ON DELETE RESTRICT,
        code TEXT,
        name TEXT NOT NULL,
        sort_order INTEGER NOT NULL DEFAULT 0,
        is_active INTEGER NOT NULL DEFAULT 1,
        UNIQUE (business_id, name),
        UNIQUE (business_id, id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS product (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        business_id INTEGER NOT NULL REFERENCES business(id),
        name TEXT NOT NULL,
        kind TEXT NOT NULL DEFAULT 'good' CHECK (kind IN ('good', 'service')),
        category_id INTEGER,
        inventory_policy TEXT NOT NULL DEFAULT 'tracked'
            CHECK (inventory_policy IN ('tracked', 'untracked')),
        stock_uom_id INTEGER REFERENCES uom(id),
        is_active INTEGER NOT NULL DEFAULT 1,
        UNIQUE (business_id, id),
        -- FK simple: comportamiento (SET NULL al borrar la categoría)
        FOREIGN KEY (category_id) REFERENCES category(id) ON DELETE SET NULL,
        -- FK compuesta: impide categoría de OTRO negocio (aislamiento a nivel BD)
        FOREIGN KEY (business_id, category_id) REFERENCES category(business_id, id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS product_variant (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        business_id INTEGER NOT NULL REFERENCES business(id),
        product_id INTEGER NOT NULL REFERENCES product(id) ON DELETE CASCADE,
        sku TEXT NOT NULL,
        default_price INTEGER NOT NULL,          -- unidades mínimas (MONEY_SCALE)
        stock INTEGER NOT NULL DEFAULT 0,        -- saldo interim Fase 1 (unidad base)
        is_default INTEGER NOT NULL DEFAULT 0,
        is_active INTEGER NOT NULL DEFAULT 1,
        UNIQUE (business_id, sku),
        UNIQUE (business_id, id),
        FOREIGN KEY (product_id) REFERENCES product(id) ON DELETE CASCADE,
        FOREIGN KEY (business_id, product_id) REFERENCES product(business_id, id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS sale (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        business_id INTEGER NOT NULL REFERENCES business(id),
        date TEXT NOT NULL,
        total INTEGER NOT NULL DEFAULT 0,        -- unidades mínimas (MONEY_SCALE)
        currency TEXT NOT NULL,
        idempotency_key TEXT,
        UNIQUE (business_id, id),
        UNIQUE (business_id, idempotency_key)    -- NULLs no colisionan entre sí
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS sale_item (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        business_id INTEGER NOT NULL REFERENCES business(id),
        sale_id INTEGER NOT NULL,
        variant_id INTEGER NOT NULL,
        sku_snapshot TEXT NOT NULL,
        description_snapshot TEXT NOT NULL,
        entered_quantity INTEGER NOT NULL,
        entered_uom_id INTEGER REFERENCES uom(id),
        conversion_factor_snapshot INTEGER,
        stock_quantity INTEGER NOT NULL,
        unit_price INTEGER NOT NULL,             -- unidades mínimas (MONEY_SCALE)
        FOREIGN KEY (sale_id) REFERENCES sale(id) ON DELETE CASCADE,
        FOREIGN KEY (variant_id) REFERENCES product_variant(id) ON DELETE RESTRICT,
        -- FKs compuestas: impiden línea de venta cruzada entre negocios
        FOREIGN KEY (business_id, sale_id) REFERENCES sale(business_id, id),
        FOREIGN KEY (business_id, variant_id) REFERENCES product_variant(business_id, id)
    )
    """,
    # Índices para FKs y consultas por negocio
    "CREATE INDEX IF NOT EXISTS idx_category_business ON category(business_id)",
    "CREATE INDEX IF NOT EXISTS idx_product_business ON product(business_id)",
    "CREATE INDEX IF NOT EXISTS idx_variant_business ON product_variant(business_id)",
    "CREATE INDEX IF NOT EXISTS idx_variant_product ON product_variant(product_id)",
    "CREATE INDEX IF NOT EXISTS idx_sale_business ON sale(business_id)",
    "CREATE INDEX IF NOT EXISTS idx_sale_item_sale ON sale_item(sale_id)",
    "CREATE INDEX IF NOT EXISTS idx_sale_item_variant ON sale_item(variant_id)",
    # Semillas de catálogo global (UoM) y definición de capacidad 'inventory'
    "INSERT OR IGNORE INTO uom_dimension (code) VALUES ('count')",
    """
    INSERT OR IGNORE INTO uom (dimension_id, code, symbol, factor_to_base,
                               rounding_increment, allow_fraction, is_active)
    SELECT id, 'unit', 'u', 1, 1, 0, 1 FROM uom_dimension WHERE code = 'count'
    """,
    """
    INSERT OR IGNORE INTO capability_definition (capability_id, version, dependencies, default_values)
    VALUES ('inventory', 1, '[]', '{"allow_negative_stock": false}')
    """,
]


# ---------------------------------------------------------------------------
# V2 — Migración de datos desde el esquema legacy de baseline (NO destructiva)
# ---------------------------------------------------------------------------
def _validate_legacy_data(conn: sqlite3.Connection) -> list[dict]:
    """Pre-valida datos legacy ANTES de cualquier copia.

    Detecta: SKU NULL, SKU duplicados por business_id, stock/precio NULL o
    negativo, y registros huérfanos (categoría inexistente).
    Devuelve una lista de problemas con business_id, id, sku y motivo.
    Si no hay problemas, devuelve lista vacía.

    No modifica nada: solo lectura y diagnóstico.
    """
    problems: list[dict] = []
    tables = {r["name"] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    if "products" not in tables:
        return problems

    # Obtener o crear negocio predeterminado para diagnosticar huérfanos
    cur = conn.execute("SELECT MIN(id) AS id FROM business")
    row = cur.fetchone()
    default_business_id = row["id"] if row and row["id"] is not None else None

    # SKU NULL
    for row in conn.execute(
        "SELECT id, sku, category_id FROM products WHERE sku IS NULL OR sku = ''"
    ):
        problems.append({
            "business_id": default_business_id,
            "id": row["id"],
            "sku": None,
            "motivo": "SKU NULL o vacío en producto legacy",
        })

    # SKU duplicados (agrupar por sku no nulo)
    dup_rows = conn.execute(
        "SELECT sku, COUNT(*) AS c, GROUP_CONCAT(id) AS ids FROM products "
        "WHERE sku IS NOT NULL AND sku != '' GROUP BY sku HAVING c > 1"
    ).fetchall()
    for dup in dup_rows:
        sku = dup["sku"]
        ids = [int(x) for x in dup["ids"].split(",")]
        for pid in ids:
            problems.append({
                "business_id": default_business_id,
                "id": pid,
                "sku": sku,
                "motivo": f"SKU duplicado: {len(ids)} productos comparten '{sku}'",
            })

    # stock NULL o negativo
    for row in conn.execute(
        "SELECT id, sku, stock FROM products WHERE stock IS NULL OR stock < 0"
    ):
        problems.append({
            "business_id": default_business_id,
            "id": row["id"],
            "sku": row["sku"],
            "motivo": f"Stock inválido: {row['stock']}",
        })

    # precio NULL o negativo
    for row in conn.execute(
        "SELECT id, sku, price FROM products WHERE price IS NULL OR price < 0"
    ):
        problems.append({
            "business_id": default_business_id,
            "id": row["id"],
            "sku": row["sku"],
            "motivo": f"Precio inválido: {row['price']}",
        })

    # Registros huérfanos (categoría inexistente)
    if default_business_id is not None:
        for row in conn.execute(
            "SELECT p.id, p.sku, p.category_id FROM products p "
            "WHERE p.category_id IS NOT NULL "
            "AND NOT EXISTS (SELECT 1 FROM categories c WHERE c.id = p.category_id)"
        ):
            problems.append({
                "business_id": default_business_id,
                "id": row["id"],
                "sku": row["sku"],
                "motivo": f"Categoría huérfana: category_id={row['category_id']} no existe",
            })

    return problems


def _apply_v2_legacy_data(conn: sqlite3.Connection) -> dict:
    """Copia datos de las tablas legacy (products/categories/sales/sale_items)
    al esquema nuevo, creando un negocio predeterminado si no existe.

    - Precios/total REAL legacy -> INTEGER unidades mínimas (x MONEY_SCALE).
    - Cada producto legacy recibe su variante predeterminada (Decisión 4).
    - El stock legacy pasa al saldo de la variante.
    - Se habilita la capacidad 'inventory' para el negocio migrado (el esquema
      legacy ya operaba con stock).
    - Las líneas legacy huérfanas (sin producto/venta) se omiten y se cuentan.
    - Las tablas legacy se conservan intactas.

    PRE-CONDICIÓN: se debe haber llamado _validate_legacy_data y no haber
    encontrado problemas. Esta función no realiza diagnósticos; solo copia.
    """
    tables = {r["name"] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    legacy_present = {"products", "categories", "sales", "sale_items"} & tables
    if not legacy_present:
        return {"migrated": False, "reason": "sin tablas legacy"}

    now = datetime.now(timezone.utc).isoformat()
    cur = conn.execute("SELECT COUNT(*) AS c FROM business")
    if cur.fetchone()["c"] == 0:
        conn.execute(
            "INSERT INTO business (legal_name, display_name, base_currency, timezone, is_active, created_at)"
            " VALUES ('Negocio legacy', 'Negocio predeterminado', 'COP', 'UTC', 1, ?)",
            (now,),
        )
    business_id = conn.execute("SELECT MIN(id) AS id FROM business").fetchone()["id"]
    unit_uom_id = conn.execute("SELECT id FROM uom WHERE code='unit'").fetchone()["id"]

    migrated = {"categories": 0, "products": 0, "variants": 0, "sales": 0, "items": 0, "orphan_items": 0}

    # Categorías legacy -> category (árbol único por negocio: tree_id = business_id)
    cat_map = {}
    if "categories" in legacy_present:
        for row in conn.execute("SELECT id, name FROM categories ORDER BY id"):
            cur = conn.execute(
                "INSERT INTO category (business_id, tree_id, parent_id, code, name, sort_order, is_active)"
                " VALUES (?, ?, NULL, NULL, ?, ?, 1)",
                (business_id, business_id, row["name"], row["id"]),
            )
            cat_map[row["id"]] = cur.lastrowid
            migrated["categories"] += 1

    # Productos legacy -> product + product_variant (variante predeterminada)
    variant_of_product = {}
    if "products" in legacy_present:
        for row in conn.execute(
                "SELECT id, sku, name, price, stock, category_id FROM products ORDER BY id"):
            cur = conn.execute(
                "INSERT INTO product (business_id, name, kind, category_id, inventory_policy, stock_uom_id, is_active)"
                " VALUES (?, ?, 'good', ?, 'tracked', ?, 1)",
                (business_id, row["name"], cat_map.get(row["category_id"]), unit_uom_id),
            )
            product_id = cur.lastrowid
            price_minor = int(round((row["price"] or 0.0) * MONEY_SCALE))
            cur = conn.execute(
                "INSERT INTO product_variant (business_id, product_id, sku, default_price, stock, is_default, is_active)"
                " VALUES (?, ?, ?, ?, ?, 1, 1)",
                (business_id, product_id, row["sku"], price_minor, row["stock"] or 0),
            )
            variant_of_product[row["id"]] = cur.lastrowid
            migrated["products"] += 1
            migrated["variants"] += 1

    # Ventas legacy -> sale + sale_item (con snapshots)
    sale_map = {}
    if "sales" in legacy_present:
        for row in conn.execute("SELECT id, date, total FROM sales ORDER BY id"):
            cur = conn.execute(
                "INSERT INTO sale (business_id, date, total, currency, idempotency_key)"
                " VALUES (?, ?, ?, 'COP', NULL)",
                (business_id, row["date"], int(round((row["total"] or 0.0) * MONEY_SCALE))),
            )
            sale_map[row["id"]] = cur.lastrowid
            migrated["sales"] += 1

    if "sale_items" in legacy_present:
        for row in conn.execute(
                "SELECT id, sale_id, product_id, quantity, unit_price FROM sale_items ORDER BY id"):
            variant_id = variant_of_product.get(row["product_id"])
            new_sale_id = sale_map.get(row["sale_id"])
            if variant_id is None or new_sale_id is None:
                migrated["orphan_items"] += 1
                continue
            prod = conn.execute("SELECT name FROM products WHERE id = ?", (row["product_id"],)).fetchone()
            var = conn.execute("SELECT sku FROM product_variant WHERE id = ?", (variant_id,)).fetchone()
            qty = row["quantity"] or 0
            conn.execute(
                "INSERT INTO sale_item (business_id, sale_id, variant_id, sku_snapshot, description_snapshot,"
                " entered_quantity, entered_uom_id, conversion_factor_snapshot, stock_quantity, unit_price)"
                " VALUES (?, ?, ?, ?, ?, ?, NULL, 1, ?, ?)",
                (business_id, new_sale_id, variant_id, var["sku"], prod["name"], qty, qty,
                 int(round((row["unit_price"] or 0.0) * MONEY_SCALE))),
            )
            migrated["items"] += 1

    # El negocio migrado hereda el comportamiento legacy: inventario activo
    conn.execute(
        "INSERT OR REPLACE INTO business_capability (business_id, capability_id, enabled, changed_at, change_reason)"
        " VALUES (?, 'inventory', 1, ?, 'migración desde esquema legacy')",
        (business_id, now),
    )
    migrated["migrated"] = True
    migrated["business_id"] = business_id
    return migrated


@dataclass
class Migration:
    version: int
    name: str
    checksum_source: str                 # texto del cual se deriva el checksum
    apply: Callable[[sqlite3.Connection], None]


def _checksum(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _statements_checksum_source(statements: List[str]) -> str:
    return "\n;\n".join(s.strip() for s in statements)


V3_STATEMENTS = [
    # -------------------------------------------------------------------
    # V3 — Configuración por negocio (Fase 2, Sprint 1)
    # -------------------------------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS setting_definition (
        key TEXT PRIMARY KEY,
        value_type TEXT NOT NULL CHECK (value_type IN ('boolean', 'integer', 'decimal', 'string', 'enum', 'json')),
        default_json TEXT NOT NULL DEFAULT 'null',
        allowed_values_json TEXT,
        version INTEGER NOT NULL DEFAULT 1,
        owner_capability TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS business_setting (
        business_id INTEGER NOT NULL REFERENCES business(id) ON DELETE CASCADE,
        key TEXT NOT NULL,
        value_json TEXT NOT NULL,
        revision INTEGER NOT NULL DEFAULT 1,
        updated_at TEXT NOT NULL,
        updated_by TEXT,
        PRIMARY KEY (business_id, key)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_business_setting_business ON business_setting(business_id)",
    # Semillas de configuración por defecto
    """
    INSERT OR IGNORE INTO setting_definition (key, value_type, default_json, allowed_values_json, version, owner_capability)
    VALUES ('inventory.allow_negative_stock', 'boolean', 'false', '["true", "false"]', 1, 'inventory')
    """,
    """
    INSERT OR IGNORE INTO setting_definition (key, value_type, default_json, allowed_values_json, version, owner_capability)
    VALUES ('inventory.default_location_id', 'integer', 'null', null, 1, 'inventory')
    """,
    """
    INSERT OR IGNORE INTO setting_definition (key, value_type, default_json, allowed_values_json, version, owner_capability)
    VALUES ('sales.allow_service_products', 'boolean', 'true', '["true", "false"]', 1, 'sales')
    """,
    """
    INSERT OR IGNORE INTO setting_definition (key, value_type, default_json, allowed_values_json, version, owner_capability)
    VALUES ('catalog.max_category_depth', 'integer', '5', null, 1, 'catalog')
    """,
]


def _apply_v3_configuration(conn: sqlite3.Connection) -> dict:
    """Configuración por negocio: tablas setting_definition y business_setting.

    Crea las tablas e inserta semillas por defecto. No destructiva:
    CREATE TABLE IF NOT EXISTS e INSERT OR IGNORE.
    """
    applied = {"setting_definition": False, "business_setting": False}

    for stmt in V3_STATEMENTS:
        conn.execute(stmt)

    tables = {r["name"] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    if "setting_definition" in tables:
        applied["setting_definition"] = True
    if "business_setting" in tables:
        applied["business_setting"] = True

    return applied


# ---------------------------------------------------------------------------
# V4 — Dimensiones y UoM estándar (mass, volume, length + g, ml, mm)
# ---------------------------------------------------------------------------
V4_STATEMENTS = [
    "INSERT OR IGNORE INTO uom_dimension (code) VALUES ('mass')",
    "INSERT OR IGNORE INTO uom_dimension (code) VALUES ('volume')",
    "INSERT OR IGNORE INTO uom_dimension (code) VALUES ('length')",
    """
    INSERT OR IGNORE INTO uom (dimension_id, code, symbol, factor_to_base,
                               rounding_increment, allow_fraction, is_active)
    SELECT id, 'g', 'g', 1, 1, 1, 1 FROM uom_dimension WHERE code = 'mass'
    """,
    """
    INSERT OR IGNORE INTO uom (dimension_id, code, symbol, factor_to_base,
                               rounding_increment, allow_fraction, is_active)
    SELECT id, 'ml', 'ml', 1, 1, 1, 1 FROM uom_dimension WHERE code = 'volume'
    """,
    """
    INSERT OR IGNORE INTO uom (dimension_id, code, symbol, factor_to_base,
                               rounding_increment, allow_fraction, is_active)
    SELECT id, 'mm', 'mm', 1, 1, 1, 1 FROM uom_dimension WHERE code = 'length'
    """,
    # Índice único para asegurar una sola base activa por dimensión
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_uom_unique_base ON uom(dimension_id) WHERE factor_to_base = 1 AND is_active = 1",
]


def _apply_v4_standard_dimensions(conn: sqlite3.Connection) -> dict:
    """Dimensiones y UoM estándar: mass/g, volume/ml, length/mm.

    No destructiva: INSERT OR IGNORE.
    """
    applied = {"dimensions": 0, "uoms": 0}
    for stmt in V4_STATEMENTS:
        conn.execute(stmt)
    # Contar qué se aplicó
    dims = {r["code"] for r in conn.execute(
        "SELECT code FROM uom_dimension WHERE code IN ('mass','volume','length')")}
    applied["dimensions"] = len(dims)
    uoms = {r["code"] for r in conn.execute(
        "SELECT code FROM uom WHERE code IN ('g','ml','mm')")}
    applied["uoms"] = len(uoms)
    return applied


# ---------------------------------------------------------------------------
# V5 — Reconstrucción jerarquía categorías legacy (parent_id)
# ---------------------------------------------------------------------------
def _validate_legacy_category_hierarchy(conn: sqlite3.Connection) -> list[dict]:
    """Valida la jerarquía de categorías legacy ANTES de aplicar V5.

    Detecta:
    - name NULL o vacío
    - name duplicado en legacy
    - Auto-referencia (parent_id = id)
    - Padre huérfano (parent_id no existe en categories)
    - Ciclos en la jerarquía (DFS 3-colores)
    - Profundidad > max_category_depth (setting catalog.max_category_depth, default 5)
    - Mapeo 1:1 name legacy ↔ category nuevo (guardia unicidad por business)

    Devuelve lista de problemas con {business_id, id, motivo}.
    """
    problems: list[dict] = []
    tables = {r["name"] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    if "categories" not in tables:
        return problems

    # Verificar si legacy tiene columna parent_id
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(categories)")}
    has_parent = "parent_id" in cols
    if not has_parent:
        # Sin parent_id, todas las categorías serán raíz (comportamiento actual)
        return problems

    # Obtener business_id del negocio migrado (mismo criterio que V2: MIN(id))
    cur = conn.execute("SELECT MIN(id) AS id FROM business")
    row = cur.fetchone()
    default_business_id = row["id"] if row and row["id"] is not None else None

    if default_business_id is None:
        problems.append({"business_id": None, "id": None, "motivo": "No hay negocio para mapear categorías legacy"})
        return problems

    # Obtener max_depth de configuración (V3 ya aplicada)
    max_depth = 5
    setting_row = conn.execute(
        "SELECT default_json FROM setting_definition WHERE key = 'catalog.max_category_depth'"
    ).fetchone()
    if setting_row and setting_row["default_json"] not in (None, "null"):
        try:
            max_depth = int(setting_row["default_json"])
        except (ValueError, TypeError):
            pass

    # Cargar categorías legacy
    legacy_cats = conn.execute(
        "SELECT id, name, parent_id FROM categories ORDER BY id"
    ).fetchall()

    # 1. name NULL o vacío
    for cat in legacy_cats:
        if cat["name"] is None or cat["name"].strip() == "":
            problems.append({
                "business_id": default_business_id,
                "id": cat["id"],
                "motivo": "Nombre de categoría NULL o vacío en legacy",
            })

    # 2. name duplicado
    name_counts = {}
    for cat in legacy_cats:
        name = cat["name"]
        if name:
            name_counts[name] = name_counts.get(name, 0) + 1
    for name, count in name_counts.items():
        if count > 1:
            problems.append({
                "business_id": default_business_id,
                "id": None,
                "motivo": f"Nombre de categoría duplicado en legacy: '{name}' ({count} veces)",
            })

    # 3. Auto-referencia
    for cat in legacy_cats:
        if cat["parent_id"] is not None and cat["parent_id"] == cat["id"]:
            problems.append({
                "business_id": default_business_id,
                "id": cat["id"],
                "motivo": f"Auto-referencia: parent_id = id ({cat['id']})",
            })

    # 4. Padre huérfano (parent_id no existe en legacy categories)
    legacy_ids = {cat["id"] for cat in legacy_cats}
    for cat in legacy_cats:
        if cat["parent_id"] is not None and cat["parent_id"] not in legacy_ids:
            problems.append({
                "business_id": default_business_id,
                "id": cat["id"],
                "motivo": f"Padre huérfano: parent_id={cat['parent_id']} no existe en categories legacy",
            })

    # 5. Ciclos (DFS 3-colores: 0=blanco, 1=gris, 2=negro)
    # Construir grafo legacy (solo para parent_ids que existen en legacy)
    graph = {cat["id"]: [] for cat in legacy_cats}
    for cat in legacy_cats:
        if cat["parent_id"] is not None and cat["parent_id"] in legacy_ids:
            graph[cat["parent_id"]].append(cat["id"])

    color = {cat["id"]: 0 for cat in legacy_cats}
    cycle_path = []

    def dfs(u):
        color[u] = 1  # gris
        cycle_path.append(u)
        for v in graph[u]:
            if color[v] == 0:
                if dfs(v):
                    return True
            elif color[v] == 1:
                # Ciclo detectado
                idx = cycle_path.index(v)
                cycle = cycle_path[idx:]
                problems.append({
                    "business_id": default_business_id,
                    "id": v,
                    "motivo": f"Ciclo en jerarquía: {' → '.join(str(x) for x in cycle)} → {v}",
                })
                return True
        color[u] = 2  # negro
        cycle_path.pop()
        return False

    for cat in legacy_cats:
        if color[cat["id"]] == 0:
            dfs(cat["id"])

    # 6. Profundidad > max_depth
    if not problems:  # Solo calcular si no hay errores previos
        # Memoización de profundidad
        depth_cache = {}

        def get_depth(u):
            if u in depth_cache:
                return depth_cache[u]
            cat = next((c for c in legacy_cats if c["id"] == u), None)
            if cat is None or cat["parent_id"] is None:
                depth_cache[u] = 1
            else:
                depth_cache[u] = get_depth(cat["parent_id"]) + 1
            return depth_cache[u]

        for cat in legacy_cats:
            d = get_depth(cat["id"])
            if d > max_depth:
                problems.append({
                    "business_id": default_business_id,
                    "id": cat["id"],
                    "motivo": f"Profundidad {d} excede max_category_depth={max_depth}",
                })

    # 7. Guardia 1:1 name legacy ↔ category nuevo (solo si V2 ya aplicó)
    # Verificar que cada name legacy tenga exactamente 1 categoría en el negocio migrado
    if default_business_id is not None:
        for cat in legacy_cats:
            if cat["name"]:
                count = conn.execute(
                    "SELECT COUNT(*) FROM category WHERE business_id = ? AND name = ?",
                    (default_business_id, cat["name"])
                ).fetchone()[0]
                if count == 0:
                    problems.append({
                        "business_id": default_business_id,
                        "id": cat["id"],
                        "motivo": f"Sin correspondencia en nuevo esquema: name='{cat['name']}'",
                    })
                elif count > 1:
                    problems.append({
                        "business_id": default_business_id,
                        "id": cat["id"],
                        "motivo": f"Mapeo ambiguo: name='{cat['name']}' tiene {count} categorías en nuevo esquema",
                    })

    return problems


def _apply_v5_category_hierarchy(conn: sqlite3.Connection) -> dict:
    """Mapea parent_id de categories legacy → nuevo esquema.

    - Usa business_id = MIN(id) (mismo criterio que V2)
    - Mapea legacy category id → new category id via name (1:1 garantizado por V2)
    - Orden topológico (Kahn) sobre parent_id para actualizar en orden seguro
    - Actualiza parent_id en category (tree_id ya es business_id desde V2)
    - Retorna trazabilidad: {categories, reparented, roots, max_depth}
    """
    tables = {r["name"] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    if "categories" not in tables:
        return {"migrated": False, "reason": "sin tabla legacy categories"}

    cols = {r["name"] for r in conn.execute("PRAGMA table_info(categories)")}
    has_parent = "parent_id" in cols
    if not has_parent:
        return {"migrated": False, "reason": "categories legacy sin parent_id"}

    # business_id migrado (mismo criterio que V2)
    cur = conn.execute("SELECT MIN(id) AS id FROM business")
    row = cur.fetchone()
    business_id = row["id"] if row and row["id"] is not None else None
    if business_id is None:
        raise MigrationError("No hay negocio para mapear categorías")

    # Cargar categorías legacy
    legacy_cats = conn.execute(
        "SELECT id, name, parent_id FROM categories ORDER BY id"
    ).fetchall()

    # Construir mapeo legacy_id → new_id via name (V2 preserva name)
    # V2 creó categories con name = legacy.name, así que join por name
    legacy_id_to_new_id = {}
    for row in conn.execute("""
        SELECT lc.id as legacy_id, c.id as new_id
        FROM categories lc
        JOIN category c ON c.name = lc.name AND c.business_id = ?
    """, (business_id,)):
        legacy_id_to_new_id[row["legacy_id"]] = row["new_id"]

    # Verificar guarda 1:1
    for cat in legacy_cats:
        if cat["id"] not in legacy_id_to_new_id:
            raise MigrationError(f"Sin correspondencia para legacy_id={cat['id']} name='{cat['name']}' en nuevo esquema")

    # Construir grafo legacy para orden topológico (Kahn)
    legacy_ids = {cat["id"] for cat in legacy_cats}
    indegree = {cat["id"]: 0 for cat in legacy_cats}
    adj = {cat["id"]: [] for cat in legacy_cats}
    for cat in legacy_cats:
        if cat["parent_id"] is not None:
            adj[cat["parent_id"]].append(cat["id"])
            indegree[cat["id"]] += 1

    # Kahn
    queue = [cid for cid, deg in indegree.items() if deg == 0]
    topo_order = []
    while queue:
        u = queue.pop(0)
        topo_order.append(u)
        for v in adj[u]:
            indegree[v] -= 1
            if indegree[v] == 0:
                queue.append(v)

    if len(topo_order) != len(legacy_ids):
        raise MigrationError("Ciclo residual en jerarquía legacy (debería haber sido detectado en validación)")

    # Actualizar parent_id en orden topológico (padres antes que hijos)
    reparented = 0
    roots = 0
    max_depth = 0
    depth_cache = {}

    for legacy_id in topo_order:
        cat = next(c for c in legacy_cats if c["id"] == legacy_id)
        new_id = legacy_id_to_new_id[cat["id"]]

        if cat["parent_id"] is not None:
            parent_new_id = legacy_id_to_new_id[cat["parent_id"]]
            conn.execute(
                "UPDATE category SET parent_id = ? WHERE business_id = ? AND id = ?",
                (parent_new_id, business_id, new_id)
            )
            reparented += 1
            # Calcular profundidad
            depth = depth_cache.get(cat["parent_id"], 0) + 1
        else:
            conn.execute(
                "UPDATE category SET parent_id = NULL WHERE business_id = ? AND id = ?",
                (business_id, new_id)
            )
            roots += 1
            depth = 1

        depth_cache[new_id] = depth
        if depth > max_depth:
            max_depth = depth

    return {
        "migrated": True,
        "business_id": business_id,
        "categories": len(legacy_cats),
        "reparented": reparented,
        "roots": roots,
        "max_depth": max_depth,
    }


# ---------------------------------------------------------------------------
# V6 — Ubicaciones de inventario (Fase 3, Sprint 1: P3-01)
# ---------------------------------------------------------------------------
V6_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS inventory_location (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        business_id INTEGER NOT NULL REFERENCES business(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        code TEXT,
        address TEXT,
        is_active INTEGER NOT NULL DEFAULT 1,
        UNIQUE (business_id, name),
        UNIQUE (business_id, id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_inventory_location_business ON inventory_location(business_id)",
    # Semilla: ubicación por defecto para cada negocio existente
    """
    INSERT OR IGNORE INTO inventory_location (business_id, name, code, address, is_active)
    SELECT id, 'Principal', 'PRINCIPAL', 'Ubicación principal por defecto', 1 FROM business
    """,
]


# ---------------------------------------------------------------------------
# V7 — Libro de movimientos y saldos de inventario (Fase 3, Sprint 2: P3-02, P3-03)
# ---------------------------------------------------------------------------
V7_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS stock_ledger_entry (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        business_id INTEGER NOT NULL REFERENCES business(id) ON DELETE CASCADE,
        date TEXT NOT NULL,
        type TEXT NOT NULL,                    -- in, out, transfer_in, transfer_out, adjustment
        variant_id INTEGER NOT NULL REFERENCES product_variant(id),
        location_id INTEGER NOT NULL REFERENCES inventory_location(id),
        quantity INTEGER NOT NULL,             -- cantidad en unidad base (QUANTITY_SCALE), positivo para entradas, negativo para salidas
        reference TEXT,                        -- referencia externa (orden compra, orden venta, etc.)
        user_id INTEGER,                       -- usuario que registra
        UNIQUE (business_id, id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS stock_balance (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        business_id INTEGER NOT NULL REFERENCES business(id) ON DELETE CASCADE,
        variant_id INTEGER NOT NULL REFERENCES product_variant(id),
        location_id INTEGER NOT NULL REFERENCES inventory_location(id),
        quantity_reserved INTEGER NOT NULL DEFAULT 0,      -- cantidad reservada
        quantity_available INTEGER NOT NULL DEFAULT 0,     -- cantidad disponible
        UNIQUE (business_id, variant_id, location_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_stock_ledger_business ON stock_ledger_entry(business_id)",
    "CREATE INDEX IF NOT EXISTS idx_stock_ledger_variant ON stock_ledger_entry(variant_id)",
    "CREATE INDEX IF NOT EXISTS idx_stock_ledger_location ON stock_ledger_entry(location_id)",
    "CREATE INDEX IF NOT EXISTS idx_stock_ledger_date ON stock_ledger_entry(date)",
    "CREATE INDEX IF NOT EXISTS idx_stock_balance_business ON stock_balance(business_id)",
    "CREATE INDEX IF NOT EXISTS idx_stock_balance_variant ON stock_balance(variant_id)",
    "CREATE INDEX IF NOT EXISTS idx_stock_balance_location ON stock_balance(location_id)",
]


MIGRATIONS: List[Migration] = [
    Migration(
        version=1,
        name="create_core_schema_fase1",
        checksum_source=_statements_checksum_source([SCHEMA_MIGRATION_DDL] + V1_STATEMENTS),
        apply=lambda conn: [conn.execute(s) for s in V1_STATEMENTS],
    ),
    Migration(
        version=2,
        name="migrate_legacy_baseline_data",
        checksum_source=inspect.getsource(_apply_v2_legacy_data),
        apply=_apply_v2_legacy_data,
    ),
    Migration(
        version=3,
        name="configuration_by_business",
        checksum_source=_statements_checksum_source(V3_STATEMENTS),
        apply=lambda conn: [conn.execute(s) for s in V3_STATEMENTS],
    ),
    Migration(
        version=4,
        name="standard_dimensions_and_uoms",
        checksum_source=_statements_checksum_source(V4_STATEMENTS),
        apply=lambda conn: [conn.execute(s) for s in V4_STATEMENTS],
    ),
    Migration(
        version=5,
        name="rebuild_legacy_category_hierarchy",
        checksum_source=inspect.getsource(_apply_v5_category_hierarchy),
        apply=_apply_v5_category_hierarchy,
    ),
    Migration(
        version=6,
        name="inventory_location",
        checksum_source=_statements_checksum_source(V6_STATEMENTS),
        apply=lambda conn: [conn.execute(s) for s in V6_STATEMENTS],
    ),
    Migration(
        version=7,
        name="stock_ledger_and_balance",
        checksum_source=_statements_checksum_source(V7_STATEMENTS),
        apply=lambda conn: [conn.execute(s) for s in V7_STATEMENTS],
    ),
]


class MigrationError(RuntimeError):
    pass


class MigrationRunner:
    """Aplica migraciones pendientes sobre una conexión abierta (FK ON)."""

    def __init__(self, conn: sqlite3.Connection, migrations: Optional[List[Migration]] = None):
        self.conn = conn
        self.migrations = sorted(migrations if migrations is not None else MIGRATIONS,
                                 key=lambda m: m.version)
        self._applied_cache = None
        self.conn.execute(SCHEMA_MIGRATION_DDL)

    def applied(self) -> dict:
        """{version: checksum} de migraciones ya aplicadas (cacheado tras migrate_db)."""
        if self._applied_cache is not None:
            return dict(self._applied_cache)
        return {r["version"]: r["checksum"] for r in
                self.conn.execute("SELECT version, checksum FROM schema_migration ORDER BY version")}

    def pending(self) -> List[Migration]:
        done = set(self.applied())
        return [m for m in self.migrations if m.version not in done]

    def _verify_applied_checksums(self):
        applied = self.applied()
        for m in self.migrations:
            if m.version in applied:
                expected = _checksum(m.checksum_source)
                if applied[m.version] != expected:
                    raise MigrationError(
                        f"Checksum alterado en migración {m.version}: registrado "
                        f"{applied[m.version]}, esperado {expected}")

    def migrate_all(self) -> List[int]:
        """Aplica pendientes, cada una en su propia transacción. Devuelve versiones aplicadas.

        Antes de aplicar V2 (migración de datos legacy), ejecuta pre-validación
        de datos inconsistentes. Si se encuentran problemas, lanza MigrationError
        con diagnóstico completo y NO aplica ninguna migración parcial.
        """
        self._verify_applied_checksums()
        applied_now = []
        for m in self.pending():
            # Pre-validación para V2 (datos legacy products/categories/sales)
            if m.version == 2:
                problems = _validate_legacy_data(self.conn)
                if problems:
                    raise MigrationError(
                        "Datos legacy inconsistentes. Corrija antes de migrar:\n"
                        + "\n".join(
                            f"  - id={p['id']} sku={p['sku']} motivo={p['motivo']}"
                            for p in problems
                        )
                    )

            # Pre-validación para V5 (jerarquía categorías legacy con parent_id)
            if m.version == 5:
                problems = _validate_legacy_category_hierarchy(self.conn)
                if problems:
                    raise MigrationError(
                        "Jerarquía legacy inconsistente. Corrija antes de migrar:\n"
                        + "\n".join(
                            f"  - business_id={p['business_id']} id={p['id']} motivo={p['motivo']}"
                            for p in problems
                        )
                    )

            # Pre-validación para V7 (verificar que tablas requeridas existen)
            if m.version == 7:
                tables = {r["name"] for r in self.conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'")}
                required = {"inventory_location", "product_variant"}
                missing = required - tables
                if missing:
                    raise MigrationError(
                        f"Faltan tablas requeridas para V7: {missing}"
                    )

            checksum = _checksum(m.checksum_source)
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                t0 = time.perf_counter()
                m.apply(self.conn)
                elapsed_ms = int((time.perf_counter() - t0) * 1000)
                self.conn.execute(
                    "INSERT INTO schema_migration (version, applied_at, checksum, execution_time_ms)"
                    " VALUES (?, ?, ?, ?)",
                    (m.version, datetime.now(timezone.utc).isoformat(), checksum, elapsed_ms),
                )
                self.conn.commit()
            except BaseException:
                self.conn.rollback()   # la migración falla completa: no queda nada registrado
                raise
            applied_now.append(m.version)
        return applied_now

    def verify_integrity(self):
        """Verifica integridad referencial y física; lanza si hay violations."""
        fk_violations = self.conn.execute("PRAGMA foreign_key_check").fetchall()
        if fk_violations:
            raise MigrationError(f"foreign_key_check reportó violaciones: {[tuple(r) for r in fk_violations]}")
        integrity = self.conn.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise MigrationError(f"integrity_check: {integrity}")


def migrate_db(db_path, backup: bool = True) -> MigrationRunner:
    """Migra un archivo de base de datos existente (o crea uno nuevo).

    Requisito C: si el archivo existe y backup=True, se copia primero a
    `<db>.bak-<aaaaMMddHHmmss>` (recuperación ante fallos, ver docs/MIGRACIONES.md).
    """
    path = Path(db_path)
    if backup and path.exists():
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f")
        shutil.copy2(path, path.with_name(f"{path.name}.bak-{stamp}"))
    conn = connect(path)
    try:
        runner = MigrationRunner(conn)
        runner.migrate_all()
        runner.verify_integrity()
        runner._applied_cache = runner.applied()  # snapshot antes de cerrar
    finally:
        conn.close()
    return runner
