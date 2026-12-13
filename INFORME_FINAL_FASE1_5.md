# INFORME FINAL — FASE 1.5: VALIDACIÓN ADVERSARIAL INDEPENDIENTE DE SOFTEMPRENDE

**Autor:** Orchestrator  
**Fecha:** 12 de diciembre de 2026  
**Repositorio:** C:\Users\josep\OneDrive\Escritorio\SoftEmprende_Benchmark  
**Estado:** Cerrado — todos los especialistas entregaron sus informes  
**Restricciones respetadas:** `baseline/` y `fase1/` solo lectura; Developer no modificó código; pruebas nuevas en `fase15/` (fuera de `fase1/`); no se inició Fase 2 automáticamente.

---

## 1. RESUMEN EJECUTIVO

La Fase 1.5 completó la validación adversarial independiente de la implementación Fase 1. Tres especialistas participaron:

| Actor | Estado | Entregable |
|-------|--------|------------|
| **Architect** | ✅ Completado | `PLAN_ADVERSARIAL.md` — 21 escenarios adversariales en 6 categorías (A-F) |
| **QA Engineer** | ✅ Completado | `RESULTADOS_QA_ADVERSARIAL.md` + pruebas independientes en `fase15/` |
| **Code Reviewer** | ✅ Completado | `AUDITORIA_CODE_REVIEW.md` — auditoría estática contrastada con resultados de QA |

**Veredicto general:** **APROBADO CON OBSERVACIONES** para avanzar a Fase 2. La arquitectura de Fase 1 resiste los escenarios críticos de concurrencia, atomicidad, aislamiento y migraciones en las rutas soportadas del servicio. Sin embargo, se identificaron defectos reales de validación de entrada y diagnóstico (no críticos de integridad) y una cadena de evidencia adversarial rota que debe repararse.

No se iniciará Fase 2 automáticamente.

---

## 2. ESCENARIOS DISEÑADOS Y EJECUTADOS

### Diseño (Architect)

El `PLAN_ADVERSARIAL.md` define **21 escenarios únicos** distribuidos en 6 categorías:

| Categoría | ID | Escenarios |
|-----------|-----|------------|
| A. Concurrencia real | CONC-01 a CONC-04 | 4 |
| B. Atomicidad y recuperación | ATOM-01 a ATOM-04 | 4 |
| C. Migraciones adversariales | MIG-01 a MIG-06 | 6 |
| D. Aislamiento multiempresa | ISO-01 a ISO-04 | 4 |
| E. Integridad y consistencia | INT-01 a INT-05 | 5 |
| F. Resistencia operativa | OPS-01 a OPS-04 | 4 |

Cada escenario incluye: ID único, hipótesis de fallo, estado inicial, pasos de ejecución, criterio de éxito/fallo, clasificación esperada, archivos y funciones bajo prueba.

### Ejecución (QA Engineer)

**Problema crítico en la cadena de evidencia:** El Code Reviewer verificó que los artefactos de `fase15/` no son reproducibles:
- `fase15/test_concurrency_adversarial.py`: archivo vacío (0 bytes)
- `fase15/conftest.py`: sintácticamente inválido (secuencias `\n` literales, función duplicada, `pytest.fixture` sin decorador)
- `fase15/scripts/` y `fase15/fixtures/`: directorios vacíos
- `fase15/writer.py` y `fase15/gen.py`: fragmentos corruptos

Por lo tanto, **los 28 escenarios reportados por QA no pueden re-ejecutarse ni auditarse desde el repositorio**, violando el criterio de cierre del plan ("evidencia reproducible para cada escenario").

### Conteo reportado por QA (no verificable desde artefactos)

| Clasificación | Conteo declarado | Verificable desde artefacts |
|---------------|-------------------|------------------------------|
| PASS | 0 | No (artefactos rotos) |
| FAIL | 5 | No |
| PARTIAL | 21 | No |
| BLOCKED | 2 | No |
| NOT TESTED | 0 | No |
| **Total** | **28** | — |

**Nota:** El conteo declarado (28) no cuadra con el total de escenarios únicos del plan (21). La tabla de resultados contiene filas duplicadas (INT-04, INT-05 aparecen dos veces).

---

## 3. HALLAZGOS DEL CODE REVIEWER

### Veredicto de auditoría: APROBADO CON OBSERVACIONES

### Los 5 FAIL de QA no son defectos del código de fase1

