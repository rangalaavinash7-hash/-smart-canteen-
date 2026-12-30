import sqlite3
import os
from pathlib import Path

DB_PATH = Path(os.getenv("SQLITE_PATH", Path(__file__).with_name("canteen.db")))


class DatabaseConfigurationError(RuntimeError):
    pass


class DatabaseUnavailableError(RuntimeError):
    pass


class _PostgresRow(dict):
    def __getitem__(self, key):
        if isinstance(key, int):
            key = tuple(self.keys())[key]
        return super().__getitem__(key)


class _PostgresResult:
    def __init__(self, cursor):
        self.cursor = cursor

    @property
    def rowcount(self):
        return self.cursor.rowcount

    def fetchone(self):
        row = self.cursor.fetchone()
        return _PostgresRow(row) if row is not None else None

    def fetchall(self):
        return [_PostgresRow(row) for row in self.cursor.fetchall()]


class _PostgresConnection:
    def __init__(self, connection, psycopg):
        self.connection = connection
        self.psycopg = psycopg

    def execute(self, statement, parameters=()):
        try:
            cursor = self.connection.execute(statement.replace("?", "%s"), parameters)
        except self.psycopg.Error as exc:
            raise DatabaseUnavailableError("Persistent database query failed") from exc
        return _PostgresResult(cursor)

    def commit(self):
        try:
            self.connection.commit()
        except self.psycopg.Error as exc:
            raise DatabaseUnavailableError("Persistent database commit failed") from exc

    def close(self):
        self.connection.close()

CATEGORIES = [
    "Breakfast / Tiffin",
    "Lunch",
    "Water Bottles",
    "Fried Rice",
    "Noodles",
    "Biryanis",
    "Evening Snacks",
]

SLOTS = [
    "08:30 AM – 09:00 AM",
    "10:30 AM – 10:45 AM",
    "12:00 PM – 12:15 PM",
    "12:15 PM – 12:30 PM",
    "12:30 PM – 12:45 PM",
    "12:45 PM – 01:00 PM",
    "01:00 PM – 01:15 PM",
    "03:30 PM – 04:00 PM",
]

BREAKFAST = [
    ("Tea", 10), ("Coffee", 20), ("Idli (4 Pieces)", 30),
    ("Bajji (4 Pieces)", 30), ("Idli (2) + Bajji (2)", 30),
    ("Single Poori", 20), ("Plate Poori", 40),
    ("Single Poori + Bajji (2 Pieces)", 30), ("Plain Dosa", 35),
    ("Onion Dosa", 40), ("Masala Dosa", 40), ("Double Egg Dosa", 50),
]

MENU = {
    "Breakfast / Tiffin": BREAKFAST,
    "Lunch": [
        ("Gobi Manchurian", 100), ("Chilli Paneer", 120),
        ("Chilli Chicken", 120), ("Chicken Manchurian", 120),
        ("Chicken Lollipop (4 Pieces)", 120), ("Chicken Wings (8 Pieces)", 100),
        ("Chicken 65", 150),
    ],
    "Fried Rice": [
        ("Veg Fried Rice", 100), ("Gobi Rice", 100),
        ("Chilli Paneer Fried Rice", 120), ("Egg Fried Rice", 90),
        ("Chicken Fried Rice", 100), ("Special Chicken Fried Rice", 150),
        ("Double Egg Double Chicken Fried Rice", 130),
    ],
    "Noodles": [
        ("Veg Noodles", 100), ("Gobi Noodles", 100),
        ("Chilli Paneer Noodles", 120), ("Egg Noodles", 90),
        ("Chicken Noodles", 100), ("Special Chicken Noodles", 150),
        ("Double Egg Double Chicken Noodles", 130),
    ],
    "Biryanis": [
        ("Paneer Biryani", 120), ("Chicken Dum Biryani (Single)", 100),
        ("Double Dum Biryani", 130), ("Chicken Fry Piece Biryani", 130),
        ("Chicken Lollipop Biryani", 130), ("Special Biryani", 180),
        ("Moghlai Biryani", 130),
    ],
    "Evening Snacks": [("Chitti Bajjilu", 20)],
    "Water Bottles": [("Bisleri (1L)", 20), ("Kinley (1L)", 25)],
}

