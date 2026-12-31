import os
import uuid
import io
import base64
import hmac
import hashlib
import json
from urllib.parse import urlencode
from datetime import date

from flask import Flask, jsonify, render_template, request, session
import qrcode

from database import (
    DatabaseConfigurationError,
    DatabaseUnavailableError,
    get_db,
    init_db,
    SLOTS,
)
from services.payment_service import (
    PaymentProviderError,
    create_payment_order,
    fetch_payment,
    payment_gateway_configured,
    verify_signature,
    verify_webhook,
)
from services.sms_service import (
    ADMIN_PHONE_NUMBER,
    format_order_notification,
    format_payment_notification,
    normalize_indian_phone,
    send_sms,
)
from services.whatsapp_service import send_paid_order

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY") or os.urandom(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax")
app.config["DATABASE_INITIALIZED"] = False

CART_KEY = "bvc_cart"
MERCHANT_UPI_ID = "Q454323053@ybl"
MERCHANT_UPI_NUMBER = "8074024154"
PAYMENT_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "data", "payment.json")
with open(PAYMENT_CONFIG_PATH, encoding="utf-8") as payment_config_file:
    PAYMENT_CONFIG = json.load(payment_config_file)
if not isinstance(PAYMENT_CONFIG, dict):
    raise ValueError("data/payment.json must contain a JSON object")
required_payment_fields = (
    "merchant_upi_id",
    "merchant_upi_number",
    "payee_name",
    "merchant_qr_image",
    "merchant_code",
    "mode",
    "purpose",
    "currency",
)
if any(
    not isinstance(PAYMENT_CONFIG.get(field), str) or not PAYMENT_CONFIG[field]
    for field in required_payment_fields
):
    raise ValueError("data/payment.json is missing required string values")
if PAYMENT_CONFIG["merchant_upi_id"] != MERCHANT_UPI_ID:
    raise ValueError("The merchant UPI ID in data/payment.json must remain unchanged")
if PAYMENT_CONFIG["merchant_upi_number"] != MERCHANT_UPI_NUMBER:
    raise ValueError("The merchant UPI number in data/payment.json must remain unchanged")

if not os.getenv("VERCEL"):
    init_db()
    app.config["DATABASE_INITIALIZED"] = True


@app.before_request
def prepare_api_runtime():
    if not request.path.startswith("/api/") and not request.path.startswith("/receipt/"):
        return None
    if os.getenv("VERCEL") and not os.getenv("SECRET_KEY"):
        return jsonify({"error": "Set SECRET_KEY in the Vercel project environment variables"}), 503
    if app.config["DATABASE_INITIALIZED"]:
        return None
    try:
        init_db()
        app.config["DATABASE_INITIALIZED"] = True
    except DatabaseConfigurationError as exc:
        app.logger.error("API database configuration is missing: %s", exc)
        return jsonify({"error": str(exc)}), 503
    except DatabaseUnavailableError:
        app.logger.exception("Persistent database initialization failed")
        return jsonify({"error": "Persistent database is unavailable"}), 503
    return None


@app.errorhandler(DatabaseConfigurationError)
def handle_database_configuration_error(_error):
    if request.path.startswith("/api/"):
        return jsonify({"error": str(_error)}), 503
    return "Persistent database configuration is required.", 503


@app.errorhandler(DatabaseUnavailableError)
def handle_database_unavailable(_error):
    app.logger.error("Database request failed: %s", _error)
    if request.path.startswith("/api/"):
        return jsonify({"error": "Persistent database is unavailable"}), 503
    return "Persistent database is unavailable.", 503


@app.errorhandler(404)
def handle_not_found(error):
    if request.path.startswith("/api/"):
        return jsonify({"error": "API route not found"}), 404
    return error


@app.errorhandler(405)
def handle_method_not_allowed(error):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Method not allowed for this API route"}), 405
    return error


@app.errorhandler(413)
def handle_request_too_large(error):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Request body is too large"}), 413
    return error


