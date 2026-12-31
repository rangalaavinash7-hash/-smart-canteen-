# BVC Smart Canteen

## Run locally on Windows

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:SECRET_KEY = "a-long-random-secret"
$env:ADMIN_PASSWORD = "choose-a-private-password"
python app.py
```

Open <http://127.0.0.1:5000>. The API health check is `/api/health`; it returns JSON when the database is reachable.

Local development uses `canteen.db`. Orders and payment totals are recalculated on the backend from the current menu, not trusted from the browser.

## Homepage visual effects

The homepage hero adds a lightweight WebGL particle layer and CSS lighting, depth, and color refinements. The effect runs only while the hero is visible, uses a reduced particle count on mobile, and is skipped when reduced motion is requested or WebGL is unavailable. Menu ordering, cart, checkout, payment, and admin behavior are unchanged. Rain, advanced reflections, and full PBR/HDR rendering are not applied to the canteen storefront because they would need extra 3D assets and are not suitable for the food-ordering interface.

## UPI and payment verification

The merchant UPI ID is fixed to `Q454323053@ybl`, and the canteen's UPI-registered phone number is `8074024154`. Checkout provides the order-specific QR and UPI ID payment link, plus a phone-number UPI link. Both payment links prefill the exact order amount and reference. Phone-number payments require a UPI app that supports the registered UPI Number; confirm the payee and amount before authorizing. The static merchant QR is only a reference; use the order-specific QR to include the order amount.

QR metadata is stored in `data/payment.json` and is used by the backend checkout JSON response. Keep `merchant_upi_id` and `merchant_upi_number` unchanged; the backend rejects different values. The dynamic payment amount is calculated from the server-side order and is not read from JSON.

Direct UPI payments cannot be verified by a browser callback or by scanning a QR. Without gateway credentials, the order remains `PENDING` until an authorized admin checks the actual settlement and enters its transaction reference. The application never marks a payment successful because the customer opened an app or clicked a button.

### Razorpay setup

1. Enable UPI for the Razorpay merchant account and use test keys first.
2. Configure these server-side environment variables:
   - `RAZORPAY_KEY_ID`
   - `RAZORPAY_KEY_SECRET`
   - `RAZORPAY_WEBHOOK_SECRET`
3. In the Razorpay Dashboard, add webhook URL `https://<your-domain>/api/payment/webhook` and subscribe to `payment.captured` and `payment.failed`. Use the same webhook secret in `RAZORPAY_WEBHOOK_SECRET`.
4. Add all three values to the Vercel project's Environment Variables and redeploy.

When configured, the checkout also offers Razorpay Checkout. A successful browser callback is verified on the backend using the signature and a fresh payment lookup; signed Razorpay webhooks provide asynchronous confirmation. Failed, cancelled, and pending states remain distinct, and a customer can create a fresh payment attempt. Do not switch to live keys until the test-mode flow and webhook have both been checked.

The direct order-specific UPI QR always uses the fixed merchant VPA. It is not a Razorpay transaction and will remain pending until the canteen confirms settlement manually. Razorpay Checkout must be enabled and connected to the canteen's actual merchant account for automatic gateway verification.

## Admin SMS notifications

SMS is sent through Twilio when configured. Set these backend environment variables:

- `TWILIO_ACCOUNT_SID`
- `TWILIO_AUTH_TOKEN`
- `TWILIO_FROM_NUMBER`

The admin destination is fixed to `+918074024154` (the requested `8074024154`). Twilio must be enabled for the destination country; India delivery may require a compliant sender and DLT registration. Customer payment-success SMS uses the customer's 10-digit Indian number.

Order creation is committed before an SMS request. Missing credentials are logged as `NOT_CONFIGURED`; provider/network failures are logged as `FAILED` and do not undo the order. The admin page offers a retry for failed or unconfigured new-order SMS. `ACCEPTED` means Twilio accepted the request, not that the recipient's handset received it.

The existing optional WhatsApp notification remains available after a verified payment. Set `WHATSAPP_ACCESS_TOKEN` and `WHATSAPP_PHONE_NUMBER_ID` to enable it.

## Vercel deployment

Vercel's Flask runtime recognizes the root `app.py` WSGI application and the Flask dependency in `requirements.txt`; this project does not need a separate API project or a custom build command. The frontend and `/api/...` routes are served by the same Flask app.

SQLite is suitable for local use only. Vercel function filesystems are not durable across invocations, so production order data requires a persistent PostgreSQL database (for example, Neon or Supabase). Create the database, then set `DATABASE_URL` in the Vercel project. The app uses `psycopg` for PostgreSQL and initializes/migrates its tables on a function's first API request. Without `DATABASE_URL`, API routes return a JSON `503` rather than silently writing to ephemeral SQLite.

Set these additional Vercel environment variables:

- `DATABASE_URL` — persistent PostgreSQL connection string (use the provider's SSL-enabled URL).
- `SECRET_KEY` — long, random, stable Flask session key; do not regenerate between deployments.
- `ADMIN_PASSWORD` — private admin login password.
- Razorpay and Twilio variables above, if those providers are enabled.

Add variables to Production and Preview as appropriate. Do not commit `.env` files or provider secrets. Vercel automatically installs `requirements.txt`; no Vercel build command is required for this Flask entrypoint.

## Push to the existing GitHub repository

```powershell
git status
git add app.py database.py services static templates README.md requirements.txt
git commit -m "Upgrade verified payments and order notifications"
git push origin main
```
