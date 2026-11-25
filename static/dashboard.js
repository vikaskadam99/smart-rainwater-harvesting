/**
 * dashboard.js
 * ------------
 * Vanilla JavaScript controller for AquaHarvest AI.
 * Handles API interactions, UI form synchronization, Chart.js visualizations,
 * recommendation rendering, and simulation history management.
 */

// Global State
let locationsData = [];
let presetsData = [];
let currentSimulationId = null;
let charts = {
    supplyDemand: null,
    storageDynamics: null,
    rainfallForecast: null
};

// Material to Runoff Coefficient mapping
const RUNOFF_MAP = {
    "Concrete / RCC Slab": 0.85,
    "Galvanized Metal Sheet": 0.90,
    "Clay / Concrete Tiles": 0.75,
    "Brick Paved / Terracotta": 0.60
};

// DOM Content Loaded Handler
document.addEventListener("DOMContentLoaded", () => {
    initFormSync();
    initTabs();
    initTableToggle();
    loadLocations();
    loadPresets();
    loadHistory();

    // Attach simulation form submit listener
    const form = document.getElementById("simulationForm");
    if (form) {
        form.addEventListener("submit", handleSimulationSubmit);
    }

    // Attach export CSV listener
    const btnExportCSV = document.getElementById("btnExportCSV");
    if (btnExportCSV) {
        btnExportCSV.addEventListener("click", () => {
            if (currentSimulationId) {
                window.location.href = `/api/export/${currentSimulationId}/csv`;
            }
        });
    }
});

/**
 * Synchronize range sliders with numeric inputs
 */
function initFormSync() {
    const pairs = [
        { range: "roofAreaRange", num: "roofAreaInput", display: "roofAreaDisplay", suffix: " m²" },
        { range: "numUsersRange", num: "numUsersInput", display: "numUsersDisplay", suffix: " Persons" },
        { range: "dailyReqRange", num: "dailyReqInput", display: "dailyReqDisplay", suffix: " L/day" },
        { range: "tankCapRange", num: "tankCapInput", display: "tankCapDisplay", suffix: " Litres", formatComma: true }
    ];

    pairs.forEach(({ range, num, display, suffix, formatComma }) => {
        const rangeEl = document.getElementById(range);
        const numEl = document.getElementById(num);
        const displayEl = document.getElementById(display);

        if (!rangeEl || !numEl || !displayEl) return;

        const updateDisplay = (val) => {
            const formatted = formatComma ? Number(val).toLocaleString() : val;
            displayEl.textContent = `${formatted}${suffix}`;
        };

        rangeEl.addEventListener("input", (e) => {
            numEl.value = e.target.value;
            updateDisplay(e.target.value);
        });

        numEl.addEventListener("input", (e) => {
            rangeEl.value = e.target.value;
            updateDisplay(e.target.value);
        });

        // Initial display
        updateDisplay(numEl.value);
    });

    // Material selector listener
    const materialSelect = document.getElementById("roofMaterialSelect");
    const runoffValDisplay = document.getElementById("runoffValDisplay");
    if (materialSelect && runoffValDisplay) {
        materialSelect.addEventListener("change", (e) => {
            const coeff = RUNOFF_MAP[e.target.value] || 0.85;
            runoffValDisplay.textContent = coeff.toFixed(2);
        });
    }
}

/**
 * Handle Tab navigation for the three Chart views
 */
