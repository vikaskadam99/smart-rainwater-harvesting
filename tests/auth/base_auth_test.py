"""
tests/auth/base_auth_test.py
----------------------------
Shared isolated SQLite test fixture for all 315 authentication audit scenarios.
Uses a temporary SQLite database so instance/rainwater.db is never modified.
"""

import os
import shutil
import tempfile
import unittest
from unittest.mock import patch
from app import app
from database.db import init_project_tables, get_db_connection
from auth.routes import _LOGIN_FAILURES, _RECOVERY_REQUESTS


class BaseAuthTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmpdir = tempfile.mkdtemp(prefix="rwh_auth_test_")
        cls._test_db = os.path.join(cls._tmpdir, "test_rainwater.db")
        app.config["TESTING"] = True
        app.config["TEST_DB_PATH"] = cls._test_db
        with app.app_context():
            init_project_tables()
        cls.client = app.test_client()

    @classmethod
    def tearDownClass(cls):
        app.config.pop("TEST_DB_PATH", None)
        shutil.rmtree(cls._tmpdir, ignore_errors=True)

    def setUp(self):
        _LOGIN_FAILURES.clear()
        _RECOVERY_REQUESTS.clear()
        with app.app_context():
            with get_db_connection() as conn:
                for tbl in ("email_logs", "email_otps", "system_parameter", "buildings", "projects", "user_profile", "users"):
                    conn.execute(f"DELETE FROM {tbl}")
        self.client = app.test_client()
        self.client.get("/login")

    def get_csrf(self) -> str:
        with self.client.session_transaction() as sess:
            return sess.get("_csrf_token") or ""

    def register_user(self, email, username, full_name="Vikas Kadam", password="Password123", confirm=None, terms="on", mock_send=(True, "ok")):
        captured = {}
        def fake_send(recipient, otp, purpose="registration"):
            captured["recipient"] = recipient
            captured["otp"] = otp
            captured["purpose"] = purpose
            return mock_send

        with patch("auth.routes.send_verification_email", side_effect=fake_send):
            res = self.client.post("/register", data={
                "csrf_token": self.get_csrf(),
                "full_name": full_name,
                "email": email,
                "username": username,
                "password": password,
                "confirm_password": confirm if confirm is not None else password,
                "terms": terms,
            }, follow_redirects=False)
        return res, captured.get("otp"), captured

    def create_verified_user(self, email="verified@klecet.edu", username="verified_user", password="Password123"):
        self.client.get("/register")
        res, otp, _ = self.register_user(email, username, password=password)
        self.assertEqual(res.status_code, 302)
        self.client.post("/verify-email", data={"csrf_token": self.get_csrf(), "otp": otp})
        return email, username, password

    def login_user(self, identifier, password, remember=False):
        self.client.get("/login")
        data = {
            "csrf_token": self.get_csrf(),
            "identifier": identifier,
            "password": password,
        }
        if remember:
            data["remember"] = "on"
        return self.client.post("/login", data=data, follow_redirects=False)
