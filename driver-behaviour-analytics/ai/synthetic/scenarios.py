"""
Driving Scenario Definitions
==============================
Each scenario defines the physics of a driving event as a parameterised
time-series profile. The generator uses these definitions to build
complete synthetic driving sessions.

Coordinate frame (matches config/settings.py):
  X — longitudinal, positive forward (braking = negative X)
  Y — lateral,       positive left   (left turn = positive Y)
  Z — vertical,      positive up     (gravity = +9.81 m/s²)

Units:
  Acceleration: m/s²
  Angular rate: deg/s
  Speed:        km/h
  Time:         seconds
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable

from config.settings import BEHAVIOUR_NORMAL


@dataclass
class ScenarioProfile:
    """Parametric profile for one driving event."""
    name: str
    label: str                    # behaviour class label
    duration_range_s: tuple[float, float]
    speed_range_kmh: tuple[float, float]
    # Peak signal amplitudes (m/s²)
    accel_x_peak_range: tuple[float, float]
    accel_y_peak_range: tuple[float, float]
    accel_z_noise_range: tuple[float, float]
    # Peak gyroscope amplitudes (deg/s)
    gyro_z_peak_range: tuple[float, float]
    # Severity classification
    severity_fn: Callable[[float], str]


def _braking_severity(peak_decel: float) -> str:
    """Classify harsh-braking severity by peak deceleration magnitude."""
    if peak_decel < 3.0:
        return "LOW"
    if peak_decel < 6.0:
        return "MEDIUM"
    if peak_decel < 9.0:
        return "HIGH"
    return "CRITICAL"


def _accel_severity(peak_accel: float) -> str:
    if peak_accel < 2.5:
        return "LOW"
    if peak_accel < 5.0:
        return "MEDIUM"
    if peak_accel < 8.0:
        return "HIGH"
    return "CRITICAL"


def _turn_severity(peak_lateral: float) -> str:
    if peak_lateral < 2.0:
        return "LOW"
    if peak_lateral < 4.0:
        return "MEDIUM"
    if peak_lateral < 7.0:
        return "HIGH"
    return "CRITICAL"


def _normal_severity(_: float) -> str:
    return "NONE"


# ---------------------------------------------------------------------------
# Normal driving
# ---------------------------------------------------------------------------

NORMAL_DRIVING = ScenarioProfile(
    name="Normal Driving",
    label=BEHAVIOUR_NORMAL,
    duration_range_s=(2.0, 8.0),
    speed_range_kmh=(20.0, 80.0),
    accel_x_peak_range=(0.3, 1.2),    # gentle accel/decel
    accel_y_peak_range=(0.2, 0.8),    # gentle cornering
    accel_z_noise_range=(0.1, 0.4),   # road vibration
    gyro_z_peak_range=(5.0, 20.0),    # gentle yaw
    severity_fn=_normal_severity,
)

# ---------------------------------------------------------------------------
# Harsh Braking
# ---------------------------------------------------------------------------

HARSH_BRAKING = ScenarioProfile(
    name="Harsh Braking",
    label="HARSH_BRAKING",
    duration_range_s=(0.8, 2.5),
    speed_range_kmh=(40.0, 110.0),
    accel_x_peak_range=(3.5, 11.0),   # negative X (deceleration)
    accel_y_peak_range=(0.1, 0.8),    # slight lateral from road
    accel_z_noise_range=(0.2, 0.6),
    gyro_z_peak_range=(3.0, 15.0),
    severity_fn=_braking_severity,
)

# ---------------------------------------------------------------------------
# Rapid Acceleration
# ---------------------------------------------------------------------------

RAPID_ACCELERATION = ScenarioProfile(
    name="Rapid Acceleration",
    label="RAPID_ACCELERATION",
    duration_range_s=(1.0, 3.0),
    speed_range_kmh=(10.0, 70.0),
    accel_x_peak_range=(2.8, 9.0),    # positive X
    accel_y_peak_range=(0.1, 0.6),
    accel_z_noise_range=(0.2, 0.5),
    gyro_z_peak_range=(2.0, 10.0),
    severity_fn=_accel_severity,
)

# ---------------------------------------------------------------------------
# Sudden Left Turn
# ---------------------------------------------------------------------------

SUDDEN_LEFT_TURN = ScenarioProfile(
    name="Sudden Left Turn",
    label="SUDDEN_LEFT_TURN",
    duration_range_s=(0.6, 2.0),
    speed_range_kmh=(25.0, 80.0),
    accel_x_peak_range=(0.3, 1.5),    # slight braking during turn
    accel_y_peak_range=(2.5, 9.0),    # positive Y = left lateral force
    accel_z_noise_range=(0.2, 0.5),
    gyro_z_peak_range=(30.0, 90.0),   # high yaw rate
    severity_fn=_turn_severity,
)

# ---------------------------------------------------------------------------
# Sudden Right Turn
# ---------------------------------------------------------------------------

SUDDEN_RIGHT_TURN = ScenarioProfile(
    name="Sudden Right Turn",
    label="SUDDEN_RIGHT_TURN",
    duration_range_s=(0.6, 2.0),
    speed_range_kmh=(25.0, 80.0),
    accel_x_peak_range=(0.3, 1.5),
    accel_y_peak_range=(2.5, 9.0),    # will be negated for rightward
    accel_z_noise_range=(0.2, 0.5),
    gyro_z_peak_range=(30.0, 90.0),   # will be negated
    severity_fn=_turn_severity,
)

# ---------------------------------------------------------------------------
# Normal Cornering (not classified as sudden turn)
# ---------------------------------------------------------------------------

NORMAL_CORNERING_LEFT = ScenarioProfile(
    name="Normal Left Cornering",
    label=BEHAVIOUR_NORMAL,
    duration_range_s=(1.5, 4.0),
    speed_range_kmh=(20.0, 60.0),
    accel_x_peak_range=(0.2, 0.8),
    accel_y_peak_range=(0.5, 1.8),    # sub-threshold lateral
    accel_z_noise_range=(0.1, 0.4),
    gyro_z_peak_range=(10.0, 28.0),
    severity_fn=_normal_severity,
)

NORMAL_CORNERING_RIGHT = ScenarioProfile(
    name="Normal Right Cornering",
    label=BEHAVIOUR_NORMAL,
    duration_range_s=(1.5, 4.0),
    speed_range_kmh=(20.0, 60.0),
    accel_x_peak_range=(0.2, 0.8),
    accel_y_peak_range=(0.5, 1.8),
    accel_z_noise_range=(0.1, 0.4),
    gyro_z_peak_range=(10.0, 28.0),
    severity_fn=_normal_severity,
)

# Normal deceleration (not harsh braking)
NORMAL_DECELERATION = ScenarioProfile(
    name="Normal Deceleration",
    label=BEHAVIOUR_NORMAL,
    duration_range_s=(1.0, 4.0),
    speed_range_kmh=(20.0, 80.0),
    accel_x_peak_range=(0.5, 2.5),
    accel_y_peak_range=(0.1, 0.5),
    accel_z_noise_range=(0.1, 0.3),
    gyro_z_peak_range=(2.0, 12.0),
    severity_fn=_normal_severity,
)

# Normal acceleration
NORMAL_ACCELERATION = ScenarioProfile(
    name="Normal Acceleration",
    label=BEHAVIOUR_NORMAL,
    duration_range_s=(1.0, 4.0),
    speed_range_kmh=(10.0, 60.0),
    accel_x_peak_range=(0.5, 2.3),
    accel_y_peak_range=(0.1, 0.5),
    accel_z_noise_range=(0.1, 0.3),
    gyro_z_peak_range=(2.0, 10.0),
    severity_fn=_normal_severity,
)


# Scenario mix: (profile, relative_weight)
# NOTE: Event scenarios are intentionally over-represented relative to a
# real-world trip so that rare classes have enough training windows.
# The behaviour distribution of a real trip is dominated by NORMAL; that
# realism is handled by the scoring engine (event frequency), not the mix.
SCENARIO_MIX: list[tuple[ScenarioProfile, float]] = [
    (NORMAL_DRIVING, 24.0),
    (NORMAL_ACCELERATION, 10.0),
    (NORMAL_DECELERATION, 10.0),
    (NORMAL_CORNERING_LEFT, 7.0),
    (NORMAL_CORNERING_RIGHT, 7.0),
    (HARSH_BRAKING, 11.0),
    (RAPID_ACCELERATION, 11.0),
    (SUDDEN_LEFT_TURN, 10.0),
    (SUDDEN_RIGHT_TURN, 10.0),
]
