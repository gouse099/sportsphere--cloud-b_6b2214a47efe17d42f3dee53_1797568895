"""Administrator routes: analytics dashboard, Chart.js metrics, event CRUD, RBAC, QR verification, and CSV exports."""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict

from flask import Blueprint, Response, abort, current_app, flash, redirect, render_template, request, url_for

from sportsphere.auth import get_current_user, role_required

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

ALLOWED_EVENT_STATUSES = {"pending", "approved", "live", "cancelled", "completed"}
ALLOWED_USER_STATUSES = {"active", "suspended"}
ALLOWED_ROLES = {"attendee", "organizer", "admin"}


def _build_admin_analytics(events, tickets, payments):
    """Compute real-time Chart.js datasets directly from database records."""
    monthly_rev: Dict[str, float] = defaultdict(float)
    monthly_bookings: Dict[str, int] = defaultdict(int)

    for t in tickets:
        if t.get("status") == "cancelled":
            continue
        month_key = str(t.get("booked_at") or t.get("event_date") or "")[:7]
        if month_key:
            monthly_rev[month_key] += float(t.get("total_price", 0.0))
            monthly_bookings[month_key] += int(t.get("quantity", 1))

    months = sorted(monthly_rev.keys()) or [datetime.now(timezone.utc).strftime("%Y-%m")]
    revenue_series = [round(monthly_rev[m], 2) for m in months]
    bookings_series = [monthly_bookings[m] for m in months]

    popularity = current_app.ml.analyze_popularity(events, tickets)
    sport_labels = [row["sport"] for row in popularity.get("sports_ranking", [])]
    sport_tickets = [int(row["tickets_sold"]) for row in popularity.get("sports_ranking", [])]
    sport_revenue = [round(float(row["revenue"]), 2) for row in popularity.get("sports_ranking", [])]

    return {
        "months": months,
        "monthly_revenue": revenue_series,
        "monthly_bookings": bookings_series,
        "sport_labels": sport_labels or ["No Data"],
        "sport_tickets": sport_tickets or [0],
        "sport_revenue": sport_revenue or [0],
        "popularity": popularity,
    }


@admin_bp.route("/")
@role_required("admin")
def dashboard():
    events = current_app.repo.list_events(include_all=True)
    users = current_app.repo.list_users()
    tickets = current_app.repo.list_all_tickets()
    payments = current_app.repo.list_all_payments()
    audit_logs = current_app.repo.list_audit_logs(limit=40)

    total_revenue = round(sum(float(e.get("revenue", 0.0)) for e in events), 2)
    total_sold = sum(int(e.get("tickets_sold", 0)) for e in events)
    total_checked_in = sum(int(e.get("checked_in_count", 0)) for e in events)
    pending_events = sum(1 for e in events if e.get("status") == "pending")
    sns_notifications = [log for log in audit_logs if log.get("category") == "SNS_NOTIFICATION"]

    analytics = _build_admin_analytics(events, tickets, payments)
    predictions = [current_app.ml.predict_attendance(e) for e in events[:6]]
    fraud_alerts = current_app.ml.detect_anomalies(tickets, payments)

    return render_template(
        "admin_dashboard.html",
        events=events,
        users=users,
        recent_users=users[:6],
        tickets=tickets[:15],
        payments=payments[:15],
        audit_logs=audit_logs,
        sns_notifications=sns_notifications[:15],
        analytics=analytics,
        predictions=predictions,
        fraud_alerts=fraud_alerts,
        ml_model_info=current_app.ml.attendance_metrics,
        stats={
            "total_revenue": total_revenue,
            "total_sold": total_sold,
            "total_bookings": len([t for t in tickets if t.get("status") != "cancelled"]),
            "total_checked_in": total_checked_in,
            "pending_events": pending_events,
            "total_events": len(events),
            "total_users": len(users),
            "fraud_count": len(fraud_alerts),
        },
    )


@admin_bp.route("/events")
@role_required("admin")
def manage_events():
    """Dedicated Admin Event Management Page (create, update, status governance, and delete)."""
    events = current_app.repo.list_events(include_all=True)
    return render_template("admin_events.html", events=events)


@admin_bp.route("/events/<event_id>/delete", methods=["POST"])
@role_required("admin")
def delete_event(event_id: str):
    admin_user = get_current_user()
    event = current_app.repo.get_event(event_id)
    if not event:
        abort(404)
    current_app.repo.delete_event(event_id)
    current_app.sns.publish(
        subject=f"Event Deleted: {event['title']}",
        message=f"Administrator {admin_user['email']} deleted event '{event['title']}'.",
        event_type="EVENT_DELETED",
        actor=admin_user["email"],
        metadata={"event_id": event_id},
    )
    flash(f"Event '{event['title']}' has been deleted.", "info")
    return redirect(url_for("admin.manage_events"))


