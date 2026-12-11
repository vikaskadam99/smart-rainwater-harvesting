"""
modules/tank_simulation.py
--------------------------
Time-based daily tank water balance simulation and practical recommendation generator.
Strictly enforces: 0 <= Tank Storage <= Tank Capacity.
"""

from typing import Dict, List, Any

DAYS_IN_MONTH = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December"
]


def simulate_daily_tank_balance(
    daily_inflows_litres: List[float],
    daily_demand_litres: float,
    tank_capacity_litres: float,
    initial_storage_litres: float = 0.0,
) -> Dict[str, Any]:
    """
    Simulate day-by-day tank water balance using exact equations:
      Available Water = Previous Storage + Rainwater Inflow
      Actual Storage  = min(Tank Capacity, Available Water)
      Overflow        = max(0, Available Water - Tank Capacity)
      Water Used      = min(Actual Storage, Daily Demand)
      Ending Storage  = Actual Storage - Water Used
      Unmet Demand    = Daily Demand - Water Used
    """
    if tank_capacity_litres < 0:
        raise ValueError("Tank capacity cannot be negative.")
    if daily_demand_litres < 0:
        raise ValueError("Daily demand cannot be negative.")

    # Clamp initial storage to [0, tank_capacity]
    previous_storage = min(float(tank_capacity_litres), max(0.0, float(initial_storage_litres)))

    daily_records = []
    total_overflow = 0.0
    total_used = 0.0
    total_unmet = 0.0
    peak_storage = previous_storage
    shortage_days = 0

    for day_idx, inflow in enumerate(daily_inflows_litres, start=1):
        inflow_val = max(0.0, float(inflow))
        available_water = previous_storage + inflow_val
        actual_storage = min(float(tank_capacity_litres), available_water)
        overflow = max(0.0, available_water - float(tank_capacity_litres))
        water_used = min(actual_storage, float(daily_demand_litres))
        ending_storage = actual_storage - water_used
        unmet_demand = float(daily_demand_litres) - water_used

        # Safety bounds check
        ending_storage = min(float(tank_capacity_litres), max(0.0, ending_storage))

        if actual_storage > peak_storage:
            peak_storage = actual_storage
        if unmet_demand > 0.01:
            shortage_days += 1

        total_overflow += overflow
        total_used += water_used
        total_unmet += unmet_demand

        daily_records.append({
            "day": day_idx,
            "inflow_litres": round(inflow_val, 2),
            "available_litres": round(available_water, 2),
            "actual_storage_litres": round(actual_storage, 2),
            "overflow_litres": round(overflow, 2),
            "water_used_litres": round(water_used, 2),
            "ending_storage_litres": round(ending_storage, 2),
            "unmet_demand_litres": round(unmet_demand, 2),
        })
        previous_storage = ending_storage

    # Aggregate into 12 monthly trends (assuming 365-day year when len == 365)
    monthly_trends = []
    cursor = 0
    for m_idx, days_count in enumerate(DAYS_IN_MONTH):
        chunk = daily_records[cursor:cursor + days_count]
        cursor += days_count
        if not chunk:
            break
        m_inflow = sum(r["inflow_litres"] for r in chunk)
        m_used = sum(r["water_used_litres"] for r in chunk)
        m_overflow = sum(r["overflow_litres"] for r in chunk)
        m_unmet = sum(r["unmet_demand_litres"] for r in chunk)
        m_end_storage = chunk[-1]["ending_storage_litres"]
        m_demand = daily_demand_litres * len(chunk)

        monthly_trends.append({
            "month_index": m_idx + 1,
            "month_name": MONTH_NAMES[m_idx],
            "inflow_litres": round(m_inflow, 1),
            "demand_litres": round(m_demand, 1),
            "water_used_litres": round(m_used, 1),
            "overflow_litres": round(m_overflow, 1),
            "unmet_demand_litres": round(m_unmet, 1),
            "ending_storage_litres": round(m_end_storage, 1),
        })

    estimated_days_available = round(peak_storage / daily_demand_litres, 1) if daily_demand_litres > 0 else 0.0

    recommendations = generate_practical_recommendations(
        tank_capacity=tank_capacity_litres,
        peak_storage=peak_storage,
        total_overflow=total_overflow,
        total_unmet=total_unmet,
        shortage_days=shortage_days,
        daily_demand=daily_demand_litres,
        monthly_trends=monthly_trends,
    )

    return {
        "final_storage_litres": round(previous_storage, 2),
        "peak_storage_litres": round(peak_storage, 2),
        "total_overflow_litres": round(total_overflow, 2),
        "total_water_used_litres": round(total_used, 2),
        "total_unmet_demand_litres": round(total_unmet, 2),
        "municipal_backup_litres": round(total_unmet, 2),
        "shortage_days": shortage_days,
        "estimated_days_available": estimated_days_available,
        "monthly_trends": monthly_trends,
        "daily_records": daily_records,
        "recommendations": recommendations,
    }


