# SoftEmprende — Informe Técnico de Evolución Arquitectónica

**Fase 0: Auditoría y Diagnóstico**  
**Autor:** Orchestrator  
**Fecha:** 12 de diciembre de 2026  
**Estado:** Diagnóstico técnicamente fundamentado —pendiente de aprobación de decisiones antes de iniciar la Fase 1.

> Esta fase fue exclusivamente de investigación. **No se modificó código, ni base de datos, ni dependencias.** Cada conclusión tiene evidencia del repositorio o referencia técnica verificable.

---

## 1. Estado real del backend

SoftEmprende tiene actualmente un **prototipo de backend monolítico, síncrono y en proceso**, organizado en modelos, servicios y repositorios SQLite. Existe una separación inicial de responsabilidades, pero no una arquitectura lista para crecer sin refactorización.

| Capa | Estado real | Evidencia |
|------|-------------|-----------|
| Entrada de aplicación | Script de demostración, no aplicación operativa | `baseline/app/main.py` instancia manualmente tres repositorios y tres servicios y ejecuta un flujo de venta y borrado de categoría. |
| Modelos | Cuatro entidades de datos: producto, categoría, venta y detalle de venta | `baseline/app/core/models.py` define `Product`, `Category`, `Sale` y `SaleItem`. |
| Servicios | Casos de uso básicos de productos, categorías y ventas | `baseline/app/core/services/product_service.py`, `category_service.py` y `sale_service.py`. |
| Persistencia | Repositorios concretos acoplados a SQLite | `sqlite_product_repo.py`, `sqlite_category_repo.py` y `sqlite_sale_repo.py`. |
| UI | No existe implementación | `baseline/app/ui` contiene mockups Markdown y `SoftEmprende.png`, sin componentes ejecutables. |
| API | No existe | La API REST está declarada como trabajo de segunda fase; el único flujo ejecutable documentado es `app/main.py`. |
| Pruebas | Ausentes en `baseline`; presentes únicamente en variantes corregidas | `mistral/tests/`, `super-vl/tests/test_defects.py` y `ultra/test_fixes.py`. El flujo de `main.py` es una demostración, no una suite de regresión. |

### Madurez y calidad

- **La arquitectura por capas es parcial, no estricta.** Los servicios dependen de repositorios concretos SQLite y no se observan puertos o interfaces de repositorio independientes de infraestructura.
  **Evidencia:** `baseline/app/core` solo contiene `sqlite_*_repo.py`; `main.py` construye directamente esas implementaciones.

- **El estado de `baseline` no es funcionalmente fiable.** Conserva defectos E1-E5: renombrado de categoría roto, decisión de venta invertida, respuesta inconsistente, productos inexistentes ignorados y falta de `close()` en ventas.
  **Evidencia observable:** `category_service.py` invoca un método inexistente; `sale_service.py` calcula `can_continue` al revés y devuelve una rama sin clave `sale`; `sqlite_sale_repo.py` no tiene `close()`.

- **Las correcciones no equivalen todavía a una línea base validada.** Las pruebas cubren principalmente los defectos E1-E5 y regresiones acotadas; no hay evidencia de pruebas de concurrencia, atomicidad, migraciones, integridad referencial ni recuperación ante fallos.

- **La persistencia monetaria es débil para un sistema comercial.** `products.price` y `sales.total` usan `REAL`, con riesgo de errores de redondeo y sin moneda o precisión explícita.
  **Evidencia:** esquema de `sqlite_product_repo.py` y `sqlite_sale_repo.py`.

---

## 2. Diagrama de arquitectura actual

