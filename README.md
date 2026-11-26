# Smart Rainwater Harvesting and Water Demand Management System
### *Using Data Analytics and Predictive Machine Learning Modelling*

An engineering-grade, production-ready web application designed for engineering mini-projects, environmental water resource planning, and domestic/institutional rainwater harvesting (RWH) assessment.

---

## 1. System Overview & Key Features

This system integrates climatological time-series forecasting with continuous hydrological water balance modelling conforming to:
- **Bureau of Indian Standards (BIS 15797:2008 & SP 35)** — *Roof Top Rainwater Harvesting Guidelines*
- **BIS IS 1172:1993** — *Basic Requirements for Water Supply, Drainage and Sanitation (135 L/capita/day standard)*
- **Central Ground Water Board (CGWB)** — *Artificial Recharge to Groundwater Manual*

### Core Capabilities:
1. **Location-Specific Climatology:** Pre-configured with 10+ years of monthly precipitation records across diverse Indian meteorological zones:
   - **Belagavi / Chikodi (North Karnataka)** — Krishna basin sub-humid monsoonal zone.
   - **Bengaluru (South Karnataka)** — High-altitude plateau with bimodal pre-monsoon & retreating monsoon peaks.
   - **Pune (Maharashtra)** — Leeward Western Ghats Deccan zone.
   - **Chennai (Tamil Nadu)** — Coromandel coastal zone dominated by Northeast Monsoon (Oct–Dec).
   - **Mumbai (Konkan Maharashtra)** — High-intensity tropical coastal monsoon downpours.
   - **Hyderabad (Telangana)** — Semi-arid Deccan plateau.
   - **Jaipur (Rajasthan)** — Semi-arid / arid zone with short, intense July–August showers.
2. **Predictive Machine Learning Pipeline:** `RandomForestRegressor` model with cyclical trigonometric transforms ($\sin, \cos$), multi-period autoregressive lags ($t-1, t-2, t-3, t-12$), and rolling window statistics ($3$-month, $12$-month means and standard deviations) for recursive 12-month precipitation forecasting.
3. **Continuous 12-Month Water Balance Simulation:** Month-by-month accounting of catchment harvest, domestic demand, storage dynamics, overflow spills, and dry-period deficits.
4. **Intelligent Rule-Based Engineering Advisory:**
   - Optimal storage tank sizing via Mass Curve / Volumetric Sweep and dry-spell buffering.
   - Artificial aquifer recharge pit design (dimensions, grading layers, borewell injection shafts) when overflow exceeds threshold.
   - Demand-side management recommendations (greywater recycling, low-flow aerators, water rationing).
   - Multi-stage filtration specifications (first-flush diversion, dual-mesh, sand-carbon bed, chlorination).
5. **Interactive Responsive Dashboard UI:**
   - 6 Key Performance Indicator (KPI) metric cards.
   - 3 Interactive Chart.js visualizations (Grouped Bar Supply vs. Demand, Area Storage Ledger & Spill Profile, Line Historical vs. 12-Month Forecast).
   - 12-Month Detailed Ledger Table with status pills.
   - Scenario History & Comparison table with direct CSV report export.

---

## 2. Mathematical Logic & Governing Formulas

### 2.1 Catchment Yield Formula
$$\text{Harvested Water (Litres)} = R \times A \times C$$
Where:
- $R$ = Monthly rainfall in millimeters ($\text{mm}$). Note that $1\text{ mm}$ over $1\text{ m}^2 = 1\text{ Litre}$ ($10^{-3}\text{ m} \times 1\text{ m}^2 = 10^{-3}\text{ m}^3 = 1\text{ Litre}$).
- $A$ = Effective horizontal rooftop catchment area in square metres ($\text{m}^2$).
- $C$ = Catchment Runoff Coefficient:
  - **Concrete / RCC Slab:** $C = 0.85$
  - **Galvanized Metal Sheet:** $C = 0.90$
  - **Clay / Concrete Tiles:** $C = 0.75$
  - **Brick Paved / Terracotta:** $C = 0.60$

### 2.2 Monthly Demand Formula
$$\text{Monthly Demand (Litres)} = N \times D \times \text{Days in Month}$$
Where:
- $N$ = Number of inhabitants / users.
- $D$ = Daily water demand per person ($135\text{ L/day}$ per BIS standard, or custom institutional rate).
- $\text{Days in Month} \in \{31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31\}$.

### 2.3 Continuous Water Balance Model
For each month $m \in \{1, \dots, 12\}$:
$$W_{\text{available}} = S_{m-1} + \text{Harvest}_m$$

