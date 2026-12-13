import tempfile
from app.core.migrations import migrate_db
from app.core.unit_of_work import UnitOfWork
from app.core.services.business_service import BusinessService
from app.core.services.capability_service import CapabilityService
from app.core.services.product_service import ProductService
from app.core.services.sale_service import SaleService

tmp = tempfile.mkdtemp()
path = f"{tmp}/test.db"
migrate_db(path, backup=False)

uow = UnitOfWork(path)
bid = BusinessService(uow).create_business("Test Biz", "Test").id
CapabilityService(uow, bid).enable("inventory", reason="setup")

# Create product
product_service = ProductService(uow, bid)
product = product_service.create(name="Coca Cola 1L", sku="COCA-1L", price_minor=350000, stock=100)
print(f"Created product: {product.id}, variant: {product_service.repo.get_default_variant(bid, product.id).id}")

# Create sale
sale_service = SaleService(uow, bid)
result = sale_service.create_sale([{"sku": "COCA-1L", "quantity": 2}])
print(f"Result: {result}")
print(f"Sale: {result.get('sale')}")
print(f"Warnings: {result.get('warnings')}")
print(f"Total: {result.get('total')}")

uow.close()