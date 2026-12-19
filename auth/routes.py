"""
auth/routes.py
--------------
Complete authentication blueprint:
  - /register         : Create unverified account + send 6-digit OTP
  - /verify-email     : Verify 6-digit OTP & activate account
  - /resend-otp       : Resend OTP with 60s cooldown & 5/hr rate limit
  - /login            : Sign in with email or username (verified & active only)
  - /logout           : POST-only logout with CSRF protection
  - /forgot-password  : Request password reset OTP
  - /verify-reset-otp : Verify password reset OTP
  - /reset-password   : Set new password after OTP verification
"""

import re
import time
from datetime import datetime
from typing import Dict, List
from flask import Blueprint, render_template, request, redirect, url_for, flash, session, current_app
from werkzeug.security import generate_password_hash, check_password_hash
from config import Config
from database.db import get_db_connection, _active_db_path, _get_postgres_url


def _active_db_label() -> str:
    return "PostgreSQL (DATABASE_URL)" if _get_postgres_url() else f"SQLite ({_active_db_path()})"
from auth.otp_service import create_otp_record, verify_otp_record, mask_email
from auth.email_service import send_verification_email, send_password_reset_confirmation_email
from auth.decorators import validate_csrf_token, get_current_user

auth_bp = Blueprint("auth", __name__)

EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")
USERNAME_REGEX = re.compile(r"^[a-zA-Z0-9_.]{3,30}$")

# In-memory sliding window rate limiters (resettable in tests)
_LOGIN_FAILURES: Dict[str, List[float]] = {}
_RECOVERY_REQUESTS: Dict[str, List[float]] = {}
LOGIN_MAX_FAILURES = 5
LOGIN_WINDOW_SECONDS = 900  # 15 minutes
RECOVERY_MAX_REQUESTS = 5
RECOVERY_WINDOW_SECONDS = 3600  # 1 hour


def _check_rate_limit(store: Dict[str, List[float]], key: str, max_hits: int, window_sec: int) -> bool:
    """Return True if rate limit is exceeded."""
    now = time.time()
    hits = [t for t in store.get(key, []) if now - t < window_sec]
    store[key] = hits
    return len(hits) >= max_hits


def _record_hit(store: Dict[str, List[float]], key: str):
    now = time.time()
    store.setdefault(key, []).append(now)


def _is_safe_redirect(target: str) -> bool:
    return bool(target and target.startswith("/") and not target.startswith("//"))


