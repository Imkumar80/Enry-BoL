import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor

import db


def _prepare_two_carts():
    db.create_or_reset_cart("checkout-a")
    db.add_cart_item("checkout-a", "Widget", 20)
    db.create_or_reset_cart("checkout-b")
    db.add_cart_item("checkout-b", "Widget", 20)


def test_competing_checkouts_serialize_before_reading_stock(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "billing.db"))
    db.init_db()
    with db.get_db_connection() as conn:
        conn.execute(
            "INSERT INTO inventory (name, price, stock, unit) VALUES (?, ?, ?, ?)",
            ("Widget", 2.5, 25, "unit"),
        )

    for round_number in range(5):
        with db.get_db_connection() as conn:
            conn.execute("UPDATE inventory SET stock = 25 WHERE name = 'Widget'")
        _prepare_two_carts()
        barrier = threading.Barrier(2)

        def checkout(session_id):
            barrier.wait()
            try:
                return ("success", db.checkout_cart(session_id))
            except ValueError as exc:
                return ("error", str(exc))

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(checkout, ("checkout-a", "checkout-b")))

        assert [kind for kind, _ in results].count("success") == 1, round_number
        errors = [value for kind, value in results if kind == "error"]
        assert len(errors) == 1
        assert errors[0] == (
            "Insufficient stock for product 'Widget': requested 20.0, available 5.0."
        )
        with db.get_db_connection() as conn:
            stock = conn.execute(
                "SELECT stock FROM inventory WHERE name = 'Widget'"
            ).fetchone()[0]
            invoice_count = conn.execute("SELECT COUNT(*) FROM invoices").fetchone()[0]
        assert stock == 5
        assert invoice_count == round_number + 1


def test_idle_passed_connection_gets_write_transaction_without_helper_commit(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "billing.db"))
    db.init_db()
    with db.get_db_connection() as setup:
        setup.execute(
            "INSERT INTO inventory (name, price, stock, unit) VALUES (?, ?, ?, ?)",
            ("Widget", 2.5, 25, "unit"),
        )

    conn = sqlite3.connect(db.DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        assert not conn.in_transaction
        assert db.update_stock("Widget", -3, conn) is True
        assert conn.in_transaction
        with db.get_db_connection() as observer:
            visible_stock = observer.execute(
                "SELECT stock FROM inventory WHERE name = 'Widget'"
            ).fetchone()[0]
        assert visible_stock == 25

        conn.commit()
        with db.get_db_connection() as observer:
            committed_stock = observer.execute(
                "SELECT stock FROM inventory WHERE name = 'Widget'"
            ).fetchone()[0]
        assert committed_stock == 22
    finally:
        conn.close()
