from datetime import date, datetime, time, timedelta, timezone
import time as localtime

import pytest

import db


@pytest.fixture
def database(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "reporting.sqlite3"))
    db.init_db()
    return db.DB_PATH


def test_invoice_and_stock_report_shapes_and_order(database):
    first = db.create_invoice("First", [{"product_name": "Maggi Noodles", "quantity": 1}])
    second = db.create_invoice("Second", [{"product_name": "Amul Milk", "quantity": 2}])
    detail = db.get_invoice(first)
    assert set(detail) == {"id", "customer_name", "total_amount", "timestamp", "items"}
    assert detail["items"] == [{"product_name": "Maggi Noodles", "quantity": 1.0, "price": 14.0, "total": 14.0}]
    assert db.get_invoice(-1) is None
    assert [row["id"] for row in db.list_invoices(limit=1)] == [second]
    assert "items" not in db.list_invoices()[0]

    conn = db.get_db_connection()
    conn.execute("UPDATE inventory SET stock = 4 WHERE name = 'Maggi Noodles'")
    conn.execute("UPDATE inventory SET stock = 4 WHERE name = 'Amul Milk'")
    conn.execute("UPDATE inventory SET stock = 2 WHERE name = 'Chini'")
    conn.commit()
    conn.close()
    rows = db.get_low_stock(4)
    assert [row["name"] for row in rows] == ["Chini", "Amul Milk", "Maggi Noodles"]
    assert all(set(row) == {"id", "name", "price", "stock", "unit"} for row in rows)


def test_daily_summary_uses_local_day_bounds_and_invalid_day(database):
    target = date(2024, 2, 29)
    start = datetime.fromtimestamp(localtime.mktime(datetime.combine(target, time.min).timetuple()), timezone.utc)
    end = datetime.fromtimestamp(localtime.mktime(datetime.combine(target + timedelta(days=1), time.min).timetuple()), timezone.utc)

    conn = db.get_db_connection()
    for stamp, customer, amount in [
        ((start - timedelta(seconds=1)).strftime("%Y-%m-%d %H:%M:%S"), "before", 1),
        (start.strftime("%Y-%m-%d %H:%M:%S"), "start", 20),
        ((end - timedelta(seconds=1)).strftime("%Y-%m-%d %H:%M:%S"), "last", 30),
        (end.strftime("%Y-%m-%d %H:%M:%S"), "after", 2),
    ]:
        conn.execute("INSERT INTO invoices (customer_name, total_amount, timestamp) VALUES (?, ?, ?)", (customer, amount, stamp))
    conn.execute("INSERT INTO customers (name) VALUES ('Report customer')")
    customer_id = conn.execute("SELECT id FROM customers WHERE name='Report customer'").fetchone()[0]
    conn.execute("INSERT INTO transactions (customer_id, type, amount, timestamp) VALUES (?, 'credit', 7, ?)", (customer_id, start.strftime("%Y-%m-%d %H:%M:%S")))
    conn.execute("INSERT INTO transactions (customer_id, type, amount, timestamp) VALUES (?, 'payment', 3, ?)", (customer_id, (end - timedelta(seconds=1)).strftime("%Y-%m-%d %H:%M:%S")))
    conn.commit()
    result = db.get_daily_summary(target.isoformat(), conn=conn)
    conn.close()
    assert result == {"date": target.isoformat(), "sales": 50.0, "credits": 7.0, "payments": 3.0, "invoice_count": 2}
    with pytest.raises(ValueError):
        db.get_daily_summary("2024-02-30")
    with pytest.raises(ValueError):
        db.get_daily_summary("tomorrow")