def _validate_password_strength(pw: str) -> str:
    if len(pw) < 8:
        return "Password must be at least 8 characters long."
    if len(pw) > 128:
        return "Password must not exceed 128 characters."
    if not re.search(r"[A-Za-z]", pw) or not re.search(r"\d", pw):
        return "Password must include at least one letter and one number."
    return ""


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if get_current_user():
        return redirect(url_for("index"))

    if request.method == "POST":
        validate_csrf_token()
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        terms_accepted = request.form.get("terms") == "on"

        errors = []
        if not full_name or len(full_name) < 2:
            errors.append("Full name is required (at least 2 characters).")
        elif len(full_name) > 120:
            errors.append("Full name must not exceed 120 characters.")
        if len(email) > 254 or not EMAIL_REGEX.match(email):
            errors.append("Please enter a valid email address (max 254 characters).")
        if not USERNAME_REGEX.match(username):
            errors.append("Username must be 3-30 characters (letters, numbers, underscore, or dot).")
        pw_err = _validate_password_strength(password)
        if pw_err:
            errors.append(pw_err)
        if password != confirm_password:
            errors.append("Password and Confirm Password do not match.")
        if not terms_accepted:
            errors.append("You must accept the Terms and Conditions to create an account.")

        pending_user_id = None
        is_pending_retry = False

        if not errors:
            with get_db_connection() as conn:
                existing_email = conn.execute(
                    "SELECT id, username, is_verified FROM users WHERE LOWER(email) = ?", (email,)
                ).fetchone()
                existing_user = conn.execute(
                    "SELECT id, is_verified FROM users WHERE LOWER(username) = ?", (username.lower(),)
                ).fetchone()

                if existing_email:
                    if existing_email["is_verified"] == 1:
                        # Case 3: Verified account -> generic privacy-safe message, no modifications, no OTP
                        errors.append(
                            "Unable to complete registration with these details. "
                            "If you already have an account, try signing in or use password recovery."
                        )
                    else:
                        # Case 2: Pending unverified account -> reuse safely
                        if existing_user and existing_user["id"] != existing_email["id"]:
                            errors.append("This username is not available. Please choose another username.")
                        else:
                            pending_user_id = existing_email["id"]
                            is_pending_retry = True
                elif existing_user:
                    errors.append("This username is not available. Please choose another username.")

        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template("register.html", form_data=request.form), 400

        pw_hash = generate_password_hash(password, method="pbkdf2:sha256")
        with get_db_connection() as conn:
            if is_pending_retry and pending_user_id:
                conn.execute(
                    """UPDATE users
                       SET full_name = ?, username = ?, password_hash = ?, updated_at = CURRENT_TIMESTAMP
                       WHERE id = ? AND is_verified = 0""",
                    (full_name, username, pw_hash, pending_user_id),
                )
                user_id = pending_user_id
            else:
                # Case 1: New pending registration
                cur = conn.execute(
                    """INSERT INTO users (full_name, email, username, password_hash, is_verified, is_active)
                       VALUES (?, ?, ?, ?, 0, 1)""",
                    (full_name, email, username, pw_hash),
                )
                user_id = cur.lastrowid
                conn.execute("INSERT INTO user_profile (user_id) VALUES (?)", (user_id,))
            conn.commit()
        print(
            f"[AUTH] Registered user_id={user_id}, email={mask_email(email)}, "
            f"pending_retry={is_pending_retry}, db={_active_db_label()}",
            flush=True,
        )

        session["pending_verify_email"] = email
        otp_plain, otp_err, _ = create_otp_record(
            user_id, email, purpose="registration", is_resend=is_pending_retry
        )
        print(
            f"[AUTH] /register OTP create: user_id={user_id}, email={mask_email(email)}, "
            f"otp_created={bool(otp_plain)}, err={otp_err!r}",
            flush=True,
        )
        if otp_err:
            flash(otp_err, "warning")
        else:
            sent, mail_msg = send_verification_email(email, otp_plain, purpose="registration")
            if sent:
                flash("Pending registration ready. A 6-digit verification OTP has been sent to your email.", "success")
            else:
                flash("Email service unavailable, please try again later.", "danger")

        return redirect(url_for("auth.verify_email"))

    return render_template("register.html", form_data={})


@auth_bp.route("/verify-email", methods=["GET", "POST"])
def verify_email():
    sess_email = (session.get("pending_verify_email") or "").strip().lower()
    form_email = (request.form.get("email") or "").strip().lower() if request.method == "POST" else ""
    arg_email = (request.args.get("email") or "").strip().lower()
    email = sess_email or form_email or arg_email
    if not email:
        print(f"[AUTH] /verify-email missing email (method={request.method}, has_cookie={bool(request.cookies)})", flush=True)
        flash("Please register or enter your email to verify.", "warning")
        return redirect(url_for("auth.register"))

    session["pending_verify_email"] = email

    if request.method == "POST":
        validate_csrf_token()
        print(
            f"[AUTH] /verify-email POST: sess_email={mask_email(sess_email) if sess_email else 'none'}, "
            f"form_email={mask_email(form_email) if form_email else 'none'}, "
            f"resolved={mask_email(email)}, db={_active_db_label()}",
            flush=True,
        )
        otp_code = request.form.get("otp", "").strip()
        ok, user_id, msg = verify_otp_record(email, otp_code, purpose="registration")
        if ok and user_id:
            with get_db_connection() as conn:
                conn.execute(
                    "UPDATE users SET is_verified = 1, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (user_id,),
                )
                conn.commit()
            print(
                f"[AUTH] Email verified for user_id={user_id}, email={mask_email(email)}, "
                f"is_verified=1, db={_active_db_label()}",
                flush=True,
            )
            session.pop("pending_verify_email", None)
            flash("Email verified and account activated! You may now sign in.", "success")
            return redirect(url_for("auth.login"))
        else:
            print(
                f"[AUTH] Email verification failed for email={mask_email(email)}, db={_active_db_label()}",
                flush=True,
            )
            flash(msg, "danger")

    return render_template("verify_email.html", masked_email=mask_email(email), email=email)


