"""SportSphere Flask application factory."""

from __future__ import annotations

import hmac
import os
import secrets
from typing import Any, Dict, Optional, Type

from flask import Flask, abort, render_template, request, session, url_for
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

from ai.ml_engine import SportSphereMLEngine
from config import Config
from sportsphere.auth import get_current_user
from sportsphere.services.email_service import EmailService
from sportsphere.services.payment_service import RazorpayService
from sportsphere.services.seed import seed_demo_data
from sportsphere.services.sns_service import SNSService
from sportsphere.services.storage import create_repository

SUPPORTED_SPORTS = [
    {"name": "Cricket", "icon": "cricket", "image": "cricket-stadium.jpg", "tagline": "Floodlit ovals & championship T20 clashes"},
    {"name": "Football", "icon": "football", "image": "football-stadium.jpg", "tagline": "Roaring pitches & continental finals"},
    {"name": "Basketball", "icon": "basketball", "image": "basketball-stadium.jpg", "tagline": "Hardwood courts & courtside domes"},
    {"name": "Volleyball", "icon": "volleyball", "image": "football-arena.jpg", "tagline": "Elevated arena rallies & pro leagues"},
    {"name": "Badminton", "icon": "badminton", "image": "badminton-stadium.jpg", "tagline": "High-speed indoor shuttle arenas"},
    {"name": "Tennis", "icon": "tennis", "image": "tennis-stadium.jpg", "tagline": "Center courts & grand slam sessions"},
    {"name": "Kabaddi", "icon": "kabaddi", "image": "events-banner.jpg", "tagline": "Electric indoor mat-side rivalries"},
    {"name": "Athletics", "icon": "athletics", "image": "athletics-stadium.jpg", "tagline": "Olympic tracks & field championships"},
    {"name": "Other", "icon": "trophy", "image": "hero-stadium.jpg", "tagline": "Special motorsport & multi-sport events"},
]

SPORT_DEFAULT_IMAGES = {s["name"].lower(): s["image"] for s in SUPPORTED_SPORTS}


