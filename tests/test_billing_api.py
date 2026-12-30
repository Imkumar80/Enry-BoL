import importlib
import sys
from types import ModuleType, SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import db


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "billing_api.db"))
    db.init_db()
    app_module = importlib.import_module("app")
    with TestClient(app_module.app) as test_client:
        yield test_client


# --- Carts ---

def test_cart_get_empty_session_returns_walk_in_cart(client):
    response = client.get("/api/cart/till-1")

    assert response.status_code == 200
    assert response.json() == {
        "session_id": "till-1", "customer_name": "Walk-in Customer", "items": [], "total": 0,
    }


def test_cart_add_items_accumulates_lines_and_totals(client):
    first = client.post("/api/cart/till-1/items", json={"product_name": "Maggi Noodles", "quantity": 2})
    second = client.post("/api/cart/till-1/items", json={"product_name": "Maggi", "quantity": 1})

    assert first.status_code == 200
    assert second.status_code == 200
    body = second.json()
    assert body["items"] == [
        {"product_name": "Maggi Noodles", "quantity": 3.0, "unit": "packet", "price": 14.0, "total": 42.0},
    ]
    assert body["total"] == 42.0
    assert client.get("/api/cart/till-1").json() == body


def test_cart_reset_sets_customer_and_empties_cart(client):
    client.post("/api/cart/till-1/items", json={"product_name": "Maggi Noodles", "quantity": 2})

    response = client.post("/api/cart/till-1", json={"customer_name": "Asha"})

    assert response.status_code == 200
    assert response.json() == {"session_id": "till-1", "customer_name": "Asha", "items": [], "total": 0}


def test_cart_reset_without_body_uses_walk_in_customer(client):
    client.post("/api/cart/till-1", json={"customer_name": "Asha"})

    response = client.post("/api/cart/till-1")

    assert response.status_code == 200
    assert response.json()["customer_name"] == "Walk-in Customer"


def test_cart_remove_item_returns_cart_and_missing_item_is_400(client):
    client.post("/api/cart/till-1/items", json={"product_name": "Maggi Noodles", "quantity": 2})
    client.post("/api/cart/till-1/items", json={"product_name": "Amul Milk", "quantity": 1})

    removed = client.delete("/api/cart/till-1/items/Maggi Noodles")
    missing = client.delete("/api/cart/till-1/items/Maggi Noodles")

    assert removed.status_code == 200
    assert [item["product_name"] for item in removed.json()["items"]] == ["Amul Milk"]
    assert missing.status_code == 400
    assert missing.json()["detail"] == "Product 'Maggi Noodles' is not in the cart."


@pytest.mark.parametrize(
    "payload, detail",
    [
        ({"product_name": "Imaginary Product", "quantity": 1}, "Product 'Imaginary Product' not found."),
        ({"product_name": "Maggi Noodles", "quantity": 0}, "Quantity for product 'Maggi Noodles' must be a finite number greater than 0."),
        ({"product_name": "Chini", "quantity": 500}, "Insufficient stock for product 'Chini': requested 500.0, available 200.0."),
    ],
)
def test_cart_add_refused_items_return_400_with_detail(client, payload, detail):
    response = client.post("/api/cart/till-1/items", json=payload)

    assert response.status_code == 400
    assert response.json()["detail"] == detail
    assert client.get("/api/cart/till-1").json()["items"] == []


def test_cart_add_requires_quantity_field(client):
    response = client.post("/api/cart/till-1/items", json={"product_name": "Maggi Noodles"})

    assert response.status_code == 422


# --- Checkout ---

def test_checkout_returns_invoice_id_and_total_and_empties_cart(client):
    client.post("/api/cart/till-1", json={"customer_name": "Asha"})
    client.post("/api/cart/till-1/items", json={"product_name": "Maggi Noodles", "quantity": 2})
    client.post("/api/cart/till-1/items", json={"product_name": "Amul Milk", "quantity": 1})

    response = client.post("/api/cart/till-1/checkout")

    assert response.status_code == 200
    assert response.json() == {"invoice_id": 1, "total": 56.0}
    assert client.get("/api/cart/till-1").json()["items"] == []

    invoice = client.get("/api/invoices/1").json()
    assert invoice["customer_name"] == "Asha"
    assert invoice["total_amount"] == 56.0


def test_checkout_empty_cart_returns_400(client):
    response = client.post("/api/cart/till-1/checkout")

    assert response.status_code == 400
    assert response.json()["detail"] == "Cart is empty."


# --- Invoices ---

def _make_invoice(client, session_id, product, quantity):
    client.post(f"/api/cart/{session_id}/items", json={"product_name": product, "quantity": quantity})
    return client.post(f"/api/cart/{session_id}/checkout").json()["invoice_id"]


