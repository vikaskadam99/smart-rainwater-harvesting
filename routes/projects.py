"""
routes/projects.py
------------------
Multi-page Flask Blueprint for KLECET Chikodi Rainwater Harvesting Project Workflow:
  - /projects          : List user's saved projects
  - /new-project       : Create a new project with full parameter validation & CSRF
  - /project/<id>      : View owned project details & run workflow steps
  - /calculate/<id>    : Compute gross/net harvesting and daily/monthly/annual demand
  - /forecast/<id>     : Run Scikit-learn rainfall prediction + Matplotlib evaluation graph
  - /simulation/<id>   : Run daily & monthly tank water balance simulation
  - /upload-rainfall   : Upload custom daily or monthly rainfall CSV dataset
  - /results/<id>      : Unified analytical dashboard with 6 Chart.js charts & recommendations
"""

import json
import pandas as pd
from flask import Blueprint, render_template, request, redirect, url_for, flash, g, abort
from auth.decorators import login_required, validate_csrf_token
from database.db import get_db_connection
from ml_model import load_dataset, get_available_locations
from modules.harvesting import PROJECT_RUNOFF_COEFFICIENTS, get_runoff_coefficient, calculate_harvesting_potential
from modules.demand import calculate_water_demand
from modules.rainfall_model import validate_and_preprocess_csv, run_rainfall_forecast
from modules.tank_simulation import simulate_daily_tank_balance, expand_monthly_to_daily_inflows

projects_bp = Blueprint("projects", __name__)


def _get_dataset_choices(user_id: int):
    """Return built-in regional datasets plus the user's uploaded CSV datasets."""
    built_in = [loc["region"] for loc in get_available_locations()]
    with get_db_connection() as conn:
        rows = conn.execute(
            "SELECT DISTINCT dataset_name FROM rainfall_datasets WHERE user_id = ? OR user_id IS NULL ORDER BY dataset_name",
            (user_id,),
        ).fetchall()
    uploaded = [r["dataset_name"] for r in rows]
    return built_in, uploaded


def _load_monthly_df_for_dataset(dataset_name: str, user_id: int) -> pd.DataFrame:
    """Load monthly rainfall DataFrame from user's uploaded SQLite table or built-in CSV."""
    with get_db_connection() as conn:
        rows = conn.execute(
            "SELECT year, month, SUM(rainfall_mm) as rainfall_mm "
            "FROM rainfall_datasets WHERE dataset_name = ? AND (user_id = ? OR user_id IS NULL) "
            "GROUP BY year, month ORDER BY year, month",
            (dataset_name, user_id),
        ).fetchall()

    if rows:
        return pd.DataFrame([dict(r) for r in rows])

    full_df = load_dataset()
    region_df = full_df[full_df["region"] == dataset_name].copy()
    if region_df.empty:
        region_df = full_df[full_df["region"] == "Belagavi / Chikodi"].copy()
    return region_df[["year", "month", "rainfall_mm"]].sort_values(["year", "month"]).reset_index(drop=True)


def _get_owned_project(project_id: int, user_id: int):
    """Fetch a project only if it belongs to the authenticated user."""
    with get_db_connection() as conn:
        project = conn.execute(
            "SELECT * FROM projects WHERE id = ? AND user_id = ?",
            (project_id, user_id),
        ).fetchone()
    return project


