"""Servicio de capacidades por negocio (Tarea 1.6 + requisito B).

- enable/disable hacen UPSERT: desactivar (enabled=0) NO borra la fila ni ningún
  dato; reactivar recupera el registro previo (changed_at/change_reason se
  actualizan, la configuración no se pierde).
- Operaciones restringidas mientras 'inventory' está desactivada:
    * las ventas NO validan stock ni lo descuentan (siguen funcionando);
    * no se registran movimientos de stock;
    * se permite leer saldos y productos (nada se elimina).
- Sin capacidad registrada por defecto => desactivada (seguro por defecto).
"""

import json

from app.core.models import BusinessCapability, CapabilityDefinition

INVENTORY = "inventory"

# Operaciones que quedan restringidas cuando una capacidad está desactivada.
RESTRICTED_OPERATIONS = {
    INVENTORY: [
        "validar stock en ventas",
        "descontar stock en ventas",
        "registrar movimientos de inventario",
    ],
}


class CapabilityService:
    def __init__(self, uow, business_id: int):
        self.uow = uow
        self.business_id = business_id
        self.repo = uow.capability

    def _definition(self, capability_id: str) -> CapabilityDefinition:
        definition = self.repo.get_definition(capability_id)
        if definition is None:
            raise ValueError(f"Capacidad '{capability_id}' no está definida")
        return definition

    def _check_dependencies(self, definition: CapabilityDefinition):
        for dep in json.loads(definition.dependencies or "[]"):
            if not self.is_enabled(dep):
                raise ValueError(
                    f"La capacidad '{definition.capability_id}' requiere '{dep}' activa")

    def enable(self, capability_id: str = INVENTORY, reason: str = "") -> BusinessCapability:
        definition = self._definition(capability_id)
        self._check_dependencies(definition)
        with self.uow.transaction():
            self.repo.set_enabled(self.business_id, capability_id, True, reason or "activación manual")
        return self.repo.get(self.business_id, capability_id)

    def disable(self, capability_id: str = INVENTORY, reason: str = "") -> BusinessCapability:
        """Desactivación REVERSIBLE: no borra datos ni historial."""
        self._definition(capability_id)
        with self.uow.transaction():
            self.repo.set_enabled(self.business_id, capability_id, False,
                                  reason or "desactivación manual")
        return self.repo.get(self.business_id, capability_id)

    def is_enabled(self, capability_id: str = INVENTORY) -> bool:
        return self.repo.is_enabled(self.business_id, capability_id)

    def list_capabilities(self) -> list[BusinessCapability]:
        return self.repo.list_for_business(self.business_id)

    def list_definitions(self) -> list[CapabilityDefinition]:
        return self.repo.list_definitions()

    def default_values(self, capability_id: str = INVENTORY) -> dict:
        return json.loads(self._definition(capability_id).default_values or "{}")
