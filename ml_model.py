"""
ml_model.py
-----------
Machine Learning pipeline and climatological data analytics for monthly rainfall forecasting.
Actively utilizes:
  - Pandas: Data ingestion, datetime grouping, series lag creation, rolling windows, and tabular aggregation.
  - NumPy: Numerical vectorization, trigonometric cyclical encodings, array statistical computations
           (mean, sample standard deviation, argmax for peak monsoon detection, min/max metrics).
  - Scikit-learn: RandomForestRegressor for recursive multi-step forecasting.
"""

import os
from typing import Dict, List, Tuple, Any
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import r2_score, mean_absolute_error, mean_squared_error

DATA_FILE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "rainfall_data.csv")

MONTH_NAMES_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MONTH_NAMES_FULL = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December"
]

# In-memory model cache to optimize response times
_MODEL_CACHE: Dict[str, Any] = {}


def load_dataset() -> pd.DataFrame:
    """Load rainfall dataset from CSV using Pandas. If missing, generate it dynamically."""
    if not os.path.exists(DATA_FILE_PATH):
        from generate_data import generate_rainfall_dataset
        os.makedirs(os.path.dirname(DATA_FILE_PATH), exist_ok=True)
        df = generate_rainfall_dataset()
        df.to_csv(DATA_FILE_PATH, index=False)
        return df

    return pd.read_csv(DATA_FILE_PATH)


