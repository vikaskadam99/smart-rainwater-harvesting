"""
app.py
------
Main Flask Application for "Smart Rainwater Harvesting and Water Demand
Management System Using Data Analytics and Predictive Modelling".
"""

import os
import io
import csv
import json
from datetime import datetime
from flask import Flask, render_template, request, jsonify, Response, send_file
from models import db, Simulation, HistoricalRainfall
from ml_model import get_available_locations, train_and_forecast_rainfall, load_dataset
from simulation_engine import (
    RUNOFF_COEFFICIENTS,
    run_simulation,
    AVERAGE_WATER_COST_PER_LITRE_INR
)

app = Flask(__name__)

# Configure SQLite Database
db_dir = os.path.join(os.path.dirname(__file__), "instance")
os.makedirs(db_dir, exist_ok=True)
db_path = os.path.join(db_dir, "rainwater.db")
app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{db_path}"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db.init_app(app)

# Predefined quick-fill system presets
PRESETS = [
    {
        "id": "household",
        "name": "Typical Household",
        "badge": "Residential",
        "icon": "fas fa-home",
        "description": "Standard 4-member nuclear family dwelling with terrace catchment.",
        "location": "Belagavi / Chikodi",
        "roof_area": 120.0,
        "roof_material": "Concrete / RCC Slab",
        "runoff_coefficient": 0.85,
        "num_users": 4,
        "daily_requirement": 135.0,
        "tank_capacity": 5000.0,
        "tanker_cost_per_1000l": 150.0
    },
    {
        "id": "apartment",
        "name": "Apartment Complex",
        "badge": "Multi-Family",
        "icon": "fas fa-building",
        "description": "Mid-rise apartment society with 10 flats (40 residents total).",
        "location": "Bengaluru",
        "roof_area": 600.0,
        "roof_material": "Concrete / RCC Slab",
        "runoff_coefficient": 0.85,
        "num_users": 40,
        "daily_requirement": 135.0,
        "tank_capacity": 25000.0,
        "tanker_cost_per_1000l": 150.0
    },
    {
        "id": "hostel",
        "name": "College Campus Hostel",
        "badge": "Institutional",
        "icon": "fas fa-university",
        "description": "Engineering student hostel block with metal sheet canopy.",
        "location": "Belagavi / Chikodi",
        "roof_area": 1200.0,
        "roof_material": "Galvanized Metal Sheet",
        "runoff_coefficient": 0.90,
        "num_users": 120,
        "daily_requirement": 100.0,
        "tank_capacity": 50000.0,
        "tanker_cost_per_1000l": 150.0
    },
    {
        "id": "school",
        "name": "Rural / Primary School",
        "badge": "Community",
        "icon": "fas fa-school",
        "description": "Village school with tiled roof serving students & Mid-day meal needs.",
        "location": "Chennai",
        "roof_area": 350.0,
        "roof_material": "Clay / Concrete Tiles",
        "runoff_coefficient": 0.75,
        "num_users": 85,
        "daily_requirement": 30.0,
        "tank_capacity": 10000.0,
        "tanker_cost_per_1000l": 150.0
    },
    {
        "id": "commercial",
        "name": "Commercial Tech Park",
        "badge": "Commercial",
        "icon": "fas fa-briefcase",
        "description": "Office facility with low per-capita daytime domestic water footprint.",
        "location": "Pune",
        "roof_area": 2200.0,
        "roof_material": "Concrete / RCC Slab",
        "runoff_coefficient": 0.85,
        "num_users": 200,
        "daily_requirement": 45.0,
        "tank_capacity": 60000.0,
        "tanker_cost_per_1000l": 150.0
    }
]


