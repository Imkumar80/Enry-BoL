import pytest

import db


@pytest.fixture
def database(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "billing.sqlite3"))
    db.init_db()
    return db.DB_PATH


def test_cart_sessions_order_and_current_prices(database):
    db.create_or_reset_cart("one", "Asha")
    db.add_cart_item("one", "Surf Excel", 2)
    db.add_cart_item("one", "Maggi Noodles", 3)
    db.add_cart_item("one", "Surf Excel", 1)
    db.add_cart_item("two", "Maggi Noodles", 1)

    cart = db.get_cart("one")
    assert cart == {
        "session_id": "one", "customer_name": "Asha",
        "items": [
            {"product_name": "Surf Excel", "quantity": 3.0, "unit": "kg", "price": 120.0, "total": 360.0},
            {"product_name": "Maggi Noodles", "quantity": 3.0, "unit": "packet", "price": 14.0, "total": 42.0},
        ], "total": 402.0,
    }
    assert db.get_cart("two")["total"] == 14
    assert db.get_cart("missing") == {"session_id": "missing", "customer_name": "Walk-in Customer", "items": [], "total": 0}
    conn = db.get_db_connection()
    conn.execute("UPDATE inventory SET price = 125 WHERE name = 'Surf Excel'")
    conn.commit()
    conn.close()
    assert db.get_cart("one")["items"][0]["price"] == 125


def test_invalid_add_remove_and_reset_leave_cart_sound(database):
    db.add_cart_item("s", "Maggi Noodles", 2)
    original = db.get_cart("s")
    for product, qty in [("unknown", 1), ("Maggi Noodles", 0), ("Maggi Noodles", float("inf")), ("Maggi Noodles", 99)]:
        with pytest.raises(ValueError):
            db.add_cart_item("s", product, qty)
        assert db.get_cart("s") == original
    with pytest.raises(ValueError):
        db.remove_cart_item("s", "Amul Milk")
    assert db.get_cart("s") == original
    assert db.create_or_reset_cart("s", "Nina")["items"] == []
    assert db.get_cart("s")["customer_name"] == "Nina"


def test_checkout_uses_invoice_and_is_atomic_on_oversell(database):
    db.create_or_reset_cart("checkout", "Ravi")
    db.add_cart_item("checkout", "Maggi Noodles", 2)
    cart = db.get_cart("checkout")
    conn = db.get_db_connection()
    conn.execute("UPDATE inventory SET stock = 1 WHERE name = 'Maggi Noodles'")
    conn.commit()
    conn.close()
    with pytest.raises(ValueError):
        db.checkout_cart("checkout")
    assert db.get_cart("checkout") == cart
    assert db.list_invoices() == []

    conn = db.get_db_connection()
    conn.execute("UPDATE inventory SET stock = 10 WHERE name = 'Maggi Noodles'")
    conn.commit()
    conn.close()
    result = db.checkout_cart("checkout")
    invoice = db.get_invoice(result["invoice_id"])
    assert result == {"invoice_id": invoice["id"], "total": 28.0}
    assert invoice["customer_name"] == "Ravi"
    assert invoice["items"] == [{"product_name": "Maggi Noodles", "quantity": 2.0, "price": 14.0, "total": 28.0}]
    assert db.get_cart("checkout")["items"] == []
    assert db.get_all_inventory()[0]["stock"] == 8


def test_passed_connection_is_reused_without_commit(database):
    conn = db.get_db_connection()
    db.add_cart_item("uncommitted", "Maggi Noodles", 1, conn=conn)
    assert conn.in_transaction
    assert db.get_cart("uncommitted", conn=conn)["total"] == 14
    conn.rollback()
    assert db.get_cart("uncommitted")["items"] == []
    conn.close()


def test_init_db_is_safe_for_an_existing_database(database):
    db.create_or_reset_cart("kept", "Existing")
    db.add_cart_item("kept", "Chini", 1)
    db.init_db()
    assert db.get_cart("kept")["customer_name"] == "Existing"
    assert db.get_cart("kept")["items"][0]["product_name"] == "Chini"
    assert len(db.get_all_inventory()) >= 5

