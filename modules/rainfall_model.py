"""
modules/rainfall_model.py
-------------------------
Rainfall validation, preprocessing (daily & monthly CSV support),
chronological train-test split regression forecasting with Scikit-learn,
documented baseline fallback for insufficient data, and Matplotlib evaluation plots.
"""

import os
from typing import Dict, List, Any, Optional, Tuple
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")  # Non-interactive backend for server-side plot generation
import matplotlib.pyplot as plt
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLOTS_DIR = os.path.join(BASE_DIR, "static", "plots")
DEFAULT_CSV_PATH = os.path.join(BASE_DIR, "data", "rainfall_data.csv")

MONTH_NAMES_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MONTH_NAMES_FULL = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December"
]

MIN_MONTHS_FOR_ML = 24  # Minimum chronological months required for ML train/test


def validate_and_preprocess_csv(df: pd.DataFrame) -> Tuple[pd.DataFrame, str, List[str]]:
    """
    Validate and preprocess an uploaded rainfall CSV (daily or monthly).
    Supported column patterns:
      - Monthly: (year, month, rainfall_mm) or (date, rainfall_mm)
      - Daily:   (date, rainfall_mm) or (year, month, day, rainfall_mm)
    Returns: (monthly_df, detected_granularity, preprocessing_notes)
    """
    if df is None or df.empty:
        raise ValueError("Uploaded CSV file is empty.")

    notes: List[str] = []
    # Normalize column names
    df = df.copy()
    df.columns = [str(c).strip().lower() for c in df.columns]

    # Identify rainfall column
    rain_col = None
    for candidate in ["rainfall_mm", "rainfall", "precipitation", "precip_mm", "rain_mm", "rain"]:
        if candidate in df.columns:
            rain_col = candidate
            break
    if rain_col is None:
        raise ValueError("CSV must contain a rainfall column (e.g., 'rainfall_mm' or 'rainfall').")

    # Coerce rainfall to numeric and handle missing values
    df["rainfall_mm"] = pd.to_numeric(df[rain_col], errors="coerce")
    missing_count = int(df["rainfall_mm"].isna().sum())
    if missing_count > 0:
        notes.append(f"Handled {missing_count} missing/non-numeric rainfall value(s) using median/zero imputation.")
        df["rainfall_mm"] = df["rainfall_mm"].fillna(df["rainfall_mm"].median() if df["rainfall_mm"].notna().any() else 0.0)
    df["rainfall_mm"] = df["rainfall_mm"].clip(lower=0.0)

    # Identify date or year/month columns
    granularity = "monthly"
    if "date" in df.columns:
        parsed_dates = pd.to_datetime(df["date"], errors="coerce")
        bad_dates = int(parsed_dates.isna().sum())
        if bad_dates > 0:
            notes.append(f"Dropped {bad_dates} row(s) with invalid date format.")
            df = df[parsed_dates.notna()].copy()
            parsed_dates = parsed_dates[parsed_dates.notna()]
        if df.empty:
            raise ValueError("No valid dates found in 'date' column.")
        df["year"] = parsed_dates.dt.year
        df["month"] = parsed_dates.dt.month
        df["day"] = parsed_dates.dt.day
        # Detect if multiple records per month exist -> daily
        if df.groupby(["year", "month"]).size().max() > 1:
            granularity = "daily"
    elif "year" in df.columns and "month" in df.columns:
        df["year"] = pd.to_numeric(df["year"], errors="coerce")
        df["month"] = pd.to_numeric(df["month"], errors="coerce")
        df = df.dropna(subset=["year", "month"]).copy()
        df["year"] = df["year"].astype(int)
        df["month"] = df["month"].astype(int)
        df = df[(df["month"] >= 1) & (df["month"] <= 12)]
        if "day" in df.columns or df.groupby(["year", "month"]).size().max() > 1:
            granularity = "daily"
    else:
        raise ValueError("CSV must include either a 'date' column or 'year' and 'month' columns.")

    if df.empty:
        raise ValueError("No valid rainfall records remained after preprocessing.")

    # Aggregate daily records into monthly totals for time-series modeling
    monthly_df = (
        df.groupby(["year", "month"], as_index=False)["rainfall_mm"]
        .sum()
        .sort_values(["year", "month"])
        .reset_index(drop=True)
    )
    if granularity == "daily":
        notes.append(f"Detected daily rainfall records; aggregated {len(df)} daily rows into {len(monthly_df)} monthly totals.")

    return monthly_df, granularity, notes


