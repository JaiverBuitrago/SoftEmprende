import threading
import time
from app.core.migrations import migrate_db
from app.core.unit_of_work import UnitOfWork
from app.core.services.business_service import BusinessService
from app.core.services.capability_service import CapabilityService
from app.core.services.product_service import ProductService
from app.core.services.sale_service import SaleService
import tempfile

tmp = tempfile.mkdtemp()
path = f"{tmp}/test.db"
migrate_db(path, backup=False)

uow = UnitOfWork(path)
bid = BusinessService(uow).create_business("Test", "Test").id
CapabilityService(uow, bid).enable("inventory", reason="setup")

# Create product with stock=1
from app.core.services.product_service import ProductService
ps = ProductService(uow, bid)
product = ps.create(name="Test", sku="TEST-1", price_minor=1000, stock=1)
variant = ps.repo.get_default_variant(bid, product.id)
print(f"Created product {product.id}, variant {variant.id}, stock={variant.stock}")

uow.close()

# Now test concurrent access
import threading
from app.core.migrations import migrate_db
from app.core.unit_of_work import UnitOfWork
from app.core.services.business_service import BusinessService
from app.core.services.capability_service import CapabilityService
from app.core.services.product_service import ProductService
from app.core.services.sale_service import SaleService

tmp = tempfile.mkdtemp()
path = f"{tmp}/test.db"
migrate_db(path, backup=False)

results = []
errors = []

def worker(worker_id):
    try:
        uow = UnitOfWork(path)
        bid = BusinessService(uow).create_business(f"Biz{worker_id}", f"B{worker_id}").id
        CapabilityService(uow, bid).enable("inventory", reason="setup")
        ps = ProductService(uow, bid)
        product = ps.create(name="Test", sku=f"SKU-{worker_id}", price_minor=1000, stock=1)
        variant = ps.repo.get_default_variant(bid, product.id)
        
        svc = SaleService(uow, bid)
        result = svc.create_sale([{"sku": f"SKU-{worker_id}", "quantity": 1}])
        results.append((worker_id, result))
        uow.close()
    except Exception as e:
        errors.append((worker_id, str(e)))

threads = []
for i in range(2):
    t = threading.Thread(target=worker, args=(i,))
    threads.append(t)
    t.start()

for t in threads:
    t.join()

print(f"Results: {results}")
print(f"Errors: {errors}")
print(f"Created sales: {len([r for r in results if r[1]['sale'] is not None])}")