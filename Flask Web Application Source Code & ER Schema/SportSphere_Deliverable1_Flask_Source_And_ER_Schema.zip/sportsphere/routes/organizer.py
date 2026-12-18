"""Organizer routes: event lifecycle management, secure image uploads, gate check-in, and SNS broadcasts."""

from __future__ import annotations

import os
import secrets

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from werkzeug.utils import secure_filename

from sportsphere.auth import get_current_user, role_required
from sportsphere.services.storage import BookingError

organizer_bp = Blueprint("organizer", __name__, url_prefix="/organizer")

SPORT_CATEGORIES = [
    "Cricket",
    "Football",
    "Basketball",
    "Volleyball",
    "Badminton",
    "Tennis",
    "Kabaddi",
    "Athletics",
    "Other",
]


def save_uploaded_event_image(file_storage) -> str | None:
    """Securely validate and save an uploaded event banner image."""
    if not file_storage or not file_storage.filename:
        return None
    filename = secure_filename(file_storage.filename)
    if "." not in filename:
        raise ValueError("Uploaded image must have a valid extension (.png, .jpg, .jpeg, .webp).")
    ext = filename.rsplit(".", 1)[1].lower()
    allowed = current_app.config.get("ALLOWED_IMAGE_EXTENSIONS", {"png", "jpg", "jpeg", "webp"})
    if ext not in allowed:
        raise ValueError("Unsupported image format. Allowed: PNG, JPG, JPEG, WEBP.")
    unique_name = f"evt_{secrets.token_hex(6)}.{ext}"
    upload_dir = current_app.config["UPLOAD_FOLDER"]
    os.makedirs(upload_dir, exist_ok=True)
    file_storage.save(os.path.join(upload_dir, unique_name))
    return unique_name


def parse_tiers_from_form(form, existing_tiers=None):
    existing_tiers = existing_tiers or {}
    tiers = {}
    for tier_name, default_price, default_cap in (
        ("VIP", 4999.0, 50),
        ("Premium", 2499.0, 150),
        ("Standard", 999.0, 300),
    ):
        key = tier_name.lower()
        price = max(0.0, float(form.get(f"{key}_price", default_price) or default_price))
        total = max(0, int(form.get(f"{key}_total", default_cap) or 0))
        sold = int(existing_tiers.get(tier_name, {}).get("sold", 0))
        if total < sold:
            raise ValueError(f"{tier_name} capacity ({total}) cannot be less than tickets already sold ({sold}).")
        tiers[tier_name] = {
            "price": round(price, 2),
            "total": total,
            "sold": sold,
            "available": total - sold,
        }
    return tiers


@organizer_bp.route("/")
@role_required("organizer", "admin")
def dashboard():
    user = get_current_user()
    all_events = current_app.repo.list_events(include_all=True)
    if user["role"] == "admin":
        my_events = all_events
    else:
        my_events = [e for e in all_events if e.get("organizer_id") == user["user_id"]]

    total_tickets_sold = sum(int(e.get("tickets_sold", 0)) for e in my_events)
    total_revenue = round(sum(float(e.get("revenue", 0.0)) for e in my_events), 2)
    total_checked_in = sum(int(e.get("checked_in_count", 0)) for e in my_events)
    total_capacity = sum(int(e.get("total_capacity", 0)) for e in my_events)

    event_ids = {e["event_id"] for e in my_events}
    recent_tickets = [
        t for t in current_app.repo.list_all_tickets() if t.get("event_id") in event_ids
    ][:15]

    return render_template(
        "organizer_dashboard.html",
        events=my_events,
        recent_tickets=recent_tickets,
        stats={
            "event_count": len(my_events),
            "tickets_sold": total_tickets_sold,
            "revenue": total_revenue,
            "checked_in": total_checked_in,
            "capacity": total_capacity,
        },
    )


