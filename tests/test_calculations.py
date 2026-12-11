"""
tests/test_calculations.py
--------------------------
Comprehensive unit and integration tests for:
  - Harvesting formula (Gross & Net after collection losses)
  - Water demand formula (Daily, Monthly, Annual)
  - Runoff coefficient selection (Concrete 0.80, Tile 0.75, Metal 0.90, Other 0.70)
  - Daily tank storage balance (capacity constraints, overflow, unmet demand)
  - CSV validation (daily & monthly, missing values) & insufficient data baseline fallback
  - SQLite project creation & Flask multi-page routes
"""

import io
import os
import sys
import unittest
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modules.harvesting import get_runoff_coefficient, calculate_harvesting_potential
from modules.demand import calculate_water_demand
from modules.tank_simulation import simulate_daily_tank_balance
from modules.rainfall_model import validate_and_preprocess_csv, run_rainfall_forecast
from app import app, init_db


class TestEngineeringCalculations(unittest.TestCase):
    def test_runoff_coefficients(self):
        self.assertEqual(get_runoff_coefficient("Concrete roof"), 0.80)
        self.assertEqual(get_runoff_coefficient("Tile roof"), 0.75)
        self.assertEqual(get_runoff_coefficient("Metal roof"), 0.90)
        self.assertEqual(get_runoff_coefficient("Other roof"), 0.70)

    def test_harvesting_formula(self):
        # 100 mm * 200 m^2 * 0.80 = 16,000 L gross; with 10% loss = 14,400 L net
        res = calculate_harvesting_potential([100.0] + [0.0] * 11, roof_area_m2=200.0, roof_material="Concrete roof", loss_percentage=10.0)
        self.assertEqual(res["gross_annual_litres"], 16000.0)
        self.assertEqual(res["net_annual_litres"], 14400.0)

    def test_demand_formula(self):
        res = calculate_water_demand(occupants=4, daily_per_capita_litres=135.0)
        self.assertEqual(res["daily_demand_litres"], 540.0)
        self.assertEqual(res["annual_demand_litres"], 540.0 * 365)

    def test_tank_capacity_overflow_and_unmet_demand(self):
        # Day 1: 0 + 1500 = 1500 -> cap 1000 -> overflow 500 -> used 400 -> end 600
        # Day 2: 600 + 0 = 600 -> used 400 -> end 200
        # Day 3: 200 + 0 = 200 -> used 200 -> end 0 -> unmet 200
        sim = simulate_daily_tank_balance(
            daily_inflows_litres=[1500.0, 0.0, 0.0],
            daily_demand_litres=400.0,
            tank_capacity_litres=1000.0,
            initial_storage_litres=0.0,
        )
        d1, d2, d3 = sim["daily_records"]
        self.assertEqual(d1["actual_storage_litres"], 1000.0)
        self.assertEqual(d1["overflow_litres"], 500.0)
        self.assertEqual(d1["ending_storage_litres"], 600.0)
        self.assertEqual(d2["ending_storage_litres"], 200.0)
        self.assertEqual(d3["ending_storage_litres"], 0.0)
        self.assertEqual(d3["unmet_demand_litres"], 200.0)
        # Ensure storage never goes negative or above capacity
        for r in sim["daily_records"]:
            self.assertGreaterEqual(r["ending_storage_litres"], 0.0)
            self.assertLessEqual(r["actual_storage_litres"], 1000.0)

    def test_csv_validation_daily_and_missing_values(self):
        df = pd.DataFrame({
            "date": ["2024-01-01", "2024-01-02", "2024-02-01"],
            "rainfall_mm": [10.0, None, 25.0],
        })
        monthly_df, granularity, notes = validate_and_preprocess_csv(df)
        self.assertEqual(granularity, "daily")
        self.assertEqual(len(monthly_df), 2)
        self.assertTrue(any("missing" in n.lower() for n in notes))

    def test_insufficient_data_baseline_fallback(self):
        small_df = pd.DataFrame({
            "year": [2024, 2024, 2024],
            "month": [1, 2, 3],
            "rainfall_mm": [5.0, 10.0, 15.0],
        })
        res = run_rainfall_forecast(small_df, project_id=999)
        self.assertTrue(res["is_baseline_fallback"])
        self.assertIsNotNone(res["warning_message"])
        self.assertEqual(len(res["forecast_series"]), 12)


class TestProjectRoutes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.config["TESTING"] = True
        init_db()
        cls.client = app.test_client()

    def test_project_workflow_routes(self):
        from unittest.mock import patch
        from database.db import get_db_connection
        with get_db_connection() as conn:
            conn.execute("DELETE FROM users WHERE email = 'projtest@testklecet.edu'")

        self.client.get("/login")
        with self.client.session_transaction() as sess:
            csrf = sess.get("_csrf_token")

        captured = {}
        with patch("auth.routes.send_verification_email", side_effect=lambda r, otp, purpose="registration": (captured.update({"otp": otp}) or (True, "ok"))):
            self.client.post("/register", data={
                "csrf_token": csrf, "full_name": "Proj Tester", "email": "projtest@testklecet.edu",
                "username": "proj_tester", "password": "Password123", "confirm_password": "Password123", "terms": "on"
            })
        self.client.post("/verify-email", data={"csrf_token": csrf, "otp": captured["otp"]})
        self.client.post("/login", data={"csrf_token": csrf, "identifier": "proj_tester", "password": "Password123"})

        self.client.get("/new-project")
        with self.client.session_transaction() as sess:
            csrf = sess.get("_csrf_token")

        # Create project via POST /new-project
        res = self.client.post("/new-project", data={
            "csrf_token": csrf,
            "project_name": "KLECET Test Hostel",
            "location": "Chikodi, Karnataka",
            "roof_area": "300",
            "roof_material": "Concrete roof",
            "loss_percentage": "10",
            "occupants": "15",
            "daily_consumption": "135",
            "tank_capacity": "20000",
            "initial_tank_level": "1000",
            "dataset_name": "Belagavi / Chikodi",
        }, follow_redirects=True)
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"KLECET Test Hostel", res.data)

        # Verify /projects lists it
        res_list = self.client.get("/projects")
        self.assertEqual(res_list.status_code, 200)
        self.assertIn(b"KLECET Test Hostel", res_list.data)

        # Verify /upload-rainfall page loads
        res_up = self.client.get("/upload-rainfall")
        self.assertEqual(res_up.status_code, 200)
        self.assertIn(b"Upload Historical Rainfall CSV", res_up.data)


if __name__ == "__main__":
    unittest.main()
