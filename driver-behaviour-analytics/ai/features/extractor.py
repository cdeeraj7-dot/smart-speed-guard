"""
Feature Extractor
==================
Converts one preprocessed telemetry window into an ML-ready feature
vector. All six sensor axes are preserved to enable direction-sensitive
classification.

Feature schema version is defined in config/settings.py.
Bump FEATURE_SCHEMA_VERSION whenever the feature list changes — this
ensures exported models are not accidentally used with mismatched inputs.

IMPORTANT:
  - Do not reduce accelerometer data to magnitude-only before this stage.
    Lateral vs longitudinal direction is essential for distinguishing
    braking from turning.
  - Gravity-compensated accel_z_comp is used for the vertical axis
    (not raw accel_z which carries +9.81 m/s²).
  - Gyroscope fields are preserved directionally for yaw detection.
"""

from __future__ import annotations

import math
from typing import Any

from config.settings import FEATURE_NAMES, GRAVITY_MS2


# ---------------------------------------------------------------------------
# Statistical primitives
# ---------------------------------------------------------------------------

def _valid_values(
    records: list[dict[str, Any]], field: str
) -> list[float]:
    """Return non-None, finite values from a field across all records."""
    out = []
    for r in records:
        v = r.get(field)
        if v is not None and isinstance(v, (int, float)) and math.isfinite(float(v)):
            out.append(float(v))
    return out


