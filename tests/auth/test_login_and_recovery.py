"""
tests/auth/test_login_and_recovery.py
-------------------------------------
Covers Categories F (Sign-In & Account Access)
and G (Forgot Password & Password Recovery).
"""

from unittest.mock import patch
from app import app
from database.db import get_db_connection
from tests.auth.base_auth_test import BaseAuthTestCase


class TestLoginAndRecovery(BaseAuthTestCase):
    def test_cat_f_login_scenarios_and_rate_limit(self):
        self.create_verified_user("login1@klecet.edu", "login_u1", "Password123")

        # Unknown email / wrong password -> generic message, 401
        res_unk = self.login_user("nobody@klecet.edu", "Password123")
        self.assertEqual(res_unk.status_code, 401)
        self.assertIn(b"Invalid credentials", res_unk.data)

        # Login rate limit after 5 failures -> 429
        for _ in range(5):
            self.login_user("login1@klecet.edu", "WrongPass1")
        res_429 = self.login_user("login1@klecet.edu", "Password123")
        self.assertEqual(res_429.status_code, 429)

        # Inactive user blocked
        with app.app_context():
            with get_db_connection() as conn:
                conn.execute("UPDATE users SET is_active = 0 WHERE email = 'login1@klecet.edu'")
        from auth.routes import _LOGIN_FAILURES
        _LOGIN_FAILURES.clear()
        res_inact = self.login_user("login1@klecet.edu", "Password123")
        self.assertEqual(res_inact.status_code, 403)

    def test_cat_f_sequential_login_data_entry_results_flow(self):
        self.create_verified_user("flow@klecet.edu", "flow_u", "Password123")
        res_login = self.login_user("flow_u", "Password123")
        self.assertEqual(res_login.status_code, 302)
        self.assertIn("/data-entry", res_login.location)

        # Direct /results without submitting data redirects to /data-entry
        res_guard = self.client.get("/results", follow_redirects=False)
        self.assertEqual(res_guard.status_code, 302)
        self.assertIn("/data-entry", res_guard.location)

        # /data-entry renders form without charts
        res_form = self.client.get("/data-entry")
        self.assertEqual(res_form.status_code, 200)
        self.assertIn(b"Calculate / View Results", res_form.data)
        self.assertNotIn(b"chartSupplyDemandCanvas", res_form.data)

        # Submit data entry -> redirects to /results
        res_post = self.client.post("/data-entry", data={
            "csrf_token": self.get_csrf(),
            "location": "Belagavi / Chikodi",
            "roof_area": "150",
            "roof_material": "Concrete / RCC Slab",
            "num_users": "4",
            "daily_requirement": "135",
            "tank_capacity": "10000",
            "tanker_cost_per_1000l": "150",
            "scenario_name": "Sequential Flow Test",
        }, follow_redirects=False)
        self.assertEqual(res_post.status_code, 302)
        self.assertIn("/results", res_post.location)

        # Refreshing /results works & includes Back to Data Entry button
        res_out = self.client.get("/results")
        self.assertEqual(res_out.status_code, 200)
        self.assertIn(b"Sequential Flow Test", res_out.data)
        self.assertIn(b"Back to Data Entry / Edit Inputs", res_out.data)
        self.assertIn(b"chartSupplyDemandCanvas", res_out.data)

    def test_cat_g_forgot_password_and_data_preservation(self):
        email, username, old_pw = self.create_verified_user("rec@klecet.edu", "rec_u", "OldPass123")
        self.login_user(username, old_pw)

        # Create a building to ensure password reset preserves buildings
        self.client.get("/buildings/new")
        self.client.post("/buildings/new", data={
            "csrf_token": self.get_csrf(),
            "building_name": "Preserved Hostel",
            "roof_area": "200", "area_unit": "sqm", "roof_material": "RCC / Concrete",
            "occupants": "10", "daily_per_capita_litres": "135", "demand_mode": "simple",
            "tank_capacity": "10000", "tank_unit": "litres", "num_tanks": "1",
            "initial_storage_litres": "0", "filter_efficiency": "90",
            "first_flush_loss": "10", "additional_loss": "0", "dataset_name": "Belagavi / Chikodi",
        })
        self.client.post("/logout", data={"csrf_token": self.get_csrf()})

        # Unknown email recovery returns generic info message without error
        self.client.get("/forgot-password")
        res_unk = self.client.post("/forgot-password", data={"csrf_token": self.get_csrf(), "email": "unknown@klecet.edu"}, follow_redirects=True)
        self.assertIn(b"If this email is registered", res_unk.data)

        # Valid recovery
        captured = {}
        with patch("auth.routes.send_verification_email", side_effect=lambda r, o, purpose="password_reset": (captured.update({"otp": o}) or (True, "ok"))):
            self.client.post("/forgot-password", data={"csrf_token": self.get_csrf(), "email": email})
        reset_otp = captured["otp"]

        self.client.post("/verify-reset-otp", data={"csrf_token": self.get_csrf(), "otp": reset_otp})
        with patch("auth.routes.send_password_reset_confirmation_email", return_value={"success": True}):
            res_reset = self.client.post("/reset-password", data={
                "csrf_token": self.get_csrf(),
                "password": "NewPassword88",
                "confirm_password": "NewPassword88",
            }, follow_redirects=False)
        self.assertIn("/login", res_reset.location)

        # Old password rejected, new password accepted, building preserved
        self.assertEqual(self.login_user(email, old_pw).status_code, 401)
        self.assertEqual(self.login_user(email, "NewPassword88").status_code, 302)
        res_b = self.client.get("/buildings")
        self.assertIn(b"Preserved Hostel", res_b.data)
