"""
StockFlow API Routes
====================

Part 1 - Fixed create_product endpoint
Part 3 - Low-stock alerts endpoint
"""

from datetime import datetime, timedelta
from flask import Blueprint, request, jsonify
from sqlalchemy.exc import IntegrityError
from app import db
from app.models import (
    Company, Warehouse, Product, Inventory, InventoryLog,
    SaleEvent, Supplier
)

bp = Blueprint("api", __name__, url_prefix="/api")


# ---------------------------------------------------------------------------
# PART 1 — FIXED create_product endpoint
# ---------------------------------------------------------------------------

@bp.route("/products", methods=["POST"])
def create_product():
    """
    Create a new product and an initial inventory record.

    ISSUES FOUND IN ORIGINAL CODE — and how they are fixed here:

    1. NO INPUT VALIDATION
       Original: Accessed data['name'] etc. directly — would crash with KeyError
                 if a field was missing, returning an unhandled 500.
       Fix:      Validate required fields upfront; return 400 with a clear message.

    2. NO DUPLICATE SKU CHECK
       Original: Committed product first, then did a second commit for inventory.
                 A duplicate SKU would raise an IntegrityError on the first commit,
                 leaving a partial state depending on DB constraints.
       Fix:      Catch IntegrityError and return 409 Conflict.

    3. TWO SEPARATE COMMITS — DATA INTEGRITY RISK
       Original: db.session.commit() called twice. If the second commit fails,
                 the product exists in the DB but has NO inventory row. Business
                 logic (stock checks, alerts) would then silently fail.
       Fix:      Single commit wrapping both inserts inside a try/except.

    4. NO TRANSACTION / ROLLBACK
       Original: No rollback on error. A failed second commit leaves orphaned data.
       Fix:      db.session.rollback() in the except block.

    5. PRICE TYPE NOT VALIDATED
       Original: price was inserted as-is. Sending "abc" would crash at DB level.
       Fix:      Explicit float() conversion with error handling.

    6. INITIAL_QUANTITY NOT VALIDATED
       Original: No check that initial_quantity >= 0. Negative stock is nonsensical.
       Fix:      Validate quantity is a non-negative integer.

    7. WAREHOUSE EXISTENCE NOT VERIFIED
       Original: If warehouse_id doesn't exist, the DB FK constraint fails with
                 a cryptic error (or silently ignores if FK enforcement is off, as
                 it is by default in SQLite).
       Fix:      Explicit lookup; return 404 if warehouse not found.

    8. NO HTTP STATUS CODE ON SUCCESS
       Original: Returns 200 by default. RESTful convention for creation is 201.
       Fix:      Return 201 Created.

    9. BUSINESS LOGIC — PRODUCT CAN EXIST IN MULTIPLE WAREHOUSES
       Original: Only accepted one warehouse_id. When adding a product to an
                 additional warehouse, there was no way to specify initial stock
                 without re-creating the product (which would fail on unique SKU).
       Fix:      Accept an optional list of warehouse entries. Defaults to a single
                 warehouse if only warehouse_id + initial_quantity are provided for
                 backwards compatibility.
    """
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"error": "Request body must be valid JSON"}), 400

    # --- Required field validation ---
    required = ["name", "sku", "price"]
    missing = [f for f in required if not data.get(f)]
    if missing:
        return jsonify({"error": f"Missing required fields: {', '.join(missing)}"}), 400

    # --- Price validation ---
    try:
        price = float(data["price"])
        if price < 0:
            raise ValueError
    except (ValueError, TypeError):
        return jsonify({"error": "price must be a non-negative number"}), 400

    # --- Warehouse entries (supports multi-warehouse creation) ---
    # Accept either:
    #   { warehouse_id: 1, initial_quantity: 10 }   — single warehouse (legacy)
    #   { warehouses: [{warehouse_id: 1, quantity: 10}, ...] }
    warehouse_entries = []
    if "warehouses" in data:
        for entry in data["warehouses"]:
            wh_id = entry.get("warehouse_id")
            qty = entry.get("quantity", 0)
            if not wh_id:
                return jsonify({"error": "Each warehouse entry needs warehouse_id"}), 400
            try:
                qty = int(qty)
                if qty < 0:
                    raise ValueError
            except (ValueError, TypeError):
                return jsonify({"error": "quantity must be a non-negative integer"}), 400
            warehouse_entries.append((wh_id, qty))
    elif "warehouse_id" in data:
        try:
            qty = int(data.get("initial_quantity", 0))
            if qty < 0:
                raise ValueError
        except (ValueError, TypeError):
            return jsonify({"error": "initial_quantity must be a non-negative integer"}), 400
        warehouse_entries.append((data["warehouse_id"], qty))

    # --- Verify all warehouses exist before writing anything ---
    for wh_id, _ in warehouse_entries:
        if not Warehouse.query.get(wh_id):
            return jsonify({"error": f"Warehouse {wh_id} not found"}), 404

    # --- Single atomic transaction ---
    try:
        product = Product(
            name=data["name"],
            sku=data["sku"].strip().upper(),
            price=price,
            supplier_id=data.get("supplier_id"),
            product_type=data.get("product_type", "standard"),
            low_stock_threshold=int(data.get("low_stock_threshold", 20)),
        )
        db.session.add(product)
        db.session.flush()  # Get product.id without committing

        for wh_id, qty in warehouse_entries:
            inventory = Inventory(
                product_id=product.id,
                warehouse_id=wh_id,
                quantity=qty,
            )
            db.session.add(inventory)

            # Log the initial stock event
            log = InventoryLog(
                product_id=product.id,
                warehouse_id=wh_id,
                quantity_before=0,
                quantity_after=qty,
                change_reason="initial_stock",
            )
            db.session.add(log)

        db.session.commit()  # Single commit — atomic

        return jsonify({
            "message": "Product created",
            "product_id": product.id,
            "sku": product.sku,
            "warehouses_initialized": len(warehouse_entries),
        }), 201

    except IntegrityError:
        db.session.rollback()
        return jsonify({"error": f"SKU '{data['sku']}' already exists"}), 409

    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Internal server error", "detail": str(e)}), 500


