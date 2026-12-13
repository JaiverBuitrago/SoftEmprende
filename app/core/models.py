"""Entidades del núcleo de dominio — Fase 1.

Modelo según INFORME_TECNICO_FASE0.md Sección 10 (núcleo) + requisito A:
toda entidad de negocio lleva business_id inequívoco.

Representaciones (Decisión 3, ver scales.py):
- importes monetarios: INTEGER en unidades mínimas (MONEY_SCALE = 100)
- cantidades: INTEGER en unidad base de stock (QUANTITY_SCALE = 1 en Fase 1)
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class Business:
    legal_name: str
    display_name: str
    base_currency: str = "COP"
    timezone: str = "UTC"
    is_active: bool = True
    created_at: Optional[datetime] = None
    id: Optional[int] = None


@dataclass
class CapabilityDefinition:
    capability_id: str
    version: int = 1
    dependencies: str = "[]"        # JSON array de capability_id
    default_values: str = "{}"      # JSON objeto con valores por defecto


@dataclass
class BusinessCapability:
    business_id: int
    capability_id: str
    enabled: bool
    changed_at: Optional[datetime] = None
    change_reason: Optional[str] = None


@dataclass
class UomDimension:
    code: str                       # count, mass, volume, length
    id: Optional[int] = None


@dataclass
class Uom:
    dimension_id: int
    code: str
    symbol: str
    factor_to_base: int = 1         # entero: unidades base por unidad de este UoM
    rounding_increment: int = 1
    allow_fraction: bool = False
    is_active: bool = True
    id: Optional[int] = None


@dataclass
class Category:
    business_id: int
    tree_id: int
    name: str
    parent_id: Optional[int] = None
    code: Optional[str] = None
    sort_order: int = 0
    is_active: bool = True
    id: Optional[int] = None


@dataclass
class Product:
    business_id: int
    name: str
    kind: str = "good"              # good | service
    category_id: Optional[int] = None
    inventory_policy: str = "tracked"   # tracked | untracked
    stock_uom_id: Optional[int] = None
    is_active: bool = True
    id: Optional[int] = None


@dataclass
class ProductVariant:
    """Variante de producto. Todo producto simple tiene una variante
    predeterminada (Decisión 4); las ventas referencian siempre la variante."""
    business_id: int
    product_id: int
    sku: str
    default_price: int              # unidades mínimas (MONEY_SCALE)
    stock: int = 0                  # saldo interim en unidad base (Fase 1; Fase 3 lo migra al libro)
    is_default: bool = False
    is_active: bool = True
    id: Optional[int] = None


@dataclass
class SettingDefinition:
    """Definición tipada de una opción de configuración por negocio."""
    key: str
    value_type: str             # boolean, integer, decimal, string, enum, json
    default_json: str           # JSON con el valor por defecto
    allowed_values_json: str | None = None  # JSON con valores permitidos (para enum)
    version: int = 1
    owner_capability: str | None = None


@dataclass
class BusinessSetting:
    """Valor de configuración para un negocio específico."""
    business_id: int
    key: str
    value_json: str
    revision: int = 1
    updated_at: Optional[datetime] = None
    updated_by: Optional[str] = None


@dataclass
class Sale:
    business_id: int
    date: datetime
    currency: str
    total: int = 0                  # unidades mínimas (MONEY_SCALE)
    idempotency_key: Optional[str] = None
    id: Optional[int] = None


@dataclass
class SaleItem:
    business_id: int
    sale_id: int
    variant_id: int
    sku_snapshot: str
    description_snapshot: str
    entered_quantity: int           # cantidad ingresada (entero)
    entered_uom_id: Optional[int] = None
    conversion_factor_snapshot: Optional[int] = None
    stock_quantity: int = 0         # cantidad en unidad base de stock descontada
    unit_price: int = 0             # unidades mínimas (MONEY_SCALE)
    id: Optional[int] = None


# ---------------------------------------------------------------------------
# Fase 3 — Inventario trazable
# ---------------------------------------------------------------------------

@dataclass
class InventoryLocation:
    """Ubicación de inventario por negocio (almacén, tienda, bodega, etc.)."""
    business_id: int
    name: str
    code: Optional[str] = None
    address: Optional[str] = None
    is_active: bool = True
    id: Optional[int] = None


@dataclass
class StockLedgerEntry:
    """Entrada en el libro de movimientos de inventario (libro mayor de stock).
    
    Tipos de movimiento:
    - 'in': entrada (compra, producción, ajuste positivo)
    - 'out': salida (venta, consumo, ajuste negativo)
    - 'transfer_in': transferencia entrada
    - 'transfer_out': transferencia salida
    - 'adjustment': ajuste de inventario
    """
    business_id: int
    date: datetime
    type: str                       # in, out, transfer_in, transfer_out, adjustment
    variant_id: int                 # referencia a product_variant
    location_id: int                # referencia a inventory_location
    quantity: int                   # cantidad en unidad base (QUANTITY_SCALE)
    reference: Optional[str] = None # referencia externa (orden compra, orden venta, etc.)
    user_id: Optional[int] = None   # usuario que registra
    id: Optional[int] = None


@dataclass
class StockBalance:
    """Saldo actual de inventario por variante y ubicación.
    
    Mantiene cantidades reservadas y disponibles para control de disponibilidad.
    """
    business_id: int
    variant_id: int
    location_id: int
    quantity_reserved: int = 0      # cantidad reservada (no disponible para venta)
    quantity_available: int = 0     # cantidad disponible = stock_total - reservado
    id: Optional[int] = None
