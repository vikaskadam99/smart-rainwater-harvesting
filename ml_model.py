"""
ml_model.py
-----------
Machine Learning pipeline for monthly rainfall forecasting using
RandomForestRegressor with lag features, cyclical calendar transforms,
and autoregressive multi-step recursive forecasting.
"""

import os
import math
from typing import Dict, List, Tuple, Any
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import r2_score, mean_absolute_error, mean_squared_error

DATA_FILE_PATH = os.path.join(os.path.dirname(__file__), "data", "rainfall_data.csv")

MONTH_NAMES_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MONTH_NAMES_FULL = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December"
]

# In-memory model cache to optimize response times
_MODEL_CACHE: Dict[str, Any] = {}


def load_dataset() -> pd.DataFrame:
    """Load rainfall dataset from CSV. If missing, generate it dynamically."""
    if not os.path.exists(DATA_FILE_PATH):
        from generate_data import generate_rainfall_dataset
        os.makedirs(os.path.dirname(DATA_FILE_PATH), exist_ok=True)
        df = generate_rainfall_dataset()
        df.to_csv(DATA_FILE_PATH, index=False)
        return df

    return pd.read_csv(DATA_FILE_PATH)


def get_available_locations() -> List[Dict[str, Any]]:
    """Returns metadata and climatological summary for each supported location."""
    df = load_dataset()
    locations = []

    for region, group in df.groupby("region"):
        state = group["state"].iloc[0] if "state" in group.columns else "India"
        annual_series = group.groupby("year")["rainfall_mm"].sum()
        avg_annual = round(float(annual_series.mean()), 1)

        monthly_means = group.groupby("month")["rainfall_mm"].mean()
        wettest_month_idx = int(monthly_means.idxmax())
        wettest_month = MONTH_NAMES_FULL[wettest_month_idx - 1]

        locations.append({
            "region": region,
            "state": state,
            "avg_annual_rainfall_mm": avg_annual,
            "wettest_month": wettest_month,
            "min_annual_rainfall_mm": round(float(annual_series.min()), 1),
            "max_annual_rainfall_mm": round(float(annual_series.max()), 1),
            "records_count": len(group)
        })

    # Sort alphabetically with Belagavi / Chikodi first
    locations.sort(key=lambda x: (x["region"] != "Belagavi / Chikodi", x["region"]))
    return locations


def build_feature_dataframe(series_df: pd.DataFrame) -> pd.DataFrame:
    """
    Constructs time-series features:
      - Cyclical calendar transforms (sin_month, cos_month)
      - Autoregressive lag features (lag_1, lag_2, lag_3, lag_12)
      - Rolling statistics (rolling_mean_3, rolling_std_3, rolling_mean_12)
    """
    df = series_df.copy().sort_values(by=["year", "month"]).reset_index(drop=True)

    # Cyclical trigonometric transforms for periodic annual seasonality
    df["sin_month"] = np.sin(2 * np.pi * df["month"] / 12.0)
    df["cos_month"] = np.cos(2 * np.pi * df["month"] / 12.0)

    # Lags
    df["lag_1"] = df["rainfall_mm"].shift(1)
    df["lag_2"] = df["rainfall_mm"].shift(2)
    df["lag_3"] = df["rainfall_mm"].shift(3)
    df["lag_12"] = df["rainfall_mm"].shift(12)  # Critical 1-year seasonal lag

    # Rolling windows of prior rainfall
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

    feature_df = build_feature_dataframe(region_df)

    X = feature_df[FEATURE_COLS]
    y = feature_df["rainfall_mm"]

    # Model evaluation split (test on last 24 months = 2 years)
    test_size = min(24, len(feature_df) // 4)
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

    # Autoregressive recursive multi-step forecasting for next 12 months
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

        sin_m = math.sin(2 * math.pi * curr_month / 12.0)
        cos_m = math.cos(2 * math.pi * curr_month / 12.0)

        # Lags from historical buffer (including newly appended predictions)
        lag_1 = recent_history[-1]
        lag_2 = recent_history[-2] if len(recent_history) >= 2 else lag_1
        lag_3 = recent_history[-3] if len(recent_history) >= 3 else lag_2
        lag_12 = recent_history[-12] if len(recent_history) >= 12 else lag_1

        # Rolling statistics
        r_mean_3 = float(np.mean(recent_history[-3:]))
        r_std_3 = float(np.std(recent_history[-3:])) if len(recent_history) >= 3 else 0.0
        r_mean_12 = float(np.mean(recent_history[-12:]))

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
