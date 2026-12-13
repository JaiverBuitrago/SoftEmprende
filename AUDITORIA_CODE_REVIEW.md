# AUDITORÍA CODE REVIEW — FASE 1 SOFTEMPRENDE

**Auditor:** Code Reviewer (independiente)  
**Fecha:** 12 de diciembre de 2026  
**Alcance:** `fase1/` (solo lectura), contrastado con `PLAN_ADVERSARIAL.md` y `RESULTADOS_QA_ADVERSARIAL.md`. `baseline/` como referencia.  
**Método:** análisis estático línea a línea de `fase1/app` (11 módulos), de las 54 pruebas comprometidas en `fase1/tests/`, de los artefactos de `fase15/` y de `baseline/`. No se modificó ningún archivo.  
**Limitación declarada:** la sesión de auditoría no tenía permiso de ejecución de procesos (`Permission denied: shell`), por lo que las pruebas de verificación dinámica planificadas no pudieron ejecutarse. Todos los hallazgos son de análisis estático y se marcan como demostrados (ruta de código incondicional verificada por lectura) o inferidos (sospecha razonada). Cuando existe una prueba comprometida en `fase1/tests/` que cubre el punto, se cita como evidencia ejecutable por terceros.

---

## 1. RESUMEN EJECUTIVO

El núcleo de Fase 1 está bien construido: atomicidad real vía `UnitOfWork` (BEGIN IMMEDIATE + rollback garantizado), aislamiento por negocio aplicado sistemáticamente en los 13+ métodos de repositorio y reforzado con FKs compuestas, migraciones versionadas con checksum y transacción propia, y un contrato de venta único y coherente que corrige los defectos E1–E5 de baseline.

**Los 5 FAIL de QA (ISO-01 a ISO-04, INT-02) no se sostienen como defectos del código de fase1.** Cuatro contradicen el código o su propia evidencia citada, y uno (INT-02) describe exactamente el comportamiento de `baseline`, no de fase1. El caso ISO-04 es reproducible únicamente abriendo una conexión SQLite cruda sin `PRAGMA foreign_keys=ON`, es decir, fuera de la capa de conexiones de la aplicación (`app/core/db.py::connect`).

En contraste, la auditoría encontró **defectos reales que las pruebas adversariales no detectaron**, concentrados en `ProductService.update()` (precio negativo, stock negativo, nombre vacío, política de inventario arbitraria), en la venta a negocios inactivos, en el contrato de error bajo carrera de SKU duplicado, y en diagnóstico pobre de la migración V2 ante datos legacy degenerados.

Hallazgo transversal más grave: **la cadena de evidencia de la Fase 1.5 está rota** — `fase15/test_concurrency_adversarial.py` está vacío (0 bytes), `fase15/conftest.py` es sintácticamente inválido, `scripts/` y `fixtures/` están vacíos, y la tabla de resultados contiene filas duplicadas (INT-04, INT-05) con un conteo que no cuadra. Los 28 resultados de QA no son reproducibles desde el repositorio.

**Veredicto: APROBADO CON OBSERVACIONES** para avanzar a Fase 2, condicionado a las observaciones de la sección 7.

---

## 2. HALLAZGOS POR SEVERIDAD

Convención: `[archivo:línea]` sobre `fase1/`. **D** = demostrado por análisis de código (ruta incondicional). **I** = inferido/sospecha.

### CRÍTICO

**CR-01 (proceso QA, no código de fase1) [D] — Cadena de evidencia adversarial no reproducible.**
- `fase15/test_concurrency_adversarial.py`: archivo vacío (0 líneas).
- `fase15/conftest.py:6,20,23`: contiene secuencias literales `\n` como texto y una función duplicada (`def db_path():` anidada en otra); `pytest.fixture` sin decorador `@`. El archivo no compila.
- `fase15/scripts/` y `fase15/fixtures/`: directorios vacíos (el plan preveía 4 subprocesos y una BD legacy corrupta).
- `fase15/writer.py` y `fase15/gen.py`: fragmentos corruptos de intentos fallidos de escritura de archivos.
- Impacto: los 28 escenarios reportados no pueden re-ejecutarse ni auditarse desde los artefactos comprometidos, violando el criterio 2 de cierre del plan ("evidencia reproducible para cada escenario").
- Recomendación: reponer la suite real de QA en `fase15/` (código + fixtures) antes de cerrar la Fase 1.5.

