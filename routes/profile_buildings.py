"""
routes/profile_buildings.py
---------------------------
Authenticated User Profile & Multi-Building Configuration Blueprint:
  - /profile, /profile/edit
  - /buildings, /buildings/new
  - /buildings/<id>, /buildings/<id>/edit, /buildings/<id>/delete
  - /buildings/<id>/calculate, /buildings/<id>/forecast, /buildings/<id>/simulation
All routes require a verified active user (@login_required) and enforce strict user_id ownership.
"""

import json
import pandas as pd
from flask import Blueprint, render_template, request, redirect, url_for, flash, g, abort
from auth.decorators import login_required, validate_csrf_token
from database.db import get_db_connection
from ml_model import get_available_locations, load_dataset
from modules.demand import calculate_water_demand
from modules.rainfall_model import run_rainfall_forecast
from modules.tank_simulation import simulate_daily_tank_balance, expand_monthly_to_daily_inflows

buildings_bp = Blueprint("buildings", __name__)

BUILDING_TYPES = [
    "Residential Household", "School", "College", "Hostel",
    "Commercial Office", "Small Institution", "Small Business", "Other"
]

BUILDING_ROOF_COEFFICIENTS = {
    "RCC / Concrete": 0.85,
    "Clay Tiles": 0.80,
    "Metal / GI Sheet": 0.90,
    "Aluminium": 0.70,
    "Other": 0.75,
}

TANK_TYPES = ["Underground Tank", "Overhead Tank", "Ground-Level Tank", "Sump", "Other"]


def _get_owned_building(building_id: int, user_id: int):
    with get_db_connection() as conn:
        b = conn.execute(
            "SELECT * FROM buildings WHERE id = ? AND user_id = ?",
            (building_id, user_id),
        ).fetchone()
        if not b:
            return None, None
        params = conn.execute(
            "SELECT * FROM system_parameter WHERE building_id = ?",
            (building_id,),
        ).fetchone()
    return b, params


def _load_monthly_rainfall(dataset_name: str, user_id: int) -> pd.DataFrame:
    with get_db_connection() as conn:
        rows = conn.execute(
            """SELECT year, month, SUM(rainfall_mm) AS rainfall_mm
               FROM rainfall_datasets
               WHERE dataset_name = ? AND (user_id = ? OR user_id IS NULL)
               GROUP BY year, month ORDER BY year, month""",
            (dataset_name, user_id),
        ).fetchall()
    if rows:
        return pd.DataFrame([dict(r) for r in rows])

    full_df = load_dataset()
    region_df = full_df[full_df["region"] == dataset_name].copy()
    if region_df.empty:
        region_df = full_df[full_df["region"] == "Belagavi / Chikodi"].copy()
    return region_df[["year", "month", "rainfall_mm"]].sort_values(["year", "month"]).reset_index(drop=True)


@buildings_bp.route("/profile")
@login_required
def profile():
    user = g.current_user
    with get_db_connection() as conn:
        prof = conn.execute("SELECT * FROM user_profile WHERE user_id = ?", (user["id"],)).fetchone()
        if not prof:
            conn.execute("INSERT INTO user_profile (user_id) VALUES (?)", (user["id"],))
            prof = conn.execute("SELECT * FROM user_profile WHERE user_id = ?", (user["id"],)).fetchone()
    return render_template("profile.html", user=user, profile=prof, building_types=BUILDING_TYPES)


@buildings_bp.route("/profile/edit", methods=["POST"])
@login_required
def edit_profile():
    validate_csrf_token()
    user = g.current_user
    full_name = request.form.get("full_name", "").strip()
    phone = request.form.get("phone", "").strip()
    building_type = request.form.get("building_type", "Residential Household").strip()
    city = request.form.get("city", "").strip()
    district = request.form.get("district", "").strip()
    state = request.form.get("state", "").strip()
    country = request.form.get("country", "India").strip() or "India"
    pincode = request.form.get("pincode", "").strip()

    if not full_name or len(full_name) < 2:
        flash("Full name must be at least 2 characters.", "danger")
        return redirect(url_for("buildings.profile"))

    lat = request.form.get("latitude", "").strip()
    lon = request.form.get("longitude", "").strip()
    lat_val = float(lat) if lat else None
    lon_val = float(lon) if lon else None

    with get_db_connection() as conn:
        conn.execute(
            "UPDATE users SET full_name = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (full_name, user["id"]),
        )
        conn.execute(
            """UPDATE user_profile
               SET phone = ?, building_type = ?, city = ?, district = ?, state = ?,
                   country = ?, pincode = ?, latitude = ?, longitude = ?, updated_at = CURRENT_TIMESTAMP
               WHERE user_id = ?""",
            (phone, building_type, city, district, state, country, pincode, lat_val, lon_val, user["id"]),
        )
    flash("Profile updated successfully.", "success")
    return redirect(url_for("buildings.profile"))