@app.errorhandler(500)
def handle_internal_error(error):
    app.logger.exception("Unhandled request failure")
    if request.path.startswith("/api/"):
        return jsonify({"error": "The server could not complete this request"}), 500
    return error


def cart():
    return session.setdefault(CART_KEY, [])


def calculate_cart(items):
    if not isinstance(items, list):
        raise ValueError("Cart items must be a list")
    conn = get_db()
    subtotal = 0
    parcel_charges = 0
    safe_items = []
    for incoming in items:
        if not isinstance(incoming, dict):
            conn.close()
            raise ValueError("Each cart item must be an object")
        item = conn.execute("SELECT * FROM menu_items WHERE id = ? AND available = 1", (incoming.get("id"),)).fetchone()
        if not item:
            continue
        try:
            quantity = max(1, min(int(incoming.get("quantity", 1)), 20))
        except (TypeError, ValueError) as exc:
            conn.close()
            raise ValueError("Item quantity must be a number") from exc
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


def make_upi_payment_uri(total, order_id, payment_address):
    return "upi://pay?" + urlencode({
        "pa": payment_address,
        "pn": PAYMENT_CONFIG["payee_name"],
        "mc": PAYMENT_CONFIG["merchant_code"],
        "mode": PAYMENT_CONFIG["mode"],
        "purpose": PAYMENT_CONFIG["purpose"],
        "am": f"{total:.2f}",
        "cu": PAYMENT_CONFIG["currency"],
        "tn": f"BVC Canteen Order {order_id}",
        "tr": order_id,
    })


def make_upi_payment_qr(total, order_id):
    upi_id = PAYMENT_CONFIG["merchant_upi_id"]
    upi_uri = make_upi_payment_uri(total, order_id, upi_id)
    image = qrcode.make(upi_uri)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    qr_data = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
    return upi_id, upi_uri, qr_data


def _load_order(order_id):
    conn = get_db()
    try:
        return conn.execute(
            "SELECT * FROM orders WHERE id = ?",
            (order_id.upper(),),
        ).fetchone()
    finally:
        conn.close()


def _load_order_items(order_id):
    conn = get_db()
    try:
        return [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM order_items WHERE order_id = ?",
                (order_id.upper(),),
            ).fetchall()
        ]
    finally:
        conn.close()


def _checkout_payload(order, gateway_error=None):
    upi_id, upi_uri, qr_data = make_upi_payment_qr(order["total"], order["id"])
    upi_phone_number = PAYMENT_CONFIG["merchant_upi_number"]
    gateway_order_id = order["gateway_order_id"]
    payload = {
        "order_id": order["id"],
        "qr_reference": order["qr_reference"],
        "total": order["total"],
        "payment_status": order["payment_status"],
        "payment_method": order["payment_method"],
        "upi_id": upi_id,
        "upi_uri": upi_uri,
        "upi_phone_number": upi_phone_number,
        "upi_phone_uri": make_upi_payment_uri(order["total"], order["id"], upi_phone_number),
        "qr_data": qr_data,
        "merchant_qr_url": PAYMENT_CONFIG["merchant_qr_image"],
        "gateway_available": bool(gateway_order_id and payment_gateway_configured()),
        "gateway_order_id": gateway_order_id,
        "gateway_key_id": os.getenv("RAZORPAY_KEY_ID") if gateway_order_id else None,
        "gateway_amount": int(order["total"]) * 100,
        "gateway_currency": PAYMENT_CONFIG["currency"],
        "gateway_error": gateway_error,
        "phone_number": upi_phone_number,
        "address": "BVC Engineering College, Odalarevu, Main Canteen Block",
    }
    return payload


