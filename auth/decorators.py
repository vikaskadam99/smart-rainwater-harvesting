"""
auth/decorators.py
------------------
Reusable authentication, verified-user, and CSRF protection helpers
with safe diagnostic logging (never logs secrets, tokens, or passwords).
"""

import hmac
import logging
import secrets
from functools import wraps
from flask import session, redirect, url_for, flash, request, abort, g
from database.db import get_db_connection

logger = logging.getLogger("smart_rwh.auth")


def generate_csrf_token() -> str:
    """Generate or return the per-session CSRF token."""
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_urlsafe(32)
        session.modified = True
    return session["_csrf_token"]


def validate_csrf_token():
    """Verify submitted CSRF token against session token for state-changing POST requests."""
    token = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
    session_token = session.get("_csrf_token")

    if not session_token:
        logger.warning(
            "403 CSRF_MISSING_SESSION_TOKEN on %s %s (has_cookie=%s)",
            request.method, request.path, bool(request.cookies.get("session")),
        )
        abort(403, description="Your form session expired or cookies are missing. Please reload the page and try again.")

    if not token:
        logger.warning("403 CSRF_MISSING_FORM_TOKEN on %s %s", request.method, request.path)
        abort(403, description="CSRF token missing or invalid.")

    if not hmac.compare_digest(str(token), str(session_token)):
        logger.warning("403 CSRF_TOKEN_MISMATCH on %s %s", request.method, request.path)
        abort(403, description="CSRF token missing or invalid.")


def get_current_user():
    """Load the currently logged-in active & verified user from SQLite."""
    user_id = session.get("user_id")
    if not user_id:
        return None
    with get_db_connection() as conn:
        user = conn.execute(
            "SELECT * FROM users WHERE id = ? AND is_verified = 1 AND is_active = 1",
            (user_id,),
        ).fetchone()
    return user


def login_required(f):
    """Decorator requiring an authenticated, verified, and active user session."""
    @wraps(f)
    def decorated(*args, **kwargs):
        user = get_current_user()
        if not user:
            logger.info("Auth redirect to /login from %s %s", request.method, request.path)
            session.clear()
            flash("Please sign in with a verified account to access this page.", "warning")
            return redirect(url_for("auth.login", next=request.path))
        g.current_user = user
        return f(*args, **kwargs)
    return decorated