def init_db():
    """Initializes tables and populates historical rainfall records if empty."""
    with app.app_context():
        db.create_all()

        # Seamless SQLite column migrations for new analytical features
        try:
            with db.engine.connect() as conn:
                for col_name, col_type in [
                    ("tanker_cost_per_1000l", "FLOAT DEFAULT 150.0"),
                    ("days_of_autonomy", "FLOAT DEFAULT 0.0"),
                    ("peak_tank_storage", "FLOAT DEFAULT 0.0")
                ]:
                    try:
                        conn.execute(db.text(f"ALTER TABLE simulations ADD COLUMN {col_name} {col_type};"))
                        conn.commit()
                    except Exception:
                        pass
        except Exception:
            pass
        # Seed historical records from CSV if table is empty
        if HistoricalRainfall.query.count() == 0:
            df = load_dataset()
            records = []
            for _, row in df.iterrows():
                rec = HistoricalRainfall(
                    region=row["region"],
                    state=row.get("state", "India"),
                    year=int(row["year"]),
                    month=int(row["month"]),
                    rainfall_mm=float(row["rainfall_mm"])
                )
                records.append(rec)
            db.session.bulk_save_objects(records)
            db.session.commit()
            print(f"Pre-populated database with {len(records)} historical rainfall entries.")


@app.route("/")
def index():
    """Render the dashboard UI."""
    return render_template("index.html")


@app.route("/api/locations", methods=["GET"])
def api_locations():
    """Return list of supported locations with summary statistics."""
    try:
        locs = get_available_locations()
        return jsonify({
            "status": "success",
            "locations": locs,
            "runoff_coefficients": RUNOFF_COEFFICIENTS
        })
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route("/api/presets", methods=["GET"])
def api_presets():
    """Return available quick-fill presets."""
    return jsonify({
        "status": "success",
        "presets": PRESETS
    })