function initTabs() {
    const tabButtons = document.querySelectorAll(".tab-btn");
    const chartPanes = {
        chartSupplyDemand: document.getElementById("paneSupplyDemand"),
        chartStorageDynamics: document.getElementById("paneStorageDynamics"),
        chartRainfallForecast: document.getElementById("paneRainfallForecast")
    };
    const activeBadge = document.getElementById("chartActiveViewBadge");

    const badgeLabels = {
        chartSupplyDemand: "Grouped Volumetric Bar View",
        chartStorageDynamics: "Area Storage & Spill Profile",
        chartRainfallForecast: "24-Mo Historical vs 12-Mo ML Prediction"
    };

    tabButtons.forEach(btn => {
        btn.addEventListener("click", () => {
            tabButtons.forEach(b => b.classList.remove("active"));
            btn.classList.add("active");

            const targetChart = btn.getAttribute("data-chart");

            Object.keys(chartPanes).forEach(k => {
                if (chartPanes[k]) {
                    if (k === targetChart) {
                        chartPanes[k].classList.add("active");
                    } else {
                        chartPanes[k].classList.remove("active");
                    }
                }
            });

            if (activeBadge && badgeLabels[targetChart]) {
                activeBadge.textContent = badgeLabels[targetChart];
            }

            // Force Chart.js to resize properly
            window.dispatchEvent(new Event('resize'));
        });
    });
}

/**
 * Table collapse/expand toggle
 */
function initTableToggle() {
    const btnToggle = document.getElementById("btnToggleTable");
    const tableContainer = document.getElementById("tableContainer");
    const toggleText = document.getElementById("toggleText");

    if (btnToggle && tableContainer && toggleText) {
        let isCollapsed = false;
        btnToggle.addEventListener("click", () => {
            isCollapsed = !isCollapsed;
            if (isCollapsed) {
                tableContainer.classList.add("d-none");
                toggleText.textContent = "Expand Table";
                btnToggle.querySelector("i").className = "fas fa-chevron-up";
            } else {
                tableContainer.classList.remove("d-none");
                toggleText.textContent = "Collapse Table";
                btnToggle.querySelector("i").className = "fas fa-chevron-down";
            }
        });
    }
}

/**
 * Fetch available Indian locations and populate dropdown
 */
async function loadLocations() {
    try {
        const response = await fetch("/api/locations");
        const data = await response.json();

        if (data.status === "success") {
            locationsData = data.locations;
            const select = document.getElementById("locationSelect");
            select.innerHTML = "";

            locationsData.forEach(loc => {
                const opt = document.createElement("option");
                opt.value = loc.region;
                opt.textContent = `${loc.region} (${loc.state}) - Annual Avg: ${loc.avg_annual_rainfall_mm} mm`;
                select.appendChild(opt);
            });

            // Update hint with selected location info
            select.addEventListener("change", updateLocationHint);
            updateLocationHint();

            // Run initial default simulation automatically on load
            runSimulation();
        }
    } catch (err) {
        console.error("Failed to load locations:", err);
    }
}

function updateLocationHint() {
    const select = document.getElementById("locationSelect");
    const hint = document.getElementById("locationHint");
    if (!select || !hint) return;

    const loc = locationsData.find(l => l.region === select.value);
    if (loc) {
        hint.innerHTML = `<strong>${loc.state}</strong> &bull; Avg: ${loc.avg_annual_rainfall_mm} mm &bull; Peak: ${loc.wettest_month}`;
    }
}

/**
 * Load predefined scenario presets
 */
async function loadPresets() {
    try {
        const response = await fetch("/api/presets");
        const data = await response.json();

        if (data.status === "success") {
            presetsData = data.presets;
            const container = document.getElementById("presetsContainer");
            container.innerHTML = "";

            presetsData.forEach((preset, idx) => {
                const btn = document.createElement("button");
                btn.type = "button";
                btn.className = `preset-btn ${idx === 0 ? "active" : ""}`;
                btn.innerHTML = `
                    <div class="preset-icon"><i class="${preset.icon}"></i></div>
                    <div class="preset-info">
                        <h4>${preset.name}</h4>
                        <p>${preset.description}</p>
                    </div>
                `;

                btn.addEventListener("click", () => {
                    document.querySelectorAll(".preset-btn").forEach(b => b.classList.remove("active"));
                    btn.classList.add("active");
                    applyPreset(preset);
                });

                container.appendChild(btn);
            });
        }
    } catch (err) {
        console.error("Failed to load presets:", err);
    }
}

/**
 * Apply preset parameters to form
 */
