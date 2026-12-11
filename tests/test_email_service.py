"""
tests/test_email_service.py
---------------------------
Comprehensive test suite for SMTP configuration validation, email delivery,
error classification, OTP email security, email_logs sanitization, and report emails.
Uses mocked smtplib so no real emails are sent during automated testing.
"""

import os
import sys
import smtplib
import unittest
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import app, init_db
from config import Config
from auth.email_service import send_email, send_verification_email, send_password_reset_confirmation_email
from database.db import get_db_connection


class TestEmailService(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.config["TESTING"] = True
        init_db()
        cls.client = app.test_client()

    def setUp(self):
        with get_db_connection() as conn:
            conn.execute("DELETE FROM email_logs")

    def test_01_smtp_config_validation_rules(self):
        orig_tls, orig_ssl, orig_port = Config.MAIL_USE_TLS, Config.MAIL_USE_SSL, Config.MAIL_PORT
        orig_user, orig_pass = Config.MAIL_USERNAME, Config.MAIL_PASSWORD
        try:
            Config.MAIL_USE_TLS = True
            Config.MAIL_USE_SSL = True
            ok, issues = Config.validate_mail_config()
            self.assertFalse(ok)
            self.assertTrue(any("simultaneously" in i for i in issues))

            Config.MAIL_USE_TLS = False
            Config.MAIL_USE_SSL = False
            Config.MAIL_PORT = 587
            ok, issues = Config.validate_mail_config()
            self.assertFalse(ok)
            self.assertTrue(any("587" in i for i in issues))

            Config.MAIL_PORT = 465
            Config.MAIL_USE_SSL = True
            Config.MAIL_USE_TLS = False
            Config.MAIL_USERNAME = "sender@gmail.com"
            Config.MAIL_PASSWORD = "app_password_1234"
            Config.MAIL_DEFAULT_SENDER = "sender@gmail.com"
            ok, issues = Config.validate_mail_config()
            self.assertTrue(ok)
        finally:
            Config.MAIL_USE_TLS, Config.MAIL_USE_SSL, Config.MAIL_PORT = orig_tls, orig_ssl, orig_port
            Config.MAIL_USERNAME, Config.MAIL_PASSWORD = orig_user, orig_pass

    def test_02_invalid_recipient_rejected(self):
        res = send_email("not-an-email", "Test", "Body", event_type="test_invalid")
        self.assertFalse(res["success"])
        self.assertEqual(res["error_code"], "INVALID_RECIPIENT")

    def test_03_email_suppressed_in_testing_mode(self):
        with app.app_context():
            res = send_email("student@stc.edu.in", "Test Subject", "Plain body", event_type="test_suppress")
            self.assertTrue(res["success"])
            self.assertIn("Suppressed", res["provider_response"])

    def test_04_mocked_smtp_success_and_logs_no_otp_or_password(self):
        mock_server = MagicMock()
        mock_server.sendmail.return_value = {}
        with app.app_context():
            app.config["TESTING"] = False
            app.config["MAIL_SUPPRESS_SEND"] = False
            app.config["MAIL_USERNAME"] = "sender@gmail.com"
            app.config["MAIL_PASSWORD"] = "super_secret_app_pw"
            app.config["MAIL_DEFAULT_SENDER"] = "sender@gmail.com"
            try:
                with patch("auth.email_service.smtplib.SMTP") as mock_smtp:
                    mock_smtp.return_value.__enter__.return_value = mock_server
                    ok, msg = send_verification_email("student@stc.edu.in", "654321", purpose="registration")
                    self.assertTrue(ok)
                    mock_server.starttls.assert_called_once()
                    mock_server.login.assert_called_once_with("sender@gmail.com", "super_secret_app_pw")
                    mock_server.sendmail.assert_called_once()
            finally:
                app.config["TESTING"] = True

        # Verify email_logs contains NO plaintext OTP and NO SMTP password
        with get_db_connection() as conn:
            log = conn.execute("SELECT * FROM email_logs ORDER BY id DESC LIMIT 1").fetchone()
            self.assertIsNotNone(log)
            self.assertEqual(log["success"], 1)
            self.assertEqual(log["event_type"], "registration_otp")
            row_str = str(dict(log))
            self.assertNotIn("654321", row_str)
            self.assertNotIn("super_secret_app_pw", row_str)

    def test_05_smtp_authentication_error_535_classified(self):
        with app.app_context():
            app.config["TESTING"] = False
            app.config["MAIL_SUPPRESS_SEND"] = False
            app.config["MAIL_USERNAME"] = "sender@gmail.com"
            app.config["MAIL_PASSWORD"] = "wrong_pw"
            app.config["MAIL_DEFAULT_SENDER"] = "sender@gmail.com"
            try:
                with patch("auth.email_service.smtplib.SMTP") as mock_smtp:
                    mock_smtp.return_value.__enter__.return_value.login.side_effect = smtplib.SMTPAuthenticationError(
                        535, b"5.7.8 Username and Password not accepted"
                    )
                    res = send_email("student@stc.edu.in", "Subject", "Body", event_type="test_535")
                    self.assertFalse(res["success"])
                    self.assertEqual(res["error_code"], "SMTP_535_AUTH_FAILED")
            finally:
                app.config["TESTING"] = True

    def test_06_password_reset_confirmation_email(self):
        with app.app_context():
            res = send_password_reset_confirmation_email("student@stc.edu.in", "Vikas Kadam")
            self.assertTrue(res["success"])


if __name__ == "__main__":
    unittest.main()
