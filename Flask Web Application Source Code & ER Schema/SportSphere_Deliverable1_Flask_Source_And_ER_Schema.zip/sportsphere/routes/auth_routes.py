"""Authentication and User Profile routes for sign-in, registration, profile settings, and sign-out."""

from __future__ import annotations

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from sportsphere.auth import get_current_user, login_required

auth_bp = Blueprint("auth", __name__)


def _redirect_for_role(role: str) -> str:
    if role == "admin":
        return url_for("admin.dashboard")
    if role == "organizer":
        return url_for("organizer.dashboard")
    return url_for("attendee.dashboard")


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    current = get_current_user()
    if current:
        return redirect(_redirect_for_role(current["role"]))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        next_url = request.form.get("next") or request.args.get("next")

        user = current_app.repo.get_user_by_email(email)
        if not user or not check_password_hash(user.get("password_hash", ""), password):
            flash("Invalid email or password.", "danger")
            return render_template("login.html", email=email, mode="signin"), 401

        if user.get("status") != "active":
            flash("Your account is suspended. Contact an administrator.", "danger")
            return render_template("login.html", email=email, mode="signin"), 403

        session.clear()
        session["user_id"] = user["user_id"]
        session["user_role"] = user["role"]

        current_app.repo.log_event(
            category="SECURITY",
            action="USER_LOGIN",
            actor=user["email"],
            details={"role": user["role"], "ip": request.remote_addr},
        )
        flash(f"Welcome back, {user['name']}!", "success")

        if next_url and next_url.startswith("/") and not next_url.startswith("//"):
            return redirect(next_url)
        return redirect(_redirect_for_role(user["role"]))

    return render_template("login.html", mode="signin")


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    current = get_current_user()
    if current:
        return redirect(_redirect_for_role(current["role"]))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        role = request.form.get("role", "attendee").strip().lower()
        organization = request.form.get("organization", "").strip()
        city = request.form.get("city", "").strip()
        favorite_sports = request.form.getlist("favorite_sports")

        if role not in ("attendee", "organizer"):
            role = "attendee"

        if not name or "@" not in email or len(password) < 6:
            flash("Please provide your name, a valid email, and a password of at least 6 characters.", "danger")
            return render_template("register.html", name=name, email=email, role=role, organization=organization), 400

        try:
            user = current_app.repo.create_user(
                {
                    "name": name,
                    "email": email,
                    "password_hash": generate_password_hash(password),
                    "role": role,
                    "organization": organization if role == "organizer" else "",
                    "city": city,
                    "favorite_sports": favorite_sports,
                    "status": "active",
                }
            )
        except ValueError as exc:
            flash(str(exc), "danger")
            return render_template("register.html", name=name, email=email, role=role, organization=organization), 409

        current_app.sns.publish(
            subject=f"New {role.title()} Registered",
            message=f"{user['name']} ({user['email']}) joined SportSphere as {role}.",
            event_type="USER_REGISTERED",
            actor=user["email"],
            metadata={"user_id": user["user_id"], "role": role},
            target_user_id=user["user_id"],
        )

        session.clear()
        session["user_id"] = user["user_id"]
        session["user_role"] = user["role"]
        flash("Account created successfully! Welcome to SportSphere.", "success")
        return redirect(_redirect_for_role(role))

    return render_template("register.html")


@auth_bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    user = get_current_user()
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        phone = request.form.get("phone", "").strip()
        city = request.form.get("city", "").strip()
        favorite_sports = request.form.getlist("favorite_sports")
        new_password = request.form.get("new_password", "")

        if len(name) < 2:
            flash("Full name must be at least 2 characters.", "danger")
            return render_template("profile.html", user=user), 400

        updates = {
            "name": name,
            "phone": phone,
            "city": city,
            "favorite_sports": favorite_sports,
        }
        if new_password:
            if len(new_password) < 6:
                flash("New password must be at least 6 characters.", "danger")
                return render_template("profile.html", user=user), 400
            updates["password_hash"] = generate_password_hash(new_password)

        updated = current_app.repo.update_user(user["user_id"], updates)
        current_app.repo.log_event(
            category="SECURITY",
            action="PROFILE_UPDATED",
            actor=user["email"],
            details={"city": city, "favorite_sports": favorite_sports},
        )
        flash("Your profile and sports preferences have been updated.", "success")
        return render_template("profile.html", user=updated)

    return render_template("profile.html", user=user)


@auth_bp.route("/logout", methods=["POST"])
def logout():
    user = get_current_user()
    if user:
        current_app.repo.log_event(
            category="SECURITY",
            action="USER_LOGOUT",
            actor=user["email"],
            details={"role": user["role"]},
        )
    session.clear()
    flash("You have been signed out.", "info")
    return redirect(url_for("main.index"))
