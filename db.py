import sqlite3
import os
import math
import time as localtime
from datetime import date, datetime, time, timedelta, timezone
from contextlib import closing

DB_PATH = os.path.join(os.path.dirname(__file__), "enry.db")

def get_db_connection():
    """Returns a connection to the SQLite database."""
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def get_db():
    """FastAPI dependency to yield a database connection.

    Auto-commits on successful request completion and rolls back on
    error, so route handlers don't need to remember to call
    conn.commit() themselves (several previously didn't, which meant
    khata credit/payment, voice-driven stock updates, and checkout
    invoices were silently lost as soon as the connection closed).
    """
    conn = get_db_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def init_db():
    """Initializes the database schema and seeds it with default data."""
    with closing(get_db_connection()) as conn:
        with conn:
            cursor = conn.cursor()

            # Create tables
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS customers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                phone TEXT,
                balance REAL DEFAULT 0.0
            );
            """)

            cursor.execute("""
            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER NOT NULL,
                type TEXT CHECK(type IN ('credit', 'payment')) NOT NULL,
                amount REAL NOT NULL,
                description TEXT,
                timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (customer_id) REFERENCES customers(id)
            );
            """)

            cursor.execute("""
            CREATE TABLE IF NOT EXISTS inventory (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                price REAL NOT NULL,
                stock REAL NOT NULL,
                unit TEXT NOT NULL
            );
            """)

            cursor.execute("""
            CREATE TABLE IF NOT EXISTS invoices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_name TEXT,
                total_amount REAL NOT NULL,
                timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
            );
            """)

            cursor.execute("""
            CREATE TABLE IF NOT EXISTS invoice_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                invoice_id INTEGER NOT NULL,
                product_name TEXT NOT NULL,
                quantity REAL NOT NULL,
                price REAL NOT NULL,
                total REAL NOT NULL,
                FOREIGN KEY (invoice_id) REFERENCES invoices(id)
            );
            """)

            cursor.execute("""
            CREATE TABLE IF NOT EXISTS carts (
                session_id TEXT PRIMARY KEY,
                customer_name TEXT NOT NULL DEFAULT 'Walk-in Customer'
            );
            """)
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS cart_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                product_name TEXT NOT NULL,
                quantity REAL NOT NULL,
                FOREIGN KEY (session_id) REFERENCES carts(session_id) ON DELETE CASCADE,
                UNIQUE (session_id, product_name)
            );
            """)

            # Seed Default Customers
            default_customers = [
                ("Ramesh", "9876543210", 350.00),
                ("Suresh", "9876543211", 0.00),
                ("Pinky", "9876543212", 120.50)
            ]
            for name, phone, balance in default_customers:
                cursor.execute("""
                INSERT OR IGNORE INTO customers (name, phone, balance)
                VALUES (?, ?, ?);
                """, (name, phone, balance))

            # Seed Default Inventory items
            default_inventory = [
                ("Maggi Noodles", 14.00, 100.0, "packet"),
                ("Britannia Biscuit", 30.00, 50.0, "packet"),
                ("Surf Excel", 120.00, 25.0, "kg"),
                ("Amul Milk", 28.00, 40.0, "litre"),
                ("Chini", 44.00, 200.0, "kg")  # Sugar
            ]
            for name, price, stock, unit in default_inventory:
                cursor.execute("""
                INSERT OR IGNORE INTO inventory (name, price, stock, unit)
                VALUES (?, ?, ?, ?);
                """, (name, price, stock, unit))

    print("Database initialized successfully.")

# --- Database Helper Functions ---

def get_all_customers(conn=None):
    if conn:
        return [dict(row) for row in conn.execute("SELECT * FROM customers").fetchall()]
    with closing(get_db_connection()) as c:
        return [dict(row) for row in c.execute("SELECT * FROM customers").fetchall()]

def get_customer_by_name(name, conn=None):
    query = "SELECT * FROM customers WHERE LOWER(name) = LOWER(?)"
    if conn:
        customer = conn.execute(query, (name,)).fetchone()
        return dict(customer) if customer else None
    
    with closing(get_db_connection()) as c:
        customer = c.execute(query, (name,)).fetchone()
        return dict(customer) if customer else None

