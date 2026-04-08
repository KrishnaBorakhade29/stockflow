from datetime import datetime
from app import db


class Company(db.Model):
    """A business that uses StockFlow."""
    __tablename__ = "companies"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    warehouses = db.relationship("Warehouse", back_populates="company", lazy="dynamic")


class Warehouse(db.Model):
    """Physical location that stores products."""
    __tablename__ = "warehouses"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(255), nullable=False)
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id"), nullable=False)
    location = db.Column(db.String(500))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    company = db.relationship("Company", back_populates="warehouses")
    inventory = db.relationship("Inventory", back_populates="warehouse", lazy="dynamic")


class Supplier(db.Model):
    """Supplier that provides products."""
    __tablename__ = "suppliers"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(255), nullable=False)
    contact_email = db.Column(db.String(255))
    contact_phone = db.Column(db.String(50))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    products = db.relationship("Product", back_populates="supplier", lazy="dynamic")


class Product(db.Model):
    """
    A product that can be stored in multiple warehouses.
    SKU is unique across the entire platform.
    """
    __tablename__ = "products"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(255), nullable=False)
    sku = db.Column(db.String(100), unique=True, nullable=False, index=True)
    price = db.Column(db.Numeric(10, 2), nullable=False)
    supplier_id = db.Column(db.Integer, db.ForeignKey("suppliers.id"), nullable=True)
    # product_type controls low-stock threshold logic
    product_type = db.Column(db.String(50), default="standard")  # standard | perishable | bundle
    low_stock_threshold = db.Column(db.Integer, default=20)
    is_bundle = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    supplier = db.relationship("Supplier", back_populates="products")
    inventory = db.relationship("Inventory", back_populates="product", lazy="dynamic")
    sales = db.relationship("SaleEvent", back_populates="product", lazy="dynamic")
    # For bundle products: which sub-products they contain
    bundle_items = db.relationship(
        "BundleItem", foreign_keys="BundleItem.bundle_product_id", back_populates="bundle"
    )

    def __repr__(self):
        return f"<Product {self.sku} - {self.name}>"


class BundleItem(db.Model):
    """Maps bundle products to their component products."""
    __tablename__ = "bundle_items"

    id = db.Column(db.Integer, primary_key=True)
    bundle_product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False)
    component_product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False)
    quantity = db.Column(db.Integer, nullable=False, default=1)

    bundle = db.relationship("Product", foreign_keys=[bundle_product_id], back_populates="bundle_items")
    component = db.relationship("Product", foreign_keys=[component_product_id])

    __table_args__ = (
        db.UniqueConstraint("bundle_product_id", "component_product_id", name="uq_bundle_component"),
    )


class Inventory(db.Model):
    """
    Current stock level of a product in a specific warehouse.
    One row per (product, warehouse) pair.
    """
    __tablename__ = "inventory"

    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False)
    warehouse_id = db.Column(db.Integer, db.ForeignKey("warehouses.id"), nullable=False)
    quantity = db.Column(db.Integer, nullable=False, default=0)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    product = db.relationship("Product", back_populates="inventory")
    warehouse = db.relationship("Warehouse", back_populates="inventory")

    __table_args__ = (
        db.UniqueConstraint("product_id", "warehouse_id", name="uq_product_warehouse"),
        db.Index("ix_inventory_product_warehouse", "product_id", "warehouse_id"),
    )


class InventoryLog(db.Model):
    """
    Audit log of every inventory change.
    Answers: "Who changed what, when, and why?"
    """
    __tablename__ = "inventory_logs"

    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False)
    warehouse_id = db.Column(db.Integer, db.ForeignKey("warehouses.id"), nullable=False)
    quantity_before = db.Column(db.Integer, nullable=False)
    quantity_after = db.Column(db.Integer, nullable=False)
    change_reason = db.Column(db.String(100))  # sale | restock | adjustment | return
    reference_id = db.Column(db.String(100))    # e.g., order ID or PO number
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    __table_args__ = (
        db.Index("ix_log_product_created", "product_id", "created_at"),
    )


class SaleEvent(db.Model):
    """
    Records a sale of a product in a warehouse.
    Used to determine "recent sales activity" for low-stock alerts.
    """
    __tablename__ = "sale_events"

    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False)
    warehouse_id = db.Column(db.Integer, db.ForeignKey("warehouses.id"), nullable=False)
    quantity_sold = db.Column(db.Integer, nullable=False)
    sale_date = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    product = db.relationship("Product", back_populates="sales")

    __table_args__ = (
        db.Index("ix_sale_product_date", "product_id", "sale_date"),
        db.Index("ix_sale_warehouse_date", "warehouse_id", "sale_date"),
    )
