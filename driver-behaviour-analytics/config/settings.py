"""
Driver Behaviour Analytics — Central Configuration
====================================================
All tunable parameters are defined here. Import this module to access
configuration throughout the application.

IMU Coordinate Frame (synthetic data matches this convention):
  X-axis — longitudinal (positive = forward / acceleration)
  Y-axis — lateral       (positive = left)
  Z-axis — vertical      (positive = up)

Gravity compensation note: synthetic data includes a ~9.81 m/s² component
on the Z-axis representing gravity. The feature extractor removes this
component before feature calculation. Real sensor integration should
confirm the mounting orientation at the GRAVITY_AXIS configuration point.
"""

from __future__ import annotations
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

MODULE_ROOT = Path(__file__).resolve().parents[1]

DATA_DIR = MODULE_ROOT / "data"
SYNTHETIC_DATA_DIR = DATA_DIR / "synthetic"
PROCESSED_DATA_DIR = DATA_DIR / "processed"
MODELS_DIR = MODULE_ROOT / "ai" / "models"
DATABASE_PATH = MODULE_ROOT / "storage" / "dba.sqlite"
TELEMETRY_CSV = SYNTHETIC_DATA_DIR / "telemetry_live.csv"

# ---------------------------------------------------------------------------
# Synthetic dataset parameters
# ---------------------------------------------------------------------------

DATASET_SEED = 42
DATASET_N_SESSIONS = 20
DATASET_N_SAMPLES = 50_000           # approximate total
DATASET_SAMPLE_RATE_HZ = 50          # 50 Hz → 20 ms intervals
DATASET_SAMPLE_INTERVAL_MS = 1000 // DATASET_SAMPLE_RATE_HZ   # 20 ms

# ---------------------------------------------------------------------------
# Behaviour class labels
# ---------------------------------------------------------------------------

BEHAVIOUR_NORMAL = "NORMAL"
BEHAVIOUR_HARSH_BRAKING = "HARSH_BRAKING"
BEHAVIOUR_RAPID_ACCELERATION = "RAPID_ACCELERATION"
BEHAVIOUR_SUDDEN_LEFT = "SUDDEN_LEFT_TURN"
BEHAVIOUR_SUDDEN_RIGHT = "SUDDEN_RIGHT_TURN"

BEHAVIOUR_CLASSES = [
    BEHAVIOUR_NORMAL,
    BEHAVIOUR_HARSH_BRAKING,
    BEHAVIOUR_RAPID_ACCELERATION,
    BEHAVIOUR_SUDDEN_LEFT,
    BEHAVIOUR_SUDDEN_RIGHT,
]

BEHAVIOUR_CLASS_INDEX = {label: i for i, label in enumerate(BEHAVIOUR_CLASSES)}

# ---------------------------------------------------------------------------
# Signal processing
# ---------------------------------------------------------------------------

# Gravity constant (m/s²). Used for gravity compensation on Z-axis.
GRAVITY_MS2 = 9.81

# IMU mounting: which axis carries gravity in the stationary vehicle.
# Change this for real sensor integration if mounting differs.
GRAVITY_AXIS = "accel_z"   # positive-Z = up convention

# Low-pass filter cutoff (Hz). Removes high-frequency vibration.
LPF_CUTOFF_HZ = 15.0
LPF_ORDER = 4

# ---------------------------------------------------------------------------
# Windowing parameters
# ---------------------------------------------------------------------------

# Classification window (1.5 s at 50 Hz = 75 samples)
WINDOW_DURATION_MS = 1500
WINDOW_OVERLAP = 0.5           # 50 % overlap
WINDOW_MIN_SAMPLES = 25        # minimum samples required

# Rolling score window (20 s)
SCORE_WINDOW_DURATION_MS = 20_000

# ---------------------------------------------------------------------------
# Feature schema version  — bump when feature set changes
# ---------------------------------------------------------------------------

FEATURE_SCHEMA_VERSION = "1.0"

