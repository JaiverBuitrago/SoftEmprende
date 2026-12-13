"""Unidad de trabajo (UnitOfWork) — Tarea 1.2.

Una única conexión compartida por todos los repositorios, de modo que venta +
detalles + stock participen de UNA MISMA transacción atómica.

Uso:
    with UnitOfWork(db_path) as uow:      # BEGIN IMMEDIATE ... COMMIT/ROLLBACK + close
        ...

    # o transacción reutilizable sin cerrar la conexión (usado por los servicios):
    with uow.transaction():
        ...

- BEGIN IMMEDIATE al entrar: bloquea escritores desde el inicio, evitando que
  dos ventas validen el mismo stock simultáneamente (sobreventa).
- Ante cualquier excepción se hace ROLLBACK completo y la conexión SIEMPRE se
  cierra (cierre garantizado también ante errores).
- transaction() admite anidamiento (contador de profundidad): sólo la capa
  externa hace BEGIN/COMMIT/ROLLBACK.
"""

from contextlib import contextmanager

from app.core.db import connect


class UnitOfWork:
    def __init__(self, db_path):
        self.db_path = str(db_path)
        self.conn = connect(self.db_path)
        self._depth = 0
        self._closed = False
        self._tx = None

        # Repositorios que comparten ESTA conexión (venta + detalles + stock atómicos)
        from app.core.sqlite_business_repo import SQLiteBusinessRepository
        from app.core.sqlite_capability_repo import SQLiteCapabilityRepository
        from app.core.sqlite_category_repo import SQLiteCategoryRepository
        from app.core.sqlite_product_repo import SQLiteProductRepository
        from app.core.sqlite_sale_repo import SQLiteSaleRepository
        from app.core.sqlite_setting_repo import SQLiteSettingRepository
        from app.core.sqlite_uom_repo import SQLiteUomRepository
        from app.core.sqlite_inventory_location_repo import SQLiteInventoryLocationRepository
        from app.core.sqlite_stock_ledger_repo import SQLiteStockLedgerRepository

        self.business = SQLiteBusinessRepository(self.conn)
        self.capability = SQLiteCapabilityRepository(self.conn)
        self.category = SQLiteCategoryRepository(self.conn)
        self.product = SQLiteProductRepository(self.conn)
        self.sale = SQLiteSaleRepository(self.conn)
        self.setting = SQLiteSettingRepository(self.conn)
        self.uom = SQLiteUomRepository(self.conn)
        self.inventory_location = SQLiteInventoryLocationRepository(self.conn)
        self.stock_ledger = SQLiteStockLedgerRepository(self.conn)

    @property
    def closed(self) -> bool:
        return self._closed

    @contextmanager
    def transaction(self):
        """Transacción explícita con anidamiento. No cierra la conexión."""
        if self._closed:
            raise RuntimeError("UnitOfWork ya está cerrado")
        if self._depth == 0:
            self.conn.execute("BEGIN IMMEDIATE")
        self._depth += 1
        try:
            yield self
        except BaseException:
            if self._depth == 1:
                self.conn.rollback()
            raise
        else:
            if self._depth == 1:
                self.conn.commit()
        finally:
            self._depth -= 1

    # Protocolo context manager: la capa externa confirma/revierte y CIERRA.
    def __enter__(self):
        self._tx = self.transaction()
        self._tx.__enter__()
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            self._tx.__exit__(exc_type, exc, tb)
        finally:
            if self._depth == 0:
                self.close()
        return False

    def close(self):
        """Cierre idempotente; revierte cualquier transacción pendiente."""
        if not self._closed:
            try:
                if self.conn.in_transaction:
                    self.conn.rollback()
            finally:
                self.conn.close()
                self._closed = True