def calculate_regional_rainfall_statistics(region_df: pd.DataFrame) -> Dict[str, Any]:
    """
    Computes rigorous historical climatological summary statistics using
    both Pandas (grouping, aggregation) and NumPy (vectorized mathematical functions):
      - 10+ Year Historical Mean Annual Rainfall (np.mean)
      - Historical Sample Standard Deviation (np.std, ddof=1)
      - Peak Monsoon Month identification (np.argmax over monthly averages)
      - Minimum and Maximum rainfall metrics (np.min, np.max)
      - Coefficient of Variation (CV %) and Monsoon Concentration Ratio
    """
    # 1. Annual rainfall totals using Pandas groupby & NumPy array conversion
    annual_totals_series = region_df.groupby("year")["rainfall_mm"].sum()
    annual_totals_np = annual_totals_series.to_numpy()

    # NumPy statistical summary computations
    mean_annual_rainfall = float(np.mean(annual_totals_np))
    std_annual_rainfall = float(np.std(annual_totals_np, ddof=1)) if len(annual_totals_np) > 1 else 0.0
    cv_pct = float((std_annual_rainfall / mean_annual_rainfall) * 100.0) if mean_annual_rainfall > 0 else 0.0
    min_annual_rainfall = float(np.min(annual_totals_np))
    max_annual_rainfall = float(np.max(annual_totals_np))

    # 2. Monthly means & std using Pandas groupby and NumPy vectorized ops
    monthly_means_series = region_df.groupby("month")["rainfall_mm"].mean()
    monthly_means_np = monthly_means_series.to_numpy()

    monthly_std_series = region_df.groupby("month")["rainfall_mm"].std().fillna(0.0)
    monthly_std_np = monthly_std_series.to_numpy()

    # 3. Peak monsoon month detection using NumPy argmax
    peak_month_idx_0based = int(np.argmax(monthly_means_np))
    peak_month_num = peak_month_idx_0based + 1
    peak_monsoon_month_name = MONTH_NAMES_FULL[peak_month_idx_0based]
    peak_monsoon_month_short = MONTH_NAMES_SHORT[peak_month_idx_0based]
    peak_month_mean_mm = float(monthly_means_np[peak_month_idx_0based])
    peak_month_std_mm = float(monthly_std_np[peak_month_idx_0based])

    # Driest month detection using NumPy argmin
    driest_month_idx_0based = int(np.argmin(monthly_means_np))
    driest_month_name = MONTH_NAMES_FULL[driest_month_idx_0based]
    driest_month_mean_mm = float(monthly_means_np[driest_month_idx_0based])

    # Monsoon concentration ratio (June-September = months 6,7,8,9, i.e. indices 5..8)
    monsoon_total_mm = float(np.sum(monthly_means_np[5:9]))
    pre_monsoon_mm = float(np.sum(monthly_means_np[2:5]))
    post_monsoon_mm = float(np.sum(monthly_means_np[9:11]))
    winter_mm = float(monthly_means_np[11] + np.sum(monthly_means_np[0:2]))
    annual_mean_from_months = float(np.sum(monthly_means_np))
    denom = annual_mean_from_months if annual_mean_from_months > 0 else 1.0

    monsoon_concentration_pct = float((monsoon_total_mm / denom) * 100.0)
    pre_monsoon_pct = float((pre_monsoon_mm / denom) * 100.0)
    post_monsoon_pct = float((post_monsoon_mm / denom) * 100.0)
    winter_pct = float((winter_mm / denom) * 100.0)

    # Year-over-Year (YoY) linear trend % per year using NumPy polyfit
    if len(annual_totals_np) > 1 and mean_annual_rainfall > 0:
        years_np = annual_totals_series.index.to_numpy(dtype=float)
        slope_mm_per_yr = float(np.polyfit(years_np, annual_totals_np, 1)[0])
        yoy_trend_pct = (slope_mm_per_yr / mean_annual_rainfall) * 100.0
    else:
        yoy_trend_pct = 0.0

    return {
        "mean_annual_rainfall_mm": round(mean_annual_rainfall, 1),
        "std_annual_rainfall_mm": round(std_annual_rainfall, 1),
        "cv_pct": round(cv_pct, 1),
        "min_annual_rainfall_mm": round(min_annual_rainfall, 1),
        "max_annual_rainfall_mm": round(max_annual_rainfall, 1),
        "peak_monsoon_month": peak_monsoon_month_name,
        "peak_monsoon_month_short": peak_monsoon_month_short,
        "peak_monsoon_mean_mm": round(peak_month_mean_mm, 1),
        "peak_monsoon_std_mm": round(peak_month_std_mm, 1),
        "driest_month": driest_month_name,
        "driest_month_mean_mm": round(driest_month_mean_mm, 1),
        "monsoon_concentration_pct": round(monsoon_concentration_pct, 1),
        "seasonal_distribution": {
            "pre_monsoon_mm": round(pre_monsoon_mm, 1),
            "pre_monsoon_pct": round(pre_monsoon_pct, 1),
            "monsoon_mm": round(monsoon_total_mm, 1),
            "monsoon_pct": round(monsoon_concentration_pct, 1),
            "post_monsoon_mm": round(post_monsoon_mm, 1),
            "post_monsoon_pct": round(post_monsoon_pct, 1),
            "winter_mm": round(winter_mm, 1),
            "winter_pct": round(winter_pct, 1),
        },
        "yoy_trend_pct": round(yoy_trend_pct, 2),
        "monthly_averages": [
            {"month": MONTH_NAMES_SHORT[i], "mean_mm": round(float(monthly_means_np[i]), 1)}
            for i in range(12)
        ],
        "years_recorded": int(len(annual_totals_series)),
        "analytics_engine": "Pandas & NumPy Vectorized Pipeline"
    }


def get_available_locations() -> List[Dict[str, Any]]:
    """Returns metadata and climatological summary for each supported location."""
    df = load_dataset()
    locations = []

    for region, group in df.groupby("region"):
        state = group["state"].iloc[0] if "state" in group.columns else "India"

        # Compute full NumPy & Pandas statistical summary
        stats = calculate_regional_rainfall_statistics(group)

        locations.append({
            "region": region,
            "state": state,
            "avg_annual_rainfall_mm": stats["mean_annual_rainfall_mm"],
            "wettest_month": stats["peak_monsoon_month"],
            "wettest_month_mean_mm": stats["peak_monsoon_mean_mm"],
            "std_annual_rainfall_mm": stats["std_annual_rainfall_mm"],
            "min_annual_rainfall_mm": stats["min_annual_rainfall_mm"],
            "max_annual_rainfall_mm": stats["max_annual_rainfall_mm"],
            "monsoon_concentration_pct": stats["monsoon_concentration_pct"],
            "records_count": len(group),
            "historical_stats": stats
        })

    # Sort alphabetically with Belagavi / Chikodi first
    locations.sort(key=lambda x: (x["region"] != "Belagavi / Chikodi", x["region"]))
    return locations