IMAGES = {
    "Tea": "https://images.unsplash.com/photo-1544787219-7f47ccb76574?auto=format&fit=crop&w=900&q=85",
    "Coffee": "https://images.unsplash.com/photo-1495474472287-4d71bcdd2085?auto=format&fit=crop&w=900&q=85",
    "Idli (4 Pieces)": "https://images.unsplash.com/photo-1589301760014-d929f3979dbc?auto=format&fit=crop&w=900&q=85",
    "Bajji (4 Pieces)": "https://images.unsplash.com/photo-1601050690597-df0568f70950?auto=format&fit=crop&w=900&q=85",
    "Idli (2) + Bajji (2)": "https://images.unsplash.com/photo-1589301760014-d929f3979dbc?auto=format&fit=crop&w=900&q=85",
    "Single Poori": "https://images.unsplash.com/photo-1606491956689-2ea866880c84?auto=format&fit=crop&w=900&q=85",
    "Plate Poori": "https://images.unsplash.com/photo-1606491956689-2ea866880c84?auto=format&fit=crop&w=900&q=85",
    "Single Poori + Bajji (2 Pieces)": "https://images.unsplash.com/photo-1606491956689-2ea866880c84?auto=format&fit=crop&w=900&q=85",
    "Plain Dosa": "https://images.unsplash.com/photo-1668236543090-82eba5ee5976?auto=format&fit=crop&w=900&q=85",
    "Onion Dosa": "https://images.unsplash.com/photo-1668236543090-82eba5ee5976?auto=format&fit=crop&w=900&q=85",
    "Masala Dosa": "https://images.unsplash.com/photo-1668236543090-82eba5ee5976?auto=format&fit=crop&w=900&q=85",
    "Double Egg Dosa": "https://images.unsplash.com/photo-1668236543090-82eba5ee5976?auto=format&fit=crop&w=900&q=85",
    "Chicken Dum Biryani (Single)": "https://images.unsplash.com/photo-1563379926898-05f4575a45d8?auto=format&fit=crop&w=900&q=85",
    "Veg Fried Rice": "https://images.unsplash.com/photo-1603133872878-684f208fb84b?auto=format&fit=crop&w=900&q=85",
    "Chicken Fried Rice": "https://images.unsplash.com/photo-1603133872878-684f208fb84b?auto=format&fit=crop&w=900&q=85",
    "Veg Noodles": "https://images.unsplash.com/photo-1569718212165-3a8278d5f624?auto=format&fit=crop&w=900&q=85",
    "Chicken Noodles": "https://images.unsplash.com/photo-1569718212165-3a8278d5f624?auto=format&fit=crop&w=900&q=85",
    "Bisleri (1L)": "https://images.unsplash.com/photo-1523362628745-0c100150b504?auto=format&fit=crop&w=900&q=85",
    "Kinley (1L)": "https://images.unsplash.com/photo-1523362628745-0c100150b504?auto=format&fit=crop&w=900&q=85",
}


