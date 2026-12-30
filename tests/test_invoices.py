import importlib

import pytest

import db


@pytest.fixture
def invoice_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "invoices.db"))
    db.init_db()
    conn = db.get_db_connection()
    try:
        yield conn
    finally:
        conn.close()


def _counts_and_stock(conn, product="Maggi Noodles"):
    return (
        conn.execute("SELECT COUNT(*) FROM invoices").fetchone()[0],
        conn.execute("SELECT COUNT(*) FROM invoice_items").fetchone()[0],
        db.get_inventory_item_by_name(product, conn)["stock"],
    )


@pytest.mark.parametrize("quantity", [0, -1, float("nan"), float("inf"), -float("inf")])
def test_invalid_quantities_write_nothing(invoice_db, quantity):
    before = _counts_and_stock(invoice_db)

    with pytest.raises(ValueError, match="Maggi Noodles"):
        db.create_invoice("Customer", [{"product_name": "Maggi Noodles", "quantity": quantity}], invoice_db)

    assert _counts_and_stock(invoice_db) == before


def test_unknown_product_writes_nothing(invoice_db):
    before = _counts_and_stock(invoice_db)

    with pytest.raises(ValueError, match="Imaginary Product"):
        db.create_invoice("Customer", [{"product_name": "Imaginary Product", "quantity": 1}], invoice_db)

    assert _counts_and_stock(invoice_db) == before


def test_oversold_product_writes_nothing(invoice_db):
    invoice_db.execute("UPDATE inventory SET stock = 3 WHERE name = ?", ("Maggi Noodles",))
    before = _counts_and_stock(invoice_db)

    with pytest.raises(ValueError, match=r"Maggi Noodles.*requested 4.*available 3"):
        db.create_invoice("Customer", [{"product_name": "Maggi Noodles", "quantity": 4}], invoice_db)

    assert _counts_and_stock(invoice_db) == before


def test_repeated_product_lines_reduce_stock_by_sum(invoice_db):
    before_stock = db.get_inventory_item_by_name("Maggi Noodles", invoice_db)["stock"]

    invoice_id = db.create_invoice(
        "Customer",
        [
            {"product_name": "Maggi Noodles", "quantity": 2},
            {"product_name": "Maggi Noodles", "quantity": 3},
        ],
        invoice_db,
    )

    assert invoice_id is not None
    assert db.get_inventory_item_by_name("Maggi Noodles", invoice_db)["stock"] == before_stock - 5
    assert invoice_db.execute(
        "SELECT SUM(quantity) FROM invoice_items WHERE invoice_id = ?", (invoice_id,)
    ).fetchone()[0] == 5


def test_empty_items_return_none(invoice_db):
    assert db.create_invoice("Customer", [], invoice_db) is None


def test_checkout_returns_400_with_invoice_validation_reason(invoice_db, monkeypatch):
    # The fixture points DB_PATH at tmp_path before app's import-time init.
    app_module = importlib.import_module("app")
    request = app_module.CheckoutRequest(
        customer_name="Customer",
        items=[app_module.CheckoutItem(product_name="Unknown Product", quantity=1)],
    )

    with pytest.raises(app_module.HTTPException) as exc_info:
        app_module.checkout(request, invoice_db)

    assert exc_info.value.status_code == 400
    assert "Unknown Product" in exc_info.value.detail
