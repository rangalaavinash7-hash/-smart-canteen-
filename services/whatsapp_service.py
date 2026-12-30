import os
import logging
import requests

logger = logging.getLogger(__name__)


def format_order(order, items):
    lines = [
        "BVC SMART CANTEEN – NEW PAID ORDER",
        f"Order ID: {order['id']}",
        f"Student Name: {order['student_name']}",
        f"Roll Number: {order['roll_number']}",
        f"Department: {order['department']}",
        f"Class: {order['class_section']}",
        f"Pickup Date: {order['pickup_date']}",
        f"Pickup Time: {order['pickup_slot']}",
        "",
        "FOOD ORDER DETAILS:",
    ]
    for item in items:
        detail = f"{item['item_name']} | Qty {item['quantity']} | {item['category']}"
        if item["category"] == "Breakfast / Tiffin":
            detail += f" | {item['selection']}"
        detail += f" | Unit Rs.{item['unit_price']} | Total Rs.{item['item_total']}"
        lines.append(detail)
    lines.extend([
        f"Total Food Items: {sum(item['quantity'] for item in items)}",
        f"Breakfast Parcel Charges: Rs.{order['parcel_charges']}",
        f"Final Order Total: Rs.{order['total']}",
        "Payment Status: PAID",
        f"Payment Reference: {order['payment_reference']}",
        f"QR Pickup Pass: {order['qr_reference']}",
    ])
    return "\n".join(lines)


def send_paid_order(order, items):
    token = os.getenv("WHATSAPP_ACCESS_TOKEN")
    phone_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID")
    if not token or not phone_id:
        return {"status": "SKIPPED", "message": "Demo mode: WhatsApp not configured"}

    url = f"https://graph.facebook.com/v19.0/{phone_id}/messages"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    payload = {
        "messaging_product": "whatsapp",
        "to": "8074024154",
        "type": "text",
        "text": {"body": format_order(order, items)},
    }
    try:
        response = requests.post(url, headers=headers, json=payload, timeout=8)
    except requests.exceptions.RequestException as exc:
        logger.exception("WhatsApp notification request failed for %s", order["id"])
        return {"status": "FAILED", "message": str(exc)[:500]}
    if 200 <= response.status_code < 300:
        return {"status": "ACCEPTED", "message": response.text[:500]}
    return {"status": "PENDING", "message": f"HTTP {response.status_code}: {response.text}"}