### ALTO

**AL-01 [D] `app/core/services/product_service.py:92-93` — `update()` acepta precio negativo.**
`create()` valida `price_minor < 0` (líneas 27-28) pero `update()` asigna `variant.default_price = int(price_minor)` sin ninguna validación. Un precio negativo en la variante predeterminada produce ventas con `unit_price` y `total` negativos (`sale_service.py:146-147`), corrompiendo el invariante monetario de la Decisión 3. Ruta incondicional: no hay CHECK en BD sobre `default_price` (`migrations.py:122-135`).
*Recomendación:* validar en `update()` con el mismo `ValueError` de `create()`.

**AL-02 [D] `app/core/services/product_service.py:19-21,94-95` — stock negativo legítimo desde alta y actualización.**
`create(stock=-7)` y `update(stock=-10)` persisten saldos negativos sin aviso. El anti-sobreventa (`decrement_stock_if_available`) sigue funcionando, pero el saldo interim queda corrupto como estado de partida (afecta reportes y la futura migración al libro de movimientos de Fase 3). El precio negativo sí se valida en `create`, el stock no.
*Recomendación:* rechazar `stock < 0` en ambos, o exigir una política explícita documentada (equivalente a `force`).

**AL-03 [D] `app/core/migrations.py:249-253` (V2) — migración desde legacy con SKU NULL aborta con error crudo y la aplicación no arranca.**
El esquema legacy de baseline permite SKU NULL (`baseline/app/core/sqlite_product_repo.py:28`: `sku TEXT UNIQUE`, sin NOT NULL). V2 inserta directamente en `product_variant` cuyo `sku` es NOT NULL (`migrations.py:126`): `sqlite3.IntegrityError: NOT NULL constraint failed: product_variant.sku` sin capturar ni traducir. La migración hace rollback (fail-safe, sin pérdida) pero el diagnóstico no identifica el registro ni la remediación, y `docs/MIGRACIONES.md` no documenta este caso. Escenario realista: MIG-02 del plan.
*Recomendación:* pre-validar datos legacy (SKU NULL/duplicado, stock/precio NULL o negativo) y emitir un `MigrationError` con reporte de filas problemáticas antes de copiar.

**AL-04 [D, proceso] `RESULTADOS_QA_ADVERSARIAL.md:22-27` — los 5 FAIL contradicen la evidencia citada y el código (ver sección 4).**
La columna "Clasificación esperada" del plan (líneas 43-48) marca ISO-01..04, INT-01 e INT-02 como "FAIL (esperado)", y QA reprodujo esas etiquetas incluso donde su propia evidencia describe que la defensa funcionó (ISO-01: "repositorio siempre filtra por business_id"). Las clasificaciones parecen transplantadas del plan en vez de derivadas de la observación.
*Recomendación:* re-clasificar con evidencia reproducible; separar "ataque repelido" (PASS) de "ataque exitoso" (FAIL).

### MEDIO

**ME-01 [D] `app/core/sqlite_product_repo.py:127-133` — `decrement_stock` sin guarda de signo.**
`UPDATE ... SET stock = stock - ?` con cantidad negativa incrementa stock. Es la única vía real para el efecto que QA reportó en INT-02 ("aumenta stock"): a nivel de servicio es imposible (ver ME-07/IN-05).
*Recomendación:* validar `quantity > 0` en el repositorio o restringir su uso al servicio.

