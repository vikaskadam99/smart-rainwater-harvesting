"""
auth/email_service.py
---------------------
Centralized, diagnostic-aware SMTP email delivery service for Smart RWH System.
Features:
  - Validates recipient address and SMTP config (port 587 STARTTLS vs port 465 SSL)
  - Classifies SMTP errors (535, 534, 550, 421/450/451, timeout, DNS, TLS/SSL)
  - Limited single retry for temporary 4xx failures; never retries permanent 5xx errors
  - Logs masked recipient, event type, status, error_code, and Message-ID to SQLite email_logs
  - Never logs or stores OTPs, reset tokens, or SMTP credentials
"""

import base64
import html
import json
import logging
import os
import re
import smtplib
import socket
import ssl
import time
import urllib.error
import urllib.request
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr, make_msgid
from typing import Any, Dict, Optional, Tuple
from flask import current_app, has_app_context
from config import Config
from database.db import get_db_connection
from auth.otp_service import mask_email

logger = logging.getLogger("smart_rwh.email")
EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")


def _get_cfg(key: str, default: Any = None) -> Any:
    if has_app_context() and key in current_app.config:
        return current_app.config[key]
    return getattr(Config, key, default)


def _log_email_event(
    event_type: str,
    recipient: str,
    delivery_status: str,
    success: bool,
    error_code: Optional[str],
    message_id: Optional[str],
    provider_response: Optional[str],
):
    """Persist sanitized email delivery metadata to SQLite without OTPs or credentials."""
    if not _get_cfg("EMAIL_LOG_ENABLED", True):
        return
    try:
        mask_flag = _get_cfg("EMAIL_LOG_MASK_RECIPIENT", True)
        masked = (mask_email(recipient) if mask_flag else recipient) if "@" in (recipient or "") else "***"
        with get_db_connection() as conn:
            conn.execute(
                """INSERT INTO email_logs
                   (event_type, masked_recipient, delivery_status, success, error_code, message_id, provider_response)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    event_type,
                    masked,
                    delivery_status,
                    1 if success else 0,
                    error_code,
                    message_id,
                    (provider_response or "")[:240],
                ),
            )
    except Exception:
        pass  # Never crash request flow on auxiliary log failure


def _classify_smtp_exception(exc: Exception) -> Tuple[str, str, bool]:
    """
    Map SMTP/network exceptions to (error_code, safe_diagnostic_message, is_temporary).
    """
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        code = getattr(exc, "smtp_code", 535)
        if code == 534:
            return "SMTP_534_APP_PASSWORD_REQUIRED", "Gmail App Password required (enable 2-Step Verification).", False
        return "SMTP_535_AUTH_FAILED", "SMTP authentication failed. Verify MAIL_USERNAME and App Password.", False

    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "SMTP_550_RECIPIENT_REJECTED", "Recipient address rejected by mail server or policy.", False

    if isinstance(exc, smtplib.SMTPResponseException):
        code = getattr(exc, "smtp_code", 500)
        if code in (421, 450, 451):
            return f"SMTP_{code}_TEMPORARY_FAILURE", f"Temporary mail server failure (SMTP {code}).", True
        if code == 550:
            return "SMTP_550_POLICY_OR_REJECTED", "Message rejected by mail server policy (550).", False
        return f"SMTP_{code}_ERROR", f"SMTP server returned error code {code}.", False

    if isinstance(exc, (socket.timeout, TimeoutError)):
        return "SMTP_TIMEOUT", "Connection to SMTP server timed out. Check network/firewall.", True

    if isinstance(exc, socket.gaierror):
        return "SMTP_DNS_FAILURE", "DNS resolution failed for MAIL_SERVER. Verify hostname.", False

    if isinstance(exc, ssl.SSLError):
        return "SMTP_TLS_SSL_FAILURE", "TLS/SSL handshake failed. Check port 587 (TLS) vs 465 (SSL).", False

    if isinstance(exc, smtplib.SMTPConnectError):
        return "SMTP_CONNECT_ERROR", "Could not connect to SMTP server. Check host, port, and firewall.", True

    return "SMTP_DELIVERY_ERROR", "Unable to deliver email due to an unexpected mail transport error.", False


def send_email(
    to_email: str,
    subject: str,
    text_body: str,
    html_body: Optional[str] = None,
    event_type: str = "general",
) -> Dict[str, Any]:
    """
    Send an email using centralized SMTP config with validation, error classification,
    sanitized logging, and single retry on temporary 4xx failures.
    """
    recipient = (to_email or "").strip()
    if not EMAIL_REGEX.match(recipient):
        res = {
            "success": False,
            "delivery_status": "send_failed",
            "error_code": "INVALID_RECIPIENT",
            "message_id": None,
            "provider_response": "Malformed or empty recipient address.",
            "user_message": "Invalid recipient email address.",
        }
        _log_email_event(event_type, recipient, "send_failed", False, res["error_code"], None, res["provider_response"])
        return res

    mail_enabled = bool(_get_cfg("MAIL_ENABLED", True))
    suppress = bool(_get_cfg("MAIL_SUPPRESS_SEND", False)) or bool(_get_cfg("TESTING", False)) or not mail_enabled
    mail_server = _get_cfg("MAIL_SERVER", "smtp.gmail.com")
    mail_port = int(_get_cfg("MAIL_PORT", 587))
    use_tls = bool(_get_cfg("MAIL_USE_TLS", True))
    use_ssl = bool(_get_cfg("MAIL_USE_SSL", False))
    username = _get_cfg("MAIL_USERNAME", "")
    password = _get_cfg("MAIL_PASSWORD", "")
    sender_email = _get_cfg("MAIL_DEFAULT_SENDER", "") or username
    sender_name = _get_cfg("MAIL_DEFAULT_SENDER_NAME", _get_cfg("MAIL_SENDER_NAME", "Smart RWH System"))
    debug_level = 1 if _get_cfg("MAIL_DEBUG", False) else 0
    timeout_sec = int(_get_cfg("MAIL_TIMEOUT", 20))

    if use_tls and use_ssl:
        res = {
            "success": False,
            "delivery_status": "send_failed",
            "error_code": "CONFIG_TLS_SSL_CONFLICT",
            "message_id": None,
            "provider_response": "MAIL_USE_TLS and MAIL_USE_SSL cannot both be True.",
            "user_message": "Email server configuration error. Contact administrator.",
        }
        _log_email_event(event_type, recipient, "send_failed", False, res["error_code"], None, res["provider_response"])
        return res

    from config import _is_placeholder
    mailjet_api_key = (os.environ.get("MAILJET_API_KEY") or _get_cfg("MAILJET_API_KEY", "") or "").strip()
    mailjet_secret_key = (os.environ.get("MAILJET_SECRET_KEY") or _get_cfg("MAILJET_SECRET_KEY", "") or "").strip()
    mj_sender_email = (os.environ.get("SENDER_EMAIL") or _get_cfg("SENDER_EMAIL", "") or "").strip()
    resend_api_key = (os.environ.get("RESEND_API_KEY") or _get_cfg("RESEND_API_KEY", "") or "").strip()

    # 1. Primary Provider: Mailjet v3.1 HTTPS API
    if not suppress and mailjet_api_key and mailjet_secret_key and mj_sender_email:
        basic_token = base64.b64encode(f"{mailjet_api_key}:{mailjet_secret_key}".encode()).decode()
        mj_payload = {
            "Messages": [
                {
                    "From": {"Email": mj_sender_email, "Name": "Smart RWH"},
                    "To": [{"Email": recipient}],
                    "Subject": subject,
                    "HTMLPart": html_body or f"<p>{html.escape(text_body)}</p>",
                    "TextPart": text_body,
                }
            ]
        }
        mj_req = urllib.request.Request(
            "https://api.mailjet.com/v3.1/send",
            data=json.dumps(mj_payload).encode("utf-8"),
            headers={
                "Authorization": f"Basic {basic_token}",
                "Content-Type": "application/json",
                "User-Agent": "Smart-RWH-System/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(mj_req, timeout=timeout_sec) as resp:
                resp_body = resp.read().decode("utf-8", errors="replace")
                resp_json = json.loads(resp_body) if resp_body else {}
                msg_info = (resp_json.get("Messages") or [{}])[0]
                mj_id = str(((msg_info.get("To") or [{}])[0]).get("MessageID") or "")
                _log_email_event(event_type, recipient, "mailjet_accepted", True, None, mj_id, f"HTTP {resp.status} Accepted by Mailjet")
                return {
                    "success": True,
                    "delivery_status": "mailjet_accepted",
                    "error_code": None,
                    "message_id": mj_id or None,
                    "provider_response": f"HTTP {resp.status} Accepted by Mailjet",
                    "user_message": "Email accepted by Mailjet API for delivery.",
                }
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            print(f"[EMAIL ERROR] Mailjet HTTP {exc.code}: {err_body}", flush=True)
            logger.warning("Mailjet API HTTP %s for %s: %s", exc.code, mask_email(recipient), err_body[:200])
            _log_email_event(event_type, recipient, "send_failed", False, f"MAILJET_HTTP_{exc.code}", None, err_body[:200])
            return {
                "success": False,
                "delivery_status": "send_failed",
                "error_code": f"MAILJET_HTTP_{exc.code}",
                "message_id": None,
                "provider_response": err_body[:200],
                "user_message": "Email service unavailable, please try again later.",
            }
        except Exception as exc:
            print(f"[EMAIL ERROR] Mailjet Exception: {exc}", flush=True)
            logger.warning("Mailjet API transport error for %s: %s", mask_email(recipient), str(exc))
            _log_email_event(event_type, recipient, "send_failed", False, "MAILJET_TRANSPORT_ERROR", None, str(exc)[:200])
            return {
                "success": False,
                "delivery_status": "send_failed",
                "error_code": "MAILJET_TRANSPORT_ERROR",
                "message_id": None,
                "provider_response": str(exc)[:200],
                "user_message": "Email service unavailable, please try again later.",
            }

    # 2. Fallback Provider: Resend HTTPS API
    if not suppress and resend_api_key:
        resend_from = (os.environ.get("RESEND_FROM_EMAIL") or "Smart RWH <onboarding@resend.dev>").strip()
        payload = {
            "from": resend_from,
            "to": [recipient],
            "subject": subject,
            "html": html_body or f"<p>{html.escape(text_body)}</p>",
            "text": text_body,
        }
        req = urllib.request.Request(
            "https://api.resend.com/emails",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {resend_api_key}",
                "Content-Type": "application/json",
                "User-Agent": "Smart-RWH-System/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                resp_body = resp.read().decode("utf-8", errors="replace")
                resp_json = json.loads(resp_body) if resp_body else {}
                resend_id = resp_json.get("id")
                _log_email_event(event_type, recipient, "resend_accepted", True, None, resend_id, f"HTTP {resp.status} Accepted by Resend")
                return {
                    "success": True,
                    "delivery_status": "resend_accepted",
                    "error_code": None,
                    "message_id": resend_id,
                    "provider_response": f"HTTP {resp.status} Accepted by Resend",
                    "user_message": "Email accepted by Resend API for delivery.",
                }
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            print(f"[EMAIL ERROR] Resend HTTP {exc.code}: {err_body}", flush=True)
            logger.warning("Resend API HTTP %s for %s: %s", exc.code, mask_email(recipient), err_body[:200])
            _log_email_event(event_type, recipient, "send_failed", False, f"RESEND_HTTP_{exc.code}", None, err_body[:200])
            return {
                "success": False,
                "delivery_status": "send_failed",
                "error_code": f"RESEND_HTTP_{exc.code}",
                "message_id": None,
                "provider_response": err_body[:200],
                "user_message": "Email service unavailable, please try again later.",
            }
        except Exception as exc:
            print(f"[EMAIL ERROR] Resend Exception: {exc}", flush=True)
            logger.warning("Resend API transport error for %s: %s", mask_email(recipient), str(exc))
            _log_email_event(event_type, recipient, "send_failed", False, "RESEND_TRANSPORT_ERROR", None, str(exc)[:200])
            return {
                "success": False,
                "delivery_status": "send_failed",
                "error_code": "RESEND_TRANSPORT_ERROR",
                "message_id": None,
                "provider_response": str(exc)[:200],
                "user_message": "Email service unavailable, please try again later.",
            }

    if not suppress and (_is_placeholder(username) or _is_placeholder(password) or _is_placeholder(sender_email)):
        res = {
            "success": False,
            "delivery_status": "send_failed",
            "error_code": "CONFIG_MISSING_CREDENTIALS",
            "message_id": None,
            "provider_response": "SMTP_EMAIL/MAIL_USERNAME or SMTP_PASSWORD/MAIL_PASSWORD not configured.",
            "user_message": "Email service unavailable, please try again later.",
        }
        _log_email_event(event_type, recipient, "send_failed", False, res["error_code"], None, res["provider_response"])
        return res

    msg_id = make_msgid(domain=sender_email.split("@")[-1] if "@" in sender_email else "localhost")
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = formataddr((sender_name, sender_email))
    msg["To"] = recipient
    msg["Message-ID"] = msg_id
    msg.attach(MIMEText(text_body, "plain", "utf-8"))
    if html_body:
        msg.attach(MIMEText(html_body, "html", "utf-8"))

    if suppress:
        _log_email_event(event_type, recipient, "smtp_accepted", True, None, msg_id, "Suppressed (testing/suppress mode)")
        return {
            "success": True,
            "delivery_status": "smtp_accepted",
            "error_code": None,
            "message_id": msg_id,
            "provider_response": "Suppressed in test mode",
            "user_message": "Email accepted (test suppress mode).",
        }

    # Attempt send with at most 1 retry for temporary 4xx failures
    last_code, last_diag = "SMTP_DELIVERY_ERROR", "Unknown error"
    for attempt in range(2):
        try:
            if use_ssl or mail_port == 465:
                with smtplib.SMTP_SSL(mail_server, mail_port, timeout=timeout_sec) as server:
                    server.set_debuglevel(debug_level)
                    server.login(username, password)
                    refused = server.sendmail(sender_email, [recipient], msg.as_string())
            else:
                with smtplib.SMTP(mail_server, mail_port, timeout=timeout_sec) as server:
                    server.set_debuglevel(debug_level)
                    server.ehlo()
                    if use_tls:
                        server.starttls()
                        server.ehlo()
                    server.login(username, password)
                    refused = server.sendmail(sender_email, [recipient], msg.as_string())

            if refused:
                last_code = "SMTP_550_RECIPIENT_REJECTED"
                last_diag = "Recipient refused by SMTP server."
                break

            _log_email_event(event_type, recipient, "smtp_accepted", True, None, msg_id, "250 OK Accepted by SMTP")
            return {
                "success": True,
                "delivery_status": "smtp_accepted",
                "error_code": None,
                "message_id": msg_id,
                "provider_response": "Accepted by SMTP server (250 OK)",
                "user_message": "Email accepted by SMTP server for delivery.",
            }
        except Exception as exc:
            err_code, diag_msg, is_temp = _classify_smtp_exception(exc)
            last_code, last_diag = err_code, diag_msg
            logger.warning("Email send failed [%s] for %s: %s", err_code, mask_email(recipient), diag_msg)
            if is_temp and attempt == 0:
                time.sleep(1.0)
                continue
            break

    _log_email_event(event_type, recipient, "send_failed", False, last_code, msg_id, last_diag)
    return {
        "success": False,
        "delivery_status": "send_failed",
        "error_code": last_code,
        "message_id": msg_id,
        "provider_response": last_diag,
        "user_message": "Email service unavailable, please try again later.",
    }


def test_smtp_connection() -> Dict[str, Any]:
    """Diagnostic helper: validate config and test SMTP handshake + login without sending an email."""
    valid, issues = Config.validate_mail_config()
    if not valid:
        return {"success": False, "error_code": "CONFIG_INVALID", "details": "; ".join(issues)}

    try:
        if Config.MAIL_USE_SSL or Config.MAIL_PORT == 465:
            with smtplib.SMTP_SSL(Config.MAIL_SERVER, Config.MAIL_PORT, timeout=12) as server:
                server.login(Config.MAIL_USERNAME, Config.MAIL_PASSWORD)
        else:
            with smtplib.SMTP(Config.MAIL_SERVER, Config.MAIL_PORT, timeout=12) as server:
                server.ehlo()
                if Config.MAIL_USE_TLS:
                    server.starttls()
                    server.ehlo()
                server.login(Config.MAIL_USERNAME, Config.MAIL_PASSWORD)
        return {
            "success": True,
            "error_code": None,
            "details": f"Connected and authenticated to {Config.MAIL_SERVER}:{Config.MAIL_PORT} successfully.",
        }
    except Exception as exc:
        code, msg, _ = _classify_smtp_exception(exc)
        return {"success": False, "error_code": code, "details": msg}


def _wrap_html_template(heading: str, body_html: str) -> str:
    return f"""
    <!DOCTYPE html>
    <html>
    <body style="font-family: Arial, sans-serif; background-color: #f0f9ff; padding: 24px; color: #0f172a;">
        <div style="max-width: 560px; margin: 0 auto; background: #ffffff; border-radius: 12px; border: 1px solid #bae6fd; overflow: hidden;">
            <div style="background: linear-gradient(135deg, #0f172a, #0284c7); padding: 20px 24px; color: #ffffff;">
                <h2 style="margin: 0; font-size: 18px;">Smart Rainwater Harvesting and Water Demand Management System</h2>
                <p style="margin: 4px 0 0; font-size: 12px; color: #bae6fd;">KLE College of Engineering &amp; Technology (KLECET), Chikodi</p>
            </div>
            <div style="padding: 24px;">
                <h3 style="margin-top: 0; color: #0369a1;">{html.escape(heading)}</h3>
                {body_html}
            </div>
        </div>
    </body>
    </html>
    """


def send_verification_email(recipient_email: str, otp: str, purpose: str = "registration") -> Tuple[bool, str]:
    """Send 6-digit registration or password-reset OTP email."""
    safe_otp = html.escape(otp)
    if purpose == "password_reset":
        subject = "Password Reset OTP - Your Smart RWH 6-Digit Verification OTP"
        heading = "Password Reset Verification"
        subtitle = "Use the 6-digit code below to verify your identity and reset your password."
        event_type = "password_reset_otp"
    else:
        subject = "Your Smart RWH 6-Digit Verification OTP"
        heading = "Verify Your Email Address"
        subtitle = "Use the verification code below to complete your account registration."
        event_type = "registration_otp"

    text_body = (
        f"Smart Rainwater Harvesting and Water Demand Management System\n"
        f"{heading}\n\n"
        f"Your Verification Code: {otp}\n"
        f"This OTP is valid for {Config.OTP_EXPIRY_MINUTES} minutes.\n"
        f"For your security, do not share this code with anyone."
    )
    body_html = f"""
        <h2>Your Verification Code: <strong>{safe_otp}</strong></h2>
        <p style="font-size: 14px; color: #334155;">{html.escape(subtitle)}</p>
        <p style="font-size: 13px; color: #475569;">This OTP is valid for <strong>{Config.OTP_EXPIRY_MINUTES} minutes</strong> and can only be used once.</p>
        <p style="font-size: 13px; color: #475569;">This verification code expires in <strong>{Config.OTP_EXPIRY_MINUTES} minutes</strong> and can only be used once.</p>
        <p style="font-size: 12px; color: #dc2626; margin-top: 16px;">
            <strong>Security Notice:</strong> Do not share this OTP with anyone.
        </p>
    """
    res = send_email(
        to_email=recipient_email,
        subject=subject,
        text_body=text_body,
        html_body=_wrap_html_template(heading, body_html),
        event_type=event_type,
    )
    return res["success"], res["user_message"]


def send_password_reset_confirmation_email(recipient_email: str, full_name: str) -> Dict[str, Any]:
    """Send confirmation email after a successful password reset."""
    safe_name = html.escape(full_name or "User")
    subject = "Password Reset Successful - Smart Rainwater Harvesting System"
    text_body = (
        f"Hello {full_name},\n\n"
        f"Your password for the Smart Rainwater Harvesting and Water Demand Management System has been updated.\n"
        f"If you did not perform this action, please reset your password immediately."
    )
    body_html = f"""
        <p style="font-size: 14px; color: #334155;">Hello <strong>{safe_name}</strong>,</p>
        <p style="font-size: 14px; color: #334155;">Your account password has been successfully updated. All previous sessions were cleared.</p>
        <p style="font-size: 12px; color: #dc2626;">If you did not make this change, please contact your administrator immediately.</p>
    """
    return send_email(
        to_email=recipient_email,
        subject=subject,
        text_body=text_body,
        html_body=_wrap_html_template("Password Reset Confirmation", body_html),
        event_type="password_reset_confirmation",
    )


def send_project_report_email(
    recipient_email: str,
    full_name: str,
    project: Dict[str, Any],
    harvest: Dict[str, Any],
    sim: Dict[str, Any],
) -> Dict[str, Any]:
    """Send a verified user's actual saved project hydrological report via email."""
    safe_name = html.escape(full_name or "User")
    safe_proj = html.escape(str(project["project_name"]))
    safe_loc = html.escape(str(project["location"]))
    safe_mat = html.escape(str(project["roof_material"]))

    subject = f"Rainwater Harvesting Report: {project['project_name']}"
    text_body = (
        f"Hello {full_name},\n\n"
        f"Project: {project['project_name']} ({project['location']})\n"
        f"Rooftop Area: {project['roof_area']} m2 | Material: {project['roof_material']} (C={project['runoff_coefficient']})\n"
        f"Total Forecast Rainfall: {harvest['total_rainfall_mm']} mm\n"
        f"Net Harvestable Water: {harvest['net_harvest_litres']} L (Gross: {harvest['gross_harvest_litres']} L)\n"
        f"Annual Water Demand: {harvest['annual_demand_litres']} L ({harvest['daily_demand_litres']} L/day)\n"
        f"Tank Capacity: {project['tank_capacity']} L | Peak Storage: {sim['peak_storage_litres']} L\n"
        f"Overflow: {sim['total_overflow_litres']} L | Municipal Backup Needed: {sim['municipal_backup_litres']} L\n"
        f"Estimated Days Available: {sim['estimated_days_available']} Days\n"
    )
    body_html = f"""
        <p style="font-size: 14px; color: #334155;">Hello <strong>{safe_name}</strong>, here is your saved project summary:</p>
        <table style="width: 100%; border-collapse: collapse; font-size: 13px; margin-top: 12px;">
            <tr><td style="padding:6px; border-bottom:1px solid #e2e8f0;"><strong>Project</strong></td><td style="padding:6px; border-bottom:1px solid #e2e8f0;">{safe_proj} ({safe_loc})</td></tr>
            <tr><td style="padding:6px; border-bottom:1px solid #e2e8f0;"><strong>Catchment</strong></td><td style="padding:6px; border-bottom:1px solid #e2e8f0;">{project['roof_area']} m² &bull; {safe_mat} (C={project['runoff_coefficient']})</td></tr>
            <tr><td style="padding:6px; border-bottom:1px solid #e2e8f0;"><strong>Net Harvestable Water</strong></td><td style="padding:6px; border-bottom:1px solid #e2e8f0;">{int(harvest['net_harvest_litres']):,} L (Gross: {int(harvest['gross_harvest_litres']):,} L)</td></tr>
            <tr><td style="padding:6px; border-bottom:1px solid #e2e8f0;"><strong>Annual Water Demand</strong></td><td style="padding:6px; border-bottom:1px solid #e2e8f0;">{int(harvest['annual_demand_litres']):,} L ({int(harvest['daily_demand_litres']):,} L/day)</td></tr>
            <tr><td style="padding:6px; border-bottom:1px solid #e2e8f0;"><strong>Tank Overflow / Backup</strong></td><td style="padding:6px; border-bottom:1px solid #e2e8f0;">{int(sim['total_overflow_litres']):,} L / {int(sim['municipal_backup_litres']):,} L</td></tr>
            <tr><td style="padding:6px;"><strong>Days of Availability</strong></td><td style="padding:6px;">{sim['estimated_days_available']} Days</td></tr>
        </table>
    """
    return send_email(
        to_email=recipient_email,
        subject=subject,
        text_body=text_body,
        html_body=_wrap_html_template("Rainwater Harvesting Analytical Report", body_html),
        event_type="project_report",
    )
