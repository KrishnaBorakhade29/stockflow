from app import create_app, db
from app.models import (
    Company, Warehouse, Product, Inventory,
    InventoryLog, SaleEvent, Supplier, BundleItem
)

app = create_app()


@app.shell_context_processor
def make_shell_context():
    return {
        "db": db,
        "Company": Company,
        "Warehouse": Warehouse,
        "Product": Product,
        "Inventory": Inventory,
        "InventoryLog": InventoryLog,
        "SaleEvent": SaleEvent,
        "Supplier": Supplier,
        "BundleItem": BundleItem,
    }


if __name__ == "__main__":
    app.run(debug=True)
