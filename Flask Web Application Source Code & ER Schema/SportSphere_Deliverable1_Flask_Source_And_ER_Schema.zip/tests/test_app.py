"""Comprehensive test suite for SportSphere (all 16 pages, RBAC, Razorpay, ReportLab PDF, QR, AWS DynamoDB/SNS/SES via moto, and AI/ML)."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from unittest.mock import MagicMock, patch

import boto3
import pytest
from moto import mock_aws

from config import TestConfig
from sportsphere import create_app
from sportsphere.services.email_service import EmailService
from sportsphere.services.sns_service import SNSService
from sportsphere.services.storage import BookingError, DynamoDBRepository
from sportsphere.services.ticket_service import build_qr_payload, generate_ticket_pdf


@pytest.fixture()
def app(tmp_path):
    db_file = tmp_path / "test_db.json"
    tickets_dir = tmp_path / "generated_tickets"

    class LocalTestConfig(TestConfig):
        LOCAL_DB_PATH = str(db_file)
        GENERATED_TICKETS_DIR = str(tickets_dir)
        SEED_DEMO_DATA = True

    application = create_app(LocalTestConfig)
    return application


@pytest.fixture()
def client(app):
    return app.test_client()


def _login(client, email: str, password: str):
    return client.post("/login", data={"email": email, "password": password}, follow_redirects=True)


def test_landing_page_smart_events_and_health(client):
    # Public landing page
    landing = client.get("/")
    assert landing.status_code == 200
    assert b"Experience Sports" in landing.data
    assert b"Beyond Limits" in landing.data
    assert b"Explore Events" in landing.data
    assert b"Register Now" in landing.data

    # Sports events catalog & smart search
    catalog = client.get("/events")
    assert catalog.status_code == 200
    assert b"Continental Champions Cup Final" in catalog.data
    assert b"Premier T20 Night Derby" in catalog.data
    # Pending event must not appear in public catalog
    assert b"Velocity Night Grand Prix Qualifying" not in catalog.data

    # Filter by sport + location + max_price
    filtered = client.get("/events?sport=Cricket&location=Hyderabad&max_price=1000")
    assert filtered.status_code == 200
    assert b"Premier T20 Night Derby" in filtered.data
    assert b"Continental Champions Cup Final" not in filtered.data

    # Health endpoint
    health = client.get("/health")
    assert health.status_code == 200
    payload = health.get_json()
    assert payload["status"] == "ok"
    assert payload["storage"]["backend"] == "local"
    assert payload["ml_attendance_model"]["is_synthetic_demo_data"] is True


def test_rbac_enforcement_across_roles(client):
    assert client.get("/dashboard").status_code == 302
    assert client.get("/organizer/").status_code == 302
    assert client.get("/admin/").status_code == 302
    assert client.get("/api/notifications/recent").status_code == 401

    _login(client, "attendee@sportsphere.io", "Attendee@123")
    assert client.get("/dashboard").status_code == 200
    assert client.get("/profile").status_code == 200
    assert client.get("/notifications").status_code == 200
    assert client.get("/payments").status_code == 200
    assert client.get("/organizer/").status_code == 403
    assert client.get("/admin/").status_code == 403
    assert client.get("/admin/verify").status_code == 403
    assert client.get("/api/notifications/recent").status_code == 403
    client.post("/logout")

    _login(client, "organizer@sportsphere.io", "Organizer@123")
    assert client.get("/organizer/").status_code == 200
    assert client.get("/admin/verify").status_code == 200
    assert client.get("/admin/").status_code == 403
    client.post("/logout")

    _login(client, "admin@sportsphere.io", "Admin@123")
    assert client.get("/admin/").status_code == 200
    assert client.get("/admin/events").status_code == 200
    assert client.get("/admin/verify").status_code == 200
    assert client.get("/organizer/").status_code == 200
    assert client.get("/admin/export/bookings.csv").status_code == 200
    assert client.get("/admin/export/revenue.csv").status_code == 200


def test_registration_profile_and_duplicate_email_blocked(client):
    res = client.post(
        "/register",
        data={
            "name": "Samira Patel",
            "email": "samira@example.com",
            "password": "Password123",
            "city": "Mumbai",
            "role": "attendee",
            "favorite_sports": ["Cricket", "Badminton"],
        },
        follow_redirects=True,
    )
    assert res.status_code == 200
    assert b"Samira Patel" in res.data

    prof = client.post(
        "/profile",
        data={"name": "Samira R. Patel", "phone": "9998887776", "city": "Pune", "favorite_sports": ["Cricket"]},
        follow_redirects=True,
    )
    assert prof.status_code == 200
    assert b"Samira R. Patel" in prof.data
    client.post("/logout")

    dup = client.post(
        "/register",
        data={"name": "Duplicate", "email": "samira@example.com", "password": "Password123", "role": "attendee"},
    )
    assert dup.status_code == 409


def test_event_lifecycle_razorpay_pdf_qr_and_atomic_checkin(app, client):
    # 1. Organizer creates event (defaults to pending)
    _login(client, "organizer@sportsphere.io", "Organizer@123")
    create_res = client.post(
        "/organizer/events/new",
        data={
            "title": "Metro Indoor Athletics",
            "sport": "Athletics",
            "teams": "National Track Invitational",
            "venue": "Olympic Dome",
            "city": "Pune",
            "event_date": "2027-05-20",
            "event_time": "17:00",
            "registration_deadline": "2027-05-19",
            "description": "Sprint and relay finals.",
            "vip_price": "150",
            "vip_total": "2",
            "premium_price": "80",
            "premium_total": "5",
            "standard_price": "35",
            "standard_total": "10",
        },
        follow_redirects=True,
    )
    assert create_res.status_code == 200
    assert b"Metro Indoor Athletics" in create_res.data
    client.post("/logout")

    created_evt = next(e for e in app.repo.list_events(include_all=True) if e["title"] == "Metro Indoor Athletics")
    assert created_evt["status"] == "pending"

    # 2. Admin approves it to live
    _login(client, "admin@sportsphere.io", "Admin@123")
    approve_res = client.post(
        f"/admin/events/{created_evt['event_id']}/status",
        data={"status": "live"},
        follow_redirects=True,
    )
    assert approve_res.status_code == 200
    assert app.repo.get_event(created_evt["event_id"])["status"] == "live"
    client.post("/logout")

    # 3. Attendee tries to overbook VIP (only 2 available)
    _login(client, "attendee@sportsphere.io", "Attendee@123")
    overbook = client.post(
        f"/events/{created_evt['event_id']}/book",
        data={"tier": "VIP", "quantity": "3"},
        follow_redirects=True,
    )
    assert b"Only 2 VIP tickets remaining" in overbook.data

    # 4. Attendee initiates booking -> redirected to Razorpay Checkout without issuing ticket yet
    checkout_res = client.post(
        f"/events/{created_evt['event_id']}/book",
        data={"tier": "VIP", "quantity": "2"},
        follow_redirects=True,
    )
    assert checkout_res.status_code == 200
    assert b"Secure Payment Checkout" in checkout_res.data
    # Inventory must NOT be decremented before payment verification
    assert app.repo.get_event(created_evt["event_id"])["tickets_sold"] == 0

    with client.session_transaction() as sess:
        pending = sess["pending_checkout"]
        order_id = pending["order_id"]
        rzp_order_id = pending["razorpay_order_id"]

    # 5. Tampered signature is rejected and issues NO ticket
    bad_verify = client.post(
        f"/checkout/{order_id}/verify",
        data={
            "payment_method": "RAZORPAY_TEST",
            "razorpay_order_id": rzp_order_id,
            "razorpay_payment_id": "pay_tampered_1",
            "razorpay_signature": "invalid-signature",
        },
        follow_redirects=True,
    )
    assert b"Payment Failed or Cancelled" in bad_verify.data
    assert app.repo.get_event(created_evt["event_id"])["tickets_sold"] == 0

    # 6. Re-initiate booking and verify valid Razorpay signature
    client.post(f"/events/{created_evt['event_id']}/book", data={"tier": "VIP", "quantity": "2"}, follow_redirects=True)
    with client.session_transaction() as sess:
        pending = sess["pending_checkout"]
        order_id = pending["order_id"]
        rzp_order_id = pending["razorpay_order_id"]

    rzp_pay_id = "pay_valid_test_123"
    valid_sig = app.razorpay.generate_signature(rzp_order_id, rzp_pay_id)
    confirm = client.post(
        f"/checkout/{order_id}/verify",
        data={
            "payment_method": "RAZORPAY_TEST",
            "razorpay_order_id": rzp_order_id,
            "razorpay_payment_id": rzp_pay_id,
            "razorpay_signature": valid_sig,
            "recipient_email": "attendee@sportsphere.io",
        },
        follow_redirects=True,
    )
    assert confirm.status_code == 200
    assert b"Booking Confirmed!" in confirm.data

    evt_after = app.repo.get_event(created_evt["event_id"])
    assert evt_after["tiers"]["VIP"]["available"] == 0
    assert evt_after["tickets_sold"] == 2
    assert evt_after["revenue"] == 300.0

    # 7. Duplicate verification of same order must NOT create a second ticket
    dup_verify = client.post(
        f"/checkout/{order_id}/verify",
        data={
            "payment_method": "RAZORPAY_TEST",
            "razorpay_order_id": rzp_order_id,
            "razorpay_payment_id": rzp_pay_id,
            "razorpay_signature": valid_sig,
        },
        follow_redirects=True,
    )
    assert b"already verified" in dup_verify.data
    assert app.repo.get_event(created_evt["event_id"])["tickets_sold"] == 2

    user_tickets = app.repo.list_tickets_by_user("usr_fan_01")
    booked_ticket = next(t for t in user_tickets if t["event_id"] == created_evt["event_id"])

    # 8. Download PDF ticket & QR image
    pdf_res = client.get(f"/tickets/{booked_ticket['ticket_id']}/download")
    assert pdf_res.status_code == 200
    assert pdf_res.data.startswith(b"%PDF")

    qr_res = client.get(f"/tickets/{booked_ticket['ticket_id']}/qr.png")
    assert qr_res.status_code == 200
    assert qr_res.content_type == "image/png"
    client.post("/logout")

    # 9. Organizer verifies QR token and atomically marks USED
    _login(client, "organizer@sportsphere.io", "Organizer@123")
    qr_payload = build_qr_payload(booked_ticket)
    verify = client.get(f"/api/tickets/verify/{booked_ticket['ticket_code']}")
    assert verify.status_code == 200
    assert verify.get_json()["status_label"] == "VALID"

    checkin_api = client.post("/api/tickets/checkin", json={"code": qr_payload})
    assert checkin_api.status_code == 200
    assert checkin_api.get_json()["status_label"] == "VALID"
    assert app.repo.get_event(created_evt["event_id"])["checked_in_count"] == 2

    # Second scan is blocked as ALREADY USED
    second_scan = client.post("/api/tickets/checkin", json={"code": qr_payload})
    assert second_scan.status_code == 409
    assert second_scan.get_json()["status_label"] == "ALREADY USED"
    client.post("/logout")

    # 10. Checked-in ticket cannot be cancelled
    _login(client, "attendee@sportsphere.io", "Attendee@123")
    cancel_blocked = client.post(f"/tickets/{booked_ticket['ticket_id']}/cancel", follow_redirects=True)
    assert b"Checked-in tickets cannot be cancelled" in cancel_blocked.data


def test_razorpay_webhook_and_cancel_restores_inventory(app, client):
    _login(client, "attendee@sportsphere.io", "Attendee@123")
    client.post("/events/evt_t20_derby/book", data={"tier": "Standard", "quantity": "2"}, follow_redirects=True)
    with client.session_transaction() as sess:
        rzp_order_id = sess["pending_checkout"]["razorpay_order_id"]

    webhook_payload = json.dumps(
        {
            "event": "payment.captured",
            "payload": {"payment": {"entity": {"id": "pay_wh_999", "order_id": rzp_order_id}}},
        }
    ).encode("utf-8")

    # Bad signature rejected
    bad_wh = client.post("/webhooks/razorpay", data=webhook_payload, headers={"X-Razorpay-Signature": "bad"})
    assert bad_wh.status_code == 400

    # Valid signature processes booking
    good_sig = hmac.new(app.razorpay.webhook_secret.encode("utf-8"), webhook_payload, hashlib.sha256).hexdigest()
    good_wh = client.post("/webhooks/razorpay", data=webhook_payload, headers={"X-Razorpay-Signature": good_sig})
    assert good_wh.status_code == 200
    assert good_wh.get_json()["status"] == "processed"

    # Replaying webhook is idempotent
    replay_wh = client.post("/webhooks/razorpay", data=webhook_payload, headers={"X-Razorpay-Signature": good_sig})
    assert replay_wh.status_code == 200
    assert replay_wh.get_json()["status"] == "already_processed"

    evt_mid = app.repo.get_event("evt_t20_derby")
    assert evt_mid["tickets_sold"] == 2
    assert evt_mid["revenue"] == 1598.0

    # Cancel restores inventory & revenue
    tkt = next(t for t in app.repo.list_tickets_by_user("usr_fan_01") if t["event_id"] == "evt_t20_derby")
    res = client.post(f"/tickets/{tkt['ticket_id']}/cancel", follow_redirects=True)
    assert res.status_code == 200
    assert b"cancelled and seats released" in res.data

    evt_after = app.repo.get_event("evt_t20_derby")
    assert evt_after["tickets_sold"] == 0
    assert evt_after["revenue"] == 0.0
    assert evt_after["tiers"]["Standard"]["available"] == 360


def test_seat_selection_checkout_and_gmail_pdf_attachment(tmp_path):
    class GmailTestConfig(TestConfig):
        LOCAL_DB_PATH = str(tmp_path / "gmail_db.json")
        GENERATED_TICKETS_DIR = str(tmp_path / "pdfs")
        SEED_DEMO_DATA = True
        GMAIL_USER = "sender@gmail.com"
        GMAIL_APP_PASSWORD = "app-password-16ch"

    app = create_app(GmailTestConfig)
    client = app.test_client()

    client.post(
        "/register",
        data={"name": "Priya Nair", "email": "priya.nair@gmail.com", "password": "StrongPassword1", "role": "attendee"},
        follow_redirects=True,
    )

    seat_page = client.get("/events/evt_t20_derby/seats")
    assert seat_page.status_code == 200
    assert b"VIP-A1" in seat_page.data

    chk = client.post(
        "/events/evt_t20_derby/checkout",
        data={"tier": "VIP", "selected_seats": "VIP-A1,VIP-A2"},
        follow_redirects=True,
    )
    assert chk.status_code == 200
    assert b"VIP-A1, VIP-A2" in chk.data
    assert b"7998.00" in chk.data

    with client.session_transaction() as sess:
        order_id = sess["pending_checkout"]["order_id"]
        rzp_order_id = sess["pending_checkout"]["razorpay_order_id"]

    rzp_pay_id = "pay_priya_01"
    sig = app.razorpay.generate_signature(rzp_order_id, rzp_pay_id)

    mock_smtp = MagicMock()
    with patch("sportsphere.services.email_service.smtplib.SMTP", return_value=mock_smtp):
        mock_smtp.__enter__.return_value = mock_smtp
        confirm = client.post(
            f"/checkout/{order_id}/verify",
            data={
                "payment_method": "RAZORPAY_TEST",
                "razorpay_order_id": rzp_order_id,
                "razorpay_payment_id": rzp_pay_id,
                "razorpay_signature": sig,
                "recipient_email": "priya.nair@gmail.com",
            },
            follow_redirects=True,
        )

    assert confirm.status_code == 200
    assert b"Booking Confirmed!" in confirm.data
    assert b"sent_gmail_smtp" in confirm.data
    mock_smtp.login.assert_called_once_with("sender@gmail.com", "app-password-16ch")
    mock_smtp.sendmail.assert_called_once()

    # Double-booking same seat is rejected
    dup_chk = client.post(
        "/events/evt_t20_derby/checkout",
        data={"tier": "VIP", "selected_seats": "VIP-A1"},
        follow_redirects=True,
    )
    assert b"were just taken" in dup_chk.data


def test_live_telemetry_and_csrf_protection(tmp_path):
    class CsrfTestConfig(TestConfig):
        LOCAL_DB_PATH = str(tmp_path / "csrf_db.json")
        GENERATED_TICKETS_DIR = str(tmp_path / "pdfs")
        SEED_DEMO_DATA = True
        ENFORCE_CSRF_IN_TESTS = True

    app = create_app(CsrfTestConfig)
    client = app.test_client()

    res = client.post("/login", data={"email": "attendee@sportsphere.io", "password": "Attendee@123"})
    assert res.status_code == 403

    metrics = client.get("/api/metrics/live")
    assert metrics.status_code == 200
    data = metrics.get_json()
    assert data["total_events"] >= 8
    assert data["total_tickets_sold"] == 3


def test_ai_ml_engine_features(app):
    user = app.repo.get_user_by_id("usr_fan_01")
    events = app.repo.list_events(include_all=False)
    tickets = app.repo.list_tickets_by_user("usr_fan_01")

    recs = app.ml.recommend_events(user, events, tickets, top_n=3)
    assert len(recs) == 3
    assert all("ai_reason" in r and "ai_score" in r for r in recs)

    pred = app.ml.predict_attendance(events[0])
    assert 0 <= pred["predicted_attendance"] <= pred["total_capacity"]
    assert pred["model_info"]["is_synthetic_demo_data"] is True

    pop = app.ml.analyze_popularity(events, app.repo.list_all_tickets())
    assert len(pop["sports_ranking"]) >= 1

    # Anomaly detection flags suspicious burst/quantity booking
    suspicious_ticket = {
        "ticket_id": "tkt_fraud_1",
        "ticket_code": "SS-FRD1-0001-9999",
        "user_id": "usr_suspect",
        "user_name": "Suspect Buyer",
        "user_email": "suspect@example.com",
        "event_title": "Test Event",
        "quantity": 10,
        "total_price": 50000.0,
        "status": "confirmed",
        "booked_at": "2027-01-01T12:00:00Z",
    }
    anomalies = app.ml.detect_anomalies([suspicious_ticket], [])
    assert len(anomalies) == 1
    assert anomalies[0]["risk_level"] in ("MEDIUM", "HIGH")


def test_aws_dynamodb_sns_and_ses_integration_with_moto(tmp_path):
    """Verify boto3 DynamoDB conditional updates, atomic check-in, SNS publishing, and SES raw email with PDF."""
    os.environ.setdefault("AWS_ACCESS_KEY_ID", "testing")
    os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "testing")

    with mock_aws():
        ddb = boto3.client("dynamodb", region_name="us-east-1")
        for table_name, pk in (
            ("SportSphere_Users", "user_id"),
            ("SportSphere_Events", "event_id"),
            ("SportSphere_Tickets", "ticket_id"),
            ("SportSphere_Payments", "payment_id"),
            ("SportSphere_Notifications", "notification_id"),
            ("SportSphere_AuditLogs", "log_id"),
        ):
            ddb.create_table(
                TableName=table_name,
                KeySchema=[{"AttributeName": pk, "KeyType": "HASH"}],
                AttributeDefinitions=[{"AttributeName": pk, "AttributeType": "S"}],
                BillingMode="PAY_PER_REQUEST",
            )

        sns_client = boto3.client("sns", region_name="us-east-1")
        topic_arn = sns_client.create_topic(Name="SportSphere-Test")["TopicArn"]

        ses_client = boto3.client("ses", region_name="us-east-1")
        ses_client.verify_email_identity(EmailAddress="tickets@sportsphere.io")

        repo = DynamoDBRepository(
            region_name="us-east-1",
            users_table="SportSphere_Users",
            events_table="SportSphere_Events",
            tickets_table="SportSphere_Tickets",
            audit_table="SportSphere_AuditLogs",
            payments_table="SportSphere_Payments",
            notifications_table="SportSphere_Notifications",
        )
        sns_svc = SNSService(repo=repo, topic_arn=topic_arn, region_name="us-east-1")
        email_svc = EmailService(
            repo=repo,
            use_ses=True,
            ses_sender_email="tickets@sportsphere.io",
            ses_region="us-east-1",
        )

        repo.create_event(
            {
                "event_id": "evt_aws_01",
                "title": "AWS Cloud Bowl",
                "sport": "Football",
                "teams": "EC2 Eagles vs. Dynamo Dragons",
                "venue": "Cloud Stadium",
                "city": "Mumbai",
                "event_date": "2027-06-01",
                "event_time": "19:00",
                "organizer_id": "usr_org",
                "organizer_name": "Cloud Org",
                "status": "approved",
                "total_capacity": 2,
                "available_tickets": 2,
                "tiers": {"VIP": {"price": 100.0, "total": 2, "available": 2, "sold": 0}},
            }
        )

        tkt = repo.book_tickets("usr_1", "Fan One", "fan@aws.io", "evt_aws_01", "VIP", 2)
        assert tkt["total_price"] == 200.0
        assert len(tkt["verification_token"]) >= 20

        # ConditionalCheckFailedException prevents overbooking in DynamoDB
        with pytest.raises(BookingError):
            repo.book_tickets("usr_2", "Fan Two", "fan2@aws.io", "evt_aws_01", "VIP", 1)

        # Atomic check-in succeeds once and blocks duplicate entry
        checked = repo.checkin_ticket(tkt["verification_token"], actor_user_id="usr_org", is_admin=False)
        assert checked["checked_in"] is True
        with pytest.raises(BookingError):
            repo.checkin_ticket(tkt["verification_token"], actor_user_id="usr_org", is_admin=False)

        # SNS publish
        log_entry = sns_svc.publish(
            subject="AWS Booking Alert",
            message=f"Issued {tkt['ticket_code']}",
            event_type="TICKET_BOOKED",
            actor="fan@aws.io",
            target_user_id="usr_1",
        )
        assert log_entry["details"]["delivery_status"] == "delivered_sns"
        assert len(repo.list_notifications_for_user("usr_1")) == 1

        # ReportLab PDF + SES delivery
        pdf_path = generate_ticket_pdf(tkt, str(tmp_path / "aws_pdfs"))
        email_rec = email_svc.send_ticket_email(tkt, recipient_email="fan@aws.io", pdf_path=pdf_path)
        assert email_rec["delivery_status"] == "sent_aws_ses"
        assert email_rec["pdf_attached"] is True
        assert email_rec["ses_message_id"] is not None


def test_admin_event_delete_payment_failure_and_notifications(app, client):
    # 1. Payment failure flow never issues a ticket
    _login(client, "attendee@sportsphere.io", "Attendee@123")
    before_count = len(app.repo.list_tickets_by_user("usr_fan_01"))
    client.post("/events/evt_t20_derby/book", data={"tier": "Standard", "quantity": "1"}, follow_redirects=True)
    with client.session_transaction() as sess:
        order_id = sess["pending_checkout"]["order_id"]

    fail_res = client.post(
        f"/checkout/{order_id}/fail",
        data={"reason": "Card declined in test"},
        follow_redirects=True,
    )
    assert fail_res.status_code == 200
    assert b"Payment Failed or Cancelled" in fail_res.data
    assert len(app.repo.list_tickets_by_user("usr_fan_01")) == before_count

    # Mark all notifications read
    read_res = client.post("/notifications/read-all", follow_redirects=True)
    assert read_res.status_code == 200
    assert b"All notifications marked as read" in read_res.data
    client.post("/logout")

    # 2. Admin can create, edit, and delete an event
    _login(client, "admin@sportsphere.io", "Admin@123")
    client.post(
        "/organizer/events/new",
        data={
            "title": "Kabaddi Exhibition Cup",
            "sport": "Kabaddi",
            "teams": "Titans vs Warriors",
            "venue": "Indoor Arena",
            "city": "Chennai",
            "event_date": "2027-08-10",
            "event_time": "19:00",
            "vip_price": "1200",
            "vip_total": "10",
            "premium_price": "700",
            "premium_total": "20",
            "standard_price": "300",
            "standard_total": "50",
            "status": "approved",
        },
        follow_redirects=True,
    )
    created = next(e for e in app.repo.list_events(include_all=True) if e["title"] == "Kabaddi Exhibition Cup")
    del_res = client.post(f"/admin/events/{created['event_id']}/delete", follow_redirects=True)
    assert del_res.status_code == 200
    assert app.repo.get_event(created["event_id"]) is None