```mermaid
flowchart TD
    Main["app/main.py<br/>Composición manual + demo"]
    UI["app/ui<br/>Solo mockups; sin código ejecutable"]

    PS["ProductService"]
    CS["CategoryService"]
    SS["SaleService<br/>preview_sale / create_sale"]

    PR["SQLiteProductRepository"]
    CR["SQLiteCategoryRepository"]
    SR["SQLiteSaleRepository"]

    Models["Product / Category / Sale / SaleItem"]

    Products[("products<br/>stock y category_id")]
    Categories[("categories")]
    Sales[("sales")]
    Items[("sale_items<br/>FK declarada: sale_id → sales.id")]

    Main --> PS
    Main --> CS
    Main --> SS

    PS --> PR
    CS --> CR
    CS --> PR
    SS --> PR
    SS --> SR

    PR --> Products
    CR --> Categories
    CR -. "UPDATE directo: category_id = NULL" .-> Products
    SR --> Sales
    SR --> Items

    PS -. usa .-> Models
    CS -. usa .-> Models
    SS -. usa .-> Models
    PR -. construye .-> Models
    CR -. construye .-> Models
    SR -. construye .-> Models

    UI -. "intención futura; sin conexión real" .-> PS
    UI -. "intención futura; sin conexión real" .-> SS
```

### Flujo observable de venta

1. El caso de uso recibe ítems identificados por producto y cantidad.
2. `SaleService` consulta productos para calcular total, disponibilidad y advertencias.
3. `preview_sale()` devuelve `{total, warnings, can_continue}`.
4. `create_sale(items, force=False)` persiste la venta y sus detalles y actualiza el estado de inventario.
5. Con existencias insuficientes, `force=True` permite continuar y producir stock negativo.

**Evidencia:** comportamiento del flujo demo en `baseline/app/main.py`.

**Problema:** no se evidencia una unidad transaccional que agrupe validación, actualización de stock, inserción de `sales` e inserción de `sale_items`. Dos repositorios con conexiones independientes participan en una misma operación de negocio.

---

## 3. Modelos y entidades existentes

| Entidad | Campos | Relaciones y observaciones |
|---------|--------|---------------------------|
| `Product` | `sku`, `name`, `price`, `stock`, `category_id`, `id` | El inventario es un atributo escalar del producto. La categoría es una referencia simple. |
| `Category` | `name`, `id` | Categoría plana; no hay jerarquía, orden, descripción ni configuración asociada. |
| `Sale` | `date`, `total`, `id` | Cabecera mínima; no hay estado, moneda, medio de pago, cliente, caja o negocio. |
| `SaleItem` | `sale_id`, `product_id`, `quantity`, `unit_price`, `id` | Relaciona venta y producto. `unit_price` conserva el precio aplicado. |

**Evidencia:** `baseline/app/core/models.py`.

### Restricciones persistentes observadas

- `products.id`: entero autoincremental y clave primaria.
- `products.sku`: `TEXT UNIQUE`.
- `products.price`: `REAL`.
- `products.stock`: `INTEGER`.
- `products.category_id`: `INTEGER`.
- `categories.name`: `TEXT UNIQUE NOT NULL`.
- `sales.date`: `TEXT`.
- `sales.total`: `REAL`.

**Evidencia:** creación de tablas en `sqlite_product_repo.py`, `sqlite_category_repo.py` y `sqlite_sale_repo.py`.

### Ausencias relevantes

No existen entidades para negocio/comercio/tenant, configuración y políticas, unidades de medida, movimientos de inventario, almacenes, pagos, caja, impuestos, usuarios, feature flags o activación de módulos.

Además, `stock INTEGER` no representa adecuadamente cantidades fraccionadas, mientras los mockups contemplan unidades mixtas como kilogramos y unidades.

---

## 4. Repositorios y servicios

| Componente | Responsabilidad actual | Observación crítica |
|------------|----------------------|---------------------|
| `SQLiteProductRepository` | CRUD de productos, consulta por categoría, asignación/eliminación de categoría, migración `category_id` | Combina persistencia y migración mediante `ALTER TABLE`; no hay sistema versionado de migraciones. |
| `SQLiteCategoryRepository` | CRUD de categorías y desvinculación de productos al borrar | Accede directamente a `products`, invadiendo responsabilidad del agregado producto. |
| `SQLiteSaleRepository` | Persistencia de ventas y detalles | En `baseline` no expone `close()`; no hay control transaccional compartido con productos. |