def _mean(values: list[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values)


def _std(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean = _mean(values)
    variance = sum((v - mean) ** 2 for v in values) / len(values)
    return math.sqrt(variance)


def _peak_abs(values: list[float]) -> float:
    if not values:
        return 0.0
    return max(abs(v) for v in values)


def _safe_max(values: list[float]) -> float:
    return max(values) if values else 0.0


def _safe_min(values: list[float]) -> float:
    return min(values) if values else 0.0


# ---------------------------------------------------------------------------
# Feature extraction
# ---------------------------------------------------------------------------

def extract_features(
    window: list[dict[str, Any]],
) -> dict[str, float] | None:
    """
    Extract the full feature vector from one validated window.

    Returns None if the window has insufficient valid samples to compute
    meaningful features (fewer than 5 valid accelerometer samples).

    The returned dict contains all keys defined in FEATURE_NAMES. Any
    unavailable value is set to 0.0 so the vector length is constant.
    This allows the ML model to handle partial sensor availability.
    """
    if not window:
        return None

    n = len(window)
    valid_count = sum(1 for r in window if r.get("sensor_valid", True))
    sensor_valid_ratio = valid_count / n if n > 0 else 0.0

    if valid_count < 5:
        return None  # Insufficient valid data

    # Collect per-axis time series
    ax_vals = _valid_values(window, "accel_x")
    ay_vals = _valid_values(window, "accel_y")
    # Use gravity-compensated Z (dynamic component only)
    azc_vals = _valid_values(window, "accel_z_comp")
    # Fall back to raw accel_z minus gravity if comp not present
    if not azc_vals:
        az_raw = _valid_values(window, "accel_z")
        azc_vals = [v - GRAVITY_MS2 for v in az_raw]

    gx_vals = _valid_values(window, "gyro_x")
    gy_vals = _valid_values(window, "gyro_y")
    gz_vals = _valid_values(window, "gyro_z")

    spd_vals = _valid_values(window, "vehicle_speed")

    # Jerk: first difference of acceleration
    def _jerk_max(vals: list[float]) -> float:
        if len(vals) < 2:
            return 0.0
        diffs = [abs(vals[i + 1] - vals[i]) for i in range(len(vals) - 1)]
        return max(diffs)

    # Acceleration magnitude (using dynamic axes only)
    mag_vals = []
    for r in window:
        if not r.get("sensor_valid", True):
            continue
        ax = r.get("accel_x")
        ay = r.get("accel_y")
        azc = r.get("accel_z_comp")
        # Compose magnitude from available axes
        ax_v = ax if (ax is not None and math.isfinite(ax)) else 0.0
        ay_v = ay if (ay is not None and math.isfinite(ay)) else 0.0
        azc_v = azc if (azc is not None and math.isfinite(azc)) else 0.0
        mag_vals.append(math.sqrt(ax_v**2 + ay_v**2 + azc_v**2))

    gyro_mag_vals = []
    for r in window:
        gx = r.get("gyro_x", 0.0) or 0.0
        gy = r.get("gyro_y", 0.0) or 0.0
        gz = r.get("gyro_z", 0.0) or 0.0
        gyro_mag_vals.append(math.sqrt(gx**2 + gy**2 + gz**2))

    speed_delta = (
        spd_vals[-1] - spd_vals[0] if len(spd_vals) >= 2 else 0.0
    )

    # Yaw rate = gyro_z (positive = turning left in our frame)
    yaw_vals = gz_vals

    features: dict[str, float] = {
        # --- Longitudinal (X) ---
        "accel_x_mean": _mean(ax_vals),
        "accel_x_std": _std(ax_vals),
        "accel_x_min": _safe_min(ax_vals),
        "accel_x_max": _safe_max(ax_vals),
        "accel_x_range": _safe_max(ax_vals) - _safe_min(ax_vals),
        "accel_x_peak_abs": _peak_abs(ax_vals),
        # --- Lateral (Y) ---
        "accel_y_mean": _mean(ay_vals),
        "accel_y_std": _std(ay_vals),
        "accel_y_min": _safe_min(ay_vals),
        "accel_y_max": _safe_max(ay_vals),
        "accel_y_range": _safe_max(ay_vals) - _safe_min(ay_vals),
        "accel_y_peak_abs": _peak_abs(ay_vals),
        # --- Vertical (Z, gravity-compensated) ---
        "accel_z_comp_mean": _mean(azc_vals),
        "accel_z_comp_std": _std(azc_vals),
        "accel_z_comp_peak_abs": _peak_abs(azc_vals),
        # --- Magnitude ---
        "accel_mag_mean": _mean(mag_vals),
        "accel_mag_std": _std(mag_vals),
        "accel_mag_max": _safe_max(mag_vals),
        # --- Jerk ---
        "jerk_x_max": _jerk_max(ax_vals),
        "jerk_y_max": _jerk_max(ay_vals),
        # --- Gyroscope (X: pitch rate) ---
        "gyro_x_mean": _mean(gx_vals),
        "gyro_x_std": _std(gx_vals),
        "gyro_x_peak_abs": _peak_abs(gx_vals),
        # --- Gyroscope (Y: roll rate) ---
        "gyro_y_mean": _mean(gy_vals),
        "gyro_y_std": _std(gy_vals),
        "gyro_y_peak_abs": _peak_abs(gy_vals),
        # --- Gyroscope (Z: yaw rate) ---
        "gyro_z_mean": _mean(gz_vals),
        "gyro_z_std": _std(gz_vals),
        "gyro_z_peak_abs": _peak_abs(gz_vals),
        # --- Gyroscope magnitude ---
        "gyro_mag_mean": _mean(gyro_mag_vals),
        "gyro_mag_max": _safe_max(gyro_mag_vals),
        # --- Yaw rate ---
        "yaw_rate_mean": _mean(yaw_vals),
        "yaw_rate_max": _safe_max(yaw_vals),
        # --- Speed ---
        "speed_mean": _mean(spd_vals),
        "speed_max": _safe_max(spd_vals),
        "speed_delta": speed_delta,
        # --- Quality ---
        "sensor_valid_ratio": sensor_valid_ratio,
    }

    return features


def feature_vector(
    features: dict[str, float],
    feature_names: list[str] | None = None,
) -> list[float]:
    """
    Return an ordered feature vector aligned to FEATURE_NAMES.

    Missing keys default to 0.0 to maintain fixed vector length.
    """
    if feature_names is None:
        feature_names = FEATURE_NAMES
    return [features.get(name, 0.0) for name in feature_names]


def extract_window_label(window: list[dict[str, Any]]) -> str:
    """
    Determine the ground-truth label for a window by majority vote.
    Normal driving wins ties.
    """
    label_counts: dict[str, int] = {}
    for r in window:
        lbl = r.get("behaviour_label", "NORMAL")
        label_counts[lbl] = label_counts.get(lbl, 0) + 1

    if not label_counts:
        return "NORMAL"

    return max(label_counts, key=lambda k: label_counts[k])