def expand_monthly_to_daily_inflows(monthly_net_litres: List[float]) -> List[float]:
    """Distribute monthly net harvestable water across each month's days for daily balance simulation."""
    daily_inflows: List[float] = []
    for m_litres, days_count in zip(monthly_net_litres, DAYS_IN_MONTH):
        daily_val = max(0.0, float(m_litres)) / float(days_count)
        daily_inflows.extend([daily_val] * days_count)
    return daily_inflows


def generate_practical_recommendations(
    tank_capacity: float,
    peak_storage: float,
    total_overflow: float,
    total_unmet: float,
    shortage_days: int,
    daily_demand: float,
    monthly_trends: List[Dict[str, Any]],
) -> List[Dict[str, str]]:
    """Generate practical, data-backed recommendations without unsupported assumptions."""
    recs = []
    overflow_months = [m["month_name"] for m in monthly_trends if m["overflow_litres"] > 0]
    shortage_months = [m["month_name"] for m in monthly_trends if m["unmet_demand_litres"] > 0]

    # 1. Tank capacity sufficiency
    if total_overflow > 0 and total_unmet > 0:
        suggested_extra = min(total_overflow, total_unmet)
        recs.append({
            "title": "Tank Capacity Insufficient for Peak Capture",
            "category": "Storage Sizing",
            "severity": "warning",
            "detail": (
                f"Your {int(tank_capacity):,} L tank overflows by {int(total_overflow):,} L during "
                f"{', '.join(overflow_months[:4]) or 'wet months'}, while experiencing {int(total_unmet):,} L "
                f"of unmet demand. Expanding storage by ~{int(suggested_extra):,} L can directly reduce both waste and shortages."
            ),
        })
    elif total_overflow == 0 and peak_storage < tank_capacity * 0.75:
        recs.append({
            "title": "Tank Capacity is Sufficient for Current Catchment",
            "category": "Storage Sizing",
            "severity": "success",
            "detail": (
                f"Peak simulated storage reached {int(peak_storage):,} L out of {int(tank_capacity):,} L capacity "
                f"with zero overflow, confirming existing storage is adequate for the forecasted inflow."
            ),
        })
    else:
        recs.append({
            "title": "Balanced Storage Utilization",
            "category": "Storage Sizing",
            "severity": "info",
            "detail": (
                f"Tank reaches {int(peak_storage):,} L peak storage. Overflow ({int(total_overflow):,} L) "
                f"can be routed to a groundwater recharge pit."
            ),
        })

    # 2. Overflow months
    if overflow_months:
        recs.append({
            "title": f"Potential Overflow Months ({len(overflow_months)} Months)",
            "category": "Overflow Management",
            "severity": "info",
            "detail": (
                f"Expected overflow occurs in: {', '.join(overflow_months)}. "
                f"Connect the tank overflow pipe to a percolation recharge pit or borewell recharge filter."
            ),
        })

    # 3. Shortage months & municipal backup
    if shortage_months:
        recs.append({
            "title": f"Water Shortage Periods ({shortage_days} Days Across {len(shortage_months)} Months)",
            "category": "Municipal Backup",
            "severity": "warning",
            "detail": (
                f"Shortages occur in: {', '.join(shortage_months)}. "
                f"Estimated municipal/tanker backup water required is {int(total_unmet):,} L/year "
                f"({int(daily_demand):,} L/day during dry spells)."
            ),
        })
    else:
        recs.append({
            "title": "No Municipal Backup Required",
            "category": "Municipal Backup",
            "severity": "success",
            "detail": "Simulated harvested rainwater meets 100% of daily water demand across the entire period.",
        })

    # 4. Conservation measures
    recs.append({
        "title": "Suggested Water Conservation Measures",
        "category": "Demand Management",
        "severity": "info",
        "detail": (
            "1. Install first-flush diverters and dual-stage sand/mesh filters to maintain water quality.\n"
            "2. Use low-flow aerators and dual-flush cisterns to lower per-capita demand.\n"
            "3. Reuse treated greywater for gardening and flushing during dry months."
        ),
    })

    return recs