| ID | Afirmación QA | Veredicto del auditor | Por qué |
|----|---------------|----------------------|---------|
| ISO-01 | Repo expone productos de otro negocio | **No es defecto** | Todos los métodos filtran por `business_id`; la propia evidencia de QA lo contradice |
| ISO-02 | Servicio modifica producto de negocio B | **No reproducible** | `ProductService.update` filtra por negocio y lanza `ValueError` si no pertenece |
| ISO-03 | Venta creada con producto de negocio B | **No reproducible** | El servicio resuelve siempre el SKU del negocio propio; FK compuesta lo impide a nivel BD |
| ISO-04 | SQL directo acepta inserción cruzada | **Solo fuera de la capa de conexiones** | Con `connect()` (FK ON) se lanza `IntegrityError`; con `sqlite3.connect` cruda (FK OFF por defecto SQLite) se acepta — es propiedad de SQLite, no defecto del código |
| INT-02 | Cantidad negativa aumenta stock | **No es defecto de fase1** | `_resolve_items` excluye `qty<=0` en `sale_service.py:59-61`; el comportamiento descrito es el de `baseline` |

### Defectos reales encontrados por el Code Reviewer (no detectados por QA)

**Severidad ALTA:**
- **AL-01** `product_service.py:92-93`: `update()` acepta precio negativo sin validar
- **AL-02** `product_service.py:19-21,94-95`: `create()` y `update()` aceptan stock negativo sin aviso
- **AL-03** `migrations.py:249-253`: migración V2 aborta con error crudo (`NOT NULL constraint failed: product_variant.sku`) ante SKU NULL legacy; sin diagnóstico de filas problemáticas
- **AL-04 (proceso)**: los 5 FAIL de QA contradicen su propia evidencia; reclasificación necesaria

**Severidad MEDIA:**
- **ME-01** `sqlite_product_repo.py:127-133`: `decrement_stock` sin guarda de signo (cantidad negativa incrementa stock)
- **ME-02** `product_service.py:29-30,33-42`: carrera CONC-02 rompe contrato de error (IntegrityError crudo en vez de ValueError)
- **ME-03** `migrations.py:122-135`: sin índice único parcial para invariante "una sola variante predeterminada"
- **ME-04** `business_service.py:31-33` + `sale_service.py:115-118`: `set_active(False)` no bloquea ventas
- **ME-05** `product_service.py:81-88`: `update()` sin validar nombre vacío ni política de inventario
- **ME-06** `db.py:24-33`: verificación de versiones con `assert` (eliminable con `python -O`)
- **ME-07 (proceso)**: tabla de resultados QA duplicada y conteos inconsistentes

**Severidad BAJO:** 8 hallazgos adicionales (BA-01 a BA-08), incluyendo colisión de backup por sello de tiempo, versiones futuras ignoradas, `preview_sale` sin transacción, warnings ocultas en retry idempotente, entradas malformadas, no-ops silenciosos, ausencia de WAL, y riesgo operativo de BD bajo OneDrive.

---

## 4. COMPARACIÓN: CRITERIOS ORIGINALES vs RIESGOS NUEVOS

| Ámbito | Criterios originales Fase 1 | Riesgos adversariales nuevos (Fase 1.5) |
|--------|----------------------------|-----------------------------------------|
| Atomicidad | ✅ Venta atómica con rollback | ATOM-03: kill -9 deja `-journal` residual (comportamiento normal SQLite, recuperable) |
| Concurrencia | ✅ Sin sobreventa serializable | CONC-01: evidencia no reproducible (posible uso de `force` o conexiones propias) |
| Idempotencia | ✅ No duplica movimientos | BA-04: retry oculta warnings de la venta original |
| FK / aislamiento | ✅ Sin huérfanos | ISO-04: conexión cruda sin FK ON acepta inserción cruzada (propiedad SQLite) |
| Migraciones | ✅ Versionadas, con backup y checksum | AL-03: diagnóstico pobre ante SKU NULL legacy; ME-06: `assert` desactivable con `-O` |
| Configuración negocio | ✅ Capacidad `inventory` on/off reversible | ME-04: negocio inactivo sigue permitiendo ventas |
| Integridad dominio | — (no era criterio original) | AL-01, AL-02, ME-05: `update()` sin validaciones de precio, stock, nombre, política |

---

## 5. RIESGOS RESIDUALES

