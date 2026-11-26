"""
models.py
---------
SQLAlchemy models for persisting simulations, water balance projections,
and historical rainfall series.
"""

from datetime import datetime
import json
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


class HistoricalRainfall(db.Model):
    __tablename__ = "historical_rainfall"

    id = db.Column(db.Integer, primary_key=True)
    region = db.Column(db.String(100), nullable=False, index=True)
    state = db.Column(db.String(100), nullable=True)
    year = db.Column(db.Integer, nullable=False, index=True)
    month = db.Column(db.Integer, nullable=False)
    rainfall_mm = db.Column(db.Float, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "region": self.region,
            "state": self.state,
            "year": self.year,
            "month": self.month,
            "rainfall_mm": round(self.rainfall_mm, 1)
        }


class Simulation(db.Model):
    __tablename__ = "simulations"

    id = db.Column(db.Integer, primary_key=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    scenario_name = db.Column(db.String(150), nullable=True)
    location = db.Column(db.String(100), nullable=False)
    roof_area = db.Column(db.Float, nullable=False)          # m^2
    roof_material = db.Column(db.String(50), nullable=False)
    runoff_coefficient = db.Column(db.Float, nullable=False) # e.g. 0.85
    num_users = db.Column(db.Integer, nullable=False)
    daily_requirement = db.Column(db.Float, nullable=False)  # Litres / person / day
    tank_capacity = db.Column(db.Float, nullable=False)      # Litres

    # Aggregated KPI results
    annual_rainfall_forecast = db.Column(db.Float, nullable=False) # mm
    total_annual_harvest = db.Column(db.Float, nullable=False)     # Litres
    total_annual_demand = db.Column(db.Float, nullable=False)      # Litres
    net_balance = db.Column(db.Float, nullable=False)              # Litres
    total_overflow = db.Column(db.Float, nullable=False)           # Litres
    total_deficit = db.Column(db.Float, nullable=False)            # Litres
    water_security_pct = db.Column(db.Float, nullable=False)       # %
    optimal_tank_capacity = db.Column(db.Float, nullable=False)    # Litres
    tanker_cost_per_1000l = db.Column(db.Float, default=150.0, nullable=True) # INR / 1,000 L
    days_of_autonomy = db.Column(db.Float, default=0.0, nullable=True)         # Days
    peak_tank_storage = db.Column(db.Float, default=0.0, nullable=True)        # Litres
    estimated_annual_savings_inr = db.Column(db.Float, nullable=False) # INR

    # Detailed serialized JSON payloads
    monthly_results_json = db.Column(db.Text, nullable=False)
    recommendations_json = db.Column(db.Text, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "created_at": self.created_at.strftime("%Y-%m-%d %H:%M:%S"),
            "scenario_name": self.scenario_name or f"{self.location} ({int(self.roof_area)} m²)",
            "location": self.location,
            "roof_area": self.roof_area,
            "roof_material": self.roof_material,
            "runoff_coefficient": self.runoff_coefficient,
            "num_users": self.num_users,
            "daily_requirement": self.daily_requirement,
            "tank_capacity": self.tank_capacity,
            "annual_rainfall_forecast": round(self.annual_rainfall_forecast, 1),
            "total_annual_harvest": round(self.total_annual_harvest, 1),
            "total_annual_demand": round(self.total_annual_demand, 1),
            "net_balance": round(self.net_balance, 1),
            "total_overflow": round(self.total_overflow, 1),
            "total_deficit": round(self.total_deficit, 1),
            "water_security_pct": round(self.water_security_pct, 1),
            "optimal_tank_capacity": round(self.optimal_tank_capacity, 1),
            "tanker_cost_per_1000l": self.tanker_cost_per_1000l or 150.0,
            "days_of_autonomy": round(self.days_of_autonomy or 0.0, 1),
            "peak_tank_storage": round(self.peak_tank_storage or 0.0, 1),
            "estimated_annual_savings_inr": round(self.estimated_annual_savings_inr, 2),
            "monthly_results": json.loads(self.monthly_results_json),
            "recommendations": json.loads(self.recommendations_json)
        }
