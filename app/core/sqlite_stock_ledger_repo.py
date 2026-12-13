"""Repositorio de libro de movimientos y saldos de inventario (Fase 3, Sprint 2: P3-02, P3-03).

Comparte la conexión del UnitOfWork. Aislamiento por business_id.
"""

import threading
from app.core.models import StockLedgerEntry, StockBalance


class SQLiteStockLedgerRepository:
    # Lock global para serializar operaciones de stock en SQLite multi-hilo
    _stock_lock = threading.Lock()

    def __init__(self, conn):
        self.conn = conn

    # ------------------------------ STOCK LEDGER ENTRY ------------------------------
    def add_entry(self, entry: StockLedgerEntry) -> StockLedgerEntry:
        """Registra una entrada en el libro de movimientos."""
        cur = self.conn.execute(
            """INSERT INTO stock_ledger_entry
               (business_id, date, type, variant_id, location_id, quantity, reference, user_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (entry.business_id, entry.date, entry.type, entry.variant_id,
             entry.location_id, entry.quantity, entry.reference, entry.user_id),
        )
        entry.id = cur.lastrowid
        return entry

    def _entry_from_row(self, row) -> StockLedgerEntry:
        return StockLedgerEntry(
            id=row["id"],
            business_id=row["business_id"],
            date=row["date"],
            type=row["type"],
            variant_id=row["variant_id"],
            location_id=row["location_id"],
            quantity=row["quantity"],
            reference=row["reference"],
            user_id=row["user_id"],
        )

    def get_entry(self, business_id: int, entry_id: int) -> StockLedgerEntry | None:
        row = self.conn.execute(
            "SELECT * FROM stock_ledger_entry WHERE business_id = ? AND id = ?",
            (business_id, entry_id),
        ).fetchone()
        return self._entry_from_row(row) if row else None

    def list_entries(self, business_id: int,
                     variant_id: int | None = None,
                     location_id: int | None = None,
                     type_: str | None = None,
                     date_from: str | None = None,
                     date_to: str | None = None,
                     limit: int = 100) -> list[StockLedgerEntry]:
        """Lista entradas del libro con filtros opcionales."""
        sql = "SELECT * FROM stock_ledger_entry WHERE business_id = ?"
        params = [business_id]

        if variant_id is not None:
            sql += " AND variant_id = ?"
            params.append(variant_id)
        if location_id is not None:
            sql += " AND location_id = ?"
            params.append(location_id)
        if type_ is not None:
            sql += " AND type = ?"
            params.append(type_)
        if date_from is not None:
            sql += " AND date >= ?"
            params.append(date_from)
        if date_to is not None:
            sql += " AND date <= ?"
            params.append(date_to)

        sql += " ORDER BY date DESC, id DESC LIMIT ?"
        params.append(limit)

        rows = self.conn.execute(sql, params).fetchall()
        return [self._entry_from_row(r) for r in rows]

    # ------------------------------ STOCK BALANCE ------------------------------
    def get_balance(self, business_id: int, variant_id: int, location_id: int) -> StockBalance | None:
        """Obtiene el saldo actual para una variante en una ubicación."""
        row = self.conn.execute(
            """SELECT * FROM stock_balance
               WHERE business_id = ? AND variant_id = ? AND location_id = ?""",
            (business_id, variant_id, location_id),
        ).fetchone()
        if not row:
            return None
        return StockBalance(
            id=row["id"],
            business_id=row["business_id"],
            variant_id=row["variant_id"],
            location_id=row["location_id"],
            quantity_reserved=row["quantity_reserved"],
            quantity_available=row["quantity_available"],
        )

    def get_or_create_balance(self, business_id: int, variant_id: int, location_id: int) -> StockBalance:
        """Obtiene el saldo o crea uno nuevo con ceros."""
        balance = self.get_balance(business_id, variant_id, location_id)
        if balance:
            return balance
        cur = self.conn.execute(
            """INSERT INTO stock_balance (business_id, variant_id, location_id, quantity_reserved, quantity_available)
               VALUES (?, ?, ?, 0, 0)""",
            (business_id, variant_id, location_id),
        )
        return StockBalance(
            id=cur.lastrowid,
            business_id=business_id,
            variant_id=variant_id,
            location_id=location_id,
            quantity_reserved=0,
            quantity_available=0,
        )

    def adjust_balance(self, business_id: int, variant_id: int, location_id: int,
                       delta_available: int = 0, delta_reserved: int = 0,
                       force: bool = False) -> StockBalance:
        """Ajusta el saldo (incrementa/decrementa disponible y/o reservado).
        
        Si force=True, permite saldo disponible negativo (para force=True en ventas).
        """
        balance = self.get_or_create_balance(business_id, variant_id, location_id)

        new_available = balance.quantity_available + delta_available
        new_reserved = balance.quantity_reserved + delta_reserved

        if not force and new_available < 0:
            raise ValueError("Saldo disponible no puede ser negativo")
        if new_reserved < 0:
            raise ValueError("Saldo reservado no puede ser negativo")

        self.conn.execute(
            """UPDATE stock_balance
               SET quantity_available = ?, quantity_reserved = ?
               WHERE business_id = ? AND variant_id = ? AND location_id = ?""",
            (new_available, new_reserved, business_id, variant_id, location_id),
        )

        return StockBalance(
            id=balance.id,
            business_id=business_id,
            variant_id=variant_id,
            location_id=location_id,
            quantity_reserved=new_reserved,
            quantity_available=new_available,
        )

    def reserve_stock(self, business_id: int, variant_id: int, location_id: int, quantity: int) -> StockBalance:
        """Reserva stock (mueve de disponible a reservado)."""
        return self.adjust_balance(business_id, variant_id, location_id,
                                   delta_available=-quantity, delta_reserved=quantity)

    def release_reservation(self, business_id: int, variant_id: int, location_id: int, quantity: int) -> StockBalance:
        """Libera reserva (mueve de reservado a disponible)."""
        return self.adjust_balance(business_id, variant_id, location_id,
                                   delta_available=quantity, delta_reserved=-quantity)

    def decrement_stock_if_available(self, business_id: int, variant_id: int, location_id: int, quantity: int) -> bool:
        """Descuenta stock atómicamente solo si hay suficiente disponible.
        
        Returns True si el descuento se aplicó, False si no había stock suficiente.
        """
        cur = self.conn.execute(
            """UPDATE stock_balance
               SET quantity_available = quantity_available - ?
               WHERE business_id = ? AND variant_id = ? AND location_id = ?
               AND quantity_available >= ?""",
            (quantity, business_id, variant_id, location_id, quantity),
        )
        return cur.rowcount > 0

    def decrement_and_get_balance(self, business_id: int, variant_id: int, location_id: int, quantity: int) -> StockBalance | None:
        """Descuenta stock atómicamente y retorna el nuevo saldo.
        
        Returns el nuevo saldo si el descuento se aplicó, None si no había stock suficiente.
        Usa lock global + RETURNING clause (SQLite 3.35+) para atomicidad completa en multi-hilo.
        """
        with self._stock_lock:
            # Usar RETURNING clause para atomicidad completa (SQLite 3.35+)
            cur = self.conn.execute(
                """UPDATE stock_balance
                   SET quantity_available = quantity_available - ?
                   WHERE business_id = ? AND variant_id = ? AND location_id = ?
                   AND quantity_available >= ?
                   RETURNING id, business_id, variant_id, location_id, 
                           quantity_reserved, quantity_available""",
                (quantity, business_id, variant_id, location_id, quantity),
            )
            row = cur.fetchone()
            if not row:
                return None
            return StockBalance(
                id=row["id"],
                business_id=row["business_id"],
                variant_id=row["variant_id"],
                location_id=row["location_id"],
                quantity_reserved=row["quantity_reserved"],
                quantity_available=row["quantity_available"],
            )

    def list_balances(self, business_id: int,
                      variant_id: int | None = None,
                      location_id: int | None = None) -> list[StockBalance]:
        """Lista saldos con filtros opcionales."""
        sql = "SELECT * FROM stock_balance WHERE business_id = ?"
        params = [business_id]

        if variant_id is not None:
            sql += " AND variant_id = ?"
            params.append(variant_id)
        if location_id is not None:
            sql += " AND location_id = ?"
            params.append(location_id)

        sql += " ORDER BY variant_id, location_id"
        rows = self.conn.execute(sql, params).fetchall()
        return [
            StockBalance(
                id=r["id"],
                business_id=r["business_id"],
                variant_id=r["variant_id"],
                location_id=r["location_id"],
                quantity_reserved=r["quantity_reserved"],
                quantity_available=r["quantity_available"],
            ) for r in rows
        ]

    # ------------------------------ ATOMIC OPERATIONS ------------------------------
    def record_movement_and_adjust(self, entry: StockLedgerEntry,
                                   delta_available: int = 0, delta_reserved: int = 0) -> tuple[StockLedgerEntry, StockBalance]:
        """Registra movimiento y ajusta saldo en una transacción atómica.

        Usado por servicios para asegurar consistencia movimiento-saldo.
        """
        # Registrar entrada
        added_entry = self.add_entry(entry)

        # Ajustar saldo
        balance = self.adjust_balance(
            entry.business_id, entry.variant_id, entry.location_id,
            delta_available=delta_available, delta_reserved=delta_reserved
        )

        return added_entry, balance