def get_all_inventory(conn=None):
    if conn:
        return [dict(row) for row in conn.execute("SELECT * FROM inventory").fetchall()]
    with closing(get_db_connection()) as c:
        return [dict(row) for row in c.execute("SELECT * FROM inventory").fetchall()]

def get_inventory_item_by_name(name, conn=None):
    query = "SELECT * FROM inventory WHERE name LIKE ? OR LOWER(name) = LOWER(?)"
    params = (f"%{name}%", name)
    if conn:
        item = conn.execute(query, params).fetchone()
        return dict(item) if item else None
    
    with closing(get_db_connection()) as c:
        item = c.execute(query, params).fetchone()
        return dict(item) if item else None

def update_stock(product_name, qty_change, conn=None):
    """Increments or decrements inventory stock."""
    # If connection passed, use it, else manage own connection
    if conn:
        item = get_inventory_item_by_name(product_name, conn)
        if not item:
            return False
        new_stock = item["stock"] + qty_change
        conn.execute("UPDATE inventory SET stock = ? WHERE id = ?", (new_stock, item["id"]))
        return True

    with closing(get_db_connection()) as c:
        item = get_inventory_item_by_name(product_name, c)
        if not item:
            return False
        with c:
            new_stock = item["stock"] + qty_change
            c.execute("UPDATE inventory SET stock = ? WHERE id = ?", (new_stock, item["id"]))
        return True

def record_khata_transaction(customer_name, action_type, amount, description="", conn=None):
    """Records a credit (udhaar) or payment transaction and updates customer balance."""
    def _execute(connection):
        customer = get_customer_by_name(customer_name, connection)
        if not customer:
            # Create customer if doesn't exist
            cursor = connection.cursor()
            cursor.execute("INSERT INTO customers (name, phone, balance) VALUES (?, '', 0.0)", (customer_name,))
            customer_id = cursor.lastrowid
            customer_balance = 0.0
        else:
            customer_id = customer["id"]
            customer_balance = customer["balance"]

        if action_type == "credit":
            new_balance = customer_balance + amount
        elif action_type == "payment":
            new_balance = max(0.0, customer_balance - amount)
        else:
            raise ValueError("Invalid transaction type. Must be 'credit' or 'payment'.")

        connection.execute("UPDATE customers SET balance = ? WHERE id = ?", (new_balance, customer_id))
        connection.execute("""
        INSERT INTO transactions (customer_id, type, amount, description)
        VALUES (?, ?, ?, ?)
        """, (customer_id, action_type, amount, description))
        return new_balance

    if conn:
        return _execute(conn)
    else:
        with closing(get_db_connection()) as c:
            with c:
                return _execute(c)

def create_invoice(customer_name, items_list, conn=None):
    """
    Creates an invoice and items. Deducts inventory stock.
    items_list format: [{"product_name": str, "quantity": float}]
    """
    def _execute(connection):
        cursor = connection.cursor()
        total_amount = 0.0
        valid_items = []
        quantities_by_item = {}

        for item in items_list:
            product_name = item["product_name"]
            db_item = get_inventory_item_by_name(product_name, connection)
            if not db_item:
                raise ValueError(f"Product '{product_name}' not found.")
            
            qty = item["quantity"]
            try:
                valid_quantity = math.isfinite(qty) and qty > 0
            except (TypeError, ValueError, OverflowError):
                valid_quantity = False
            if not valid_quantity:
                raise ValueError(f"Quantity for product '{product_name}' must be a finite number greater than 0.")

            price = db_item["price"]
            item_total = price * qty
            total_amount += item_total

            accumulated = quantities_by_item.setdefault(db_item["id"], {
                "name": db_item["name"],
                "requested": 0,
                "available": db_item["stock"],
            })
            accumulated["requested"] += qty
            
            valid_items.append({
                "name": db_item["name"],
                "qty": qty,
                "price": price,
                "total": item_total,
                "id": db_item["id"],
                "current_stock": db_item["stock"]
            })

        for accumulated in quantities_by_item.values():
            if accumulated["requested"] > accumulated["available"]:
                raise ValueError(
                    f"Insufficient stock for product '{accumulated['name']}': "
                    f"requested {accumulated['requested']}, available {accumulated['available']}."
                )

        if not valid_items:
            return None

        cursor.execute("INSERT INTO invoices (customer_name, total_amount) VALUES (?, ?)", (customer_name, total_amount))
        invoice_id = cursor.lastrowid

        for item in valid_items:
            cursor.execute("""
            INSERT INTO invoice_items (invoice_id, product_name, quantity, price, total)
            VALUES (?, ?, ?, ?, ?)
            """, (invoice_id, item["name"], item["qty"], item["price"], item["total"]))
            
        for item_id, accumulated in quantities_by_item.items():
            new_stock = accumulated["available"] - accumulated["requested"]
            cursor.execute("UPDATE inventory SET stock = ? WHERE id = ?", (new_stock, item_id))

        return invoice_id

    if conn:
        return _execute(conn)
    else:
        with closing(get_db_connection()) as c:
            with c:
                return _execute(c)