| Servicio | Responsabilidad | Acoplamiento |
|----------|----------------|--------------|
| `ProductService` | CRUD y asignación de categorías | Depende del repositorio de productos. |
| `CategoryService` | CRUD de categorías y asociación con productos | Coordina categoría y producto, mientras `CategoryRepository` también modifica productos directamente. |
| `SaleService` | Previsualizar y crear ventas | Depende de productos y ventas; concentra validación, política de stock y coordinación sin frontera transaccional explícita. |

### Contrato de venta inestable

- `can_continue` invertido en `baseline` (`len(warnings) > 0`).
- Rama con advertencias devuelve diccionario sin clave `sale`.
- Productos inexistentes ignorados silenciosamente.
- Las variantes corrigen estos comportamientos, pero E4 introduce **dos contratos distintos**: excepción (`mistral`/`super-vl`) vs advertencia (`ultra`).

---

## 5. Relaciones entre ventas, productos, categorías e inventario

### Lo que existe

1. **Venta → detalles:** `sale_items.sale_id` referencia `sales.id`. (Única FK declarada).
2. **Detalle → producto:** `sale_items.product_id` guarda el identificador del producto, pero **sin FK declarada**.
3. **Producto → categoría:** `products.category_id` guarda una categoría opcional.
4. **Precio histórico parcial:** `sale_items.unit_price` conserva el precio de la operación.
5. **Inventario actual:** `products.stock` almacena una cantidad disponible.

### Lo que falta

| Carencia | Consecuencia |
|----------|--------------|
| FK `sale_items.product_id → products.id` | Pueden quedar detalles apuntando a productos inexistentes o eliminados. |
| FK `products.category_id → categories.id` | La integridad depende del código, no de la base de datos. |
| Transacción venta + detalles + stock | Fallo intermedio puede dejar venta parcial o stock descontado sin venta completa. |
| Unidad de trabajo y conexión compartida | Los repositorios no pueden garantizar atomicidad conjunta. |
| Control de concurrencia/bloqueo de stock | Dos ventas pueden validar el mismo stock y sobrepasar la disponibilidad. |
| Movimientos de inventario | No se puede auditar quién cambió stock, por qué, cuándo ni desde qué documento. |
| Trazabilidad venta–movimiento | No existe enlace verificable entre venta, detalle y ajuste de inventario. |
| Política formal de stock negativo | `force=True` lo permite sin permiso, motivo, límite ni auditoría. |
| Instantánea suficiente del producto vendido | Se conserva `unit_price`, pero no necesariamente SKU o denominación histórica. |
| Reglas de integridad del total | No hay mecanismo persistente que garantice que `sales.total` coincide con sus detalles. |

**Evidencia:** esquema de tablas, comportamiento demo de stock negativo en `main.py`, y ausencia de `PRAGMA foreign_keys=ON`.

---

## 6. Dependencias y acoplamiento entre módulos

### Dependencias principales

- `ProductService → SQLiteProductRepository`.
- `CategoryService → repositorios de categoría y producto`.
- `SaleService → repositorios de producto y venta`.
- Cada repositorio → su propia infraestructura SQLite.
- `main.py → todas las implementaciones concretas`.

### Problemas de acoplamiento

1. **Servicios acoplados a persistencia concreta.** No hay abstracciones que permitan sustituir SQLite o probar casos de uso sin infraestructura real.
2. **`SaleService` coordina dos recursos sin transacción común.** La lógica conoce tanto productos como ventas, pero ninguna abstracción representa la operación atómica completa.
3. **Conexión y ciclo de vida distribuidos por repositorio.** `baseline` no mantiene un ciclo uniforme (falta `close()` en ventas).
4. **Ruta de base de datos duplicada.** La lógica de localización está repetida entre repositorios.
5. **Propiedad de tablas solapada.** `CategoryRepository` modifica `products`, mientras `ProductRepository` también administra esa tabla.
6. **Esquema distribuido.** Cada repositorio crea sus estructuras; producto incorpora su propia migración `ALTER TABLE`. No hay secuencia global ni versión de esquema observable.
7. **Contratos divergentes entre variantes.** E4 se resuelve como error en dos variantes y como advertencia en otra.

