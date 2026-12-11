"""
test_app.py
-----------
Comprehensive automated test suite for the Smart Rainwater Harvesting application.
Tests all endpoints, ML pipeline, water balance calculations, and database operations.
"""

import unittest
import json
from app import app, init_db, db
from models import Simulation, HistoricalRainfall


class TestRainwaterApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.config["TESTING"] = True
        app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
        cls.client = app.test_client()
        with app.app_context():
            db.create_all()
            init_db()

    def test_01_index_page(self):
        """Verify unauthenticated access redirects to login, and login page renders."""
        res = self.client.get("/", follow_redirects=False)
        self.assertEqual(res.status_code, 302)
        self.assertIn("/login", res.location)

        res_login = self.client.get("/login")
        self.assertEqual(res_login.status_code, 200)
        self.assertIn(b"Sign In", res_login.data)

    def test_02_locations_api(self):
        """Verify the locations API returns preloaded Indian regions."""
        res = self.client.get("/api/locations")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data["status"], "success")
        regions = [l["region"] for l in data["locations"]]
        self.assertIn("Belagavi / Chikodi", regions)
        self.assertIn("Bengaluru", regions)
        self.assertIn("Pune", regions)
        self.assertIn("Chennai", regions)
        self.assertIn("Concrete / RCC Slab", data["runoff_coefficients"])
        # Verify Pandas & NumPy historical statistics
        first_loc = data["locations"][0]
        self.assertIn("historical_stats", first_loc)
        self.assertIn("mean_annual_rainfall_mm", first_loc["historical_stats"])
        self.assertIn("peak_monsoon_month", first_loc["historical_stats"])
        self.assertGreater(first_loc["historical_stats"]["mean_annual_rainfall_mm"], 100.0)

    def test_03_presets_api(self):
        """Verify quick presets are available."""
        res = self.client.get("/api/presets")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data["status"], "success")
        self.assertGreaterEqual(len(data["presets"]), 4)
        preset_names = [p["name"] for p in data["presets"]]
        self.assertIn("Typical Household", preset_names)

    def test_04_simulate_api_valid(self):
        """Verify full ML forecasting + water balance simulation pipeline."""
        payload = {
            "location": "Belagavi / Chikodi",
            "roof_area": 150.0,
            "roof_material": "Concrete / RCC Slab",
            "runoff_coefficient": 0.85,
            "num_users": 4,
            "daily_requirement": 135.0,
            "tank_capacity": 8000.0,
            "tanker_cost_per_1000l": 150.0,
            "scenario_name": "Test Simulation Case"
        }
        res = self.client.post(
            "/api/simulate",
            data=json.dumps(payload),
            content_type="application/json"
        )
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data["status"], "success")
        self.assertIn("simulation_id", data)

        kpi = data["kpi_summary"]
        self.assertGreater(kpi["annual_rainfall_forecast_mm"], 500.0)
        self.assertGreater(kpi["total_annual_harvest_L"], 50000.0)
        self.assertGreater(kpi["total_annual_demand_L"], 100000.0)
        self.assertGreater(kpi["optimal_tank_capacity_L"], 1000.0)
        self.assertGreater(kpi["estimated_annual_savings_inr"], 0.0)

        # Feature 1 & 2 validation: Days of Autonomy & Tanker Savings
        self.assertIn("days_of_autonomy", kpi)
        self.assertGreater(kpi["days_of_autonomy"], 0.0)
        self.assertIn("peak_tank_storage_L", kpi)
        self.assertIn("usable_harvest_L", kpi)
        self.assertEqual(kpi["tanker_cost_per_1000l"], 150.0)
        expected_savings = round(kpi["usable_harvest_L"] * (150.0 / 1000.0), 2)
        self.assertAlmostEqual(kpi["estimated_annual_savings_inr"], expected_savings, places=1)

        # Monthly results check
        monthly = data["monthly_results"]
        self.assertEqual(len(monthly), 12)
        self.assertEqual(monthly[0]["month_name"], "January")

        # Recommendations check
        recs = data["recommendations"]
        self.assertGreater(len(recs), 0)
        categories = [r["category"] for r in recs]
        self.assertIn("Storage Tank Sizing", categories)
        self.assertIn("Filtration & Quality", categories)

        # ML metadata check
        ml_meta = data["ml_metadata"]
        self.assertIn("metrics", ml_meta)
        self.assertIn("feature_importances", ml_meta)
        self.assertIn("r2_score", ml_meta["metrics"])

        # Historical rainfall stats check (Pandas & NumPy)
        self.assertIn("historical_stats", data)
        hist_stats = data["historical_stats"]
        self.assertIn("mean_annual_rainfall_mm", hist_stats)
        self.assertIn("std_annual_rainfall_mm", hist_stats)
        self.assertIn("peak_monsoon_month", hist_stats)
        self.assertGreater(hist_stats["mean_annual_rainfall_mm"], 500.0)

    def test_05_simulate_validation_error(self):
        """Verify input validation catches illegal values."""
        bad_payload = {
            "location": "Belagavi / Chikodi",
            "roof_area": -10.0, # Illegal negative area
            "num_users": 0
        }
        res = self.client.post(
            "/api/simulate",
            data=json.dumps(bad_payload),
            content_type="application/json"
        )
        self.assertEqual(res.status_code, 400)
        data = res.get_json()
        self.assertEqual(data["status"], "error")

    def test_06_history_and_export_csv(self):
        """Verify history querying, single simulation detail, CSV export, and deletion."""
        # 1. Fetch history
        res = self.client.get("/api/history")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data["status"], "success")
        self.assertGreaterEqual(len(data["simulations"]), 1)
        sim_id = data["simulations"][0]["id"]

        # 2. Get single simulation detail
        res_single = self.client.get(f"/api/history/{sim_id}")
        self.assertEqual(res_single.status_code, 200)
        self.assertEqual(res_single.get_json()["simulation"]["id"], sim_id)

        # 3. Export CSV
        res_csv = self.client.get(f"/api/export/{sim_id}/csv")
        self.assertEqual(res_csv.status_code, 200)
        self.assertEqual(res_csv.mimetype, "text/csv")
        self.assertIn(b"SMART RAINWATER HARVESTING", res_csv.data)
        self.assertIn(b"Forecasted Rainfall (mm)", res_csv.data)
        self.assertIn(b"Days of Autonomy", res_csv.data)
        self.assertIn(b"Commercial Water Tanker Cost", res_csv.data)

        # 4. Delete simulation
        res_del = self.client.delete(f"/api/history/{sim_id}")
        self.assertEqual(res_del.status_code, 200)
        self.assertEqual(res_del.get_json()["status"], "success")


if __name__ == "__main__":
    unittest.main()