def _build_time_features(monthly_df: pd.DataFrame) -> pd.DataFrame:
    """Create cyclical calendar features, autoregressive lags, and rolling stats."""
    df = monthly_df.copy().sort_values(["year", "month"]).reset_index(drop=True)
    rad = 2.0 * np.pi * df["month"].to_numpy() / 12.0
    df["sin_month"] = np.sin(rad)
    df["cos_month"] = np.cos(rad)
    df["lag_1"] = df["rainfall_mm"].shift(1)
    df["lag_2"] = df["rainfall_mm"].shift(2)
    df["lag_3"] = df["rainfall_mm"].shift(3)
    df["lag_12"] = df["rainfall_mm"].shift(12)
    df["rolling_mean_3"] = df["rainfall_mm"].shift(1).rolling(window=3, min_periods=1).mean()
    df["rolling_mean_12"] = df["rainfall_mm"].shift(1).rolling(window=12, min_periods=1).mean()
    return df.dropna().reset_index(drop=True)


FEATURE_COLS = [
    "month", "sin_month", "cos_month", "year",
    "lag_1", "lag_2", "lag_3", "lag_12",
    "rolling_mean_3", "rolling_mean_12"
]


def _save_evaluation_plot(
    labels: List[str],
    actuals: np.ndarray,
    predicted: np.ndarray,
    project_id: int,
    title_suffix: str
) -> str:
    """Generate Actual vs Predicted and Residual evaluation graphs using Matplotlib."""
    os.makedirs(PLOTS_DIR, exist_ok=True)
    filename = f"eval_project_{project_id}.png"
    filepath = os.path.join(PLOTS_DIR, filename)

    residuals = actuals - predicted
    fig, axes = plt.subplots(2, 1, figsize=(9, 6), dpi=120)

    # Top: Actual vs Predicted
    x = np.arange(len(labels))
    axes[0].plot(x, actuals, marker="o", color="#0284c7", linewidth=2, label="Actual Rainfall (mm)")
    axes[0].plot(x, predicted, marker="s", linestyle="--", color="#10b981", linewidth=2, label="Predicted Rainfall (mm)")
    axes[0].set_title(f"Chronological Test Evaluation: Actual vs. Predicted ({title_suffix})", fontsize=11, fontweight="bold")
    axes[0].set_ylabel("Rainfall (mm)")
    axes[0].grid(True, linestyle=":", alpha=0.6)
    axes[0].legend(loc="upper right")
    step = max(1, len(labels) // 8)
    axes[0].set_xticks(x[::step])
    axes[0].set_xticklabels([labels[i] for i in range(0, len(labels), step)], rotation=25, fontsize=8)

    # Bottom: Residuals
    colors = ["#10b981" if r >= 0 else "#ef4444" for r in residuals]
    axes[1].bar(x, residuals, color=colors, alpha=0.8)
    axes[1].axhline(0, color="#334155", linewidth=1)
    axes[1].set_title("Prediction Residuals (Actual - Predicted)", fontsize=10, fontweight="bold")
    axes[1].set_ylabel("Error (mm)")
    axes[1].grid(True, linestyle=":", alpha=0.6)
    axes[1].set_xticks(x[::step])
    axes[1].set_xticklabels([labels[i] for i in range(0, len(labels), step)], rotation=25, fontsize=8)

    plt.tight_layout()
    fig.savefig(filepath)
    plt.close(fig)
    return f"/static/plots/{filename}"


def run_rainfall_forecast(
    monthly_df: pd.DataFrame,
    project_id: int = 0,
    forecast_horizon: int = 12,
) -> Dict[str, Any]:
    """
    Train RandomForestRegressor using a strict chronological train-test split,
    evaluate MAE/RMSE/R², and forecast the next 12 months.
    Falls back to a documented seasonal baseline if insufficient history (< 24 months).
    """
    df = monthly_df.copy().sort_values(["year", "month"]).reset_index(drop=True)
    n_months = len(df)

    # Historical summary series (last 24 months for display)
    hist_tail = df.tail(24)
    historical_series = [
        {
            "year": int(r["year"]),
            "month": int(r["month"]),
            "label": f"{MONTH_NAMES_SHORT[int(r['month']) - 1]} {int(r['year'])}",
            "rainfall_mm": round(float(r["rainfall_mm"]), 1),
        }
        for _, r in hist_tail.iterrows()
    ]

    last_year = int(df["year"].iloc[-1])
    last_month = int(df["month"].iloc[-1])

    # Insufficient data check -> Documented Baseline Forecast
    if n_months < MIN_MONTHS_FOR_ML:
        warning_msg = (
            f"Insufficient historical data ({n_months} month(s) provided; minimum {MIN_MONTHS_FOR_ML} months "
            f"required for reliable ML training). Using documented seasonal/mean baseline forecast."
        )
        monthly_means = df.groupby("month")["rainfall_mm"].mean().to_dict()
        overall_mean = float(df["rainfall_mm"].mean()) if n_months > 0 else 0.0

        forecast_list = []
        curr_y, curr_m = last_year, last_month
        for _ in range(forecast_horizon):
            curr_m += 1
            if curr_m > 12:
                curr_m = 1
                curr_y += 1
            val = round(float(monthly_means.get(curr_m, overall_mean)), 1)
            forecast_list.append({
                "year": curr_y,
                "month": curr_m,
                "month_name": MONTH_NAMES_FULL[curr_m - 1],
                "label": f"{MONTH_NAMES_SHORT[curr_m - 1]} {curr_y}",
                "predicted_rainfall_mm": max(0.0, val),
            })

        return {
            "model_used": "Seasonal Mean Baseline (Fallback)",
            "is_baseline_fallback": True,
            "warning_message": warning_msg,
            "mae": None,
            "rmse": None,
            "r2": None,
            "eval_plot_path": None,
            "historical_series": historical_series,
            "forecast_series": forecast_list,
        }

    # Chronological feature engineering & split (no random shuffling!)
    feature_df = _build_time_features(df)
    if len(feature_df) < 12:
        # Fallback if lag_12 leaves too few rows
        return run_rainfall_forecast(df.head(1), project_id=project_id, forecast_horizon=forecast_horizon)

    X = feature_df[FEATURE_COLS]
    y = feature_df["rainfall_mm"]

    test_size = max(6, min(24, len(feature_df) // 4))
    X_train, X_test = X.iloc[:-test_size], X.iloc[-test_size:]
    y_train, y_test = y.iloc[:-test_size], y.iloc[-test_size:]
    test_meta = feature_df.iloc[-test_size:]

    eval_rf = RandomForestRegressor(n_estimators=120, max_depth=10, random_state=42)
    eval_rf.fit(X_train, y_train)
    y_pred_test = np.clip(eval_rf.predict(X_test), 0.0, None)

    mae = round(float(mean_absolute_error(y_test, y_pred_test)), 2)
    rmse = round(float(np.sqrt(mean_squared_error(y_test, y_pred_test))), 2)
    r2 = round(float(r2_score(y_test, y_pred_test)), 3)

    test_labels = [
        f"{MONTH_NAMES_SHORT[int(r['month']) - 1]} {int(r['year'])}"
        for _, r in test_meta.iterrows()
    ]
    plot_path = _save_evaluation_plot(
        labels=test_labels,
        actuals=y_test.to_numpy(),
        predicted=y_pred_test,
        project_id=project_id,
        title_suffix=f"MAE={mae}mm, RMSE={rmse}mm, R²={r2}",
    )

    # Fit final model on all available chronological data
    prod_rf = RandomForestRegressor(n_estimators=150, max_depth=12, random_state=42)
    prod_rf.fit(X, y)

    history_buf = list(df["rainfall_mm"].to_numpy(dtype=float))
    forecast_list = []
    curr_y, curr_m = last_year, last_month

    for _ in range(forecast_horizon):
        curr_m += 1
        if curr_m > 12:
            curr_m = 1
            curr_y += 1
        rad = 2.0 * np.pi * curr_m / 12.0
        arr = np.array(history_buf, dtype=float)
        row_vec = pd.DataFrame([{
            "month": curr_m,
            "sin_month": float(np.sin(rad)),
            "cos_month": float(np.cos(rad)),
            "year": curr_y,
            "lag_1": history_buf[-1],
            "lag_2": history_buf[-2] if len(history_buf) >= 2 else history_buf[-1],
            "lag_3": history_buf[-3] if len(history_buf) >= 3 else history_buf[-1],
            "lag_12": history_buf[-12] if len(history_buf) >= 12 else history_buf[-1],
            "rolling_mean_3": float(np.mean(arr[-3:])),
            "rolling_mean_12": float(np.mean(arr[-12:])),
        }])[FEATURE_COLS]

        pred_mm = max(0.0, round(float(prod_rf.predict(row_vec)[0]), 1))
        history_buf.append(pred_mm)

        forecast_list.append({
            "year": curr_y,
            "month": curr_m,
            "month_name": MONTH_NAMES_FULL[curr_m - 1],
            "label": f"{MONTH_NAMES_SHORT[curr_m - 1]} {curr_y}",
            "predicted_rainfall_mm": pred_mm,
        })

    warning_msg = None
    if r2 < 0.3:
        warning_msg = (
            f"Model validation R² is modest ({r2}) due to high rainfall variability in the dataset. "
            f"Use forecast values as indicative estimates alongside historical averages."
        )

    return {
        "model_used": "RandomForestRegressor (Chronological Split)",
        "is_baseline_fallback": False,
        "warning_message": warning_msg,
        "mae": mae,
        "rmse": rmse,
        "r2": r2,
        "eval_plot_path": plot_path,
        "historical_series": historical_series,
        "forecast_series": forecast_list,
    }