---

## 7. Limitaciones que dificultan la configuración por negocio

1. **No existe una entidad de negocio ni configuración.** No hay dónde expresar moneda, impuestos, política de stock, unidades habilitadas o módulos activos.
2. **No hay feature flags ni mecanismo de módulos.** La activación por tipo de comercio exigiría condicionales dispersos o ramas del código.
3. **El stock es plano y entero.** No admite correctamente kilogramos fraccionados, conversiones, múltiples depósitos ni trazabilidad.
4. **La categoría es plana y exclusivamente simple.** Un producto tiene como máximo un `category_id`; no hay jerarquía.
5. **La tabla única de producto mezcla conceptos.** Identidad comercial, precio, categoría e inventario conviven en `products`.
6. **La política de venta está codificada en el servicio.** Advertencias, stock insuficiente y `force` no dependen de configuración por negocio.
7. **Precio y total no tienen contexto monetario.** `REAL` no representa de forma robusta importes ni permite declarar moneda, redondeo o impuestos.
8. **No hay aislamiento por negocio.** Ninguna entidad o tabla contiene `business_id`.

---

## 8. Problemas estructurales previos a ampliar funcionalidades

### Prioridad crítica

1. **Consolidar una línea base y un contrato único de venta.** No se debe construir UI o API sobre cuatro comportamientos divergentes.
2. **Introducir una frontera transaccional para la venta.** Validación, bloqueo/actualización de stock y persistencia deben formar una operación atómica.
3. **Definir integridad referencial y estrategia de borrado.** Relaciones producto–categoría y detalle–producto, activación de FK por conexión y conservación del histórico de ventas.
4. **Corregir el ciclo de vida de conexiones.** Creación, cierre y configuración de SQLite no deberían quedar dispersos.

### Prioridad estructural alta

5. **Centralizar configuración de base de datos y migraciones versionadas.**
6. **Separar catálogo de inventario.** `stock` como columna mutable no proporciona trazabilidad.
7. **Resolver unidades e importes antes de poblar datos reales.** Cambiar posteriormente `INTEGER`/`REAL` tiene alto riesgo de migración.
8. **Introducir configuración de negocio como dato, no como condicionales.**
9. **Completar pruebas de arquitectura e integración.** Faltan atomicidad, rollback, concurrencia, FK, migraciones, cierre de recursos y compatibilidad del contrato de venta.

---

## 9. Arquitectura propuesta

### Principio rector

**Monolito modular con capacidades activables por negocio.** No microservicios, no plataforma de plugins de terceros, no sistema completamente genérico.

### Decisiones clave

| Decisión | Descripción |
|----------|-------------|
| Registro explícito de capacidades | `inventory`, `variants`, `bom`, `uom.conversions`, etc., resuelto por negocio. No usar `business_type == "restaurant"` para dirigir la lógica. |
| Configuración tipada y validada | Opciones operativas, no pares clave-valor genéricos para el dominio entero. |
| Catálogo basado en producto y variante | Todo producto simple tiene una variante predeterminada; ventas, SKU, inventario y componentes referencian siempre la variante. |
| Unidades de medida como concepto del núcleo | Unidad de stock estable, conversiones compatibles, precisión explícita. |
| Inventario separado del producto | Ubicaciones, movimientos de stock y proyección de saldos. `products.stock` deja de ser fuente de verdad. |
| Jerarquías mediante `parent_id` y CTE recursivas | Sin columnas rígidas como `grupo`, `subgrupo`, `nivel_3`. |
| Recetas como listas de materiales versionadas | Diferenciando venta de un kit y fabricación de un producto terminado. |
| Una unidad de trabajo transaccional por operación | Cabecera de venta, líneas, movimientos y saldos confirman o revierten juntos. |
| Migraciones incrementales expand–migrar–contraer | Preservar datos y compatibilidad. Activar/desactivar módulo nunca ejecuta borrados ni DDL destructivo. |
| Puntos de extensión específicos y transaccionales | No motor genérico de reglas, eventos o plugins introducido prematuramente. |

### Puertos iniciales

