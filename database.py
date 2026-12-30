import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).with_name("canteen.db")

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
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = get_db()
    conn.executescript("""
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
        payment_reference TEXT,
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
    """)
    count = conn.execute("SELECT COUNT(*) FROM menu_items").fetchone()[0]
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
    conn.close()
