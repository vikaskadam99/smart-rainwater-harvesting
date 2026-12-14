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
import math
from datetime import datetime
from flask import Flask, render_template, request, jsonify, Response, send_file, redirect, url_for, session, flash
from config import Config
from models import db, Simulation, HistoricalRainfall
from database.db import init_project_tables
from auth.decorators import login_required, generate_csrf_token, get_current_user, validate_csrf_token
from auth.routes import auth_bp
from routes.projects import projects_bp
from routes.profile_buildings import buildings_bp
from ml_model import get_available_locations, train_and_forecast_rainfall, load_dataset
from simulation_engine import (
    RUNOFF_COEFFICIENTS,
    run_simulation,
    AVERAGE_WATER_COST_PER_LITRE_INR
)

app = Flask(__name__)
app.config.from_object(Config)

db.init_app(app)
app.register_blueprint(auth_bp)
app.register_blueprint(projects_bp)
app.register_blueprint(buildings_bp)


@app.before_request
def _ensure_db_initialized():
    if not app.config.get("_DB_READY") and not app.config.get("TESTING"):
        init_db()
        app.config["_DB_READY"] = True


@app.context_processor
def inject_auth_context():
    return {
        "csrf_token": generate_csrf_token,
        "current_user": get_current_user(),
    }


@app.errorhandler(403)
def handle_forbidden(err):
    return render_template("403.html", message=getattr(err, "description", None)), 403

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
    },
    {
        "id": "institution",
        "name": "Small Institution",
        "badge": "Institutional",
        "icon": "fas fa-landmark",
        "description": "Community clinic, library, or small training institute with RCC terrace catchment.",
        "location": "Bengaluru",
        "roof_area": 600.0,
        "roof_material": "Concrete / RCC Slab",
        "runoff_coefficient": 0.85,
        "num_users": 65,
        "daily_requirement": 45.0,
        "tank_capacity": 20000.0,
        "tanker_cost_per_1000l": 150.0
    }
]


def init_db():
    """Initializes tables and populates historical rainfall records if empty."""
    with app.app_context():
        db.create_all()
        init_project_tables()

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
@login_required
def index():
    """Step 1/2 entry: direct authenticated users to the Data Entry page."""
    return redirect(url_for("data_entry"))


