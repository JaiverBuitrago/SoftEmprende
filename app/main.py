"""Demostración Fase 1 (equivalente al flujo demo de baseline, sobre el núcleo nuevo).

Ejecutar desde la raíz de fase1:  python -m app.main
"""

from app.core.db import default_db_path
from app.core.migrations import migrate_db
from app.core.scales import from_minor_units, to_minor_units
from app.core.services.business_service import BusinessService
from app.core.services.capability_service import CapabilityService
from app.core.services.category_service import CategoryService
from app.core.services.product_service import ProductService
from app.core.services.sale_service import SaleService
from app.core.unit_of_work import UnitOfWork


def main():
    db_path = default_db_path("test.db")
    print("=== MIGRATE ===")
    runner = migrate_db(db_path, backup=True)
    print("Migraciones aplicadas:", runner.applied())

    with UnitOfWork(db_path) as uow:
        business_service = BusinessService(uow)
        print("\n=== CREATE BUSINESS ===")
        business = business_service.create_business("Tienda Demo S.A.S.", "Tienda Demo")
        print(business)

        caps = CapabilityService(uow, business.id)
        caps.enable("inventory", reason="negocio nuevo con control de stock")
        print("inventory activa:", caps.is_enabled("inventory"))

        category_service = CategoryService(uow, business.id)
        product_service = ProductService(uow, business.id)
        sale_service = SaleService(uow, business.id)

        print("\n=== CREATE CATEGORY ===")
        category = category_service.create("Bebidas")
        print(category)

        print("\n=== CREATE PRODUCT WITH CATEGORY (variante predeterminada) ===")
        product = product_service.create(
            name="Coca Cola 1L", sku="COCA-1L",
            price_minor=to_minor_units(3500), stock=1, category_id=category.id,
            record_initial_stock=True,
        )
        print(product, "->", product_service.get_variant("COCA-1L"))

        items = [{"sku": "COCA-1L", "quantity": 1}]

        print("\n=== PREVIEW SALE ===")
        print(sale_service.preview_sale(items))

        print("\n=== SALE WITH STOCK (OK) ===")
        r = sale_service.create_sale(items, idempotency_key="venta-1")
        print({"sale_id": r["sale"].id, "total": from_minor_units(r["total"]),
               "warnings": r["warnings"]})

        print("\n=== SALE WITHOUT STOCK (FAIL, contrato estable) ===")
        r = sale_service.create_sale(items)
        print({"sale": r["sale"], "warnings": r["warnings"], "total": r["total"]})

        print("\n=== FORCE SALE WITHOUT STOCK (política explícita) ===")
        r = sale_service.create_sale(items, force=True, idempotency_key="venta-2")
        print({"sale_id": r["sale"].id, "stock": product_service.get_variant("COCA-1L").stock,
               "warnings": r["warnings"]})

        print("\n=== IDEMPOTENT RETRY (misma clave no duplica) ===")
        r2 = sale_service.create_sale(items, force=True, idempotency_key="venta-2")
        print("misma venta:", r2["sale"].id == r["sale"].id)

        print("\n=== DELETE CATEGORY (PRODUCT SHOULD KEEP WORKING) ===")
        category_service.delete_category(category.id)
        print(product_service.get("COCA-1L"))

        print("\n=== BUSINESS ISOLATION ===")
        business_b = business_service.create_business("Otra Tienda S.A.S.", "Tienda B")
        ps_b = ProductService(uow, business_b.id)
        ps_b.create(name="Coca Cola 1L", sku="COCA-1L",  # mismo SKU, otro negocio: permitido
                    price_minor=to_minor_units(3000), stock=5)
        print("Productos negocio A:", [(p.name, product_service.get_variant('COCA-1L').id)
                                       for p in product_service.get_all()])
        print("Variante de B:", ps_b.get_variant("COCA-1L").id,
              "(distinta de la de A:", product_service.get_variant("COCA-1L").id, ")")


if __name__ == "__main__":
    main()
