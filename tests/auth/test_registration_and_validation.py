"""
tests/auth/test_registration_and_validation.py
----------------------------------------------
Covers Categories A (Registration Validation), B (Password & Storage),
and C (Email Normalization & Duplicate Identity Handling).
"""

import json
from werkzeug.security import check_password_hash
from app import app
from database.db import get_db_connection
from tests.auth.base_auth_test import BaseAuthTestCase


class TestRegistrationValidationPasswordAndDuplicates(BaseAuthTestCase):
    # --- Category A: Registration Form Validation ---
    def test_cat_a_empty_and_missing_fields(self):
        # Empty form
        res = self.client.post("/register", data={"csrf_token": self.get_csrf()})
        self.assertEqual(res.status_code, 400)
        # Missing name / whitespace-only name
        for bad_name in ["", "   ", "A"]:
            res, otp, _ = self.register_user("a1@klecet.edu", "user_a1", full_name=bad_name)
            self.assertEqual(res.status_code, 400)
            self.assertIsNone(otp)
        # Very long name (>120 chars)
        res, _, _ = self.register_user("a2@klecet.edu", "user_a2", full_name="N" * 125)
        self.assertEqual(res.status_code, 400)
        # Name with HTML/script-like input is accepted safely and escaped in templates
        res, otp, _ = self.register_user("a3@klecet.edu", "user_a3", full_name="<script>alert(1)</script>")
        self.assertEqual(res.status_code, 302)

    def test_cat_a_email_syntax_edge_cases(self):
        bad_emails = [
            "", "plainaddress", "@domain.com", "user@", "user name@domain.com",
            "user@domain", ("a" * 250) + "@b.com"
        ]
        for idx, bad in enumerate(bad_emails):
            res, otp, _ = self.register_user(bad, f"u_bad_{idx}")
            self.assertEqual(res.status_code, 400, f"Expected 400 for {bad}")
            self.assertIsNone(otp)

    def test_cat_a_csrf_and_method_validation(self):
        # Missing CSRF
        res = self.client.post("/register", data={"full_name": "Vikas", "email": "v@klecet.edu"})
        self.assertEqual(res.status_code, 403)
        # Invalid CSRF
        res = self.client.post("/register", data={"csrf_token": "tampered", "full_name": "Vikas", "email": "v@klecet.edu"})
        self.assertEqual(res.status_code, 403)
        # Malformed JSON content type without form CSRF
        res = self.client.post("/register", data=json.dumps({"email": "v@klecet.edu"}), content_type="application/json")
        self.assertEqual(res.status_code, 403)

    # --- Category B: Password & Storage Validation ---
    def test_cat_b_password_strength_and_hashing(self):
        for weak in ["", "short1", "onlyletters", "12345678", "A1" * 70]:
            res, _, _ = self.register_user("pw@klecet.edu", "pw_user", password=weak)
            self.assertEqual(res.status_code, 400)

        # Exactly min length (8) with special chars, spaces, unicode
        for idx, valid_pw in enumerate(["Passw0rd", "Pass w0rd!", "P@ssw0rd#9", "Passw0rdü"]):
            res, otp, _ = self.register_user(f"pw{idx}@klecet.edu", f"pw_u{idx}", password=valid_pw)
            self.assertEqual(res.status_code, 302)
            with app.app_context():
                with get_db_connection() as conn:
                    row = conn.execute("SELECT password_hash FROM users WHERE email = ?", (f"pw{idx}@klecet.edu",)).fetchone()
                    self.assertNotEqual(row["password_hash"], valid_pw)
                    self.assertTrue(check_password_hash(row["password_hash"], valid_pw))

    def test_cat_b_password_mismatch_and_terms(self):
        res, _, _ = self.register_user("mm@klecet.edu", "mm_user", password="Password123", confirm="Password124")
        self.assertEqual(res.status_code, 400)
        res_t, _, _ = self.register_user("tm@klecet.edu", "tm_user", terms="")
        self.assertEqual(res_t.status_code, 400)

    # --- Category C: Email Normalization & Duplicate Identity ---
    def test_cat_c_normalization_and_duplicate_handling(self):
        # Register with uppercase & surrounding spaces -> normalized to lowercase
        res, otp, _ = self.register_user("  Vikas.Kadam@KLECET.EDU  ", "vikas_k")
        self.assertEqual(res.status_code, 302)
        with app.app_context():
            with get_db_connection() as conn:
                u = conn.execute("SELECT email, is_verified FROM users WHERE username = 'vikas_k'").fetchone()
                self.assertEqual(u["email"], "vikas.kadam@klecet.edu")
                self.assertEqual(u["is_verified"], 0)

        # Retry with unverified email -> reuses pending record, no duplicate user
        res2, _, _ = self.register_user("vikas.kadam@klecet.edu", "vikas_k")
        self.assertEqual(res2.status_code, 302)
        with app.app_context():
            with get_db_connection() as conn:
                cnt = conn.execute("SELECT COUNT(*) as c FROM users WHERE email = 'vikas.kadam@klecet.edu'").fetchone()["c"]
                self.assertEqual(cnt, 1)

        # Verify user, then attempt duplicate registration -> generic privacy-safe message, password unchanged
        self.client.post("/verify-email", data={"csrf_token": self.get_csrf(), "otp": otp})
        res3, otp3, _ = self.register_user("VIKAS.KADAM@klecet.edu", "vikas_k", password="NewPassword999")
        self.assertEqual(res3.status_code, 400)
        self.assertIsNone(otp3)
        self.assertIn(b"Unable to complete registration with these details", res3.data)
        # Original password still works
        res_login = self.login_user("vikas.kadam@klecet.edu", "Password123")
        self.assertEqual(res_login.status_code, 302)