def _create_gateway_attempt(order_id, total):
    if not payment_gateway_configured():
        return None, "Razorpay is not configured; this UPI QR will remain pending until verified."
    try:
        provider_order = create_payment_order(int(total) * 100, order_id)
    except PaymentProviderError as exc:
        app.logger.error("Payment order creation failed for %s: %s", order_id, exc)
        return None, str(exc)
    if not provider_order:
        return None, "Razorpay did not create a payment order."
    try:
        valid_amount = int(provider_order.get("amount", 0)) == int(total) * 100
    except (TypeError, ValueError):
        valid_amount = False
    gateway_order_id = provider_order.get("id")
    if (
        not isinstance(gateway_order_id, str)
        or not gateway_order_id
        or not valid_amount
        or provider_order.get("currency") != "INR"
    ):
        app.logger.error("Razorpay returned invalid order details for %s", order_id)
        return None, "Razorpay returned an invalid payment order."

    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO payment_attempts (order_id, gateway_order_id, amount, status) "
            "VALUES (?, ?, ?, 'PENDING')",
            (order_id, gateway_order_id, int(total) * 100),
        )
        conn.execute(
            "UPDATE orders SET gateway_order_id = ?, payment_status = 'PENDING' WHERE id = ?",
            (gateway_order_id, order_id),
        )
        conn.commit()
    finally:
        conn.close()
    return provider_order, None


def _send_sms_once(order_id, event_type, recipient, message, retry=False):
    recipient = recipient or ""
    conn = get_db()
    try:
        claimed = conn.execute(
            "INSERT INTO notification_events "
            "(order_id, event_type, recipient, status, attempts) "
            "VALUES (?, ?, ?, 'PROCESSING', 1) "
            "ON CONFLICT(order_id, event_type) DO NOTHING",
            (order_id, event_type, recipient),
        )
        if claimed.rowcount == 0:
            previous = conn.execute(
                "SELECT * FROM notification_events WHERE order_id = ? AND event_type = ?",
                (order_id, event_type),
            ).fetchone()
            if (
                not retry
                or not previous
                or previous["status"] not in ("FAILED", "NOT_CONFIGURED")
            ):
                return {
                    "status": previous["status"] if previous else "PROCESSING",
                    "message": "Notification already recorded",
                    "provider_message_id": previous["provider_message_id"] if previous else None,
                }
            claimed = conn.execute(
                "UPDATE notification_events SET status = 'PROCESSING', attempts = attempts + 1 "
                "WHERE order_id = ? AND event_type = ? AND status IN ('FAILED', 'NOT_CONFIGURED')",
                (order_id, event_type),
            )
            if claimed.rowcount == 0:
                return {
                    "status": previous["status"],
                    "message": "Notification is already being processed",
                    "provider_message_id": previous["provider_message_id"],
                }
        conn.commit()
    finally:
        conn.close()

    if not recipient:
        result = {
            "status": "SKIPPED",
            "message": "The customer phone number is invalid",
            "provider_message_id": None,
        }
    else:
        result = send_sms(recipient, message)

    conn = get_db()
    try:
        conn.execute(
            "UPDATE notification_events SET status = ?, provider_message_id = ?, response = ? "
            "WHERE order_id = ? AND event_type = ?",
            (
                result["status"],
                result.get("provider_message_id"),
                result["message"][:500],
                order_id,
                event_type,
            ),
        )
        if event_type == "order_created_admin":
            conn.execute(
                "UPDATE orders SET admin_sms_status = ? WHERE id = ?",
                (result["status"], order_id),
            )
        elif event_type == "payment_success_customer":
            conn.execute(
                "UPDATE orders SET customer_sms_status = ? WHERE id = ?",
                (result["status"], order_id),
            )
        conn.commit()
    finally:
        conn.close()
    app.logger.info("SMS event %s for %s: %s", event_type, order_id, result["status"])
    return result


def _notify_new_order(order_id):
    order = _load_order(order_id)
    if not order:
        return
    message = format_order_notification(dict(order), _load_order_items(order_id))
    _send_sms_once(order_id, "order_created_admin", ADMIN_PHONE_NUMBER, message)


