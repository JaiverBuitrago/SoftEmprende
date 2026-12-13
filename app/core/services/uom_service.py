"""Servicio de Unidades de Medida (UoM) — Fase 2, Sprint 3 (P2-03).

Gestiona dimensiones y unidades de medida globales (catálogo maestro).
Provee conversiones entre unidades de la misma dimensión.
"""

import sqlite3
from app.core.models import UomDimension, Uom
from app.core.sqlite_uom_repo import SQLiteUomRepository


class UomService:
    def __init__(self, uow):
        self.uow = uow
        self.repo = uow.uom

    # ------------------------------ DIMENSION ------------------------------
    def create_dimension(self, code: str) -> UomDimension:
        """Crea una dimensión (count, mass, volume, length, etc.)."""
        if not code or not code.strip():
            raise ValueError("El código de dimensión no puede estar vacío")
        code = code.strip().lower()
        existing = self.repo.get_dimension_by_code(code)
        if existing:
            raise ValueError(f"La dimensión '{code}' ya existe")
        with self.uow.transaction():
            return self.repo.add_dimension(UomDimension(code=code))

    def get_dimension(self, code: str) -> UomDimension:
        dim = self.repo.get_dimension_by_code(code)
        if not dim:
            raise ValueError(f"Dimensión '{code}' no encontrada")
        return dim

    def list_dimensions(self) -> list[UomDimension]:
        return self.repo.list_dimensions()

    # ------------------------------ UOM ------------------------------
    def create_uom(self, dimension_code: str, code: str, symbol: str,
                   factor_to_base: int = 1, rounding_increment: int = 1,
                   allow_fraction: bool = False) -> Uom:
        """Crea una unidad de medida dentro de una dimensión."""
        dimension = self.get_dimension(dimension_code)
        
        if not code or not code.strip():
            raise ValueError("El código de UoM no puede estar vacío")
        code = code.strip()
        
        if self.repo.get_uom_by_code(code):
            raise ValueError(f"La unidad '{code}' ya existe")
        
        if not symbol or not symbol.strip():
            raise ValueError("El símbolo no puede estar vacío")
        
        if factor_to_base <= 0:
            raise ValueError("factor_to_base debe ser > 0")
        
        if rounding_increment <= 0:
            raise ValueError("rounding_increment debe ser > 0")

        # ALTO-2: Enforce single base unit per dimension
        if factor_to_base == 1 and self.repo.has_active_base_uom(dimension.id):
            raise ValueError(f"La dimensión '{dimension.code}' ya tiene una unidad base activa (factor_to_base=1)")

        uom = Uom(
            dimension_id=dimension.id, code=code, symbol=symbol.strip(),
            factor_to_base=factor_to_base, rounding_increment=rounding_increment,
            allow_fraction=allow_fraction,
        )
        with self.uow.transaction():
            try:
                return self.repo.add_uom(uom)
            except sqlite3.IntegrityError as e:
                if "UNIQUE constraint failed: uom.code" in str(e):
                    raise ValueError(f"La unidad '{code}' ya existe")
                raise

    def get_uom(self, code: str) -> Uom:
        uom = self.repo.get_uom_by_code(code)
        if not uom:
            raise ValueError(f"Unidad '{code}' no encontrada")
        return uom

    def get_uom_by_id(self, uom_id: int) -> Uom:
        uom = self.repo.get_uom(uom_id)
        if not uom:
            raise ValueError(f"Unidad ID {uom_id} no encontrada")
        return uom

    def list_uoms(self, dimension_code: str | None = None, active_only: bool = True) -> list[Uom]:
        if dimension_code:
            return self.repo.list_uoms_by_dimension_code(dimension_code, active_only)
        dim_id = None
        if dimension_code:
            dim = self.repo.get_dimension_by_code(dimension_code)
            dim_id = dim.id if dim else None
        return self.repo.list_uoms(dimension_id=dim_id, active_only=active_only)

    def update_uom(self, uom_id: int, symbol: str | None = None,
                   factor_to_base: int | None = None,
                   rounding_increment: int | None = None,
                   allow_fraction: bool | None = None,
                   is_active: bool | None = None) -> Uom:
        """Actualiza una UoM existente."""
        with self.uow.transaction():
            uom = self.repo.get_uom(uom_id)
            if not uom:
                raise ValueError(f"Unidad ID {uom_id} no encontrada")

            # ALTO-2: Prevent changing base unit status
            if factor_to_base is not None:
                if factor_to_base <= 0:
                    raise ValueError("factor_to_base debe ser > 0")
                if uom.factor_to_base == 1 and factor_to_base != 1:
                    # Trying to change base unit to non-base
                    raise ValueError("No se puede cambiar una unidad base (factor_to_base=1) a no base")
                if factor_to_base == 1 and uom.factor_to_base != 1:
                    # Trying to make another unit base
                    if self.repo.has_active_base_uom(uom.dimension_id):
                        raise ValueError(f"La dimensión ya tiene una unidad base activa")

            if symbol is not None:
                if not symbol.strip():
                    raise ValueError("El símbolo no puede estar vacío")
                uom.symbol = symbol.strip()
            if factor_to_base is not None:
                if factor_to_base <= 0:
                    raise ValueError("factor_to_base debe ser > 0")
                uom.factor_to_base = factor_to_base
            if rounding_increment is not None:
                if rounding_increment <= 0:
                    raise ValueError("rounding_increment debe ser > 0")
                uom.rounding_increment = rounding_increment
            if allow_fraction is not None:
                uom.allow_fraction = allow_fraction
            if is_active is not None:
                # ALTO-2: Prevent deactivating base unit if it's the only one
                if is_active is False and uom.factor_to_base == 1:
                    raise ValueError("No se puede desactivar la unidad base de la dimensión")
                uom.is_active = is_active

            return self.repo.update_uom(uom)

    def deactivate_uom(self, uom_id: int):
        """Desactiva una UoM (borrado lógico)."""
        with self.uow.transaction():
            uom = self.repo.get_uom(uom_id)
            if not uom:
                raise ValueError(f"Unidad ID {uom_id} no encontrada")
            if uom.factor_to_base == 1:
                raise ValueError("No se puede desactivar la unidad base de la dimensión")
            self.repo.set_uom_active(uom_id, False)

    def activate_uom(self, uom_id: int):
        """Reactiva una UoM."""
        with self.uow.transaction():
            uom = self.repo.get_uom(uom_id)
            if not uom:
                raise ValueError(f"Unidad ID {uom_id} no encontrada")
            # ALTO-2: Can't activate as base if another base exists
            if uom.factor_to_base == 1 and self.repo.has_active_base_uom(uom.dimension_id):
                existing_base = self.repo.get_base_uom(uom.dimension_id)
                if existing_base and existing_base.id != uom_id:
                    raise ValueError(f"La dimensión ya tiene otra unidad base activa")
            self.repo.set_uom_active(uom_id, True)

    # ------------------------------ CONVERSIONES ------------------------------
    def convert(self, quantity: int, from_uom_code: str, to_uom_code: str) -> int:
        """Convierte cantidad entre dos UoM del mismo tipo."""
        from_uom = self.get_uom(from_uom_code)
        to_uom = self.get_uom(to_uom_code)
        
        if from_uom.dimension_id != to_uom.dimension_id:
            raise ValueError(
                f"No se puede convertir entre dimensiones distintas: "
                f"{from_uom.code} ({from_uom.dimension_id}) vs {to_uom.code} ({to_uom.dimension_id})"
            )
        
        return self.repo.convert_quantity(quantity, from_uom.id, to_uom.id)

    def convert_to_base(self, quantity: int, uom_code: str) -> int:
        """Convierte cantidad a la unidad base de su dimensión."""
        uom = self.get_uom(uom_code)
        base_uom = self.repo.get_base_uom(uom.dimension_id)
        if not base_uom:
            raise ValueError(f"No hay unidad base para la dimensión {uom.dimension_id}")
        return self.repo.convert_quantity(quantity, uom.id, base_uom.id)

    def convert_from_base(self, quantity: int, uom_code: str) -> int:
        """Convierte cantidad desde la unidad base a una UoM específica."""
        uom = self.get_uom(uom_code)
        base_uom = self.repo.get_base_uom(uom.dimension_id)
        if not base_uom:
            raise ValueError(f"No hay unidad base para la dimensión {uom.dimension_id}")
        return self.repo.convert_quantity(quantity, base_uom.id, uom.id)