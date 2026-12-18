# SportSphere — Cloud-Based Sports Event Management & Smart Ticketing Platform

SportSphere is a production-style, cloud-native sports event management and smart ticketing platform built with **Python Flask**, **Amazon DynamoDB**, **Amazon SNS**, **Amazon SES**, **Razorpay Standard Checkout**, **ReportLab PDF + QR codes**, **Chart.js**, and **scikit-learn / pandas** AI/ML analytics — designed for deployment on **AWS EC2** with an **IAM Role** and zero-config local cloud simulation mode.

---

## Key Capabilities & All 16 Pages

1. **Public Landing Page (`/`)**: `"Experience Sports Beyond Limits"`, featured events, all 9 sports categories (Cricket, Football, Basketball, Volleyball, Badminton, Tennis, Kabaddi, Athletics, Other), upcoming events, live platform metrics, testimonials, and footer.
2. **Authentication (`/login`, `/register`)**: Secure password hashing (`werkzeug.security`), CSRF protection, rate limiting, and demo account quick-fill.
3. **User Dashboard (`/dashboard`)**: Personalized greeting, KPIs (Total Bookings, Upcoming Events, Total Spent, Favourite Sports), Chart.js Booking Analytics, AI Recommended Events, Recent Transactions, PDF ticket downloads, and Notification Centre.
4. **Admin Dashboard (`/admin/`)**: Real-time DB KPIs, Chart.js Monthly Revenue & Booking Analytics, Event Popularity Doughnut Chart, AI Attendance Predictions & Fraud Detection Alerts, User RBAC Management, Booking Management, SNS/Audit feed, and CSV report exports.
5. **Sports Events Page (`/events`)**: AI Smart Event Search by sport, location/city, date range, max price, and keyword.
6. **Event Details Page (`/events/<event_id>`)**: Stadium hero banner, AI Attendance Forecast, registration deadline, seating tier inventory, and live occupancy polling.
7. **Event Registration & Booking (`/events/<event_id>/book`)**: Server-side capacity & deadline checks, quantity stepper, live booking summary, and Razorpay order creation.
8. **Interactive Seat Selection (`/events/<event_id>/seats`)**: Stadium seat map (`VIP`, `Premium`, `Standard`) with conflict detection.
9. **Razorpay Payment Checkout (`/checkout/<order_id>`)**: Server-side order creation & amount calculation, Razorpay Standard Checkout (Test Mode + Simulation Mode fallback), UPI/QR option, HMAC-SHA256 signature verification, and Razorpay Webhooks (`/webhooks/razorpay`). Tickets are **never** issued until payment is verified.
10. **Payment Success & Failure (`/payment/success/<payment_id>`, `/payment/failed/<order_id>`)**: Confirmation with PDF ticket download & email status, or retry options.
11. **My Bookings & Payment History (`/my-tickets`, `/my-bookings`, `/payments`)**: Booking management, seat-releasing cancellation rules, and transaction history.
12. **Digital Ticket Page (`/tickets/<ticket_id>`)**: High-contrast digital stadium pass with scannable QR code, ReportLab PDF download (`/tickets/<ticket_id>/download`), and AWS SES / Gmail email status & resend.
13. **User Profile (`/profile`)**: Update name, phone, city, favourite sports (for AI recommendations), and password.
14. **Notifications Centre (`/notifications`)**: Real-time booking alerts and AWS SNS broadcasts with read tracking.
15. **Admin Event Management (`/admin/events`, `/organizer/events/new`, `/organizer/events/<id>/edit`)**: Create, edit, upload event images securely, govern status, and delete events.
16. **QR Ticket Verification (`/admin/verify`)**: Camera-based QR scanner (`html5-qrcode`) and manual lookup that validates payment & event status and atomically marks tickets as `USED` (`VALID`, `INVALID`, or `ALREADY USED`).

---

## Project Structure

```text
SportSphere/
├── app.py                        # WSGI entrypoint
├── config.py                     # Environment & AWS configuration
├── requirements.txt
├── .env.example
├── Dockerfile
├── ai/
│   ├── __init__.py
│   ├── ml_engine.py              # TF-IDF recommender, RandomForest attendance, pandas popularity, Smart Search, IsolationForest fraud
│   ├── sample_dataset.py         # Labeled synthetic demonstration datasets generator
│   └── data/                     # Generated CSV sample datasets
├── generated_tickets/            # Generated ReportLab PDF e-tickets
├── scripts/
│   └── aws_setup.py              # Idempotent DynamoDB tables + GSIs + SNS topic provisioning
├── deploy/
│   ├── nginx.conf
│   └── sportsphere.service
├── sportsphere/
│   ├── __init__.py               # Flask app factory, Limiter, CSRF, Blueprints
│   ├── auth.py                   # RBAC decorators & session helpers
│   ├── routes/                   # main, auth_routes, attendee, organizer, admin, api + webhook
│   ├── services/                 # storage (DynamoDB + LocalJSON), payment_service, ticket_service, email_service, sns_service, seed
│   ├── templates/                # All 16+ Jinja2 dark glassmorphism templates
│   └── static/                   # CSS, JS, and stadium imagery
└── tests/
    └── test_app.py               # End-to-end pytest + moto AWS test suite
```

---

## Quick Start (Windows PowerShell — Local Mode)