`CatalogRepository`, `SaleRepository`, `UnitOfWork`, `CapabilityProvider`, `InventorySalePolicy`, `BomExpansionService` (solo cuando BOM esté instalado), `PostCommitNotifier`.

El núcleo de ventas no importa `SQLiteInventoryRepository` ni consulta `business_type`.

---

## 10. Modelo de dominio propuesto

### Núcleo (siempre presente)

```
business
- id
- legal_name / display_name
- base_currency
- timezone
- is_active
- created_at

capability_definition
- capability_id
- version
- dependencies
- default_values

business_capability
- business_id
- capability_id
- enabled
- changed_at
- change_reason

product
- id
- business_id
- name
- kind          # good, service
- category_id NULL
- inventory_policy  # tracked, untracked
- stock_uom_id NULL
- is_active

product_variant
- id
- product_id
- sku
- default_price
- is_default
- is_active

category
- id
- tree_id
- parent_id NULL FK category(id)
- code
- name
- sort_order
- is_active

uom_dimension
- id
- code                 # count, mass, volume, length

uom
- id
- dimension_id
- code
- symbol
- factor_to_base
- rounding_increment
- allow_fraction
- is_active

sale
- id
- business_id
- date
- total
- currency

sale_item
- id
- sale_id
- variant_id
- sku_snapshot
- description_snapshot
- entered_quantity
- entered_uom_id NULL
- conversion_factor_snapshot NULL
- stock_quantity
- unit_price
```

### Módulos opcionales (activables por negocio)

```
inventory_location
- id
- business_id
- parent_location_id NULL
- code
- name
- location_kind
- is_active

stock_ledger_entry
- id
- business_id
- location_id
- variant_id
- quantity_delta_base
- stock_uom_id
- source_type
- source_id
- source_line_id
- occurred_at
- reversal_of NULL

stock_balance
- location_id
- variant_id
- on_hand_base
- reserved_base NULL

bom
- id
- business_id
- output_variant_id
- output_quantity
- output_uom_id
- version
- status          # draft, active, retired
- valid_from
- valid_to
- bom_kind        # kit, manufacture

bom_component
- id
- bom_id
- component_variant_id
- quantity
- uom_id
- line_order

schema_migration
- version
- applied_at
- checksum
- execution_time
```

---

## 11. Diagramas de entidades y relaciones

### Diagrama ER del núcleo

```mermaid
erDiagram
    business ||--o{ product : "posee"
    business ||--o{ sale : "realiza"
    business ||--o{ business_capability : "configura"
    product ||--o{ product_variant : "tiene"
    product }o--|| category : "pertenece opcionalmente"
    product_variant ||--o{ sale_item : "se vende como"
    category ||--o{ category : "jerarquía padre/hijo"
    product_variant }o--|| uom : "stock_uom"
```

### Diagrama ER del módulo de inventario (opcional)

```mermaid
erDiagram
    business ||--o{ inventory_location : "tiene"
    inventory_location ||--o{ inventory_location : "jerarquía de ubicaciones"
    inventory_location ||--o{ stock_ledger_entry : "contiene"
    inventory_location ||--o{ stock_balance : "tiene saldo"
    product_variant ||--o{ stock_ledger_entry : "mueve"
    product_variant ||--o{ stock_balance : "tiene saldo"
    sale_item }|--|| stock_ledger_entry : "genera"
    bom ||--o{ bom_component : "descompone"
    product_variant ||--o{ bom_component : "es componente de"
    product_variant }|--|| bom : "es producto de salida"
```

### Diagrama ER de configuración

```mermaid
erDiagram
    business ||--o{ business_setting : "define"
    business ||--o{ business_capability : "habilita"
    capability_definition ||--o{ business_capability : "tipifica"
```

---

## 12. Estrategia de configuración por negocio

### Entidad `Business`

Campos con significado propio: `id`, `legal_name`, `display_name`, `base_currency`, `timezone`, `is_active`, `created_at`. No confundir con tenant SaaS automático; añadir `business_id` no proporciona aislamiento de seguridad por sí solo.

