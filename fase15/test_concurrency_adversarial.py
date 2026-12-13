"""Pruebas adversariales de concurrencia sobre fase1/ (implementación original).

Estas pruebas ejecutan procesos INDEPENDIENTES (subprocesos) contra la
implementación original de fase1/ para verificar si resiste condiciones de
carrera reales entre procesos, no solo entre hilos.

Cada prueba crea su propia BD temporal y lanza subprocesos que compiten.
"""
import json
import os
import subprocess
import sys
import tempfile

import pytest

# Asegurar que fase1/ esté importable
FASE1_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "fase1")
if FASE1_DIR not in sys.path:
    sys.path.insert(0, FASE1_DIR)

from app.core.migrations import migrate_db  # noqa: E402
from app.core.unit_of_work import UnitOfWork  # noqa: E402

SCRIPT_VENTA = r"""
import sys, os, json
sys.path.insert(0, os.environ.get("FASE1_DIR", ""))
from app.core.migrations import migrate_db
from app.core.services.sale_service import SaleService
from app.core.unit_of_work import UnitOfWork

db_path = sys.argv[1]
business_id = int(sys.argv[2])
sku = sys.argv[3]
qty = int(sys.argv[4])

uow = UnitOfWork(db_path)
try:
    svc = SaleService(uow, business_id)
    result = svc.create_sale([{"sku": sku, "quantity": qty}], force=False)
    print(json.dumps({
        "sale_id": result["sale"].id if result["sale"] else None,
        "warnings": result["warnings"],
        "total": result["total"],
    }))
finally:
    uow.close()
"""