def get_db():
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as exc:
            raise DatabaseConfigurationError(
                "Install the psycopg[binary] dependency to use DATABASE_URL"
            ) from exc
        try:
            connection = psycopg.connect(
                database_url,
                row_factory=dict_row,
                connect_timeout=5,
            )
        except psycopg.Error as exc:
            raise DatabaseUnavailableError("Could not connect to DATABASE_URL") from exc
        return _PostgresConnection(connection, psycopg)
    if os.getenv("VERCEL"):
        raise DatabaseConfigurationError(
            "Set DATABASE_URL to a persistent PostgreSQL database in Vercel."
        )
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = get_db()
    schema = """
    CREATE TABLE IF NOT EXISTS menu_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT UNIQUE NOT NULL,
        category TEXT NOT NULL,
        description TEXT,
        image TEXT,
        normal_price INTEGER NOT NULL,
        parcel_available INTEGER NOT NULL DEFAULT 0,
        parcel_price INTEGER,
        available INTEGER NOT NULL DEFAULT 1,
        admin_note TEXT
    );
    CREATE TABLE IF NOT EXISTS orders (
        id TEXT PRIMARY KEY,
        student_name TEXT NOT NULL,
        roll_number TEXT NOT NULL,
        department TEXT NOT NULL,
        class_section TEXT NOT NULL,
        contact_number TEXT NOT NULL,
        group_order INTEGER NOT NULL DEFAULT 0,
        group_label TEXT,
        pickup_date TEXT NOT NULL,
        pickup_slot TEXT NOT NULL,
        subtotal INTEGER NOT NULL,
        parcel_charges INTEGER NOT NULL DEFAULT 0,
        total INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'PENDING',
        payment_status TEXT NOT NULL DEFAULT 'PENDING',
        payment_method TEXT NOT NULL DEFAULT 'UPI',
        payment_reference TEXT,
        gateway_order_id TEXT,
        gateway_payment_id TEXT,
        idempotency_key TEXT,
        admin_sms_status TEXT NOT NULL DEFAULT 'NOT_SENT',
        customer_sms_status TEXT NOT NULL DEFAULT 'NOT_SENT',
        qr_reference TEXT,
        whatsapp_status TEXT DEFAULT 'NOT_SENT',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS order_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id TEXT NOT NULL,
        item_name TEXT NOT NULL,
        category TEXT NOT NULL,
        quantity INTEGER NOT NULL,
        selection TEXT NOT NULL DEFAULT 'Normal',
        unit_price INTEGER NOT NULL,
        item_total INTEGER NOT NULL,
        FOREIGN KEY(order_id) REFERENCES orders(id)
    );
    CREATE TABLE IF NOT EXISTS slot_reservations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        pickup_date TEXT NOT NULL,
        pickup_slot TEXT NOT NULL,
        order_id TEXT,
        UNIQUE(pickup_date, pickup_slot, order_id)
    );
    CREATE TABLE IF NOT EXISTS notification_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id TEXT NOT NULL,
        status TEXT NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0,
        response TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS payment_attempts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id TEXT NOT NULL,
        gateway_order_id TEXT UNIQUE,
        gateway_payment_id TEXT UNIQUE,
        amount INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'PENDING',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS notification_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id TEXT NOT NULL,
        event_type TEXT NOT NULL,
        recipient TEXT NOT NULL,
        status TEXT NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 1,
        provider_message_id TEXT,
        response TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(order_id, event_type)
    );
    CREATE TABLE IF NOT EXISTS webhook_events (
        event_id TEXT PRIMARY KEY,
        event_type TEXT NOT NULL,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    """
    is_postgres = isinstance(conn, _PostgresConnection)
    try:
        statements = [statement.strip() for statement in schema.split(";") if statement.strip()]
        for statement in statements:
            if is_postgres:
                statement = statement.replace(
                    "INTEGER PRIMARY KEY AUTOINCREMENT",
                    "BIGSERIAL PRIMARY KEY",
                )
            conn.execute(statement)

        if is_postgres:
            columns = {
                row["column_name"]
                for row in conn.execute(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = current_schema() AND table_name = 'orders'"
                ).fetchall()
            }
        else:
            columns = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(orders)").fetchall()
            }
        migrations = {
            "payment_status": "TEXT NOT NULL DEFAULT 'PENDING'",
            "payment_method": "TEXT NOT NULL DEFAULT 'UPI'",
            "gateway_order_id": "TEXT",
            "gateway_payment_id": "TEXT",
            "idempotency_key": "TEXT",
            "admin_sms_status": "TEXT NOT NULL DEFAULT 'NOT_SENT'",
            "customer_sms_status": "TEXT NOT NULL DEFAULT 'NOT_SENT'",
        }
        for column, definition in migrations.items():
            if column not in columns:
                if is_postgres:
                    conn.execute(
                        f"ALTER TABLE orders ADD COLUMN IF NOT EXISTS {column} {definition}"
                    )
                else:
                    conn.execute(f"ALTER TABLE orders ADD COLUMN {column} {definition}")
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS orders_idempotency_key "
            "ON orders (idempotency_key)"
        )
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS orders_gateway_order_id "
            "ON orders (gateway_order_id)"
        )

        count = conn.execute("SELECT COUNT(*) AS count FROM menu_items").fetchone()["count"]
        if count == 0:
            fallback = "https://images.unsplash.com/photo-1547592180-85f173990554?auto=format&fit=crop&w=900&q=85"
            for category, items in MENU.items():
                for name, price in items:
                    parcel_available = 1 if category == "Breakfast / Tiffin" else 0
                    conn.execute(
                        "INSERT INTO menu_items (name, category, description, image, normal_price, parcel_available, parcel_price, admin_note) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            name,
                            category,
                            f"Freshly prepared {name}.",
                            IMAGES.get(name, fallback),
                            price,
                            parcel_available,
                            price + 20 if parcel_available else None,
                            "Supplied normal price: Rs.180; original parcel note was Rs.150. Confirm before changing." if name == "Special Biryani" else None,
                        ),
                    )
        conn.commit()
    finally:
        conn.close()