### Configuración clave-valor con definición tipada

```
setting_definition
- key
- value_type          # boolean, integer, decimal, string, enum, json
- default_json
- allowed_values_json
- version
- owner_capability

business_setting
- business_id
- key
- value_json
- revision
- updated_at
- updated_by
```

Resolución: `valor efectivo = override del negocio ?? valor predeterminado validado`.

SQLite valida JSON con `CHECK(json_valid(value_json))`, pero almacena JSON como texto; el tipo, rango y enumeración deben validarse en la aplicación.

### Configuración estructurada para relaciones cohesionadas

Cuando los valores tienen claves foráneas, forman un conjunto cohesionado o requieren restricciones SQL, usar tablas dedicadas (`inventory_settings`, etc.), no clave-valor genérico.

### Configuración razonable para SoftEmprende

- `inventory.allow_negative_stock`
- `inventory.default_location_id`
- `sales.allow_service_products`
- `catalog.max_category_depth`
- `bom.consumption_policy`

### No es configuración genérica

Nombre o precio de un producto, talla o color, componentes de una receta, conversiones de unidades, existencias, ventas o compras. Estos siguen siendo entidades de dominio.

---

## 13. Estrategia de migraciones y compatibilidad

### Reglas obligatorias

- No migraciones destructivas.
- Activar/desactivar módulos nunca destruye información.
- Mantener compatibilidad hacia atrás.
- Registrar migraciones versionadas.

### Mecanismo recomendado

Tabla `schema_migration(version, applied_at, checksum, execution_time)` (mejor auditoría que `PRAGMA user_version`). Fowler y Sadalage recomiendan scripts pequeños, identificados, ordenados, registrados y versionados junto al código.

### Patrón Expand–Migrar–Contraer (Parallel Change)

1. **Preparación:** copia de seguridad; auditoría de huérfanos, duplicados y stock negativo; prueba sobre copias.
2. **Expandir:** crear negocio predeterminado, UoM "unidad", variante predeterminada por producto, ubicación predeterminada; nuevas tablas/columnas nullable; mantener comportamiento actual.
3. **Backfill:** asociar líneas antiguas a su variante; trasladar stock como movimiento de apertura; validar conteos y referencias.
4. **Convivencia:** adaptadores de lectura para el modelo anterior; doble escritura solo dentro de una misma transacción y por tiempo limitado.
5. **Conmutación:** nuevas operaciones usan variante, UoM y libro de stock; pruebas de regresión y concurrencia.
6. **Contracción lógica:** retirar código de compatibilidad cuando ya no existan consumidores; conservar datos legados.

### Integridad y transacciones

- `BEGIN IMMEDIATE` para evitar conflictos de escritura en SQLite.
- `PRAGMA foreign_keys=ON` en cada conexión.
- FK para venta→líneas, línea→variante, variante→producto, movimiento→ubicación y variante.
- `ON DELETE RESTRICT` para maestros referenciados.
- `UNIQUE(business_id, sku)`.
- Claves de idempotencia para efectos de inventario.
- Índices para FK y consultas de saldo.

### Precisión numérica

- **Dinero:** enteros en unidades mínimas de la moneda (evitar `REAL` / coma flotante binaria).
- **Cantidades:** enteros escalados en la precisión de stock (ej. kg con escala 1000 → gramos).
- Redondeo explícito; factor y cantidad original conservados en la transacción.

### Soft-delete vs borrado

- `is_active=false`: deja de utilizarse en nuevas operaciones.
- `archived_at`: maestro retirado, conservado para historial.
- Ventas y movimientos confirmados no se marcan genéricamente como borrados: se anulan o revierten mediante documentos compensatorios.

---

## 14. Plan de implementación dividido en fases

### Fase 0 — Auditoría y diagnóstico (COMPLETADA)

Entregado este informe con estado actual, problemas, arquitectura propuesta y modelo de dominio.

### Fase 1 — Fundamentos (prerrequisitos)

**Objetivo:** Estabilizar la venta y sentar las bases de configuración.

