# StockFlow — B2B Inventory Management Platform

Take-home case study solution covering all three parts.

---

## Quick Start (One Command)

```bash
chmod +x run_all.sh
./run_all.sh
```

This single script: installs dependencies → runs all tests → sets up the DB → seeds demo data → starts the server.

---

## Project Structure

```
stockflow/
├── app/
│   ├── __init__.py        # Flask app factory
│   ├── models.py          # SQLAlchemy models (Part 2 schema)
│   └── routes.py          # API endpoints (Parts 1 & 3)
├── tests/
│   └── test_api.py        # Full test suite
├── run.py                 # Flask entry point
├── requirements.txt
├── pytest.ini
└── run_all.sh             # One-shot setup + run
```

---

## Part 1 — Code Review & Debugging

### All Issues Found (Original Code)

| # | Issue | Impact | Fix |
|---|-------|--------|-----|
| 1 | **No input validation** | KeyError crash → unhandled 500 | Validate required fields; return 400 |
| 2 | **No duplicate SKU check** | IntegrityError crash with no clear error message | Catch `IntegrityError`; return 409 |
| 3 | **Two separate `db.session.commit()` calls** | If second commit fails → product exists with NO inventory row | Single atomic commit |
| 4 | **No rollback on error** | Orphaned data left in DB on failure | `db.session.rollback()` in except block |
| 5 | **Price not validated as numeric** | Sending `"abc"` crashes at DB level | Explicit `float()` conversion with error handling |
| 6 | **`initial_quantity` not validated** | Negative stock possible | Validate `>= 0` |
| 7 | **Warehouse existence not verified** | FK failure or silent ignore (SQLite default) | Explicit lookup; return 404 |
| 8 | **Returns HTTP 200 on creation** | Violates REST conventions | Return **201 Created** |
| 9 | **Only supports one warehouse** | Business rule says products exist in multiple warehouses | Accept optional `warehouses` list |

### Fixed Endpoint

See `app/routes.py` → `create_product()`. Every fix is documented in the docstring.

---

## Part 2 — Database Schema

### Tables

#### `companies`
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | |
| name | VARCHAR(255) | NOT NULL |
| created_at | DATETIME | |

#### `warehouses`
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | |
| name | VARCHAR(255) | NOT NULL |
| company_id | INTEGER FK → companies | NOT NULL |
| location | VARCHAR(500) | |

#### `suppliers`
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | |
| name | VARCHAR(255) | NOT NULL |
| contact_email | VARCHAR(255) | |
| contact_phone | VARCHAR(50) | |

#### `products`
| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | |
| name | VARCHAR(255) | NOT NULL |
| sku | VARCHAR(100) | UNIQUE, NOT NULL, indexed |
| price | NUMERIC(10,2) | NOT NULL |
| supplier_id | INTEGER FK → suppliers | nullable |
| product_type | VARCHAR(50) | standard / perishable / bundle |
| low_stock_threshold | INTEGER | default 20 |
| is_bundle | BOOLEAN | default False |

#### `bundle_items`
Maps bundle products to their component products.

| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | |
| bundle_product_id | INTEGER FK → products | |
| component_product_id | INTEGER FK → products | |
| quantity | INTEGER | NOT NULL |
| UNIQUE | (bundle_product_id, component_product_id) | |

#### `inventory`
One row per **(product × warehouse)** pair — current stock level.

| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | |
| product_id | INTEGER FK → products | |
| warehouse_id | INTEGER FK → warehouses | |
| quantity | INTEGER | NOT NULL, default 0 |
| UNIQUE | (product_id, warehouse_id) | |

#### `inventory_logs`
Immutable audit trail of every stock change.

| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | |
| product_id | INTEGER FK | |
| warehouse_id | INTEGER FK | |
| quantity_before | INTEGER | |
| quantity_after | INTEGER | |
| change_reason | VARCHAR(100) | sale / restock / adjustment / return |
| reference_id | VARCHAR(100) | e.g. order ID |
| created_at | DATETIME | indexed |

#### `sale_events`
Records individual sales — used to compute "recent sales activity".