@app.route("/api/simulate", methods=["POST"])
def api_simulate():
    """
    Main computational endpoint:
    1. Validates user parameters
    2. Runs ML RandomForest forecasting for next 12 months
    3. Simulates month-by-month tank balance, overflow & deficit
    4. Computes optimal sizing and actionable advice
    5. Persists simulation in SQLite
    """
    try:
        data = request.get_json() or {}

        # Parse inputs
        location = str(data.get("location", "Belagavi / Chikodi")).strip()
        roof_area = float(data.get("roof_area", 120.0))
        roof_material = str(data.get("roof_material", "Concrete / RCC Slab")).strip()
        runoff_coeff = float(data.get("runoff_coefficient", RUNOFF_COEFFICIENTS.get(roof_material, 0.85)))
        num_users = int(data.get("num_users", 4))
        daily_req = float(data.get("daily_requirement", 135.0))
        tank_capacity = float(data.get("tank_capacity", 5000.0))
        tanker_cost_per_1000l = float(data.get("tanker_cost_per_1000l", 150.0))
        scenario_name = str(data.get("scenario_name", "")).strip()

        # Validation
        if roof_area <= 0:
            return jsonify({"status": "error", "message": "Rooftop area must be greater than 0 m²."}), 400
        if num_users <= 0:
            return jsonify({"status": "error", "message": "Number of users must be at least 1."}), 400
        if daily_req <= 0:
            return jsonify({"status": "error", "message": "Daily water requirement must be greater than 0 Litres."}), 400
        if tank_capacity < 0:
            return jsonify({"status": "error", "message": "Storage tank capacity cannot be negative."}), 400
        if tanker_cost_per_1000l <= 0:
            return jsonify({"status": "error", "message": "Tanker cost must be greater than 0."}), 400
        if not (0.1 <= runoff_coeff <= 1.0):
            return jsonify({"status": "error", "message": "Runoff coefficient must be between 0.1 and 1.0."}), 400

        # Step 1: Execute Machine Learning Forecasting
        ml_result = train_and_forecast_rainfall(region=location, forecast_horizon=12)
        forecast_rainfall_mm = [f["predicted_rainfall_mm"] for f in ml_result["forecast_12_months"]]

        # Step 2: Hydrological Water Balance Simulation
        sim_result = run_simulation(
            monthly_rainfall=forecast_rainfall_mm,
            roof_area=roof_area,
            roof_material=roof_material,
            runoff_coefficient=runoff_coeff,
            num_users=num_users,
            daily_requirement=daily_req,
            tank_capacity=tank_capacity,
            initial_storage=0.0,
            tanker_cost_per_1000l=tanker_cost_per_1000l
        )

        # Merge forecasted dates into monthly rows
        for i, row in enumerate(sim_result["monthly_results"]):
            f_meta = ml_result["forecast_12_months"][i]
            row["year"] = f_meta["year"]
            row["month_short"] = f_meta["month_short"]
            row["label"] = f"{f_meta['month_short']} {f_meta['year']}"

        # Step 3: Persist to Database
        if not scenario_name:
            scenario_name = f"{location} - {int(roof_area)}m² ({roof_material.split('/')[0].strip()})"

        sim_record = Simulation(
            scenario_name=scenario_name,
            location=location,
            roof_area=roof_area,
            roof_material=roof_material,
            runoff_coefficient=runoff_coeff,
            num_users=num_users,
            daily_requirement=daily_req,
            tank_capacity=tank_capacity,
            tanker_cost_per_1000l=tanker_cost_per_1000l,
            days_of_autonomy=sim_result["days_of_autonomy"],
            peak_tank_storage=sim_result["peak_tank_storage_L"],
            annual_rainfall_forecast=sim_result["annual_rainfall_forecast"],
            total_annual_harvest=sim_result["total_annual_harvest"],
            total_annual_demand=sim_result["total_annual_demand"],
            net_balance=sim_result["net_balance"],
            total_overflow=sim_result["total_overflow"],
            total_deficit=sim_result["total_deficit"],
            water_security_pct=sim_result["water_security_pct"],
            optimal_tank_capacity=sim_result["optimal_tank_capacity"],
            estimated_annual_savings_inr=sim_result["estimated_annual_savings_inr"],
            monthly_results_json=json.dumps(sim_result["monthly_results"]),
            recommendations_json=json.dumps(sim_result["recommendations"])
        )
        db.session.add(sim_record)
        db.session.commit()

        response_payload = {
            "status": "success",
            "simulation_id": sim_record.id,
            "created_at": sim_record.created_at.strftime("%Y-%m-%d %H:%M:%S"),
            "scenario_name": scenario_name,
            "inputs": {
                "location": location,
                "roof_area": roof_area,
                "roof_material": roof_material,
                "runoff_coefficient": runoff_coeff,
                "num_users": num_users,
                "daily_requirement": daily_req,
                "tank_capacity": tank_capacity,
                "tanker_cost_per_1000l": tanker_cost_per_1000l
            },
            "kpi_summary": {
                "annual_rainfall_forecast_mm": sim_result["annual_rainfall_forecast"],
                "total_annual_harvest_L": sim_result["total_annual_harvest"],
                "total_annual_demand_L": sim_result["total_annual_demand"],
                "net_balance_L": sim_result["net_balance"],
                "total_overflow_L": sim_result["total_overflow"],
                "total_deficit_L": sim_result["total_deficit"],
                "water_security_pct": sim_result["water_security_pct"],
                "optimal_tank_capacity_L": sim_result["optimal_tank_capacity"],
                "days_of_autonomy": sim_result["days_of_autonomy"],
                "peak_tank_storage_L": sim_result["peak_tank_storage_L"],
                "daily_total_demand_L": sim_result["daily_total_demand_L"],
                "usable_harvest_L": sim_result["usable_harvest_L"],
                "tanker_cost_per_1000l": sim_result["tanker_cost_per_1000l"],
                "estimated_annual_savings_inr": sim_result["estimated_annual_savings_inr"]
            },
            "historical_stats": ml_result.get("historical_stats", {}),
            "ml_metadata": {
                "metrics": ml_result["metrics"],
                "feature_importances": ml_result["feature_importances"],
                "historical_recent": ml_result["historical_recent"],
                "historical_stats": ml_result.get("historical_stats", {})
            },
            "monthly_results": sim_result["monthly_results"],
            "recommendations": sim_result["recommendations"]
        }
        return jsonify(response_payload)

    except Exception as e:
        db.session.rollback()
        import traceback
        traceback.print_exc()
        return jsonify({"status": "error", "message": f"Simulation failed: {str(e)}"}), 500


@app.route("/api/history", methods=["GET"])
def api_history():
    """Retrieve list of saved user simulations ordered by newest first."""
    try:
        simulations = Simulation.query.order_by(Simulation.created_at.desc()).limit(25).all()
        return jsonify({
            "status": "success",
            "count": len(simulations),
            "simulations": [s.to_dict() for s in simulations]
        })
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route("/api/history/<int:sim_id>", methods=["GET"])
def api_get_simulation(sim_id):
    """Retrieve full detail for a single simulation record."""
    sim = db.session.get(Simulation, sim_id)
    if not sim:
        return jsonify({"status": "error", "message": f"Scenario #{sim_id} not found."}), 404
    return jsonify({
        "status": "success",
        "simulation": sim.to_dict()
    })


