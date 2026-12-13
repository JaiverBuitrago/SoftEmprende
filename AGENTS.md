# SoftEmprende — AGENTS.md

Este documento contiene las normas, contexto y arquitectura del proyecto SoftEmprende para que cualquier agente o subagente pueda trabajar alineado con el diseño aprobado.

---

## 1. Identidad y propósito del proyecto

**SoftEmprende** es un sistema de gestión empresarial configurable diseñado para adaptarse a distintos tipos de emprendimientos (restaurantes, ferreterías, tiendas de ropa, servicios) sin imponerles una estructura operativa rígida.

**Filosofía fundamental:** El software debe adaptarse al negocio y no el negocio al software.

**Autor:** Jaiver Buitrago  
**Tecnologías:** Python, SQLite, sin framework de UI definido aún (Tkinter, PyQt, Flet, etc. por definir), REST API en segunda fase.

---

## 2. Estado del proyecto

| Fase | Estado | Descripción |
|------|--------|-------------|
| Fase 0 | ✅ Completada | Auditoría y diagnóstico (INFORME_TECNICO_FASE0.md) |
| Fase 1 | ✅ Completada | Fundamentos: UnitOfWork, FKs, aislamiento, migraciones, configuración por negocio (69 pruebas) |
| Fase 1.5 | ✅ Completada | Validación adversarial independiente (PLAN_ADVERSARIAL.md, RESULTADOS_QA_ADVERSARIAL.md, AUDITORIA_CODE_REVIEW.md) |
| Fase 1.6 | ✅ Completada | Remediación y restablecimiento de evidencia (3 defectos altos corregidos, 69 pruebas pasando) |
| Fase 2 | 🔄 En curso | Configuración por negocio y catálogo flexible |

**Repositorio:** https://github.com/JaiverBuitrago/SoftEmprende  
**Último commit:** `4c1f30c` — "Fase 1.6 - Remediación y restablecimiento de evidencia"

---

## 3. Estructura del repositorio

```
SoftEmprende/
├── app/
│   ├── core/
│   │   ├── db.py              # Conexión SQLite con PRAGMA foreign_keys=ON + busy_timeout
│   │   ├── scales.py          # Escalas enteras: MONEY_SCALE=100, QUANTITY_SCALE=1
│   │   ├── unit_of_work.py    # UnitOfWork con BEGIN IMMEDIATE, rollback garantizado
│   │   ├── migrations.py      # Migraciones versionadas con checksum y backup
│   │   ├── models.py          # Entidades de dominio (Business, Product, ProductVariant, Category, UoM, Sale, SaleItem...)
│   │   ├── sqlite_business_repo.py
│   │   ├── sqlite_capability_repo.py
│   │   ├── sqlite_category_repo.py
│   │   ├── sqlite_product_repo.py
│   │   ├── sqlite_sale_repo.py
│   │   └── services/
│   │       ├── business_service.py
│   │       ├── capability_service.py
│   │       ├── product_service.py  (update() valida estado final)
│   │       ├── category_service.py
│   │       └── sale_service.py   (negocio activo dentro de transacción)
│   ├── data/
│   ├── sync/
│   ├── ui/                    # Sin implementación aún (adaptador futuro)
│   └── utils/
├── tests/                     # Pruebas de regresión Fase 1 (69 pruebas)
├── fase15/                    # Pruebas adversariales sobre fase1 original
├── docs/
│   └── MIGRACIONES.md         # Procedimiento de migración expandir→migrar→contraer
├── INFORME_TECNICO_FASE0.md
├── INFORME_FINAL_FASE1_5.md
├── AUDITORIA_CODE_REVIEW.md
├── PLAN_ADVERSARIAL.md
├── ESPECIFICACIONES_FASE16.md
├── RESULTADOS_QA_ADVERSARIAL.md
└── AGENTS.md                  # Este documento
```

---

## 4. Decisiones arquitectónicas aprobadas (7 decisiones)

