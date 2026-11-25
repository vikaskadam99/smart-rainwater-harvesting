"""
generate_data.py
----------------
Generates realistic 10+ year monthly rainfall records (2013-2024, 12 years = 144 months per location)
based on Indian Meteorological Department (IMD) climatological patterns for major Indian regions/districts:
  - Belagavi / Chikodi (North Karnataka)
  - Bengaluru (South Karnataka)
  - Pune (Maharashtra)
  - Chennai (Tamil Nadu)
  - Mumbai (Konkan Maharashtra)
  - Hyderabad (Telangana)
  - Jaipur (Rajasthan)

Each region has distinct seasonal dynamics, monsoon onset, retreating monsoon peaks,
and realistic inter-annual variability (e.g., El Niño/La Niña years, localized anomalies).
"""

import os
import numpy as np
import pandas as pd

# Climatological monthly mean baseline rainfall (mm) for Jan-Dec (1-12)
CLIMATOLOGICAL_PROFILES = {
    "Belagavi / Chikodi": {
        "state": "Karnataka",
        "description": "Northern transition & Krishna basin zone with strong southwest monsoon",
        "monthly_means": [2.5, 3.8, 12.0, 36.5, 68.0, 142.0, 248.0, 178.0, 118.0, 84.0, 26.0, 6.5],
        "std_dev_scale": 0.22,
        "base_annual": 1025.3
    },
    "Bengaluru": {
        "state": "Karnataka",
        "description": "South interior plateau with distinct pre-monsoon and retreating monsoon peaks",
        "monthly_means": [2.8, 7.2, 18.5, 48.0, 115.0, 86.0, 112.0, 145.0, 208.0, 172.0, 64.0, 16.0],
        "std_dev_scale": 0.25,
        "base_annual": 994.5
    },
    "Pune": {
        "state": "Maharashtra",
        "description": "Deccan leeward zone with heavy July-August southwest monsoon showers",
        "monthly_means": [1.5, 1.2, 4.5, 15.0, 28.0, 138.0, 215.0, 162.0, 132.0, 68.0, 18.0, 4.0],
        "std_dev_scale": 0.24,
        "base_annual": 787.2
    },
    "Chennai": {
        "state": "Tamil Nadu",
        "description": "Coromandel coast dominated by intense Oct-Dec Northeast Monsoon",
        "monthly_means": [22.0, 6.5, 4.0, 14.5, 42.0, 64.0, 115.0, 142.0, 138.0, 305.0, 395.0, 175.0],
        "std_dev_scale": 0.28,
        "base_annual": 1423.0
    },
    "Mumbai": {
        "state": "Maharashtra",
        "description": "West coast Konkan belt with intense tropical southwest monsoon downpours",
        "monthly_means": [0.5, 0.3, 0.2, 1.5, 12.5, 510.0, 840.0, 580.0, 340.0, 82.0, 8.5, 1.2],
        "std_dev_scale": 0.20,
        "base_annual": 2376.7
    },
    "Hyderabad": {
        "state": "Telangana",
        "description": "Semi-arid Deccan plateau with July-September monsoon peaks",
        "monthly_means": [3.2, 5.0, 11.5, 22.0, 38.0, 112.0, 178.0, 192.0, 158.0, 96.0, 24.0, 5.5],
        "std_dev_scale": 0.23,
        "base_annual": 845.2
    },
    "Jaipur": {
        "state": "Rajasthan",
        "description": "Arid to semi-arid climate with concentrated July-August rainfall",
        "monthly_means": [6.5, 8.2, 5.0, 7.5, 18.0, 58.0, 198.0, 214.0, 72.0, 14.0, 4.5, 3.5],
        "std_dev_scale": 0.26,
        "base_annual": 609.2
    }
}

# Multi-year climate oscillation factors (El Niño dry anomalies, La Niña wet anomalies)
ANNUAL_CLIMATE_FACTORS = {
    2013: 1.08,  # Good monsoon year
    2014: 0.88,  # Deficit monsoon (moderate El Niño)
    2015: 0.86,  # Severe El Niño drought year across subcontinent
    2016: 0.97,  # Normal recovery
    2017: 0.95,  # Slightly below normal
    2018: 0.91,  # Dry year in central & southern peninsula
    2019: 1.12,  # Strong late-monsoon excess floods
    2020: 1.10,  # La Niña active, above-average rains
    2021: 1.05,  # Extended monsoon
    2022: 1.07,  # Excess autumn rains
    2023: 0.94,  # Moderate El Niño onset
    2024: 1.06   # Above-normal monsoon recovery
}


def generate_rainfall_dataset(start_year=2013, end_year=2024, random_seed=42):
    """
    Synthesize high-fidelity historical monthly rainfall data with realistic
    monsoonal dynamics and inter-annual noise.
    """
    np.random.seed(random_seed)
    records = []

    for region, profile in CLIMATOLOGICAL_PROFILES.items():
        base_means = profile["monthly_means"]
        noise_scale = profile["std_dev_scale"]

        for year in range(start_year, end_year + 1):
            climate_factor = ANNUAL_CLIMATE_FACTORS.get(year, 1.0)

            for month_idx in range(12):
                month = month_idx + 1
                base_val = base_means[month_idx]

                # Seasonal standard deviation
                sigma = max(1.5, base_val * noise_scale)

                # Add lognormal / gamma-like positive noise to mimic precipitation distribution
                noise = np.random.normal(loc=0.0, scale=sigma)
                rainfall = (base_val * climate_factor) + noise

                # Rainfall cannot be negative; dry months frequently drop to near zero
                if base_val < 5.0 and rainfall < 1.0:
                    rainfall = max(0.0, np.random.choice([0.0, 0.4, 1.2, 2.5], p=[0.5, 0.25, 0.15, 0.1]))
                else:
                    rainfall = max(0.0, rainfall)

                rainfall = round(float(rainfall), 1)

                records.append({
                    "region": region,
                    "state": profile["state"],
                    "year": year,
                    "month": month,
                    "rainfall_mm": rainfall
                })

    df = pd.DataFrame(records)
    return df


def main():
    os.makedirs("data", exist_ok=True)
    df = generate_rainfall_dataset()
    output_path = os.path.join("data", "rainfall_data.csv")
    df.to_csv(output_path, index=False)
    print(f"Generated {len(df)} rainfall records across {df['region'].nunique()} regions.")
    print(f"Dataset successfully saved to: {output_path}")

    # Summary table
    summary = df.groupby(["region", "year"])["rainfall_mm"].sum().unstack()
    print("\nSample Annual Rainfall Totals (mm):")
    print(summary.iloc[:, -5:].round(1))


if __name__ == "__main__":
    main()
