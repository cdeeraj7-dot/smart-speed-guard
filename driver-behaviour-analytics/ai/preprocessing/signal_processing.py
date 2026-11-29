"""
Signal Processing
===================
Filtering, gravity compensation, and validation of raw telemetry
records prior to windowing and feature extraction.

Unit conventions (normalised in this module):
  Acceleration: m/s² (input must already be in m/s²; see conversion note)
  Angular rate: deg/s
  Speed:        km/h
  Time:         ms

Unit conversion note:
  The existing Smart Speed Guard bridge contract reports accelerometer
  values in m/s². The existing real telemetry CSV reports raw
  MPU6050 values which may be in g. A conversion point
  (ACCEL_INPUT_IS_G) is provided for future real-sensor integration.

Coordinate frame (configurable for real mounting):
  X — longitudinal (+forward)
  Y — lateral       (+left)
  Z — vertical      (+up, carries +g gravity)
"""

from __future__ import annotations

import math
from typing import Any

# Set to True if raw accel input arrives in g-units and needs conversion
# to m/s². Synthetic data is already m/s², so default is False.
ACCEL_INPUT_IS_G = False
G_TO_MS2 = 9.80665


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

VALID_ACCEL_RANGE_MS2 = 30.0    # beyond ±3 g is physically implausible here
VALID_GYRO_RANGE_DEGS = 500.0
VALID_SPEED_RANGE_KMH = 160.0


def validate_record(record: dict[str, Any]) -> tuple[bool, list[str]]:
    """
    Validate a single telemetry record.

    Returns:
        (is_valid, reasons): overall validity and list of reason strings
        for each invalid field.
    """
    reasons: list[str] = []
    ok = True

    required_numeric = [
        "timestamp_ms",
        "vehicle_speed",
        "accel_x",
        "accel_y",
        "accel_z",
        "gyro_x",
        "gyro_y",
        "gyro_z",
    ]

    for field_name in required_numeric:
        value = record.get(field_name)
        if value is None:
            reasons.append(f"missing {field_name}")
            ok = False
            continue
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            reasons.append(f"{field_name} is NaN/inf")
            ok = False
            continue
        if not isinstance(value, (int, float)):
            reasons.append(f"{field_name} non-numeric")
            ok = False
            continue
        if field_name == "timestamp_ms" and value < 0:
            reasons.append("timestamp_ms negative")
            ok = False

    if not ok:
        return ok, reasons

    # Sensor-validity flag: when False, accelerometer fields are treated
    # as unavailable. Gyro fields have their own validity check below.
    if not record.get("sensor_valid", True):
        reasons.append("sensor_valid false — accel fields unavailable")
        # Not fatal for the whole record; accel must be excluded later

    # Range checks (only when sensor_valid)
    if record.get("sensor_valid", True):
        for axis in ("accel_x", "accel_y", "accel_z"):
            val = record.get(axis)
            if val is not None and abs(val) > VALID_ACCEL_RANGE_MS2:
                reasons.append(f"{axis} out of physical range: {val}")
        for axis in ("gyro_x", "gyro_y", "gyro_z"):
            val = record.get(axis)
            if val is not None and abs(val) > VALID_GYRO_RANGE_DEGS:
                reasons.append(f"{axis} out of physical range: {val}")

    speed = record.get("vehicle_speed")
    if speed is not None and not (0 <= speed <= VALID_SPEED_RANGE_KMH):
        reasons.append(f"vehicle_speed out of range: {speed}")

    return ok, reasons


# ---------------------------------------------------------------------------
# Unit conversion
# ---------------------------------------------------------------------------

def normalize_units(record: dict[str, Any]) -> dict[str, Any]:
    """
    Return a copy of the record with accelerometer values converted to
    m/s² if the input was in g-units. Controlled by ACCEL_INPUT_IS_G.
    """
    result = dict(record)
    if ACCEL_INPUT_IS_G:
        for axis in ("accel_x", "accel_y", "accel_z"):
            if axis in result and result[axis] is not None:
                result[axis] = result[axis] * G_TO_MS2
    return result


# ---------------------------------------------------------------------------
# Gravity compensation
# ---------------------------------------------------------------------------

def gravity_compensate(record: dict[str, Any]) -> dict[str, Any]:
    """
    Return a copy of the record where accel_z has the gravity component
    removed, leaving only dynamic vertical acceleration.

    For real sensor integration with a different mounting orientation,
    change GRAVITY_AXIS in config/settings.py, or override the
    gravity vector here.
    """
    result = dict(record)
    if result.get("sensor_valid", True):
        z = result.get("accel_z")
        if z is not None:
            result["accel_z_comp"] = z - G_TO_MS2
        # Lateral and longitudinal axes carry no gravity component in
        # the reference orientation.
        result["accel_x_dyn"] = result.get("accel_x", 0.0)
        result["accel_y_dyn"] = result.get("accel_y", 0.0)
    else:
        result["accel_z_comp"] = None
        result["accel_x_dyn"] = None
        result["accel_y_dyn"] = None
    return result


# ---------------------------------------------------------------------------
# Low-pass filtering (Butterworth, no SciPy dependency)
# ---------------------------------------------------------------------------