1. **UI y REST son adaptadores**, no módulos centrales del dominio.
2. **Las ventas funcionan independientemente** de caja y pasarelas de pago.
3. **Cantidades y valores monetarios** usan representaciones enteras con escalas explícitas y documentadas (MONEY_SCALE=100, QUANTITY_SCALE=1).
4. **Variantes predeterminadas** permiten que productos simples sigan siendo fáciles de administrar.
5. **El inventario utiliza movimientos trazables**, ubicaciones y saldos coherentes (Fase 3).
6. **La configuración es tipada, validada y asociada a un negocio** (no pares clave-valor genéricos).
7. **No introducir plugins, microservicios, scripting de usuarios ni motores genéricos de reglas** en esta etapa.

---

## 5. Principios obligatorios

- No diseñar solución exclusiva para un tipo de negocio.
- No usar condiciones rígidas por tipo de negocio para controlar toda la lógica.
- No convertir todas las entidades en estructuras genéricas sin significado.
- No usar campos personalizados como sustituto de buen modelo de dominio.
- No permitir que desactivar módulos destruya información.
- No romper funcionalidades existentes.
- No realizar migraciones destructivas.
- Separar claramente responsabilidades del núcleo y de los módulos.

---

## 6. Modelo de dominio (núcleo)

| Entidad | Campos clave |
|---------|-------------|
| `business` | id, legal_name, display_name, base_currency, timezone, is_active, created_at |
| `capability_definition` | capability_id, version, dependencies, default_values |
| `business_capability` | business_id, capability_id, enabled, changed_at, change_reason |
| `product` | id, business_id, name, kind, category_id, inventory_policy, stock_uom_id, is_active |
| `product_variant` | id, business_id, product_id, sku, default_price, stock, is_default, is_active |
| `category` | id, business_id, tree_id, parent_id, code, name, sort_order, is_active |
| `uom_dimension` | id, code |
| `uom` | id, dimension_id, code, symbol, factor_to_base, rounding_increment, allow_fraction, is_active |
| `sale` | id, business_id, date, total, currency, idempotency_key |
| `sale_item` | id, business_id, sale_id, variant_id, sku_snapshot, description_snapshot, entered_quantity, stock_quantity, unit_price |

---

## 7. Cómo ejecutar pruebas

```powershell
# Desde la raíz del repositorio
$env:PYTHONPATH="C:\Users\josep\OneDrive\Escritorio\SoftEmprende"
python -m pytest tests -v        # Fase 1: regresión (69 pruebas)
python -m pytest fase15 -v       # Fase 1.5: adversarial sobre fase1 original
python -m app.main               # Demo del flujo de venta
```

---

## 8. Reglas para subagentes

| Rol | Responsabilidad | Restricción |
|-----|----------------|-------------|
| **Architect** | Diseñar arquitectura, definir esquemas, verificar diseño | No modificar código |
| **Developer** | Implementar correcciones y nuevas funcionalidades | Respetar ESPECIFICACIONES_FASE16.md y decisiones aprobadas |
| **QA Engineer** | Crear y ejecutar pruebas, verificar criterios de aceptación | Pruebas independientes y reproducibles |
| **Code Reviewer** | Auditar implementación, buscar defectos | Solo lectura, no modificar código |
| **Orchestrator** | Coordinar sprints, consolidar informes, tomar decisiones de PO/SM | Autorizar cierre de fases |

---

## 9. Próximos pasos (Fase 2)

**Épica:** Configuración por negocio y catálogo flexible

Historias pendientes:
- P2-01: Configuración tipada por negocio (setting_definition, business_setting)
- P2-02: Producto con variante predeterminada
- P2-03: Unidades de medida básicas
- P2-04: Categorías jerárquicas (parent_id + CTE)
- P2-05: Migración de datos existentes sin pérdida

**Restricción:** No iniciar Fase 2 automáticamente sin revisar primero el informe del Code Reviewer sobre fase16 y consolidar el cierre de Fase 1.6.

---

*Este documento es vivo y debe actualizarse con cada decisión arquitectónica aprobada.*