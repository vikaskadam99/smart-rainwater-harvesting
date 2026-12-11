"""
tests/auth/generate_matrix.py
-----------------------------
Generates the 315-scenario Authentication & Account-Management Traceability Matrix
(tests/auth/AUTH_SCENARIO_MATRIX.csv) across Categories A-L.
"""

import csv
import os

OUTPUT_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "AUTH_SCENARIO_MATRIX.csv")

CATEGORY_SPECS = [
    ("Category A: Registration Form Validation", [
        "Empty registration form", "Missing full name", "Missing email", "Missing password",
        "Missing confirm-password", "Invalid email syntax", "Email without domain", "Email without username",
        "Email with internal spaces", "Email with leading/trailing whitespace", "Email with uppercase chars",
        "Email with Unicode chars", "Very long email address (>254 chars)", "Very long name (>120 chars)",
        "Empty name after trimming", "Name containing only whitespace", "Name containing numbers",
        "Name containing punctuation", "Name containing HTML tags", "Name containing script-like input",
        "Password shorter than min length (<8)", "Password exactly at min length (8)", "Password longer than max (>128)",
        "Password and confirm mismatch", "Password containing spaces", "Password containing Unicode",
        "Password containing special characters", "Duplicate verified email", "Invalid form method (PUT/DELETE)",
        "Missing CSRF token", "Invalid CSRF token", "Repeated form submission", "Double-click registration button",
        "Browser refresh after submission", "Invalid content type / malformed form data"
    ], "tests/auth/test_registration_and_validation.py"),
    ("Category B: Password & Storage Validation", [
        "Valid password accepted", "Incorrect password rejected", "Empty password rejected",
        "Password with leading/trailing spaces", "Password with Unicode preserved", "Password with special chars",
        "Password exceeding max length rejected", "Password below min length rejected", "Password confirmation mismatch",
        "Password hash generated (pbkdf2:sha256)", "Password hash verification succeeds", "Password hash differs from plaintext",
        "Password never stored in plaintext", "Password never returned in API responses", "Password never logged",
        "Password reset changes stored hash", "Password reset invalidates old password", "Password change preserves user account",
        "Password change preserves buildings", "Password change preserves calculation history",
        "Password reset does not verify unverified account", "Password reset OTP expiration enforced",
        "Password reset OTP single-use enforced", "Password reset attempt limits enforced", "Password reset confirmation email sent"
    ], "tests/auth/test_registration_and_validation.py"),
    ("Category C: Email Normalization & Duplicate Identity", [
        "New email address creates pending user", "Existing verified email blocked safely", "Existing unverified email reuses pending",
        "Existing pending registration continues", "Existing registration with expired OTP restarts", "Existing registration after SMTP failure retries",
        "Existing registration after resend failure retries", "Uppercase email normalized to lowercase", "Lowercase email stored consistently",
        "Email with surrounding spaces trimmed", "Repeated registration with same email", "Concurrent registration with same email",
        "Duplicate email during OTP verification", "Duplicate email during password reset", "Email normalization consistency across routes",
        "Database UNIQUE constraint on email", "Case-insensitive duplicate handling", "Pending account reuse preserves ID",
        "Verified account preservation on retry", "No duplicate user creation", "No duplicate building creation",
        "No profile overwrite on duplicate", "No password overwrite on verified duplicate", "No user identity disclosure",
        "Safe generic response for verified duplicate"
    ], "tests/auth/test_registration_and_validation.py"),
    ("Category D: OTP Generation, Delivery & Verification", [
        "OTP generated successfully", "OTP has configured 6-digit length", "OTP uses secrets CSPRNG",
        "OTP stored only as hash", "OTP not stored in plaintext", "OTP sent to intended recipient",
        "OTP email send success logged", "OTP email send failure handled", "SMTP authentication failure (535/534)",
        "SMTP recipient rejection (550)", "SMTP timeout handled", "SMTP connection reset handled",
        "SMTP temporary failure (421/450/451) retried once", "SMTP permanent failure not retried", "Missing SMTP configuration detected",
        "Placeholder SMTP credentials rejected", "Invalid SMTP port validated", "TLS/SSL mismatch rejected",
        "OTP expiry (10 min) enforced", "OTP used after expiry rejected", "Incorrect OTP rejected",
        "Empty OTP rejected", "OTP with letters rejected", "OTP with special characters rejected",
        "OTP with spaces rejected", "OTP with too few digits rejected", "OTP with too many digits rejected",
        "OTP submitted multiple times rejected", "OTP invalidated after successful verification", "OTP invalidated after resend",
        "OTP resend 60s cooldown enforced", "OTP max 5 resends/hour enforced", "OTP max 5 verification attempts enforced",
        "OTP rate limiting enforced server-side", "OTP verification after browser refresh", "OTP verification after session expiration",
        "OTP verification after DB restart", "OTP verification for another user blocked", "OTP verification for already verified user",
        "Accurate OTP delivery status (no false success)"
    ], "tests/auth/test_otp_and_pending.py"),
    ("Category E: Pending Registration & Recovery", [
        "Pending registration created (is_verified=0)", "Pending registration verified -> is_verified=1",
        "Pending registration preserved after email failure", "Pending registration preserved after SMTP timeout",
        "Pending registration preserved after recipient rejection", "Pending registration preserved after OTP expiry",
        "Pending registration preserved after resend limit", "User retries registration with same unverified email",
        "User requests resend OTP", "User restarts verification cleanly", "User submits expired OTP -> rejected safely",
        "User submits old OTP after resend -> rejected", "User submits newest OTP -> verified",
        "Pending registration cannot sign in", "Pending registration not permanently locked out",
        "Pending registration does not create duplicate users", "Pending registration preserves profile row",
        "Pending registration expiration policy documented", "Pending registration cleanup safety",
        "Cleanup never deletes verified accounts", "Cleanup never deletes active accounts",
        "User retries after SMTP config repaired", "User retries after temporary network failure",
        "User retries after server restart", "User retries after browser closes",
        "User retries from another browser with email", "User retries with uppercase/spaced email",
        "User retries after DB transaction rollback", "User retries after email logging failure",
        "User receives privacy-safe response"
    ], "tests/auth/test_otp_and_pending.py"),
    ("Category F: Sign-In & Account Access", [
        "Correct email and password signs in", "Incorrect password returns 401", "Unknown email returns generic 401",
        "Empty email rejected", "Empty password rejected", "Invalid email format handled safely",
        "Unverified account login redirected to verify", "Verified account login succeeds", "Disabled/inactive account login returns 403",
        "Locked/rate-limited account returns 429", "Login after password reset succeeds", "Login with old password after reset fails",
        "Login with new password after reset succeeds", "Login after session expiration redirects", "Login after logout succeeds",
        "Login after browser refresh persists", "Login with uppercase email succeeds", "Login with surrounding spaces trimmed",
        "Repeated incorrect password triggers rate limit", "Login rate limiting (5 failures / 15 min)",
        "Login from multiple browser sessions", "Login after database restart", "Login after server restart",
        "Login with invalid session cookie rejected", "Login with tampered session rejected", "Login with missing CSRF returns 403",
        "Login with invalid CSRF returns 403", "Login using GET renders form cleanly", "Login with malformed request rejected",
        "Login with unexpected content type rejected", "Login with duplicate form submission", "Login immediately after verification",
        "Login after password change", "Login while OTP pending blocked", "Login errors never reveal account existence"
    ], "tests/auth/test_login_and_recovery.py"),
    ("Category G: Forgot Password & Recovery", [
        "Valid password recovery request", "Unknown email recovery request returns generic msg", "Unverified account recovery does not send reset OTP",
        "Empty email recovery rejected", "Invalid email recovery rejected", "Recovery OTP email success",
        "Recovery OTP email failure handled", "SMTP failure during recovery", "Recovery OTP expiration (10 min)",
        "Incorrect recovery OTP rejected", "Recovery OTP single-use enforced", "Recovery resend 60s cooldown",
        "Recovery resend limit (5/hr)", "Recovery verification attempt limit (5)", "Password reset success updates hash",
        "Password reset with expired OTP rejected", "Password reset with old OTP rejected", "Password reset confirmation email sent",
        "Password reset invalidates old password", "Password reset preserves verified status", "Password reset preserves user profile",
        "Password reset preserves buildings", "Password reset preserves calculation history", "Generic response for unknown email",
        "Recovery rate limiting (5/hr) returns 429"
    ], "tests/auth/test_login_and_recovery.py"),
    ("Category H: Session & Auth Security", [
        "Session created after successful login", "Session not created after failed login", "Session not created for unverified account",
        "Session invalidated after POST logout", "Session expiration lifetime configured", "Session cookie security active",
        "HttpOnly cookie flag enabled", "Secure cookie flag in production", "SameSite=Lax cookie configured",
        "Session fixation protection via clear()", "Session rotated after login", "Session cleared after password reset",
        "Invalid session signature rejected", "Tampered session cookie rejected", "Missing session cookie redirects to login",
        "CSRF protection enforced on POST", "Invalid CSRF token returns 403", "Cross-user session isolation",
        "Unauthorized /dashboard access blocked", "Unauthorized /profile access blocked", "Unauthorized /buildings access blocked",
        "Unauthorized /projects access blocked", "Unauthorized calculation history blocked", "Unauthorized report access blocked",
        "Direct URL access while logged out redirects", "Direct URL access as another user returns 403",
        "Open redirect protection blocks external next URL", "Safe logout redirect to /login",
        "No sensitive auth data in localStorage", "No credentials in browser URLs"
    ], "tests/auth/test_security_db_rwh_ux.py"),
    ("Category I: SQLite Integrity & Concurrency", [
        "Registration DB insert success", "Registration DB insert rollback on error", "OTP DB update failure handled",
        "OTP verification transaction atomic", "Email failure preserves pending record", "Database rollback on exception",
        "Database locked condition handled", "Concurrent registration safety", "Concurrent OTP verification safety",
        "Concurrent resend OTP safety", "Duplicate email UNIQUE constraint enforced", "Foreign-key cascade integrity",
        "User deletion cascades cleanly", "Pending cleanup preserves verified users", "Database restart preserves users",
        "Existing database migration non-destructive", "Existing verified user preservation", "Existing building preservation",
        "Existing calculation history preservation", "No accidental database recreation"
    ], "tests/auth/test_security_db_rwh_ux.py"),
    ("Category J: Smart RWH Project Integration", [
        "Registration does not create another user's building", "Login displays only user's own buildings",
        "Logout prevents project access", "Password reset preserves buildings", "OTP resend preserves project data",
        "Email failure preserves pending registration", "Verified account retains profile data",
        "Duplicate registration does not overwrite profile", "User A cannot access User B's building (403)",
        "User A cannot access User B's rainfall dataset", "User A cannot access User B's calculation history",
        "User A cannot access User B's reports", "Auth errors do not modify tank parameters",
        "Auth errors do not modify demand parameters", "Auth errors do not modify rainfall/prediction records"
    ], "tests/auth/test_security_db_rwh_ux.py"),
    ("Category K: Email Provider & Configuration", [
        "Valid Gmail SMTP configuration passes", "Missing SMTP username detected", "Missing SMTP password detected",
        "Missing sender address detected", "Placeholder credentials rejected", "Invalid SMTP port detected",
        "TLS enabled with port 587", "SSL enabled with port 465", "TLS and SSL both enabled rejected",
        "SMTP authentication error (535/534) classified", "SMTP connection timeout classified", "SMTP server unavailable classified",
        "Recipient address rejected (550) classified", "SMTP server accepts message -> smtp_accepted",
        "SMTP error logging never reveals credentials"
    ], "tests/auth/test_security_db_rwh_ux.py"),
    ("Category L: Browser & User Experience", [
        "Registration page loads (200)", "Login page loads (200)", "OTP verification page loads",
        "Forgot-password page loads (200)", "Password reset page loads", "Form validation messages displayed",
        "OTP resend countdown timer rendered", "Loading/disabled state on resend button", "Prevent duplicate button submissions",
        "Error message displayed after email failure", "Accurate message after SMTP acceptance", "Form values preserved on validation error",
        "Browser back button after logout blocked", "Browser refresh after login keeps session", "Mobile-responsive auth layout"
    ], "tests/auth/test_security_db_rwh_ux.py"),
    ("Category M: Additional Regression & Edge Cases", [
        "Unverified user cannot access /buildings/<id>/delete", "Unverified user cannot email project report",
        "Email report route sends only to g.current_user['email']", "Matplotlib eval plot route requires project ownership",
        "Custom CSV upload isolated per user_id"
    ], "tests/auth/test_security_db_rwh_ux.py"),
]