| Column | Type | Notes |
|--------|------|-------|
| id | INTEGER PK | |
| product_id | INTEGER FK | |
| warehouse_id | INTEGER FK | |
| quantity_sold | INTEGER | NOT NULL |
| sale_date | DATETIME | indexed |

### Design Decisions

- **`inventory` has a unique constraint on `(product_id, warehouse_id)`** — prevents duplicate stock rows, forces one source of truth per location.
- **`inventory_logs` is append-only** — never update or delete; gives a full audit history.
- **`sku` is indexed** — heavily queried for lookups.
- **`sale_events.sale_date` is indexed** — the low-stock alert query filters on date range.
- **`products.is_bundle`** — quick boolean filter to exclude bundles from stock alerts without a JOIN.

### Questions I Would Ask the Product Team

1. **Ownership of products**: Does a product belong to a company, or is it platform-wide with per-company inventory? (Current design: platform-wide SKU, per-company inventory.)
2. **Reorder workflow**: Should the system track purchase orders (POs) to suppliers? Or just surface the contact info?
3. **Bundle stock**: Should bundle availability be computed from components automatically, or managed separately?
4. **User/auth model**: Are there multiple users per company with different permissions?
5. **Soft deletes**: Should deleted products/warehouses be archived rather than hard-deleted?
6. **Currency**: Is price always in one currency, or multi-currency?
7. **Threshold granularity**: Is `low_stock_threshold` per product globally or per (product, warehouse)?

---

## Part 3 — Low-Stock Alerts API

### Endpoint

```
GET /api/companies/{company_id}/alerts/low-stock
```

### Business Rules Implemented

| Rule | Implementation |
|------|---------------|
| Threshold varies by product type | `products.low_stock_threshold` per product |
| Only alert with recent sales | Requires ≥1 sale in last **30 days** per warehouse |
| Multiple warehouses per company | Alerts per (product, warehouse) pair |
| Include supplier info | JOIN to `suppliers` table |
| Sort by urgency | Fewest `days_until_stockout` first |

### Assumptions Documented

- **A1**: "Recent sales activity" = at least 1 unit sold in the last 30 days (in that specific warehouse).
- **A2**: `days_until_stockout` = `current_stock ÷ avg_daily_sales` over the 30-day window.
- **A3**: Threshold is stored per-product (`low_stock_threshold` column), default 20.
- **A4**: Alerts fire per (product, warehouse) pair — a product low in one warehouse but stocked in another still triggers an alert for the low warehouse.
- **A5**: A company's products = products with inventory rows in any of its warehouses.
- **A6**: Bundle products are excluded — their stock derives from components.

### Example Response

```json
{
  "alerts": [
    {
      "product_id": 1,
      "product_name": "Widget A",
      "sku": "WID-001",
      "warehouse_id": 1,
      "warehouse_name": "Main Warehouse",
      "current_stock": 5,
      "threshold": 20,
      "days_until_stockout": 15,
      "supplier": {
        "id": 1,
        "name": "Supplier Corp",
        "contact_email": "orders@supplier.com"
      }
    }
  ],
  "total_alerts": 1
}
```

---

## Running Tests Only

```bash
pip install -r requirements.txt
python -m pytest tests/ -v
```

---

## Manual API Testing (after `./run_all.sh`)

```bash
# Health check
curl http://127.0.0.1:5000/api/health

# Seed demo data
curl -X POST http://127.0.0.1:5000/api/seed

# View low-stock alerts
curl http://127.0.0.1:5000/api/companies/1/alerts/low-stock | python3 -m json.tool

# Create a product (fixed endpoint)
curl -X POST http://127.0.0.1:5000/api/products \
  -H 'Content-Type: application/json' \
  -d '{"name":"Test Widget","sku":"TWT-001","price":19.99,"warehouse_id":1,"initial_quantity":50}'

# Duplicate SKU → 409
curl -X POST http://127.0.0.1:5000/api/products \
  -H 'Content-Type: application/json' \
  -d '{"name":"Again","sku":"TWT-001","price":1.0}'

# Invalid warehouse → 404
curl -X POST http://127.0.0.1:5000/api/products \
  -H 'Content-Type: application/json' \
  -d '{"name":"Ghost","sku":"GHT-001","price":1.0,"warehouse_id":9999,"initial_quantity":10}'
```