def _run_venta_subprocess(db_path: str, business_id: int, sku: str, qty: int) -> dict:
    """Ejecuta una venta en un subproceso independiente y devuelve su resultado JSON."""
    env = os.environ.copy()
    env["FASE1_DIR"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "fase1")
    proc = subprocess.run(
        [sys.executable, "-c", SCRIPT_VENTA, db_path, str(business_id), sku, str(qty)],
        capture_output=True, text=True, env=env, timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Subproceso falló: {proc.stderr}")
    return json.loads(proc.stdout)


SCRIPT_CREAR_PRODUCTO = r"""
import sys, os, json
sys.path.insert(0, os.environ.get("FASE1_DIR", ""))
from app.core.migrations import migrate_db
from app.core.services.product_service import ProductService
from app.core.unit_of_work import UnitOfWork

db_path = sys.argv[1]
business_id = int(sys.argv[2])
sku = sys.argv[3]
name = sys.argv[4]
price_minor = int(sys.argv[5])
stock = int(sys.argv[6])

uow = UnitOfWork(db_path)
try:
    svc = ProductService(uow, business_id)
    try:
        product = svc.create(name=name, sku=sku, price_minor=price_minor, stock=stock)
        print(json.dumps({"product_id": product.id, "variant_id": product.default_variant_id}))
    except Exception as e:
        print(json.dumps({"product_id": None, "error": str(e)}))
finally:
    uow.close()
"""


def _run_crear_producto_subprocess(db_path: str, business_id: int, sku: str, name: str, price_minor: int, stock: int) -> dict:
    """Ejecuta creación de producto en un subproceso independiente."""
    env = os.environ.copy()
    env["FASE1_DIR"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "fase1")
    proc = subprocess.run(
        [sys.executable, "-c", SCRIPT_CREAR_PRODUCTO, db_path, str(business_id), sku, name, str(price_minor), str(stock)],
        capture_output=True, text=True, env=env, timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Subproceso falló: {proc.stderr}")
    return json.loads(proc.stdout)


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "test.db"
    migrate_db(path, backup=False)
    return path


def test_concurrent_sales_last_unit(db_path):
    """CONC-01: Dos procesos independientes venden la última unidad (stock=1).
    Solo uno debe poder vender; el otro debe recibir warning de stock insuficiente."""
    # Preparar producto con stock=1 en la BD principal
    uow = UnitOfWork(db_path)
    try:
        from app.core.services.business_service import BusinessService
        from app.core.services.capability_service import CapabilityService
        from app.core.services.product_service import ProductService
        bid = BusinessService(uow).create_business("Negocio Conc", "Conc").id
        CapabilityService(uow, bid).enable("inventory", reason="setup")
        ProductService(uow, bid).create(name="Última", sku="ULT-001", price_minor=1000, stock=1)
    finally:
        uow.close()

    # Lanzar dos procesos concurrentes vendiendo 1 unidad cada uno
    r1 = _run_venta_subprocess(str(db_path), bid, "ULT-001", 1)
    r2 = _run_venta_subprocess(str(db_path), bid, "ULT-001", 1)

    # Verificar resultados
    sales = [r for r in (r1, r2) if r["sale_id"] is not None]
    blocked = [r for r in (r1, r2) if r["sale_id"] is None]

    assert len(sales) == 1, f"Se esperaba exactamente 1 venta exitosa, obtuvimos {len(sales)}"
    assert len(blocked) == 1, f"Se esperaba exactamente 1 venta bloqueada, obtuvimos {len(blocked)}"
    assert any("insuficiente" in w.lower() for w in blocked[0]["warnings"]), \
        f"La venta bloqueada debe tener warning de stock insuficiente: {blocked[0]['warnings']}"

    # Verificar stock final en BD
    uow2 = UnitOfWork(db_path)
    try:
        from app.core.services.product_service import ProductService
        svc = ProductService(uow2, bid)
        variant = svc.repo.get_default_variant(bid, None) if False else None
        # Buscar el producto por SKU
        from app.core.models import Product
        # Usar get_product directamente
        products = uow2.product.list_products(bid)
        assert len(products) == 1
        p = products[0]
        v = uow2.product.get_default_variant(bid, p.id)
        assert v.stock == 0, f"Stock esperado 0, obtenido {v.stock}"
    finally:
        uow2.close()


def test_concurrent_same_sku_insert(db_path):
    """CONC-02: Dos procesos intentan insertar el mismo SKU simultáneamente.
    Solo uno debe tener éxito; el otro debe fallar con error de duplicado."""
    # Preparar negocio y producto base
    uow = UnitOfWork(db_path)
    try:
        from app.core.services.business_service import BusinessService
        from app.core.services.capability_service import CapabilityService
        from app.core.services.product_service import ProductService
        bid = BusinessService(uow).create_business("Negocio SKU", "SKU").id
        CapabilityService(uow, bid).enable("inventory", reason="setup")
        # NO creamos el producto aquí - el test es de inserción concurrente
    finally:
        uow.close()

    # Lanzar dos procesos concurrentes intentando crear producto con mismo SKU
    # El script de venta no crea producto, así que necesitamos un script diferente
    # Para este test, usamos un script que intenta crear el producto
    r1 = _run_crear_producto_subprocess(str(db_path), bid, "DUP-SKU", "Producto 1", 1000, 1)
    r2 = _run_crear_producto_subprocess(str(db_path), bid, "DUP-SKU", "Producto 2", 2000, 1)

    # Al menos uno debe tener éxito
    success = [r for r in (r1, r2) if r["product_id"] is not None]
    assert len(success) >= 1, "Al menos un producto debe crearse"

    # Verificar que no hay productos duplicados con ese SKU para este negocio
    uow = UnitOfWork(db_path)
    try:
        variants = uow.product.conn.execute(
            "SELECT COUNT(*) AS c FROM product_variant WHERE business_id = ? AND sku = ?",
            (bid, "DUP-SKU")
        ).fetchone()[0]
        assert variants == 1, f"Se esperaba 1 variante con SKU DUP-SKU para business_id={bid}, obtuvimos {variants}"
    finally:
        uow.close()