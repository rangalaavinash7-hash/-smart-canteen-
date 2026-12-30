# BVC Smart Canteen

## Run locally on Windows

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:ADMIN_PASSWORD = "choose-a-private-password"
python app.py
```

Open <http://127.0.0.1:5000>. Admin features at `/admin` require the password set in `ADMIN_PASSWORD`.

## UPI checkout

The checkout QR is generated for the payable order total and the merchant UPI ID shown in the supplied PhonePe photo (`Q454323053@ybl`). The QR is an amount-specific UPI payment request, not a copy of the static printed QR. If the canteen account changes, set `UPI_VPA` before starting the app. `UPI_PAYEE_NAME` can override the displayed merchant name.

After a customer scans and pays, the app cannot independently confirm settlement from a UPI QR scan. The order remains pending until canteen staff sign in to `/admin`, check the UPI account, select `PAID`, and enter the verified transaction reference. Only then can the app trigger its configured paid-order WhatsApp notification. No demo payment is marked as paid.

The checkout and receipt show:

- Phone: 8074024154
- Address: BVC Engineering College, Odalarevu, Main Canteen Block

## WhatsApp notifications (optional)

Set `WHATSAPP_ACCESS_TOKEN` and `WHATSAPP_PHONE_NUMBER_ID` from the official WhatsApp Business Cloud API environment before starting the app. Without those settings, notifications remain skipped; demo or unverified orders are never sent.

Set `SECRET_KEY` to a long random value when deploying beyond local development. SQLite data is stored in `canteen.db`.