function applyPreset(preset) {
    const locSelect = document.getElementById("locationSelect");
    if (locSelect) {
        locSelect.value = preset.location;
        updateLocationHint();
    }

    const setInputAndRange = (numId, rangeId, displayId, val, suffix, formatComma = false) => {
        const num = document.getElementById(numId);
        const range = document.getElementById(rangeId);
        const display = document.getElementById(displayId);
        if (num) num.value = val;
        if (range) range.value = val;
        if (display) {
            const formatted = formatComma ? Number(val).toLocaleString() : val;
            display.textContent = `${formatted}${suffix}`;
        }
    };

    setInputAndRange("roofAreaInput", "roofAreaRange", "roofAreaDisplay", preset.roof_area, " m²");
    setInputAndRange("numUsersInput", "numUsersRange", "numUsersDisplay", preset.num_users, " Persons");
    setInputAndRange("dailyReqInput", "dailyReqRange", "dailyReqDisplay", preset.daily_requirement, " L/day");
    setInputAndRange("tankCapInput", "tankCapRange", "tankCapDisplay", preset.tank_capacity, " Litres", true);

    const matSelect = document.getElementById("roofMaterialSelect");
    if (matSelect) {
        matSelect.value = preset.roof_material;
        const coeff = RUNOFF_MAP[preset.roof_material] || 0.85;
        document.getElementById("runoffValDisplay").textContent = coeff.toFixed(2);
    }

    const scenarioInput = document.getElementById("scenarioNameInput");
    if (scenarioInput) {
        scenarioInput.value = preset.name;
    }

    // Auto-run simulation with the new preset
    runSimulation();
}

/**
 * Form submit handler
 */
function handleSimulationSubmit(e) {
    e.preventDefault();
    runSimulation();
}

/**
 * Primary simulation caller
 */
async function runSimulation() {
    const overlay = document.getElementById("loadingOverlay");
    if (overlay) overlay.classList.remove("d-none");

    const location = document.getElementById("locationSelect").value;
    const roofArea = parseFloat(document.getElementById("roofAreaInput").value);
    const roofMaterial = document.getElementById("roofMaterialSelect").value;
    const runoffCoefficient = RUNOFF_MAP[roofMaterial] || 0.85;
    const numUsers = parseInt(document.getElementById("numUsersInput").value);
    const dailyRequirement = parseFloat(document.getElementById("dailyReqInput").value);
    const tankCapacity = parseFloat(document.getElementById("tankCapInput").value);
    const scenarioName = document.getElementById("scenarioNameInput").value.trim();

    const payload = {
        location,
        roof_area: roofArea,
        roof_material: roofMaterial,
        runoff_coefficient: runoffCoefficient,
        num_users: numUsers,
        daily_requirement: dailyRequirement,
        tank_capacity: tankCapacity,
        scenario_name: scenarioName
    };

    try {
        const response = await fetch("/api/simulate", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });

        const data = await response.json();

        if (data.status === "success") {
            currentSimulationId = data.simulation_id;
            const btnExport = document.getElementById("btnExportCSV");
            if (btnExport) btnExport.disabled = false;

            updateKPIs(data.kpi_summary, payload);
            updateMLMeta(data.ml_metadata);
            renderCharts(data);
            renderMonthlyTable(data.monthly_results);
            renderRecommendations(data.recommendations);
            loadHistory();
        } else {
            alert(`Simulation Error: ${data.message}`);
        }
    } catch (err) {
        console.error("Simulation request failed:", err);
        alert("Failed to connect to the simulation server.");
    } finally {
        if (overlay) overlay.classList.add("d-none");
    }
}

/**
 * Update KPI Summary Cards
 */
