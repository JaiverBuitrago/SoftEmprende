"""Servicio de negocios (Tarea 1.6). Crea/consulta negocios; la activación de
capacidades vive en CapabilityService."""

from app.core.models import Business


class BusinessService:
    def __init__(self, uow):
        self.uow = uow
        self.repo = uow.business

    def create_business(self, legal_name: str, display_name: str | None = None,
                        base_currency: str = "COP", timezone: str = "UTC") -> Business:
        if not legal_name or not legal_name.strip():
            raise ValueError("legal_name no puede estar vacío")
        business = Business(legal_name=legal_name.strip(),
                            display_name=(display_name or legal_name).strip(),
                            base_currency=base_currency, timezone=timezone)
        with self.uow.transaction():
            return self.repo.add(business)

    def get(self, business_id: int) -> Business:
        business = self.repo.get(business_id)
        if business is None:
            raise ValueError(f"Business {business_id} no existe")
        return business

    def list_businesses(self) -> list[Business]:
        return self.repo.list()

    def set_active(self, business_id: int, active: bool):
        with self.uow.transaction():
            self.repo.set_active(business_id, active)
