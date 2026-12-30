import os
import uuid
import io
import base64
import hmac
from urllib.parse import urlencode
from datetime import date

from flask import Flask, jsonify, render_template, request, session
import qrcode

from database import init_db, get_db, SLOTS
from services.payment_service import verify_webhook
from services.whatsapp_service import send_paid_order

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY") or os.urandom(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax")

init_db()

CART_KEY = "bvc_cart"


def cart():
    return session.setdefault(CART_KEY, [])


def calculate_cart(items):
    conn = get_db()
    subtotal = 0
    parcel_charges = 0
    safe_items = []
    for incoming in items:
        item = conn.execute("SELECT * FROM menu_items WHERE id = ? AND available = 1", (incoming.get("id"),)).fetchone()
        if not item:
            continue
        quantity = max(1, min(int(incoming.get("quantity", 1)), 20))
        selection = incoming.get("selection", "Normal")
        if item["category"] == "Breakfast / Tiffin":
            selection = "Parcel" if selection == "Parcel" else "Normal"
            unit_price = item["parcel_price"] if selection == "Parcel" else item["normal_price"]
            if selection == "Parcel":
                parcel_charges += 20 * quantity
        else:
            if selection not in (None, "", "Normal"):
                conn.close()
                raise ValueError("Parcel selection is not allowed for this category")
            selection = "Normal"
            unit_price = item["normal_price"]
        item_total = unit_price * quantity
        subtotal += item_total
        safe_items.append({
            "id": item["id"],
            "item_name": item["name"],
            "category": item["category"],
            "quantity": quantity,
            "selection": selection,
            "unit_price": unit_price,
            "item_total": item_total,
        })
    conn.close()
    return subtotal - parcel_charges, parcel_charges, subtotal, safe_items


def make_upi_payment_qr(total, order_id):
    upi_id = os.getenv("UPI_VPA", "Q454323053@ybl")
    payee = os.getenv("UPI_PAYEE_NAME", "BVC Smart Canteen")
    upi_uri = "upi://pay?" + urlencode({
        "pa": upi_id,
        "pn": payee,
        "am": f"{total:.2f}",
        "cu": "INR",
        "tn": f"BVC Canteen Order {order_id}",
    })
    image = qrcode.make(upi_uri)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    qr_data = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
    return upi_id, upi_uri, qr_data


def admin_is_authenticated():
    return bool(session.get("admin_authenticated"))


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/cart")
def cart_page():
    return render_template("cart.html")


@app.route("/checkout")
def checkout_page():
    return render_template("checkout.html")


@app.route("/track")
@app.route("/track/<order_id>")
def track_page(order_id=None):
    return render_template("track_order.html", order_id=order_id)


@app.route("/admin")
def admin_page():
    return render_template("admin.html")


@app.route("/api/menu")
def api_menu():
    conn = get_db()
    rows = conn.execute("SELECT * FROM menu_items WHERE available = 1 ORDER BY id").fetchall()
    conn.close()
    return jsonify([dict(row) for row in rows])


@app.route("/api/cart", methods=["GET", "POST", "DELETE"])
def api_cart():
    if request.method == "DELETE":
        session[CART_KEY] = []
        return jsonify({"items": [], "subtotal": 0, "parcel_charges": 0, "total": 0, "count": 0})
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        items = data.get("items")
        if not isinstance(items, list):
            return jsonify({"error": "Invalid cart"}), 400
        try:
            subtotal, parcel_charges, total, safe_items = calculate_cart(items)
        except (ValueError, TypeError) as exc:
            return jsonify({"error": str(exc)}), 400
        session[CART_KEY] = [
            {"id": item["id"], "quantity": item["quantity"], "selection": item["selection"]}
            for item in safe_items
        ]
        return jsonify({
            "items": safe_items,
            "subtotal": subtotal,
            "parcel_charges": parcel_charges,
            "total": total,
            "count": sum(item["quantity"] for item in safe_items),
        })
    try:
        subtotal, parcel_charges, total, safe_items = calculate_cart(cart())
    except (ValueError, TypeError):
        safe_items, subtotal, parcel_charges, total = [], 0, 0, 0
    return jsonify({
        "items": safe_items,
        "subtotal": subtotal,
        "parcel_charges": parcel_charges,
        "total": total,
        "count": sum(item["quantity"] for item in safe_items),
    })