| Tarea | Descripción |
|-------|-------------|
| 1.1 | Versión mínima de Python/SQLite definida y documentada. |
| 1.2 | Unidad de trabajo (`UnitOfWork`) y conexión compartida para venta + detalles + stock. |
| 1.3 | `PRAGMA foreign_keys=ON` en cada conexión y FK faltantes. |
| 1.4 | Contrato único de venta (`preview_sale` y `create_sale` con mismas claves; `sale` siempre presente; productos inexistentes resueltos de forma coherente). |
| 1.5 | Migraciones versionadas (`schema_migration`). |
| 1.6 | `Business` y registro básico de capacidades (`inventory` on/off). |
| 1.7 | Pruebas: rollback ante fallo, ventas concurrentes, idempotencia, FK, cierre de recursos. |

**Criterios de aceptación:** venta atómica; sin stock negativo sin política explícita; FK respetadas; contratos estables.

### Fase 2 — Configuración por negocio y catálogo flexible

| Tarea | Descripción |
|-------|-------------|
| 2.1 | Configuración tipada por negocio (setting_definition, business_setting). |
| 2.2 | Producto base + variante predeterminada; SKU por variante. |
| 2.3 | Unidades de medida básicas (dimensión, factor a base, redondeo, stock_uom). |
| 2.4 | Precio y cantidad en unidades mínimas de moneda / enteros escalados. |
| 2.5 | Jerarquías de categoría con `parent_id` y CTE recursiva. |
| 2.6 | Migración de datos existentes a variantes y ubicación predeterminada. |
| 2.7 | Pruebas: conversiones UoM, redondeo, jerarquía de categorías, compatibilidad de lectura. |

### Fase 3 — Inventario trazable (opcional por negocio)

| Tarea | Descripción |
|-------|-------------|
| 3.1 | `inventory_location` y ubicación predeterminada por negocio. |
| 3.2 | `stock_ledger_entry` y `stock_balance` (proyección rápida). |
| 3.3 | `InventorySalePolicy` real vs nula (inventario desactivado). |
| 3.4 | Movimientos de entrada, salida, ajuste y reversa. |
| 3.5 | Idempotencia por documento y línea. |
| 3.6 | Conciliación de saldo al activar inventario. |
| 3.7 | Pruebas: auditoría de movimientos, sobreventa, múltiples ubicaciones, activación/desactivación sin pérdida de datos. |

### Fase 4 — Capacidades adicionales (según demanda)

| Tarea | Descripción |
|-------|-------------|
| 4.1 | Múltiples ubicaciones y transferencias de stock. |
| 4.2 | Conversiones específicas de UoM por producto. |
| 4.3 | BOM / recetas versionadas (kits y fabricación). |
| 4.4 | Reportes especializados y dashboard de lectura. |
| 4.5 | API REST (adaptador, segunda fase). |

### Fase 5 — Extensiones avanzadas (solo con requisitos confirmados)

Lotes, series, costeo FIFO/AVCO, reservas complejas, plugins externos, producción multinivel.

---

## 15. Pruebas necesarias para validar cada fase

### Fase 1 — Fundamentos

- [ ] Venta atómica: fallo después de cada escritura → rollback completo.
- [ ] Dos ventas concurrentes contra el último saldo sin sobreventa (salvo política explícita).
- [ ] Reintento idempotente no duplica movimientos.
- [ ] Producto/categoría desactivado con historial intacto.
- [ ] Módulo desactivado sin pérdida de datos.
- [ ] FK `sale_items.product_id → products.id` respetadas.
- [ ] Cierre de conexiones también ante errores.

### Fase 2 — Configuración y catálogo

- [ ] Conversión y redondeo de UoM dentro de dimensión compatible.
- [ ] Precio en unidades mínimas de moneda sin redondeos flotantes.
- [ ] Jerarquía de categorías con profundidad configurable; no hay ciclos.
- [ ] Producto simple con variante predeterminada funciona igual que antes.
- [ ] Compatibilidad de lectura con datos legacy migrados.

### Fase 3 — Inventario