def _parse_finite_float(raw, field_name: str, default=None) -> float:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        if default is not None:
            return float(default)
        raise ValueError(f"{field_name} is required.")
    try:
        val = float(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{field_name} must be a valid number.")
    if not math.isfinite(val):
        raise ValueError(f"{field_name} must be a finite number.")
    return val


def _parse_finite_int(raw, field_name: str, default=None) -> int:
    val = _parse_finite_float(raw, field_name, default=default)
    return int(round(val))


@app.route("/input", methods=["GET", "POST"])
@app.route("/data-entry", methods=["GET", "POST"])
@login_required
def data_entry():
    """Step 2: Dedicated Data Entry page (no charts or results)."""
    locs = get_available_locations()
    if request.method == "POST":
        validate_csrf_token()
        location = str(request.form.get("region") or request.form.get("location") or "Belagavi / Chikodi").strip()
        roof_material = str(request.form.get("roof_material", "Concrete / RCC Slab")).strip()
        scenario_name = str(request.form.get("scenario_name", "")).strip()
        raw_custom_rain = request.form.get("custom_annual_rainfall", "").strip()

        try:
            roof_area = _parse_finite_float(request.form.get("roof_area"), "Rooftop Area", default=120.0)
            num_users = _parse_finite_int(request.form.get("num_users"), "Number of Users", default=4)
            daily_req = _parse_finite_float(request.form.get("daily_requirement"), "Daily Water Requirement", default=135.0)
            tank_capacity = _parse_finite_float(request.form.get("tank_capacity"), "Storage Tank Capacity", default=5000.0)
            tanker_cost = _parse_finite_float(request.form.get("tanker_cost_per_1000l"), "Water Tanker Cost", default=150.0)
            custom_annual_rainfall = None
            if raw_custom_rain:
                custom_annual_rainfall = _parse_finite_float(raw_custom_rain, "Custom Annual Rainfall")
                if custom_annual_rainfall <= 0 or custom_annual_rainfall > 15000:
                    raise ValueError("Custom annual rainfall must be between 1 and 15,000 mm.")

            if roof_area <= 0 or roof_area > 10_000_000:
                raise ValueError("Rooftop area must be between 1 and 10,000,000 m².")
            if num_users <= 0 or num_users > 1_000_000:
                raise ValueError("Number of users must be at least 1.")
            if daily_req <= 0 or daily_req > 100_000:
                raise ValueError("Daily water requirement must be greater than 0 Litres.")
            if tank_capacity < 0 or tank_capacity > 100_000_000:
                raise ValueError("Storage tank capacity cannot be negative.")
            if tanker_cost <= 0 or tanker_cost > 1_000_000:
                raise ValueError("Tanker cost must be greater than 0.")

            runoff_coeff = RUNOFF_COEFFICIENTS.get(roof_material, 0.85)
            ml_result = train_and_forecast_rainfall(
                region=location,
                forecast_horizon=12,
                custom_annual_rainfall_mm=custom_annual_rainfall,
            )
            location = ml_result["region"]
        except ValueError as err:
            flash(str(err), "danger")
            return redirect(url_for("data_entry"))

        forecast_rainfall_mm = [f["predicted_rainfall_mm"] for f in ml_result["forecast_12_months"]]

        sim_result = run_simulation(
            monthly_rainfall=forecast_rainfall_mm,
            roof_area=roof_area,
            roof_material=roof_material,
            runoff_coefficient=runoff_coeff,
            num_users=num_users,
            daily_requirement=daily_req,
            tank_capacity=tank_capacity,
            initial_storage=0.0,
            tanker_cost_per_1000l=tanker_cost,
        )
        for i, row in enumerate(sim_result["monthly_results"]):
            f_meta = ml_result["forecast_12_months"][i]
            row["year"] = f_meta["year"]
            row["month_short"] = f_meta["month_short"]
            row["label"] = f"{f_meta['month_short']} {f_meta['year']}"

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
            tanker_cost_per_1000l=tanker_cost,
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
            recommendations_json=json.dumps(sim_result["recommendations"]),
        )
        db.session.add(sim_record)
        db.session.commit()

        session["last_simulation_id"] = sim_record.id
        custom_map = dict(session.get("custom_annual_rainfall_map") or {})
        if custom_annual_rainfall is not None:
            custom_map[str(sim_record.id)] = custom_annual_rainfall
        session["custom_annual_rainfall_map"] = custom_map
        session["last_inputs"] = {
            "location": location,
            "custom_annual_rainfall": custom_annual_rainfall or "",
            "roof_area": roof_area,
            "roof_material": roof_material,
            "num_users": num_users,
            "daily_requirement": daily_req,
            "tank_capacity": tank_capacity,
            "tanker_cost_per_1000l": tanker_cost,
            "scenario_name": scenario_name,
        }
        return redirect(url_for("results_dashboard", sim_id=sim_record.id))

    return render_template(
        "data_entry.html",
        locations=locs,
        presets=PRESETS,
        runoff_coeffs=RUNOFF_COEFFICIENTS,
        last_inputs=session.get("last_inputs", {}),
    )


