"""Representaciones numéricas enteras con escalas explícitas (Decisión 3).

Todo importe monetario se almacena como INTEGER en **unidades mínimas** de la
moneda (escala MONEY_SCALE = 100 => 2 decimales). Nunca se usa REAL/float para
dinero.

Toda cantidad se almacena como INTEGER en la **unidad base de stock** del
producto. En Fase 1 la única UoM sembrada es 'unit' (factor_to_base = 1), por
que stock_quantity == entered_quantity. La escala de cantidades es
QUANTITY_SCALE = 1 (unidades enteras); las conversiones por UoM (factor_to_base)
se multiplican como enteros y el factor aplicado queda congelado en
sale_item.conversion_factor_snapshot.
"""

# Escala monetaria: 1 unidad mayor = 100 unidades mínimas (2 decimales).
MONEY_SCALE = 100

# Escala de cantidades en Fase 1: la unidad base de stock es la unidad misma.
QUANTITY_SCALE = 1


def to_minor_units(amount: float) -> int:
    """Convierte un importe en unidades mayores (float legacy) a unidades mínimas (int)."""
    return int(round(amount * MONEY_SCALE))


def from_minor_units(minor_units: int) -> float:
    """Convierte unidades mínimas (int) a unidades mayores (float, solo para mostrar)."""
    return minor_units / MONEY_SCALE


def to_base_quantity(entered_quantity: int, factor_to_base: int) -> int:
    """Convierte una cantidad ingresada a la unidad base de stock (entero escalado)."""
    return int(entered_quantity) * int(factor_to_base) // QUANTITY_SCALE