@organizer_bp.route("/events/new", methods=["GET", "POST"])
@role_required("organizer", "admin")
def create_event():
    user = get_current_user()
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        sport = request.form.get("sport", "").strip()
        teams = request.form.get("teams", "").strip()
        venue = request.form.get("venue", "").strip()
        city = request.form.get("city", "").strip()
        event_date = request.form.get("event_date", "").strip()
        event_time = request.form.get("event_time", "").strip()
        registration_deadline = request.form.get("registration_deadline", "").strip() or event_date
        description = request.form.get("description", "").strip()
        featured = bool(request.form.get("featured"))

        if not all([title, sport, teams, venue, city, event_date, event_time]):
            flash("Please complete all required event details.", "danger")
            return render_template("organizer_event_form.html", event=None, form_data=request.form, sport_categories=SPORT_CATEGORIES), 400

        try:
            tiers = parse_tiers_from_form(request.form)
            uploaded_img = save_uploaded_event_image(request.files.get("event_image"))
        except ValueError as exc:
            flash(str(exc), "danger")
            return render_template("organizer_event_form.html", event=None, form_data=request.form, sport_categories=SPORT_CATEGORIES), 400

        total_capacity = sum(t["total"] for t in tiers.values())
        if total_capacity <= 0:
            flash("Total event capacity must be greater than zero.", "danger")
            return render_template("organizer_event_form.html", event=None, form_data=request.form, sport_categories=SPORT_CATEGORIES), 400

        initial_status = "approved" if user["role"] == "admin" else "pending"
        if user["role"] == "admin" and request.form.get("status") in ("pending", "approved", "live", "cancelled"):
            initial_status = request.form.get("status")

        event = current_app.repo.create_event(
            {
                "title": title,
                "sport": sport,
                "teams": teams,
                "venue": venue,
                "city": city,
                "event_date": event_date,
                "event_time": event_time,
                "registration_deadline": registration_deadline,
                "description": description,
                "image_file": uploaded_img or request.form.get("image_file", "").strip(),
                "featured": featured,
                "organizer_id": user["user_id"],
                "organizer_name": user["name"],
                "status": initial_status,
                "total_capacity": total_capacity,
                "max_capacity": total_capacity,
                "available_tickets": total_capacity,
                "tiers": tiers,
            }
        )

        current_app.sns.publish(
            subject=f"New Event Submitted: {event['title']}",
            message=f"{user['name']} created '{event['title']}' ({event['sport']}) at {event['venue']} on {event['event_date']} [status={initial_status}].",
            event_type="EVENT_CREATED",
            actor=user["email"],
            metadata={"event_id": event["event_id"], "status": initial_status},
        )

        flash(
            f"Event '{event['title']}' created ({'approved' if initial_status == 'approved' else initial_status}).",
            "success",
        )
        return redirect(url_for("admin.manage_events") if user["role"] == "admin" else url_for("organizer.dashboard"))

    return render_template("organizer_event_form.html", event=None, form_data={}, sport_categories=SPORT_CATEGORIES)