@buildings_bp.route("/buildings")
@login_required
def list_buildings():
    user = g.current_user
    with get_db_connection() as conn:
        rows = conn.execute(
            """SELECT b.*, sp.roof_area_m2, sp.roof_material, sp.runoff_coefficient,
                      sp.occupants, sp.daily_demand_litres, sp.tank_capacity_litres, sp.dataset_name
               FROM buildings b
               LEFT JOIN system_parameter sp ON b.id = sp.building_id
               WHERE b.user_id = ?
               ORDER BY b.created_at DESC""",
            (user["id"],),
        ).fetchall()
    return render_template("buildings.html", buildings=rows)


@buildings_bp.route("/buildings/new", methods=["GET", "POST"])
@login_required
def new_building():
    user = g.current_user
    built_in = [l["region"] for l in get_available_locations()]
    with get_db_connection() as conn:
        uploaded = [
            r["dataset_name"]
            for r in conn.execute(
                "SELECT DISTINCT dataset_name FROM rainfall_datasets WHERE user_id = ? OR user_id IS NULL",
                (user["id"],),
            ).fetchall()
        ]

    if request.method == "POST":
        validate_csrf_token()
        b_name = request.form.get("building_name", "").strip()
        b_type = request.form.get("building_type", "Residential Household").strip()
        desc = request.form.get("description", "").strip()
        city = request.form.get("city", "").strip()
        district = request.form.get("district", "").strip()
        state = request.form.get("state", "").strip()
        pincode = request.form.get("pincode", "").strip()

        roof_material = request.form.get("roof_material", "RCC / Concrete").strip()
        area_unit = request.form.get("area_unit", "sqm")
        tank_unit = request.form.get("tank_unit", "litres")
        tank_type = request.form.get("tank_type", "Underground Tank")
        demand_mode = request.form.get("demand_mode", "simple")
        dataset_name = request.form.get("dataset_name", "Belagavi / Chikodi")

        errors = []
        if not b_name:
            errors.append("Building name is required.")

        try:
            raw_area = float(request.form.get("roof_area", 0))
            roof_area_m2 = raw_area * 0.092903 if area_unit == "sqft" else raw_area

            use_custom_coeff = request.form.get("custom_coeff_enabled") == "on"
            if use_custom_coeff:
                runoff_coeff = float(request.form.get("custom_runoff_coefficient", 0.85))
            else:
                runoff_coeff = BUILDING_ROOF_COEFFICIENTS.get(roof_material, 0.75)

            occupants = int(request.form.get("occupants", 1))
            per_capita = float(request.form.get("daily_per_capita_litres", 135))

            raw_tank = float(request.form.get("tank_capacity", 0))
            num_tanks = int(request.form.get("num_tanks", 1))
            single_tank_litres = raw_tank * 1000.0 if tank_unit == "kl" else raw_tank
            total_tank_litres = single_tank_litres * max(1, num_tanks)

            raw_initial = float(request.form.get("initial_storage_litres", 0))
            initial_litres = raw_initial * 1000.0 if tank_unit == "kl" else raw_initial

            filter_eff_pct = float(request.form.get("filter_efficiency", 90))
            first_flush_pct = float(request.form.get("first_flush_loss", 10))
            add_loss_pct = float(request.form.get("additional_loss", 0))
        except ValueError:
            errors.append("Please enter valid numeric values for all parameters.")
            roof_area_m2 = runoff_coeff = per_capita = total_tank_litres = initial_litres = 0.0
            filter_eff_pct = first_flush_pct = add_loss_pct = 0.0
            occupants = num_tanks = 0

        if roof_area_m2 <= 0:
            errors.append("Rooftop area must be greater than 0.")
        if not (0.0 < runoff_coeff <= 1.0):
            errors.append("Runoff coefficient must be between 0 and 1.")
        if occupants <= 0 or per_capita <= 0:
            errors.append("Occupants and per-capita consumption must be positive.")
        if total_tank_litres <= 0:
            errors.append("Total tank capacity must be greater than 0.")
        if initial_litres < 0 or initial_litres > total_tank_litres:
            errors.append("Initial tank storage must be between 0 and total tank capacity.")
        if not (0 <= filter_eff_pct <= 100 and 0 <= first_flush_pct <= 100 and 0 <= add_loss_pct <= 100):
            errors.append("Loss and efficiency percentages must be between 0% and 100%.")

        breakdown = None
        if demand_mode == "advanced":
            cats = ["drinking_cooking", "bathing", "toilet_flushing", "washing_cleaning", "gardening", "other_uses"]
            breakdown = {c: max(0.0, float(request.form.get(c, 0) or 0)) for c in cats}
            daily_demand = sum(breakdown.values())
            if daily_demand <= 0:
                errors.append("Advanced demand breakdown total must be greater than 0.")
        else:
            daily_demand = occupants * per_capita

        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template(
                "building_form.html",
                mode="new",
                building={},
                params={},
                building_types=BUILDING_TYPES,
                roof_coeffs=BUILDING_ROOF_COEFFICIENTS,
                tank_types=TANK_TYPES,
                built_in_datasets=built_in,
                uploaded_datasets=uploaded,
            ), 400

        with get_db_connection() as conn:
            cur = conn.execute(
                """INSERT INTO buildings (user_id, building_name, building_type, description, city, district, state, pincode)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (user["id"], b_name, b_type, desc, city, district, state, pincode),
            )
            b_id = cur.lastrowid
            conn.execute(
                """INSERT INTO system_parameter
                   (building_id, roof_area_m2, roof_material, runoff_coefficient, occupants,
                    daily_per_capita_litres, daily_demand_litres, demand_mode, usage_breakdown_json,
                    tank_capacity_litres, initial_storage_litres, tank_type, num_tanks,
                    filter_efficiency, first_flush_loss, additional_loss, dataset_name)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    b_id, round(roof_area_m2, 2), roof_material, runoff_coeff, occupants,
                    per_capita, round(daily_demand, 2), demand_mode,
                    json.dumps(breakdown) if breakdown else None,
                    round(total_tank_litres, 2), round(initial_litres, 2), tank_type, num_tanks,
                    filter_eff_pct / 100.0, first_flush_pct / 100.0, add_loss_pct / 100.0, dataset_name
                ),
            )
        flash(f"Building '{b_name}' saved successfully!", "success")
        return redirect(url_for("buildings.view_building", building_id=b_id))

    return render_template(
        "building_form.html",
        mode="new",
        building={},
        params={},
        building_types=BUILDING_TYPES,
        roof_coeffs=BUILDING_ROOF_COEFFICIENTS,
        tank_types=TANK_TYPES,
        built_in_datasets=built_in,
        uploaded_datasets=uploaded,
    )


