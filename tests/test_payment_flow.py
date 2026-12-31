import hashlib
import hmac
import json
import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import database

os.environ.pop("VERCEL", None)
os.environ.pop("DATABASE_URL", None)
_test_directory = tempfile.TemporaryDirectory()
database.DB_PATH = Path(_test_directory.name) / "smart-canteen-tests.sqlite"

import app as canteen


class PaymentFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        canteen.app.config.update(TESTING=True, DATABASE_INITIALIZED=True)

    def setUp(self):
        self.client = canteen.app.test_client()
        self.env = patch.dict(os.environ, {
            "RAZORPAY_KEY_ID": "",
            "RAZORPAY_KEY_SECRET": "",
            "RAZORPAY_WEBHOOK_SECRET": "",
            "TWILIO_ACCOUNT_SID": "",
            "TWILIO_AUTH_TOKEN": "",
            "TWILIO_FROM_NUMBER": "",
            "WHATSAPP_ACCESS_TOKEN": "",
            "WHATSAPP_PHONE_NUMBER_ID": "",
        })
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def create_order(self, idempotency_key=None):
        menu = self.client.get("/api/menu").get_json()
        coffee = next(item for item in menu if item["name"] == "Coffee")
        key = idempotency_key or f"test-{os.urandom(12).hex()}"
        payload = {
            "student_name": "Test Customer",
            "roll_number": "TEST001",
            "department": "CSE",
            "class_section": "A",
            "contact_number": "8074024154",
            "pickup_date": (date.today() + timedelta(days=1)).isoformat(),
            "pickup_slot": "08:30 AM – 09:00 AM",
            "items": [{"id": coffee["id"], "quantity": 1, "selection": "Normal"}],
        }
        response = self.client.post(
            "/api/checkout",
            json=payload,
            headers={"Idempotency-Key": key},
        )
        return response, payload, key

    def test_order_persists_and_dynamic_qr_uses_fixed_merchant_amount(self):
        response, _, key = self.create_order()
        self.assertEqual(response.status_code, 201)
        result = response.get_json()
        query = parse_qs(urlsplit(result["upi_uri"]).query)
        phone_query = parse_qs(urlsplit(result["upi_phone_uri"]).query)
        self.assertEqual(result["payment_status"], "PENDING")
        self.assertFalse(result["gateway_available"])
        self.assertEqual(result["upi_id"], "Q454323053@ybl")
        self.assertEqual(result["upi_id"], canteen.PAYMENT_CONFIG["merchant_upi_id"])
        self.assertEqual(query["pa"], ["Q454323053@ybl"])
        self.assertEqual(query["pn"], [canteen.PAYMENT_CONFIG["payee_name"]])
        self.assertEqual(query["am"], ["20.00"])
        self.assertEqual(query["mc"], [canteen.PAYMENT_CONFIG["merchant_code"]])
        self.assertEqual(query["mode"], [canteen.PAYMENT_CONFIG["mode"]])
        self.assertEqual(query["purpose"], [canteen.PAYMENT_CONFIG["purpose"]])
        self.assertEqual(query["cu"], [canteen.PAYMENT_CONFIG["currency"]])
        self.assertEqual(result["upi_phone_number"], "8074024154")
        self.assertEqual(phone_query["pa"], ["8074024154"])
        self.assertEqual(phone_query["pn"], [canteen.PAYMENT_CONFIG["payee_name"]])
        self.assertEqual(phone_query["am"], ["20.00"])
        self.assertEqual(phone_query["cu"], [canteen.PAYMENT_CONFIG["currency"]])
        self.assertEqual(phone_query["tr"], [result["order_id"]])
        self.assertTrue(result["qr_data"].startswith("data:image/png;base64,"))
        self.assertEqual(
            result["merchant_qr_url"],
            canteen.PAYMENT_CONFIG["merchant_qr_image"],
        )

        duplicate, _, _ = self.create_order(idempotency_key=key)
        self.assertEqual(duplicate.status_code, 200)
        self.assertEqual(duplicate.get_json()["order_id"], result["order_id"])
        conn = database.get_db()
        try:
            count = conn.execute(
                "SELECT COUNT(*) AS count FROM orders WHERE idempotency_key = ?",
                (key,),
            ).fetchone()["count"]
            notifications = conn.execute(
                "SELECT COUNT(*) AS count FROM notification_events "
                "WHERE order_id = ? AND event_type = 'order_created_admin'",
                (result["order_id"],),
            ).fetchone()["count"]
            sms_status = conn.execute(
                "SELECT admin_sms_status FROM orders WHERE id = ?",
                (result["order_id"],),
            ).fetchone()["admin_sms_status"]
        finally:
            conn.close()
        self.assertEqual(count, 1)
        self.assertEqual(notifications, 1)
        self.assertEqual(sms_status, "NOT_CONFIGURED")

    def test_signature_and_provider_amount_are_required_for_payment_success(self):
        with patch.dict(os.environ, {
            "RAZORPAY_KEY_ID": "rzp_test_public",
            "RAZORPAY_KEY_SECRET": "test-secret",
        }), patch.object(canteen, "create_payment_order", return_value={
            "id": "order_test_checkout",
            "amount": 2000,
            "currency": "INR",
        }):
            response, _, _ = self.create_order()
        order = response.get_json()
        self.assertTrue(order["gateway_available"])

        signature = hmac.new(
            b"test-secret",
            b"order_test_checkout|pay_test_checkout",
            hashlib.sha256,
        ).hexdigest()
        callback = {
            "order_id": order["order_id"],
            "razorpay_order_id": "order_test_checkout",
            "razorpay_payment_id": "pay_test_checkout",
            "razorpay_signature": signature,
        }
        bad_signature = dict(callback, razorpay_signature="invalid")
        response = self.client.post("/api/payment/verify", json=bad_signature)
        self.assertEqual(response.status_code, 400)

        with patch.dict(os.environ, {
            "RAZORPAY_KEY_ID": "rzp_test_public",
            "RAZORPAY_KEY_SECRET": "test-secret",
        }), patch.object(canteen, "fetch_payment", return_value={
            "id": "pay_test_checkout",
            "order_id": "order_test_checkout",
            "amount": 1000,
            "currency": "INR",
            "status": "captured",
        }):
            response = self.client.post("/api/payment/verify", json=callback)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.get_json()["payment_status"], "PENDING")

        with patch.dict(os.environ, {
            "RAZORPAY_KEY_ID": "rzp_test_public",
            "RAZORPAY_KEY_SECRET": "test-secret",
        }), patch.object(canteen, "fetch_payment", return_value={
            "id": "pay_test_checkout",
            "order_id": "order_test_checkout",
            "amount": 2000,
            "currency": "INR",
            "status": "captured",
        }):
            response = self.client.post("/api/payment/verify", json=callback)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["payment_status"], "SUCCESSFUL")

    def test_signed_payment_webhook_is_idempotent(self):
        with patch.dict(os.environ, {
            "RAZORPAY_KEY_ID": "rzp_test_public",
            "RAZORPAY_KEY_SECRET": "test-secret",
        }), patch.object(canteen, "create_payment_order", return_value={
            "id": "order_test_webhook",
            "amount": 2000,
            "currency": "INR",
        }):
            response, _, _ = self.create_order()
        order = response.get_json()
        payload = {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_test_webhook",
                        "order_id": "order_test_webhook",
                        "amount": 2000,
                        "currency": "INR",
                        "status": "captured",
                    }
                }
            },
        }
        body = json.dumps(payload, separators=(",", ":")).encode()
        signature = hmac.new(b"webhook-secret", body, hashlib.sha256).hexdigest()
        headers = {
            "Content-Type": "application/json",
            "X-Razorpay-Signature": signature,
            "X-Razorpay-Event-Id": "evt_test_capture",
        }
        with patch.dict(os.environ, {"RAZORPAY_WEBHOOK_SECRET": "webhook-secret"}):
            first = self.client.post("/api/payment/webhook", data=body, headers=headers)
            second = self.client.post("/api/payment/webhook", data=body, headers=headers)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        conn = database.get_db()
        try:
            payment_status = conn.execute(
                "SELECT payment_status FROM orders WHERE id = ?",
                (order["order_id"],),
            ).fetchone()["payment_status"]
            admin_messages = conn.execute(
                "SELECT COUNT(*) AS count FROM notification_events "
                "WHERE order_id = ? AND event_type = 'payment_successful_admin'",
                (order["order_id"],),
            ).fetchone()["count"]
        finally:
            conn.close()
        self.assertEqual(payment_status, "SUCCESSFUL")
        self.assertEqual(admin_messages, 1)

    def test_late_failure_does_not_overwrite_successful_payment(self):
        with patch.dict(os.environ, {
            "RAZORPAY_KEY_ID": "rzp_test_public",
            "RAZORPAY_KEY_SECRET": "test-secret",
        }), patch.object(canteen, "create_payment_order", return_value={
            "id": "order_test_late_failure",
            "amount": 2000,
            "currency": "INR",
        }):
            response, _, _ = self.create_order()
        order = response.get_json()
        signature = hmac.new(
            b"test-secret",
            b"order_test_late_failure|pay_test_success",
            hashlib.sha256,
        ).hexdigest()
        callback = {
            "order_id": order["order_id"],
            "razorpay_order_id": "order_test_late_failure",
            "razorpay_payment_id": "pay_test_success",
            "razorpay_signature": signature,
        }
        with patch.dict(os.environ, {
            "RAZORPAY_KEY_ID": "rzp_test_public",
            "RAZORPAY_KEY_SECRET": "test-secret",
        }), patch.object(canteen, "fetch_payment", return_value={
            "id": "pay_test_success",
            "order_id": "order_test_late_failure",
            "amount": 2000,
            "currency": "INR",
            "status": "captured",
        }):
            success = self.client.post("/api/payment/verify", json=callback)
        self.assertEqual(success.get_json()["payment_status"], "SUCCESSFUL")

        with patch.dict(os.environ, {"RAZORPAY_WEBHOOK_SECRET": "webhook-secret"}):
            failure_payload = {
                "event": "payment.failed",
                "payload": {
                    "payment": {
                        "entity": {
                            "id": "pay_test_late_failure",
                            "order_id": "order_test_late_failure",
                            "amount": 2000,
                            "currency": "INR",
                            "status": "failed",
                        }
                    }
                },
            }
            body = json.dumps(failure_payload, separators=(",", ":")).encode()
            signature = hmac.new(
                b"webhook-secret",
                body,
                hashlib.sha256,
            ).hexdigest()
            failed = self.client.post(
                "/api/payment/webhook",
                data=body,
                headers={
                    "Content-Type": "application/json",
                    "X-Razorpay-Signature": signature,
                    "X-Razorpay-Event-Id": "evt_test_late_failure",
                },
            )
        self.assertEqual(failed.status_code, 200)
        self.assertEqual(failed.get_json()["payment_status"], "SUCCESSFUL")
        with patch.dict(os.environ, {
            "RAZORPAY_KEY_ID": "rzp_test_public",
            "RAZORPAY_KEY_SECRET": "test-secret",
        }), patch.object(canteen, "fetch_payment", return_value={
            "id": "pay_test_late_failure",
            "order_id": "order_test_late_failure",
            "amount": 2000,
            "currency": "INR",
            "status": "failed",
        }):
            failure_callback = self.client.post(
                "/api/payment/failure",
                json={
                    "order_id": order["order_id"],
                    "razorpay_order_id": "order_test_late_failure",
                    "razorpay_payment_id": "pay_test_late_failure",
                },
            )
        self.assertEqual(failure_callback.status_code, 200)
        self.assertEqual(failure_callback.get_json()["payment_status"], "SUCCESSFUL")

    def test_vercel_database_misconfiguration_returns_json(self):
        canteen.app.config["DATABASE_INITIALIZED"] = False
        try:
            with patch.dict(os.environ, {
                "VERCEL": "1",
                "DATABASE_URL": "",
                "SECRET_KEY": "stable-test-key",
            }):
                response = self.client.get("/api/menu")
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.mimetype, "application/json")
            self.assertIn("DATABASE_URL", response.get_json()["error"])
        finally:
            canteen.app.config["DATABASE_INITIALIZED"] = True

    def test_unknown_api_route_returns_json_not_html(self):
        response = self.client.get("/api/not-a-route")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.mimetype, "application/json")
        self.assertEqual(response.get_json()["error"], "API route not found")


if __name__ == "__main__":
    unittest.main()