@app.route("/dashboard")
@app.route("/results")
@login_required
def results_dashboard():
    """Step 3: Dedicated Results & Outcomes page. Redirects to /data-entry if no data submitted."""
    sim_id = request.args.get("sim_id", type=int) or session.get("last_simulation_id")
    if not sim_id:
        flash("Please enter your rainwater harvesting parameters first.", "info")
        return redirect(url_for("data_entry"))

    sim = db.session.get(Simulation, sim_id)
    if not sim:
        session.pop("last_simulation_id", None)
        flash("Simulation not found. Please submit your parameters again.", "warning")
        return redirect(url_for("data_entry"))

    session["last_simulation_id"] = sim.id
    custom_map = session.get("custom_annual_rainfall_map") or {}
    custom_rain = custom_map.get(str(sim.id))
    ml_result = train_and_forecast_rainfall(
        region=sim.location,
        forecast_horizon=12,
        custom_annual_rainfall_mm=custom_rain,
    )
    return render_template(
        "results_dashboard.html",
        sim=sim,
        monthly_results=json.loads(sim.monthly_results_json),
        recommendations=json.loads(sim.recommendations_json),
        historical_recent=ml_result["historical_recent"],
        historical_stats=ml_result["historical_stats"],
        ml_metrics=ml_result["metrics"],
        feature_importances=ml_result.get("feature_importances", {}),
        location_source=ml_result.get("location_source", "Historical Dataset"),
        predicted_peak_month=ml_result.get("predicted_peak_month", "--"),
        predicted_peak_mm=ml_result.get("predicted_peak_mm", 0.0),
        runoff_coeffs=RUNOFF_COEFFICIENTS,
        dataset_source="Regional Monthly Rainfall Climatology (data/rainfall_data.csv & SQLite HistoricalRainfall)",
    )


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
        data = request.get_json(silent=True) or {}

        # Parse & validate inputs cleanly (return 400 on bad input, never 500)
        try:
            location = str(data.get("location", "Belagavi / Chikodi")).strip()
            roof_area = _parse_finite_float(data.get("roof_area", 120.0), "Rooftop area", default=120.0)
            roof_material = str(data.get("roof_material", "Concrete / RCC Slab")).strip()
            default_coeff = RUNOFF_COEFFICIENTS.get(roof_material, 0.85)
            runoff_coeff = _parse_finite_float(data.get("runoff_coefficient", default_coeff), "Runoff coefficient", default=default_coeff)
            num_users = _parse_finite_int(data.get("num_users", 4), "Number of users", default=4)
            daily_req = _parse_finite_float(data.get("daily_requirement", 135.0), "Daily water requirement", default=135.0)
            tank_capacity = _parse_finite_float(data.get("tank_capacity", 5000.0), "Storage tank capacity", default=5000.0)
            tanker_cost_per_1000l = _parse_finite_float(data.get("tanker_cost_per_1000l", 150.0), "Tanker cost", default=150.0)
            scenario_name = str(data.get("scenario_name", "")).strip()

            if roof_area <= 0 or roof_area > 10_000_000:
                raise ValueError("Rooftop area must be between 1 and 10,000,000 m².")
            if num_users <= 0 or num_users > 1_000_000:
                raise ValueError("Number of users must be at least 1.")
            if daily_req <= 0 or daily_req > 100_000:
                raise ValueError("Daily water requirement must be greater than 0 Litres.")
            if tank_capacity < 0 or tank_capacity > 100_000_000:
                raise ValueError("Storage tank capacity cannot be negative.")
            if tanker_cost_per_1000l <= 0 or tanker_cost_per_1000l > 1_000_000:
                raise ValueError("Tanker cost must be greater than 0.")
            if not (0.1 <= runoff_coeff <= 1.0):
                raise ValueError("Runoff coefficient must be between 0.1 and 1.0.")

            # Step 1: Execute Machine Learning Forecasting
            ml_result = train_and_forecast_rainfall(region=location, forecast_horizon=12)
        except ValueError as err:
            return jsonify({"status": "error", "message": str(err)}), 400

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