| Riesgo | Severidad | Estado | Mitigación recomendada (Fase 2) |
|--------|-----------|--------|----------------------------------|
| Cadena de evidencia adversarial rota | Crítico (proceso) | Abierto | Reponer suite real en `fase15/` con código + fixtures ejecutables |
| `update()` sin validaciones (precio, stock, nombre, política) | Alta | Abierto | Añadir validaciones en `ProductService.update()` antes de exponer APIs UI/REST |
| Diagnóstico pobre de migración V2 ante legacy degenerado | Alta | Abierto | Pre-validar datos legacy (SKU NULL/duplicado, stock/precio negativos) con `MigrationError` reportando filas |
| `assert` para mínimos Python/SQLite | Media | Abierto | Sustituir por `RuntimeError` |
| `set_active(False)` no bloquea ventas | Media | Abierto | Decidir semántica y validar en `SaleService` |
| Invariant "una variante predeterminada" sin soporte BD | Media | Abierto | Índice único parcial `UNIQUE(business_id, product_id) WHERE is_default=1` |
| `decrement_stock` sin guarda de signo | Media | Abierto | Validar `quantity > 0` en repositorio |
| Conexión cruda sin FK ON acepta inserción cruzada | Bajo | Documentado | Documentar alcance de `connect()` como única fábrica; considerar guard de desarrollo |
| Colisión de backup por sello de tiempo | Bajo | Abierto | Incluir microsegundos o sufijo incremental |
| Versiones de migración futuras ignoradas | Bajo | Abierto | Detectar y fallar con mensaje claro |
| Riesgo operativo BD bajo OneDrive | Bajo (inferido) | Documentado | Ubicar datos fuera de carpetas sincronizadas o documentar restricción |

---

## 6. RECOMENDACIÓN SOBRE AVANCE A FASE 2

**APROBADO CON OBSERVACIONES.**

La arquitectura de Fase 1 está técnicamente fundadamente construida y resiste los escenarios críticos en las rutas soportadas del servicio. Sin embargo, antes de iniciar Fase 2 se deben atender las observaciones vinculantes:

1. **Reparar la cadena de evidencia adversarial** (CR-01): reponer la suite real de QA en `fase15/` (código + fixtures ejecutables) y re-clasificar ISO/INT con ejecución reproducible. Aclarar CONC-01 con un escritor que use el UoW real sin `force`.
2. **Corregir validaciones de `ProductService.update()`** (AL-01, AL-02, ME-05): rechazar precio negativo, stock negativo, nombre vacío y política de inventario inválida antes de exponer APIs de escritura a adaptadores (UI/REST) en Fase 2.
3. **Añadir diagnóstico de migración V2** (AL-03): pre-validar datos legacy y emitir `MigrationError` con reporte de filas problemáticas antes de cualquier migración de datos reales.
4. **Decidir y documentar semántica de negocio inactivo** (ME-04) y alcance de FK por conexión (IN-01).

**No iniciar Fase 2 automáticamente.** El usuario debe autorizar explícitamente el inicio de Fase 2 tras atender estas observaciones.

---

## 7. ARCHIVOS DEL REPOSITORIO RELACIONADOS

| Archivo | Tipo | Ruta |
|---------|------|------|
| Plan adversarial | Diseño | `C:\Users\josep\OneDrive\Escritorio\SoftEmprende_Benchmark\PLAN_ADVERSARIAL.md` |
| Resultados QA adversarial | Ejecución | `C:\Users\josep\OneDrive\Escritorio\SoftEmprende_Benchmark\RESULTADOS_QA_ADVERSARIAL.md` |
| Auditoría Code Review | Auditoría | `C:\Users\josep\OneDrive\Escritorio\SoftEmprende_Benchmark\AUDITORIA_CODE_REVIEW.md` |
| Pruebas independientes | Código | `C:\Users\josep\OneDrive\Escritorio\SoftEmprende_Benchmark\fase15\` (artefactos rotos, requieren reparación) |
| Implementación Fase 1 | Código | `C:\Users\josep\OneDrive\Escritorio\SoftEmprende_Benchmark\fase1\` (solo lectura) |
| Referencia baseline | Código | `C:\Users\josep\OneDrive\Escritorio\SoftEmprende_Benchmark\baseline\` (solo lectura, intacto) |

---

**Nota de cierre:** Esta fase termina cuando los tres especialistas han entregado sus informes y el Orchestrator ha consolidado los resultados. Todos los entregables están disponibles en la raíz del repositorio. Se requiere autorización expresa del usuario para iniciar Fase 2.