def test_invoice_detail_includes_items(client):
    invoice_id = _make_invoice(client, "till-1", "Maggi Noodles", 3)

    response = client.get(f"/api/invoices/{invoice_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == invoice_id
    assert body["total_amount"] == 42.0
    assert body["items"] == [{"product_name": "Maggi Noodles", "quantity": 3.0, "price": 14.0, "total": 42.0}]


def test_unknown_invoice_returns_404(client):
    response = client.get("/api/invoices/999")

    assert response.status_code == 404
    assert response.json()["detail"] == "Invoice 999 not found."


def test_invoice_list_defaults_and_omits_items(client):
    for product in ["Maggi Noodles", "Amul Milk"]:
        _make_invoice(client, "till-1", product, 1)

    response = client.get("/api/invoices")

    assert response.status_code == 200
    rows = response.json()
    assert len(rows) == 2
    assert all("items" not in row for row in rows)
    assert {row["id"] for row in rows} == {1, 2}


def test_invoice_list_respects_limit(client):
    for product in ["Maggi Noodles", "Amul Milk", "Chini"]:
        _make_invoice(client, "till-1", product, 1)

    response = client.get("/api/invoices", params={"limit": 2})

    assert response.status_code == 200
    assert len(response.json()) == 2


@pytest.mark.parametrize("limit", [0, -1, 501])
def test_invoice_list_limit_out_of_range_returns_422(client, limit):
    response = client.get("/api/invoices", params={"limit": limit})

    assert response.status_code == 422


@pytest.mark.parametrize("limit", [1, 500])
def test_invoice_list_accepts_limit_bounds(client, limit):
    response = client.get("/api/invoices", params={"limit": limit})

    assert response.status_code == 200
    assert response.json() == []


# --- Low stock ---

def test_low_stock_uses_threshold_and_orders_lowest_first(client):
    # Seeded stock: Surf Excel 25, Amul Milk 40, Britannia Biscuit 50, Maggi 100, Chini 200.
    response = client.get("/api/inventory/low-stock", params={"threshold": 30})

    assert response.status_code == 200
    assert [row["name"] for row in response.json()] == ["Surf Excel"]


def test_low_stock_default_threshold_is_ten(client):
    response = client.get("/api/inventory/low-stock")

    assert response.status_code == 200
    assert response.json() == []


# --- Daily summary ---

def test_summary_for_empty_past_day_is_zeroed(client):
    response = client.get("/api/summary", params={"day": "2000-01-01"})

    assert response.status_code == 200
    assert response.json() == {
        "date": "2000-01-01", "sales": 0.0, "credits": 0.0, "payments": 0.0, "invoice_count": 0,
    }


def test_summary_invalid_day_returns_400(client):
    response = client.get("/api/summary", params={"day": "2026-02-30"})

    assert response.status_code == 400
    assert response.json()["detail"] == "day must be a valid date in YYYY-MM-DD format."


def test_summary_delegates_to_db_with_requested_day(client, monkeypatch):
    calls = []

    def fake_summary(day=None, conn=None):
        calls.append(day)
        return {"date": "2026-03-04", "sales": 1.5, "credits": 2.0, "payments": 3.0, "invoice_count": 4}

    monkeypatch.setattr(db, "get_daily_summary", fake_summary)

    response = client.get("/api/summary", params={"day": "2026-03-04"})

    assert response.status_code == 200
    assert response.json() == {"date": "2026-03-04", "sales": 1.5, "credits": 2.0, "payments": 3.0, "invoice_count": 4}
    assert calls == ["2026-03-04"]


def test_summary_without_day_passes_none_to_db(client, monkeypatch):
    calls = []

    def fake_summary(day=None, conn=None):
        calls.append(day)
        return {"date": "2026-03-04", "sales": 0.0, "credits": 0.0, "payments": 0.0, "invoice_count": 0}

    monkeypatch.setattr(db, "get_daily_summary", fake_summary)

    assert client.get("/api/summary").status_code == 200
    assert calls == [None]


# --- Parse command delegation ---

def test_parse_command_daily_summary_uses_db_summary(client, monkeypatch):
    fake_parser = ModuleType("nlu_parser")
    fake_parser.parse_command = lambda text: SimpleNamespace(
        intent="daily_summary",
        entities=SimpleNamespace(model_dump=lambda exclude_none=True: {}),
        explanation="Summary requested.",
    )
    monkeypatch.setitem(sys.modules, "nlu_parser", fake_parser)

    seen = {}

    def fake_summary(day=None, conn=None):
        seen["day"] = day
        seen["conn"] = conn
        return {"date": "2026-03-04", "sales": 10.0, "credits": 2.5, "payments": 1.25, "invoice_count": 1}

    monkeypatch.setattr(db, "get_daily_summary", fake_summary)

    response = client.post("/api/parse-command", json={"text": "aaj ka summary"})

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["action_taken"] == "Today's sales: ₹10.00. Credits: ₹2.50. Payments: ₹1.25."
    assert seen["day"] is None
    assert seen["conn"] is not None
