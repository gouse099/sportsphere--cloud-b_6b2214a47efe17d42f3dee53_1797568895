"""Public landing page, smart sports events catalog, event detail, and health endpoint."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, render_template, request

from sportsphere.auth import get_current_user

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    """Public landing page: 'Experience Sports Beyond Limits'."""
    all_events = current_app.repo.list_events(include_all=False)
    all_users = current_app.repo.list_users()
    featured_events = [e for e in all_events if e.get("featured")] or all_events[:3]
    upcoming_events = all_events[:6]

    total_tickets_sold = sum(int(e.get("tickets_sold", 0)) for e in all_events)
    live_events_count = sum(1 for e in all_events if e.get("status") == "live")
    cities_count = len({e.get("city", "").strip() for e in all_events if e.get("city")})

    popularity = current_app.ml.analyze_popularity(all_events, current_app.repo.list_all_tickets())

    return render_template(
        "landing.html",
        featured_events=featured_events[:3],
        upcoming_events=upcoming_events,
        popularity=popularity,
        stats={
            "total_events": len(all_events),
            "total_tickets_sold": total_tickets_sold,
            "live_events_count": live_events_count,
            "cities_count": max(1, cities_count),
            "registered_users": len(all_users),
        },
    )


@main_bp.route("/events")
def events_catalog():
    """Sports Events page with AI-powered Smart Event Search & Popularity indicators."""
    sport_filter = request.args.get("sport", "").strip()
    location_filter = request.args.get("location", "").strip()
    date_from = request.args.get("date_from", "").strip()
    date_to = request.args.get("date_to", "").strip()
    search_query = request.args.get("q", "").strip()
    max_price_raw = request.args.get("max_price", "").strip()
    max_price = None
    if max_price_raw:
        try:
            max_price = float(max_price_raw)
        except ValueError:
            max_price = None

    all_events = current_app.repo.list_events(include_all=False)
    filtered = current_app.ml.smart_search(
        all_events,
        sport=sport_filter,
        location=location_filter,
        date_from=date_from,
        date_to=date_to,
        max_price=max_price,
        query=search_query,
    )

    sports = sorted({e.get("sport", "") for e in all_events if e.get("sport")})
    popularity = current_app.ml.analyze_popularity(all_events, current_app.repo.list_all_tickets())
    top_ids = {row["event_id"] for row in popularity.get("top_events", [])[:3]}

    total_tickets_sold = sum(int(e.get("tickets_sold", 0)) for e in all_events)
    live_events_count = sum(1 for e in all_events if e.get("status") == "live")

    return render_template(
        "events.html",
        events=filtered,
        sports=sports,
        top_event_ids=top_ids,
        popularity=popularity,
        selected_sport=sport_filter,
        location_filter=location_filter,
        date_from=date_from,
        date_to=date_to,
        max_price=max_price_raw,
        search_query=search_query,
        total_events=len(all_events),
        total_tickets_sold=total_tickets_sold,
        live_events_count=live_events_count,
    )


@main_bp.route("/events/<event_id>")
def event_detail(event_id: str):
    event = current_app.repo.get_event(event_id)
    user = get_current_user()
    if not event:
        return render_template("errors/404.html"), 404

    if event.get("status") not in ("approved", "live"):
        is_owner = user and (user.get("role") == "admin" or event.get("organizer_id") == user.get("user_id"))
        if not is_owner:
            return render_template("errors/404.html"), 404

    capacity = max(1, int(event.get("total_capacity", 1)))
    sold = int(event.get("tickets_sold", 0))
    occupancy_pct = min(100, round((sold / capacity) * 100, 1))
    attendance_prediction = current_app.ml.predict_attendance(event)

    return render_template(
        "event_detail.html",
        event=event,
        occupancy_pct=occupancy_pct,
        prediction=attendance_prediction,
    )


@main_bp.route("/privacy")
def privacy():
    """Privacy Policy & Data Protection page."""
    return render_template("privacy.html")


@main_bp.route("/health")
def health():
    return jsonify(
        {
            "status": "ok",
            "service": "SportSphere",
            "storage": current_app.repo.backend_info(),
            "sns": current_app.sns.status_info(),
            "email": current_app.email.status_info(),
            "razorpay": current_app.razorpay.status_info(),
            "ml_attendance_model": current_app.ml.attendance_metrics,
        }
    )
