"""
modules/demand.py
-----------------
Water demand calculation module.
Formula: Daily Water Demand = Number of Occupants * Daily Per-Capita Consumption
"""

from typing import Dict, List, Any

DAYS_IN_MONTH = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]


def calculate_water_demand(
    occupants: int,
    daily_per_capita_litres: float = 135.0,
) -> Dict[str, Any]:
    """
    Calculate daily, monthly, and annual water demand.
    Default per-capita consumption is 135 L/person/day (BIS IS 1172).
    """
    if occupants <= 0:
        raise ValueError("Number of occupants must be at least 1.")
    if daily_per_capita_litres <= 0:
        raise ValueError("Daily consumption per person must be greater than 0 litres.")

    daily_demand = float(occupants) * float(daily_per_capita_litres)
    monthly_demands: List[float] = [round(daily_demand * d, 2) for d in DAYS_IN_MONTH]
    annual_demand = round(sum(monthly_demands), 2)

    return {
        "occupants": int(occupants),
        "daily_per_capita_litres": round(float(daily_per_capita_litres), 2),
        "daily_demand_litres": round(daily_demand, 2),
        "monthly_average_demand_litres": round(annual_demand / 12.0, 2),
        "monthly_demands_litres": monthly_demands,
        "annual_demand_litres": annual_demand,
    }
