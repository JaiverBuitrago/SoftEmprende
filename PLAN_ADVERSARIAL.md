# PLAN DE PRUEBAS ADVERSARIALES — FASE 1.5 SOFTEMPRENDE

**Autor:** Orchestrator  
**Fecha:** 12 de diciembre de 2026  
**Alcance:** Implementación Fase 1 en `fase1/` (SOLO LECTURA). `baseline/` intacto (solo lectura).  
**Pruebas nuevas:** Directorio independiente `fase15/` fuera de `fase1/`.  
**Metodología:** Diseñar → Ejecutar → Inspeccionar → Verificar BD → Evidencia reproducible → Clasificar (PASS/FAIL/PARTIAL/BLOCKED/NOT TESTED).

---

## 1. Suposiciones arquitectónicas no verificadas (hipótesis de fallo)

| ID | Suposición | Por qué puede fallar |
|----|-----------|---------------------|
| H1 | `BEGIN IMMEDIATE` en UnitOfWork serializa escrituras correctamente bajo procesos independientes | SQLite en WAL/journal default puede tener comportamiento distinto entre procesos vs hilos |
| H2 | FKs compuestas `(business_id, ...)` impiden accesos cruzados incluso con SQL directo | Las FKs compuestas requieren índices específicos; sin ellos SQLite puede no aplicarlas correctamente |
| H3 | `UNIQUE(business_id, idempotency_key)` previene duplicados bajo concurrencia de procesos | Si dos procesos llegan exactamente al mismo milisegundo, uno puede fallar con IntegrityError crudo no capturado |
| H4 | Rollback completo tras interrupción durante transacción | Si el proceso muere (kill -9) y no cierra la conexión, SQLite puede dejar un journal huérfano o bloqueo residual |
| H5 | Desactivación de `inventory` no afecta ventas anteriores | Si `inventory` se desactiva y reactiva, los saldos de `product_variant.stock` pueden quedar inconsistentes |
| H6 | Migración V2 desde legacy no pierde datos | Si legacy tiene SKU NULL o duplicados, la migración puede fallar silenciosamente o truncar datos |
| H7 | `preview_sale` no modifica estado | `preview_sale` lee sin transacción; bajo escritura concurrente puede devolver un snapshot inconsistente |

---

## 2. Tabla de escenarios adversariales