class LowPassFilter:
    """
    1st-order IIR low-pass filter, applied per axis.
    Chosen over a full Butterworth implementation to keep the runtime
    dependency footprint minimal for the UNO Q target.

    alpha = dt / (RC + dt), where RC = 1 / (2*pi*fc)
    """

    def __init__(self, cutoff_hz: float, sample_interval_ms: int = 20):
        if cutoff_hz <= 0:
            raise ValueError("cutoff_hz must be positive")
        self._dt = sample_interval_ms / 1000.0
        rc = 1.0 / (2.0 * math.pi * cutoff_hz)
        self._alpha = self._dt / (rc + self._dt)
        self._state: dict[str, float] = {}

    def reset(self) -> None:
        self._state.clear()

    def filter(self, key: str, value: float | None) -> float | None:
        """
        Filter a single value for the named signal key.
        Returns None if input is None (invalid sample passthrough).
        """
        if value is None or (isinstance(value, float) and math.isnan(value)):
            return None
        prev = self._state.get(key, value)
        filtered = prev + self._alpha * (value - prev)
        self._state[key] = filtered
        return filtered


# ---------------------------------------------------------------------------
# Pipeline: raw records → validated, filtered, gravity-compensated records
# ---------------------------------------------------------------------------

def preprocess_records(
    records: list[dict[str, Any]],
    lpf_cutoff_hz: float = 15.0,
    sample_interval_ms: int = 20,
) -> list[dict[str, Any]]:
    """
    Full preprocessing pipeline for a batch of telemetry records.

    Steps:
      1. Unit normalisation (g → m/s² if configured)
      2. Timestamp ordering and gap flagging
      3. Validation (invalid fields flagged, not silently zeroed)
      4. Low-pass filtering of accel channels
      5. Gravity compensation of Z-axis

    Invalid accelerometer samples are marked with sensor_valid=False and
    their accel fields set to None (NOT zero). The feature extractor
    skips None values.
    """
    if not records:
        return []

    # Sort by timestamp
    records = sorted(records, key=lambda r: r.get("timestamp_ms", 0))

    lpf = LowPassFilter(lpf_cutoff_hz, sample_interval_ms)

    processed: list[dict[str, Any]] = []
    last_ts = None
    expected_interval = sample_interval_ms

    for record in records:
        out = normalize_units(record)
        valid, reasons = validate_record(out)

        out["valid"] = valid
        out["invalid_reasons"] = reasons

        ts = out.get("timestamp_ms")

        # Timestamp gap flag
        if last_ts is not None and ts is not None:
            gap = ts - last_ts
            out["timestamp_gap"] = gap
            if gap > expected_interval * 3:
                out["gap_flag"] = True
                out["valid"] = False
                out["invalid_reasons"] = out.get("invalid_reasons", []) + [
                    f"timestamp gap {gap} ms exceeds tolerance"
                ]
            else:
                out["gap_flag"] = False
        else:
            out["timestamp_gap"] = 0
            out["gap_flag"] = False

        if ts is not None:
            last_ts = ts

        # Sensor validity and invalid-measurement handling
        if out.get("sensor_valid", True):
            # Filter acceleration channels
            ax = lpf.filter("ax", out.get("accel_x"))
            ay = lpf.filter("ay", out.get("accel_y"))
            # Z is filtered AFTER gravity removal to avoid filtering the DC
            # gravity component (it would delay gravity tracking).
            out["accel_x"] = ax
            out["accel_y"] = ay

            # Gravity compensation then filter the dynamic component
            z_raw = out.get("accel_z")
            if z_raw is not None:
                z_dyn = z_raw - G_TO_MS2
                out["accel_z"] = z_raw  # keep raw
                out["accel_z_comp"] = lpf.filter("azc", z_dyn)
            else:
                out["accel_z"] = None
                out["accel_z_comp"] = None
        else:
            # Invalid: mark all accel fields as None
            out["accel_x"] = None
            out["accel_y"] = None
            out["accel_z"] = None
            out["accel_z_comp"] = None

        processed.append(out)

    return processed


# ---------------------------------------------------------------------------
# CSV loading
# ---------------------------------------------------------------------------

def load_telemetry_csv(path) -> list[dict[str, Any]]:
    """
    Load a telemetry CSV (synthetic dataset format) into a list of dicts.
    Handles boolean parsing for sensor_valid.
    """
    import csv as _csv
    from pathlib import Path

    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Telemetry file not found: {path}")

    records: list[dict[str, Any]] = []
    with open(path, newline="", encoding="utf-8") as fh:
        reader = _csv.DictReader(fh)
        for row in reader:
            rec: dict[str, Any] = {}
            for key, value in row.items():
                if key == "sensor_valid":
                    rec[key] = str(value).strip().lower() in ("true", "1", "yes")
                elif key in (
                    "timestamp_ms",
                    "event_start",
                    "event_end",
                ):
                    rec[key] = int(float(value))
                elif key in (
                    "vehicle_speed",
                    "accel_x",
                    "accel_y",
                    "accel_z",
                    "gyro_x",
                    "gyro_y",
                    "gyro_z",
                    "event_duration",
                ):
                    rec[key] = float(value)
                else:
                    rec[key] = value
            records.append(rec)
    return records
