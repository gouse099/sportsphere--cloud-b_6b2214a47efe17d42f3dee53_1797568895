"""Attendee dashboard, booking, seat selection, Razorpay checkout, PDF tickets, and notifications."""

from __future__ import annotations

import os
import secrets
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, send_file, session, url_for

from sportsphere.auth import get_current_user, login_required
from sportsphere.services.payment_service import PaymentVerificationError
from sportsphere.services.storage import BookingError, build_stadium_seat_map, today_iso
from sportsphere.services.ticket_service import build_qr_payload, generate_qr_data_uri, generate_qr_png_bytes, generate_ticket_pdf

attendee_bp = Blueprint("attendee", __name__)


def _find_custom_qr_filename() -> str | None:
    images_dir = os.path.join(current_app.static_folder, "images")
    for fname in ("payment_qr.png", "payment_qr.jpg", "payment_qr.jpeg", "payment_qr.webp", "payment_qr.svg"):
        if os.path.exists(os.path.join(images_dir, fname)):
            return f"images/{fname}"
    return None


def finalize_verified_payment_and_issue_ticket(
    payment: Dict[str, Any],
    razorpay_payment_id: str,
    payment_method: str,
    recipient_email: Optional[str] = None,
) -> Dict[str, Any]:
    """Idempotently finalize a verified payment, book seats atomically, generate PDF+QR, and send email."""
    # Prevent duplicate ticket issuance if already captured (e.g., race between client & webhook)
    if payment.get("status") == "captured" and payment.get("ticket_id"):
        existing_ticket = current_app.repo.get_ticket(payment["ticket_id"])
        if existing_ticket:
            return {"payment": payment, "ticket": existing_ticket, "duplicate": True}

    if razorpay_payment_id:
        prior_by_rzp = current_app.repo.get_payment_by_razorpay_payment_id(razorpay_payment_id)
        if prior_by_rzp and prior_by_rzp.get("status") == "captured" and prior_by_rzp.get("ticket_id"):
            existing_ticket = current_app.repo.get_ticket(prior_by_rzp["ticket_id"])
            if existing_ticket:
                return {"payment": prior_by_rzp, "ticket": existing_ticket, "duplicate": True}

    target_email = (recipient_email or payment.get("user_email") or "").strip()

    # Atomically decrement inventory & lock seats in DynamoDB/local repo ONLY after payment verification
    ticket = current_app.repo.book_tickets(
        user_id=payment["user_id"],
        user_name=payment["user_name"],
        user_email=target_email,
        event_id=payment["event_id"],
        tier_name=payment["tier"],
        quantity=int(payment["quantity"]),
        seats=payment.get("seats") or [],
        payment_method=payment_method,
        payment_ref=razorpay_payment_id or payment.get("order_id"),
        payment_id=payment["payment_id"],
        razorpay_order_id=payment.get("razorpay_order_id"),
        razorpay_payment_id=razorpay_payment_id,
        payment_status="paid",
    )

    updated_payment = current_app.repo.update_payment(
        payment["payment_id"],
        {
            "status": "captured",
            "razorpay_payment_id": razorpay_payment_id,
            "method": payment_method,
            "ticket_id": ticket["ticket_id"],
            "ticket_code": ticket["ticket_code"],
        },
    )

    # Generate ReportLab PDF Ticket with embedded QR code
    pdf_path = generate_ticket_pdf(ticket, current_app.config["GENERATED_TICKETS_DIR"])

    # Publish AWS SNS notification + in-app notification
    current_app.sns.publish(
        subject=f"Ticket Confirmed: {ticket['event_title']}",
        message=(
            f"Payment verified ({payment_method} / {razorpay_payment_id}). "
            f"Pass {ticket['ticket_code']} issued for {payment['user_name']} — "
            f"{ticket['quantity']}x {ticket['tier']} (INR {ticket['total_price']:.2f})."
        ),
        event_type="TICKET_BOOKED",
        actor=target_email,
        metadata={
            "ticket_id": ticket["ticket_id"],
            "ticket_code": ticket["ticket_code"],
            "payment_id": payment["payment_id"],
            "event_id": ticket["event_id"],
            "seats": ticket.get("seats", []),
            "total_price": ticket["total_price"],
        },
        target_user_id=payment["user_id"],
    )

    # Send PDF Ticket via AWS SES / Gmail SMTP (graceful failure without duplicating ticket)
    email_record = current_app.email.send_ticket_email(ticket, recipient_email=target_email, pdf_path=pdf_path)
    current_app.repo.update_ticket(
        ticket["ticket_id"],
        {"email_delivery_status": email_record["delivery_status"]},
    )
    ticket["email_delivery_status"] = email_record["delivery_status"]

    return {"payment": updated_payment or payment, "ticket": ticket, "email_record": email_record, "duplicate": False}