def _notify_payment(order_id, payment_status):
    order = _load_order(order_id)
    if not order:
        return
    message = format_payment_notification(dict(order), payment_status)
    event = f"payment_{payment_status.lower()}_admin"
    _send_sms_once(order_id, event, ADMIN_PHONE_NUMBER, message)
    if payment_status == "SUCCESSFUL":
        customer_number = normalize_indian_phone(order["contact_number"])
        _send_sms_once(
            order_id,
            "payment_success_customer",
            customer_number,
            message,
        )
        _notify_paid_order_whatsapp(order_id)


def _notify_paid_order_whatsapp(order_id):
    conn = get_db()
    try:
        claimed = conn.execute(
            "INSERT INTO notification_events "
            "(order_id, event_type, recipient, status, attempts) "
            "VALUES (?, 'whatsapp_payment_success', 'whatsapp:8074024154', 'PROCESSING', 1) "
            "ON CONFLICT(order_id, event_type) DO NOTHING",
            (order_id,),
        )
        if claimed.rowcount == 0:
            return
        order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        items = conn.execute(
            "SELECT * FROM order_items WHERE order_id = ?",
            (order_id,),
        ).fetchall()
        conn.commit()
    finally:
        conn.close()
    if not order:
        return

    notification = send_paid_order(dict(order), [dict(item) for item in items])
    conn = get_db()
    try:
        conn.execute(
            "UPDATE notification_events SET status = ?, response = ? "
            "WHERE order_id = ? AND event_type = 'whatsapp_payment_success'",
            (notification["status"], notification["message"][:500], order_id),
        )
        conn.execute(
            "UPDATE orders SET whatsapp_status = ? WHERE id = ?",
            (notification["status"], order_id),
        )
        conn.execute(
            "INSERT INTO notification_history (order_id, status, attempts, response) "
            "VALUES (?, ?, 1, ?)",
            (order_id, notification["status"], notification["message"][:500]),
        )
        conn.commit()
    finally:
        conn.close()


def _record_successful_payment(gateway_order_id, payment):
    conn = get_db()
    try:
        attempt = conn.execute(
            "SELECT * FROM payment_attempts WHERE gateway_order_id = ?",
            (gateway_order_id,),
        ).fetchone()
        if not attempt:
            return None, False
        order = conn.execute(
            "SELECT * FROM orders WHERE id = ?",
            (attempt["order_id"],),
        ).fetchone()
        if not order:
            return None, False
        expected_amount = int(order["total"]) * 100
        try:
            actual_amount = int(payment.get("amount", 0))
        except (TypeError, ValueError):
            return None, False
        if (
            payment.get("order_id") != gateway_order_id
            or actual_amount != expected_amount
            or payment.get("currency") != "INR"
            or payment.get("status") != "captured"
            or not payment.get("id")
        ):
            return None, False

        newly_successful = order["payment_status"] != "SUCCESSFUL"
        conn.execute(
            "UPDATE payment_attempts SET gateway_payment_id = ?, status = 'SUCCESSFUL' "
            "WHERE gateway_order_id = ?",
            (payment["id"], gateway_order_id),
        )
        if newly_successful:
            conn.execute(
                "UPDATE orders SET status = 'PAID', payment_status = 'SUCCESSFUL', "
                "gateway_payment_id = ?, payment_reference = ? WHERE id = ?",
                (payment["id"], payment["id"], order["id"]),
            )
        conn.commit()
        return order["id"], newly_successful
    finally:
        conn.close()