@organizer_bp.route("/events/<event_id>/edit", methods=["GET", "POST"])
@role_required("organizer", "admin")
def edit_event(event_id: str):
    user = get_current_user()
    event = current_app.repo.get_event(event_id)
    if not event:
        abort(404)
    if user["role"] != "admin" and event.get("organizer_id") != user["user_id"]:
        abort(403)

    if request.method == "POST":
        try:
            tiers = parse_tiers_from_form(request.form, existing_tiers=event.get("tiers"))
            uploaded_img = save_uploaded_event_image(request.files.get("event_image"))
        except ValueError as exc:
            flash(str(exc), "danger")
            return render_template("organizer_event_form.html", event=event, form_data=request.form, sport_categories=SPORT_CATEGORIES), 400

        total_capacity = sum(t["total"] for t in tiers.values())
        available_tickets = sum(t["available"] for t in tiers.values())
        updates = {
            "title": request.form.get("title", event["title"]).strip(),
            "sport": request.form.get("sport", event["sport"]).strip(),
            "teams": request.form.get("teams", event["teams"]).strip(),
            "venue": request.form.get("venue", event["venue"]).strip(),
            "city": request.form.get("city", event["city"]).strip(),
            "event_date": request.form.get("event_date", event["event_date"]).strip(),
            "event_time": request.form.get("event_time", event["event_time"]).strip(),
            "registration_deadline": request.form.get("registration_deadline", "").strip() or request.form.get("event_date", event["event_date"]).strip(),
            "description": request.form.get("description", event.get("description", "")).strip(),
            "featured": bool(request.form.get("featured")),
            "tiers": tiers,
            "total_capacity": total_capacity,
            "max_capacity": total_capacity,
            "available_tickets": available_tickets,
        }
        if uploaded_img:
            updates["image_file"] = uploaded_img
        if user["role"] == "admin" and request.form.get("status") in ("pending", "approved", "live", "cancelled", "completed"):
            updates["status"] = request.form.get("status")

        updated = current_app.repo.update_event(event_id, updates)
        current_app.sns.publish(
            subject=f"Event Updated: {updated['title']}",
            message=f"{user['name']} updated fixture details for '{updated['title']}'.",
            event_type="EVENT_UPDATED",
            actor=user["email"],
            metadata={"event_id": event_id},
        )
        flash(f"Event '{updated['title']}' updated successfully.", "success")
        return redirect(url_for("admin.manage_events") if user["role"] == "admin" else url_for("organizer.dashboard"))

    return render_template("organizer_event_form.html", event=event, form_data={}, sport_categories=SPORT_CATEGORIES)


@organizer_bp.route("/checkin", methods=["POST"])
@role_required("organizer", "admin")
def checkin():
    user = get_current_user()
    ticket_code = request.form.get("ticket_code", "").strip()
    if not ticket_code:
        flash("Please enter or scan a ticket code.", "warning")
        return redirect(url_for("organizer.dashboard"))

    try:
        ticket = current_app.repo.checkin_ticket(
            ticket_code=ticket_code,
            actor_user_id=user["user_id"],
            is_admin=(user["role"] == "admin"),
        )
    except BookingError as exc:
        flash(str(exc), "danger")
        return redirect(url_for("organizer.dashboard"))

    current_app.sns.publish(
        subject=f"Gate Check-In: {ticket['ticket_code']}",
        message=f"{ticket['user_name']} checked in ({ticket['quantity']}x {ticket['tier']}) for {ticket['event_title']}.",
        event_type="TICKET_CHECKIN",
        actor=user["email"],
        metadata={"ticket_id": ticket["ticket_id"], "event_id": ticket["event_id"]},
        target_user_id=ticket["user_id"],
    )
    flash(f"Verified & checked in {ticket['ticket_code']} ({ticket['user_name']}).", "success")
    return redirect(url_for("organizer.dashboard"))


@organizer_bp.route("/events/<event_id>/notify", methods=["POST"])
@role_required("organizer", "admin")
def broadcast_notice(event_id: str):
    user = get_current_user()
    event = current_app.repo.get_event(event_id)
    if not event:
        abort(404)
    if user["role"] != "admin" and event.get("organizer_id") != user["user_id"]:
        abort(403)

    notice = request.form.get("message", "").strip()
    if not notice:
        flash("Please write a notification message before broadcasting.", "warning")
        return redirect(url_for("organizer.dashboard"))

    current_app.sns.publish(
        subject=f"Live Update: {event['title']}",
        message=notice,
        event_type="ORGANIZER_BROADCAST",
        actor=user["email"],
        metadata={"event_id": event_id},
        target_user_id="ALL",
    )
    flash("Live Amazon SNS notification dispatched.", "success")
    return redirect(url_for("organizer.dashboard"))
