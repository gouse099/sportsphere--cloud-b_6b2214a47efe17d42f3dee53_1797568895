"""Authentication and Role-Based Access Control (RBAC) helpers."""

from __future__ import annotations

from functools import wraps
from typing import Any, Dict, Optional

from flask import abort, current_app, flash, g, jsonify, redirect, request, session, url_for


def get_current_user() -> Optional[Dict[str, Any]]:
    """Return the active logged-in user from the repository, cached per request."""
    if hasattr(g, "_current_user"):
        return g._current_user

    user_id = session.get("user_id")
    if not user_id:
        g._current_user = None
        return None

    user = current_app.repo.get_user_by_id(user_id)
    if not user or user.get("status") != "active":
        session.clear()
        g._current_user = None
        return None

    g._current_user = user
    return user


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = get_current_user()
        if not user:
            if request.path.startswith("/api/"):
                return jsonify({"error": "Authentication required"}), 401
            flash("Please sign in to access that page.", "warning")
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def role_required(*allowed_roles: str):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = get_current_user()
            if not user:
                if request.path.startswith("/api/"):
                    return jsonify({"error": "Authentication required"}), 401
                flash("Please sign in to continue.", "warning")
                return redirect(url_for("auth.login", next=request.path))
            if user.get("role") not in allowed_roles:
                if request.path.startswith("/api/"):
                    return jsonify({"error": "Forbidden: insufficient role permissions"}), 403
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator
