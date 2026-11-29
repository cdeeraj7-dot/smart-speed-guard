"""
Synthetic Telemetry Generator
================================
Generates realistic timestamped vehicle telemetry for driver behaviour
analytics development. All output is clearly identified as generated
development data and must never be represented as real vehicle measurements.

Output CSV columns:
  timestamp_ms, session_id, vehicle_speed,
  accel_x, accel_y, accel_z,
  gyro_x, gyro_y, gyro_z,
  behaviour_label, event_id, event_severity,
  event_duration, event_start, event_end,
  sensor_valid, data_source

data_source is always "GENERATED_DEVELOPMENT_DATA".
"""

from __future__ import annotations

import csv
import json
import math
import os
import random
import time
from pathlib import Path
from typing import Generator

from ai.synthetic.scenarios import (
    SCENARIO_MIX,
    ScenarioProfile,
    NORMAL_DRIVING,
)

# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

GRAVITY_MS2 = 9.81


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _half_sine(t: float, duration: float, peak: float) -> float:
    """Return a half-sine pulse: starts and ends at 0, peaks at mid-point."""
    if duration <= 0:
        return 0.0
    phase = math.pi * t / duration
    return peak * math.sin(phase)


def _ramp_up_down(t: float, duration: float, peak: float) -> float:
    """Linear ramp-up for first half, ramp-down for second half."""
    if duration <= 0:
        return 0.0
    half = duration / 2.0
    if t <= half:
        return peak * (t / half)
    return peak * (1.0 - (t - half) / half)


def _spike(t: float, duration: float, peak: float) -> float:
    """Triangular spike: sharp onset, quick decay — typical of braking."""
    if duration <= 0:
        return 0.0
    onset = duration * 0.25
    if t <= onset:
        return peak * (t / onset)
    return peak * max(0.0, 1.0 - (t - onset) / (duration - onset))


def _pick_weighted(
    rng: random.Random,
    items: list[tuple[ScenarioProfile, float]],
) -> ScenarioProfile:
    total = sum(w for _, w in items)
    r = rng.uniform(0, total)
    cumulative = 0.0
    for profile, weight in items:
        cumulative += weight
        if r <= cumulative:
            return profile
    return items[-1][0]


# ---------------------------------------------------------------------------
# Single-scenario sample sequence
# ---------------------------------------------------------------------------