def _record_failed_payment(gateway_order_id, payment):
    conn = get_db()
    try:
        attempt = conn.execute(
            "SELECT * FROM payment_attempts WHERE gateway_order_id = ?",
            (gateway_order_id,),
        ).fetchone()
        if not attempt:
            return None, False
        order = conn.execute(
            "SELECT * FROM orders WHERE id = ?",
            (attempt["order_id"],),
        ).fetchone()
        if not order:
            return None, False
        expected_amount = int(order["total"]) * 100
        try:
            actual_amount = int(payment.get("amount", 0))
        except (TypeError, ValueError):
            return None, False
        if (
            payment.get("order_id") != gateway_order_id
            or actual_amount != expected_amount
            or payment.get("currency") != "INR"
            or payment.get("status") != "failed"
            or not payment.get("id")
        ):
            return None, False
        if order["payment_status"] == "SUCCESSFUL":
            return order["id"], False
        conn.execute(
            "UPDATE payment_attempts SET gateway_payment_id = ?, status = 'FAILED' "
            "WHERE gateway_order_id = ?",
            (payment.get("id"), gateway_order_id),
        )
        newly_failed = True
        conn.execute(
            "UPDATE orders SET payment_status = 'FAILED', gateway_payment_id = ? "
            "WHERE id = ? AND payment_status != 'SUCCESSFUL'",
            (payment.get("id"), order["id"]),
        )
        conn.commit()
        return order["id"], newly_failed
    finally:
        conn.close()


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
    try:
        rows = conn.execute("SELECT * FROM menu_items WHERE available = 1 ORDER BY id").fetchall()
    finally:
        conn.close()
    return jsonify([dict(row) for row in rows])


@app.route("/api/health")
def api_health():
    conn = get_db()
    try:
        conn.execute("SELECT 1").fetchone()
    finally:
        conn.close()
    return jsonify({"status": "ok", "database": "connected"})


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
    except (ValueError, TypeError) as exc:
        return jsonify({"error": str(exc)}), 400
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
    if not isinstance(data, dict):
        return jsonify({"error": "Checkout data must be an object"}), 400
    required = ["student_name", "roll_number", "department", "class_section", "contact_number", "pickup_date", "pickup_slot"]
    if any(not str(data.get(field, "")).strip() for field in required):
        return jsonify({"error": "Please complete all required checkout fields"}), 400
    if data["pickup_slot"] not in SLOTS:
        return jsonify({"error": "Invalid pickup slot"}), 400
    try:
        pickup_date = date.fromisoformat(str(data["pickup_date"]))
    except ValueError:
        return jsonify({"error": "Pickup date must use YYYY-MM-DD"}), 400
    if pickup_date < date.today():
        return jsonify({"error": "Pickup date cannot be in the past"}), 400
    contact_number = "".join(character for character in str(data["contact_number"]) if character.isdigit())
    if len(contact_number) != 10:
        return jsonify({"error": "Enter a valid 10-digit Indian contact number"}), 400
    idempotency_key = request.headers.get("Idempotency-Key") or data.get("idempotency_key")
    if not isinstance(idempotency_key, str) or not 8 <= len(idempotency_key) <= 128:
        return jsonify({"error": "A valid Idempotency-Key is required"}), 400

    conn = get_db()
    existing = conn.execute(
        "SELECT * FROM orders WHERE idempotency_key = ?",
        (idempotency_key,),
    ).fetchone()
    conn.close()
    if existing:
        return jsonify(_checkout_payload(existing))

    try:
        subtotal, parcel_charges, total, items = calculate_cart(data.get("items", cart()))
    except (ValueError, TypeError) as exc:
        return jsonify({"error": str(exc)}), 400
    if not items:
        return jsonify({"error": "Your cart is empty"}), 400

    conn = get_db()
    used = conn.execute(
        "SELECT COUNT(*) AS count FROM slot_reservations WHERE pickup_date = ? AND pickup_slot = ?",
        (str(data["pickup_date"]), data["pickup_slot"]),
    ).fetchone()["count"]
    if used >= 25:
        conn.close()
        return jsonify({"error": "This pickup slot is full"}), 409

    order_id = "BVC-" + uuid.uuid4().hex[:16].upper()
    qr_reference = "BVCQR-" + uuid.uuid4().hex.upper()
    inserted = conn.execute(
        """INSERT INTO orders
        (id, student_name, roll_number, department, class_section, contact_number, group_order, group_label,
         pickup_date, pickup_slot, subtotal, parcel_charges, total, status, payment_status, payment_method,
         idempotency_key, qr_reference)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', 'PENDING', 'UPI', ?, ?)
        ON CONFLICT(idempotency_key) DO NOTHING""",
        (
            order_id, data["student_name"].strip(), data["roll_number"].strip(),
            data["department"].strip(), data["class_section"].strip(),
            contact_number, 1 if data.get("group_order") else 0,
            str(data.get("group_label", "")).strip(), str(data["pickup_date"]), data["pickup_slot"],
            subtotal, parcel_charges, total, idempotency_key, qr_reference,
        ),
    )
    if inserted.rowcount == 0:
        existing = conn.execute(
            "SELECT * FROM orders WHERE idempotency_key = ?",
            (idempotency_key,),
        ).fetchone()
        conn.close()
        return jsonify(_checkout_payload(existing))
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

    session[CART_KEY] = []
    try:
        _notify_new_order(order_id)
    except (DatabaseConfigurationError, DatabaseUnavailableError):
        app.logger.exception("Could not record the new-order SMS notification")

    _, gateway_error = _create_gateway_attempt(order_id, total)
    order = _load_order(order_id)
    payload = _checkout_payload(order, gateway_error)
    payload.update({
        "subtotal": subtotal,
        "parcel_charges": parcel_charges,
        "items": items,
    })
    return jsonify(payload), 201


