"""Real-time JSON telemetry, QR ticket verification/check-in, and Razorpay webhook endpoints."""

from __future__ import annotations

import json

from flask import Blueprint, current_app, jsonify, request

from sportsphere.auth import get_current_user, role_required
from sportsphere.routes.attendee import finalize_verified_payment_and_issue_ticket
from sportsphere.services.storage import BookingError

api_bp = Blueprint("api", __name__, url_prefix="/api")
webhook_bp = Blueprint("webhook", __name__, url_prefix="/webhooks")


@api_bp.route("/metrics/live")
def live_metrics():
    """Return real-time platform event occupancy, sales, and cloud health metrics."""
    user = get_current_user()
    include_all = bool(user and user.get("role") == "admin")
    events = current_app.repo.list_events(include_all=include_all)

    event_summaries = []
    for e in events:
        cap = max(1, int(e.get("total_capacity", 1)))
        sold = int(e.get("tickets_sold", 0))
        event_summaries.append(
            {
                "event_id": e["event_id"],
                "title": e["title"],
                "sport": e["sport"],
                "status": e["status"],
                "tickets_sold": sold,
                "available_tickets": int(e.get("available_tickets", 0)),
                "total_capacity": cap,
                "checked_in_count": int(e.get("checked_in_count", 0)),
                "occupancy_pct": min(100.0, round((sold / cap) * 100, 1)),
                "revenue": round(float(e.get("revenue", 0.0)), 2) if user and user.get("role") in ("admin", "organizer") else None,
            }
        )

    return jsonify(
        {
            "total_events": len(events),
            "total_tickets_sold": sum(item["tickets_sold"] for item in event_summaries),
            "total_checked_in": sum(item["checked_in_count"] for item in event_summaries),
            "events": event_summaries,
            "cloud": {
                "storage": current_app.repo.backend_info(),
                "sns": current_app.sns.status_info(),
            },
        }
    )


@api_bp.route("/events/<event_id>/live")
def event_live(event_id: str):
    """Return real-time tier inventory and attendance for a specific event."""
    event = current_app.repo.get_event(event_id)
    if not event:
        return jsonify({"error": "Event not found"}), 404

    cap = max(1, int(event.get("total_capacity", 1)))
    sold = int(event.get("tickets_sold", 0))
    return jsonify(
        {
            "event_id": event["event_id"],
            "status": event["status"],
            "tickets_sold": sold,
            "available_tickets": int(event.get("available_tickets", 0)),
            "total_capacity": cap,
            "checked_in_count": int(event.get("checked_in_count", 0)),
            "occupancy_pct": min(100.0, round((sold / cap) * 100, 1)),
            "tiers": event.get("tiers", {}),
        }
    )


@api_bp.route("/notifications/recent")
@role_required("admin", "organizer")
def recent_notifications():
    """Return latest SNS notifications & platform events for live dashboard polling."""
    logs = current_app.repo.list_audit_logs(limit=25)
    return jsonify({"logs": logs})


@api_bp.route("/tickets/verify/<code>")
@role_required("admin", "organizer")
def verify_ticket(code: str):
    """Inspect a ticket by pass code or QR verification token without checking it in."""
    ticket = current_app.repo.get_ticket_by_code_or_token(code)
    if not ticket:
        return jsonify({"valid": False, "status_label": "INVALID", "error": "Ticket code or token not found"}), 404

    event = current_app.repo.get_event(ticket["event_id"])
    if ticket.get("checked_in") or ticket.get("used"):
        status_label = "ALREADY USED"
        valid = False
    elif ticket.get("status") != "confirmed" or ticket.get("payment_status", "paid") not in ("paid", "captured", "confirmed"):
        status_label = "INVALID"
        valid = False
    elif not event or event.get("status") == "cancelled":
        status_label = "INVALID"
        valid = False
    else:
        status_label = "VALID"
        valid = True

    return jsonify(
        {
            "valid": valid,
            "status_label": status_label,
            "ticket": {
                "ticket_id": ticket["ticket_id"],
                "ticket_code": ticket["ticket_code"],
                "event_title": ticket["event_title"],
                "venue": ticket.get("venue"),
                "event_date": ticket.get("event_date"),
                "user_name": ticket["user_name"],
                "tier": ticket["tier"],
                "quantity": ticket["quantity"],
                "seats": ticket.get("seats", []),
                "payment_status": ticket.get("payment_status", "paid"),
                "status": ticket["status"],
                "checked_in": ticket.get("checked_in", False),
                "checked_in_at": ticket.get("checked_in_at"),
            },
        }
    )


