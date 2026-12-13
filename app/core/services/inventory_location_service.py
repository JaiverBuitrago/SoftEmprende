"""Servicio de ubicaciones de inventario (Fase 3, Sprint 1: P3-01).

Gestiona ubicaciones de inventario por negocio (almacenes, tiendas, bodegas, etc.).
"""

from app.core.models import InventoryLocation


class InventoryLocationService:
    def __init__(self, uow, business_id: int):
        self.uow = uow
        self.business_id = business_id
        self.repo = uow.inventory_location

    def create(self, name: str, code: str | None = None, address: str | None = None) -> InventoryLocation:
        """Crea una nueva ubicación de inventario."""
        name = name.strip()
        if not name:
            raise ValueError("El nombre de la ubicación no puede estar vacío")

        if code is not None:
            code = code.strip().upper()
            if self.repo.get_by_code(self.business_id, code):
                raise ValueError(f"Ya existe una ubicación con código '{code}'")

        if self.repo.get_by_name(self.business_id, name):
            raise ValueError(f"Ya existe una ubicación con nombre '{name}'")

        with self.uow.transaction():
            location = self.repo.add(InventoryLocation(
                business_id=self.business_id,
                name=name,
                code=code,
                address=address,
            ))
        return location

    def get(self, location_id: int) -> InventoryLocation:
        """Obtiene una ubicación por ID."""
        location = self.repo.get_by_id(self.business_id, location_id)
        if not location:
            raise ValueError("Ubicación no encontrada")
        return location

    def get_by_code(self, code: str) -> InventoryLocation:
        location = self.repo.get_by_code(self.business_id, code)
        if not location:
            raise ValueError(f"Ubicación con código '{code}' no encontrada")
        return location

    def get_default(self) -> InventoryLocation | None:
        """Obtiene la ubicación por defecto (código 'PRINCIPAL')."""
        return self.repo.get_default_location(self.business_id)

    def list_locations(self, active_only: bool = True) -> list[InventoryLocation]:
        """Lista todas las ubicaciones del negocio."""
        return self.repo.list(self.business_id, active_only=active_only)

    def update(self, location_id: int, name: str | None = None,
               code: str | None = None, address: str | None = None) -> InventoryLocation:
        """Actualiza una ubicación existente."""
        with self.uow.transaction():
            location = self.repo.get_by_id(self.business_id, location_id)
            if not location:
                raise ValueError("Ubicación no encontrada")

            if name is not None:
                name = name.strip()
                if not name:
                    raise ValueError("El nombre no puede estar vacío")
                existing = self.repo.get_by_name(self.business_id, name)
                if existing and existing.id != location_id:
                    raise ValueError(f"Ya existe otra ubicación con nombre '{name}'")
                location.name = name

            if code is not None:
                code = code.strip().upper()
                if not code:
                    raise ValueError("El código no puede estar vacío")
                existing = self.repo.get_by_code(self.business_id, code)
                if existing and existing.id != location_id:
                    raise ValueError(f"Ya existe otra ubicación con código '{code}'")
                location.code = code

            if address is not None:
                location.address = address.strip() if address else None

            self.repo.update(location)
        return location

    def deactivate(self, location_id: int):
        """Desactiva una ubicación (borrado lógico reversible)."""
        with self.uow.transaction():
            location = self.repo.get_by_id(self.business_id, location_id)
            if not location:
                raise ValueError("Ubicación no encontrada")
            if not location.is_active:
                raise ValueError("La ubicación ya está inactiva")
            self.repo.set_active(self.business_id, location_id, False)

    def activate(self, location_id: int):
        """Reactiva una ubicación desactivada."""
        with self.uow.transaction():
            location = self.repo.get_by_id(self.business_id, location_id)
            if not location:
                raise ValueError("Ubicación no encontrada")
            if location.is_active:
                raise ValueError("La ubicación ya está activa")
            self.repo.set_active(self.business_id, location_id, True)

    def _ensure_default_location(self) -> InventoryLocation:
        """Crea la ubicación por defecto si no existe."""
        location = self.repo.get_default_location(self.business_id)
        if location:
            return location
        # Crear ubicación por defecto
        with self.uow.transaction():
            # Verificar nuevamente dentro de la transacción (race condition)
            location = self.repo.get_default_location(self.business_id)
            if location:
                return location
            location = self.repo.add(InventoryLocation(
                business_id=self.business_id,
                name="Principal",
                code="PRINCIPAL",
                address="Ubicación principal por defecto",
            ))
        return location

    def get_default(self) -> InventoryLocation:
        """Obtiene la ubicación por defecto, creándola si no existe."""
        return self._ensure_default_location()

    def get_default_location_or_raise(self) -> InventoryLocation:
        """Obtiene la ubicación por defecto (siempre existe tras lazy init)."""
        return self._ensure_default_location()