@app.route("/api/payment/verify", methods=["POST"])
def payment_verify():
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"error": "Payment data must be an object"}), 400
    order_id = str(data.get("order_id", "")).upper()
    gateway_order_id = str(data.get("razorpay_order_id", ""))
    payment_id = str(data.get("razorpay_payment_id", ""))
    signature = str(data.get("razorpay_signature", ""))
    if not all((order_id, gateway_order_id, payment_id, signature)):
        return jsonify({"error": "Missing Razorpay payment verification fields"}), 400
    if not verify_signature(gateway_order_id, payment_id, signature):
        return jsonify({"error": "Razorpay payment signature is invalid"}), 400

    conn = get_db()
    order = conn.execute(
        "SELECT * FROM orders WHERE id = ?",
        (order_id,),
    ).fetchone()
    attempt = conn.execute(
        "SELECT * FROM payment_attempts WHERE order_id = ? AND gateway_order_id = ?",
        (order_id, gateway_order_id),
    ).fetchone()
    conn.close()
    if not order or not attempt:
        return jsonify({"error": "Payment order was not found"}), 404
    if order["payment_status"] == "SUCCESSFUL":
        return jsonify({"order_id": order_id, "payment_status": "SUCCESSFUL"})

    try:
        payment = fetch_payment(payment_id)
    except PaymentProviderError as exc:
        app.logger.error("Payment verification failed for %s: %s", order_id, exc)
        return jsonify({"error": str(exc), "payment_status": order["payment_status"]}), 502
    if payment.get("id") != payment_id or payment.get("order_id") != gateway_order_id:
        return jsonify({"error": "Payment does not match this order"}), 400

    payment_order_id, newly_successful = _record_successful_payment(gateway_order_id, payment)
    if not payment_order_id:
        return jsonify({
            "error": "Payment is not captured or does not match the order amount",
            "payment_status": order["payment_status"],
        }), 409
    if newly_successful:
        _notify_payment(payment_order_id, "SUCCESSFUL")
    return jsonify({"order_id": payment_order_id, "payment_status": "SUCCESSFUL"})


@app.route("/api/orders/<order_id>/payment-attempts", methods=["POST"])
def retry_payment(order_id):
    order = _load_order(order_id)
    if not order:
        return jsonify({"error": "Order not found"}), 404
    if order["payment_status"] == "SUCCESSFUL":
        return jsonify({"error": "This order is already paid"}), 409
    if not payment_gateway_configured():
        return jsonify(_checkout_payload(
            order,
            "Razorpay is not configured; direct UPI payment remains pending until verified.",
        ))
    provider_order, gateway_error = _create_gateway_attempt(order["id"], order["total"])
    if not provider_order:
        return jsonify({"error": gateway_error, "payment_status": order["payment_status"]}), 502
    updated_order = _load_order(order["id"])
    return jsonify(_checkout_payload(updated_order))