# ---------------------------------------------------------------------------
# PART 3 — Low-stock alerts endpoint
# ---------------------------------------------------------------------------

# Assumptions documented:
# A1. "Recent sales activity" = at least 1 sale in the last RECENT_SALES_DAYS days.
#     Products with zero sales in this window are excluded (no reorder urgency).
# A2. days_until_stockout = current_stock / avg_daily_sales (over RECENT_SALES_DAYS).
#     If avg_daily_sales == 0 (very rare edge case after A1 filter), we set it to None.
# A3. Low-stock threshold is per-product (low_stock_threshold column). Default = 20.
# A4. We alert per (product, warehouse) pair, not per product globally.
#     A product might be low in Warehouse A but fine in Warehouse B.
# A5. A company's products = products with inventory records in any of its warehouses.
# A6. Bundle products are excluded from alerts — their stock is tracked via components.

RECENT_SALES_DAYS = 30  # configurable — how far back to look for "recent" sales


@bp.route("/companies/<int:company_id>/alerts/low-stock", methods=["GET"])
def low_stock_alerts(company_id):
    """
    Returns low-stock alerts for all warehouses owned by a company.

    Logic:
    1. Find all warehouses for the company.
    2. For each (product, warehouse) pair, check if quantity < threshold.
    3. Only include products that have had sales in the last RECENT_SALES_DAYS days
       (business rule: no point alerting for products nobody is buying).
    4. Calculate days_until_stockout based on recent average daily sales.
    5. Attach supplier info for easy reordering.

    Edge cases handled:
    - Company not found → 404
    - Company with no warehouses → empty alerts list
    - No low-stock items → empty alerts list
    - Product has no supplier → supplier field is null (not an error)
    - avg_daily_sales rounds to 0 (very slow-moving) → days_until_stockout is null
    """
    company = Company.query.get(company_id)
    if not company:
        return jsonify({"error": f"Company {company_id} not found"}), 404

    warehouse_ids = [w.id for w in company.warehouses.all()]
    if not warehouse_ids:
        return jsonify({"alerts": [], "total_alerts": 0}), 200

    # Date boundary for "recent" sales
    recent_cutoff = datetime.utcnow() - timedelta(days=RECENT_SALES_DAYS)

    # --- Fetch all inventory entries for this company that are below threshold ---
    # Join: Inventory → Product → Warehouse (filtered to this company)
    low_inventory_rows = (
        db.session.query(Inventory, Product, Warehouse)
        .join(Product, Inventory.product_id == Product.id)
        .join(Warehouse, Inventory.warehouse_id == Warehouse.id)
        .filter(
            Inventory.warehouse_id.in_(warehouse_ids),
            Inventory.quantity < Product.low_stock_threshold,
            Product.is_bundle == False,  # noqa: E712 — exclude bundles (Assumption A6)
        )
        .all()
    )

    alerts = []

    for inv, product, warehouse in low_inventory_rows:

        # --- Check for recent sales activity (Assumption A1) ---
        recent_sales = (
            db.session.query(db.func.sum(SaleEvent.quantity_sold))
            .filter(
                SaleEvent.product_id == product.id,
                SaleEvent.warehouse_id == warehouse.id,
                SaleEvent.sale_date >= recent_cutoff,
            )
            .scalar() or 0
        )

        if recent_sales == 0:
            # No recent activity — skip this alert per business rule
            continue

        # --- Calculate days until stockout (Assumption A2) ---
        avg_daily_sales = recent_sales / RECENT_SALES_DAYS
        if avg_daily_sales > 0:
            days_until_stockout = round(inv.quantity / avg_daily_sales)
        else:
            days_until_stockout = None  # Shouldn't happen after A1 filter, but safe

        # --- Attach supplier info ---
        supplier_data = None
        if product.supplier:
            supplier_data = {
                "id": product.supplier.id,
                "name": product.supplier.name,
                "contact_email": product.supplier.contact_email,
            }

        alerts.append({
            "product_id": product.id,
            "product_name": product.name,
            "sku": product.sku,
            "warehouse_id": warehouse.id,
            "warehouse_name": warehouse.name,
            "current_stock": inv.quantity,
            "threshold": product.low_stock_threshold,
            "days_until_stockout": days_until_stockout,
            "supplier": supplier_data,
        })

    # Sort by urgency: fewest days_until_stockout first; None (unknown) goes last
    alerts.sort(key=lambda a: (a["days_until_stockout"] is None, a["days_until_stockout"] or 0))

    return jsonify({"alerts": alerts, "total_alerts": len(alerts)}), 200