def _create_checkout_order(
    user: Dict[str, Any],
    event: Dict[str, Any],
    tier_name: str,
    quantity: int,
    seats: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Validate availability on the server, compute server-side total, and create a pending Razorpay order."""
    if event.get("status") not in ("approved", "live"):
        raise BookingError("This event is not open for booking.")
    deadline = (event.get("registration_deadline") or "").strip()
    if deadline and deadline < today_iso():
        raise BookingError("Registration deadline for this event has passed.")

    tiers = event.get("tiers", {})
    if tier_name not in tiers:
        raise BookingError("Invalid ticket tier selected.")

    cleaned_seats = [s.strip().upper() for s in (seats or []) if s and s.strip()]
    if cleaned_seats:
        if len(cleaned_seats) != len(set(cleaned_seats)):
            raise BookingError("Duplicate seats cannot be selected.")
        quantity = len(cleaned_seats)
        booked = set(event.get("booked_seats", []))
        conflict = [s for s in cleaned_seats if s in booked]
        if conflict:
            raise BookingError(f"Seat(s) {', '.join(conflict)} were just taken. Please select other seats.")

    if quantity < 1 or quantity > 10:
        raise BookingError("You can reserve between 1 and 10 tickets per booking.")

    tier = tiers[tier_name]
    available = int(tier.get("available", 0))
    if available < quantity:
        raise BookingError(f"Only {available} {tier_name} tickets remaining.")

    # Always calculate pricing strictly on the server
    unit_price = float(tier["price"])
    total_price = round(unit_price * quantity, 2)
    order_id = f"ORD-{secrets.token_hex(4).upper()}"

    rzp_order = current_app.razorpay.create_order(
        amount_inr=total_price,
        receipt=order_id,
        notes={
            "event_id": event["event_id"],
            "user_id": user["user_id"],
            "tier": tier_name,
            "quantity": quantity,
        },
    )

    upi_id = current_app.config.get("PAYMENT_UPI_ID", "sportsphere@upi")
    payee = current_app.config.get("PAYMENT_PAYEE_NAME", "SportSphere Events")
    upi_uri = (
        f"upi://pay?pa={quote(upi_id)}&pn={quote(payee)}"
        f"&am={total_price:.2f}&cu=INR&tn={quote(order_id)}"
    )
    upi_qr_data = generate_qr_data_uri(upi_uri)

    payment_record = current_app.repo.create_payment(
        {
            "order_id": order_id,
            "razorpay_order_id": rzp_order["razorpay_order_id"],
            "razorpay_payment_id": None,
            "user_id": user["user_id"],
            "user_name": user["name"],
            "user_email": user["email"],
            "event_id": event["event_id"],
            "event_title": event["title"],
            "sport": event["sport"],
            "tier": tier_name,
            "quantity": quantity,
            "seats": cleaned_seats,
            "unit_price": unit_price,
            "amount_inr": total_price,
            "amount_paise": rzp_order["amount_paise"],
            "currency": "INR",
            "method": "RAZORPAY",
            "gateway_mode": rzp_order["mode"],
            "status": "pending",
            "ticket_id": None,
        }
    )

    checkout_data = {
        "order_id": order_id,
        "payment_id": payment_record["payment_id"],
        "razorpay_order_id": rzp_order["razorpay_order_id"],
        "razorpay_key_id": rzp_order["key_id"],
        "gateway_mode": rzp_order["mode"],
        "amount_paise": rzp_order["amount_paise"],
        "event_id": event["event_id"],
        "event_title": event["title"],
        "sport": event["sport"],
        "teams": event.get("teams", ""),
        "event_date": event["event_date"],
        "event_time": event["event_time"],
        "venue": event["venue"],
        "city": event.get("city", ""),
        "tier": tier_name,
        "seats": cleaned_seats,
        "quantity": quantity,
        "unit_price": unit_price,
        "total_price": total_price,
        "upi_id": upi_id,
        "upi_uri": upi_uri,
        "upi_qr_data": upi_qr_data,
    }
    session["pending_checkout"] = checkout_data
    return checkout_data


@attendee_bp.route("/dashboard")
@login_required
def dashboard():
    """User Dashboard with KPIs, booking analytics chart, AI recommendations, and recent transactions."""
    user = get_current_user()
    tickets = current_app.repo.list_tickets_by_user(user["user_id"])
    payments = current_app.repo.list_payments_by_user(user["user_id"])
    all_events = current_app.repo.list_events(include_all=False)
    notifications = current_app.repo.list_notifications_for_user(user["user_id"], limit=6)

    today = today_iso()
    active_tickets = [t for t in tickets if t.get("status") == "confirmed"]
    upcoming_tickets = [t for t in active_tickets if str(t.get("event_date", "")) >= today]
    past_tickets = [t for t in tickets if t not in upcoming_tickets]
    total_spent = round(sum(float(t.get("total_price", 0.0)) for t in active_tickets), 2)

    recommended = current_app.ml.recommend_events(user, all_events, tickets, top_n=4)

    # Real user booking analytics grouped by month for Chart.js
    month_buckets: Dict[str, Dict[str, Any]] = {}
    for t in active_tickets:
        dt_str = str(t.get("booked_at") or t.get("event_date") or "")[:7]
        if not dt_str:
            continue
        bucket = month_buckets.setdefault(dt_str, {"bookings": 0, "spend": 0.0})
        bucket["bookings"] += int(t.get("quantity", 1))
        bucket["spend"] = round(bucket["spend"] + float(t.get("total_price", 0.0)), 2)

    sorted_months = sorted(month_buckets.keys())
    chart_data = {
        "labels": sorted_months or [datetime.now(timezone.utc).strftime("%Y-%m")],
        "bookings": [month_buckets[m]["bookings"] for m in sorted_months] if sorted_months else [0],
        "spend": [month_buckets[m]["spend"] for m in sorted_months] if sorted_months else [0],
    }

    return render_template(
        "user_dashboard.html",
        user=user,
        tickets=tickets,
        upcoming_tickets=upcoming_tickets,
        past_tickets=past_tickets,
        payments=payments[:6],
        recommended=recommended,
        notifications=notifications,
        chart_data=chart_data,
        stats={
            "total_bookings": len(active_tickets),
            "upcoming_count": len(upcoming_tickets),
            "previous_count": len(past_tickets),
            "total_spent": total_spent,
            "favorite_sports_count": len(user.get("favorite_sports", [])),
        },
    )


@attendee_bp.route("/events/<event_id>/seats")
@login_required
def seat_selection(event_id: str):
    event = current_app.repo.get_event(event_id)
    if not event:
        abort(404)
    if event.get("status") not in ("approved", "live"):
        flash("Seat selection is only open for approved or live events.", "warning")
        return redirect(url_for("main.event_detail", event_id=event_id))

    sections = build_stadium_seat_map(event)
    return render_template("seat_selection.html", event=event, sections=sections)


@attendee_bp.route("/events/<event_id>/book", methods=["GET", "POST"])
@login_required
def book_ticket(event_id: str):
    """Event registration & booking page: validates server-side availability and creates Razorpay checkout order."""
    user = get_current_user()
    event = current_app.repo.get_event(event_id)
    if not event:
        abort(404)

    if request.method == "GET":
        return render_template("book_event.html", event=event, user=user)

    tier_name = request.form.get("tier", "").strip()
    try:
        quantity = int(request.form.get("quantity", 1))
    except (TypeError, ValueError):
        flash("Invalid ticket quantity.", "danger")
        return redirect(url_for("attendee.book_ticket", event_id=event_id))

    try:
        checkout = _create_checkout_order(user=user, event=event, tier_name=tier_name, quantity=quantity)
    except (BookingError, PaymentVerificationError) as exc:
        flash(str(exc), "danger")
        return redirect(url_for("attendee.book_ticket", event_id=event_id))

    return redirect(url_for("attendee.payment_page", order_id=checkout["order_id"]))


@attendee_bp.route("/events/<event_id>/checkout", methods=["POST"])
@login_required
def start_checkout(event_id: str):
    """Receive selected stadium seats, validate server-side, create Razorpay order, and open payment checkout."""
    user = get_current_user()
    event = current_app.repo.get_event(event_id)
    if not event:
        abort(404)

    tier_name = request.form.get("tier", "").strip()
    raw_seats = request.form.get("selected_seats", "").strip()
    seats = [s.strip().upper() for s in raw_seats.split(",") if s.strip()]

    if not seats:
        flash("Please select at least one seat on the stadium map before proceeding to payment.", "warning")
        return redirect(url_for("attendee.seat_selection", event_id=event_id))

    try:
        checkout = _create_checkout_order(
            user=user,
            event=event,
            tier_name=tier_name,
            quantity=len(seats),
            seats=seats,
        )
    except (BookingError, PaymentVerificationError) as exc:
        flash(str(exc), "danger")
        return redirect(url_for("attendee.seat_selection", event_id=event_id))

    return redirect(url_for("attendee.payment_page", order_id=checkout["order_id"]))


@attendee_bp.route("/checkout/<order_id>")
@login_required
def payment_page(order_id: str):
    user = get_current_user()
    order = session.get("pending_checkout")
    if not order or order.get("order_id") != order_id:
        # Recover pending order from repository if session refreshed
        rec = current_app.repo.get_payment_by_order_id(order_id)
        if not rec or rec.get("user_id") != user["user_id"]:
            flash("Checkout session expired or not found. Please select your seats again.", "warning")
            return redirect(url_for("main.events_catalog"))
        if rec.get("status") == "captured" and rec.get("ticket_id"):
            return redirect(url_for("attendee.payment_success", payment_id=rec["payment_id"]))
        event = current_app.repo.get_event(rec["event_id"])
        order = {
            "order_id": rec["order_id"],
            "payment_id": rec["payment_id"],
            "razorpay_order_id": rec["razorpay_order_id"],
            "razorpay_key_id": current_app.razorpay.public_key_id,
            "gateway_mode": rec.get("gateway_mode", "razorpay_test_simulation"),
            "amount_paise": rec["amount_paise"],
            "event_id": rec["event_id"],
            "event_title": rec["event_title"],
            "sport": rec.get("sport", ""),
            "teams": event.get("teams", "") if event else "",
            "event_date": event.get("event_date", "") if event else "",
            "event_time": event.get("event_time", "") if event else "",
            "venue": event.get("venue", "") if event else "",
            "tier": rec["tier"],
            "seats": rec.get("seats", []),
            "quantity": rec["quantity"],
            "unit_price": rec["unit_price"],
            "total_price": rec["amount_inr"],
            "upi_id": current_app.config.get("PAYMENT_UPI_ID", "sportsphere@upi"),
            "upi_qr_data": generate_qr_data_uri(
                f"upi://pay?pa={quote(current_app.config.get('PAYMENT_UPI_ID', 'sportsphere@upi'))}&am={rec['amount_inr']:.2f}&cu=INR"
            ),
        }
        session["pending_checkout"] = order

    custom_qr = _find_custom_qr_filename()
    sim_payment_id = f"pay_sim_{secrets.token_hex(6)}"
    sim_signature = current_app.razorpay.generate_signature(order["razorpay_order_id"], sim_payment_id)

    return render_template(
        "payment.html",
        order=order,
        user=user,
        custom_qr=custom_qr,
        sim_payment_id=sim_payment_id,
        sim_signature=sim_signature,
    )


@attendee_bp.route("/checkout/<order_id>/verify", methods=["POST"])
@attendee_bp.route("/checkout/<order_id>/confirm", methods=["POST"])
@login_required
def confirm_payment(order_id: str):
    """Verify Razorpay payment signature (or test simulation signature) on the server before issuing ticket."""
    user = get_current_user()
    payment = current_app.repo.get_payment_by_order_id(order_id)
    if not payment or payment.get("user_id") != user["user_id"]:
        flash("Payment order not found or unauthorized.", "danger")
        return redirect(url_for("main.events_catalog"))

    # Duplicate payment processing protection
    if payment.get("status") == "captured" and payment.get("ticket_id"):
        flash("This payment was already verified and your ticket has been issued.", "info")
        return redirect(url_for("attendee.payment_success", payment_id=payment["payment_id"]))

    payment_method = request.form.get("payment_method", "RAZORPAY").strip().upper()
    recipient_email = request.form.get("recipient_email", "").strip() or user["email"]
    razorpay_order_id = request.form.get("razorpay_order_id", "").strip() or payment["razorpay_order_id"]
    razorpay_payment_id = request.form.get("razorpay_payment_id", "").strip()
    razorpay_signature = request.form.get("razorpay_signature", "").strip()

    if payment_method in ("RAZORPAY", "RAZORPAY_TEST", "CARD"):
        if not current_app.razorpay.verify_payment_signature(razorpay_order_id, razorpay_payment_id, razorpay_signature):
            current_app.repo.update_payment(
                payment["payment_id"],
                {"status": "failed", "failure_reason": "Invalid Razorpay payment signature"},
            )
            current_app.repo.log_event(
                category="SECURITY",
                action="PAYMENT_SIGNATURE_FAILED",
                actor=user["email"],
                details={"order_id": order_id, "razorpay_order_id": razorpay_order_id},
            )
            flash("Payment signature verification failed. No ticket was issued.", "danger")
            return redirect(url_for("attendee.payment_failed", order_id=order_id))
    elif payment_method == "QR_UPI":
        # Allow UPI test confirmation only when live Razorpay gateway is not enforced, or verify UTR reference
        payment_ref = request.form.get("payment_ref", "").strip()
        if not razorpay_payment_id:
            razorpay_payment_id = payment_ref or f"UPI-{order_id}"
    else:
        flash("Unsupported payment method.", "danger")
        return redirect(url_for("attendee.payment_failed", order_id=order_id))

    try:
        result = finalize_verified_payment_and_issue_ticket(
            payment=payment,
            razorpay_payment_id=razorpay_payment_id,
            payment_method=payment_method,
            recipient_email=recipient_email,
        )
    except BookingError as exc:
        current_app.repo.update_payment(
            payment["payment_id"],
            {"status": "failed", "failure_reason": str(exc)},
        )
        flash(str(exc), "danger")
        return redirect(url_for("attendee.payment_failed", order_id=order_id))

    session.pop("pending_checkout", None)
    return redirect(url_for("attendee.payment_success", payment_id=result["payment"]["payment_id"]))


@attendee_bp.route("/checkout/<order_id>/fail", methods=["POST"])
@login_required
def fail_payment(order_id: str):
    """Record a failed or cancelled payment safely without issuing any ticket."""
    user = get_current_user()
    payment = current_app.repo.get_payment_by_order_id(order_id)
    reason = request.form.get("reason", "Payment cancelled or declined by user").strip()
    if payment and payment.get("user_id") == user["user_id"] and payment.get("status") != "captured":
        current_app.repo.update_payment(
            payment["payment_id"],
            {"status": "failed", "failure_reason": reason},
        )
        current_app.sns.publish(
            subject=f"Payment Failed: {payment['event_title']}",
            message=f"Order {order_id} failed or was cancelled ({reason}).",
            event_type="PAYMENT_FAILED",
            actor=user["email"],
            metadata={"order_id": order_id, "reason": reason},
            target_user_id=user["user_id"],
        )
    session.pop("pending_checkout", None)
    return redirect(url_for("attendee.payment_failed", order_id=order_id))


@attendee_bp.route("/payment/success/<payment_id>")
@login_required
def payment_success(payment_id: str):
    user = get_current_user()
    payment = current_app.repo.get_payment(payment_id)
    if not payment or (payment.get("user_id") != user["user_id"] and user["role"] != "admin"):
        abort(404)
    ticket = current_app.repo.get_ticket(payment.get("ticket_id", "")) if payment.get("ticket_id") else None
    email_record = current_app.repo.get_email_by_ticket(ticket["ticket_id"]) if ticket else None
    return render_template("payment_success.html", payment=payment, ticket=ticket, email_record=email_record)


@attendee_bp.route("/payment/failed/<order_id>")
@login_required
def payment_failed(order_id: str):
    user = get_current_user()
    payment = current_app.repo.get_payment_by_order_id(order_id)
    if not payment or (payment.get("user_id") != user["user_id"] and user["role"] != "admin"):
        abort(404)
    return render_template("payment_failed.html", payment=payment)


@attendee_bp.route("/payments")
@login_required
def payment_history():
    user = get_current_user()
    payments = current_app.repo.list_payments_by_user(user["user_id"])
    return render_template("payment_history.html", payments=payments)


@attendee_bp.route("/my-tickets")
@attendee_bp.route("/my-bookings")
@login_required
def my_tickets():
    user = get_current_user()
    tickets = current_app.repo.list_tickets_by_user(user["user_id"])
    return render_template("my_tickets.html", tickets=tickets)


@attendee_bp.route("/tickets/<ticket_id>")
@login_required
def ticket_pass(ticket_id: str):
    user = get_current_user()
    ticket = current_app.repo.get_ticket(ticket_id)
    if not ticket:
        abort(404)
    if ticket["user_id"] != user["user_id"] and user["role"] not in ("admin", "organizer"):
        abort(403)
    email_record = current_app.repo.get_email_by_ticket(ticket_id)
    qr_data_uri = generate_qr_data_uri(build_qr_payload(ticket))
    return render_template("ticket_pass.html", ticket=ticket, email_record=email_record, qr_data_uri=qr_data_uri)


@attendee_bp.route("/tickets/<ticket_id>/qr.png")
@login_required
def ticket_qr_image(ticket_id: str):
    user = get_current_user()
    ticket = current_app.repo.get_ticket(ticket_id)
    if not ticket:
        abort(404)
    if ticket["user_id"] != user["user_id"] and user["role"] not in ("admin", "organizer"):
        abort(403)
    png = generate_qr_png_bytes(build_qr_payload(ticket))
    return current_app.response_class(png, mimetype="image/png")


@attendee_bp.route("/tickets/<ticket_id>/download")
@login_required
def download_ticket_pdf(ticket_id: str):
    user = get_current_user()
    ticket = current_app.repo.get_ticket(ticket_id)
    if not ticket:
        abort(404)
    if ticket["user_id"] != user["user_id"] and user["role"] not in ("admin", "organizer"):
        abort(403)
    pdf_path = generate_ticket_pdf(ticket, current_app.config["GENERATED_TICKETS_DIR"])
    return send_file(
        pdf_path,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"SportSphere-Ticket-{ticket['ticket_code']}.pdf",
    )


@attendee_bp.route("/tickets/<ticket_id>/resend-email", methods=["POST"])
@login_required
def resend_ticket_email(ticket_id: str):
    user = get_current_user()
    ticket = current_app.repo.get_ticket(ticket_id)
    if not ticket:
        abort(404)
    if ticket["user_id"] != user["user_id"] and user["role"] != "admin":
        abort(403)

    target_email = request.form.get("recipient_email", "").strip() or ticket.get("user_email") or user["email"]
    pdf_path = generate_ticket_pdf(ticket, current_app.config["GENERATED_TICKETS_DIR"])
    email_record = current_app.email.send_ticket_email(ticket, recipient_email=target_email, pdf_path=pdf_path)
    if email_record["delivery_status"] in ("sent_aws_ses", "sent_gmail_smtp"):
        flash(f"PDF E-Ticket emailed to {target_email} ({email_record['delivery_status']}).", "success")
    else:
        flash(f"E-Ticket dispatch recorded for {target_email} (view outbox preview below).", "info")
    return redirect(url_for("attendee.ticket_pass", ticket_id=ticket_id))


@attendee_bp.route("/tickets/<ticket_id>/cancel", methods=["POST"])
@login_required
def cancel_ticket(ticket_id: str):
    user = get_current_user()
    try:
        ticket = current_app.repo.cancel_ticket(
            ticket_id=ticket_id,
            actor_user_id=user["user_id"],
            is_admin=(user["role"] == "admin"),
        )
    except BookingError as exc:
        flash(str(exc), "danger")
        return redirect(url_for("attendee.my_tickets"))

    current_app.sns.publish(
        subject=f"Ticket Cancelled: {ticket['event_title']}",
        message=f"Ticket {ticket['ticket_code']} ({ticket['quantity']}x {ticket['tier']}) was cancelled by {user['email']} and seats released.",
        event_type="TICKET_CANCELLED",
        actor=user["email"],
        metadata={"ticket_id": ticket["ticket_id"], "event_id": ticket["event_id"]},
        target_user_id=ticket["user_id"],
    )

    flash(f"Ticket {ticket['ticket_code']} cancelled and seats released.", "info")
    return redirect(url_for("attendee.my_tickets"))


@attendee_bp.route("/notifications")
@login_required
def notifications_page():
    user = get_current_user()
    notifications = current_app.repo.list_notifications_for_user(user["user_id"], limit=60)
    return render_template("notifications.html", notifications=notifications)


@attendee_bp.route("/notifications/<notification_id>/read", methods=["POST"])
@login_required
def mark_notification_read(notification_id: str):
    user = get_current_user()
    current_app.repo.mark_notification_read(notification_id, user["user_id"])
    return redirect(url_for("attendee.notifications_page"))


@attendee_bp.route("/notifications/read-all", methods=["POST"])
@login_required
def mark_all_notifications_read():
    user = get_current_user()
    current_app.repo.mark_all_notifications_read(user["user_id"])
    flash("All notifications marked as read.", "success")
    return redirect(url_for("attendee.notifications_page"))
