"""
simulation_engine.py
--------------------
Hydrological water balance engine and intelligent rule-based advisory
for Rainwater Harvesting (RWH) and Demand Management systems.
Conforms to Bureau of Indian Standards (BIS 15797:2008 & SP 35)
and Central Ground Water Board (CGWB) guidelines.
"""

from typing import Dict, List, Any
import numpy as np

# Standard runoff coefficients by catchment roof material (BIS 15797)
RUNOFF_COEFFICIENTS = {
    "Concrete / RCC Slab": 0.85,
    "Galvanized Metal Sheet": 0.90,
    "Clay / Concrete Tiles": 0.75,
    "Asbestos / Other": 0.70,
    "Brick Paved / Terracotta": 0.65
}

# Standard days in month for non-leap and regular simulation year
DAYS_IN_MONTH = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December"
]

# Estimated local tanker / municipal water commercial replacement cost in India
# Default tanker cost: Rs. 150 per 1,000 Litres (Rs. 0.15 / Litre)
DEFAULT_TANKER_COST_PER_1000L = 150.0
AVERAGE_WATER_COST_PER_LITRE_INR = 0.15  # Rs. 150 per 1000 Litres


def calculate_optimal_tank_capacity(
    monthly_rainfall: List[float],
    roof_area: float,
    runoff_coefficient: float,
    num_users: int,
    daily_requirement: float
) -> float:
    """
    Computes optimal storage tank capacity using a dual approach:
    1. Rippl Cumulative Mass Curve / Volumetric Sweep: finding the knee of the storage vs. yield curve.
    2. Dry Period Demand Method: sizing storage to buffer critical dry spells.
    Rounds to standard commercially available tank sizes (e.g. Sintex/Plasto ratings).
    """
    monthly_harvest = [
        round(r * roof_area * runoff_coefficient, 1) for r in monthly_rainfall
    ]
    monthly_demand = [
        round(num_users * daily_requirement * days, 1) for days in DAYS_IN_MONTH
    ]

    total_harvest = sum(monthly_harvest)
    total_demand = sum(monthly_demand)

    # 1. Mass curve simulation across candidate tank sizes
    candidate_sizes = [
        1000, 1500, 2000, 3000, 4000, 5000, 7500, 10000,
        15000, 20000, 25000, 30000, 40000, 50000, 75000, 100000
    ]

    best_size = candidate_sizes[0]
    previous_yield = 0.0

    for size in candidate_sizes:
        # Simulate annual water supplied at this tank capacity
        storage = 0.0
        supplied = 0.0
        for h, d in zip(monthly_harvest, monthly_demand):
            avail = storage + h
            if avail >= d:
                supplied += d
                rem = avail - d
                storage = min(float(size), rem)
            else:
                supplied += avail
                storage = 0.0

        # Marginal gain check: diminishing returns
        marginal_gain = (supplied - previous_yield) / max(1.0, total_demand)
        previous_yield = supplied

        # If marginal gain drops below 1.5% and reliability reaches reasonable capture, lock optimal
        if supplied >= min(total_harvest * 0.85, total_demand * 0.85) or marginal_gain < 0.015:
            best_size = size
            break
        best_size = size

    # 2. Dry period check: 30-45 days buffer for the given household/facility
    daily_total_demand = num_users * daily_requirement
    dry_spell_buffer = daily_total_demand * 25  # 25 days baseline storage

    # Optimal recommendation balances catchment yield and physical feasibility
    recommended = max(best_size, dry_spell_buffer)

    # Snap to standard commercial sizes
    for s in candidate_sizes:
        if s >= recommended:
            return float(s)

    return float(candidate_sizes[-1])