- [ ] Libro de movimientos y saldo reconciliables (`SUM(movimientos)` = `stock_balance`).
- [ ] Transferencia genera salida y entrada atómicas.
- [ ] Reversa genera documento compensatorio, no borrado.
- [ ] Activación de inventario exige conciliación o inventario de apertura.
- [ ] Desactivación bloquea nuevas operaciones pero conserva saldos e historial.

### Fase 4 y 5

- [ ] BOM: detección de ciclos; versión activa vs retirada; doble consumo evitado entre kit y fabricación.
- [ ] Múltiples ubicaciones: stock por `(location_id, variant_id)`.
- [ ] Pruebas de contrato por módulo: UI consulta capacidades, servicios validan autoritativamente.

---

## 16. Riesgos técnicos y decisiones pendientes

### Riesgos técnicos

| Riesgo | Impacto | Mitigación |
|--------|---------|------------|
| Datos existentes con stock negativo o referencias huérfanas | Bloquea nuevas restricciones FK | Auditar antes de migrar; limpiar o marcar como legacy. |
| Unificar contrato E4 (excepción vs advertencia) | Cambia comportamiento de variantes actuales | Definir contrato canónico antes de Fase 1; probar UI y pruebas existentes. |
| Activar FK sin revisar datos | Puede romper flujos existentes | Migrar datos o usar `ON DELETE SET NULL` / `RESTRICT` según caso. |
| Transacción más amplia en SQLite | Mayor contención bajo concurrencia | Probar con concurrencia realista; usar `BEGIN IMMEDIATE`. |
| Cambiar `INTEGER`/`REAL` después de poblar datos | Alto riesgo de migración | Definir precisión antes de Fase 2; migrar en backfill. |

### Decisiones que requieren aprobación del usuario

1. **¿Aprobar el modelo núcleo vs módulos propuesto?** (Negocio, catálogo, inventario, ventas en núcleo; caja/pagos, dashboard, UI y REST como módulos opcionales.)
2. **¿Aprobar la estrategia de precisión numérica?** (Enteros en unidades mínimas de moneda; enteros escalados para cantidades.)
3. **¿Aprobar el modelo de inventario basado en movimientos + saldo, en lugar de continuar con `products.stock`?**
4. **¿Aprobar las variantes predeterminadas para todos los productos (incluso simples)?**
5. **¿Aprobar el orden de fases propuesto (Fundamentos → Configuración/Catálogo → Inventario → BOM)?**
6. **¿Aprobar el enfoque de configuración tipada por negocio (`business`, `setting_definition`, `business_setting`)?**
7. **¿Aprobar no introducir plugins de terceros ni motor de reglas genérico en esta fase?**

---

## 17. Conclusión

SoftEmprende posee una semilla razonable de backend, pero su estado actual es el de **prototipo**, no de sistema listo para crecer. Los principales bloqueos no son la falta de UI o REST, sino la ausencia de atomicidad, integridad referencial completa, trazabilidad de inventario, configuración por negocio, contratos estables y una línea base corregida única.

Resolver estos fundamentos antes de ampliar funcionalidades reduce el riesgo de convertir defectos de persistencia y dominio en problemas visibles para POS, dashboard y futuras integraciones.

**El diseño está técnicamente fundamentado y el plan de implementación es verificable.** La misión de la Fase 0 termina aquí, pendiente de la aprobación de las decisiones enumeradas en la sección 16 para iniciar la Fase 1.

---

## Evidencia consultada

- `baseline/app/main.py`, `app/core/models.py`, `app/core/services/*`, `app/core/sqlite_*_repo.py`, `app/core/core.md`.
- `mistral/tests/*`, `super-vl/tests/test_defects.py`, `ultra/test_fixes.py`.
- Mockups: `baseline/Mockups/inventario_mockup.md`, `productos_mockup.md`.
- Referencias técnicas verificables: SQLite (transacciones, FK, JSON, CTE recursivas, `user_version`), Python `sqlite3` transaction control, Fowler (feature toggles, evolutionary DB design, parallel change), Cockburn (hexagonal architecture), Odoo/ERPNext (UoM, BOM, stock ledger, ubicaciones).