def build_feature_dataframe(series_df: pd.DataFrame) -> pd.DataFrame:
    """
    Constructs time-series features actively using Pandas and NumPy:
      - Trigonometric cyclical calendar transforms using np.sin, np.cos, np.pi
      - Autoregressive lag features using pd.Series.shift
      - Rolling window statistics using pd.Series.rolling
    """
    df = series_df.copy().sort_values(by=["year", "month"]).reset_index(drop=True)

    # Cyclical trigonometric transforms for periodic annual seasonality with NumPy
    month_rad = 2.0 * np.pi * df["month"].to_numpy() / 12.0
    df["sin_month"] = np.sin(month_rad)
    df["cos_month"] = np.cos(month_rad)

    # Autoregressive Lags using Pandas shift
    df["lag_1"] = df["rainfall_mm"].shift(1)
    df["lag_2"] = df["rainfall_mm"].shift(2)
    df["lag_3"] = df["rainfall_mm"].shift(3)
    df["lag_12"] = df["rainfall_mm"].shift(12)  # 1-year seasonal lag

    # Rolling windows of prior rainfall using Pandas rolling
    df["rolling_mean_3"] = df["rainfall_mm"].shift(1).rolling(window=3, min_periods=1).mean()
    df["rolling_std_3"] = df["rainfall_mm"].shift(1).rolling(window=3, min_periods=1).std().fillna(0.0)
    df["rolling_mean_12"] = df["rainfall_mm"].shift(1).rolling(window=12, min_periods=1).mean()

    # Drop warm-up rows containing NaN from lag_12
    feature_df = df.dropna().reset_index(drop=True)
    return feature_df


FEATURE_COLS = [
    "month",
    "sin_month",
    "cos_month",
    "year",
    "lag_1",
    "lag_2",
    "lag_3",
    "lag_12",
    "rolling_mean_3",
    "rolling_std_3",
    "rolling_mean_12"
]