$$\text{If } W_{\text{available}} \ge \text{Demand}_m:$$
$$\text{Supplied}_m = \text{Demand}_m$$
$$\text{Deficit}_m = 0$$
$$\text{Residual} = W_{\text{available}} - \text{Demand}_m$$
$$\text{If } \text{Residual} > \text{Tank Capacity}:$$
$$\text{Overflow}_m = \text{Residual} - \text{Tank Capacity}$$
$$S_m = \text{Tank Capacity}$$
$$\text{Else: } \text{Overflow}_m = 0, \quad S_m = \text{Residual}$$

$$\text{Else } (W_{\text{available}} < \text{Demand}_m):$$
$$\text{Supplied}_m = W_{\text{available}}$$
$$\text{Deficit}_m = \text{Demand}_m - W_{\text{available}}$$
$$\text{Overflow}_m = 0$$
$$S_m = 0$$

### 2.4 Water Security / Reliability Index
$$\text{Water Security (\%)} = \frac{\sum_{m=1}^{12} \text{Supplied}_m}{\sum_{m=1}^{12} \text{Demand}_m} \times 100\%$$

### 2.5 Days of Autonomy
$$\text{Days of Autonomy} = \frac{\text{Peak Stored Tank Water (L)}}{\text{Daily Total Demand (L/day)}} = \frac{\max_{m} S_m}{N \times D}$$
Quantifies how many consecutive days the facility or household can be sustained without rainfall using its peak stored rainwater.

### 2.6 Financial Cost Savings Estimator
$$\text{Usable Harvest (L)} = \text{Total Harvest} - \text{Total Overflow}$$
$$\text{Annual Cost Savings (\text{₹})} = \text{Usable Harvest (L)} \times \left(\frac{\text{Tanker Cost per 1,000 L}}{1000}\right)$$
Evaluates direct monetary savings compared against purchasing commercial private water tankers (default ₹150 / 1,000 Litres).

### 2.7 Real-Time Interactive Tank Size Slider
Users can drag the live Tank Capacity slider on the dashboard to immediately observe the direct trade-off between tank size, reduced monsoon overflow spill, and eliminated dry-season deficits across all 3 Chart.js visualizations in real-time.

---

## 3. Directory Structure

```text
RAIN hr/
│
├── app.py                  # Flask Web Server & RESTful API endpoints
├── ml_model.py             # RandomForestRegressor ML training & multi-step recursive forecasting
├── simulation_engine.py    # Hydrological water balance engine & rule-based advisory
├── models.py               # SQLAlchemy Database Models (Simulation, HistoricalRainfall)
├── generate_data.py        # 10+ Year historical monthly rainfall generator for Indian districts
├── requirements.txt        # Python package dependencies
├── README.md               # Project technical documentation & user guide
│
├── data/
│   └── rainfall_data.csv   # Synthesized 1008-record IMD climatological dataset
│
├── instance/
│   └── rainwater.db        # SQLite persistent database
│
├── templates/
│   └── index.html          # Responsive single-page dashboard template
│
└── static/
    ├── style.css           # Modern clean responsive CSS with print stylesheet
    └── dashboard.js        # Vanilla JS controller with Chart.js visualization bindings
```

---

## 4. Setup & Running Instructions

### Step 1: Clone or Navigate to the Workspace
```bash
cd "RAIN hr"
```

### Step 2: Set up Virtual Environment & Install Dependencies
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### Step 3: Generate Dataset & Initialize Database
```bash
python generate_data.py
python -c "from app import app, init_db; init_db()"
```

### Step 4: Run the Application
```bash
python app.py
```
Open your browser and navigate to:
```text
http://127.0.0.1:5000
```

---

## 5. API Endpoints Reference

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/` | Renders the AquaHarvest AI Interactive Dashboard |
| `GET` | `/api/locations` | Returns list of available locations with climatological metadata |
| `GET` | `/api/presets` | Returns pre-configured scenario templates (Household, Hostel, School, etc.) |
| `POST` | `/api/simulate` | Executes ML forecast + water balance simulation, saves run, returns KPIs and charts data |
| `GET` | `/api/history` | Fetches the recent 25 saved simulation runs from SQLite |
| `GET` | `/api/history/<id>` | Retrieves complete scenario ledger and metrics for a specific simulation |
| `DELETE` | `/api/history/<id>` | Deletes a simulation scenario from SQLite |
| `GET` | `/api/export/<id>/csv` | Generates and downloads a complete 12-month simulation breakdown as CSV |

---

## 6. Project Architecture & Engineering Notes

- **Autoregressive Multi-Step Rollout:** The Random Forest regressor is recursively evaluated for 12 months ahead, updating lagged features dynamically with prior-step predictions.
- **Explainable Feature Importances:** The ML pipeline tracks the relative contribution of each feature (calendar cyclicality, 12-month seasonal lag, 3-month rolling mean).
- **Physical Bounding Constraints:** Precipitation predictions and water balance states are clipped at $0.0$ to ensure thermodynamic and physical consistency.
- **Cross-Platform Compatibility:** Runs on Linux, macOS, and Windows with standard Python 3.9+.
