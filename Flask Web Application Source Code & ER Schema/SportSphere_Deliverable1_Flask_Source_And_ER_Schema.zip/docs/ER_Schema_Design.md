# SportSphere — Entity-Relationship (ER) Schema Design

SportSphere uses a **6-table Amazon DynamoDB schema** (mirrored identically by `LocalJSONRepository` in `sportsphere/services/storage.py`) designed for atomic ticket inventory updates, seat conflict prevention, Razorpay payment verification, and tamper-resistant QR gate check-in.

---

## Entity-Relationship Diagram

```mermaid
erDiagram
    USERS ||--o{ EVENTS : "organizes (organizer_id)"
    USERS ||--o{ TICKETS : "books (user_id)"
    USERS ||--o{ PAYMENTS : "initiates (user_id)"
    USERS ||--o{ NOTIFICATIONS : "receives (user_id)"
    EVENTS ||--o{ TICKETS : "issues (event_id)"
    EVENTS ||--o{ PAYMENTS : "bills_for (event_id)"
    PAYMENTS ||--o| TICKETS : "unlocks (ticket_id)"
    TICKETS ||--o{ AUDIT_LOGS : "records_email_and_checkin"

    USERS {
        string user_id PK "Hash Key (usr_...)"
        string email UK "GSI: email-index"
        string name
        string password_hash
        string role "attendee | organizer | admin"
        string organization
        string phone
        string city
        list favorite_sports
        string status "active | suspended"
        string created_at
        string updated_at
    }

    EVENTS {
        string event_id PK "Hash Key (evt_...)"
        string sport "GSI: sport-date-index (PK)"
        string event_date "GSI: sport-date-index (SK)"
        string event_time
        string title
        string teams
        string venue
        string city
        string description
        string organizer_id FK "References USERS.user_id"
        string organizer_name
        string status "pending | approved | live | cancelled | completed"
        int total_capacity
        int available_tickets
        int tickets_sold
        int checked_in_count
        float revenue
        map tiers "VIP, Premium, Standard {price, total, available, sold}"
        list booked_seats
        string registration_deadline
        string image_file
        bool featured
        string created_at
        string updated_at
    }

    TICKETS {
        string ticket_id PK "Hash Key (tkt_...)"
        string ticket_code UK "GSI: ticket_code-index"
        string verification_token UK "GSI: verification_token-index"
        string user_id FK "GSI: user_id-index (PK)"
        string booked_at "GSI: user_id-index (SK)"
        string event_id FK "GSI: event_id-index"
        string payment_id FK "References PAYMENTS.payment_id"
        string razorpay_order_id
        string razorpay_payment_id
        string payment_method "RAZORPAY | RAZORPAY_TEST | QR_UPI"
        string payment_status "paid | captured"
        string tier "VIP | Premium | Standard"
        int quantity
        list seats
        float unit_price
        float total_price
        string status "confirmed | cancelled"
        bool checked_in
        bool used
        string checked_in_at
        string checked_in_by
        string pdf_filename
    }

    PAYMENTS {
        string payment_id PK "Hash Key (pay_...)"
        string order_id
        string razorpay_order_id "GSI: razorpay_order_id-index"
        string razorpay_payment_id
        string user_id FK "GSI: user_id-index (PK)"
        string created_at "GSI: user_id-index (SK)"
        string event_id FK "References EVENTS.event_id"
        string ticket_id FK "References TICKETS.ticket_id"
        string tier
        int quantity
        list seats
        float unit_price
        float amount_inr
        int amount_paise
        string currency "INR"
        string method "RAZORPAY | RAZORPAY_TEST | QR_UPI"
        string status "pending | captured | failed"
        string failure_reason
        string updated_at
    }

    NOTIFICATIONS {
        string notification_id PK "Hash Key (ntf_...)"
        string user_id FK "GSI: user_id-index (PK) or ALL"
        string created_at "GSI: user_id-index (SK)"
        string title
        string message
        string event_type "TICKET_BOOKED | PAYMENT_FAILED | SYSTEM_BOOTSTRAP"
        bool read
        string read_at
        map metadata
    }

    AUDIT_LOGS {
        string log_id PK "Hash Key (log_... or email_<ticket_id>)"
        string timestamp
        string category "SECURITY | SNS_NOTIFICATION | ADMIN_GOVERNANCE"
        string action
        string actor
        map details
    }
```

---

## DynamoDB Tables & Global Secondary Indexes (GSIs)

| # | Table Name | Partition Key (PK) | Global Secondary Indexes (GSIs) | Core Integrity Rules |
| :- | :--- | :--- | :--- | :--- |
| 1 | `SportSphere_Users` | `user_id` (`S`) | `email-index` (`email`) | Unique email check before user creation |
| 2 | `SportSphere_Events` | `event_id` (`S`) | `sport-date-index` (`sport` HASH, `event_date` RANGE) | `ConditionExpression` prevents overselling (`tiers.#tier.available >= :qty`) |
| 3 | `SportSphere_Tickets` | `ticket_id` (`S`) | `user_id-index` (`user_id`, `booked_at`), `ticket_code-index`, `verification_token-index`, `event_id-index` | Atomic check-in (`checked_in = :false`) blocks duplicate entry |
| 4 | `SportSphere_Payments` | `payment_id` (`S`) | `razorpay_order_id-index`, `user_id-index` (`user_id`, `created_at`) | Idempotent payment capture; tickets never issued before signature verification |
| 5 | `SportSphere_Notifications` | `notification_id` (`S`) | `user_id-index` (`user_id`, `created_at`) | Stores per-user & broadcast (`ALL`) SNS/in-app alerts |
| 6 | `SportSphere_AuditLogs` | `log_id` (`S`) | — | Security events, admin actions, SNS dispatches, and email outbox records |