function updateKPIs(kpi, inputs) {
    const kpiHarvest = document.getElementById("kpiHarvest");
    const kpiHarvestSub = document.getElementById("kpiHarvestSub");
    const kpiDemand = document.getElementById("kpiDemand");
    const kpiSecurity = document.getElementById("kpiSecurity");
    const kpiSecuritySub = document.getElementById("kpiSecuritySub");
    const kpiOptimalTank = document.getElementById("kpiOptimalTank");
    const kpiOptimalSub = document.getElementById("kpiOptimalSub");
    const kpiBalance = document.getElementById("kpiBalance");
    const kpiBalanceSub = document.getElementById("kpiBalanceSub");
    const kpiSavings = document.getElementById("kpiSavings");

    if (kpiHarvest) kpiHarvest.textContent = `${Math.round(kpi.total_annual_harvest_L).toLocaleString()} L`;
    if (kpiHarvestSub) kpiHarvestSub.textContent = `Forecast: ${kpi.annual_rainfall_forecast_mm.toFixed(1)} mm rainfall`;

    if (kpiDemand) kpiDemand.textContent = `${Math.round(kpi.total_annual_demand_L).toLocaleString()} L`;

    if (kpiSecurity) {
        kpiSecurity.textContent = `${kpi.water_security_pct.toFixed(1)}%`;
        if (kpi.water_security_pct >= 85) {
            kpiSecurity.className = "kpi-value text-success";
        } else if (kpi.water_security_pct >= 50) {
            kpiSecurity.className = "kpi-value text-warning";
        } else {
            kpiSecurity.className = "kpi-value";
        }
    }
    if (kpiSecuritySub) {
        const unmet = Math.max(0, kpi.total_annual_demand_L - (kpi.total_annual_demand_L * kpi.water_security_pct / 100));
        kpiSecuritySub.textContent = unmet > 0 ? `Unmet deficit: ${Math.round(unmet).toLocaleString()} L` : "Fully self-reliant";
    }

    if (kpiOptimalTank) kpiOptimalTank.textContent = `${Math.round(kpi.optimal_tank_capacity_L).toLocaleString()} L`;
    if (kpiOptimalSub) {
        const diff = inputs.tank_capacity - kpi.optimal_tank_capacity_L;
        if (Math.abs(diff) < 1000) {
            kpiOptimalSub.textContent = "Current tank is perfectly sized";
        } else if (diff < 0) {
            kpiOptimalSub.textContent = `Recommend +${Math.round(-diff).toLocaleString()} L storage`;
        } else {
            kpiOptimalSub.textContent = `Current tank exceeds single-season yield`;
        }
    }

    if (kpiBalance) {
        kpiBalance.textContent = `${Math.round(kpi.total_overflow_L).toLocaleString()} L`;
    }
    if (kpiBalanceSub) {
        kpiBalanceSub.textContent = `Overflow: ${Math.round(kpi.total_overflow_L).toLocaleString()} L | Deficit: ${Math.round(kpi.total_deficit_L).toLocaleString()} L`;
    }

    if (kpiSavings) {
        kpiSavings.textContent = `₹ ${Math.round(kpi.estimated_annual_savings_inr).toLocaleString()}`;
    }
}

/**
 * Update ML Metadata card
 */
function updateMLMeta(meta) {
    const r2El = document.getElementById("mlR2Score");
    const maeEl = document.getElementById("mlMae");
    const modelEl = document.getElementById("mlModelName");

    if (meta && meta.metrics) {
        if (r2El) r2El.textContent = meta.metrics.r2_score.toFixed(3);
        if (maeEl) maeEl.textContent = `${meta.metrics.mae_mm.toFixed(1)} mm`;
        if (modelEl) modelEl.textContent = `RF (${meta.metrics.n_estimators} Trees)`;
    }
}

/**
 * Render all 3 Chart.js Visualizations
 */
function renderCharts(data) {
    renderSupplyDemandChart(data.monthly_results);
    renderStorageDynamicsChart(data.monthly_results, data.inputs.tank_capacity);
    renderRainfallForecastChart(data.ml_metadata.historical_recent, data.monthly_results);
}

/**
 * Chart 1: Grouped Bar Chart of Monthly Harvest vs Demand
 */
