# ESPECIFICACIONES TÉCNICAS — FASE 1.6 SOFTEMPRENDE

**Autor:** Orchestrator  
**Fecha:** 12 de diciembre de 2026  
**Objetivo:** Definir correcciones e invariantes para la remediación de Fase 1.  
**Implementación original:** `fase1/` (solo lectura, referencia)  
**Nueva variante corregida:** `fase16/` (copia de `fase1/` con correcciones)  
**baseline/:** intacto (solo lectura)

---

## 1. AJUSTES OBLIGATORIOS (incorporar todos)

### Ajuste 1 — Migraciones: diagnóstico completo de datos legacy

**Problema:** La migración V2 de `fase1/app/core/migrations.py` inserta directamente en `product_variant.sku` (NOT NULL) desde legacy que permite SKU NULL, abortando con `IntegrityError` crudo sin identificar la fila.

**Especificación:**
- Antes de aplicar V2, pre-validar TODOS los datos legacy en `products`:
  - SKU NULL → listar `id`, `name`, `category_id`
  - SKU duplicados por `business_id` → listar cada grupo con sus `id` y `sku`
  - stock NULL o negativo → listar `id`, `sku`, `stock`
  - precio NULL o negativo → listar `id`, `sku`, `price`
  - Registros huérfanos (categoría inexistente) → listar `id`, `sku`, `category_id`
- Si existen datos inconsistentes, lanzar `MigrationError` con reporte estructurado de cada fila problemática (business_id, id, sku, motivo) **antes de copiar nada**.
- No generar SKU automáticamente. No eliminar registros. No modificar información comercial.
- La migración debe poder reintentarse después de que el usuario corrija los datos.
- Backup de la base original antes de cualquier intento de migración (archivo `.bak-<timestamp>` con microsegundos para evitar colisión).
- Sin migraciones parciales: si falla la pre-validación, no se registra versión en `schema_migration`.

**Archivo afectado:** `fase16/app/core/migrations.py`

---

### Ajuste 2 — Ventas: negocio activo dentro de transacción

**Problema:** `create_sale` lee `business.get()` solo para la moneda, nunca consulta `is_active`. No hay protección contra carrera entre desactivación de negocio y creación de venta.

**Especificación:**
- Dentro de `UnitOfWork.transaction()` (BEGIN IMMEDIATE), antes de crear la venta:
  1. Leer el negocio por `business_id`.
  2. Si `is_active == False`, lanzar `ValueError("Negocio inactivo: no se permiten ventas")` y hacer rollback de toda la transacción.
  3. Si está activo, continuar con validación de productos, descuento de stock e inserción de venta/ítems.
- `preview_sale`: es informativo (sin transacción). Documentar que `preview_sale` no valida `is_active` ni bloquea; la restricción autoritativa aplica solo en `create_sale` dentro de la transacción.
- Documentar el contrato en el docstring de `create_sale` y `preview_sale`.

**Archivos afectados:**
- `fase16/app/core/services/sale_service.py`
- `fase16/app/core/services/business_service.py` (si se expone `is_active`)

---

### Ajuste 3 — Productos: `update()` valida estado final

**Problema:** `create()` valida precio ≥ 0, stock ≥ 0, nombre no vacío, política en whitelist; `update()` no valida nada, aceptando valores inválidos y permitiendo modificaciones parciales.

**Especificación:**
- Crear una función de validación compartida `_validate_product_fields(name, price_minor, stock, inventory_policy)` usada tanto por `create()` como por `update()`.
- En `update()`:
  1. Recuperar el producto actual de la BD.
  2. Combinar valores existentes con campos recibidos (actualización parcial: si no se recibe `name`, se mantiene el actual; idem para `price`, `stock`, `category_id`, `inventory_policy`).
  3. Validar el **estado final resultante** (no solo los campos recibidos):
     - `name` final no vacío (tras strip).
     - `price_minor` final >= 0.
     - `stock` final >= 0.
     - `inventory_policy` final in {"tracked", "untracked"}.
  4. Si alguna validación falla, lanzar `ValueError` y **no persistir ninguna modificación** (rollback completo de la transacción).
  5. Si todas pasan, persistir los cambios combinados.
- `create()` debe reutilizar la misma función de validación.

**Archivo afectado:** `fase16/app/core/services/product_service.py`

---

### Ajuste 4 — QA: dos conjuntos independientes

**Conjunto A — `fase15/` (adversarial sobre fase1 original):**
- Reparar `conftest.py` (fixtures válidos, BD temporal).
- Reparar `test_concurrency_adversarial.py` (pruebas reales con subprocesos independientes).
- Crear `test_atomicity_adversarial.py`, `test_migrations_adversarial.py`, `test_isolation_adversarial.py`, `test_integrity_adversarial.py`, `test_operations_adversarial.py`.
- Cada prueba independiente (BD temporal propia).
- Ejecutable con `pytest` desde `fase15/`.
- Informe separado.