def get_all_transactions(conn=None):
    query = """
    SELECT t.*, c.name as customer_name 
    FROM transactions t
    JOIN customers c ON t.customer_id = c.id
    ORDER BY t.timestamp DESC
    """
    if conn:
        return [dict(row) for row in conn.execute(query).fetchall()]
    with closing(get_db_connection()) as c:
        return [dict(row) for row in c.execute(query).fetchall()]


def _with_connection(conn, operation, *, commit=True):
    """Run an operation with a caller-owned or short-lived connection."""
    if conn is not None:
        return operation(conn)
    with closing(get_db_connection()) as owned:
        try:
            result = operation(owned)
            if commit:
                owned.commit()
            return result
        except Exception:
            if commit:
                owned.rollback()
            raise


def get_cart(session_id, conn=None):
    def _get(connection):
        row = connection.execute(
            "SELECT customer_name FROM carts WHERE session_id = ?", (str(session_id),)
        ).fetchone()
        customer_name = row["customer_name"] if row else "Walk-in Customer"
        rows = connection.execute("""
            SELECT ci.product_name, ci.quantity, i.unit, i.price
            FROM cart_items ci
            JOIN inventory i ON LOWER(i.name) = LOWER(ci.product_name)
            WHERE ci.session_id = ? ORDER BY ci.id
        """, (str(session_id),)).fetchall()
        items = [{
            "product_name": r["product_name"], "quantity": r["quantity"],
            "unit": r["unit"], "price": r["price"], "total": r["price"] * r["quantity"]
        } for r in rows]
        return {"session_id": str(session_id), "customer_name": customer_name,
                "items": items, "total": sum((item["total"] for item in items), 0.0)}
    return _with_connection(conn, _get)


def create_or_reset_cart(session_id, customer_name="Walk-in Customer", conn=None):
    def _reset(connection):
        sid = str(session_id)
        connection.execute("INSERT INTO carts (session_id, customer_name) VALUES (?, ?) "
                           "ON CONFLICT(session_id) DO UPDATE SET customer_name=excluded.customer_name",
                           (sid, customer_name))
        connection.execute("DELETE FROM cart_items WHERE session_id = ?", (sid,))
        return get_cart(sid, connection)
    return _with_connection(conn, _reset, commit=True)


def add_cart_item(session_id, product_name, quantity, conn=None):
    def _add(connection):
        try:
            qty = float(quantity)
            valid = math.isfinite(qty) and qty > 0
        except (TypeError, ValueError, OverflowError):
            valid = False
            qty = 0
        if not valid:
            raise ValueError(f"Quantity for product '{product_name}' must be a finite number greater than 0.")
        item = get_inventory_item_by_name(product_name, connection)
        if not item:
            raise ValueError(f"Product '{product_name}' not found.")
        sid = str(session_id)
        existing = connection.execute(
            "SELECT quantity FROM cart_items WHERE session_id = ? AND LOWER(product_name) = LOWER(?)",
            (sid, item["name"])
        ).fetchone()
        requested = qty + (existing["quantity"] if existing else 0)
        if requested > item["stock"]:
            raise ValueError(f"Insufficient stock for product '{item['name']}': requested {requested}, available {item['stock']}.")
        connection.execute("INSERT OR IGNORE INTO carts (session_id, customer_name) VALUES (?, 'Walk-in Customer')", (sid,))
        if existing:
            connection.execute("UPDATE cart_items SET quantity = ? WHERE session_id = ? AND LOWER(product_name) = LOWER(?)",
                               (requested, sid, item["name"]))
        else:
            connection.execute("INSERT INTO cart_items (session_id, product_name, quantity) VALUES (?, ?, ?)",
                               (sid, item["name"], qty))
        return get_cart(sid, connection)
    return _with_connection(conn, _add, commit=True)