# ---------------------------------------------------------------------------
# Utility / seed endpoints (for development/demo)
# ---------------------------------------------------------------------------

@bp.route("/seed", methods=["POST"])
def seed_data():
    """Populate the database with demo data. Call once after flask db upgrade."""
    try:
        # Company
        company = Company(name="Acme Corp")
        db.session.add(company)
        db.session.flush()

        # Warehouses
        wh1 = Warehouse(name="Main Warehouse", company_id=company.id, location="Mumbai")
        wh2 = Warehouse(name="North Depot", company_id=company.id, location="Delhi")
        db.session.add_all([wh1, wh2])
        db.session.flush()

        # Supplier
        supplier = Supplier(
            name="Supplier Corp",
            contact_email="orders@supplier.com",
            contact_phone="+91-9876543210"
        )
        db.session.add(supplier)
        db.session.flush()

        # Products
        p1 = Product(name="Widget A", sku="WID-001", price=49.99,
                     supplier_id=supplier.id, low_stock_threshold=20)
        p2 = Product(name="Gadget B", sku="GAD-002", price=129.99,
                     supplier_id=supplier.id, low_stock_threshold=10)
        p3 = Product(name="Doohickey C", sku="DOO-003", price=9.99,
                     supplier_id=supplier.id, low_stock_threshold=50)
        db.session.add_all([p1, p2, p3])
        db.session.flush()

        # Inventory — p1 and p3 below threshold in wh1; p2 fine everywhere
        db.session.add_all([
            Inventory(product_id=p1.id, warehouse_id=wh1.id, quantity=5),    # LOW
            Inventory(product_id=p1.id, warehouse_id=wh2.id, quantity=100),
            Inventory(product_id=p2.id, warehouse_id=wh1.id, quantity=50),
            Inventory(product_id=p3.id, warehouse_id=wh1.id, quantity=8),    # LOW
        ])

        # Recent sales — needed for alerts to fire (business rule)
        now = datetime.utcnow()
        db.session.add_all([
            SaleEvent(product_id=p1.id, warehouse_id=wh1.id, quantity_sold=3,
                      sale_date=now - timedelta(days=2)),
            SaleEvent(product_id=p1.id, warehouse_id=wh1.id, quantity_sold=2,
                      sale_date=now - timedelta(days=10)),
            SaleEvent(product_id=p3.id, warehouse_id=wh1.id, quantity_sold=5,
                      sale_date=now - timedelta(days=5)),
        ])

        db.session.commit()
        return jsonify({
            "message": "Seed data created",
            "company_id": company.id,
            "warehouses": [wh1.id, wh2.id],
            "products": [p1.id, p2.id, p3.id],
        }), 201

    except IntegrityError:
        db.session.rollback()
        return jsonify({"error": "Seed data already exists"}), 409
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500


@bp.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "service": "StockFlow"}), 200