def generate_recommendations(
    simulation_results: Dict[str, Any],
    tank_capacity: float,
    optimal_tank: float,
    roof_area: float,
    num_users: int,
    daily_requirement: float
) -> List[Dict[str, Any]]:
    """
    Generates intelligent, actionable rule-based conservation and engineering
    recommendations based on simulated water balance.
    """
    recs = []

    harvest = simulation_results["total_annual_harvest"]
    demand = simulation_results["total_annual_demand"]
    overflow = simulation_results["total_overflow"]
    deficit = simulation_results["total_deficit"]
    security_pct = simulation_results["water_security_pct"]
    overflow_pct = (overflow / harvest * 100) if harvest > 0 else 0

    # 1. Tank Sizing Advisory
    capacity_ratio = tank_capacity / max(1.0, optimal_tank)
    if overflow > 0 or tank_capacity < optimal_tank:
        projected_security = min(100.0, security_pct + min(25.0, (overflow / max(1.0, demand)) * 100.0))
        security_gain = max(0.0, round(projected_security - security_pct, 1))
        extra_needed = max(0, int(optimal_tank - tank_capacity))
        recs.append({
            "category": "Storage Tank Sizing",
            "type": "warning",
            "icon": "fas fa-exclamation-triangle",
            "title": "Storage Tank Upgrade Recommended" if tank_capacity < optimal_tank else "Monsoon Spill Overflow Detected",
            "summary": (
                f"Current tank ({int(tank_capacity):,} L) vs. mass-curve optimal ({int(optimal_tank):,} L): "
                f"{int(overflow):,} L ({overflow_pct:.1f}% of harvest) spills as overflow."
            ),
            "details": (
                f"Based on hydrological mass-curve analysis, an optimal tank capacity of {int(optimal_tank):,} L is recommended. "
                f"{'Adding ' + f'{extra_needed:,} L of modular storage ' if extra_needed > 0 else 'Routing excess spill or expanding storage '} "
                f"can raise rainwater security by +{security_gain:.1f}% (from {security_pct:.1f}% to {projected_security:.1f}%)."
            ),
            "priority": "High"
        })
    elif 0.65 <= capacity_ratio <= 1.35:
        recs.append({
            "category": "Storage Tank Sizing",
            "type": "success",
            "icon": "fas fa-check-circle",
            "title": "Optimal Tank Capacity Configuration",
            "summary": f"Your existing tank ({int(tank_capacity):,} L) is well-matched to your catchment yield.",
            "details": (
                f"Your tank size operates near the theoretical optimum of {int(optimal_tank):,} L. "
                f"The system achieves a balanced storage-to-drawdown cycle throughout the monsoon with minimal excessive capital dead-storage."
            ),
            "priority": "Medium"
        })
    else:
        recs.append({
            "category": "Storage Tank Sizing",
            "type": "info",
            "icon": "fas fa-info-circle",
            "title": "Tank Sized for Extended Dry-Spell Carryover",
            "summary": f"Existing tank ({int(tank_capacity):,} L) is larger than the single-season optimal sizing ({int(optimal_tank):,} L).",
            "details": (
                "Your tank provides long multi-month storage resilience. Ensure regular periodic silt cleaning "
                "and maintain chlorination/UV disinfection to prevent bacterial growth or stagnant bio-film in prolonged storage."
            ),
            "priority": "Low"
        })

    # 2. Artificial Aquifer / Groundwater Recharge Recommendation
    if overflow > 15000 or overflow_pct > 18.0:
        # Calculate pit dimensions based on overflow volume
        pit_depth = 2.5
        pit_side = round(np.sqrt(min(20.0, max(2.5, overflow / 12000))), 1)
        recs.append({
            "category": "Groundwater Recharge",
            "type": "primary",
            "icon": "fas fa-water",
            "title": "Construct Artificial Aquifer Recharge Pit / Borewell Recharging",
            "summary": f"{int(overflow):,} Litres of monsoon surplus overflow can replenish your local groundwater table.",
            "details": (
                f"Instead of letting excess monsoon overflow discharge into stormwater drains, route tank overflow "
                f"into a gravel-sand percolation recharge pit ({pit_side}m × {pit_side}m × {pit_depth}m deep) "
                f"or through a V-wire screened injection recharge shaft to an existing open well or borewell. "
                "This prevents local waterlogging, raises the local borewell water table, and satisfies municipal rainwater harvesting bylaws."
            ),
            "priority": "High"
        })
    else:
        recs.append({
            "category": "Groundwater Recharge",
            "type": "secondary",
            "icon": "fas fa-seedling",
            "title": "Garden Percolation & Bio-Swale Infiltration",
            "summary": f"Overflow volume is low ({int(overflow):,} L). Direct surplus into landscaped soakaways.",
            "details": (
                "Install a simple gravel trench or perforated infiltration pipe discharging into your garden beds or lawn. "
                "This naturally recharges topsoil moisture without needing deep civil excavation."
            ),
            "priority": "Low"
        })

    # 3. Dry Season Demand Management & Deficit Mitigation
    monthly_rows = simulation_results["monthly_results"]
    deficit_months = [row["month_name"] for row in monthly_rows if row["deficit_L"] > 0]

    if deficit > 0:
        greywater_saving = int(num_users * daily_requirement * 0.35 * 365)
        aerator_saving = int(num_users * max(0.0, daily_requirement - 90.0) * 365)
        recs.append({
            "category": "Water Demand Management",
            "type": "warning",
            "icon": "fas fa-tint-slash",
            "title": f"Dry-Season Deficit Mitigation ({len(deficit_months)} Shortage Months)",
            "summary": (
                f"Shortage months: {', '.join(deficit_months)}. "
                f"Total annual deficit of {int(deficit):,} L requires demand-side conservation."
            ),
            "details": (
                f"1. Greywater Recycling: Reusing treated bath/washbasin water for flushing and landscaping reduces demand by 35%, "
                f"saving ~{greywater_saving:,} L/year.\n"
                f"2. Low-Flow Aerators & Dual-Flush: Installing 6 L/min aerators lowers per-capita baseline toward ~90 L/day"
                f"{f' (saving ~{aerator_saving:,} L/year)' if aerator_saving > 0 else ''}, cutting dry-season deficit."
            ),
            "priority": "High"
        })
    else:
        recs.append({
            "category": "Water Demand Management",
            "type": "success",
            "icon": "fas fa-trophy",
            "title": "100% Net Zero Rainwater Sufficiency Achieved",
            "summary": "Projected rainwater harvesting fully covers annual water consumption requirements!",
            "details": (
                "Your roof catchment and storage capacity meet 100% of the simulated water demand. "
                "Ensure proper filtration and disinfection for complete household water independence."
            ),
            "priority": "Medium"
        })

    # 4. Filtration & Water Quality Assurance
    first_flush_L = round(roof_area * 1.5, 1)
    recs.append({
        "category": "Filtration & Quality",
        "type": "info",
        "icon": "fas fa-filter",
        "title": "First-Flush Diverter & Multi-Stage Filtration Protocol",
        "summary": f"Bypass {first_flush_L:,.1f} L per rainfall event ({int(roof_area):,} m² × 1.5 mm) before tank storage.",
        "details": (
            f"1. First-Flush Separation: Size your diverter chamber to discard {first_flush_L:,.1f} L (rooftop area {roof_area:,.1f} m² × 1.5 mm) "
            f"of initial runoff per storm to flush away dust, leaves, and bird droppings.\n"
            f"2. Dual-Stage Filter: Install a 100-micron stainless-steel mesh screen followed by a sand-gravel-activated carbon filter.\n"
            f"3. Disinfection: Maintain 0.5–1.0 mg/L food-grade chlorination or inline UV treatment for safe domestic reuse."
        ),
        "priority": "Medium"
    })

    return recs


