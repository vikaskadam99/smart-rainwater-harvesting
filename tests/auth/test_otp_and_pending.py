"""
tests/auth/test_otp_and_pending.py
----------------------------------
Covers Categories D (OTP Generation, Delivery, Verification)
and E (Pending Registration and Recovery).
"""

from datetime import datetime, timedelta
from unittest.mock import patch
from app import app
from database.db import get_db_connection
from auth.otp_service import generate_secure_otp
from tests.auth.base_auth_test import BaseAuthTestCase


class TestOTPAndPendingRegistration(BaseAuthTestCase):
    def test_cat_d_otp_security_and_invalid_inputs(self):
        # Secure 6-digit OTP generation
        otps = {generate_secure_otp() for _ in range(20)}
        self.assertTrue(all(len(o) == 6 and o.isdigit() for o in otps))
        self.assertGreater(len(otps), 15)

        res, otp, _ = self.register_user("otp1@klecet.edu", "otp_u1")
        self.assertEqual(res.status_code, 302)

        # OTP stored only as hash, never plaintext
        with app.app_context():
            with get_db_connection() as conn:
                row = conn.execute("SELECT otp_hash FROM email_otps WHERE email = 'otp1@klecet.edu'").fetchone()
                self.assertNotEqual(row["otp_hash"], otp)
                self.assertNotIn(otp, row["otp_hash"])

        # Malformed OTP inputs rejected
        for bad_otp in ["", "123", "1234567", "abcdef", "12 345", "12@456"]:
            res_b = self.client.post("/verify-email", data={"csrf_token": self.get_csrf(), "otp": bad_otp})
            self.assertIn(b"6 digits", res_b.data)

    def test_cat_d_otp_attempts_and_single_use(self):
        _, otp, _ = self.register_user("otp2@klecet.edu", "otp_u2")
        wrong = "000000" if otp != "000000" else "999999"

        # 5 wrong attempts invalidate the OTP
        for _ in range(5):
            res_w = self.client.post("/verify-email", data={"csrf_token": self.get_csrf(), "otp": wrong})
        self.assertIn(b"Maximum attempts", res_w.data)

        # Even the right OTP is now rejected
        res_late = self.client.post("/verify-email", data={"csrf_token": self.get_csrf(), "otp": otp})
        self.assertIn(b"Maximum verification attempts", res_late.data)

    def test_cat_d_otp_expiry_and_resend_invalidation(self):
        _, otp1, _ = self.register_user("otp3@klecet.edu", "otp_u3")

        # Expire OTP1 manually & test rejection
        past = (datetime.utcnow() - timedelta(minutes=11)).strftime("%Y-%m-%d %H:%M:%S")
        with app.app_context():
            with get_db_connection() as conn:
                conn.execute("UPDATE email_otps SET expires_at = ? WHERE email = 'otp3@klecet.edu'", (past,))
        res_exp = self.client.post("/verify-email", data={"csrf_token": self.get_csrf(), "otp": otp1})
        self.assertIn(b"expired", res_exp.data)

        # Bypass cooldown timestamp in DB to test resend invalidating old OTP
        old_sent = (datetime.utcnow() - timedelta(seconds=65)).strftime("%Y-%m-%d %H:%M:%S")
        with app.app_context():
            with get_db_connection() as conn:
                conn.execute("UPDATE email_otps SET last_sent_at = ? WHERE email = 'otp3@klecet.edu'", (old_sent,))

        captured = {}
        with patch("auth.routes.send_verification_email", side_effect=lambda r, o, purpose="registration": (captured.update({"otp": o}) or (True, "ok"))):
            self.client.post("/resend-otp", data={"csrf_token": self.get_csrf(), "purpose": "registration", "email": "otp3@klecet.edu"})
        otp2 = captured["otp"]

        # Old OTP1 no longer works; new OTP2 works once
        res_old = self.client.post("/verify-email", data={"csrf_token": self.get_csrf(), "otp": otp1})
        self.assertNotIn(b"verified", res_old.data.lower())
        res_new = self.client.post("/verify-email", data={"csrf_token": self.get_csrf(), "otp": otp2}, follow_redirects=False)
        self.assertIn("/login", res_new.location)

    def test_cat_e_pending_recovery_after_smtp_failure(self):
        # First registration fails SMTP -> pending user preserved, NOT verified
        res, otp1, _ = self.register_user("fail@klecet.edu", "fail_u", mock_send=(False, "SMTP error"))
        self.assertEqual(res.status_code, 302)
        with app.app_context():
            with get_db_connection() as conn:
                u = conn.execute("SELECT is_verified FROM users WHERE email = 'fail@klecet.edu'").fetchone()
                self.assertEqual(u["is_verified"], 0)

        # Simulate cooldown elapsed, user retries registration with same email after SMTP fixed
        old_sent = (datetime.utcnow() - timedelta(seconds=65)).strftime("%Y-%m-%d %H:%M:%S")
        with app.app_context():
            with get_db_connection() as conn:
                conn.execute("UPDATE email_otps SET last_sent_at = ? WHERE email = 'fail@klecet.edu'", (old_sent,))

        res2, otp2, _ = self.register_user("fail@klecet.edu", "fail_u", mock_send=(True, "ok"))
        self.assertEqual(res2.status_code, 302)
        res_ver = self.client.post("/verify-email", data={"csrf_token": self.get_csrf(), "otp": otp2}, follow_redirects=False)
        self.assertIn("/login", res_ver.location)