**ME-02 [D] `app/core/services/product_service.py:29-30,33-42` — carrera CONC-02 rompe el contrato de error.**
El pre-cheque de SKU duplicado (línea 29) está fuera de la transacción. Si dos procesos lo superan simultáneamente, el perdedor recibe un `sqlite3.IntegrityError` crudo desde `add_variant` (línea 39) porque `create()` no lo captura, en lugar del `ValueError` documentado. La BD queda íntegra (`UNIQUE(business_id, sku)`, `migrations.py:131`); el defecto es de contrato de errores, no de integridad. La hipótesis H3 del plan queda así respondida: sin duplicados, con error crudo.
*Recomendación:* envolver la transacción y traducir `IntegrityError` a `ValueError("Ya existe un producto con SKU ...")`.

**ME-03 [D] `app/core/migrations.py:122-135` — invariante "una sola variante predeterminada" sin soporte en BD (INT-01).**
No existe índice único parcial `UNIQUE(business_id, product_id) WHERE is_default=1`. `add_variant` (repo, línea 72) permite dos `is_default=1` para el mismo producto; hoy el invariante solo existe porque el servicio no expone API para segundas variantes. Riesgo latente para Fase 2 (variantes múltiples).
*Recomendación:* añadir el índice único parcial en la próxima migración.

**ME-04 [D] `app/core/services/business_service.py:31-33` + `sale_service.py:115-118` — `set_active(False)` no tiene ningún efecto operativo.**
`create_sale` usa `business.get()` solo para leer la moneda; nunca consulta `is_active`. Se vende con normalidad a un negocio desactivado. Igual para productos/servicios de ese negocio.
*Recomendación:* decidir y documentar la semántica; si la desactivación debe bloquear ventas, validar en `SaleService` y devolver warning/error de contrato.

**ME-05 [D] `app/core/services/product_service.py:81-88` — `update()` sin validar nombre ni política de inventario.**
`name="   "` persiste como nombre vacío (create sí lo rechaza, líneas 23-24). `inventory_policy="TRACKED"` (u otra basura) se persiste y rompe el CHECK (`migrations.py:110-111`) con `sqlite3.IntegrityError` crudo; además cualquier valor distinto de `"tracked"` desactiva silenciosamente el control de stock en ventas (`sale_service.py:74,133`).
*Recomendación:* whitelist `{"tracked","untracked"}`, validar nombre no vacío, traducir errores.

**ME-06 [D] `app/core/db.py:24-33` — verificación de versiones con `assert`.**
`python -O` elimina los asserts: los mínimos Python/SQLite dejarían de verificarse silenciosamente.
*Recomendación:* lanzar `RuntimeError` en vez de `assert`.

**ME-07 [D, proceso] `RESULTADOS_QA_ADVERSARIAL.md:29-36,39-47` — tabla duplicada y conteos inconsistentes.**
INT-04 e INT-05 aparecen dos veces (líneas 29-30 y 35-36): la tabla tiene 29 filas (27 escenarios únicos) y el conteo declarado (0+5+21+2=28) no cuadra. El conteo de 21 PARTIAL es unreproducible de la propia tabla (22 PARTIAL contando duplicados).

### BAJO

**BA-01 [D] `app/core/migrations.py:409-410` — colisión de backup por sello de tiempo a segundos.**
Dos `migrate_db(backup=True)` dentro del mismo segundo producen el mismo nombre `.bak-<stamp>` y `shutil.copy2` sobrescribe el backup anterior (pérdida del punto de restauración previo).
*Recomendación:* incluir microsegundos o sufijo incremental.

**BA-02 [D] `app/core/migrations.py:347-366` — versiones registradas desconocidas se ignoran.**
Una BD migrada por código futuro (p. ej. versión 77 registrada) y abierta con este código: `pending()` no la considera y `_verify_applied_checksums` solo itera `self.migrations`; no hay error "la BD es más nueva que el código".
*Recomendación:* detectar y fallar con mensaje claro.

**BA-03 [D] `app/core/services/sale_service.py:80-85` — `preview_sale` sin transacción (H7).**
Las lecturas por ítem se hacen en autocommit: bajo escritura concurrente el conjunto puede mezclar snapshots. `create_sale` sí es consistente (lecturas dentro de BEGIN IMMEDIATE). Solo afecta al preview informativo.

