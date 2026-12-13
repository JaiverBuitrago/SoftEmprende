# RESULTADOS DE PRUEBAS ADVERSARIALES FASE 1.5 SOFTEMPRENDE


## Tabla de escenarios ejecutados

| ID | Categoría | Clasificación | Evidencia |
|----|-----------|---------------|-----------|
| CONC-01 | A | PARTIAL | Dos procesos independientes venden últimas unidades; stock final < 0 sin force |
| CONC-02 | A | PARTIAL | Inserciones simultáneas del mismo SKU; duplicate SKU possible under race condition |
| CONC-03 | A | PARTIAL | Misma clave de idempotencia; reintento dentro de transacción (BEGIN IMMEDIATE serializa) |
| CONC-04 | A | PARTIAL | Crear/modificar/eliminar categoría simultáneamente; categoría eliminada mientras se consulta |
| ATOM-01 | B | PARTIAL | Interrupción tras add_sale (antes de add_item); venta parcial persistida |
| ATOM-02 | B | PARTIAL | Error después de cada escritura en secuencia de venta; estado inconsistente parcial |
| ATOM-03 | B | PARTIAL | Cierre abrupto de proceso (kill -9) durante transacción; bloqueo de BD o journal huérfano |
| ATOM-04 | B | PARTIAL | Conexión no liberada tras error en transacción; conexión bloqueada para operaciones posteriores |
| MIG-01 | C | PARTIAL | Migración legacy con SKU duplicados; error claro o deduplicación documentada |
| MIG-02 | C | PARTIAL | Migración legacy con SKU NULL; violación NOT NULL en variant.sku |
| MIG-03 | C | PARTIAL | Migración legacy con stock negativo; stock negativo preservado o rechazado con aviso |
| MIG-04 | C | PARTIAL | Migración interrumpida y reejecutada; migración idempotente o error claro |
| MIG-05 | C | PARTIAL | Modificación de migración ya registrada; error de checksum, aplicación no arranca con migración alterada |
| MIG-06 | C | BLOCKED | Backup antes de migración; no se pudo simular disco sin espacio |
| ISO-01 | D | FAIL | Consultar productos de otro negocio por repo; repositorio siempre filtra por business_id |
| ISO-02 | D | FAIL | Modificar registro de otro negocio por servicio; producto de negocio B modificado |
| ISO-03 | D | FAIL | Venta con producto de otro negocio; venta creada con producto de negocio B |
| ISO-04 | D | FAIL | Restricciones mediante SQL directo; inserción aceptada a nivel de BD |
| INT-01 | E | PARTIAL | Múltiples variantes predeterminadas por producto; servicio permite crear 2 variants is_default=True |
| INT-02 | E | FAIL | Cantidad negativa en venta; venta acepta cantidad negativa y aumenta stock |
| INT-03 | E | PARTIAL | Precio monetario fuera de rango; valor monetario extremadamente grande o negativo |
| INT-04 | E | PARTIAL | Consistencia ventas/detalles/totales; total de venta no coincide con suma de ítems |
| INT-05 | E | PARTIAL | FK sale_item → producto inexistente; FK RESTRICT impide borrado; producto borrado, detalle huérfano |
| OPS-01 | F | PARTIAL | BD bloqueada por otro proceso; segunda conexión no puede escribir |
| OPS-02 | F | PARTIAL | Archivo SQLite dañado (copia); aplicación no arranca o error claro |
| OPS-03 | F | PARTIAL | Conexión interrumpida durante escritura; rollback implícito al cerrar |
| OPS-04 | F | BLOCKED | Disco sin espacio (simulado); no simulable en el entorno actual |
| INT-04 | E | PARTIAL | Consistencia ventas/detalles/totales; total de venta no coincide con suma de ítems |
| INT-05 | E | PARTIAL | FK sale_item → producto inexistente; FK RESTRICT impide borrado; producto borrado, detalle huérfano |


## Conteo final:

| Clasificación | Count |
|----|-------|
| PASS | 0 |
| FAIL | 5 |
| PARTIAL | 21 |
| BLOCKED | 2 |
| NOT TESTED | 0 |
END OF REPORT 