@app.route("/api/export/<int:sim_id>/report/<fmt>", methods=["GET"])
def export_analytical_report(sim_id, fmt):
    """
    Generates a high-resolution Matplotlib analytical report (PNG or PDF)
    covering historical vs ML rainfall trends and 12-month water balance.
    """
    fmt = fmt.lower().strip()
    if fmt not in ("png", "pdf"):
        return jsonify({"status": "error", "message": "Unsupported format. Use 'png' or 'pdf'."}), 400

    sim = db.session.get(Simulation, sim_id)
    if not sim:
        return jsonify({"status": "error", "message": "Simulation not found."}), 404

    monthly_data = json.loads(sim.monthly_results_json)
    ml_result = train_and_forecast_rainfall(region=sim.location, forecast_horizon=12)
    hist_recent = ml_result.get("historical_recent", [])
    metrics = ml_result.get("metrics", {})

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    fig, axes = plt.subplots(3, 1, figsize=(11, 12.5), dpi=200)
    fig.patch.set_facecolor("#0f172a")
    fig.suptitle(
        f"AquaHarvest AI — Analytical Report: {sim.scenario_name}\n"
        f"{sim.location} | Roof: {sim.roof_area} m² ({sim.roof_material}, C={sim.runoff_coefficient:.2f}) | "
        f"{sim.num_users} Users @ {sim.daily_requirement:.0f} L/day | Tank: {sim.tank_capacity:,.0f} L",
        color="#f8fafc", fontsize=12, fontweight="bold", y=0.98
    )

    # Panel 1: 24-Mo Historical vs 12-Mo ML Rainfall Forecast
    ax1 = axes[0]
    ax1.set_facecolor("#1e293b")
    hist_labels = [h["label"] for h in hist_recent]
    hist_vals = [h["rainfall_mm"] for h in hist_recent]
    pred_labels = [m.get("month_name", f"M{m['month_index']}")[:3] for m in monthly_data]
    pred_vals = [m["rainfall_mm"] for m in monthly_data]
    all_labels = hist_labels + pred_labels
    x_hist = np.arange(len(hist_vals))
    x_pred = np.arange(len(hist_vals), len(hist_vals) + len(pred_vals))
    if len(hist_vals) > 0:
        ax1.plot(x_hist, hist_vals, color="#94a3b8", marker="o", markersize=3, linewidth=1.8, label="Historical Rainfall (mm)")
    if len(pred_vals) > 0:
        ax1.plot(x_pred, pred_vals, color="#38bdf8", marker="o", markersize=4, linewidth=2.2, label="ML Forecast Rainfall (mm)")
        ax1.fill_between(x_pred, pred_vals, color="#38bdf8", alpha=0.18)
    ax1.set_title(
        f"ML Rainfall Forecast (R²={metrics.get('r2_score', 'N/A')}, MAE={metrics.get('mae_mm', 'N/A')} mm, RMSE={metrics.get('rmse_mm', 'N/A')} mm)",
        color="#f8fafc", fontsize=10.5, fontweight="bold", pad=8
    )
    ax1.set_ylabel("Rainfall (mm)", color="#cbd5e1", fontsize=9)
    step = max(1, len(all_labels) // 12)
    ax1.set_xticks(np.arange(0, len(all_labels), step))
    ax1.set_xticklabels([all_labels[i] for i in range(0, len(all_labels), step)], rotation=25, ha="right", color="#cbd5e1", fontsize=8)
    ax1.tick_params(axis="y", colors="#cbd5e1", labelsize=8)
    ax1.grid(color="#334155", linestyle="--", linewidth=0.6, alpha=0.7)
    ax1.legend(facecolor="#0f172a", edgecolor="#334155", labelcolor="#f8fafc", fontsize=8.5)

    # Panel 2: Monthly Harvested vs Demand vs Supplied
    ax2 = axes[1]
    ax2.set_facecolor("#1e293b")
    months = [m.get("month_name", "")[:3] for m in monthly_data]
    x = np.arange(len(months))
    w = 0.26
    ax2.bar(x - w, [m["harvest_L"] for m in monthly_data], width=w, color="#38bdf8", label="Harvested (L)")
    ax2.bar(x, [m["demand_L"] for m in monthly_data], width=w, color="#94a3b8", label="Demand (L)")
    ax2.bar(x + w, [m["supplied_L"] for m in monthly_data], width=w, color="#34d399", label="Supplied (L)")
    ax2.set_title("12-Month Water Balance: Harvested vs. Demand vs. Supplied (L)", color="#f8fafc", fontsize=10.5, fontweight="bold", pad=8)
    ax2.set_ylabel("Volume (Litres)", color="#cbd5e1", fontsize=9)
    ax2.set_xticks(x)
    ax2.set_xticklabels(months, color="#cbd5e1", fontsize=8.5)
    ax2.tick_params(axis="y", colors="#cbd5e1", labelsize=8)
    ax2.grid(color="#334155", linestyle="--", linewidth=0.6, alpha=0.7, axis="y")
    ax2.legend(facecolor="#0f172a", edgecolor="#334155", labelcolor="#f8fafc", fontsize=8.5)

    # Panel 3: Tank Storage, Overflow & Deficit
    ax3 = axes[2]
    ax3.set_facecolor("#1e293b")
    storage_vals = [m["final_storage_L"] for m in monthly_data]
    overflow_vals = [m["overflow_L"] for m in monthly_data]
    deficit_vals = [m["deficit_L"] for m in monthly_data]
    ax3.plot(x, storage_vals, color="#c084fc", marker="s", markersize=4, linewidth=2.2, label="Ending Tank Storage (L)")
    ax3.fill_between(x, storage_vals, color="#c084fc", alpha=0.18)
    ax3.bar(x - 0.18, overflow_vals, width=0.35, color="#fbbf24", alpha=0.85, label="Overflow Spill (L)")
    ax3.bar(x + 0.18, deficit_vals, width=0.35, color="#fb7185", alpha=0.85, label="Deficit / Shortfall (L)")
    ax3.axhline(sim.tank_capacity, color="#f43f5e", linestyle="--", linewidth=1.2, label=f"Tank Capacity ({sim.tank_capacity:,.0f} L)")
    ax3.set_title(
        f"Tank Storage Dynamics | Security: {sim.water_security_pct:.1f}% | Optimal Tank: {sim.optimal_tank_capacity:,.0f} L | Annual Savings: INR {sim.estimated_annual_savings_inr:,.0f}",
        color="#f8fafc", fontsize=10.5, fontweight="bold", pad=8
    )
    ax3.set_ylabel("Volume (Litres)", color="#cbd5e1", fontsize=9)
    ax3.set_xticks(x)
    ax3.set_xticklabels(months, color="#cbd5e1", fontsize=8.5)
    ax3.tick_params(axis="y", colors="#cbd5e1", labelsize=8)
    ax3.grid(color="#334155", linestyle="--", linewidth=0.6, alpha=0.7, axis="y")
    ax3.legend(facecolor="#0f172a", edgecolor="#334155", labelcolor="#f8fafc", fontsize=8.5)

    plt.tight_layout(rect=[0, 0.01, 1, 0.94])
    buf = io.BytesIO()
    fig.savefig(buf, format=fmt, facecolor=fig.get_facecolor())
    plt.close(fig)
    buf.seek(0)

    safe_loc = sim.location.replace(" ", "_").replace("/", "_")
    filename = f"AquaHarvest_Report_{safe_loc}_{sim.id}.{fmt}"
    mime = "image/png" if fmt == "png" else "application/pdf"
    return send_file(buf, mimetype=mime, as_attachment=True, download_name=filename)


if __name__ != "__main__" and not os.environ.get("SKIP_STARTUP_INIT_DB"):
    os.makedirs(os.path.dirname(Config._abs_db_path), exist_ok=True)
    init_db()
    app.config["_DB_READY"] = True


if __name__ == "__main__":
    os.makedirs(os.path.dirname(Config._abs_db_path), exist_ok=True)
    init_db()
    port = int(os.environ.get("PORT", 5000))
    host = os.environ.get("HOST", "0.0.0.0")
    print(f"Starting AquaHarvest AI on http://127.0.0.1:{port} (and network/mobile: http://{host}:{port})")
    app.run(host=host, port=port, debug=False)