@app.route("/api/payment/failure", methods=["POST"])
def payment_failure():
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"error": "Payment data must be an object"}), 400
    order_id = str(data.get("order_id", "")).upper()
    gateway_order_id = str(data.get("razorpay_order_id", ""))
    payment_id = str(data.get("razorpay_payment_id", ""))
    if not all((order_id, gateway_order_id, payment_id)):
        return jsonify({"error": "Missing Razorpay payment failure fields"}), 400
    conn = get_db()
    order = conn.execute(
        "SELECT * FROM orders WHERE id = ?",
        (order_id,),
    ).fetchone()
    attempt = conn.execute(
        "SELECT * FROM payment_attempts WHERE order_id = ? AND gateway_order_id = ?",
        (order_id, gateway_order_id),
    ).fetchone()
    conn.close()
    if not order or not attempt:
        return jsonify({"error": "Payment order was not found"}), 404
    try:
        payment = fetch_payment(payment_id)
    except PaymentProviderError as exc:
        app.logger.error("Payment failure verification failed for %s: %s", order_id, exc)
        return jsonify({"error": str(exc)}), 502
    if payment.get("id") != payment_id or payment.get("order_id") != gateway_order_id:
        return jsonify({"error": "Payment does not match this order"}), 400
    failed_order_id, newly_failed = _record_failed_payment(gateway_order_id, payment)
    if not failed_order_id:
        return jsonify({
            "error": "The payment provider has not verified this payment as failed",
            "payment_status": order["payment_status"],
        }), 409
    if newly_failed:
        _notify_payment(failed_order_id, "FAILED")
    updated_order = _load_order(failed_order_id)
    return jsonify({
        "order_id": failed_order_id,
        "payment_status": updated_order["payment_status"],
    })


@app.route("/api/payment/cancel", methods=["POST"])
def payment_cancel():
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"error": "Payment data must be an object"}), 400
    order_id = str(data.get("order_id", "")).upper()
    gateway_order_id = str(data.get("razorpay_order_id", ""))
    if not order_id or not gateway_order_id:
        return jsonify({"error": "Order and Razorpay order IDs are required"}), 400
    conn = get_db()
    order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    attempt = conn.execute(
        "SELECT * FROM payment_attempts WHERE order_id = ? AND gateway_order_id = ?",
        (order_id, gateway_order_id),
    ).fetchone()
    if not order or not attempt:
        conn.close()
        return jsonify({"error": "Payment order was not found"}), 404
    if order["payment_status"] == "SUCCESSFUL":
        conn.close()
        return jsonify({"error": "A successful payment cannot be cancelled"}), 409
    if order["gateway_order_id"] != gateway_order_id:
        conn.close()
        return jsonify({"error": "Only the current payment attempt can be cancelled"}), 409
    conn.execute(
        "UPDATE payment_attempts SET status = 'CANCELLED' WHERE gateway_order_id = ?",
        (gateway_order_id,),
    )
    conn.execute(
        "UPDATE orders SET payment_status = 'CANCELLED' WHERE id = ? AND payment_status != 'SUCCESSFUL'",
        (order_id,),
    )
    conn.commit()
    conn.close()
    return jsonify({"order_id": order_id, "payment_status": "CANCELLED"})


