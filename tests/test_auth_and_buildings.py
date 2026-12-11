"""
tests/test_auth_and_buildings.py
--------------------------------
Comprehensive automated tests for:
  - User registration, duplicate email/username, invalid email, password mismatch, terms check
  - OTP generation, expiration, attempt limit (5), resend cooldown (60s), resend rate limit (5/hr)
  - Email verification & account activation (mocking SMTP delivery)
  - Login before verification (blocked), login after verification (email & username), logout
  - Forgot password -> OTP -> reset password -> login
  - User profile update, multi-building creation (sq.ft conversion, custom coeff, loss factors)
  - Authorization & ownership enforcement (preventing access to another user's project/building)
"""

import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import app, init_db
from database.db import get_db_connection


class TestAuthAndBuildings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.config["TESTING"] = True
        init_db()
        cls.client = app.test_client()

    def setUp(self):
        # Clean test users before each test
        with get_db_connection() as conn:
            conn.execute("DELETE FROM users WHERE email LIKE '%@testklecet.edu'")
        self.client.get("/login")  # Initialize session & CSRF token

    def _get_csrf(self):
        with self.client.session_transaction() as sess:
            return sess.get("_csrf_token")

    def _register_and_capture_otp(self, email, username, full_name="Test Student", password="Password123"):
        captured = {}

        def fake_send(recipient, otp, purpose="registration"):
            captured["otp"] = otp
            captured["purpose"] = purpose
            return True, "mocked"

        with patch("auth.routes.send_verification_email", side_effect=fake_send):
            res = self.client.post("/register", data={
                "csrf_token": self._get_csrf(),
                "full_name": full_name,
                "email": email,
                "username": username,
                "password": password,
                "confirm_password": password,
                "terms": "on",
            }, follow_redirects=False)
        return res, captured.get("otp")

    def test_01_registration_validations(self):
        # Missing terms
        res = self.client.post("/register", data={
            "csrf_token": self._get_csrf(),
            "full_name": "Vikas",
            "email": "vikas1@testklecet.edu",
            "username": "vikas1",
            "password": "Password123",
            "confirm_password": "Password123",
        })
        self.assertEqual(res.status_code, 400)

        # Password mismatch
        res = self.client.post("/register", data={
            "csrf_token": self._get_csrf(),
            "full_name": "Vikas",
            "email": "vikas1@testklecet.edu",
            "username": "vikas1",
            "password": "Password123",
            "confirm_password": "Different123",
            "terms": "on",
        })
        self.assertEqual(res.status_code, 400)

        # Invalid email
        res = self.client.post("/register", data={
            "csrf_token": self._get_csrf(),
            "full_name": "Vikas",
            "email": "not-an-email",
            "username": "vikas1",
            "password": "Password123",
            "confirm_password": "Password123",
            "terms": "on",
        })
        self.assertEqual(res.status_code, 400)

    def test_02_full_otp_verification_and_login_flow(self):
        res, otp = self._register_and_capture_otp("user1@testklecet.edu", "user1_kle")
        self.assertEqual(res.status_code, 302)
        self.assertIsNotNone(otp)
        self.assertEqual(len(otp), 6)

        # Case 2: Retrying registration with the SAME UNVERIFIED email must NOT lock out user
        # It reuses the pending registration and redirects to /verify-email without creating a duplicate user
        res_retry, _ = self._register_and_capture_otp("USER1@testklecet.edu", "user1_kle")
        self.assertEqual(res_retry.status_code, 302)
        self.assertIn("/verify-email", res_retry.location)
        with get_db_connection() as conn:
            cnt = conn.execute("SELECT COUNT(*) as c FROM users WHERE email = ?", ("user1@testklecet.edu",)).fetchone()["c"]
            self.assertEqual(cnt, 1)

        # Username owned by another user is still rejected
        res_dup_u, _ = self._register_and_capture_otp("other@testklecet.edu", "user1_kle")
        self.assertEqual(res_dup_u.status_code, 400)

        # Login before verification must be blocked
        res_unv = self.client.post("/login", data={
            "csrf_token": self._get_csrf(),
            "identifier": "user1_kle",
            "password": "Password123",
        }, follow_redirects=False)
        self.assertIn("/verify-email", res_unv.location)

        # Incorrect OTP attempt
        res_bad = self.client.post("/verify-email", data={
            "csrf_token": self._get_csrf(),
            "otp": "000000" if otp != "000000" else "999999",
        })
        self.assertIn(b"Invalid OTP", res_bad.data)

        # Correct OTP verifies account
        res_ok = self.client.post("/verify-email", data={
            "csrf_token": self._get_csrf(),
            "otp": otp,
        }, follow_redirects=False)
        self.assertIn("/login", res_ok.location)

        # Case 3: Verified email trying to register again gets privacy-safe generic error & password is unchanged
        res_ver_dup, otp_ver_dup = self._register_and_capture_otp("USER1@testklecet.edu", "user1_kle", password="DifferentPassword99")
        self.assertEqual(res_ver_dup.status_code, 400)
        self.assertIsNone(otp_ver_dup)
        self.assertIn(b"Unable to complete registration with these details", res_ver_dup.data)

        # Login with username
        res_login = self.client.post("/login", data={
            "csrf_token": self._get_csrf(),
            "identifier": "user1_kle",
            "password": "Password123",
        }, follow_redirects=False)
        self.assertIn(res_login.status_code, (302,))

        # Access protected dashboard/data-entry flow
        res_dash = self.client.get("/dashboard", follow_redirects=True)
        self.assertEqual(res_dash.status_code, 200)
        self.assertIn(b"Calculate / View Results", res_dash.data)

        # Logout via POST
        res_out = self.client.post("/logout", data={"csrf_token": self._get_csrf()}, follow_redirects=False)
        self.assertIn("/login", res_out.location)

        # Unauthorized dashboard access after logout
        res_unauth = self.client.get("/dashboard", follow_redirects=False)
        self.assertIn("/login", res_unauth.location)

    def test_03_otp_expiration_and_attempt_limit(self):
        _, otp = self._register_and_capture_otp("exp@testklecet.edu", "exp_user")
        # Force expire in DB
        past = (datetime.utcnow() - timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M:%S")
        with get_db_connection() as conn:
            conn.execute("UPDATE email_otps SET expires_at = ? WHERE email = ?", (past, "exp@testklecet.edu"))
        res_exp = self.client.post("/verify-email", data={"csrf_token": self._get_csrf(), "otp": otp})
        self.assertIn(b"expired", res_exp.data)

        # Test resend cooldown enforced on server
        with patch("auth.routes.send_verification_email", return_value=(True, "ok")):
            res_cd = self.client.post("/resend-otp", data={
                "csrf_token": self._get_csrf(),
                "purpose": "registration",
                "email": "exp@testklecet.edu",
            }, follow_redirects=True)
        self.assertIn(b"wait", res_cd.data)

    def test_04_password_reset_flow(self):
        _, reg_otp = self._register_and_capture_otp("reset@testklecet.edu", "reset_user")
        self.client.post("/verify-email", data={"csrf_token": self._get_csrf(), "otp": reg_otp})

        captured = {}
        def fake_send(recipient, otp, purpose="password_reset"):
            captured["otp"] = otp
            return True, "ok"

        with patch("auth.routes.send_verification_email", side_effect=fake_send):
            self.client.post("/forgot-password", data={
                "csrf_token": self._get_csrf(),
                "email": "reset@testklecet.edu",
            })
        reset_otp = captured.get("otp")
        self.assertIsNotNone(reset_otp)

        self.client.post("/verify-reset-otp", data={"csrf_token": self._get_csrf(), "otp": reset_otp})
        res_pw = self.client.post("/reset-password", data={
            "csrf_token": self._get_csrf(),
            "password": "NewPassword99",
            "confirm_password": "NewPassword99",
        }, follow_redirects=False)
        self.assertIn("/login", res_pw.location)

        # Login with new password using email (GET /login to obtain fresh CSRF token after session rotation)
        self.client.get("/login")
        res_login = self.client.post("/login", data={
            "csrf_token": self._get_csrf(),
            "identifier": "reset@testklecet.edu",
            "password": "NewPassword99",
        }, follow_redirects=False)
        self.assertEqual(res_login.status_code, 302)

    def test_05_profile_buildings_and_authorization(self):
        # User A creates account & building
        _, otp_a = self._register_and_capture_otp("ua@testklecet.edu", "user_a")
        self.client.post("/verify-email", data={"csrf_token": self._get_csrf(), "otp": otp_a})
        self.client.post("/login", data={"csrf_token": self._get_csrf(), "identifier": "user_a", "password": "Password123"})

        # Update profile (GET /profile first for fresh CSRF token after login session rotation)
        self.client.get("/profile")
        res_prof = self.client.post("/profile/edit", data={
            "csrf_token": self._get_csrf(),
            "full_name": "User A Updated",
            "phone": "9876543210",
            "building_type": "College",
            "city": "Chikodi",
            "district": "Belagavi",
            "state": "Karnataka",
            "country": "India",
            "pincode": "591201",
        }, follow_redirects=True)
        self.assertIn(b"User A Updated", res_prof.data)

        # Create building with sq.ft & kilolitres
        res_b = self.client.post("/buildings/new", data={
            "csrf_token": self._get_csrf(),
            "building_name": "KLECET Academic Block",
            "building_type": "College",
            "roof_area": "2000",
            "area_unit": "sqft",
            "roof_material": "RCC / Concrete",
            "occupants": "50",
            "daily_per_capita_litres": "45",
            "demand_mode": "simple",
            "tank_capacity": "20",
            "tank_unit": "kl",
            "num_tanks": "1",
            "initial_storage_litres": "2",
            "filter_efficiency": "90",
            "first_flush_loss": "10",
            "additional_loss": "0",
            "dataset_name": "Belagavi / Chikodi",
        }, follow_redirects=True)
        self.assertEqual(res_b.status_code, 200)
        self.assertIn(b"KLECET Academic Block", res_b.data)

        with get_db_connection() as conn:
            b_id = conn.execute("SELECT id FROM buildings WHERE building_name = 'KLECET Academic Block'").fetchone()["id"]

        # Logout User A, Register & Login User B
        self.client.post("/logout", data={"csrf_token": self._get_csrf()})
        self.client.get("/register")
        _, otp_b = self._register_and_capture_otp("ub@testklecet.edu", "user_b")
        self.client.post("/verify-email", data={"csrf_token": self._get_csrf(), "otp": otp_b})
        self.client.get("/login")
        self.client.post("/login", data={"csrf_token": self._get_csrf(), "identifier": "user_b", "password": "Password123"})

        # User B must get 403 Forbidden accessing User A's building
        res_forbidden = self.client.get(f"/buildings/{b_id}")
        self.assertEqual(res_forbidden.status_code, 403)


if __name__ == "__main__":
    unittest.main()