@admin_bp.route("/events/<event_id>/status", methods=["POST"])
@role_required("admin")
def update_event_status(event_id: str):
    admin_user = get_current_user()
    new_status = request.form.get("status", "").strip().lower()
    if new_status not in ALLOWED_EVENT_STATUSES:
        flash("Invalid event status.", "danger")
        return redirect(url_for("admin.dashboard"))

    event = current_app.repo.get_event(event_id)
    if not event:
        abort(404)

    updated = current_app.repo.update_event(event_id, {"status": new_status})
    current_app.sns.publish(
        subject=f"Event Status Changed: {updated['title']}",
        message=f"Administrator {admin_user['email']} changed '{updated['title']}' status to '{new_status}'.",
        event_type="EVENT_STATUS_UPDATED",
        actor=admin_user["email"],
        metadata={"event_id": event_id, "new_status": new_status},
    )
    flash(f"Event '{updated['title']}' is now '{new_status}'.", "success")
    return redirect(request.referrer or url_for("admin.dashboard"))


@admin_bp.route("/users/<user_id>/status", methods=["POST"])
@role_required("admin")
def update_user_status(user_id: str):
    admin_user = get_current_user()
    if user_id == admin_user["user_id"]:
        flash("You cannot suspend your own administrator account.", "warning")
        return redirect(url_for("admin.dashboard"))

    new_status = request.form.get("status", "").strip().lower()
    if new_status not in ALLOWED_USER_STATUSES:
        flash("Invalid user status.", "danger")
        return redirect(url_for("admin.dashboard"))

    updated = current_app.repo.update_user(user_id, {"status": new_status})
    if not updated:
        abort(404)

    current_app.repo.log_event(
        category="ADMIN_GOVERNANCE",
        action="USER_STATUS_UPDATED",
        actor=admin_user["email"],
        details={"target_user": updated["email"], "new_status": new_status},
    )
    flash(f"User {updated['email']} status updated to {new_status}.", "info")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/users/<user_id>/role", methods=["POST"])
@role_required("admin")
def update_user_role(user_id: str):
    admin_user = get_current_user()
    if user_id == admin_user["user_id"]:
        flash("You cannot change your own role while signed in.", "warning")
        return redirect(url_for("admin.dashboard"))

    new_role = request.form.get("role", "").strip().lower()
    if new_role not in ALLOWED_ROLES:
        flash("Invalid role selected.", "danger")
        return redirect(url_for("admin.dashboard"))

    updated = current_app.repo.update_user(user_id, {"role": new_role})
    if not updated:
        abort(404)

    current_app.repo.log_event(
        category="ADMIN_GOVERNANCE",
        action="USER_ROLE_UPDATED",
        actor=admin_user["email"],
        details={"target_user": updated["email"], "new_role": new_role},
    )
    flash(f"Role for {updated['email']} updated to {new_role}.", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/verify")
@role_required("admin", "organizer")
def verify_page():
    """Camera-based & manual QR Ticket Verification Page."""
    recent_checkins = [
        t for t in current_app.repo.list_all_tickets() if t.get("checked_in")
    ][:12]
    return render_template("verify_ticket.html", recent_checkins=recent_checkins)


@admin_bp.route("/export/bookings.csv")
@role_required("admin")
def export_bookings_csv():
    """Export all real booking records to downloadable CSV."""
    tickets = current_app.repo.list_all_tickets()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "ticket_id",
            "ticket_code",
            "event_title",
            "sport",
            "user_name",
            "user_email",
            "tier",
            "quantity",
            "seats",
            "total_price_inr",
            "payment_method",
            "payment_status",
            "status",
            "checked_in",
            "checked_in_at",
            "booked_at",
        ]
    )
    for t in tickets:
        writer.writerow(
            [
                t.get("ticket_id"),
                t.get("ticket_code"),
                t.get("event_title"),
                t.get("sport"),
                t.get("user_name"),
                t.get("user_email"),
                t.get("tier"),
                t.get("quantity"),
                "|".join(t.get("seats", [])),
                t.get("total_price"),
                t.get("payment_method"),
                t.get("payment_status", "paid"),
                t.get("status"),
                t.get("checked_in"),
                t.get("checked_in_at") or "",
                t.get("booked_at"),
            ]
        )
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=sportsphere_bookings_report.csv"},
    )


@admin_bp.route("/export/revenue.csv")
@role_required("admin")
def export_revenue_csv():
    """Export real event revenue & occupancy report to CSV."""
    events = current_app.repo.list_events(include_all=True)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "event_id",
            "title",
            "sport",
            "city",
            "venue",
            "event_date",
            "status",
            "tickets_sold",
            "available_tickets",
            "total_capacity",
            "checked_in_count",
            "revenue_inr",
        ]
    )
    for e in events:
        writer.writerow(
            [
                e.get("event_id"),
                e.get("title"),
                e.get("sport"),
                e.get("city"),
                e.get("venue"),
                e.get("event_date"),
                e.get("status"),
                e.get("tickets_sold"),
                e.get("available_tickets"),
                e.get("total_capacity"),
                e.get("checked_in_count"),
                e.get("revenue"),
            ]
        )
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=sportsphere_revenue_report.csv"},
    )