@app.route("/api/slots")
def api_slots():
    pickup_date = request.args.get("date", date.today().isoformat())
    conn = get_db()
    rows = conn.execute(
        "SELECT pickup_slot, COUNT(*) AS used FROM slot_reservations WHERE pickup_date = ? GROUP BY pickup_slot",
        (pickup_date,),
    ).fetchall()
    conn.close()
    used = {row["pickup_slot"]: row["used"] for row in rows}
    capacity = 25
    return jsonify([
        {
            "slot": slot,
            "remaining": max(0, capacity - used.get(slot, 0)),
            "available": used.get(slot, 0) < capacity,
        }
        for slot in SLOTS
    ])


@app.route("/api/checkout", methods=["POST"])
def api_checkout():
    data = request.get_json(silent=True) or {}
    required = ["student_name", "roll_number", "department", "class_section", "contact_number", "pickup_date", "pickup_slot"]
    if any(not str(data.get(field, "")).strip() for field in required):
        return jsonify({"error": "Please complete all required checkout fields"}), 400
    if data["pickup_slot"] not in SLOTS:
        return jsonify({"error": "Invalid pickup slot"}), 400
    if not data["pickup_date"]:
        return jsonify({"error": "Pickup date is required"}), 400
    try:
        subtotal, parcel_charges, total, items = calculate_cart(data.get("items") or cart())
    except (ValueError, TypeError) as exc:
        return jsonify({"error": str(exc)}), 400
    if not items:
        return jsonify({"error": "Your cart is empty"}), 400

    conn = get_db()
    used = conn.execute(
        "SELECT COUNT(*) FROM slot_reservations WHERE pickup_date = ? AND pickup_slot = ?",
        (data["pickup_date"], data["pickup_slot"]),
    ).fetchone()[0]
    if used >= 25:
        conn.close()
        return jsonify({"error": "This pickup slot is full"}), 409

    order_id = "BVC-" + uuid.uuid4().hex[:12].upper()
    qr_reference = "BVCQR-" + uuid.uuid4().hex.upper()
    status = "PENDING"
    conn.execute(
        """INSERT INTO orders
        (id, student_name, roll_number, department, class_section, contact_number, group_order, group_label,
         pickup_date, pickup_slot, subtotal, parcel_charges, total, status, qr_reference)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            order_id, data["student_name"].strip(), data["roll_number"].strip(),
            data["department"].strip(), data["class_section"].strip(),
            data["contact_number"].strip(), 1 if data.get("group_order") else 0,
            data.get("group_label", "").strip(), data["pickup_date"], data["pickup_slot"],
            subtotal, parcel_charges, total, status, qr_reference,
        ),
    )
    for item in items:
        conn.execute(
            "INSERT INTO order_items (order_id, item_name, category, quantity, selection, unit_price, item_total) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (order_id, item["item_name"], item["category"], item["quantity"], item["selection"], item["unit_price"], item["item_total"]),
        )
    conn.execute(
        "INSERT INTO slot_reservations (pickup_date, pickup_slot, order_id) VALUES (?, ?, ?)",
        (data["pickup_date"], data["pickup_slot"], order_id),
    )
    conn.commit()
    conn.close()

    upi_id, upi_uri, qr_data = make_upi_payment_qr(total, order_id)
    return jsonify({
        "order_id": order_id,
        "qr_reference": qr_reference,
        "total": total,
        "payment_status": "PENDING",
        "upi_id": upi_id,
        "upi_uri": upi_uri,
        "qr_data": qr_data,
        "phone_number": "8074024154",
        "address": "BVC Engineering College, Odalarevu, Main Canteen Block",
    })


@app.route("/api/payment/verify", methods=["POST"])
def payment_verify():
    return jsonify({
        "error": "UPI payment is not verified automatically. Canteen staff must confirm settlement."
    }), 409


@app.route("/api/payment/webhook", methods=["POST"])
def payment_webhook():
    signature = request.headers.get("X-Razorpay-Signature", "")
    if not verify_webhook(request.data, signature):
        return jsonify({"error": "Invalid webhook signature"}), 400
    return jsonify({"status": "received"}), 200


@app.route("/api/orders/<order_id>")
def get_order(order_id):
    conn = get_db()
    order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id.upper(),)).fetchone()
    if not order:
        conn.close()
        return jsonify({"error": "Order not found"}), 404
    items = conn.execute("SELECT * FROM order_items WHERE order_id = ?", (order_id.upper(),)).fetchall()
    conn.close()
    return jsonify({"order": dict(order), "items": [dict(row) for row in items]})


@app.route("/api/admin/orders")
def admin_orders():
    if not admin_is_authenticated():
        return jsonify({"error": "Admin login required"}), 401
    conn = get_db()
    orders = conn.execute("SELECT * FROM orders ORDER BY created_at DESC").fetchall()
    result = []
    for order in orders:
        items = conn.execute("SELECT * FROM order_items WHERE order_id = ?", (order["id"],)).fetchall()
        result.append({"order": dict(order), "items": [dict(row) for row in items]})
    conn.close()
    return jsonify(result)


@app.route("/api/admin/menu", methods=["POST"])
def admin_update_menu():
    if not admin_is_authenticated():
        return jsonify({"error": "Admin login required"}), 401
    data = request.get_json(silent=True) or {}
    if not data.get("id"):
        return jsonify({"error": "Menu item id required"}), 400
    conn = get_db()
    conn.execute(
        "UPDATE menu_items SET available = ?, admin_note = ? WHERE id = ?",
        (1 if data.get("available") else 0, data.get("admin_note", ""), data["id"]),
    )
    conn.commit()
    conn.close()
    return jsonify({"status": "updated"})


@app.route("/api/admin/orders/<order_id>/status", methods=["POST"])
def admin_order_status(order_id):
    if not admin_is_authenticated():
        return jsonify({"error": "Admin login required"}), 401
    data = request.get_json(silent=True) or {}
    status = data.get("status")
    allowed_statuses = {"PENDING", "PAID", "PREPARING", "READY", "COLLECTED"}
    if status not in allowed_statuses:
        return jsonify({"error": "Invalid order status"}), 400
    conn = get_db()
    order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id.upper(),)).fetchone()
    if not order:
        conn.close()
        return jsonify({"error": "Order not found"}), 404
    if status == "PAID" and not str(data.get("payment_reference", "")).strip():
        conn.close()
        return jsonify({"error": "Enter the verified UPI transaction reference before confirming payment"}), 400

    newly_paid = status == "PAID" and order["status"] != "PAID"
    if newly_paid:
        conn.execute(
            "UPDATE orders SET status = ?, payment_reference = ? WHERE id = ?",
            (status, data["payment_reference"].strip(), order_id.upper()),
        )
    else:
        conn.execute("UPDATE orders SET status = ? WHERE id = ?", (status, order_id.upper()))
    if newly_paid:
        attempts = conn.execute(
            "SELECT COUNT(*) FROM notification_history WHERE order_id = ?",
            (order_id.upper(),),
        ).fetchone()[0]
        if attempts == 0:
            updated = dict(conn.execute("SELECT * FROM orders WHERE id = ?", (order_id.upper(),)).fetchone())
            items = [dict(row) for row in conn.execute("SELECT * FROM order_items WHERE order_id = ?", (order_id.upper(),)).fetchall()]
            notification = send_paid_order(updated, items)
            conn.execute(
                "INSERT INTO notification_history (order_id, status, attempts, response) VALUES (?, ?, 1, ?)",
                (order_id.upper(), notification["status"], notification["message"]),
            )
            conn.execute("UPDATE orders SET whatsapp_status = ? WHERE id = ?", (notification["status"], order_id.upper()))
    conn.commit()
    conn.close()
    return jsonify({"status": "updated"})


@app.route("/api/admin/login", methods=["POST"])
def admin_login():
    admin_password = os.getenv("ADMIN_PASSWORD")
    if not admin_password:
        return jsonify({"error": "Set the ADMIN_PASSWORD environment variable before admin login"}), 503
    data = request.get_json(silent=True) or {}
    password = str(data.get("password", ""))
    if not hmac.compare_digest(password, admin_password):
        return jsonify({"error": "Incorrect admin password"}), 401
    session["admin_authenticated"] = True
    return jsonify({"status": "authenticated"})


@app.route("/api/admin/logout", methods=["POST"])
def admin_logout():
    session.pop("admin_authenticated", None)
    return jsonify({"status": "logged_out"})


@app.route("/receipt/<order_id>")
def receipt(order_id):
    conn = get_db()
    order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id.upper(),)).fetchone()
    if not order:
        conn.close()
        return "Order not found", 404
    items = conn.execute("SELECT * FROM order_items WHERE order_id = ?", (order_id.upper(),)).fetchall()
    conn.close()
    qr = qrcode.make(order["qr_reference"])
    buffer = io.BytesIO()
    qr.save(buffer, format="PNG")
    qr_data = base64.b64encode(buffer.getvalue()).decode()
    return render_template("receipt.html", order=dict(order), items=[dict(row) for row in items], qr_data=qr_data)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
