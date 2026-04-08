"""
StockFlow Test Suite
====================
Run with:  python -m pytest tests/ -v
"""
import json
import pytest
from datetime import datetime, timedelta
from app import create_app, db
from app.models import (
    Company, Warehouse, Product, Inventory, SaleEvent, Supplier
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def app():
    app = create_app("testing")
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def seed(app):
    """Create minimal DB seed data and return IDs for use in tests."""
    with app.app_context():
        company = Company(name="Test Co")
        db.session.add(company)
        db.session.flush()

        wh = Warehouse(name="Test Warehouse", company_id=company.id, location="Pune")
        db.session.add(wh)
        db.session.flush()

        supplier = Supplier(name="Test Supplier", contact_email="test@supplier.com")
        db.session.add(supplier)
        db.session.flush()

        db.session.commit()
        return {
            "company_id": company.id,
            "warehouse_id": wh.id,
            "supplier_id": supplier.id,
        }


# ---------------------------------------------------------------------------
# Part 1 — create_product tests
# ---------------------------------------------------------------------------

class TestCreateProduct:
    def test_create_product_success(self, client, seed):
        resp = client.post("/api/products", json={
            "name": "Widget A",
            "sku": "WID-001",
            "price": 49.99,
            "warehouse_id": seed["warehouse_id"],
            "initial_quantity": 100,
        })
        assert resp.status_code == 201
        data = resp.get_json()
        assert data["sku"] == "WID-001"
        assert data["warehouses_initialized"] == 1

    def test_create_product_returns_201(self, client, seed):
        resp = client.post("/api/products", json={
            "name": "Gadget",
            "sku": "GAD-001",
            "price": 9.99,
        })
        assert resp.status_code == 201

    def test_duplicate_sku_returns_409(self, client, seed):
        payload = {"name": "Widget", "sku": "DUP-001", "price": 1.0}
        client.post("/api/products", json=payload)
        resp = client.post("/api/products", json=payload)
        assert resp.status_code == 409
        assert "already exists" in resp.get_json()["error"]

    def test_missing_required_field_returns_400(self, client, seed):
        resp = client.post("/api/products", json={"name": "No SKU", "price": 1.0})
        assert resp.status_code == 400
        assert "sku" in resp.get_json()["error"]

    def test_invalid_price_returns_400(self, client, seed):
        resp = client.post("/api/products", json={
            "name": "Bad Price",
            "sku": "BAD-001",
            "price": "abc",
        })
        assert resp.status_code == 400

    def test_negative_price_returns_400(self, client, seed):
        resp = client.post("/api/products", json={
            "name": "Neg Price",
            "sku": "NEG-001",
            "price": -5.0,
        })
        assert resp.status_code == 400

    def test_invalid_warehouse_returns_404(self, client, seed):
        resp = client.post("/api/products", json={
            "name": "No Warehouse",
            "sku": "NWH-001",
            "price": 1.0,
            "warehouse_id": 99999,
            "initial_quantity": 10,
        })
        assert resp.status_code == 404

    def test_negative_quantity_returns_400(self, client, seed):
        resp = client.post("/api/products", json={
            "name": "Neg Qty",
            "sku": "NQT-001",
            "price": 1.0,
            "warehouse_id": seed["warehouse_id"],
            "initial_quantity": -5,
        })
        assert resp.status_code == 400

    def test_multi_warehouse_creation(self, client, seed, app):
        """A product should be creatable across multiple warehouses in one call."""
        with app.app_context():
            wh2 = Warehouse(name="Second WH", company_id=1, location="Delhi")
            db.session.add(wh2)
            db.session.commit()
            wh2_id = wh2.id

        resp = client.post("/api/products", json={
            "name": "Multi-WH Product",
            "sku": "MWH-001",
            "price": 10.0,
            "warehouses": [
                {"warehouse_id": seed["warehouse_id"], "quantity": 50},
                {"warehouse_id": wh2_id, "quantity": 30},
            ],
        })
        assert resp.status_code == 201
        assert resp.get_json()["warehouses_initialized"] == 2

    def test_empty_body_returns_400(self, client, seed):
        resp = client.post("/api/products", data="not-json",
                           content_type="text/plain")
        assert resp.status_code == 400

    def test_sku_is_uppercased(self, client, seed):
        resp = client.post("/api/products", json={
            "name": "Lower SKU",
            "sku": "low-001",
            "price": 5.0,
        })
        assert resp.status_code == 201
        assert resp.get_json()["sku"] == "LOW-001"


# ---------------------------------------------------------------------------
# Part 3 — low-stock alerts tests
# ---------------------------------------------------------------------------

class TestLowStockAlerts:
    def _setup_alert_scenario(self, app, seed):
        """Helper: create a product that IS below threshold WITH recent sales."""
        with app.app_context():
            p = Product(
                name="Alert Product",
                sku="ALT-001",
                price=9.99,
                supplier_id=seed["supplier_id"],
                low_stock_threshold=20,
            )
            db.session.add(p)
            db.session.flush()

            inv = Inventory(
                product_id=p.id,
                warehouse_id=seed["warehouse_id"],
                quantity=5,  # below threshold of 20
            )
            db.session.add(inv)

            sale = SaleEvent(
                product_id=p.id,
                warehouse_id=seed["warehouse_id"],
                quantity_sold=10,
                sale_date=datetime.utcnow() - timedelta(days=5),
            )
            db.session.add(sale)
            db.session.commit()
            return p.id

    def test_unknown_company_returns_404(self, client, seed):
        resp = client.get("/api/companies/99999/alerts/low-stock")
        assert resp.status_code == 404

    def test_company_no_warehouses_returns_empty(self, client, app):
        with app.app_context():
            c = Company(name="Empty Co")
            db.session.add(c)
            db.session.commit()
            cid = c.id
        resp = client.get(f"/api/companies/{cid}/alerts/low-stock")
        assert resp.status_code == 200
        assert resp.get_json() == {"alerts": [], "total_alerts": 0}

    def test_alert_fires_for_low_stock_with_recent_sales(self, client, app, seed):
        self._setup_alert_scenario(app, seed)
        resp = client.get(f"/api/companies/{seed['company_id']}/alerts/low-stock")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["total_alerts"] == 1
        alert = data["alerts"][0]
        assert alert["sku"] == "ALT-001"
        assert alert["current_stock"] == 5
        assert alert["threshold"] == 20
        assert alert["days_until_stockout"] is not None
        assert alert["supplier"]["contact_email"] == "test@supplier.com"

    def test_no_alert_when_stock_above_threshold(self, client, app, seed):
        with app.app_context():
            p = Product(name="Stocked", sku="STK-001", price=5.0, low_stock_threshold=10)
            db.session.add(p)
            db.session.flush()
            db.session.add(Inventory(
                product_id=p.id, warehouse_id=seed["warehouse_id"], quantity=100
            ))
            db.session.commit()

        resp = client.get(f"/api/companies/{seed['company_id']}/alerts/low-stock")
        assert resp.get_json()["total_alerts"] == 0

    def test_no_alert_without_recent_sales(self, client, app, seed):
        """Low stock but no recent sales → no alert (business rule)."""
        with app.app_context():
            p = Product(name="Dead Stock", sku="DED-001", price=5.0, low_stock_threshold=20)
            db.session.add(p)
            db.session.flush()
            db.session.add(Inventory(
                product_id=p.id, warehouse_id=seed["warehouse_id"], quantity=2
            ))
            # Old sale (60 days ago — outside 30-day window)
            db.session.add(SaleEvent(
                product_id=p.id, warehouse_id=seed["warehouse_id"],
                quantity_sold=5,
                sale_date=datetime.utcnow() - timedelta(days=60),
            ))
            db.session.commit()

        resp = client.get(f"/api/companies/{seed['company_id']}/alerts/low-stock")
        assert resp.get_json()["total_alerts"] == 0

    def test_alerts_sorted_by_urgency(self, client, app, seed):
        """Most urgent (fewest days to stockout) should come first."""
        with app.app_context():
            wh_id = seed["warehouse_id"]
            supplier_id = seed["supplier_id"]

            p1 = Product(name="Slow Mover", sku="SLW-001", price=1.0,
                         supplier_id=supplier_id, low_stock_threshold=20)
            p2 = Product(name="Fast Mover", sku="FST-001", price=1.0,
                         supplier_id=supplier_id, low_stock_threshold=20)
            db.session.add_all([p1, p2])
            db.session.flush()

            db.session.add(Inventory(product_id=p1.id, warehouse_id=wh_id, quantity=15))
            db.session.add(Inventory(product_id=p2.id, warehouse_id=wh_id, quantity=5))

            now = datetime.utcnow()
            # p1 sells 1/day → 15 days
            db.session.add(SaleEvent(product_id=p1.id, warehouse_id=wh_id,
                                     quantity_sold=30, sale_date=now - timedelta(days=1)))
            # p2 sells 5/day → 1 day
            db.session.add(SaleEvent(product_id=p2.id, warehouse_id=wh_id,
                                     quantity_sold=150, sale_date=now - timedelta(days=1)))
            db.session.commit()

        resp = client.get(f"/api/companies/{seed['company_id']}/alerts/low-stock")
        alerts = resp.get_json()["alerts"]
        assert len(alerts) == 2
        # Fast mover (p2) should be first — fewer days to stockout
        assert alerts[0]["sku"] == "FST-001"
        assert alerts[1]["sku"] == "SLW-001"

    def test_response_shape(self, client, app, seed):
        """Validate exact response keys exist."""
        self._setup_alert_scenario(app, seed)
        resp = client.get(f"/api/companies/{seed['company_id']}/alerts/low-stock")
        data = resp.get_json()
        assert "alerts" in data
        assert "total_alerts" in data
        alert = data["alerts"][0]
        for key in ["product_id", "product_name", "sku", "warehouse_id",
                    "warehouse_name", "current_stock", "threshold",
                    "days_until_stockout", "supplier"]:
            assert key in alert, f"Missing key: {key}"
