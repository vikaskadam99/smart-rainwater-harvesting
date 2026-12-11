"""
tests/auth/test_security_db_rwh_ux.py
------------------------------------
Covers Categories H (Session & Auth Security), I (SQLite Integrity),
J (Smart RWH Project Integration), K (Email Provider & Config), and L (UX).
"""

import smtplib
from unittest.mock import patch
from app import app
from config import Config
from auth.email_service import send_email
from database.db import get_db_connection
from tests.auth.base_auth_test import BaseAuthTestCase


class TestSecurityDBRWHAndUX(BaseAuthTestCase):
    def test_cat_h_session_csrf_and_open_redirect(self):
        # Unauthorized access to protected URLs redirects to /login
        for url in ["/", "/dashboard", "/profile", "/buildings", "/projects", "/upload-rainfall"]:
            res = self.client.get(url, follow_redirects=False)
            self.assertEqual(res.status_code, 302)
            self.assertIn("/login", res.location)

        # Open redirect protection: external next URL is ignored
        self.create_verified_user("sec@klecet.edu", "sec_u", "Password123")
        self.client.get("/login")
        res_login = self.client.post("/login", data={
            "csrf_token": self.get_csrf(),
            "identifier": "sec_u",
            "password": "Password123",
            "next": "https://evil.example.com/phish",
        }, follow_redirects=False)
        self.assertEqual(res_login.status_code, 302)
        self.assertNotIn("evil.example.com", res_login.location)

    def test_cat_i_j_cross_user_isolation_and_db_integrity(self):
        # User A creates building
        self.create_verified_user("a@klecet.edu", "user_a", "Password123")
        self.login_user("user_a", "Password123")
        self.client.get("/buildings/new")
        self.client.post("/buildings/new", data={
            "csrf_token": self.get_csrf(),
            "building_name": "User A Private Building",
            "roof_area": "150", "area_unit": "sqm", "roof_material": "RCC / Concrete",
            "occupants": "4", "daily_per_capita_litres": "135", "demand_mode": "simple",
            "tank_capacity": "5000", "tank_unit": "litres", "num_tanks": "1",
            "initial_storage_litres": "0", "filter_efficiency": "90",
            "first_flush_loss": "10", "additional_loss": "0", "dataset_name": "Belagavi / Chikodi",
        })
        with app.app_context():
            with get_db_connection() as conn:
                b_id = conn.execute("SELECT id FROM buildings WHERE building_name = 'User A Private Building'").fetchone()["id"]
        self.client.post("/logout", data={"csrf_token": self.get_csrf()})

        # User B logs in and cannot access or delete User A's building
        self.create_verified_user("b@klecet.edu", "user_b", "Password123")
        self.login_user("user_b", "Password123")
        self.assertEqual(self.client.get(f"/buildings/{b_id}").status_code, 403)
        self.client.get("/buildings")
        self.assertEqual(self.client.post(f"/buildings/{b_id}/delete", data={"csrf_token": self.get_csrf()}).status_code, 403)

    def test_cat_k_email_provider_error_classification(self):
        with app.app_context():
            app.config["TESTING"] = False
            app.config["MAIL_SUPPRESS_SEND"] = False
            app.config["MAIL_USERNAME"] = "sender@gmail.com"
            app.config["MAIL_PASSWORD"] = "app_pw"
            app.config["MAIL_DEFAULT_SENDER"] = "sender@gmail.com"
            try:
                with patch("auth.email_service.smtplib.SMTP") as mock_smtp:
                    mock_smtp.return_value.__enter__.return_value.login.side_effect = smtplib.SMTPAuthenticationError(534, b"App password required")
                    res = send_email("student@stc.edu.in", "Subj", "Body", event_type="test_534")
                    self.assertEqual(res["error_code"], "SMTP_534_APP_PASSWORD_REQUIRED")
                    self.assertEqual(res["delivery_status"], "send_failed")
            finally:
                app.config["TESTING"] = True

    def test_cat_l_all_auth_pages_render_cleanly(self):
        for path in ["/register", "/login", "/forgot-password"]:
            res = self.client.get(path)
            self.assertEqual(res.status_code, 200)
