import os
import hmac
import hashlib


def create_payment_order(total_paise, order_id):
    key_id = os.getenv("RAZORPAY_KEY_ID")
    key_secret = os.getenv("RAZORPAY_KEY_SECRET")
    if not key_id or not key_secret:
        return None
    import razorpay
    client = razorpay.Client(auth=(key_id, key_secret))
    return client.order.create({
        "amount": total_paise,
        "currency": "INR",
        "receipt": order_id,
        "payment_capture": 1,
    })


def verify_signature(order_id, payment_id, signature):
    secret = os.getenv("RAZORPAY_KEY_SECRET")
    if not secret:
        return False
    expected = hmac.new(
        secret.encode(),
        f"{order_id}|{payment_id}".encode(),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature or "")


def verify_webhook(payload, signature):
    secret = os.getenv("RAZORPAY_WEBHOOK_SECRET")
    if not secret:
        return False
    expected = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature or "")