def _generate_scenario_samples(
    rng: random.Random,
    profile: ScenarioProfile,
    start_time_ms: int,
    start_speed_kmh: float,
    session_id: str,
    event_id: str,
    sample_interval_ms: int = 20,
) -> list[dict]:
    """
    Generate all 50 Hz telemetry samples for one driving scenario.

    Returns list of records (dicts). Each sample has sensor_valid=True
    unless a simulated dropout is triggered.
    """
    duration_s = rng.uniform(*profile.duration_range_s)
    n_samples = max(1, int(duration_s * 1000 / sample_interval_ms))

    # Physical parameters for this event
    accel_x_peak = rng.uniform(*profile.accel_x_peak_range)
    accel_y_peak = rng.uniform(*profile.accel_y_peak_range)
    accel_z_noise_amp = rng.uniform(*profile.accel_z_noise_range)
    gyro_z_peak = rng.uniform(*profile.gyro_z_peak_range)

    # Sensor bias (constant per session, small)
    bias_x = rng.gauss(0, 0.05)
    bias_y = rng.gauss(0, 0.05)
    bias_z = rng.gauss(0, 0.05)
    gyro_bias_x = rng.gauss(0, 0.3)
    gyro_bias_y = rng.gauss(0, 0.3)
    gyro_bias_z = rng.gauss(0, 0.3)

    # Drift accumulators
    drift_x = 0.0
    drift_y = 0.0

    # Speed evolution during scenario
    speed_target_kmh = rng.uniform(*profile.speed_range_kmh)
    speed_kmh = start_speed_kmh

    # Dropout simulation: ~0.5% of samples have invalid sensors
    dropout_prob = 0.005

    records = []
    event_start_ms = start_time_ms
    event_end_ms = start_time_ms + int(duration_s * 1000)

    label = profile.label

    # Determine severity based on actual peak values
    if label in ("HARSH_BRAKING",):
        severity = profile.severity_fn(accel_x_peak)
    elif label in ("RAPID_ACCELERATION",):
        severity = profile.severity_fn(accel_x_peak)
    elif label in ("SUDDEN_LEFT_TURN", "SUDDEN_RIGHT_TURN"):
        severity = profile.severity_fn(accel_y_peak)
    else:
        severity = "NONE"

    for i in range(n_samples):
        t = i * sample_interval_ms / 1000.0
        ts_ms = start_time_ms + i * sample_interval_ms

        # --- Generate directional accelerations based on event type ---
        if label == "HARSH_BRAKING":
            # Strong negative X (deceleration), small lateral
            ax_signal = -_spike(t, duration_s, accel_x_peak)
            ay_signal = rng.gauss(0, accel_y_peak * 0.3)
        elif label == "RAPID_ACCELERATION":
            # Strong positive X, small lateral
            ax_signal = _ramp_up_down(t, duration_s, accel_x_peak)
            ay_signal = rng.gauss(0, accel_y_peak * 0.2)
        elif label == "SUDDEN_LEFT_TURN":
            # Positive Y (leftward centripetal), small braking in X
            ax_signal = -_half_sine(t, duration_s, accel_x_peak * 0.4)
            ay_signal = _half_sine(t, duration_s, accel_y_peak)
        elif label == "SUDDEN_RIGHT_TURN":
            # Negative Y (rightward centripetal)
            ax_signal = -_half_sine(t, duration_s, accel_x_peak * 0.4)
            ay_signal = -_half_sine(t, duration_s, accel_y_peak)
        else:
            # Normal driving / normal cornering / normal accel-decel
            ax_signal = rng.gauss(0, accel_x_peak * 0.4)
            ay_signal = rng.gauss(0, accel_y_peak * 0.4)

        # Gyroscope Z (yaw rate)
        if label in ("SUDDEN_LEFT_TURN",):
            gz_signal = _half_sine(t, duration_s, gyro_z_peak)
        elif label in ("SUDDEN_RIGHT_TURN",):
            gz_signal = -_half_sine(t, duration_s, gyro_z_peak)
        elif label in ("NORMAL",) and "Cornering" not in profile.name:
            gz_signal = rng.gauss(0, 5.0)
        else:
            gz_signal = rng.gauss(0, gyro_z_peak * 0.3)

        # Road vibration on Z (always present, gravity compensated below)
        az_vib = _clamp(rng.gauss(0, accel_z_noise_amp), -1.5, 1.5)

        # Sensor noise (white)
        noise_std = 0.08
        ax_noise = rng.gauss(0, noise_std)
        ay_noise = rng.gauss(0, noise_std)
        az_noise = rng.gauss(0, noise_std * 0.5)
        gx_noise = rng.gauss(0, 0.4)
        gy_noise = rng.gauss(0, 0.4)
        gz_noise = rng.gauss(0, 0.6)

        # Drift accumulation (very slow)
        drift_x += rng.gauss(0, 0.001)
        drift_y += rng.gauss(0, 0.001)
        drift_x = _clamp(drift_x, -0.3, 0.3)
        drift_y = _clamp(drift_y, -0.3, 0.3)

        # Compose final accelerometer readings
        # Z carries gravity component (+9.81) plus vibration
        accel_x = ax_signal + bias_x + drift_x + ax_noise
        accel_y = ay_signal + bias_y + drift_y + ay_noise
        accel_z = GRAVITY_MS2 + az_vib + bias_z + az_noise

        gyro_x = gyro_bias_x + gx_noise
        gyro_y = gyro_bias_y + gy_noise
        gyro_z = gz_signal + gyro_bias_z + gz_noise

        # Speed update (simple first-order dynamics)
        speed_kmh += (speed_target_kmh - speed_kmh) * 0.05
        speed_kmh = _clamp(speed_kmh, 0.0, 130.0)

        # Sensor dropout
        sensor_valid = rng.random() > dropout_prob

        records.append({
            "timestamp_ms": ts_ms,
            "session_id": session_id,
            "vehicle_speed": round(speed_kmh, 2),
            "accel_x": round(accel_x, 6),
            "accel_y": round(accel_y, 6),
            "accel_z": round(accel_z, 6),
            "gyro_x": round(gyro_x, 6),
            "gyro_y": round(gyro_y, 6),
            "gyro_z": round(gyro_z, 6),
            "behaviour_label": label,
            "event_id": event_id,
            "event_severity": severity,
            "event_duration": round(duration_s, 3),
            "event_start": event_start_ms,
            "event_end": event_end_ms,
            "sensor_valid": sensor_valid,
            "data_source": "GENERATED_DEVELOPMENT_DATA",
        })

    return records


# ---------------------------------------------------------------------------
# Session generator
# ---------------------------------------------------------------------------

def _generate_session(
    rng: random.Random,
    session_index: int,
    start_time_ms: int,
    target_samples: int,
    sample_interval_ms: int = 20,
) -> list[dict]:
    """Generate one complete driving session."""
    session_id = f"SYN_S{session_index:04d}"
    records: list[dict] = []
    current_time_ms = start_time_ms
    current_speed = rng.uniform(20.0, 50.0)
    event_counter = 0

    while len(records) < target_samples:
        profile = _pick_weighted(rng, SCENARIO_MIX)
        event_id = f"{session_id}_E{event_counter:04d}"
        event_counter += 1

        samples = _generate_scenario_samples(
            rng=rng,
            profile=profile,
            start_time_ms=current_time_ms,
            start_speed_kmh=current_speed,
            session_id=session_id,
            event_id=event_id,
            sample_interval_ms=sample_interval_ms,
        )
        records.extend(samples)

        # Speed at end of scenario (last sample)
        if samples:
            current_speed = samples[-1]["vehicle_speed"]

        current_time_ms += len(samples) * sample_interval_ms

    return records[:target_samples]


# ---------------------------------------------------------------------------
# Public API — dataset mode
# ---------------------------------------------------------------------------

