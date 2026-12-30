import os
import hmac
import hashlib
import logging
import requests
from razorpay.errors import BadRequestError, GatewayError, ServerError

logger = logging.getLogger(__name__)


class PaymentProviderError(RuntimeError):
    pass


def payment_gateway_configured():
    return bool(os.getenv("RAZORPAY_KEY_ID") and os.getenv("RAZORPAY_KEY_SECRET"))


def _client():
    key_id = os.getenv("RAZORPAY_KEY_ID")
    key_secret = os.getenv("RAZORPAY_KEY_SECRET")
    if not key_id or not key_secret:
        return None
    import razorpay
    return razorpay.Client(auth=(key_id, key_secret))


def create_payment_order(total_paise, order_id):
    key_id = os.getenv("RAZORPAY_KEY_ID")
    key_secret = os.getenv("RAZORPAY_KEY_SECRET")
    if not key_id or not key_secret:
        return None
    try:
        client = _client()
        return client.order.create({
            "amount": total_paise,
            "currency": "INR",
            "receipt": order_id,
            "payment_capture": 1,
            "notes": {"canteen_order_id": order_id},
        }, timeout=10)
    except (
        requests.exceptions.RequestException,
        BadRequestError,
        GatewayError,
        ServerError,
    ) as exc:
        logger.exception("Razorpay order creation failed for %s", order_id)
        raise PaymentProviderError("Razorpay could not create a payment order") from exc


def fetch_payment(payment_id):
    client = _client()
    if not client:
        raise PaymentProviderError("Razorpay payment credentials are not configured")
    try:
        return client.payment.fetch(payment_id, timeout=8)
    except (
        requests.exceptions.RequestException,
        BadRequestError,
        GatewayError,
        ServerError,
    ) as exc:
        logger.exception("Razorpay payment lookup failed")
        raise PaymentProviderError("Razorpay could not verify this payment") from exc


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