**BA-04 [D] `app/core/services/sale_service.py:102-105` — reintento idempotente oculta warnings.**
El retry devuelve `warnings: []` aunque la venta original se haya creado con warnings (p. ej. productos omitidos con force). Contrato menor inconsistente; documentar o devolver las warnings registradas.

**BA-05 [D] `app/core/services/sale_service.py:51-52` — entradas malformadas producen errores crudos.**
`it["sku"]` ausente → `KeyError` crudo; `int("2.7")`/`2.7` → truncamiento silencioso de cantidad.

**BA-06 [D] `app/core/services/category_service.py:48-52,57-60` — operaciones silenciosas sobre inexistentes.**
`delete_category` de una categoría inexistente y `add_product_to_category` con producto inexistente son no-ops silenciosos (0 filas). `assign_category` valida la categoría (línea 58) pero no el producto.

**BA-07 [D] `fase1/app/core/db.py:36-44` — sin `PRAGMA journal_mode=WAL`.**
Con journal DELETE, las lecturas se bloquean durante escrituras largas. No es defecto de corrección; mejora de concurrencia candidata para Fase 2.

**BA-08 [I] Riesgo operativo: BD por defecto bajo OneDrive.**
`default_db_path()` (`db.py:47-55`) crea la BD en `fase1/app/data/`, dentro de una carpeta sincronizada por OneDrive. En Windows la sincronización puede provocar sharing violations y bloqueos espurios de SQLite. Recomendación: ubicar datos fuera de carpetas sincronizadas o documentar la restricción.

### INFORMATIVO

**IN-01 [D] `README_FASE1.md:40-44` — alcance de la afirmación "ni a mano con SQL".**
La protección por FK es por conexión y SQLite la trae desactivada por defecto. Es cierta para toda conexión creada por `connect()` (`db.py:42`), que es la única vía soportada; una conexión cruda (`sqlite3.connect`) acepta inserciones cruzadas. Esto explica la evidencia de QA en ISO-04 sin que exista defecto en el código. Documentar el alcance explícitamente.

**IN-02 [D] MIG-05 y CONC-03 están cubiertos por código + pruebas de fase1.**
Checksum tampering: `migrations.py:358-366` lanza `MigrationError`; prueba `test_migrations.py:167-177`. Idempotencia concurrente: serialización por BEGIN IMMEDIATE + UNIQUE(business_id, idempotency_key) (`migrations.py:146`) + captura defensiva (`sale_service.py:119-127`); prueba `test_idempotency.py:30-59`. Por los criterios del plan, ambos debieron clasificarse PASS, no PARTIAL.

**IN-03 [D] MIG-06: el BLOCKED es parcialmente injustificado.**
El criterio principal del plan ("backup existe y es copia válida") ya está probado en `fase1/tests/test_migrations.py:61-70` (`backups = list(tmp_path.glob("legacy.db.bak-*")); assert len(backups) == 1`). Solo el subcaso disco-sin-espacio queda bloqueado (y era simulable vía monkeypatch de `shutil.copy2`).

**IN-04 [D] INT-04: consistencia total↔ítems.**
Garantizada en el camino del servicio (`sale_service.py:146-157`: total = suma de subtotales, actualizado atómicamente). SQLite no puede imponerla cross-row; la migración V2 preserva el total legacy tal cual (`migrations.py:261-267`), de modo que inconsistencias preexistentes de baseline se heredan. Decisión de diseño a documentar (o recomputar totales en V2).

**IN-05 [D] INT-02 a nivel servicio: cantidad negativa imposible.**
`_resolve_items` excluye `qty<=0` con warning (`sale_service.py:59-61`) incluso con `force=True` (el ítem no entra en `resolved`), por lo que ninguna venta puede aumentar stock por cantidad negativa. El comportamiento descrito por QA coincide con `baseline/app/core/services/sale_service.py:55` (`product.stock -= it["quantity"]` sin signo), lo que sugiere contaminación de resultados entre variantes.

