"""
modules/harvesting.py
---------------------
Rainwater harvesting potential calculations with runoff coefficients
and adjustable collection/first-flush/filtration loss percentage.
"""

from typing import Dict, List, Any

# Runoff coefficients per project specification
PROJECT_RUNOFF_COEFFICIENTS: Dict[str, float] = {
    "Concrete roof": 0.80,
    "Tile roof": 0.75,
    "Metal roof": 0.90,
    "Other roof": 0.70,
}


def get_runoff_coefficient(roof_material: str) -> float:
    """Return the runoff coefficient for a given roof material."""
    return PROJECT_RUNOFF_COEFFICIENTS.get(roof_material, 0.70)


def calculate_harvesting_potential(
    monthly_rainfall_mm: List[float],
    roof_area_m2: float,
    roof_material: str,
    loss_percentage: float = 10.0,
) -> Dict[str, Any]:
    """
    Calculate gross and net harvestable water using:
      Harvested Water (litres) = Rainfall (mm) * Roof Area (m^2) * Runoff Coefficient
      Net Harvestable (litres) = Gross Harvest * (1 - loss_percentage / 100)
    """
    if roof_area_m2 <= 0:
        raise ValueError("Roof area must be greater than 0 m².")
    if not (0.0 <= loss_percentage <= 50.0):
        raise ValueError("Loss percentage must be between 0% and 50%.")

    coeff = get_runoff_coefficient(roof_material)
    retention_factor = 1.0 - (loss_percentage / 100.0)

    monthly_gross = []
    monthly_net = []
    for r_mm in monthly_rainfall_mm:
        r_val = max(0.0, float(r_mm))
        gross_l = r_val * roof_area_m2 * coeff
        net_l = gross_l * retention_factor
        monthly_gross.append(round(gross_l, 2))
        monthly_net.append(round(net_l, 2))

    return {
        "runoff_coefficient": coeff,
        "loss_percentage": round(loss_percentage, 1),
        "total_rainfall_mm": round(sum(max(0.0, float(r)) for r in monthly_rainfall_mm), 2),
        "gross_annual_litres": round(sum(monthly_gross), 2),
        "net_annual_litres": round(sum(monthly_net), 2),
        "monthly_gross_litres": monthly_gross,
        "monthly_net_litres": monthly_net,
    }