FEATURE_NAMES = [
    # Longitudinal (X) features
    "accel_x_mean",
    "accel_x_std",
    "accel_x_min",
    "accel_x_max",
    "accel_x_range",
    "accel_x_peak_abs",
    # Lateral (Y) features
    "accel_y_mean",
    "accel_y_std",
    "accel_y_min",
    "accel_y_max",
    "accel_y_range",
    "accel_y_peak_abs",
    # Vertical (Z, gravity-compensated) features
    "accel_z_comp_mean",
    "accel_z_comp_std",
    "accel_z_comp_peak_abs",
    # Magnitude features
    "accel_mag_mean",
    "accel_mag_std",
    "accel_mag_max",
    # Jerk (rate-of-change of acceleration)
    "jerk_x_max",
    "jerk_y_max",
    # Gyroscope features
    "gyro_x_mean",
    "gyro_x_std",
    "gyro_x_peak_abs",
    "gyro_y_mean",
    "gyro_y_std",
    "gyro_y_peak_abs",
    "gyro_z_mean",
    "gyro_z_std",
    "gyro_z_peak_abs",
    "gyro_mag_mean",
    "gyro_mag_max",
    # Yaw rate features
    "yaw_rate_mean",
    "yaw_rate_max",
    # Speed features
    "speed_mean",
    "speed_max",
    "speed_delta",
    # Window quality
    "sensor_valid_ratio",
]

# ---------------------------------------------------------------------------
# Model configuration
# ---------------------------------------------------------------------------

DECISION_TREE_PARAMS = {
    "max_depth": 12,
    "min_samples_split": 10,
    "min_samples_leaf": 5,
    "class_weight": "balanced",
    "random_state": DATASET_SEED,
}

RANDOM_FOREST_PARAMS = {
    "n_estimators": 100,
    "max_depth": 12,
    "min_samples_split": 10,
    "min_samples_leaf": 5,
    "class_weight": "balanced",
    "random_state": DATASET_SEED,
    "n_jobs": -1,
}

# Session split fractions (by session count, not sample count)
TRAIN_FRACTION = 0.70
VALIDATION_FRACTION = 0.15
# test = 1 - TRAIN - VALIDATION = 0.15

# Confidence threshold below which a prediction is treated as uncertain
CONFIDENCE_THRESHOLD = 0.50

# ---------------------------------------------------------------------------
# Scoring engine weights (must sum to 1.0)
# ---------------------------------------------------------------------------

SCORE_WEIGHT_BRAKING = 0.30
SCORE_WEIGHT_ACCELERATION = 0.25
SCORE_WEIGHT_TURNING = 0.25
SCORE_WEIGHT_CONSISTENCY = 0.20

# Penalty per event (0–100 scale, deducted from each dimension)
SCORE_PENALTY_LOW = 2.0
SCORE_PENALTY_MEDIUM = 5.0
SCORE_PENALTY_HIGH = 10.0
SCORE_PENALTY_CRITICAL = 18.0

# Smoothing factor for exponential moving average score (0 < alpha < 1)
# Lower = smoother / slower to respond
SCORE_EMA_ALPHA = 0.08

# ---------------------------------------------------------------------------
# Event detection parameters
# ---------------------------------------------------------------------------

# Minimum classification windows that must agree before an event is raised
EVENT_MIN_WINDOW_AGREEMENT = 2

# Cooldown after an event ends before the same event type can fire again (ms)
EVENT_COOLDOWN_MS = 2000

# Severity thresholds based on peak lateral / longitudinal acceleration (m/s²)
SEVERITY_THRESHOLDS = {
    BEHAVIOUR_HARSH_BRAKING: {
        "LOW": 3.0,
        "MEDIUM": 6.0,
        "HIGH": 9.0,
    },
    BEHAVIOUR_RAPID_ACCELERATION: {
        "LOW": 2.5,
        "MEDIUM": 5.0,
        "HIGH": 8.0,
    },
    BEHAVIOUR_SUDDEN_LEFT: {
        "LOW": 2.0,
        "MEDIUM": 4.0,
        "HIGH": 7.0,
    },
    BEHAVIOUR_SUDDEN_RIGHT: {
        "LOW": 2.0,
        "MEDIUM": 4.0,
        "HIGH": 7.0,
    },
}

# ---------------------------------------------------------------------------
# Dashboard / live simulator
# ---------------------------------------------------------------------------

DASHBOARD_REFRESH_INTERVAL_S = 0.5    # target update cadence
LIVE_HISTORY_SECONDS = 30             # chart window for live telemetry
LIVE_BUFFER_SIZE = int(LIVE_HISTORY_SECONDS * DATASET_SAMPLE_RATE_HZ)