**Conjunto B — `fase16/tests/` (regresión + nuevas sobre fase16):**
- Copiar y adaptar las 54 pruebas originales de `fase1/tests/` para la nueva implementación.
- Añadir pruebas específicas para las correcciones:
  - `update()` rechaza precio negativo, stock negativo, nombre vacío, política inválida.
  - `update()` preserva actualizaciones parciales legítimas.
  - `update()` sin modificaciones parciales (rollback si falla validación).
  - `create_sale` rechaza negocio inactivo dentro de transacción.
  - Migración V2 diagnóstico completo ante SKU NULL/duplicados.
  - Migración reintentable tras corrección de datos.
- Ejecutable con `pytest` desde `fase16/`.
- Informe separado.

---

## 2. ARCHIVOS A CREAR/MODIFICAR EN `fase16/`

| Archivo | Acción | Motivo |
|---------|--------|--------|
| `app/core/migrations.py` | Copiar de fase1/ + corregir | Diagnóstico V2, backup con microsegundos, sin migraciones parciales |
| `app/core/services/sale_service.py` | Copiar de fase1/ + corregir | Negocio activo dentro de transacción, contrato preview_sale |
| `app/core/services/product_service.py` | Copiar de fase1/ + corregir | Validación compartida, estado final en update() |
| `app/core/services/business_service.py` | Copiar de fase1/ (sin cambios funcionales) | Referencia para is_active |
| `app/core/models.py` | Copiar de fase1/ | Sin cambios |
| `app/core/db.py` | Copiar de fase1/ | Sin cambios |
| `app/core/unit_of_work.py` | Copiar de fase1/ | Sin cambios |
| `app/core/scales.py` | Copiar de fase1/ | Sin cambios |
| `app/core/sqlite_*_repo.py` | Copiar de fase1/ | Sin cambios |
| `app/core/services/category_service.py` | Copiar de fase1/ | Sin cambios |
| `app/core/services/__init__.py` | Copiar de fase1/ | Sin cambios |
| `app/main.py` | Copiar de fase1/ | Sin cambios |
| `tests/conftest.py` | Copiar de fase1/ + adaptar | Fixtures para fase16 |
| `tests/test_*.py` | Copiar + adaptar + nuevas | Regresión + pruebas de correcciones |
| `README_FASE16.md` | Nuevo | Documentación de la variante |
| `docs/MIGRACIONES.md` | Copiar de fase1/ + actualizar | Procedimiento de saneamiento legacy |

---

## 3. INVARIANTES QUE DEBEN CUMPLIRSE

| ID | Invariante | Cómo se verifica |
|----|-----------|------------------|
| INV-01 | `baseline/` y `fase1/` permanecen intactos | Hashes SHA-256 antes y después |
| INV-02 | `update()` no acepta precio negativo | Prueba: `update(price=-50)` → `ValueError` |
| INV-03 | `update()` no acepta stock negativo | Prueba: `update(stock=-7)` → `ValueError` |
| INV-04 | `update()` no acepta nombre vacío | Prueba: `update(name="   ")` → `ValueError` |
| INV-05 | `update()` no acepta política inválida | Prueba: `update(inventory_policy="TRACKED")` → `ValueError` o `IntegrityError` |
| INV-06 | `update()` preserva campos no recibidos | Prueba: actualizar solo precio → stock y categoría se mantienen |
| INV-07 | `update()` falla atómicamente | Prueba: validación falla → ninguna modificación en BD |
| INV-08 | `create_sale` rechaza negocio inactivo | Prueba: `set_active(False)` + `create_sale` → `ValueError`, sin venta ni ítems |
| INV-09 | Comprobación negocio activo dentro de transacción | Prueba: desactivar negocio durante transacción → venta rechazada |
| INV-10 | Migración V2 diagnostica SKU NULL | Prueba: legacy con SKU NULL → `MigrationError` con reporte de filas |
| INV-11 | Migración V2 diagnostica SKU duplicados | Prueba: legacy con SKU duplicados → `MigrationError` con reporte |
| INV-12 | Migración reintentable tras corrección | Prueba: corregir datos legacy + reejecutar migración → éxito |
| INV-13 | Sin migraciones parciales | Prueba: fallo en pre-validación → no se registra versión en `schema_migration` |
| INV-14 | Backup creado antes de migración | Prueba: archivo `.bak-<timestamp>` existe tras migrar |

---

## 4. PRUEBAS QUE QA DEBE CREAR