TELEMETRY_COLUMNS = [
    "timestamp_ms",
    "session_id",
    "vehicle_speed",
    "accel_x",
    "accel_y",
    "accel_z",
    "gyro_x",
    "gyro_y",
    "gyro_z",
    "behaviour_label",
    "event_id",
    "event_severity",
    "event_duration",
    "event_start",
    "event_end",
    "sensor_valid",
    "data_source",
]


def generate_dataset(
    output_path: str | Path,
    n_sessions: int = 20,
    n_samples: int = 50_000,
    seed: int = 42,
    sample_interval_ms: int = 20,
) -> dict:
    """
    Generate a reproducible labelled synthetic driving dataset.

    Args:
        output_path: Path for the output CSV file.
        n_sessions:  Number of independent driving sessions.
        n_samples:   Approximate total number of samples.
        seed:        Random seed for reproducibility.
        sample_interval_ms: Sampling interval in milliseconds.

    Returns:
        Metadata dict describing what was generated.
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    rng = random.Random(seed)
    samples_per_session = max(1, n_samples // n_sessions)

    all_records: list[dict] = []
    session_start_ms = 0
    session_gap_ms = 60_000  # 1 minute between sessions

    for i in range(n_sessions):
        session_records = _generate_session(
            rng=rng,
            session_index=i,
            start_time_ms=session_start_ms,
            target_samples=samples_per_session,
            sample_interval_ms=sample_interval_ms,
        )
        all_records.extend(session_records)
        session_start_ms += (
            len(session_records) * sample_interval_ms + session_gap_ms
        )

    # Write CSV
    with open(output_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=TELEMETRY_COLUMNS)
        writer.writeheader()
        writer.writerows(all_records)

    # Count per-class samples
    label_counts: dict[str, int] = {}
    for rec in all_records:
        lbl = rec["behaviour_label"]
        label_counts[lbl] = label_counts.get(lbl, 0) + 1

    metadata = {
        "data_source": "GENERATED_DEVELOPMENT_DATA",
        "generation_timestamp_utc": time.strftime(
            "%Y-%m-%dT%H:%M:%SZ", time.gmtime()
        ),
        "seed": seed,
        "n_sessions": n_sessions,
        "n_samples_requested": n_samples,
        "n_samples_generated": len(all_records),
        "sample_interval_ms": sample_interval_ms,
        "sample_rate_hz": 1000 // sample_interval_ms,
        "output_path": str(output_path),
        "label_distribution": label_counts,
        "feature_schema_version": "1.0",
        "note": (
            "This dataset was synthetically generated for development "
            "and testing. It does not represent real vehicle measurements."
        ),
    }

    # Save metadata alongside CSV
    meta_path = output_path.with_suffix(".meta.json")
    with open(meta_path, "w", encoding="utf-8") as fh:
        json.dump(metadata, fh, indent=2)

    return metadata


# ---------------------------------------------------------------------------
# Public API — live simulator mode
# ---------------------------------------------------------------------------

def live_telemetry_stream(
    seed: int | None = None,
    sample_interval_ms: int = 20,
) -> Generator[dict, None, None]:
    """
    Continuously yield synthetic telemetry records at 50 Hz, mixing
    normal driving with randomly occurring events.

    This generator never terminates. The caller is responsible for
    buffering and rate-limiting.

    Yields:
        One telemetry record (dict) per call.
    """
    rng = random.Random(seed)
    session_id = "LIVE_SYN_S0000"
    current_time_ms = int(time.time() * 1000)
    current_speed = rng.uniform(30.0, 60.0)
    event_counter = 0

    while True:
        profile = _pick_weighted(rng, SCENARIO_MIX)
        event_id = f"{session_id}_E{event_counter:04d}"
        event_counter += 1

        samples = _generate_scenario_samples(
            rng=rng,
            profile=profile,
            start_time_ms=current_time_ms,
            start_speed_kmh=current_speed,
            session_id=session_id,
            event_id=event_id,
            sample_interval_ms=sample_interval_ms,
        )

        for sample in samples:
            yield sample

        if samples:
            current_speed = samples[-1]["vehicle_speed"]

        current_time_ms += len(samples) * sample_interval_ms


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys

    output = sys.argv[1] if len(sys.argv) > 1 else "data/synthetic/telemetry_dataset.csv"
    n_sessions = int(sys.argv[2]) if len(sys.argv) > 2 else 20
    n_samples = int(sys.argv[3]) if len(sys.argv) > 3 else 50_000
    seed = int(sys.argv[4]) if len(sys.argv) > 4 else 42

    print(f"Generating synthetic dataset -> {output}")
    meta = generate_dataset(output, n_sessions=n_sessions, n_samples=n_samples, seed=seed)
    print(f"Generated {meta['n_samples_generated']:,} samples across {n_sessions} sessions")
    print("Label distribution:")
    for lbl, count in sorted(meta["label_distribution"].items()):
        pct = 100.0 * count / meta["n_samples_generated"]
        print(f"  {lbl:<28s}: {count:6,}  ({pct:5.1f}%)")
    print(f"Metadata saved to {output.replace('.csv', '.meta.json')}")
