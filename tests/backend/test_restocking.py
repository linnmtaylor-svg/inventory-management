"""
Tests for restocking order API endpoints and the demand forecast fields they rely on.
"""
from datetime import datetime, timedelta

import pytest

import main


@pytest.fixture(autouse=True)
def reset_restocking_orders():
    """Clear the in-memory restocking orders so each test starts empty."""
    main.restocking_orders.clear()
    yield
    main.restocking_orders.clear()


def get_forecasts_by_sku(client):
    response = client.get("/api/demand")
    return {f["item_sku"]: f for f in response.json()}


class TestDemandForecastRestockingFields:
    """Test the pricing and lead time fields added to demand forecasts."""

    def test_demand_forecast_restocking_field_types(self, client):
        """Test that every forecast has a positive unit cost and lead time."""
        response = client.get("/api/demand")
        assert response.status_code == 200

        for forecast in response.json():
            assert isinstance(forecast["unit_cost"], (int, float))
            assert isinstance(forecast["lead_time_days"], int)
            assert forecast["unit_cost"] > 0
            assert forecast["lead_time_days"] > 0


class TestRestockingOrdersEndpoints:
    """Test suite for restocking order endpoints."""

    def test_get_all_restocking_orders_empty(self, client):
        """Test that no restocking orders exist before any are placed."""
        response = client.get("/api/restocking-orders")
        assert response.status_code == 200
        assert response.json() == []

    def test_create_restocking_order(self, client):
        """Test placing a valid restocking order."""
        response = client.post("/api/restocking-orders", json={
            "budget": 5000,
            "items": [{"item_sku": "WDG-001", "quantity": 150}]
        })
        assert response.status_code == 201

        order = response.json()
        assert order["id"] == "1"
        assert order["order_number"] == "RST-0001"
        assert order["status"] == "Submitted"
        assert order["budget"] == 5000
        assert len(order["items"]) == 1

        line = order["items"][0]
        assert line["item_sku"] == "WDG-001"
        assert line["item_name"] == "Industrial Widget Type A"
        assert line["quantity"] == 150

    def test_restocking_order_total_calculation(self, client):
        """Test that line totals and order total use the server's prices."""
        forecasts = get_forecasts_by_sku(client)
        response = client.post("/api/restocking-orders", json={
            "budget": 5000,
            "items": [
                {"item_sku": "WDG-001", "quantity": 150},
                {"item_sku": "GSK-203", "quantity": 100}
            ]
        })
        assert response.status_code == 201

        order = response.json()
        expected_total = 0
        for line in order["items"]:
            unit_cost = forecasts[line["item_sku"]]["unit_cost"]
            assert line["unit_cost"] == unit_cost
            assert abs(line["line_total"] - line["quantity"] * unit_cost) < 0.01
            expected_total += line["quantity"] * unit_cost

        assert abs(order["total_cost"] - expected_total) < 0.01

    def test_restocking_order_lead_time_calculation(self, client):
        """Test that the order lead time is the longest item lead time and drives expected delivery."""
        forecasts = get_forecasts_by_sku(client)
        skus = ["GSK-203", "CTL-330"]
        response = client.post("/api/restocking-orders", json={
            "budget": 100000,
            "items": [{"item_sku": sku, "quantity": 1} for sku in skus]
        })
        assert response.status_code == 201

        order = response.json()
        expected_lead_time = max(forecasts[sku]["lead_time_days"] for sku in skus)
        assert order["lead_time_days"] == expected_lead_time

        order_date = datetime.fromisoformat(order["order_date"])
        expected_delivery = datetime.fromisoformat(order["expected_delivery"])
        assert expected_delivery - order_date == timedelta(days=expected_lead_time)

    def test_get_restocking_orders_after_create(self, client):
        """Test that placed orders are returned, newest first."""
        for quantity in (1, 2):
            client.post("/api/restocking-orders", json={
                "budget": 1000,
                "items": [{"item_sku": "GSK-203", "quantity": quantity}]
            })

        response = client.get("/api/restocking-orders")
        assert response.status_code == 200

        data = response.json()
        assert [o["order_number"] for o in data] == ["RST-0002", "RST-0001"]

    def test_create_restocking_order_unknown_sku(self, client):
        """Test that an unknown SKU is rejected."""
        response = client.post("/api/restocking-orders", json={
            "budget": 1000,
            "items": [{"item_sku": "NOPE-999", "quantity": 1}]
        })
        assert response.status_code == 400
        assert "unknown" in response.json()["detail"].lower()

    def test_create_restocking_order_over_budget(self, client):
        """Test that an order costing more than the budget is rejected and not saved."""
        response = client.post("/api/restocking-orders", json={
            "budget": 10,
            "items": [{"item_sku": "WDG-001", "quantity": 150}]
        })
        assert response.status_code == 400
        assert "budget" in response.json()["detail"].lower()
        assert client.get("/api/restocking-orders").json() == []

    def test_create_restocking_order_empty(self, client):
        """Test that an order with no items is rejected."""
        response = client.post("/api/restocking-orders", json={"budget": 1000, "items": []})
        assert response.status_code == 400

    def test_create_restocking_order_zero_quantity(self, client):
        """Test that a zero or negative quantity is rejected."""
        for quantity in (0, -5):
            response = client.post("/api/restocking-orders", json={
                "budget": 1000,
                "items": [{"item_sku": "GSK-203", "quantity": quantity}]
            })
            assert response.status_code == 400

    def test_create_restocking_order_total_equal_to_budget(self, client):
        """Test that an order costing exactly the budget is accepted."""
        forecasts = get_forecasts_by_sku(client)
        exact_budget = 150 * forecasts["WDG-001"]["unit_cost"]
        response = client.post("/api/restocking-orders", json={
            "budget": exact_budget,
            "items": [{"item_sku": "WDG-001", "quantity": 150}]
        })
        assert response.status_code == 201
        assert abs(response.json()["total_cost"] - exact_budget) < 0.01

    def test_create_restocking_order_non_positive_budget(self, client):
        """Test that a zero or negative budget is rejected."""
        for budget in (0, -100):
            response = client.post("/api/restocking-orders", json={
                "budget": budget,
                "items": [{"item_sku": "GSK-203", "quantity": 1}]
            })
            assert response.status_code == 400
            assert "budget" in response.json()["detail"].lower()

    def test_create_restocking_order_duplicate_sku(self, client):
        """Test that the same SKU twice in one order is rejected."""
        response = client.post("/api/restocking-orders", json={
            "budget": 1000,
            "items": [
                {"item_sku": "GSK-203", "quantity": 1},
                {"item_sku": "GSK-203", "quantity": 2}
            ]
        })
        assert response.status_code == 400
        assert "once" in response.json()["detail"].lower()

    def test_create_restocking_order_partial_invalid_not_saved(self, client):
        """Test that one invalid line rejects the whole order and nothing is saved."""
        response = client.post("/api/restocking-orders", json={
            "budget": 1000,
            "items": [
                {"item_sku": "GSK-203", "quantity": 1},
                {"item_sku": "NOPE-999", "quantity": 1}
            ]
        })
        assert response.status_code == 400
        assert client.get("/api/restocking-orders").json() == []

    def test_restocking_order_lines_keep_request_order(self, client):
        """Test that response lines follow the request order and carry their own lead times."""
        forecasts = get_forecasts_by_sku(client)
        skus = ["CTL-330", "GSK-203", "BRG-102"]
        response = client.post("/api/restocking-orders", json={
            "budget": 100000,
            "items": [{"item_sku": sku, "quantity": 1} for sku in skus]
        })
        assert response.status_code == 201

        lines = response.json()["items"]
        assert [line["item_sku"] for line in lines] == skus
        for line in lines:
            assert line["lead_time_days"] == forecasts[line["item_sku"]]["lead_time_days"]

    def test_create_restocking_order_missing_fields(self, client):
        """Test that a request missing required fields fails validation."""
        response = client.post("/api/restocking-orders", json={"items": []})
        assert response.status_code == 422
