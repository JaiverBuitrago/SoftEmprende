"""Repositorio de productos y variantes (comparte conexión del UnitOfWork).

Aislamiento (requisito A): TODAS las consultas filtran por business_id y las
FKs compuestas (business_id, ...) impiden referencias cruzadas a nivel de BD.
"""

from app.core.models import Product, ProductVariant


class SQLiteProductRepository:
    def __init__(self, conn):
        self.conn = conn

    # ------------------------------ PRODUCT ------------------------------
    def add_product(self, product: Product) -> Product:
        cur = self.conn.execute(
            "INSERT INTO product (business_id, name, kind, category_id, inventory_policy, stock_uom_id, is_active)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (product.business_id, product.name, product.kind, product.category_id,
             product.inventory_policy, product.stock_uom_id, int(product.is_active)),
        )
        product.id = cur.lastrowid
        return product

    def _product_from_row(self, row) -> Product:
        return Product(id=row["id"], business_id=row["business_id"], name=row["name"],
                       kind=row["kind"], category_id=row["category_id"],
                       inventory_policy=row["inventory_policy"],
                       stock_uom_id=row["stock_uom_id"], is_active=bool(row["is_active"]))

    def get_product(self, business_id: int, product_id: int) -> Product | None:
        row = self.conn.execute(
            "SELECT * FROM product WHERE business_id = ? AND id = ?", (business_id, product_id)).fetchone()
        return self._product_from_row(row) if row else None

    def list_products(self, business_id: int, active_only: bool = True) -> list[Product]:
        sql = "SELECT * FROM product WHERE business_id = ?"
        if active_only:
            sql += " AND is_active = 1"
        rows = self.conn.execute(sql + " ORDER BY name", (business_id,)).fetchall()
        return [self._product_from_row(r) for r in rows]

    def list_by_category(self, business_id: int, category_id: int) -> list[Product]:
        rows = self.conn.execute(
            "SELECT * FROM product WHERE business_id = ? AND category_id = ? ORDER BY name",
            (business_id, category_id)).fetchall()
        return [self._product_from_row(r) for r in rows]

    def update_product(self, product: Product) -> Product:
        self.conn.execute(
            "UPDATE product SET name = ?, kind = ?, category_id = ?, inventory_policy = ?,"
            " stock_uom_id = ?, is_active = ? WHERE business_id = ? AND id = ?",
            (product.name, product.kind, product.category_id, product.inventory_policy,
             product.stock_uom_id, int(product.is_active), product.business_id, product.id),
        )
        return product

    def update_product_category(self, business_id: int, product_id: int, category_id: int | None):
        self.conn.execute(
            "UPDATE product SET category_id = ? WHERE business_id = ? AND id = ?",
            (category_id, business_id, product_id),
        )

    def set_product_active(self, business_id: int, product_id: int, active: bool):
        """Borrado lógico: conserva historial (is_active=0)."""
        self.conn.execute(
            "UPDATE product SET is_active = ? WHERE business_id = ? AND id = ?",
            (int(active), business_id, product_id),
        )

    # ------------------------------ VARIANT ------------------------------
    def add_variant(self, variant: ProductVariant) -> ProductVariant:
        cur = self.conn.execute(
            "INSERT INTO product_variant (business_id, product_id, sku, default_price, stock, is_default, is_active)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (variant.business_id, variant.product_id, variant.sku, variant.default_price,
             variant.stock, int(variant.is_default), int(variant.is_active)),
        )
        variant.id = cur.lastrowid
        return variant

    def _variant_from_row(self, row) -> ProductVariant:
        return ProductVariant(id=row["id"], business_id=row["business_id"],
                              product_id=row["product_id"], sku=row["sku"],
                              default_price=row["default_price"], stock=row["stock"],
                              is_default=bool(row["is_default"]), is_active=bool(row["is_active"]))

    def get_variant(self, business_id: int, variant_id: int) -> ProductVariant | None:
        row = self.conn.execute(
            "SELECT * FROM product_variant WHERE business_id = ? AND id = ?",
            (business_id, variant_id)).fetchone()
        return self._variant_from_row(row) if row else None

    def get_variant_by_sku(self, business_id: int, sku: str) -> ProductVariant | None:
        row = self.conn.execute(
            "SELECT * FROM product_variant WHERE business_id = ? AND sku = ? AND is_active = 1",
            (business_id, sku)).fetchone()
        return self._variant_from_row(row) if row else None

    def get_default_variant(self, business_id: int, product_id: int) -> ProductVariant | None:
        row = self.conn.execute(
            "SELECT * FROM product_variant WHERE business_id = ? AND product_id = ? AND is_default = 1",
            (business_id, product_id)).fetchone()
        return self._variant_from_row(row) if row else None

    def list_variants(self, business_id: int, product_id: int) -> list[ProductVariant]:
        rows = self.conn.execute(
            "SELECT * FROM product_variant WHERE business_id = ? AND product_id = ? ORDER BY id",
            (business_id, product_id)).fetchall()
        return [self._variant_from_row(r) for r in rows]

    def update_variant(self, variant: ProductVariant) -> ProductVariant:
        self.conn.execute(
            "UPDATE product_variant SET sku = ?, default_price = ?, stock = ?, is_default = ?, is_active = ?"
            " WHERE business_id = ? AND id = ?",
            (variant.sku, variant.default_price, variant.stock, int(variant.is_default),
             int(variant.is_active), variant.business_id, variant.id),
        )
        return variant

    def set_stock(self, business_id: int, variant_id: int, stock: int):
        self.conn.execute(
            "UPDATE product_variant SET stock = ? WHERE business_id = ? AND id = ?",
            (stock, business_id, variant_id),
        )

    def decrement_stock(self, business_id: int, variant_id: int, quantity: int) -> int:
        """Descuenta stock. Devuelve filas afectadas (1 si se aplicó)."""
        cur = self.conn.execute(
            "UPDATE product_variant SET stock = stock - ? WHERE business_id = ? AND id = ?",
            (quantity, business_id, variant_id),
        )
        return cur.rowcount

    def decrement_stock_if_available(self, business_id: int, variant_id: int, quantity: int) -> bool:
        """Descuento condicional atómico: sólo si alcanza el stock (anti-sobreventa)."""
        cur = self.conn.execute(
            "UPDATE product_variant SET stock = stock - ?"
            " WHERE business_id = ? AND id = ? AND stock >= ?",
            (quantity, business_id, variant_id, quantity),
        )
        return cur.rowcount == 1

    def set_variant_active(self, business_id: int, variant_id: int, active: bool):
        """Borrado lógico de variante: is_active=0/1 conserva historial."""
        self.conn.execute(
            "UPDATE product_variant SET is_active = ? WHERE business_id = ? AND id = ?",
            (int(active), business_id, variant_id),
        )