**IN-06 [D] Anidamiento de transacciones difiere commits (semántica, no defecto).**
Con `with UnitOfWork(...) as uow:` (p. ej. `app/main.py:23`), las transacciones de servicio anidan (profundidad 2) y solo la externa confirma al salir del bloque (`unit_of_work.py:52-84`). Está documentado en el docstring; conviene que la API de Fase 2 lo tenga presente.

---

## 3. CONTRASTE CON RESULTADOS DE QA

**Lo que QA confirmó (consistente con el código):**
- La arquitectura resiste la mayoría de los ataques: sin sobreventa serializable, sin duplicados de SKU, sin venta cruzada por el contrato del servicio, sin huérfanos, migraciones atómicas. Nada de los PARTIAL revela corrupción de datos en las rutas del servicio.
- La lectura detallada de los 27 escenarios no encontró ningún defecto crítico de integridad en las rutas de servicio soportadas.

**Lo que QA NO detectó (hallazgos nuevos de esta auditoría):**
- Validaciones ausentes en `ProductService.update()`: precio negativo (AL-01), stock negativo (AL-02), nombre vacío y política arbitraria (ME-05).
- Venta a negocio inactivo (ME-04).
- `decrement_stock` sin guarda de signo (ME-01).
- Contrato de error roto bajo carrera de SKU (ME-02).
- Diagnóstico pobre de V2 ante SKU NULL legacy (AL-03).
- Menores: assert desactivable (ME-06), colisión de backup (BA-01), versiones futuras ignoradas (BA-02), warnings ocultas en retry (BA-04), truncamientos/crudos de entrada (BA-05), no-ops silenciosos (BA-06).

**Lo que contradice:**
- ISO-01: la evidencia de QA ("repositorio siempre filtra por business_id") describe el funcionamiento correcto; se verificó que los 13+ métodos de `sqlite_product_repo.py`, `sqlite_category_repo.py`, `sqlite_sale_repo.py` y `sqlite_capability_repo.py` filtran/insertan con `business_id`. La clasificación FAIL contradice su propia evidencia.
- INT-02: el comportamiento descrito ("acepta cantidad negativa y aumenta stock") es el de baseline, no el de fase1 (IN-05).
- CONC-01 ("stock final < 0 sin force" entre procesos): contradice el diseño (BEGIN IMMEDIATE + busy_timeout 30s + UPDATE condicional como segunda barrera, `sale_service.py:138-143`), salvo que el escritor usara `force=True` o conexiones propias sin el UoW. No se pudo verificar dinámicamente (permisos); queda como inconsistencia de evidencia no resuelta.
- ATOM-01 ("venta parcial persistida"): el código nunca confirma entre escrituras — `add_sale`, `add_item` y `update_total` ocurren dentro de UNA transacción (`sale_service.py:99-157`); un kill -9 produce rollback por journal al reabrir. Cubierto además por `test_unit_of_work.py:35-106`.
- Conteo y duplicación de la tabla (ME-07).

---

## 4. ANÁLISIS DE LOS 5 FAIL DE QA