@app.route("/api/history/<int:sim_id>", methods=["DELETE"])
def api_delete_simulation(sim_id):
    """Delete a simulation record."""
    try:
        sim = db.session.get(Simulation, sim_id)
        if not sim:
            return jsonify({"status": "error", "message": f"Scenario #{sim_id} not found."}), 404
        db.session.delete(sim)
        db.session.commit()
        return jsonify({"status": "success", "message": f"Scenario #{sim_id} deleted successfully."})
    except Exception as e:
        db.session.rollback()
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route("/api/export/<int:sim_id>/csv", methods=["GET"])
def api_export_csv(sim_id):
    """Export a simulation's 12-month water balance dataset as a formatted CSV."""
    sim = db.session.get(Simulation, sim_id)
    if not sim:
        return jsonify({"status": "error", "message": f"Scenario #{sim_id} not found."}), 404
    monthly_data = json.loads(sim.monthly_results_json)

    output = io.StringIO()
    writer = csv.writer(output)

    # Header section
    writer.writerow(["# SMART RAINWATER HARVESTING & WATER DEMAND MANAGEMENT SYSTEM"])
    writer.writerow(["# Simulation Scenario ID", sim.id])
    writer.writerow(["# Scenario Name", sim.scenario_name])
    writer.writerow(["# Date Generated", sim.created_at.strftime("%Y-%m-%d %H:%M:%S")])
    writer.writerow(["# Location", sim.location])
    writer.writerow(["# Rooftop Area (m2)", sim.roof_area])
    writer.writerow(["# Roof Material", sim.roof_material])
    writer.writerow(["# Runoff Coefficient", sim.runoff_coefficient])
    writer.writerow(["# Number of Users", sim.num_users])
    writer.writerow(["# Daily Demand per Person (L/day)", sim.daily_requirement])
    writer.writerow(["# Storage Tank Capacity (L)", sim.tank_capacity])
    writer.writerow(["# Optimal Recommended Tank Capacity (L)", sim.optimal_tank_capacity])
    writer.writerow(["# Commercial Water Tanker Cost (INR / 1000L)", sim.tanker_cost_per_1000l or 150.0])
    writer.writerow(["# Days of Autonomy (Peak Storage / Daily Demand)", f"{sim.days_of_autonomy or 0.0} Days"])
    writer.writerow(["# Peak Tank Storage Reached (L)", sim.peak_tank_storage or 0.0])
    writer.writerow(["# Total Annual Harvest (L)", sim.total_annual_harvest])
    writer.writerow(["# Total Annual Demand (L)", sim.total_annual_demand])
    writer.writerow(["# Water Demand Met / Security (%)", sim.water_security_pct])
    writer.writerow(["# Total Overflow (L)", sim.total_overflow])
    writer.writerow(["# Total Deficit (L)", sim.total_deficit])
    writer.writerow(["# Estimated Annual Cost Savings (INR)", sim.estimated_annual_savings_inr])
    writer.writerow([])

    # Table columns
    writer.writerow([
        "Month Index",
        "Month Name",
        "Days",
        "Forecasted Rainfall (mm)",
        "Harvested Water (L)",
        "Water Demand (L)",
        "Initial Storage (L)",
        "Water Supplied from RWH (L)",
        "Deficit / Shortfall (L)",
        "Overflow Spill (L)",
        "Final Storage (L)"
    ])

    for row in monthly_data:
        writer.writerow([
            row.get("month_index"),
            row.get("month_name"),
            row.get("days"),
            row.get("rainfall_mm"),
            row.get("harvest_L"),
            row.get("demand_L"),
            row.get("initial_storage_L"),
            row.get("supplied_L"),
            row.get("deficit_L"),
            row.get("overflow_L"),
            row.get("final_storage_L")
        ])

    output.seek(0)
    filename = f"RWH_Simulation_{sim.location.replace(' ', '_')}_{sim.id}.csv"
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment;filename={filename}"}
    )


if __name__ == "__main__":
    init_db()
    port = int(os.environ.get("PORT", 5001))
    print(f"Starting AquaHarvest AI on http://127.0.0.1:{port}")
    app.run(host="127.0.0.1", port=port, debug=False)