def _run_full_pipeline_for_project(project_id: int, user_id: int):
    """Execute Forecast -> Harvesting & Demand -> Daily Tank Simulation and persist to SQLite."""
    project = _get_owned_project(project_id, user_id)
    if not project:
        return None

    monthly_df = _load_monthly_df_for_dataset(project["dataset_name"], user_id)
    forecast_res = run_rainfall_forecast(monthly_df, project_id=project_id, forecast_horizon=12)
    predicted_monthly_mm = [f["predicted_rainfall_mm"] for f in forecast_res["forecast_series"]]

    harvest_res = calculate_harvesting_potential(
        monthly_rainfall_mm=predicted_monthly_mm,
        roof_area_m2=project["roof_area"],
        roof_material=project["roof_material"],
        loss_percentage=project["loss_percentage"],
    )
    demand_res = calculate_water_demand(
        occupants=project["occupants"],
        daily_per_capita_litres=project["daily_consumption"],
    )

    daily_inflows = expand_monthly_to_daily_inflows(harvest_res["monthly_net_litres"])
    sim_res = simulate_daily_tank_balance(
        daily_inflows_litres=daily_inflows,
        daily_demand_litres=demand_res["daily_demand_litres"],
        tank_capacity_litres=project["tank_capacity"],
        initial_storage_litres=project["initial_tank_level"],
    )

    monthly_breakdown = []
    for i, f_item in enumerate(forecast_res["forecast_series"]):
        monthly_breakdown.append({
            "label": f_item["label"],
            "month_name": f_item["month_name"],
            "rainfall_mm": f_item["predicted_rainfall_mm"],
            "gross_harvest_litres": harvest_res["monthly_gross_litres"][i],
            "net_harvest_litres": harvest_res["monthly_net_litres"][i],
            "demand_litres": demand_res["monthly_demands_litres"][i],
        })

    with get_db_connection() as conn:
        conn.execute("DELETE FROM forecasts WHERE project_id = ?", (project_id,))
        conn.execute(
            """INSERT INTO forecasts
               (project_id, model_used, is_baseline_fallback, warning_message, mae, rmse, r2, eval_plot_path, historical_json, forecast_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                project_id,
                forecast_res["model_used"],
                1 if forecast_res["is_baseline_fallback"] else 0,
                forecast_res["warning_message"],
                forecast_res["mae"],
                forecast_res["rmse"],
                forecast_res["r2"],
                forecast_res["eval_plot_path"],
                json.dumps(forecast_res["historical_series"]),
                json.dumps(forecast_res["forecast_series"]),
            ),
        )

        conn.execute("DELETE FROM harvesting_results WHERE project_id = ?", (project_id,))
        conn.execute(
            """INSERT INTO harvesting_results
               (project_id, total_rainfall_mm, gross_harvest_litres, net_harvest_litres,
                daily_demand_litres, monthly_demand_litres, annual_demand_litres, monthly_breakdown_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                project_id,
                harvest_res["total_rainfall_mm"],
                harvest_res["gross_annual_litres"],
                harvest_res["net_annual_litres"],
                demand_res["daily_demand_litres"],
                demand_res["monthly_average_demand_litres"],
                demand_res["annual_demand_litres"],
                json.dumps(monthly_breakdown),
            ),
        )

        conn.execute("DELETE FROM tank_simulations WHERE project_id = ?", (project_id,))
        conn.execute(
            """INSERT INTO tank_simulations
               (project_id, final_storage_litres, peak_storage_litres, total_overflow_litres,
                total_unmet_demand_litres, municipal_backup_litres, shortage_days,
                estimated_days_available, monthly_trends_json, daily_sample_json, recommendations_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                project_id,
                sim_res["final_storage_litres"],
                sim_res["peak_storage_litres"],
                sim_res["total_overflow_litres"],
                sim_res["total_unmet_demand_litres"],
                sim_res["municipal_backup_litres"],
                sim_res["shortage_days"],
                sim_res["estimated_days_available"],
                json.dumps(sim_res["monthly_trends"]),
                json.dumps(sim_res["daily_records"][:60]),
                json.dumps(sim_res["recommendations"]),
            ),
        )
    return True


@projects_bp.route("/projects")
@login_required
def list_projects():
    """Display only the authenticated user's saved projects."""
    user = g.current_user
    with get_db_connection() as conn:
        rows = conn.execute(
            """SELECT p.*, h.net_harvest_litres, h.annual_demand_litres, s.estimated_days_available
               FROM projects p
               LEFT JOIN harvesting_results h ON p.id = h.project_id
               LEFT JOIN tank_simulations s ON p.id = s.project_id
               WHERE p.user_id = ?
               ORDER BY p.created_at DESC""",
            (user["id"],),
        ).fetchall()
    return render_template("projects.html", projects=rows)


@projects_bp.route("/new-project", methods=["GET", "POST"])
@login_required
def new_project():
    """Create a new rainwater harvesting project owned by the current user."""
    user = g.current_user
    built_in, uploaded = _get_dataset_choices(user["id"])
    if request.method == "POST":
        validate_csrf_token()
        project_name = request.form.get("project_name", "").strip()
        location = request.form.get("location", "").strip()
        roof_material = request.form.get("roof_material", "Concrete roof").strip()
        dataset_name = request.form.get("dataset_name", "Belagavi / Chikodi").strip()

        errors = []
        try:
            roof_area = float(request.form.get("roof_area", 0))
            loss_pct = float(request.form.get("loss_percentage", 10))
            occupants = int(request.form.get("occupants", 0))
            daily_consumption = float(request.form.get("daily_consumption", 135))
            tank_capacity = float(request.form.get("tank_capacity", 0))
            initial_tank_level = float(request.form.get("initial_tank_level", 0))
        except ValueError:
            errors.append("Numeric fields must contain valid numbers.")
            roof_area = loss_pct = daily_consumption = tank_capacity = initial_tank_level = 0.0
            occupants = 0

        if not project_name:
            errors.append("Project / building name is required.")
        if not location:
            errors.append("Location is required.")
        if roof_area <= 0:
            errors.append("Rooftop area must be greater than 0 m².")
        if not (0 <= loss_pct <= 50):
            errors.append("Collection loss percentage must be between 0% and 50%.")
        if occupants <= 0:
            errors.append("Number of occupants must be at least 1.")
        if daily_consumption <= 0:
            errors.append("Daily consumption per person must be greater than 0 litres.")
        if tank_capacity < 0:
            errors.append("Tank capacity cannot be negative.")
        if initial_tank_level < 0 or initial_tank_level > tank_capacity:
            errors.append("Initial tank water level must be between 0 and Tank Capacity.")

        if errors:
            for err in errors:
                flash(err, "danger")
            return render_template(
                "new_project.html",
                runoff_coeffs=PROJECT_RUNOFF_COEFFICIENTS,
                built_in_datasets=built_in,
                uploaded_datasets=uploaded,
                form_data=request.form,
            ), 400

        runoff_coeff = get_runoff_coefficient(roof_material)
        with get_db_connection() as conn:
            cur = conn.execute(
                """INSERT INTO projects
                   (user_id, project_name, location, roof_area, roof_material, runoff_coefficient,
                    loss_percentage, occupants, daily_consumption, tank_capacity,
                    initial_tank_level, dataset_name)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    user["id"], project_name, location, roof_area, roof_material, runoff_coeff,
                    loss_pct, occupants, daily_consumption, tank_capacity,
                    initial_tank_level, dataset_name
                ),
            )
            new_id = cur.lastrowid

        _run_full_pipeline_for_project(new_id, user["id"])
        flash(f"Project '{project_name}' created and analyzed successfully!", "success")
        return redirect(url_for("projects.view_results", project_id=new_id))

    return render_template(
        "new_project.html",
        runoff_coeffs=PROJECT_RUNOFF_COEFFICIENTS,
        built_in_datasets=built_in,
        uploaded_datasets=uploaded,
        form_data={},
    )


@projects_bp.route("/project/<int:project_id>")
@login_required
def project_details(project_id):
    """View owned project configuration."""
    user = g.current_user
    project = _get_owned_project(project_id, user["id"])
    if not project:
        abort(403)
    with get_db_connection() as conn:
        harvest = conn.execute("SELECT * FROM harvesting_results WHERE project_id = ?", (project_id,)).fetchone()
        forecast = conn.execute("SELECT * FROM forecasts WHERE project_id = ?", (project_id,)).fetchone()
        sim = conn.execute("SELECT * FROM tank_simulations WHERE project_id = ?", (project_id,)).fetchone()
    return render_template("project_details.html", project=project, harvest=harvest, forecast=forecast, sim=sim)


@projects_bp.route("/calculate/<int:project_id>")
@login_required
def calculate_project(project_id):
    user = g.current_user
    if not _get_owned_project(project_id, user["id"]):
        abort(403)
    _run_full_pipeline_for_project(project_id, user["id"])
    flash("Harvesting potential and water demand recalculated.", "success")
    return redirect(url_for("projects.view_results", project_id=project_id))


@projects_bp.route("/forecast/<int:project_id>")
@login_required
def forecast_project(project_id):
    user = g.current_user
    project = _get_owned_project(project_id, user["id"])
    if not project:
        abort(403)
    with get_db_connection() as conn:
        forecast = conn.execute("SELECT * FROM forecasts WHERE project_id = ?", (project_id,)).fetchone()
    if not forecast:
        _run_full_pipeline_for_project(project_id, user["id"])
        return redirect(url_for("projects.forecast_project", project_id=project_id))
    return render_template(
        "forecast.html",
        project=project,
        forecast=forecast,
        historical_data=json.loads(forecast["historical_json"]),
        forecast_data=json.loads(forecast["forecast_json"]),
    )


@projects_bp.route("/simulation/<int:project_id>")
@login_required
def simulate_project(project_id):
    user = g.current_user
    project = _get_owned_project(project_id, user["id"])
    if not project:
        abort(403)
    with get_db_connection() as conn:
        sim = conn.execute("SELECT * FROM tank_simulations WHERE project_id = ?", (project_id,)).fetchone()
    if not sim:
        _run_full_pipeline_for_project(project_id, user["id"])
        return redirect(url_for("projects.simulate_project", project_id=project_id))
    return render_template(
        "simulation.html",
        project=project,
        sim=sim,
        monthly_trends=json.loads(sim["monthly_trends_json"]),
        daily_sample=json.loads(sim["daily_sample_json"]),
        recommendations=json.loads(sim["recommendations_json"]),
    )


@projects_bp.route("/results/<int:project_id>")
@login_required
def view_results(project_id):
    user = g.current_user
    project = _get_owned_project(project_id, user["id"])
    if not project:
        abort(403)
    with get_db_connection() as conn:
        harvest = conn.execute("SELECT * FROM harvesting_results WHERE project_id = ?", (project_id,)).fetchone()
        forecast = conn.execute("SELECT * FROM forecasts WHERE project_id = ?", (project_id,)).fetchone()
        sim = conn.execute("SELECT * FROM tank_simulations WHERE project_id = ?", (project_id,)).fetchone()

    if not (harvest and forecast and sim):
        _run_full_pipeline_for_project(project_id, user["id"])
        return redirect(url_for("projects.view_results", project_id=project_id))

    return render_template(
        "results.html",
        project=project,
        harvest=harvest,
        forecast=forecast,
        sim=sim,
        breakdown=json.loads(harvest["monthly_breakdown_json"]),
        historical_data=json.loads(forecast["historical_json"]),
        forecast_data=json.loads(forecast["forecast_json"]),
        monthly_trends=json.loads(sim["monthly_trends_json"]),
        recommendations=json.loads(sim["recommendations_json"]),
    )


@projects_bp.route("/upload-rainfall", methods=["GET", "POST"])
@login_required
def upload_rainfall():
    user = g.current_user
    if request.method == "POST":
        validate_csrf_token()
        dataset_name = request.form.get("dataset_name", "").strip()
        file = request.files.get("csv_file")

        if not dataset_name:
            flash("Please provide a Dataset / Location Name.", "danger")
            return redirect(url_for("projects.upload_rainfall"))
        if not file or file.filename == "":
            flash("Please select a CSV file to upload.", "danger")
            return redirect(url_for("projects.upload_rainfall"))

        try:
            raw_df = pd.read_csv(file)
            monthly_df, granularity, notes = validate_and_preprocess_csv(raw_df)

            with get_db_connection() as conn:
                conn.execute(
                    "DELETE FROM rainfall_datasets WHERE dataset_name = ? AND user_id = ?",
                    (dataset_name, user["id"]),
                )
                records = [
                    (
                        user["id"],
                        dataset_name,
                        f"{int(r['year']):04d}-{int(r['month']):02d}-01",
                        int(r["year"]),
                        int(r["month"]),
                        None,
                        granularity,
                        float(r["rainfall_mm"]),
                    )
                    for _, r in monthly_df.iterrows()
                ]
                conn.executemany(
                    """INSERT INTO rainfall_datasets
                       (user_id, dataset_name, record_date, year, month, day, granularity, rainfall_mm)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    records,
                )

            msg = f"Uploaded '{dataset_name}' ({len(monthly_df)} monthly records, detected {granularity} format)."
            if notes:
                msg += " " + " ".join(notes)
            flash(msg, "success")
            return redirect(url_for("projects.new_project"))

        except Exception as e:
            flash(f"CSV Validation Error: {str(e)}", "danger")
            return redirect(url_for("projects.upload_rainfall"))

    with get_db_connection() as conn:
        datasets = conn.execute(
            """SELECT dataset_name, COUNT(*) as months_count, MIN(year) as start_year,
                      MAX(year) as end_year, MAX(granularity) as granularity
               FROM rainfall_datasets WHERE user_id = ?
               GROUP BY dataset_name ORDER BY uploaded_at DESC""",
            (user["id"],),
        ).fetchall()
    return render_template("upload_rainfall.html", datasets=datasets)


@projects_bp.route("/results/<int:project_id>/email-report", methods=["POST"])
@login_required
def email_project_report(project_id):
    """Send the owned project's analytical report ONLY to the authenticated user's verified email."""
    validate_csrf_token()
    user = g.current_user
    project = _get_owned_project(project_id, user["id"])
    if not project:
        abort(403)

    with get_db_connection() as conn:
        harvest = conn.execute("SELECT * FROM harvesting_results WHERE project_id = ?", (project_id,)).fetchone()
        sim = conn.execute("SELECT * FROM tank_simulations WHERE project_id = ?", (project_id,)).fetchone()

    if not (harvest and sim):
        _run_full_pipeline_for_project(project_id, user["id"])
        with get_db_connection() as conn:
            harvest = conn.execute("SELECT * FROM harvesting_results WHERE project_id = ?", (project_id,)).fetchone()
            sim = conn.execute("SELECT * FROM tank_simulations WHERE project_id = ?", (project_id,)).fetchone()

    from auth.email_service import send_project_report_email
    res = send_project_report_email(
        recipient_email=user["email"],
        full_name=user["full_name"],
        project=dict(project),
        harvest=dict(harvest),
        sim=dict(sim),
    )
    if res["success"]:
        flash("Project report has been sent to your verified email address.", "success")
    else:
        flash(res["user_message"], "danger")
    return redirect(url_for("projects.view_results", project_id=project_id))
