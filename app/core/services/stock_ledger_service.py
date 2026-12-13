"""Servicio de libro de movimientos y saldos de inventario (Fase 3, Sprint 2: P3-02, P3-03).

Gestiona movimientos de stock (entradas, salidas, transferencias, ajustes)
y mantiene saldos por variante y ubicación.
"""

from datetime import datetime
from app.core.models import StockLedgerEntry, StockBalance
from app.core.sqlite_stock_ledger_repo import SQLiteStockLedgerRepository


class StockLedgerService:
    def __init__(self, uow, business_id: int):
        self.uow = uow
        self.business_id = business_id
        self.repo = uow.stock_ledger

    # ------------------------------ TIPOS DE MOVIMIENTO ------------------------------
    VALID_TYPES = {"in", "out", "transfer_in", "transfer_out", "adjustment"}

    def _validate_type(self, type_: str):
        if type_ not in self.VALID_TYPES:
            raise ValueError(f"Tipo de movimiento inválido: '{type_}'. Válidos: {self.VALID_TYPES}")

    # ------------------------------ MOVIMIENTOS ------------------------------
    def record_in(self, variant_id: int, location_id: int, quantity: int,
                  reference: str | None = None, user_id: int | None = None,
                  date: str | None = None) -> StockLedgerEntry:
        """Registra entrada de stock (compra, producción, ajuste positivo)."""
        if quantity <= 0:
            raise ValueError("La cantidad debe ser positiva")
        self._validate_type("in")

        with self.uow.transaction():
            entry = StockLedgerEntry(
                business_id=self.business_id,
                date=date or datetime.utcnow().isoformat(),
                type="in",
                variant_id=variant_id,
                location_id=location_id,
                quantity=quantity,
                reference=reference,
                user_id=user_id,
            )
            _, balance = self.repo.record_movement_and_adjust(entry, delta_available=quantity)
            return entry

    def record_out(self, variant_id: int, location_id: int, quantity: int,
                   reference: str | None = None, user_id: int | None = None,
                   date: str | None = None) -> StockLedgerEntry:
        """Registra salida de stock (venta, consumo, ajuste negativo)."""
        if quantity <= 0:
            raise ValueError("La cantidad debe ser positiva")
        self._validate_type("out")

        with self.uow.transaction():
            # Verificar disponibilidad
            balance = self.repo.get_balance(self.business_id, variant_id, location_id)
            if not balance or balance.quantity_available < quantity:
                raise ValueError(f"Stock insuficiente: disponible {balance.quantity_available if balance else 0}, solicitado {quantity}")

            entry = StockLedgerEntry(
                business_id=self.business_id,
                date=date or datetime.utcnow().isoformat(),
                type="out",
                variant_id=variant_id,
                location_id=location_id,
                quantity=-quantity,  # negativo para salidas
                reference=reference,
                user_id=user_id,
            )
            _, balance = self.repo.record_movement_and_adjust(entry, delta_available=-quantity)
            return entry

    def record_transfer_out(self, variant_id: int, from_location_id: int, quantity: int,
                            reference: str | None = None, user_id: int | None = None,
                            date: str | None = None) -> StockLedgerEntry:
        """Registra salida por transferencia (origen)."""
        if quantity <= 0:
            raise ValueError("La cantidad debe ser positiva")

        with self.uow.transaction():
            balance = self.repo.get_balance(self.business_id, variant_id, from_location_id)
            if not balance or balance.quantity_available < quantity:
                raise ValueError(f"Stock insuficiente en origen: disponible {balance.quantity_available if balance else 0}")

            entry = StockLedgerEntry(
                business_id=self.business_id,
                date=date or datetime.utcnow().isoformat(),
                type="transfer_out",
                variant_id=variant_id,
                location_id=from_location_id,
                quantity=-quantity,
                reference=reference,
                user_id=user_id,
            )
            self.repo.record_movement_and_adjust(entry, delta_available=-quantity)
            return entry

    def record_transfer_in(self, variant_id: int, to_location_id: int, quantity: int,
                           reference: str | None = None, user_id: int | None = None,
                           date: str | None = None) -> StockLedgerEntry:
        """Registra entrada por transferencia (destino)."""
        if quantity <= 0:
            raise ValueError("La cantidad debe ser positiva")

        with self.uow.transaction():
            entry = StockLedgerEntry(
                business_id=self.business_id,
                date=date or datetime.utcnow().isoformat(),
                type="transfer_in",
                variant_id=variant_id,
                location_id=to_location_id,
                quantity=quantity,
                reference=reference,
                user_id=user_id,
            )
            self.repo.record_movement_and_adjust(entry, delta_available=quantity)
            return entry

    def transfer(self, variant_id: int, from_location_id: int, to_location_id: int, quantity: int,
                 reference: str | None = None, user_id: int | None = None,
                 date: str | None = None) -> tuple[StockLedgerEntry, StockLedgerEntry]:
        """Ejecuta transferencia completa (out + in) atómicamente."""
        if from_location_id == to_location_id:
            raise ValueError("Origen y destino deben ser diferentes")

        with self.uow.transaction():
            out_entry = self.record_transfer_out(variant_id, from_location_id, quantity, reference, user_id, date)
            in_entry = self.record_transfer_in(variant_id, to_location_id, quantity, reference, user_id, date)
            return out_entry, in_entry

    def record_adjustment(self, variant_id: int, location_id: int, quantity: int,
                          reference: str | None = None, user_id: int | None = None,
                          date: str | None = None) -> StockLedgerEntry:
        """Registra ajuste de inventario (positivo o negativo)."""
        if quantity == 0:
            raise ValueError("La cantidad del ajuste no puede ser cero")

        with self.uow.transaction():
            entry = StockLedgerEntry(
                business_id=self.business_id,
                date=date or datetime.utcnow().isoformat(),
                type="adjustment",
                variant_id=variant_id,
                location_id=location_id,
                quantity=quantity,  # puede ser positivo o negativo
                reference=reference,
                user_id=user_id,
            )
            delta_available = quantity
            self.repo.record_movement_and_adjust(entry, delta_available=delta_available)
            return entry

    # ------------------------------ CONSULTAS ------------------------------
    def get_entry(self, entry_id: int) -> StockLedgerEntry:
        entry = self.repo.get_entry(self.business_id, entry_id)
        if not entry:
            raise ValueError("Movimiento no encontrado")
        return entry

    def list_movements(self, variant_id: int | None = None,
                       location_id: int | None = None,
                       type_: str | None = None,
                       date_from: str | None = None,
                       date_to: str | None = None,
                       limit: int = 100) -> list[StockLedgerEntry]:
        return self.repo.list_entries(
            self.business_id, variant_id, location_id, type_,
            date_from, date_to, limit
        )

    # ------------------------------ SALDOS ------------------------------
    def get_balance(self, variant_id: int, location_id: int) -> StockBalance | None:
        """Obtiene saldo actual (None si no existe)."""
        return self.repo.get_balance(self.business_id, variant_id, location_id)

    def get_available(self, variant_id: int, location_id: int) -> int:
        """Obtiene cantidad disponible (0 si no existe saldo)."""
        balance = self.repo.get_balance(self.business_id, variant_id, location_id)
        return balance.quantity_available if balance else 0

    def get_reserved(self, variant_id: int, location_id: int) -> int:
        """Obtiene cantidad reservada (0 si no existe saldo)."""
        balance = self.repo.get_balance(self.business_id, variant_id, location_id)
        return balance.quantity_reserved if balance else 0

    def get_total_available(self, variant_id: int) -> int:
        """Total disponible en todas las ubicaciones."""
        balances = self.repo.list_balances(self.business_id, variant_id=variant_id)
        return sum(b.quantity_available for b in balances)

    def list_balances(self, variant_id: int | None = None,
                      location_id: int | None = None) -> list[StockBalance]:
        return self.repo.list_balances(self.business_id, variant_id, location_id)

    # ------------------------------ RESERVAS ------------------------------
    def reserve(self, variant_id: int, location_id: int, quantity: int) -> StockBalance:
        """Reserva stock (mueve de disponible a reservado)."""
        if quantity <= 0:
            raise ValueError("La cantidad a reservar debe ser positiva")

        with self.uow.transaction():
            balance = self.repo.get_balance(self.business_id, variant_id, location_id)
            if not balance or balance.quantity_available < quantity:
                raise ValueError(f"Stock insuficiente para reservar: disponible {balance.quantity_available if balance else 0}")

            return self.repo.reserve_stock(self.business_id, variant_id, location_id, quantity)

    def release_reservation(self, variant_id: int, location_id: int, quantity: int) -> StockBalance:
        """Libera reserva (mueve de reservado a disponible)."""
        if quantity <= 0:
            raise ValueError("La cantidad a liberar debe ser positiva")

        with self.uow.transaction():
            return self.repo.release_reservation(self.business_id, variant_id, location_id, quantity)