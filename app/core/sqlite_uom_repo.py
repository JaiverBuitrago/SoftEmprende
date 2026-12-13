"""Repositorio de Unidades de Medida (UoM) — Fase 2, Sprint 3 (P2-03).

Catálogo global de dimensiones y unidades, compartido entre todos los negocios.
No tiene aislamiento por business_id: es datos de referencia maestros.
"""

from app.core.models import UomDimension, Uom


class SQLiteUomRepository:
    def __init__(self, conn):
        self.conn = conn

    # ------------------------------ DIMENSION ------------------------------
    def add_dimension(self, dimension: UomDimension) -> UomDimension:
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO uom_dimension (code) VALUES (?)",
            (dimension.code,),
        )
        if cur.rowcount > 0:
            dimension.id = cur.lastrowid
        else:
            # Ya existe, obtener el id
            row = self.conn.execute(
                "SELECT id FROM uom_dimension WHERE code = ?", (dimension.code,)
            ).fetchone()
            dimension.id = row["id"] if row else None
        return dimension

    def get_dimension(self, dimension_id: int) -> UomDimension | None:
        row = self.conn.execute(
            "SELECT * FROM uom_dimension WHERE id = ?", (dimension_id,)
        ).fetchone()
        if not row:
            return None
        return UomDimension(id=row["id"], code=row["code"])

    def get_dimension_by_code(self, code: str) -> UomDimension | None:
        row = self.conn.execute(
            "SELECT * FROM uom_dimension WHERE code = ?", (code,)
        ).fetchone()
        if not row:
            return None
        return UomDimension(id=row["id"], code=row["code"])

    def list_dimensions(self) -> list[UomDimension]:
        rows = self.conn.execute("SELECT * FROM uom_dimension ORDER BY code").fetchall()
        return [UomDimension(id=r["id"], code=r["code"]) for r in rows]

    # ------------------------------ UOM ------------------------------
    def add_uom(self, uom: Uom) -> Uom:
        cur = self.conn.execute(
            """INSERT INTO uom (dimension_id, code, symbol, factor_to_base,
                               rounding_increment, allow_fraction, is_active)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (uom.dimension_id, uom.code, uom.symbol, uom.factor_to_base,
             uom.rounding_increment, int(uom.allow_fraction), int(uom.is_active)),
        )
        uom.id = cur.lastrowid
        return uom

    def get_uom(self, uom_id: int) -> Uom | None:
        row = self.conn.execute(
            "SELECT * FROM uom WHERE id = ?", (uom_id,)
        ).fetchone()
        if not row:
            return None
        return Uom(
            id=row["id"], dimension_id=row["dimension_id"], code=row["code"],
            symbol=row["symbol"], factor_to_base=row["factor_to_base"],
            rounding_increment=row["rounding_increment"],
            allow_fraction=bool(row["allow_fraction"]), is_active=bool(row["is_active"]),
        )

    def get_uom_by_code(self, code: str) -> Uom | None:
        row = self.conn.execute(
            "SELECT * FROM uom WHERE code = ? AND is_active = 1", (code,)
        ).fetchone()
        if not row:
            return None
        return Uom(
            id=row["id"], dimension_id=row["dimension_id"], code=row["code"],
            symbol=row["symbol"], factor_to_base=row["factor_to_base"],
            rounding_increment=row["rounding_increment"],
            allow_fraction=bool(row["allow_fraction"]), is_active=bool(row["is_active"]),
        )

    def list_uoms(self, dimension_id: int | None = None, active_only: bool = True) -> list[Uom]:
        sql = "SELECT * FROM uom"
        params = []
        if dimension_id is not None or active_only:
            sql += " WHERE"
            if dimension_id is not None:
                sql += " dimension_id = ?"
                params.append(dimension_id)
            if active_only:
                if dimension_id is not None:
                    sql += " AND"
                sql += " is_active = 1"
        sql += " ORDER BY dimension_id, code"
        rows = self.conn.execute(sql, params).fetchall()
        return [
            Uom(
                id=r["id"], dimension_id=r["dimension_id"], code=r["code"],
                symbol=r["symbol"], factor_to_base=r["factor_to_base"],
                rounding_increment=r["rounding_increment"],
                allow_fraction=bool(r["allow_fraction"]), is_active=bool(r["is_active"]),
            ) for r in rows
        ]

    def list_uoms_by_dimension_code(self, dimension_code: str, active_only: bool = True) -> list[Uom]:
        sql = """SELECT u.* FROM uom u
                 JOIN uom_dimension d ON u.dimension_id = d.id
                 WHERE d.code = ?"""
        params = [dimension_code]
        if active_only:
            sql += " AND u.is_active = 1"
        sql += " ORDER BY u.code"
        rows = self.conn.execute(sql, params).fetchall()
        return [
            Uom(
                id=r["id"], dimension_id=r["dimension_id"], code=r["code"],
                symbol=r["symbol"], factor_to_base=r["factor_to_base"],
                rounding_increment=r["rounding_increment"],
                allow_fraction=bool(r["allow_fraction"]), is_active=bool(r["is_active"]),
            ) for r in rows
        ]

    def update_uom(self, uom: Uom) -> Uom:
        self.conn.execute(
            """UPDATE uom SET dimension_id = ?, code = ?, symbol = ?,
                           factor_to_base = ?, rounding_increment = ?,
                           allow_fraction = ?, is_active = ?
               WHERE id = ?""",
            (uom.dimension_id, uom.code, uom.symbol, uom.factor_to_base,
             uom.rounding_increment, int(uom.allow_fraction), int(uom.is_active),
             uom.id),
        )
        return uom

    def set_uom_active(self, uom_id: int, active: bool):
        self.conn.execute(
            "UPDATE uom SET is_active = ? WHERE id = ?",
            (int(active), uom_id),
        )

    # ------------------------------ CONVERSION HELPERS ------------------------------
    def convert_quantity(self, quantity: int, from_uom_id: int, to_uom_id: int) -> int:
        """Convierte cantidad entre dos UoM de la misma dimensión.
        
        Usa factor_to_base: cantidad_en_base = cantidad * factor_to_base
        cantidad_destino = cantidad_en_base / factor_to_base_destino
        
        Retorna cantidad redondeada según rounding_increment del UoM destino.
        """
        from_uom = self.get_uom(from_uom_id)
        to_uom = self.get_uom(to_uom_id)
        if not from_uom or not to_uom:
            raise ValueError("UoM no encontrado")
        if from_uom.dimension_id != to_uom.dimension_id:
            raise ValueError("No se puede convertir entre dimensiones distintas")

        # Conversión identidad: misma UoM
        if from_uom_id == to_uom_id:
            return quantity

        # Convertir a unidad base
        qty_in_base = quantity * from_uom.factor_to_base
        # Convertir a UoM destino (usar división exacta para preservar fracción)
        # qty_in_to = qty_in_base / to_uom.factor_to_base
        # Para redondear al múltiplo más cercano de rounding_increment:
        # valor_exacto = qty_in_base / to_factor
        # redondeado = round(valor_exacto / increment) * increment
        
        to_factor = to_uom.factor_to_base
        increment = to_uom.rounding_increment
        
        if increment > 1:
            # Redondear al múltiplo más cercano de increment
            # valor_exacto = qty_in_base / to_factor
            # pasos = valor_exacto / increment = qty_in_base / (to_factor * increment)
            # redondeado = round(pasos) * increment
            # Para evitar float: round(a/b) = (a + b//2) // b para enteros positivos
            divisor = to_factor * increment
            steps_rounded = (qty_in_base + divisor // 2) // divisor
            return steps_rounded * increment
        else:
            # Sin redondeo especial
            return qty_in_base // to_factor

    def get_base_uom(self, dimension_id: int) -> Uom | None:
        """Obtiene la unidad base (factor_to_base=1) de una dimensión."""
        row = self.conn.execute(
            "SELECT * FROM uom WHERE dimension_id = ? AND factor_to_base = 1 AND is_active = 1",
            (dimension_id,)
        ).fetchone()
        if not row:
            return None
        return Uom(
            id=row["id"], dimension_id=row["dimension_id"], code=row["code"],
            symbol=row["symbol"], factor_to_base=row["factor_to_base"],
            rounding_increment=row["rounding_increment"],
            allow_fraction=bool(row["allow_fraction"]), is_active=bool(row["is_active"]),
        )

    def has_active_base_uom(self, dimension_id: int) -> bool:
        """Verifica si ya existe una unidad base activa (factor_to_base=1) en la dimensión."""
        row = self.conn.execute(
            "SELECT 1 FROM uom WHERE dimension_id = ? AND factor_to_base = 1 AND is_active = 1 LIMIT 1",
            (dimension_id,)
        ).fetchone()
        return row is not None

    def create_unique_base_uom_index(self):
        """Crea índice único para asegurar una sola base activa por dimensión."""
        self.conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_uom_unique_base 
            ON uom(dimension_id) WHERE factor_to_base = 1 AND is_active = 1
        """)