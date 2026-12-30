import logging
import os
import re

import requests

logger = logging.getLogger(__name__)

ADMIN_PHONE_NUMBER = "+918074024154"


def sms_configured():
    return all(
        os.getenv(name)
        for name in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER")
    )


def normalize_indian_phone(phone_number):
    digits = re.sub(r"\D", "", str(phone_number or ""))
    if len(digits) == 10:
        return "+91" + digits
    if len(digits) == 12 and digits.startswith("91"):
        return "+" + digits
    return None


def format_order_notification(order, items):
    lines = [
        "NEW SMART CANTEEN ORDER!",
        f"Order ID: {order['id']}",
        f"Customer: {order['student_name']}",
        f"Customer Phone: {order['contact_number']}",
        "Items:",
    ]
    for item in items:
        selection = f" ({item['selection']})" if item["selection"] == "Parcel" else ""
        lines.append(f"{item['quantity']} x {item['item_name']}{selection}")
    lines.extend([
        f"Total Amount: Rs.{order['total']}",
        f"Payment Method: {order.get('payment_method', 'UPI')}",
        f"Payment Status: {order.get('payment_status', 'PENDING')}",
        f"Order Date and Time: {order['created_at']}",
    ])
    return "\n".join(lines)


def format_payment_notification(order, payment_status):
    return "\n".join([
        "SMART CANTEEN PAYMENT UPDATE",
        f"Order ID: {order['id']}",
        f"Customer: {order['student_name']}",
        f"Total Amount: Rs.{order['total']}",
        f"Payment Status: {payment_status}",
    ])


def send_sms(recipient, message):
    account_sid = os.getenv("TWILIO_ACCOUNT_SID")
    auth_token = os.getenv("TWILIO_AUTH_TOKEN")
    from_number = os.getenv("TWILIO_FROM_NUMBER")
    if not account_sid or not auth_token or not from_number:
        return {
            "status": "NOT_CONFIGURED",
            "message": "Twilio credentials are not configured",
            "provider_message_id": None,
        }

    url = f"https://api.twilio.com/2010-04-01/Accounts/{account_sid}/Messages.json"
    try:
        response = requests.post(
            url,
            auth=(account_sid, auth_token),
            data={"From": from_number, "To": recipient, "Body": message},
            timeout=8,
        )
    except requests.exceptions.RequestException as exc:
        logger.exception("Twilio SMS request failed")
        return {
            "status": "FAILED",
            "message": str(exc)[:500],
            "provider_message_id": None,
        }

    if not 200 <= response.status_code < 300:
        logger.error("Twilio rejected SMS with HTTP %s", response.status_code)
        return {
            "status": "FAILED",
            "message": f"Twilio returned HTTP {response.status_code}",
            "provider_message_id": None,
        }

    try:
        result = response.json()
    except ValueError:
        logger.error("Twilio returned a non-JSON success response")
        return {
            "status": "FAILED",
            "message": "Twilio returned an invalid response",
            "provider_message_id": None,
        }
    if not result.get("sid"):
        logger.error("Twilio response did not include a message id")
        return {
            "status": "FAILED",
            "message": "Twilio did not confirm the message request",
            "provider_message_id": None,
        }
    return {
        "status": "ACCEPTED",
        "message": f"Twilio accepted the SMS ({result.get('status', 'queued')})",
        "provider_message_id": result.get("sid"),
    }