def create_app(config_class: Type[Config] = Config) -> Flask:
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config.from_object(config_class)

    os.makedirs(app.config["GENERATED_TICKETS_DIR"], exist_ok=True)
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    # Rate limiter
    limiter = Limiter(
        key_func=get_remote_address,
        app=app,
        default_limits=[app.config.get("RATELIMIT_DEFAULT", "200 per hour")],
        enabled=bool(app.config.get("RATELIMIT_ENABLED", True)),
        storage_uri="memory://",
    )
    app.limiter = limiter

    # Initialize cloud/local storage, SNS, SES/Email, Razorpay, and AI/ML engine
    app.repo = create_repository(app.config)
    app.sns = SNSService(
        repo=app.repo,
        topic_arn=app.config.get("SNS_TOPIC_ARN"),
        region_name=app.config.get("AWS_REGION", "us-east-1"),
        endpoint_url=app.config.get("SNS_ENDPOINT_URL"),
    )
    app.email = EmailService(
        repo=app.repo,
        gmail_user=app.config.get("GMAIL_USER"),
        gmail_app_password=app.config.get("GMAIL_APP_PASSWORD"),
        sender_name=app.config.get("GMAIL_SENDER_NAME", "SportSphere Tickets"),
        use_ses=app.config.get("USE_SES", False),
        ses_sender_email=app.config.get("SES_SENDER_EMAIL"),
        ses_region=app.config.get("SES_REGION") or app.config.get("AWS_REGION", "us-east-1"),
    )
    app.razorpay = RazorpayService(
        key_id=app.config.get("RAZORPAY_KEY_ID"),
        key_secret=app.config.get("RAZORPAY_KEY_SECRET"),
        webhook_secret=app.config.get("RAZORPAY_WEBHOOK_SECRET"),
    )
    app.ml = SportSphereMLEngine()

    if app.config.get("SEED_DEMO_DATA", True):
        seed_demo_data(
            app.repo,
            app.sns,
            app.email,
            pdf_dir=app.config.get("GENERATED_TICKETS_DIR"),
        )

    # CSRF protection helper
    def get_csrf_token() -> str:
        token = session.get("_csrf_token")
        if not token:
            token = secrets.token_urlsafe(32)
            session["_csrf_token"] = token
        return token

    @app.before_request
    def _csrf_protect() -> None:
        if app.config.get("TESTING") and not app.config.get("ENFORCE_CSRF_IN_TESTS", False):
            return
        # Webhooks are authenticated via Razorpay HMAC signature instead of session CSRF
        if request.path.startswith("/webhooks/"):
            return
        if request.method in ("POST", "PUT", "PATCH", "DELETE") and not request.path.startswith("/api/"):
            expected = session.get("_csrf_token", "")
            submitted = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token", "")
            if not expected or not submitted or not hmac.compare_digest(str(expected), str(submitted)):
                abort(403)

    def resolve_event_image_url(event: Optional[Dict[str, Any]]) -> str:
        if event:
            img = (event.get("image_file") or "").strip()
            if img:
                if img.startswith("http://") or img.startswith("https://") or img.startswith("/"):
                    return img
                candidate = os.path.join(app.static_folder, "images", img)
                if os.path.isfile(candidate):
                    return url_for("static", filename=f"images/{img}")
                upload_candidate = os.path.join(app.static_folder, "images", "uploads", img)
                if os.path.isfile(upload_candidate):
                    return url_for("static", filename=f"images/uploads/{img}")
            sport_key = (event.get("sport") or "").strip().lower()
            default_img = SPORT_DEFAULT_IMAGES.get(sport_key, "hero-stadium.jpg")
            return url_for("static", filename=f"images/{default_img}")
        return url_for("static", filename="images/hero-stadium.jpg")

    @app.context_processor
    def _inject_globals():
        user = get_current_user()
        unread_count = 0
        if user:
            notifs = app.repo.list_notifications_for_user(user["user_id"], limit=30)
            unread_count = sum(1 for n in notifs if not n.get("read"))

        return {
            "current_user": user,
            "csrf_token": get_csrf_token,
            "supported_sports": SUPPORTED_SPORTS,
            "unread_notifications_count": unread_count,
            "event_image_url": resolve_event_image_url,
            "site_contact": {
                "brand_name": app.config.get("APP_NAME", "SportSphere"),
                "tagline": app.config.get("APP_TAGLINE", "Book. Play. Enjoy."),
                "email": app.config.get("CONTACT_EMAIL", "bmdgouse123@gmail.com"),
                "phone": app.config.get("CONTACT_PHONE", "9948868301"),
                "instagram": app.config.get("CONTACT_INSTAGRAM", "gouse.exe"),
                "instagram_url": f"https://instagram.com/{app.config.get('CONTACT_INSTAGRAM', 'gouse.exe')}",
            },
            "cloud_status": {
                "storage": app.repo.backend_info(),
                "sns": app.sns.status_info(),
                "email": app.email.status_info(),
                "razorpay": app.razorpay.status_info(),
            },
        }

    # Register blueprints
    from sportsphere.routes.admin import admin_bp
    from sportsphere.routes.api import api_bp, webhook_bp
    from sportsphere.routes.attendee import attendee_bp
    from sportsphere.routes.auth_routes import auth_bp
    from sportsphere.routes.main import main_bp
    from sportsphere.routes.organizer import organizer_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(attendee_bp)
    app.register_blueprint(organizer_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(webhook_bp)

    # Apply stricter rate limits on sensitive endpoints
    limiter.limit("30 per minute")(app.view_functions["auth.login"])
    limiter.limit("20 per minute")(app.view_functions["auth.register"])
    limiter.limit("30 per minute")(app.view_functions["attendee.confirm_payment"])
    limiter.limit("60 per minute")(app.view_functions["api.api_checkin_ticket"])
    limiter.limit("120 per minute")(app.view_functions["webhook.razorpay_webhook"])

    @app.errorhandler(403)
    def forbidden(_err):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(_err):
        return render_template("errors/404.html"), 404

    @app.errorhandler(429)
    def rate_limited(_err):
        return render_template("errors/429.html"), 429

    return app