def train_and_forecast_rainfall(region: str, forecast_horizon: int = 12) -> Dict[str, Any]:
    """
    Trains a RandomForestRegressor on historical monthly rainfall for `region`
    and predicts the next 12 months using recursive autoregressive rollout.
    """
    global _MODEL_CACHE
    if region in _MODEL_CACHE:
        return _MODEL_CACHE[region]

    raw_df = load_dataset()
    region_df = raw_df[raw_df["region"] == region].copy()

    if region_df.empty:
        raise ValueError(f"Unknown region '{region}'. Available: {raw_df['region'].unique().tolist()}")

    # Sort chronological
    region_df = region_df.sort_values(by=["year", "month"]).reset_index(drop=True)

    # Calculate comprehensive historical stats via NumPy & Pandas
    historical_stats = calculate_regional_rainfall_statistics(region_df)

    # Preprocessing & Feature Engineering
    feature_df = build_feature_dataframe(region_df)

    X = feature_df[FEATURE_COLS]
    y = feature_df["rainfall_mm"]

    if len(feature_df) < 2:
        raise ValueError(f"Insufficient historical data for '{region}' to train ML model (need at least 14 monthly records).")

    # Model evaluation split (test on last 24 months = 2 years, or at least 1 sample)
    test_size = max(1, min(24, len(feature_df) // 4))
    X_train, X_test = X.iloc[:-test_size], X.iloc[-test_size:]
    y_train, y_test = y.iloc[:-test_size], y.iloc[-test_size:]

    eval_rf = RandomForestRegressor(
        n_estimators=120,
        max_depth=10,
        min_samples_split=3,
        min_samples_leaf=2,
        random_state=42
    )
    eval_rf.fit(X_train, y_train)
    y_pred_eval = eval_rf.predict(X_test)
    y_pred_eval = np.clip(y_pred_eval, 0.0, None)

    r2 = max(0.0, float(r2_score(y_test, y_pred_eval)))
    mae = float(mean_absolute_error(y_test, y_pred_eval))
    rmse = float(np.sqrt(mean_squared_error(y_test, y_pred_eval)))

    # Fit final production model on 100% of available historical data
    prod_rf = RandomForestRegressor(
        n_estimators=150,
        max_depth=12,
        min_samples_split=2,
        min_samples_leaf=1,
        random_state=42
    )
    prod_rf.fit(X, y)

    # Feature importances
    importances = dict(zip(FEATURE_COLS, [round(float(v), 4) for v in prod_rf.feature_importances_]))

    # Autoregressive recursive multi-step forecasting for next 12 months using NumPy calculations
    last_year = int(region_df["year"].iloc[-1])
    last_month = int(region_df["month"].iloc[-1])

    # Working buffer of historical rainfall values for calculating lags
    recent_history = list(region_df["rainfall_mm"].values)
    forecast_results = []

    curr_year = last_year
    curr_month = last_month

    for step in range(forecast_horizon):
        curr_month += 1
        if curr_month > 12:
            curr_month = 1
            curr_year += 1

        # NumPy trigonometric transformations
        rad = 2.0 * np.pi * curr_month / 12.0
        sin_m = float(np.sin(rad))
        cos_m = float(np.cos(rad))

        # Lags from historical buffer (including newly appended predictions)
        lag_1 = recent_history[-1]
        lag_2 = recent_history[-2] if len(recent_history) >= 2 else lag_1
        lag_3 = recent_history[-3] if len(recent_history) >= 3 else lag_2
        lag_12 = recent_history[-12] if len(recent_history) >= 12 else lag_1

        # Rolling statistics using NumPy vectorized functions
        recent_arr = np.array(recent_history, dtype=float)
        r_mean_3 = float(np.mean(recent_arr[-3:]))
        r_std_3 = float(np.std(recent_arr[-3:], ddof=1)) if len(recent_arr) >= 3 else 0.0
        r_mean_12 = float(np.mean(recent_arr[-12:]))

        row_dict = {
            "month": curr_month,
            "sin_month": sin_m,
            "cos_month": cos_m,
            "year": curr_year,
            "lag_1": lag_1,
            "lag_2": lag_2,
            "lag_3": lag_3,
            "lag_12": lag_12,
            "rolling_mean_3": r_mean_3,
            "rolling_std_3": r_std_3,
            "rolling_mean_12": r_mean_12
        }

        row_vec = pd.DataFrame([row_dict])[FEATURE_COLS]
        pred_val = float(prod_rf.predict(row_vec)[0])
        pred_val = max(0.0, round(pred_val, 1))

        # Append to buffer for downstream recursive steps
        recent_history.append(pred_val)

        forecast_results.append({
            "step": step + 1,
            "year": curr_year,
            "month": curr_month,
            "month_short": MONTH_NAMES_SHORT[curr_month - 1],
            "month_full": MONTH_NAMES_FULL[curr_month - 1],
            "predicted_rainfall_mm": pred_val
        })

    # Prepare recent historical series for frontend comparison chart (last 24 months)
    recent_slice = region_df.tail(24)
    historical_chart_data = []
    for _, row in recent_slice.iterrows():
        m_int = int(row["month"])
        historical_chart_data.append({
            "year": int(row["year"]),
            "month": m_int,
            "month_short": MONTH_NAMES_SHORT[m_int - 1],
            "label": f"{MONTH_NAMES_SHORT[m_int - 1]} {int(row['year'])}",
            "rainfall_mm": round(float(row["rainfall_mm"]), 1)
        })

    output = {
        "region": region,
        "forecast_12_months": forecast_results,
        "historical_recent": historical_chart_data,
        "total_predicted_annual_rainfall_mm": round(sum(f["predicted_rainfall_mm"] for f in forecast_results), 1),
        "historical_stats": historical_stats,
        "metrics": {
            "model_name": "Random Forest Regressor (Ensemble)",
            "n_estimators": 150,
            "r2_score": round(r2, 3),
            "mae_mm": round(mae, 2),
            "rmse_mm": round(rmse, 2),
            "evaluation_horizon": f"Last {test_size} months validation"
        },
        "feature_importances": importances
    }

    _MODEL_CACHE[region] = output
    return output


def clear_model_cache():
    """Clear in-memory cache if dataset is updated."""
    global _MODEL_CACHE
    _MODEL_CACHE.clear()
