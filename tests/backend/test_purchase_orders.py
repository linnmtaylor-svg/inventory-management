"""
Tests for purchase order API endpoints (Create PO / View PO on the Overview page).
"""
import pytest

import main


@pytest.fixture(autouse=True)
def reset_purchase_orders():
    """Clear the in-memory purchase orders so each test starts empty."""
    main.purchase_orders.clear()
    yield
    main.purchase_orders.clear()


def valid_request(**overrides):
    request = {
        "backlog_item_id": "1",
        "supplier_name": "Acme Supply Co",
        "quantity": 350,
        "unit_cost": 12.5,
        "expected_delivery_date": "2026-01-15",
        "notes": "Rush order",
    }
    request.update(overrides)
    return request


class TestPurchaseOrdersEndpoints:
    """Test suite for purchase order endpoints."""

    def test_create_purchase_order(self, client):
        """Test creating a valid purchase order."""
        response = client.post("/api/purchase-orders", json=valid_request())
        assert response.status_code == 201

        po = response.json()
        assert po["id"] == "PO-0001"
        assert po["backlog_item_id"] == "1"
        assert po["supplier_name"] == "Acme Supply Co"
        assert po["quantity"] == 350
        assert po["unit_cost"] == 12.5
        assert po["expected_delivery_date"] == "2026-01-15"
        assert po["status"] == "Submitted"
        assert "T" in po["created_date"]
        assert po["notes"] == "Rush order"

    def test_create_purchase_order_without_notes(self, client):
        """Test that notes are optional."""
        request = valid_request()
        del request["notes"]
        response = client.post("/api/purchase-orders", json=request)
        assert response.status_code == 201
        assert response.json()["notes"] is None

    def test_get_purchase_order_by_backlog_item(self, client):
        """Test fetching the purchase order created for a backlog item."""
        created = client.post("/api/purchase-orders", json=valid_request()).json()

        response = client.get("/api/purchase-orders/1")
        assert response.status_code == 200
        assert response.json() == created

    def test_get_nonexistent_purchase_order(self, client):
        """Test that a backlog item with no purchase order returns 404."""
        response = client.get("/api/purchase-orders/1")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    def test_backlog_flags_item_with_purchase_order(self, client):
        """Test that the backlog endpoint marks only the item that has a purchase order."""
        client.post("/api/purchase-orders", json=valid_request(backlog_item_id="2"))

        backlog = client.get("/api/backlog").json()
        flags = {item["id"]: item["has_purchase_order"] for item in backlog}
        assert flags["2"] is True
        assert all(flag is False for item_id, flag in flags.items() if item_id != "2")

    def test_create_second_purchase_order_for_same_item_rejected(self, client):
        """Test that a backlog item can only have one purchase order."""
        client.post("/api/purchase-orders", json=valid_request())

        response = client.post("/api/purchase-orders", json=valid_request(supplier_name="Other Co"))
        assert response.status_code == 400
        assert "already" in response.json()["detail"].lower()
        assert len(main.purchase_orders) == 1

    def test_create_purchase_order_unknown_backlog_item(self, client):
        """Test that an unknown backlog item is rejected and nothing is saved."""
        response = client.post("/api/purchase-orders", json=valid_request(backlog_item_id="nonexistent-999"))
        assert response.status_code == 400
        assert "unknown" in response.json()["detail"].lower()
        assert main.purchase_orders == []

    def test_create_purchase_order_blank_supplier(self, client):
        """Test that a blank supplier name is rejected."""
        response = client.post("/api/purchase-orders", json=valid_request(supplier_name="   "))
        assert response.status_code == 400
        assert "supplier" in response.json()["detail"].lower()

    def test_create_purchase_order_non_positive_quantity(self, client):
        """Test that a zero or negative quantity is rejected."""
        for quantity in (0, -5):
            response = client.post("/api/purchase-orders", json=valid_request(quantity=quantity))
            assert response.status_code == 400
            assert "quantity" in response.json()["detail"].lower()

    def test_create_purchase_order_non_positive_unit_cost(self, client):
        """Test that a zero or negative unit cost is rejected."""
        for unit_cost in (0, -1.5):
            response = client.post("/api/purchase-orders", json=valid_request(unit_cost=unit_cost))
            assert response.status_code == 400
            assert "cost" in response.json()["detail"].lower()

    def test_create_purchase_order_invalid_date(self, client):
        """Test that a delivery date not in YYYY-MM-DD format is rejected."""
        for date in ("15/01/2026", "2026-13-01", "soon"):
            response = client.post("/api/purchase-orders", json=valid_request(expected_delivery_date=date))
            assert response.status_code == 400
            assert "date" in response.json()["detail"].lower()

    def test_create_purchase_order_missing_fields(self, client):
        """Test that a request missing required fields fails validation."""
        response = client.post("/api/purchase-orders", json={"backlog_item_id": "1"})
        assert response.status_code == 422