@api_bp.route("/tickets/checkin", methods=["POST"])
@role_required("admin", "organizer")
def api_checkin_ticket():
    """Atomically validate and mark a scanned QR ticket as USED (VALID | ALREADY USED | INVALID)."""
    user = get_current_user()
    payload = request.get_json(silent=True) or {}
    code_or_token = (payload.get("code") or request.form.get("code") or "").strip()
    if not code_or_token:
        return jsonify({"valid": False, "status_label": "INVALID", "error": "Empty QR payload"}), 400

    existing = current_app.repo.get_ticket_by_code_or_token(code_or_token)
    if not existing:
        return jsonify({"valid": False, "status_label": "INVALID", "error": "Ticket not found in DynamoDB registry"}), 404

    if existing.get("checked_in") or existing.get("used"):
        return (
            jsonify(
                {
                    "valid": False,
                    "status_label": "ALREADY USED",
                    "error": f"Already scanned at {existing.get('checked_in_at')}",
                    "ticket": {
                        "ticket_code": existing["ticket_code"],
                        "event_title": existing["event_title"],
                        "user_name": existing["user_name"],
                        "tier": existing["tier"],
                        "checked_in_at": existing.get("checked_in_at"),
                    },
                }
            ),
            409,
        )

    try:
        checked = current_app.repo.checkin_ticket(
            ticket_code=code_or_token,
            actor_user_id=user["user_id"],
            is_admin=(user["role"] == "admin"),
        )
    except BookingError as exc:
        return jsonify({"valid": False, "status_label": "INVALID", "error": str(exc)}), 400

    current_app.sns.publish(
        subject=f"QR Gate Entry: {checked['ticket_code']}",
        message=f"Ticket {checked['ticket_code']} scanned and marked USED for {checked['user_name']}.",
        event_type="TICKET_CHECKIN",
        actor=user["email"],
        metadata={"ticket_id": checked["ticket_id"], "event_id": checked["event_id"]},
        target_user_id=checked["user_id"],
    )

    return jsonify(
        {
            "valid": True,
            "status_label": "VALID",
            "message": f"Entry approved! {checked['ticket_code']} marked USED.",
            "ticket": {
                "ticket_id": checked["ticket_id"],
                "ticket_code": checked["ticket_code"],
                "event_title": checked["event_title"],
                "user_name": checked["user_name"],
                "tier": checked["tier"],
                "quantity": checked["quantity"],
                "seats": checked.get("seats", []),
                "checked_in_at": checked["checked_in_at"],
            },
        }
    )


@webhook_bp.route("/razorpay", methods=["POST"])
def razorpay_webhook():
    """Handle Razorpay webhooks (payment.captured, payment.failed) with HMAC signature verification."""
    raw_body = request.get_data()
    sig = request.headers.get("X-Razorpay-Signature", "")
    if not current_app.razorpay.verify_webhook_signature(raw_body, sig):
        current_app.repo.log_event(
            category="SECURITY",
            action="RAZORPAY_WEBHOOK_REJECTED",
            actor="razorpay_webhook",
            details={"reason": "Invalid X-Razorpay-Signature"},
        )
        return jsonify({"error": "Invalid webhook signature"}), 400

    try:
        data = json.loads(raw_body.decode("utf-8"))
    except Exception:
        return jsonify({"error": "Invalid JSON"}), 400

    event_name = data.get("event", "")
    entity = data.get("payload", {}).get("payment", {}).get("entity", {})
    rzp_order_id = entity.get("order_id", "")
    rzp_payment_id = entity.get("id", "")

    payment = current_app.repo.get_payment_by_order_id(rzp_order_id)
    if not payment:
        return jsonify({"status": "ignored", "reason": "Order not found"}), 200

    if event_name == "payment.captured":
        if payment.get("status") == "captured" and payment.get("ticket_id"):
            return jsonify({"status": "already_processed", "ticket_id": payment["ticket_id"]}), 200
        try:
            result = finalize_verified_payment_and_issue_ticket(
                payment=payment,
                razorpay_payment_id=rzp_payment_id,
                payment_method="RAZORPAY_WEBHOOK",
            )
            return jsonify({"status": "processed", "ticket_id": result["ticket"]["ticket_id"]}), 200
        except BookingError as exc:
            current_app.repo.update_payment(payment["payment_id"], {"status": "failed", "failure_reason": str(exc)})
            return jsonify({"status": "booking_failed", "error": str(exc)}), 200

    if event_name == "payment.failed":
        if payment.get("status") != "captured":
            current_app.repo.update_payment(
                payment["payment_id"],
                {
                    "status": "failed",
                    "razorpay_payment_id": rzp_payment_id,
                    "failure_reason": entity.get("error_description", "Payment failed via webhook"),
                },
            )
        return jsonify({"status": "recorded_failure"}), 200

    return jsonify({"status": "ignored", "event": event_name}), 200