### En `fase15/` (adversarial sobre fase1 original):

| Archivo | Pruebas |
|---------|---------|
| `test_concurrency_adversarial.py` | Dos procesos venden últimas unidades; mismas SKU simultáneas; misma idempotencia; crear/modificar/eliminar categoría simultánea |
| `test_atomicity_adversarial.py` | Interrupción tras add_sale; error después de cada escritura; cierre abrupto de proceso; conexión no liberada tras error |
| `test_migrations_adversarial.py` | Legacy con SKU duplicados; SKU NULL; stock negativo; migración interrumpida y reejecutada; modificación de migración registrada; backup verificado |
| `test_isolation_adversarial.py` | Consultar productos de otro negocio; modificar registro ajeno; venta con producto de otro negocio; restricciones SQL directo |
| `test_integrity_adversarial.py` | Múltiples variantes predeterminadas; cantidad negativa en venta; precio fuera de rango; consistencia ventas-detalles-totales; FK sale_item → producto inexistente |
| `test_operations_adversarial.py` | BD bloqueada por otro proceso; archivo SQLite dañado; conexión interrumpida; disco sin espacio (BLOCKED si no simulable) |

### En `fase16/tests/` (regresión + nuevas sobre fase16):

| Archivo | Pruebas |
|---------|---------|
| `test_product_update_validation.py` | INV-02, INV-03, INV-04, INV-05, INV-06, INV-07 |
| `test_sale_inactive_business.py` | INV-08, INV-09 |
| `test_migration_v2_diagnosis.py` | INV-10, INV-11, INV-12, INV-13, INV-14 |
| `test_regression_*.py` | Las 54 pruebas originales adaptadas a fase16 |

---

## 5. VERIFICACIÓN DE INTEGRIDAD DE `baseline/` Y `fase1/`

**Método:** Hash SHA-256 de todos los archivos Python en `baseline/` y `fase1/` antes de iniciar cualquier trabajo de Fase 1.6, y comparar al finalizar.

```
sha256sum baseline/app/core/*.py baseline/app/core/services/*.py baseline/app/main.py
sha256sum fase1/app/core/*.py fase1/app/core/services/*.py fase1/app/main.py
```

Estos hashes se registran en el informe final de Fase 1.6 como evidencia de que no se modificaron.

---

## 6. CRITERIOS DE CIERRE POR ESPECIALISTA

### Architect
- [ ] Especificaciones técnicas entregadas (este documento)
- [ ] Invariantes definidas y verificables
- [ ] Especificación de pruebas para QA en ambos conjuntos

### Developer
- [ ] `fase16/` creada como copia de `fase1/` con correcciones
- [ ] Los 3 defectos altos corregidos (AL-01, AL-02, AL-03)
- [ ] ME-04 corregido (negocio inactivo bloquea ventas)
- [ ] `baseline/` y `fase1/` intactos (verificar hashes)

### QA Engineer
- [ ] `fase15/` reparado y ejecutable (pruebas adversariales sobre fase1)
- [ ] `fase16/tests/` creado y ejecutable (regresión + nuevas sobre fase16)
- [ ] Los 3 defectos altos reproducidos en fase1 original y ausentes en fase16
- [ ] Los 4 FAIL cuestionados resueltos con evidencia concreta
- [ ] Informes separados para cada conjunto

### Code Reviewer
- [ ] Auditoría de cambios en `fase16/` vs `fase1/`
- [ ] Verificar que no hay regresiones
- [ ] Verificar que los defectos altos están corregidos
- [ ] Veredicto: APROBADO / APROBADO CON OBSERVACIONES / RECHAZADO

### Orchestrator
- [ ] Consolidar evidencias y resultados
- [ ] Entregar informe final de Fase 1.6
- [ ] Verificar que no se inició Fase 2 automáticamente

---

## 7. CRITERIOS DE CIERRE GLOBALES DE FASE 1.6

- [ ] Los tres defectos altos corregidos y demostrados (reproducidos en fase1 original, ausentes en fase16)
- [ ] ME-04 corregido y demostrado
- [ ] Artefactos de QA reproducibles desde cero (ambos conjuntos)
- [ ] Hallazgos cuestionados resueltos con evidencia
- [ ] Todas las pruebas originales aplicables continúan pasando en fase16
- [ ] Auditoría de Code Reviewer sin hallazgos críticos ni altos nuevos
- [ ] `baseline/` y `fase1/` intactos (hashes verificados)
- [ ] Informes originales de Fase 1 y Fase 1.5 preservados
- [ ] Fase 2 no iniciada automáticamente

---

**Este documento guía al Developer en la implementación de Fase 1.6. No se ha modificado ningún archivo de código aún.**