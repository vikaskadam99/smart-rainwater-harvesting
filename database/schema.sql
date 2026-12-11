-- SQLite Schema for Smart Rainwater Harvesting and Water Demand Management System
-- Institution: KLE College of Engineering & Technology (KLECET), Chikodi

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    is_verified INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_login TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);
CREATE INDEX IF NOT EXISTS idx_users_username ON users(username);

CREATE TABLE IF NOT EXISTS email_otps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    email TEXT NOT NULL,
    otp_hash TEXT NOT NULL,
    purpose TEXT NOT NULL CHECK(purpose IN ('registration', 'password_reset')),
    expires_at TIMESTAMP NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 5,
    resend_count INTEGER NOT NULL DEFAULT 0,
    last_sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    verified_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_email_otps_email_purpose ON email_otps(email, purpose);

CREATE TABLE IF NOT EXISTS email_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL,
    masked_recipient TEXT NOT NULL,
    delivery_status TEXT NOT NULL DEFAULT 'pending',
    success INTEGER NOT NULL,
    error_code TEXT,
    message_id TEXT,
    provider_response TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_email_logs_created_at ON email_logs(created_at);

CREATE TABLE IF NOT EXISTS user_profile (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL UNIQUE,
    phone TEXT,
    building_type TEXT DEFAULT 'Residential Household',
    city TEXT,
    district TEXT,
    state TEXT,
    country TEXT DEFAULT 'India',
    pincode TEXT,
    latitude REAL,
    longitude REAL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS buildings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    building_name TEXT NOT NULL,
    building_type TEXT NOT NULL DEFAULT 'Residential Household',
    description TEXT,
    city TEXT,
    district TEXT,
    state TEXT,
    pincode TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_buildings_user_id ON buildings(user_id);

CREATE TABLE IF NOT EXISTS system_parameter (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    building_id INTEGER NOT NULL UNIQUE,
    roof_area_m2 REAL NOT NULL,
    roof_material TEXT NOT NULL,
    runoff_coefficient REAL NOT NULL,
    occupants INTEGER NOT NULL,
    daily_per_capita_litres REAL NOT NULL DEFAULT 135.0,
    daily_demand_litres REAL NOT NULL,
    demand_mode TEXT NOT NULL DEFAULT 'simple',
    usage_breakdown_json TEXT,
    tank_capacity_litres REAL NOT NULL,
    initial_storage_litres REAL NOT NULL DEFAULT 0.0,
    tank_type TEXT DEFAULT 'Underground Tank',
    num_tanks INTEGER NOT NULL DEFAULT 1,
    filter_efficiency REAL NOT NULL DEFAULT 0.90,
    first_flush_loss REAL NOT NULL DEFAULT 0.10,
    additional_loss REAL NOT NULL DEFAULT 0.00,
    dataset_name TEXT NOT NULL DEFAULT 'Belagavi / Chikodi',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (building_id) REFERENCES buildings(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    project_name TEXT NOT NULL,
    location TEXT NOT NULL,
    roof_area REAL NOT NULL,
    roof_material TEXT NOT NULL,
    runoff_coefficient REAL NOT NULL,
    loss_percentage REAL NOT NULL DEFAULT 10.0,
    occupants INTEGER NOT NULL,
    daily_consumption REAL NOT NULL DEFAULT 135.0,
    tank_capacity REAL NOT NULL,
    initial_tank_level REAL NOT NULL DEFAULT 0.0,
    dataset_name TEXT NOT NULL DEFAULT 'Belagavi / Chikodi',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS rainfall_datasets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    dataset_name TEXT NOT NULL,
    record_date TEXT NOT NULL,
    year INTEGER NOT NULL,
    month INTEGER NOT NULL,
    day INTEGER,
    granularity TEXT NOT NULL DEFAULT 'monthly',
    rainfall_mm REAL NOT NULL,
    uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS harvesting_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    total_rainfall_mm REAL NOT NULL,
    gross_harvest_litres REAL NOT NULL,
    net_harvest_litres REAL NOT NULL,
    daily_demand_litres REAL NOT NULL,
    monthly_demand_litres REAL NOT NULL,
    annual_demand_litres REAL NOT NULL,
    monthly_breakdown_json TEXT NOT NULL,
    calculated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS forecasts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    model_used TEXT NOT NULL,
    is_baseline_fallback INTEGER NOT NULL DEFAULT 0,
    warning_message TEXT,
    mae REAL,
    rmse REAL,
    r2 REAL,
    eval_plot_path TEXT,
    historical_json TEXT NOT NULL,
    forecast_json TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS tank_simulations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,
    final_storage_litres REAL NOT NULL,
    peak_storage_litres REAL NOT NULL,
    total_overflow_litres REAL NOT NULL,
    total_unmet_demand_litres REAL NOT NULL,
    municipal_backup_litres REAL NOT NULL,
    shortage_days INTEGER NOT NULL,
    estimated_days_available REAL NOT NULL,
    monthly_trends_json TEXT NOT NULL,
    daily_sample_json TEXT NOT NULL,
    recommendations_json TEXT NOT NULL,
    simulated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
);