function renderSupplyDemandChart(monthlyResults) {
    const ctx = document.getElementById("chartSupplyDemandCanvas");
    if (!ctx) return;

    if (charts.supplyDemand) {
        charts.supplyDemand.destroy();
    }

    const labels = monthlyResults.map(r => r.label);
    const harvestData = monthlyResults.map(r => r.harvest_L);
    const demandData = monthlyResults.map(r => r.demand_L);
    const suppliedData = monthlyResults.map(r => r.supplied_L);

    charts.supplyDemand = new Chart(ctx, {
        type: "bar",
        data: {
            labels: labels,
            datasets: [
                {
                    label: "Harvested Rainfall (L)",
                    data: harvestData,
                    backgroundColor: "rgba(2, 132, 199, 0.85)",
                    borderColor: "#0284c7",
                    borderWidth: 1,
                    borderRadius: 4
                },
                {
                    label: "Monthly Water Demand (L)",
                    data: demandData,
                    backgroundColor: "rgba(100, 116, 139, 0.7)",
                    borderColor: "#64748b",
                    borderWidth: 1,
                    borderRadius: 4
                },
                {
                    label: "Supplied from Rainwater (L)",
                    data: suppliedData,
                    backgroundColor: "rgba(16, 185, 129, 0.85)",
                    borderColor: "#10b981",
                    borderWidth: 1,
                    borderRadius: 4
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            interaction: { mode: "index", intersect: false },
            plugins: {
                legend: { position: "top", labels: { font: { family: "'Plus Jakarta Sans', sans-serif", weight: 600 } } },
                tooltip: {
                    callbacks: {
                        label: (ctx) => `${ctx.dataset.label}: ${Math.round(ctx.parsed.y).toLocaleString()} Litres`
                    }
                }
            },
            scales: {
                x: { grid: { display: false } },
                y: {
                    beginAtZero: true,
                    title: { display: true, text: "Volume (Litres)", font: { weight: 600 } },
                    ticks: {
                        callback: (val) => `${(val / 1000).toLocaleString()}k L`
                    }
                }
            }
        }
    });
}

/**
 * Chart 2: Tank Storage Level & Overflow/Shortage Profile
 */
function renderStorageDynamicsChart(monthlyResults, tankCapacity) {
    const ctx = document.getElementById("chartStorageDynamicsCanvas");
    if (!ctx) return;

    if (charts.storageDynamics) {
        charts.storageDynamics.destroy();
    }

    const labels = monthlyResults.map(r => r.label);
    const storageData = monthlyResults.map(r => r.final_storage_L);
    const overflowData = monthlyResults.map(r => r.overflow_L);
    const deficitData = monthlyResults.map(r => r.deficit_L);
    const tankCapLine = monthlyResults.map(() => tankCapacity);

    charts.storageDynamics = new Chart(ctx, {
        type: "line",
        data: {
            labels: labels,
            datasets: [
                {
                    type: "line",
                    label: "Stored Tank Level (L)",
                    data: storageData,
                    borderColor: "#8b5cf6",
                    backgroundColor: "rgba(139, 92, 246, 0.2)",
                    fill: true,
                    tension: 0.3,
                    borderWidth: 2.5,
                    pointRadius: 4,
                    pointBackgroundColor: "#8b5cf6"
                },
                {
                    type: "bar",
                    label: "Overflow / Spill (L)",
                    data: overflowData,
                    backgroundColor: "rgba(245, 158, 11, 0.75)",
                    borderColor: "#f59e0b",
                    borderWidth: 1,
                    borderRadius: 4
                },
                {
                    type: "bar",
                    label: "Deficit Shortfall (L)",
                    data: deficitData,
                    backgroundColor: "rgba(239, 68, 68, 0.75)",
                    borderColor: "#ef4444",
                    borderWidth: 1,
                    borderRadius: 4
                },
                {
                    type: "line",
                    label: `Tank Capacity (${Math.round(tankCapacity).toLocaleString()} L)`,
                    data: tankCapLine,
                    borderColor: "#dc2626",
                    borderWidth: 2,
                    borderDash: [6, 6],
                    pointRadius: 0,
                    fill: false
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            interaction: { mode: "index", intersect: false },
            plugins: {
                legend: { position: "top", labels: { font: { family: "'Plus Jakarta Sans', sans-serif", weight: 600 } } },
                tooltip: {
                    callbacks: {
                        label: (ctx) => `${ctx.dataset.label}: ${Math.round(ctx.parsed.y).toLocaleString()} Litres`
                    }
                }
            },
            scales: {
                x: { grid: { display: false } },
                y: {
                    beginAtZero: true,
                    title: { display: true, text: "Storage & Spills (Litres)", font: { weight: 600 } },
                    ticks: {
                        callback: (val) => `${(val / 1000).toLocaleString()}k L`
                    }
                }
            }
        }
    });
}

/**
 * Chart 3: Historical vs 12-Month ML Predicted Rainfall
 */
function renderRainfallForecastChart(historicalRecent, monthlyResults) {
    const ctx = document.getElementById("chartRainfallForecastCanvas");
    if (!ctx) return;

    if (charts.rainfallForecast) {
        charts.rainfallForecast.destroy();
    }

    // Combine historical recent (last 24 months) with next 12 forecasted months
    const allLabels = [];
    const histData = [];
    const forecastData = [];

    // Historical points
    (historicalRecent || []).forEach(h => {
        allLabels.push(h.label);
        histData.push(h.rainfall_mm);
        forecastData.push(null);
    });

    // Bridge point to connect the two lines seamlessly
    if (histData.length > 0 && monthlyResults.length > 0) {
        forecastData[forecastData.length - 1] = histData[histData.length - 1];
    }

    // Forecast points
    monthlyResults.forEach(m => {
        allLabels.push(m.label);
        histData.push(null);
        forecastData.push(m.rainfall_mm);
    });

    charts.rainfallForecast = new Chart(ctx, {
        type: "line",
        data: {
            labels: allLabels,
            datasets: [
                {
                    label: "Historical Recorded Rainfall (mm)",
                    data: histData,
                    borderColor: "#64748b",
                    backgroundColor: "rgba(100, 116, 139, 0.1)",
                    borderWidth: 2,
                    pointRadius: 3,
                    tension: 0.2
                },
                {
                    label: "ML Predicted 12-Month Rainfall (mm)",
                    data: forecastData,
                    borderColor: "#0284c7",
                    backgroundColor: "rgba(2, 132, 199, 0.2)",
                    borderWidth: 3,
                    pointRadius: 4,
                    pointBackgroundColor: "#0284c7",
                    tension: 0.3,
                    fill: true
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            interaction: { mode: "index", intersect: false },
            plugins: {
                legend: { position: "top", labels: { font: { family: "'Plus Jakarta Sans', sans-serif", weight: 600 } } },
                tooltip: {
                    callbacks: {
                        label: (ctx) => `${ctx.dataset.label}: ${ctx.parsed.y ? ctx.parsed.y.toFixed(1) + ' mm' : 'N/A'}`
                    }
                }
            },
            scales: {
                x: {
                    grid: { display: false },
                    ticks: { maxRotation: 45, autoSkip: true, maxTicksLimit: 18 }
                },
                y: {
                    beginAtZero: true,
                    title: { display: true, text: "Rainfall (mm)", font: { weight: 600 } }
                }
            }
        }
    });
}

/**
 * Render the 12-Month Detailed Ledger Table
 */
function renderMonthlyTable(monthlyResults) {
    const tbody = document.getElementById("monthlyTableBody");
    if (!tbody) return;

    tbody.innerHTML = "";

    monthlyResults.forEach(r => {
        const tr = document.createElement("tr");

        let statusBadge = "";
        if (r.overflow_L > 0) {
            statusBadge = `<span class="status-pill status-overflow"><i class="fas fa-arrow-up-right-from-square"></i> Spill (+${Math.round(r.overflow_L).toLocaleString()}L)</span>`;
        } else if (r.deficit_L > 0) {
            statusBadge = `<span class="status-pill status-deficit"><i class="fas fa-triangle-exclamation"></i> Deficit (-${Math.round(r.deficit_L).toLocaleString()}L)</span>`;
        } else {
            statusBadge = `<span class="status-pill status-balanced"><i class="fas fa-check"></i> Balanced</span>`;
        }

        tr.innerHTML = `
            <td><strong>${r.label || r.month_name}</strong></td>
            <td>${r.days}</td>
            <td>${r.rainfall_mm.toFixed(1)}</td>
            <td>${Math.round(r.harvest_L).toLocaleString()}</td>
            <td>${Math.round(r.demand_L).toLocaleString()}</td>
            <td>${Math.round(r.supplied_L).toLocaleString()}</td>
            <td class="${r.deficit_L > 0 ? 'text-danger' : ''}">${Math.round(r.deficit_L).toLocaleString()}</td>
            <td class="${r.overflow_L > 0 ? 'text-warning' : ''}">${Math.round(r.overflow_L).toLocaleString()}</td>
            <td><strong>${Math.round(r.final_storage_L).toLocaleString()}</strong></td>
            <td>${statusBadge}</td>
        `;
        tbody.appendChild(tr);
    });
}

/**
 * Render Rule-based Advisory Cards
 */
function renderRecommendations(recommendations) {
    const container = document.getElementById("recommendationsContainer");
    if (!container) return;

    container.innerHTML = "";

    (recommendations || []).forEach(rec => {
        const card = document.createElement("div");
        card.className = `rec-card rec-${rec.type}`;

        const priorityClass = rec.priority === "High" ? "p-high" : (rec.priority === "Medium" ? "p-med" : "p-low");

        card.innerHTML = `
            <div>
                <div class="rec-header">
                    <span class="rec-category"><i class="${rec.icon}"></i> ${rec.category}</span>
                    <span class="rec-priority ${priorityClass}">${rec.priority} Priority</span>
                </div>
                <h4 class="rec-title">${rec.title}</h4>
                <p class="rec-summary">${rec.summary}</p>
            </div>
            <div class="rec-details">${rec.details}</div>
        `;
        container.appendChild(card);
    });
}

/**
 * Fetch and populate Simulation History Table
 */
async function loadHistory() {
    try {
        const response = await fetch("/api/history");
        const data = await response.json();

        if (data.status === "success") {
            const tbody = document.getElementById("historyTableBody");
            const badge = document.getElementById("historyCountBadge");
            if (badge) badge.textContent = `${data.count} Saved Runs`;

            if (!tbody) return;

            if (data.simulations.length === 0) {
                tbody.innerHTML = `<tr><td colspan="10" class="text-center text-muted py-4">No saved simulations yet.</td></tr>`;
                return;
            }

            tbody.innerHTML = "";

            data.simulations.forEach(sim => {
                const tr = document.createElement("tr");
                tr.innerHTML = `
                    <td>#${sim.id}</td>
                    <td>${sim.created_at.split(' ')[0]}</td>
                    <td><strong>${sim.scenario_name}</strong><br><small class="text-muted">${sim.location}</small></td>
                    <td>${sim.roof_area} m²</td>
                    <td>${Math.round(sim.tank_capacity).toLocaleString()} L</td>
                    <td>${Math.round(sim.total_annual_harvest).toLocaleString()} L</td>
                    <td>${Math.round(sim.total_annual_demand).toLocaleString()} L</td>
                    <td><span class="badge ${sim.water_security_pct >= 75 ? 'badge-norm' : 'badge-secondary'}">${sim.water_security_pct.toFixed(1)}%</span></td>
                    <td><strong>${Math.round(sim.optimal_tank_capacity).toLocaleString()} L</strong></td>
                    <td>
                        <button class="btn btn-sm btn-secondary" onclick="loadSimulationById(${sim.id})" title="Load Scenario into View">
                            <i class="fas fa-eye"></i> View
                        </button>
                        <a href="/api/export/${sim.id}/csv" class="btn btn-sm btn-outline-primary" title="Export CSV">
                            <i class="fas fa-download"></i>
                        </a>
                        <button class="btn btn-sm btn-secondary text-danger" onclick="deleteSimulationById(${sim.id})" title="Delete Run">
                            <i class="fas fa-trash"></i>
                        </button>
                    </td>
                `;
                tbody.appendChild(tr);
            });
        }
    } catch (err) {
        console.error("Failed to load history:", err);
    }
}

/**
 * Load a previous simulation by ID into view
 */
window.loadSimulationById = async function(simId) {
    const overlay = document.getElementById("loadingOverlay");
    if (overlay) overlay.classList.remove("d-none");

    try {
        const response = await fetch(`/api/history/${simId}`);
        const data = await response.json();

        if (data.status === "success") {
            const sim = data.simulation;
            currentSimulationId = sim.id;

            // Update form inputs to match loaded simulation
            document.getElementById("locationSelect").value = sim.location;
            updateLocationHint();

            const setInputAndRange = (numId, rangeId, displayId, val, suffix, formatComma = false) => {
                const num = document.getElementById(numId);
                const range = document.getElementById(rangeId);
                const display = document.getElementById(displayId);
                if (num) num.value = val;
                if (range) range.value = val;
                if (display) {
                    const formatted = formatComma ? Number(val).toLocaleString() : val;
                    display.textContent = `${formatted}${suffix}`;
                }
            };

            setInputAndRange("roofAreaInput", "roofAreaRange", "roofAreaDisplay", sim.roof_area, " m²");
            setInputAndRange("numUsersInput", "numUsersRange", "numUsersDisplay", sim.num_users, " Persons");
            setInputAndRange("dailyReqInput", "dailyReqRange", "dailyReqDisplay", sim.daily_requirement, " L/day");
            setInputAndRange("tankCapInput", "tankCapRange", "tankCapDisplay", sim.tank_capacity, " Litres", true);

            document.getElementById("roofMaterialSelect").value = sim.roof_material;
            document.getElementById("runoffValDisplay").textContent = sim.runoff_coefficient.toFixed(2);
            document.getElementById("scenarioNameInput").value = sim.scenario_name;

            // Update KPIs
            updateKPIs({
                annual_rainfall_forecast_mm: sim.annual_rainfall_forecast,
                total_annual_harvest_L: sim.total_annual_harvest,
                total_annual_demand_L: sim.total_annual_demand,
                net_balance_L: sim.net_balance,
                total_overflow_L: sim.total_overflow,
                total_deficit_L: sim.total_deficit,
                water_security_pct: sim.water_security_pct,
                optimal_tank_capacity_L: sim.optimal_tank_capacity,
                estimated_annual_savings_inr: sim.estimated_annual_savings_inr
            }, {
                tank_capacity: sim.tank_capacity
            });

            // Re-fetch ML historical metadata for charts if needed
            const mlRes = await fetch("/api/simulate", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    location: sim.location,
                    roof_area: sim.roof_area,
                    roof_material: sim.roof_material,
                    runoff_coefficient: sim.runoff_coefficient,
                    num_users: sim.num_users,
                    daily_requirement: sim.daily_requirement,
                    tank_capacity: sim.tank_capacity
                })
            });
            const freshData = await mlRes.json();
            if (freshData.status === "success") {
                renderCharts(freshData);
            }

            renderMonthlyTable(sim.monthly_results);
            renderRecommendations(sim.recommendations);

            const btnExport = document.getElementById("btnExportCSV");
            if (btnExport) btnExport.disabled = false;

            // Scroll to results panel
            window.scrollTo({ top: 180, behavior: "smooth" });
        }
    } catch (err) {
        console.error("Failed to load scenario:", err);
        alert("Failed to load scenario.");
    } finally {
        if (overlay) overlay.classList.add("d-none");
    }
};

/**
 * Delete a simulation by ID
 */
window.deleteSimulationById = async function(simId) {
    if (!confirm(`Are you sure you want to delete Scenario #${simId}?`)) return;

    try {
        const response = await fetch(`/api/history/${simId}`, { method: "DELETE" });
        const data = await response.json();
        if (data.status === "success") {
            loadHistory();
        } else {
            alert(`Error: ${data.message}`);
        }
    } catch (err) {
        console.error("Failed to delete scenario:", err);
    }
};