@app.route("/api/payment/webhook", methods=["POST"])
def payment_webhook():
    signature = request.headers.get("X-Razorpay-Signature", "")
    if not os.getenv("RAZORPAY_WEBHOOK_SECRET"):
        return jsonify({"error": "Set RAZORPAY_WEBHOOK_SECRET before enabling payment webhooks"}), 503
    raw_body = request.get_data()
    if not verify_webhook(raw_body, signature):
        return jsonify({"error": "Invalid webhook signature"}), 400
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Webhook payload must be valid JSON"}), 400

    event_type = payload.get("event")
    event_id = request.headers.get("X-Razorpay-Event-Id") or hashlib.sha256(raw_body).hexdigest()
    conn = get_db()
    conn.execute(
        "INSERT INTO webhook_events (event_id, event_type) VALUES (?, ?) "
        "ON CONFLICT(event_id) DO NOTHING",
        (event_id, str(event_type or "unknown")),
    )
    conn.commit()
    conn.close()

    payment = (
        payload.get("payload", {})
        .get("payment", {})
        .get("entity", {})
    )
    if event_type == "payment.captured":
        gateway_order_id = payment.get("order_id")
        if not gateway_order_id:
            return jsonify({"status": "ignored", "reason": "Missing gateway order ID"}), 200
        order_id, newly_successful = _record_successful_payment(gateway_order_id, payment)
        if not order_id:
            app.logger.warning("Captured Razorpay webhook did not match a stored payment order")
            return jsonify({"status": "ignored", "reason": "Payment did not match an order"}), 200
        if newly_successful:
            _notify_payment(order_id, "SUCCESSFUL")
        return jsonify({"status": "processed", "payment_status": "SUCCESSFUL"}), 200

    if event_type == "payment.failed":
        gateway_order_id = payment.get("order_id")
        if not gateway_order_id:
            return jsonify({"status": "ignored", "reason": "Missing gateway order ID"}), 200
        order_id, newly_failed = _record_failed_payment(gateway_order_id, payment)
        if not order_id:
            app.logger.warning("Failed Razorpay webhook did not match a stored payment order")
            return jsonify({"status": "ignored", "reason": "Payment did not match an order"}), 200
        if newly_failed:
            _notify_payment(order_id, "FAILED")
        updated_order = _load_order(order_id)
        return jsonify({
            "status": "processed",
            "payment_status": updated_order["payment_status"],
        }), 200

    return jsonify({"status": "ignored", "event": event_type}), 200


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
    try:
        orders = conn.execute("SELECT * FROM orders ORDER BY created_at DESC").fetchall()
        result = []
        for order in orders:
            items = conn.execute("SELECT * FROM order_items WHERE order_id = ?", (order["id"],)).fetchall()
            result.append({"order": dict(order), "items": [dict(row) for row in items]})
    finally:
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
    newly_paid = status == "PAID" and order["payment_status"] != "SUCCESSFUL"
    payment_reference = str(data.get("payment_reference", "")).strip()
    if newly_paid and not payment_reference:
        conn.close()
        return jsonify({"error": "Verify the settlement and enter its transaction reference before confirming payment"}), 400

    if newly_paid:
        conn.execute(
            "UPDATE orders SET status = ?, payment_status = 'SUCCESSFUL', payment_reference = ? WHERE id = ?",
            (status, payment_reference, order_id.upper()),
        )
    else:
        conn.execute("UPDATE orders SET status = ? WHERE id = ?", (status, order_id.upper()))
    conn.commit()
    conn.close()
    if newly_paid:
        _notify_payment(order_id.upper(), "SUCCESSFUL")
    return jsonify({"status": "updated"})


@app.route("/api/admin/orders/<order_id>/sms/retry", methods=["POST"])
def admin_retry_order_sms(order_id):
    if not admin_is_authenticated():
        return jsonify({"error": "Admin login required"}), 401
    order = _load_order(order_id)
    if not order:
        return jsonify({"error": "Order not found"}), 404
    items = _load_order_items(order["id"])
    message = format_order_notification(dict(order), items)
    result = _send_sms_once(
        order["id"],
        "order_created_admin",
        ADMIN_PHONE_NUMBER,
        message,
        retry=True,
    )
    return jsonify({
        "status": result["status"],
        "message": result["message"],
    })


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