def run_simulation(
    monthly_rainfall: List[float],
    roof_area: float,
    roof_material: str,
    runoff_coefficient: float,
    num_users: int,
    daily_requirement: float,
    tank_capacity: float,
    initial_storage: float = 0.0,
    tanker_cost_per_1000l: float = DEFAULT_TANKER_COST_PER_1000L
) -> Dict[str, Any]:
    """
    Executes a 12-month continuous water balance simulation.
    Yields monthly supply, demand, tank storage levels, overflow spills, deficits,
    days of autonomy (Peak Storage / Daily Demand), and tanker-based financial savings.
    """
    roof_area = float(roof_area)
    runoff_coefficient = float(runoff_coefficient)
    num_users = int(num_users)
    daily_requirement = float(daily_requirement)
    tank_capacity = float(tank_capacity)
    tanker_cost_per_1000l = float(tanker_cost_per_1000l)
    current_storage = min(tank_capacity, float(initial_storage))

    monthly_results = []
    total_harvest = 0.0
    total_demand = 0.0
    total_overflow = 0.0
    total_deficit = 0.0
    total_supplied = 0.0

    for i in range(12):
        month_name = MONTH_NAMES[i]
        days = DAYS_IN_MONTH[i]
        r_mm = float(monthly_rainfall[i])

        # 1 mm on 1 m^2 = 1 Litre
        harvested = r_mm * roof_area * runoff_coefficient
        demand = num_users * daily_requirement * days

        start_storage = current_storage
        available = start_storage + harvested

        if available >= demand:
            supplied = demand
            deficit = 0.0
            remaining = available - demand
            if remaining > tank_capacity:
                overflow = remaining - tank_capacity
                end_storage = tank_capacity
            else:
                overflow = 0.0
                end_storage = remaining
        else:
            supplied = available
            deficit = demand - available
            overflow = 0.0
            end_storage = 0.0

        current_storage = end_storage

        total_harvest += harvested
        total_demand += demand
        total_overflow += overflow
        total_deficit += deficit
        total_supplied += supplied

        if deficit > 0:
            period_status = "Shortage / Deficit Period"
        elif harvested > demand:
            period_status = "Surplus Period"
        else:
            period_status = "Balanced"

        monthly_results.append({
            "month_index": i + 1,
            "month_name": month_name,
            "days": days,
            "rainfall_mm": round(r_mm, 1),
            "harvest_L": round(harvested, 1),
            "demand_L": round(demand, 1),
            "initial_storage_L": round(start_storage, 1),
            "supplied_L": round(supplied, 1),
            "deficit_L": round(deficit, 1),
            "overflow_L": round(overflow, 1),
            "final_storage_L": round(end_storage, 1),
            "period_status": period_status,
        })

    net_balance = total_harvest - total_demand
    water_security_pct = (total_supplied / total_demand * 100.0) if total_demand > 0 else 0.0
    water_security_pct = min(100.0, max(0.0, water_security_pct))

    optimal_tank = calculate_optimal_tank_capacity(
        monthly_rainfall, roof_area, runoff_coefficient, num_users, daily_requirement
    )

    # 1. Days of Autonomy Calculation:
    # How many days the peak stored tank water can sustain the users without rain (Peak Tank Storage / Daily Demand)
    peak_tank_storage = max([row["final_storage_L"] for row in monthly_results] + [0.0])
    daily_total_demand = num_users * daily_requirement
    days_of_autonomy = round(peak_tank_storage / daily_total_demand, 1) if daily_total_demand > 0 else 0.0

    # 2. Financial Savings Estimator:
    # Based on total usable harvested water (Total Harvest minus Overflow)
    usable_harvest_L = max(0.0, total_harvest - total_overflow)
    cost_per_litre = tanker_cost_per_1000l / 1000.0
    estimated_annual_savings_inr = round(usable_harvest_L * cost_per_litre, 2)

    summary_data = {
        "annual_rainfall_forecast": round(sum(monthly_rainfall), 1),
        "total_annual_harvest": round(total_harvest, 1),
        "total_annual_demand": round(total_demand, 1),
        "net_balance": round(net_balance, 1),
        "total_overflow": round(total_overflow, 1),
        "total_deficit": round(total_deficit, 1),
        "total_supplied": round(total_supplied, 1),
        "water_security_pct": round(water_security_pct, 1),
        "optimal_tank_capacity": round(optimal_tank, 1),
        "days_of_autonomy": days_of_autonomy,
        "peak_tank_storage_L": round(peak_tank_storage, 1),
        "daily_total_demand_L": round(daily_total_demand, 1),
        "usable_harvest_L": round(usable_harvest_L, 1),
        "tanker_cost_per_1000l": round(tanker_cost_per_1000l, 2),
        "estimated_annual_savings_inr": estimated_annual_savings_inr,
        "monthly_results": monthly_results
    }

    # Generate rule-based recommendations
    recommendations = generate_recommendations(
        summary_data, tank_capacity, optimal_tank, roof_area, num_users, daily_requirement
    )
    summary_data["recommendations"] = recommendations

    return summary_data
