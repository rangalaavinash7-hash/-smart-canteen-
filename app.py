import os
import uuid
import io
import base64
from datetime import date

from flask import Flask, jsonify, render_template, request, session
import qrcode

from database import init_db, get_db, SLOTS
from services.payment_service import create_payment_order, verify_signature, verify_webhook
from services.whatsapp_service import send_paid_order

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "dev-only-change-this-secret")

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
    return subtotal, parcel_charges, subtotal, safe_items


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

    order_id = "BVC-" + uuid.uuid4().hex[:8].upper()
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

    payment = create_payment_order(total * 100, order_id)
    return jsonify({
        "order_id": order_id,
        "qr_reference": qr_reference,
        "total": total,
        "demo_mode": payment is None,
        "razorpay": payment,
        "key_id": os.getenv("RAZORPAY_KEY_ID"),
    })


@app.route("/api/payment/verify", methods=["POST"])
def payment_verify():
    data = request.get_json(silent=True) or {}
    order_id = data.get("order_id")
    conn = get_db()
    order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if not order:
        conn.close()
        return jsonify({"error": "Order not found"}), 404
    if os.getenv("RAZORPAY_KEY_ID") and os.getenv("RAZORPAY_KEY_SECRET"):
        valid = verify_signature(
            data.get("razorpay_order_id", ""),
            data.get("razorpay_payment_id", ""),
            data.get("razorpay_signature", ""),
        )
    else:
        valid = data.get("demo") is True
    if not valid:
        conn.close()
        return jsonify({"error": "Payment verification failed"}), 400
    if order["status"] != "PAID":
        payment_reference = data.get("razorpay_payment_id", "DEMO-PAYMENT")
        conn.execute(
            "UPDATE orders SET status = 'PAID', payment_reference = ? WHERE id = ?",
            (payment_reference, order_id),
        )
        conn.commit()
        updated = dict(conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone())
        items = [dict(row) for row in conn.execute("SELECT * FROM order_items WHERE order_id = ?", (order_id,)).fetchall()]
        notification = send_paid_order(updated, items)
        conn.execute(
            "INSERT INTO notification_history (order_id, status, attempts, response) VALUES (?, ?, 1, ?)",
            (order_id, notification["status"], notification["message"]),
        )
        conn.execute("UPDATE orders SET whatsapp_status = ? WHERE id = ?", (notification["status"], order_id))
        conn.commit()
    else:
        updated = dict(order)
        items = [dict(row) for row in conn.execute("SELECT * FROM order_items WHERE order_id = ?", (order_id,)).fetchall()]
    conn.close()
    session[CART_KEY] = []
    return jsonify({"status": "PAID", "order": updated, "items": items})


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
    data = request.get_json(silent=True) or {}
    status = data.get("status")
    if not status:
        return jsonify({"error": "Status required"}), 400
    conn = get_db()
    conn.execute("UPDATE orders SET status = ? WHERE id = ?", (status, order_id.upper()))
    conn.commit()
    conn.close()
    return jsonify({"status": "updated"})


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
