"""
auth/otp_service.py
-------------------
Cryptographically secure 6-digit OTP generation, hashing, expiration,
attempt limiting, and resend rate-limiting.
Never stores or logs plain-text OTPs.
"""

import secrets
from datetime import datetime, timedelta
from typing import Tuple, Optional
from werkzeug.security import generate_password_hash, check_password_hash
from config import Config
from database.db import get_db_connection


def generate_secure_otp() -> str:
    """Generate a cryptographically secure 6-digit numeric OTP using secrets."""
    return f"{secrets.randbelow(1000000):06d}"


def mask_email(email: str) -> str:
    """Mask an email address for safe UI display (e.g., vi***@gmail.com)."""
    if "@" not in email:
        return "***"
    local, domain = email.split("@", 1)
    if len(local) <= 2:
        masked_local = local[0] + "*"
    else:
        masked_local = local[:2] + "*" * min(5, len(local) - 2)
    return f"{masked_local}@{domain}"


def _parse_ts(val) -> datetime:
    """Parse either a PostgreSQL datetime object or an SQLite timestamp string."""
    if isinstance(val, datetime):
        return val.replace(tzinfo=None)
    return datetime.strptime(str(val)[:19], "%Y-%m-%d %H:%M:%S")


def create_otp_record(user_id: int, email: str, purpose: str, is_resend: bool = False) -> Tuple[Optional[str], Optional[str], int]:
    """
    Create a new hashed OTP record for 'registration' or 'password_reset'.
    Enforces 60s resend cooldown and max 5 resends per hour on the server.
    Returns: (plain_otp_for_email_only, error_message, cooldown_remaining_seconds)
    """
    norm_email = (email or "").strip().lower()
    norm_purpose = (purpose or "registration").strip().lower()
    now = datetime.utcnow()
    one_hour_ago = (now - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
    expires_at = (now + timedelta(minutes=Config.OTP_EXPIRY_MINUTES)).strftime("%Y-%m-%d %H:%M:%S")
    now_str = now.strftime("%Y-%m-%d %H:%M:%S")

    try:
        with get_db_connection() as conn:
            # Check recent OTPs in the past hour for rate limiting
            recent_rows = conn.execute(
                """SELECT id, last_sent_at, resend_count, verified_at
                   FROM email_otps
                   WHERE user_id = ? AND purpose = ? AND created_at >= ?
                   ORDER BY id DESC""",
                (user_id, norm_purpose, one_hour_ago),
            ).fetchall()

            if is_resend and recent_rows:
                latest = recent_rows[0]
                last_sent = _parse_ts(latest["last_sent_at"])
                elapsed = (now - last_sent).total_seconds()
                if elapsed < Config.OTP_RESEND_COOLDOWN_SECONDS:
                    remaining = int(Config.OTP_RESEND_COOLDOWN_SECONDS - elapsed)
                    return None, f"Please wait {remaining} seconds before requesting a new OTP.", remaining

                total_resends = sum(r["resend_count"] for r in recent_rows) + len(recent_rows)
                if total_resends >= Config.OTP_MAX_RESENDS_PER_HOUR:
                    return None, "Maximum OTP resend limit (5 per hour) reached. Please try again later.", 0

            # Invalidate all prior unverified OTPs for this user & purpose
            conn.execute(
                """UPDATE email_otps SET expires_at = ?
                   WHERE user_id = ? AND purpose = ? AND verified_at IS NULL""",
                ((now - timedelta(seconds=1)).strftime("%Y-%m-%d %H:%M:%S"), user_id, norm_purpose),
            )

            otp_plain = generate_secure_otp()
            otp_hash = generate_password_hash(otp_plain, method="pbkdf2:sha256")
            resend_count = 1 if is_resend else 0

            cur = conn.execute(
                """INSERT INTO email_otps
                   (user_id, email, otp_hash, purpose, expires_at, attempts, max_attempts, resend_count, last_sent_at, created_at)
                   VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?)""",
                (user_id, norm_email, otp_hash, norm_purpose, expires_at, Config.OTP_MAX_ATTEMPTS, resend_count, now_str, now_str),
            )
            print(
                f"[OTP] Inserted OTP record id={cur.lastrowid} for user_id={user_id}, "
                f"email={mask_email(norm_email)}, purpose={norm_purpose}, is_resend={is_resend}",
                flush=True,
            )
    except Exception as exc:
        print(f"[OTP ERROR] create_otp_record failed for {mask_email(norm_email)}: {exc}", flush=True)
        return None, "Unable to generate verification code right now. Please try again.", 0

    return otp_plain, None, Config.OTP_RESEND_COOLDOWN_SECONDS


def verify_otp_record(email: str, otp_input: str, purpose: str) -> Tuple[bool, Optional[int], str]:
    """
    Verify a 6-digit OTP against the latest active hashed OTP for the email & purpose.
    Enforces single-use, 10-min expiration, and max 5 attempts.
    Returns: (success, user_id, message)
    """
    norm_email = (email or "").strip().lower()
    norm_purpose = (purpose or "registration").strip().lower()
    otp_clean = (otp_input or "").strip()
    if not otp_clean.isdigit() or len(otp_clean) != 6:
        return False, None, "OTP must be exactly 6 digits."

    now = datetime.utcnow()
    now_str = now.strftime("%Y-%m-%d %H:%M:%S")

    try:
        with get_db_connection() as conn:
            active_rows = conn.execute(
                """SELECT * FROM email_otps
                   WHERE LOWER(email) = ? AND purpose = ? AND verified_at IS NULL
                   ORDER BY id DESC""",
                (norm_email, norm_purpose),
            ).fetchall()
            print(
                f"[OTP] Verify lookup for email={mask_email(norm_email)}, "
                f"purpose={norm_purpose}: active_rows={len(active_rows)}",
                flush=True,
            )

            if not active_rows:
                diag = conn.execute(
                    """SELECT COUNT(*) AS cnt, MAX(verified_at) AS last_verified, MAX(expires_at) AS last_expires
                       FROM email_otps WHERE LOWER(email) = ? AND purpose = ?""",
                    (norm_email, norm_purpose),
                ).fetchone()
                print(
                    f"[OTP] No active OTP for email={mask_email(norm_email)}, purpose={norm_purpose}: "
                    f"total_rows={diag['cnt']}, last_verified={diag['last_verified']}, last_expires={diag['last_expires']}",
                    flush=True,
                )
                return False, None, "No active OTP found. Please request a new verification code."

            record = active_rows[0]

            if record["attempts"] >= record["max_attempts"]:
                return False, None, "Maximum verification attempts exceeded. Please request a new OTP."

            expires_at = _parse_ts(record["expires_at"])
            if now > expires_at:
                return False, None, "This OTP has expired (10-minute limit). Please request a new OTP."

            if not check_password_hash(record["otp_hash"], otp_clean):
                new_attempts = record["attempts"] + 1
                if new_attempts >= record["max_attempts"]:
                    # Invalidate OTP after max failed attempts
                    conn.execute(
                        "UPDATE email_otps SET attempts = ?, expires_at = ? WHERE id = ?",
                        (new_attempts, (now - timedelta(seconds=1)).strftime("%Y-%m-%d %H:%M:%S"), record["id"]),
                    )
                    return False, None, "Incorrect OTP. Maximum attempts (5) reached; this OTP is now invalidated."
                else:
                    conn.execute(
                        "UPDATE email_otps SET attempts = ? WHERE id = ?",
                        (new_attempts, record["id"]),
                    )
                    left = record["max_attempts"] - new_attempts
                    return False, None, f"Invalid OTP code. {left} attempt(s) remaining."

            # Mark OTP as used (single-use)
            conn.execute(
                "UPDATE email_otps SET verified_at = ? WHERE id = ?",
                (now_str, record["id"]),
            )
            print(f"[OTP] Verified OTP id={record['id']} for user_id={record['user_id']}", flush=True)
            return True, record["user_id"], "Email verified successfully."
    except Exception as exc:
        print(f"[OTP ERROR] verify_otp_record failed for {mask_email(norm_email)}: {exc}", flush=True)
        return False, None, "Unable to verify OTP right now. Please try again."