@auth_bp.route("/resend-otp", methods=["POST"])
def resend_otp():
    validate_csrf_token()
    purpose = request.form.get("purpose", "registration")
    if purpose not in ("registration", "password_reset"):
        purpose = "registration"

    email = (
        (session.get("pending_verify_email") if purpose == "registration" else session.get("reset_email"))
        or request.form.get("email", "")
    ).strip().lower()

    if email:
        if purpose == "registration":
            session["pending_verify_email"] = email
        with get_db_connection() as conn:
            user = conn.execute("SELECT id, is_verified FROM users WHERE LOWER(email) = ?", (email,)).fetchone()
        print(
            f"[AUTH] /resend-otp: email={mask_email(email)}, purpose={purpose}, "
            f"user_found={bool(user)}, db={_active_db_label()}",
            flush=True,
        )
        if user and (purpose == "password_reset" or user["is_verified"] == 0):
            otp_plain, err, _ = create_otp_record(user["id"], email, purpose=purpose, is_resend=True)
            if err:
                flash(err, "warning")
                return redirect(url_for("auth.verify_email" if purpose == "registration" else "auth.verify_reset_otp"))
            sent, mail_msg = send_verification_email(email, otp_plain, purpose=purpose)
            if not sent:
                flash("Email service unavailable, please try again later.", "danger")
                return redirect(url_for("auth.verify_email" if purpose == "registration" else "auth.verify_reset_otp"))

    flash("If an eligible account exists for this email, a new 6-digit OTP has been sent.", "info")
    return redirect(url_for("auth.verify_email" if purpose == "registration" else "auth.verify_reset_otp"))


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if get_current_user():
        return redirect(url_for("index"))

    next_url = request.args.get("next") or request.form.get("next", "")

    if request.method == "POST":
        validate_csrf_token()
        identifier = request.form.get("identifier", "").strip()
        password = request.form.get("password", "")
        remember = request.form.get("remember") == "on"

        if not identifier or not password:
            flash("Invalid credentials. Please check your email/username and password.", "danger")
            return render_template("login.html", next_url=next_url), 401

        rate_key = f"{identifier.lower()}:{request.remote_addr or 'local'}"
        if _check_rate_limit(_LOGIN_FAILURES, rate_key, LOGIN_MAX_FAILURES, LOGIN_WINDOW_SECONDS):
            flash("Too many failed sign-in attempts. Please wait 15 minutes and try again.", "danger")
            return render_template("login.html", next_url=next_url), 429

        norm_id = identifier.lower()
        with get_db_connection() as conn:
            user = conn.execute(
                "SELECT * FROM users WHERE LOWER(email) = ? OR LOWER(username) = ?",
                (norm_id, norm_id),
            ).fetchone()
            total_users = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"]

        if not user:
            print(
                f"[AUTH] Login failed: user_found=False for '{norm_id}' "
                f"(total_users_in_db={total_users}, db={_active_db_label()})",
                flush=True,
            )
            _record_hit(_LOGIN_FAILURES, rate_key)
            flash("Invalid credentials. Please check your email/username and password.", "danger")
            return render_template("login.html", next_url=next_url), 401

        pw_ok = check_password_hash(user["password_hash"], password)
        print(
            f"[AUTH] Login check: user_found=True, user_id={user['id']}, "
            f"is_verified={user['is_verified']}, is_active={user['is_active']}, "
            f"check_password_hash={pw_ok}, total_users_in_db={total_users}, db={_active_db_label()}",
            flush=True,
        )
        if not pw_ok:
            _record_hit(_LOGIN_FAILURES, rate_key)
            flash("Invalid credentials. Please check your email/username and password.", "danger")
            return render_template("login.html", next_url=next_url), 401

        if user["is_verified"] != 1:
            print(f"[AUTH] Login blocked: user_id={user['id']} is unverified (is_verified=0)", flush=True)
            session["pending_verify_email"] = user["email"]
            flash("Your email is not verified yet. Please verify your account using the OTP.", "warning")
            return redirect(url_for("auth.verify_email"))

        if user["is_active"] != 1:
            flash("This account is inactive. Please contact the administrator.", "danger")
            return render_template("login.html", next_url=next_url), 403

        # Clear failure counter & rotate session after login
        _LOGIN_FAILURES.pop(rate_key, None)
        session.clear()
        session["user_id"] = user["id"]
        session["username"] = user["username"]
        session["full_name"] = user["full_name"]
        session.permanent = remember

        with get_db_connection() as conn:
            conn.execute(
                "UPDATE users SET last_login = ? WHERE id = ?",
                (datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"), user["id"]),
            )

        flash(f"Welcome back, {user['full_name']}!", "success")
        if _is_safe_redirect(next_url) and next_url != "/":
            return redirect(next_url)
        return redirect(url_for("data_entry"))

    return render_template("login.html", next_url=next_url)


@auth_bp.route("/logout", methods=["POST"])
def logout():
    validate_csrf_token()
    session.clear()
    flash("You have been signed out securely.", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        validate_csrf_token()
        email = request.form.get("email", "").strip().lower()
        if not EMAIL_REGEX.match(email):
            flash("Please enter a valid email address.", "danger")
            return render_template("forgot_password.html"), 400

        rec_key = f"{email}:{request.remote_addr or 'local'}"
        if _check_rate_limit(_RECOVERY_REQUESTS, rec_key, RECOVERY_MAX_REQUESTS, RECOVERY_WINDOW_SECONDS):
            flash("Too many password recovery requests. Please try again later.", "warning")
            return render_template("forgot_password.html"), 429
        _record_hit(_RECOVERY_REQUESTS, rec_key)

        with get_db_connection() as conn:
            user = conn.execute("SELECT id, is_verified, is_active FROM users WHERE email = ?", (email,)).fetchone()

        if user and user["is_verified"] == 1 and user["is_active"] == 1:
            otp_plain, err, _ = create_otp_record(user["id"], email, purpose="password_reset", is_resend=False)
            if not err and otp_plain:
                send_verification_email(email, otp_plain, purpose="password_reset")

        session["reset_email"] = email
        session.pop("reset_verified", None)
        flash("If this email is registered and verified, a 6-digit password reset OTP has been sent.", "info")
        return redirect(url_for("auth.verify_reset_otp"))

    return render_template("forgot_password.html")


@auth_bp.route("/verify-reset-otp", methods=["GET", "POST"])
def verify_reset_otp():
    email = session.get("reset_email")
    if not email:
        flash("Please enter your email address first.", "warning")
        return redirect(url_for("auth.forgot_password"))

    if request.method == "POST":
        validate_csrf_token()
        otp_code = request.form.get("otp", "").strip()
        ok, user_id, msg = verify_otp_record(email, otp_code, purpose="password_reset")
        if ok and user_id:
            session["reset_verified"] = True
            session["reset_user_id"] = user_id
            flash("OTP verified. You can now set a new password.", "success")
            return redirect(url_for("auth.reset_password"))
        else:
            flash(msg, "danger")

    return render_template("verify_reset_otp.html", masked_email=mask_email(email), email=email)


@auth_bp.route("/reset-password", methods=["GET", "POST"])
def reset_password():
    if not session.get("reset_verified") or not session.get("reset_user_id"):
        flash("Password reset requires OTP verification first.", "danger")
        return redirect(url_for("auth.forgot_password"))

    if request.method == "POST":
        validate_csrf_token()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        pw_err = _validate_password_strength(password)
        if pw_err:
            flash(pw_err, "danger")
            return render_template("reset_password.html"), 400
        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return render_template("reset_password.html"), 400

        user_id = session.get("reset_user_id")
        with get_db_connection() as conn:
            user = conn.execute("SELECT email, full_name FROM users WHERE id = ?", (user_id,)).fetchone()
            conn.execute(
                "UPDATE users SET password_hash = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (generate_password_hash(password, method="pbkdf2:sha256"), user_id),
            )

        if user:
            send_password_reset_confirmation_email(user["email"], user["full_name"])

        session.clear()
        flash("Password updated successfully! Please sign in with your new password.", "success")
        return redirect(url_for("auth.login"))

    return render_template("reset_password.html")