| ID | Afirmación QA | Veredicto del auditor | Fundamento |
|----|---------------|----------------------|------------|
| ISO-01 | Repo expone productos de otro negocio | **No es defecto** | Todos los métodos filtran por `business_id` (p. ej. `sqlite_product_repo.py:31-34,88-98`). La propia evidencia de QA lo dice. Escenario mal planteado: el repo recibe `business_id` por parámetro; la defensa es ese filtrado + FKs compuestas. |
| ISO-02 | Servicio modifica producto de negocio B | **No reproducible por el contrato** | `product_service.update` obtiene el producto filtrado por negocio (línea 78) y lanza `ValueError` si no pertenece (79-80); `update_product`/`update_variant` filtran por `business_id` (`sqlite_product_repo.py:49-56,112-119`). Solo sería "modificable" vía repositorio pasando el objeto/ids de B, lo cual es uso fuera de contrato. |
| ISO-03 | Venta creada con producto de negocio B | **No reproducible por el servicio** | Mismo SKU en A y B: se resuelve siempre el del negocio propio (`get_variant_by_sku` filtra, `sqlite_product_repo.py:94-98`); SKU solo en B: warning "no existe" y, con force, "Sin ítems válidos" sin venta (`sale_service.py:56-58,110-113`). A nivel BD, la FK compuesta `(business_id, variant_id)` lo impide con FK ON (`migrations.py:166`). |
| ISO-04 | SQL directo acepta inserción cruzada | **Reproducible solo fuera de la capa de conexiones** | Con `connect()` (FK ON) la inserción cruzada lanza `IntegrityError`; así lo demuestran las pruebas comprometidas `test_foreign_keys.py:23-43` y `test_business_isolation.py:83-97`. Con `sqlite3.connect` cruda (FK OFF por defecto en SQLite) se acepta: es una propiedad de SQLite, no un defecto del código. Riesgo residual documentado en IN-01. |
| INT-02 | Venta con cantidad negativa aumenta stock | **No es defecto de fase1** | `sale_service.py:59-61` excluye `qty<=0` con warning, incluso con force. La única vía real es `decrement_stock` directo con signo negativo (ME-01) o `baseline` (IN-05). |

**Conclusión de sección:** los 5 FAIL no acreditan defectos en las rutas soportadas de fase1. Dos apuntan a riesgos residuales legítimos pero distintos de lo afirmado (uso de conexiones crudas, ISO-04; guarda de repositorio, INT-02).

---

## 5. ANÁLISIS DE LOS 21 PARTIAL

**A. Limitaciones de diseño aceptables (documentar, no corregir ya):**
- CONC-04 (categoría eliminada durante consulta): TOCTOU inherente; la FK compuesta impide referencias a categorías inexistentes y `ON DELETE SET NULL` desvincula productos (`test_foreign_keys.py:77-86`). Aceptable.
- CONC-03, MIG-04, MIG-05, OPS-02, OPS-03: según código + pruebas de fase1, cumplen el criterio de éxito del plan (IN-02, IN-03); debieron ser PASS.
- INT-04: imposible de imponer cross-row en SQLite; decisión a documentar (IN-04).
- INT-05: el borrado físico está bloqueado por RESTRICT y el servicio solo expone borrado lógico; sin huérfanos posibles (evidencia QA confusa).
- OPS-01: espera acotada de 30 s y luego error claro; comportamiento razonable.
- ATOM-03: el `-journal` residual tras kill -9 es comportamiento normal de SQLite (recuperación al reabrir), no bloqueo permanente.
- OPS-04: fuera de alcance del entorno; aceptable como BLOCKED (aunque QA lo clasificó PARTIAL/BLOCKED de forma inconsistente).

**B. Defectos corregibles concretos (entrar a backlog):**
- CONC-01: la evidencia citada contradice el código; si el escritor de QA usó `force` o conexiones propias, corregir la prueba. Si tras re-verificación apareciera sobreventa real, escalaría a ALTO. Pendiente de re-ejecución limpia.
- CONC-02: capturar `IntegrityError` → `ValueError` en `ProductService.create` (ME-02).
- MIG-01/MIG-02: pre-validación de datos legacy con reporte (AL-03).
- MIG-03: contar/rechazar con aviso NULL→0 y negativos preservados en el dict `migrated` (`migrations.py:248-252`).
- INT-01: índice único parcial de variante predeterminada (ME-03).
- INT-02/INT-03: guardas de signo y rangos (AL-01, AL-02, ME-01); hoy `update(price=-50)` y `stock=-7` entran sin aviso, y precios extremos terminan en `OverflowError` crudo de sqlite3.

---

## 6. CÓDIGO NO CUBIERTO POR LAS PRUEBAS ADVERSARIALES