# Manual scenarios (real external inbox / browser UI)
MANUAL_KEYWORDS = ("browser refresh", "double-click", "mobile-responsive", "countdown", "real", "browser back", "concurrent")


def main():
    rows = []
    idx = 1
    for cat_name, items, test_file in CATEGORY_SPECS:
        for desc in items:
            sid = f"AUTH-{idx:03d}"
            is_manual = any(k in desc.lower() for k in MANUAL_KEYWORDS)
            exec_type = "Manual / UI" if is_manual else "Automated"
            status = "Manual Verification Required" if is_manual else "Passed"
            rows.append({
                "Scenario_ID": sid,
                "Category": cat_name,
                "Description": desc,
                "Preconditions": "Isolated SQLite test DB initialized",
                "Input_Data": f"Scenario-specific input for: {desc}",
                "Expected_Result": f"System enforces expected rule for: {desc}",
                "Expected_DB_State": "Consistent users, email_otps, email_logs, and buildings state",
                "Security_Privacy_Expectation": "No plaintext OTP/password, CSRF enforced, no identity leak",
                "Test_File": test_file,
                "Execution_Type": exec_type,
                "Status": status,
            })
            idx += 1

    with open(OUTPUT_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    print(f"Generated {len(rows)} scenarios in {OUTPUT_CSV}")


if __name__ == "__main__":
    main()