```powershell
cd C:\Users\gdastagiri\.gemini\antigravity\scratch\SportSphere
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
python app.py
```

Open `http://localhost:5000` in your browser.

### Demo Accounts (Auto-Seeded on First Launch)
| Role | Email | Password |
| :--- | :--- | :--- |
| Attendee | `attendee@sportsphere.io` | `Attendee@123` |
| Organizer | `organizer@sportsphere.io` | `Organizer@123` |
| Administrator | `admin@sportsphere.io` | `Admin@123` |

---

## DynamoDB Table Design

Run `python scripts/aws_setup.py --region us-east-1` to create all 6 DynamoDB tables (`PAY_PER_REQUEST`) and GSIs:

| Table Name | Partition Key (PK) | Global Secondary Indexes (GSIs) |
| :--- | :--- | :--- |
| `SportSphere_Users` | `user_id` (S) | `email-index` (PK: `email`) |
| `SportSphere_Events` | `event_id` (S) | `sport-date-index` (PK: `sport`, SK: `event_date`) |
| `SportSphere_Tickets` | `ticket_id` (S) | `user_id-index` (PK: `user_id`, SK: `booked_at`), `ticket_code-index` (`ticket_code`), `verification_token-index` (`verification_token`), `event_id-index` (`event_id`) |
| `SportSphere_Payments` | `payment_id` (S) | `razorpay_order_id-index` (`razorpay_order_id`), `user_id-index` (PK: `user_id`, SK: `created_at`) |
| `SportSphere_Notifications` | `notification_id` (S) | `user_id-index` (PK: `user_id`, SK: `created_at`) |
| `SportSphere_AuditLogs` | `log_id` (S) | — |

Atomic overselling and duplicate-entry prevention use DynamoDB `ConditionExpression` updates on `SportSphere_Events` (`tiers.#tier.available >= :qty`) and `SportSphere_Tickets` (`checked_in = :false`).

---

## Razorpay, AWS SES & AWS EC2 Deployment Guide

### 1. Razorpay Test Mode Configuration
Set in `.env`:
```env
RAZORPAY_KEY_ID=rzp_test_xxxxxxxxxxxxx
RAZORPAY_KEY_SECRET=xxxxxxxxxxxxxxxxxxxx
RAZORPAY_WEBHOOK_SECRET=xxxxxxxxxxxxxxxx
```
When keys are left blank, SportSphere automatically uses **Razorpay Test Simulation Mode** with full server-side HMAC-SHA256 signature verification. Configure your Razorpay Webhook URL to `https://<your-domain>/webhooks/razorpay` for `payment.captured` and `payment.failed`.

### 2. AWS EC2 + IAM Role + DynamoDB + SNS + SES Setup
1. **Create an IAM Role** for EC2 (`AmazonEC2Role`) with least-privilege permissions:
   - `dynamodb:GetItem`, `PutItem`, `UpdateItem`, `DeleteItem`, `Scan`, `Query`, `DescribeTable` on `arn:aws:dynamodb:<region>:<account>:table/SportSphere_*`
   - `sns:Publish` on your `SportSphere-Notifications` SNS Topic ARN
   - `ses:SendRawEmail`, `ses:SendEmail` on your verified SES sender identity
2. **Attach the IAM Role to your EC2 instance** (Ubuntu 22.04/24.04). Do **not** store `AWS_ACCESS_KEY_ID` or `AWS_SECRET_ACCESS_KEY` on EC2.
3. **Provision DynamoDB & SNS**:
   ```bash
   python scripts/aws_setup.py --region us-east-1
   ```
4. **Verify SES Sender**: In AWS SES Console, verify `SES_SENDER_EMAIL` (and recipient emails if in SES Sandbox).
5. **Configure `.env` on EC2**:
   ```env
   APP_ENV=production
   SECRET_KEY=<strong-random-64-char-hex>
   USE_AWS=true
   STORAGE_BACKEND=dynamodb
   AWS_REGION=us-east-1
   SNS_TOPIC_ARN=<arn-from-aws_setup>
   USE_SES=true
   SES_SENDER_EMAIL=tickets@yourdomain.com
   SESSION_COOKIE_SECURE=true
   ```
6. **Deploy with Gunicorn + Nginx**:
   - Copy code to `/opt/sportsphere`, install `.venv` dependencies, copy `deploy/sportsphere.service` to `/etc/systemd/system/` and `deploy/nginx.conf` to `/etc/nginx/sites-enabled/`.
   - Enable and start: `sudo systemctl enable --now sportsphere && sudo systemctl reload nginx`.

---

## AI / ML Transparency Notice

- **Event Recommendations** (`TfidfVectorizer` + `cosine_similarity`), **Event Popularity Analysis** (`pandas`), and **Smart Event Search** run live against the active database.
- **Attendance Prediction** (`RandomForestRegressor`) and **Anomaly/Fraud Detection** (`IsolationForest`) are trained on clearly labeled synthetic demonstration datasets (`ai/data/sample_historical_events.csv` and `ai/data/sample_booking_anomalies.csv`) because a new college project deployment starts without years of historical production records. Model metrics (MAE, R&sup2;) and data-source labels are shown transparently on the Admin Dashboard and `/health`.

---

## Running Tests

```powershell
cd C:\Users\gdastagiri\.gemini\antigravity\scratch\SportSphere
.\.venv\Scripts\python.exe -m pytest -v
```