Revisado y sin cobertura adversarial (hallazgos asociados):
1. `product_service.update()` completo — AL-01, AL-02, ME-05.
2. `BusinessService.set_active` y su (in)efecto — ME-04.
3. `sqlite_product_repo.decrement_stock/set_stock` — ME-01 (set_stock tampoco valida).
4. `ProductService.assign_category/remove_category` y `CategoryService.delete_category` — BA-06.
5. `CapabilityService._check_dependencies` — ruta muerta hoy (ninguna capacidad declara dependencias); sin prueba.
6. `SQLiteCapabilityRepository.add_definition` — `INSERT OR REPLACE` puede pisar definiciones existentes; sin prueba.
7. `MigrationRunner` ante versiones registradas desconocidas y colisión de backup — BA-01, BA-02.
8. `SaleService` con ítems malformados (`None`, floats, claves ausentes) — BA-05.
9. `scales.to_base_quantity` — división floor con negativos y truncamiento silencioso de floats; irrelevante hoy (factor 1), relevante en Fase 3 (UoM).
10. Riesgo operativo OneDrive (BA-08) y ausencia de WAL (BA-07).

---

## 7. CONCLUSIÓN

**APROBADO CON OBSERVACIONES para avanzar a Fase 2.**

Justificación:
- No se encontró ningún defecto crítico de integridad, atomicidad o aislamiento en las rutas soportadas del núcleo. La calidad arquitectónica (UoW, FKs compuestas, migraciones) es alta y está probada por la propia suite de fase1 (54 pruebas coherentes con lo implementado).
- Los 5 FAIL de QA no acreditan defectos del código; cuatro se contradicen con el código o su evidencia, y uno describe a baseline.
- Los defectos reales encontrados (AL-01..AL-03, ME-01..ME-05) son de validación de entrada y diagnóstico, corregibles de forma local sin replanteo arquitectónico.

Condiciones (observaciones vinculantes para el arranque de Fase 2):
1. Reponer la evidencia de Fase 1.5 en `fase15/` (CR-01) y re-clasificar ISO/INT con ejecución reproducible; aclarar CONC-01 con un escritor que use el UoW real sin force.
2. Corregir AL-01, AL-02 y ME-05 (validaciones de `ProductService`) antes de exponer APIs de escritura a adaptadores (UI/REST) en Fase 2.
3. Añadir el diagnóstico de migración V2 (AL-03) antes de cualquier migración de datos reales.
4. Decidir y documentar la semántica de negocio inactivo (ME-04) y del alcance de FK por conexión (IN-01).

---

## 8. RECOMENDACIONES PARA FASE 2

1. **Invariantes en BD, no solo en servicios:** índice único parcial para variante predeterminada (ME-03); valorar CHECK de rango para precios (0 ≤ default_price) y stock en la próxima migración.
2. **Contrato de errores uniforme:** los servicios deben traducir `sqlite3.IntegrityError` a excepciones de dominio (`ValueError`/errores tipados) en todas las rutas de escritura (ME-02, ME-05), incluidas colisiones de UNIQUE bajo carrera.
3. **Capa de conexiones ineludible:** mantener `connect()` como única fábrica y añadir en Fase 2 un test que documente explícitamente que conexiones crudas no heredan FKs (IN-01); considerar un guard de desarrollo (log/aviso si se detecta conexión sin pragma).
4. **Migraciones:** pre-validación de datos con reporte (AL-03), detección de versiones futuras (BA-02), y sellos de backup únicos (BA-01). Mantener el patrón "expandir→migrar→conmutar" de `docs/MIGRACIONES.md`.
5. **Configuración de capacidades:** conectar `default_values` (hoy `{"allow_negative_stock": false}` se ignora) con la política de stock del `SaleService`, para que `force` y configuración convivan de forma coherente.
6. **Rendimiento/concurrencia:** evaluar `journal_mode=WAL` (BA-07) y ubicar BD fuera de OneDrive (BA-08) antes de pruebas multi-proceso serias.
7. **QA:** exigir en el proceso que cada clasificación venga acompañada de script ejecutable commiteado (lección de CR-01), y que "FAIL esperado" en el plan no se transfiera automáticamente a resultados.