| ID | Escenario | Categoría | Hipótesis de fallo | Estado inicial | Pasos de ejecución | Criterio éxito | Criterio fallo | Archivos/funciones bajo prueba | Clasificación esperada |
|----|-----------|-----------|-------------------|----------------|-------------------|----------------|----------------|-------------------------------|----------------------|
| CONC-01 | Dos procesos independientes venden últimas unidades del mismo producto | A | Sobreventa por carrera de condiciones | Producto con stock=1 en variante | Proceso A y B inician venta de 1 unidad cada uno simultáneamente; verificar stock final | Un proceso vende, otro rechaza; stock final = 0 o -1 solo con force | Ambos procesos confirman venta; stock final < 0 sin force | `sale_service.py`, `unit_of_work.py` | PARTIAL |
| CONC-02 | Inserciones simultáneas del mismo SKU en dos procesos | A | Duplicado de SKU por race condition | Negocio activo, ningún producto | Dos procesos crean producto con mismo SKU simultáneamente | Uno crea, otro recibe error; un solo registro en BD | Dos registros con mismo SKU | `product_service.py`, `sqlite_product_repo.py` | PARTIAL |
| CONC-03 | Mismo clave de idempotencia en procesos concurrentes | A | Duplicación de venta | Venta existente con clave K | Dos procesos intentan crear venta con idempotency_key=K simultáneamente | Una venta creada, segunda retorna la misma venta_id | Dos ventas distintas con misma clave | `sale_service.py`, `unit_of_work.py` | PARTIAL |
| CONC-04 | Crear/modificar/eliminar categoría simultáneamente | A | Categoría eliminada mientras se consulta | Categoría existente | Proceso A consulta categoría, proceso B la elimina, proceso A intenta usar la categoría | Error controlado o categoría inválida detectada | Referencia a categoría inexistente sin error | `category_service.py` | PARTIAL |
| ATOM-01 | Interrupción tras `add_sale` (antes de `add_item`) | B | Venta parcial persistida | Negocio con producto con stock | Iniciar venta, matar proceso tras insertar cabecera pero antes de ítems | Rollback completo, ninguna venta en BD | Venta sin ítems persistida | `unit_of_work.py`, `sqlite_sale_repo.py` | PARTIAL |
| ATOM-02 | Error después de cada escritura en secuencia de venta | B | Estado inconsistente parcial | Venta con 3 ítems | Forzar fallo tras cada una de las 4 escrituras (cabecera, ítem1, ítem2, total) | Rollback tras cada fallo; BD limpia | Alguna escritura persiste sin las demás | `unit_of_work.py`, `sale_service.py` | PARTIAL |
| ATOM-03 | Cierre abrupto de proceso (kill -9) durante transacción | B | Bloqueo de BD o journal huérfano | Transacción abierta | Lanzar venta con sleep intermedio, kill -9 al proceso | Al reiniciar, BD accesible sin bloqueos; rollback implícito | BD bloqueada o corrupta al reiniciar | `unit_of_work.py`, `db.py` | PARTIAL |
| ATOM-04 | Conexión no liberada tras error en transacción | B | Conexión bloqueada para operaciones posteriores | Negocio activo | Forzar error en venta, intentar nueva venta inmediatamente | Nueva conexión funciona, BD accesible | Conexión bloqueada, timeout en siguiente operación | `unit_of_work.py`, `db.py` | PARTIAL |
| MIG-01 | Migración legacy con SKU duplicados | C | Migración falla o trunca silenciosamente | Copia de BD legacy con 2 productos mismo SKU | Ejecutar migrar_v2 sobre la copia | Error claro o deduplicación documentada; ningún producto perdido sin aviso | SKUs perdidos sin aviso o migración silenciosa exitosa | `migrations.py` | PARTIAL |
| MIG-02 | Migración legacy con SKU NULL | C | Violación NOT NULL en variant.sku | Copia de BD legacy con producto sin SKU | Ejecutar migrar_v2 | Error claro indicando SKU NULL; ningún producto creado para ese registro | Producto creado con SKU vacío o migración falla sin diagnóstico | `migrations.py` | PARTIAL |
| MIG-03 | Migración legacy con stock negativo | C | Stock negativo migrado como saldo válido | Copia de BD legacy con stock < 0 | Ejecutar migrar_v2 | Stock negativo preservado o rechazado con aviso; no silenciado | Stock negativo convertido a 0 sin aviso | `migrations.py`, `product_service.py` | PARTIAL |
| MIG-04 | Migración interrumpida y reejecutada | C | Migración parcial deja estado inconsistente | BD legacy, iniciar migración, interrumpir a mitad | Reejecutar migración sobre BD parcialmente migrada | Migración idempotente o error claro; no duplicación | Tablas duplicadas o esquema inconsistente | `migrations.py`, `schema_migration` | PARTIAL |
| MIG-05 | Modificación de migración ya registrada | C | Checksum detecta alteración | BD con migración V1 aplicada | Modificar código de V1, intentar arrancar aplicación | Error de checksum, aplicación no arranca con migración alterada | Aplicación arranca ignorando checksum | `migrations.py` | PARTIAL |
| MIG-06 | Backup antes de migración | C | Backup no creado o incompleto | BD legacy | Ejecutar migración, verificar archivo .bak | Archivo .bak existe y es copia válida | No hay backup o backup corrupto | `migrations.py` | PARTIAL |
| ISO-01 | Consultar productos de otro negocio por repo | D | Acceso cruzado a nivel de repositorio | Negocio A con producto X, negocio B con producto Y | Repo de negocio A consulta producto con id de negocio B | Debe retornar None o error | Retorna producto del negocio B | `sqlite_product_repo.py` | FAIL (esperado) |
| ISO-02 | Modificar registro de otro negocio por servicio | D | Servicio no filtra business_id | Negocio A y B | Servicio de negocio A intenta actualizar producto de negocio B | Error o no afecta filas | Producto de negocio B modificado | `product_service.py`, `category_service.py` | FAIL (esperado) |
| ISO-03 | Venta con producto de otro negocio | D | Venta relaciona producto ajeno | Negocio A con producto X, negocio B con producto Y | Venta de negocio A referencia SKU de negocio B | Error de FK compuesta o producto no encontrado | Venta creada con producto de negocio B | `sale_service.py`, `sqlite_sale_repo.py` | FAIL (esperado) |
| ISO-04 | Restricciones mediante SQL directo | D | FK compuesta no impide cruce a nivel de BD | Negocio A y B | INSERT directo en sale_item con variant_id de otro business | FK compuesta rechaza la inserción | Inserción aceptada | `sqlite_sale_repo.py`, esquema BD | FAIL (esperado) |
| INT-01 | Múltiples variantes predeterminadas por producto | E | Servicio permite crear 2 variants is_default=True | Producto existente | Crear segunda variante con is_default=True para mismo producto | Solo una variant default por producto | Dos variantes default | `product_service.py`, `sqlite_product_repo.py` | FAIL (esperado) |
| INT-02 | Cantidad negativa en venta | E | Venta acepta cantidad negativa | Producto con stock | Venta con quantity = -5 | Error o rechazo; no aumenta stock | Stock aumenta por cantidad negativa | `sale_service.py` | FAIL (esperado) |
| INT-03 | Precio monetario fuera de rango | E | Valor monetario extremadamente grande o negativo | Negocio activo | Crear producto con precio = 999999999999 o -100 | Error de validación o aceptación documentada | Precio aceptado sin límites | `product_service.py`, `scales.py` | PARTIAL |
| INT-04 | Consistencia ventas/detalles/totales | E | Total de venta no coincide con suma de ítems | Venta con 3 ítems | Verificar sales.total vs SUM(sale_items.quantity * unit_price) | Coinciden exactamente | Diferencia entre total y suma | `sale_service.py`, `sqlite_sale_repo.py` | PARTIAL |
| INT-05 | FK sale_item → producto inexistente | E | Detalle referencia producto borrado | Venta con ítem | Borrar producto referenciado por sale_item | FK RESTRICT impide borrado | Producto borrado, detalle huérfano | `sqlite_sale_repo.py`, `sqlite_product_repo.py` | PARTIAL |
| OPS-01 | BD bloqueada por otro proceso | F | Segunda conexión no puede escribir | BD abierta por proceso A | Proceso B intenta escribir mientras A tiene transacción abierta | Error de bloqueo claro o espera con timeout | Proceso B cuelga indefinidamente | `db.py`, `unit_of_work.py` | PARTIAL |
| OPS-02 | Archivo SQLite dañado (copia) | F | Aplicación no arranca o error claro | Copia de BD con bytes corruptos | Intentar abrir BD dañada | Error claro, no corrupción silenciosa | Aplicación arranca con datos corruptos | `db.py` | PARTIAL |
| OPS-03 | Conexión interrumpida durante escritura | F | Escritura parcial sin rollback | Transacción abierta | Cerrar conexión bruscamente durante WRITE | Rollback implícito al cerrar | Datos parciales persistidos | `unit_of_work.py`, `db.py` | PARTIAL |
| OPS-04 | Disco sin espacio (simulado) | F | Error de escritura controlado | BD con poco espacio (si simulable) | Intentar escribir más allá del límite | Error claro, rollback | Corrupción silenciosa | `migrations.py`, `unit_of_work.py` | BLOCKED |