@buildings_bp.route("/buildings/<int:building_id>")
@login_required
def view_building(building_id):
    user = g.current_user
    b, params = _get_owned_building(building_id, user["id"])
    if not b:
        abort(403)

    monthly_df = _load_monthly_rainfall(params["dataset_name"], user["id"])
    forecast_res = run_rainfall_forecast(monthly_df, project_id=building_id, forecast_horizon=12)
    pred_mm = [f["predicted_rainfall_mm"] for f in forecast_res["forecast_series"]]

    net_factor = params["filter_efficiency"] * (1.0 - params["first_flush_loss"]) * (1.0 - params["additional_loss"])
    monthly_gross = [round(r * params["roof_area_m2"] * params["runoff_coefficient"], 2) for r in pred_mm]
    monthly_net = [round(g_val * net_factor, 2) for g_val in monthly_gross]

    gross_total = round(sum(monthly_gross), 2)
    net_total = round(sum(monthly_net), 2)
    annual_demand = round(params["daily_demand_litres"] * 365.0, 2)
    coverage_pct = round((net_total / annual_demand * 100.0), 1) if annual_demand > 0 else 0.0

    daily_inflows = expand_monthly_to_daily_inflows(monthly_net)
    sim_res = simulate_daily_tank_balance(
        daily_inflows_litres=daily_inflows,
        daily_demand_litres=params["daily_demand_litres"],
        tank_capacity_litres=params["tank_capacity_litres"],
        initial_storage_litres=params["initial_storage_litres"],
    )

    return render_template(
        "building_details.html",
        building=b,
        params=params,
        forecast=forecast_res,
        gross_total=gross_total,
        net_total=net_total,
        annual_demand=annual_demand,
        coverage_pct=coverage_pct,
        monthly_gross=monthly_gross,
        monthly_net=monthly_net,
        sim=sim_res,
    )


@buildings_bp.route("/buildings/<int:building_id>/delete", methods=["POST"])
@login_required
def delete_building(building_id):
    validate_csrf_token()
    user = g.current_user
    b, _ = _get_owned_building(building_id, user["id"])
    if not b:
        abort(403)
    with get_db_connection() as conn:
        conn.execute("DELETE FROM buildings WHERE id = ? AND user_id = ?", (building_id, user["id"]))
    flash("Building deleted.", "info")
    return redirect(url_for("buildings.list_buildings"))