def remove_cart_item(session_id, product_name, conn=None):
    def _remove(connection):
        sid = str(session_id)
        cursor = connection.execute("DELETE FROM cart_items WHERE session_id = ? AND LOWER(product_name) = LOWER(?)",
                                    (sid, product_name))
        if cursor.rowcount == 0:
            raise ValueError(f"Product '{product_name}' is not in the cart.")
        return get_cart(sid, connection)
    return _with_connection(conn, _remove, commit=True)


def checkout_cart(session_id, conn=None):
    def _checkout(connection):
        sid = str(session_id)
        cart = get_cart(sid, connection)
        if not cart["items"]:
            raise ValueError("Cart is empty.")
        invoice_id = create_invoice(cart["customer_name"], [
            {"product_name": item["product_name"], "quantity": item["quantity"]}
            for item in cart["items"]
        ], connection)
        if invoice_id is None:
            raise ValueError("Cart is empty.")
        connection.execute("DELETE FROM cart_items WHERE session_id = ?", (sid,))
        return {"invoice_id": invoice_id, "total": cart["total"]}
    return _with_connection(conn, _checkout, commit=True)


def get_invoice(invoice_id, conn=None):
    def _get(connection):
        row = connection.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
        if not row:
            return None
        items = connection.execute("SELECT product_name, quantity, price, total FROM invoice_items WHERE invoice_id = ? ORDER BY id",
                                   (invoice_id,)).fetchall()
        result = dict(row)
        result["items"] = [dict(item) for item in items]
        return result
    return _with_connection(conn, _get)


def list_invoices(limit=50, conn=None):
    return _with_connection(conn, lambda connection: [dict(row) for row in connection.execute(
        "SELECT * FROM invoices ORDER BY timestamp DESC, id DESC LIMIT ?", (limit,)).fetchall()])


def get_low_stock(threshold=10, conn=None):
    return _with_connection(conn, lambda connection: [dict(row) for row in connection.execute(
        "SELECT * FROM inventory WHERE stock <= ? ORDER BY stock ASC, name ASC", (threshold,)).fetchall()])


def get_daily_summary(day=None, conn=None):
    if day is None:
        local_day = datetime.now().astimezone().date()
    elif isinstance(day, datetime):
        local_day = day.date()
    elif isinstance(day, date):
        local_day = day
    else:
        try:
            local_day = date.fromisoformat(str(day))
        except (TypeError, ValueError):
            raise ValueError("day must be a valid date in YYYY-MM-DD format.")
    if not isinstance(day, (type(None), date)) and not isinstance(day, datetime) and local_day.isoformat() != str(day):
        raise ValueError("day must be a valid date in YYYY-MM-DD format.")

    # mktime resolves the machine's local zone for each date separately, so
    # daylight saving transitions cannot leak into the following day's bound.
    start_epoch = localtime.mktime(datetime.combine(local_day, time.min).timetuple())
    end_epoch = localtime.mktime(datetime.combine(local_day + timedelta(days=1), time.min).timetuple())
    start_utc = datetime.fromtimestamp(start_epoch, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    end_utc = datetime.fromtimestamp(end_epoch, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    def _summary(connection):
        sales = connection.execute("SELECT COALESCE(SUM(total_amount), 0) AS amount, COUNT(*) AS count FROM invoices WHERE timestamp >= ? AND timestamp < ?",
                                   (start_utc, end_utc)).fetchone()
        transactions = connection.execute("SELECT type, COALESCE(SUM(amount), 0) AS amount FROM transactions WHERE timestamp >= ? AND timestamp < ? GROUP BY type",
                                          (start_utc, end_utc)).fetchall()
        amounts = {row["type"]: row["amount"] for row in transactions}
        return {"date": local_day.isoformat(), "sales": float(sales["amount"]),
                "credits": float(amounts.get("credit", 0.0)), "payments": float(amounts.get("payment", 0.0)),
                "invoice_count": sales["count"]}
    return _with_connection(conn, _summary)

if __name__ == "__main__":
    init_db()
