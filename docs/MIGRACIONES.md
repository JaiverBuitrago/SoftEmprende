# Migraciones seguras (Requisito C — Fase 1)

Implementación en `app/core/migrations.py`.

## Reglas aplicadas

1. **Versionadas**: cada migración tiene `version` entero creciente y queda
   registrada en `schema_migration(version, applied_at, checksum, execution_time_ms)`.
2. **Checksum**: SHA-256 del contenido de la migración; al arrancar se verifica
   que las ya aplicadas conserven su checksum (detección de alteraciones;
   `test_checksum_tampering_detected`).
3. **Una transacción por migración**: `BEGIN IMMEDIATE … COMMIT`. Si falla,
   rollback completo: no queda registrada ni dato parcial
   (`test_failing_migration_rolls_back_completely`).
4. **No destructivas**: la migración V2 copia datos del esquema legacy
   (`products`, `categories`, `sales`, `sale_items`) al esquema nuevo y
   **conserva las tablas legacy**. Nunca se hace DROP ni DELETE de datos.
5. **Integridad referencial verificada** al finalizar: `PRAGMA foreign_key_check`
   debe estar vacío y `PRAGMA integrity_check` debe ser `ok`.
6. **Sin pérdida de datos**: probado desde una base de datos existente con el
   esquema exacto de `baseline` (`test_migrate_existing_legacy_db_without_data_loss`):
   mismos productos/categorías/ventas/ítems, precios `REAL` → enteros en
   unidades mínimas (`× MONEY_SCALE`), stock conservado en la variante
   predeterminada, snapshots de SKU/descripción en cada línea.
7. **Idempotentes**: re-ejecutar no duplica datos (`test_migration_is_idempotent`).

## Migraciones actuales

| Versión | Nombre | Contenido |
|---|---|---|
| 1 | `create_core_schema_fase1` | Esquema núcleo (business, capacidades, UoM, category, product, product_variant, sale, sale_item) + índices + semillas (`uom 'unit'`, definición `inventory`) |
| 2 | `migrate_legacy_baseline_data` | Copia de datos desde tablas legacy si existen; crea negocio predeterminado; habilita `inventory` para él; omite y cuenta líneas huérfanas legacy |

## Uso

```python
from app.core.migrations import migrate_db
migrate_db("ruta/a/softemprende.db", backup=True)   # crea o migra; verifica integridad
```

## Recuperación ante fallos

- Antes de tocar un archivo existente, `migrate_db(..., backup=True)` copia la
  base a `<db>.bak-<aaaaMMddHHmmss>` (UTC).
- Si una migración falla: su transacción se revierte, `schema_migration` no la
  registra y el proceso lanza la excepción. La base queda exactamente como
  estaba antes de esa migración (las anteriores válidas permanecen).
- Para recuperar todo: restaurar el archivo `.bak-*` sobre la base
  (`Copy-Item legacy.db.bak-… legacy.db -Force`) y reintentar.
- Las migraciones nunca eliminan datos: en el peor caso, restaurar el backup.

## Patrón para futuras migraciones (Fase 2+)

Expandir → migrar datos → convivir → conmutar → contraer (solo retirar código
de compatibilidad, nunca datos). Añadir una migración = appendar un `Migration`
a `MIGRATIONS` con `version` siguiente; nunca editar una ya aplicada (el
checksum lo impediría).