---

## 3. Reglas de aislamiento entre pruebas

1. Cada prueba usa un archivo de base de datos independiente en directorio temporal.
2. No compartir conexiones entre pruebas concurrentes.
3. Las pruebas de procesos independientes usan archivos `.py` separados ejecutados como subprocessos.
4. Las copias de BD legacy para migraciones se crean desde `baseline/` sin modificar el original.
5. Las pruebas de BD dañada usan copias, nunca el archivo original.
6. Cada prueba limpia sus recursos (archivos temporales, conexiones) al finalizar.

---

## 4. Directorio propuesto para pruebas independientes

```
fase15/
├── conftest.py
├── test_concurrency_adversarial.py      # CONC-01 a CONC-04
├── test_atomicity_adversarial.py        # ATOM-01 a ATOM-04
├── test_migrations_adversarial.py       # MIG-01 a MIG-06
├── test_isolation_adversarial.py        # ISO-01 a ISO-04
├── test_integrity_adversarial.py        # INT-01 a INT-05
├── test_operations_adversarial.py       # OPS-01 a OPS-04
├── scripts/
│   ├── subprocess_sale_race.py          # Proceso independiente para CONC-01
│   ├── subprocess_sku_race.py           # Proceso independiente para CONC-02
│   ├── subprocess_idem_race.py          # Proceso independiente para CONC-03
│   └── kill_process_during_tx.py        # Proceso para ATOM-03
├── fixtures/
│   └── legacy_bad_data.db               # Copia de BD legacy con datos inconsistentes (generada, no modificada de baseline)
└── README.md
```

---

## 5. Criterios de cierre de la fase

La fase 1.5 termina cuando:

1. **Architect** ha entregado PLAN_ADVERSARIAL.md (este documento).
2. **QA Engineer** ha ejecutado las pruebas y entregado RESULTADOS_QA_ADVERSARIAL.md con evidencia reproducible para cada escenario.
3. **Code Reviewer** ha auditado la implementación y entregado AUDITORIA_CODE_REVIEW.md contrastando con resultados de QA.
4. **Orchestrator** ha consolidado INFORME_FINAL_FASE1_5.md con:
   - Cantidad de escenarios diseñados y ejecutados.
   - Conteo de PASS, FAIL, PARTIAL, BLOCKED, NOT TESTED.
   - Hallazgos clasificados por severidad.
   - Evidencias reproducibles.
   - Comparación entre criterios originales y riesgos nuevos.
   - Riesgos residuales.
   - Recomendación sobre si la arquitectura está preparada para avanzar a Fase 2.

**No se requiere que todos los escenarios pasen. Se requiere conocer honestamente qué resiste, qué falla y qué todavía no se ha demostrado.**

Si se encuentran defectos, se documentan sin corregirlos. No se inicia Fase 2 automáticamente.