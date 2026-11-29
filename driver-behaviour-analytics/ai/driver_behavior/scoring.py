"""
Driver Behaviour Score Engine
===============================
Computes a transparent, decomposed driver score between 0 and 100.

A higher score = smoother driving.

Architecture:
  - Four scoring dimensions with configurable weights.
  - Each dimension starts at 100 and accumulates penalties from events.
  - A smoothed rolling score is maintained using EMA.
  - A trip-level final score is calculated at session end.
  - Invalid or missing data periods are excluded, not penalised.

Weights (from config/settings.py, prototype values):
  Braking:       30 %
  Acceleration:  25 %
  Turning:       25 %
  Consistency:   20 %

Penalty table (per event, by severity):
  LOW:       -2  points
  MEDIUM:    -5  points
  HIGH:      -10 points
  CRITICAL:  -18 points

NOTE: These weights and penalty values are prototype parameters derived
from first principles. They have NOT been validated against real driving
data or automotive safety standards. Recalibration with real labelled
data is required before the score is used for consequential decisions.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from ai.driver_behavior.event_detector import DrivingEvent
from config.settings import (
    SCORE_WEIGHT_BRAKING,
    SCORE_WEIGHT_ACCELERATION,
    SCORE_WEIGHT_TURNING,
    SCORE_WEIGHT_CONSISTENCY,
    SCORE_PENALTY_LOW,
    SCORE_PENALTY_MEDIUM,
    SCORE_PENALTY_HIGH,
    SCORE_PENALTY_CRITICAL,
    SCORE_EMA_ALPHA,
    BEHAVIOUR_HARSH_BRAKING,
    BEHAVIOUR_RAPID_ACCELERATION,
    BEHAVIOUR_SUDDEN_LEFT,
    BEHAVIOUR_SUDDEN_RIGHT,
    BEHAVIOUR_NORMAL,
)


_PENALTY_MAP = {
    "LOW": SCORE_PENALTY_LOW,
    "MEDIUM": SCORE_PENALTY_MEDIUM,
    "HIGH": SCORE_PENALTY_HIGH,
    "CRITICAL": SCORE_PENALTY_CRITICAL,
    "NONE": 0.0,
}


@dataclass
class DimensionScore:
    """Score for a single dimension (0–100)."""
    name: str
    weight: float
    score: float = 100.0
    total_events: int = 0
    total_penalty: float = 0.0

    @property
    def weighted_contribution(self) -> float:
        return self.score * self.weight


@dataclass
class BehaviourScore:
    """
    Decomposed driver behaviour score snapshot.
    """
    overall: float
    braking: float
    acceleration: float
    turning: float
    consistency: float
    total_events: int
    valid_duration_ms: int
    invalid_duration_ms: int
    events_per_minute: float
    timestamp_ms: int

    def to_dict(self) -> dict:
        return {
            "overall": round(self.overall, 1),
            "braking": round(self.braking, 1),
            "acceleration": round(self.acceleration, 1),
            "turning": round(self.turning, 1),
            "consistency": round(self.consistency, 1),
            "total_events": self.total_events,
            "events_per_minute": round(self.events_per_minute, 2),
            "valid_duration_ms": self.valid_duration_ms,
            "invalid_duration_ms": self.invalid_duration_ms,
            "timestamp_ms": self.timestamp_ms,
        }


class ScoringEngine:
    """
    Maintains running dimension scores and computes overall driver score.

    Designed to be updated incrementally as new events arrive. The score
    smooths over time using EMA and does not jump sharply after one event.
    """

    def __init__(self, ema_alpha: float = SCORE_EMA_ALPHA) -> None:
        self._ema_alpha = ema_alpha
        self._dimensions = {
            BEHAVIOUR_HARSH_BRAKING: DimensionScore(
                "Braking", SCORE_WEIGHT_BRAKING
            ),
            BEHAVIOUR_RAPID_ACCELERATION: DimensionScore(
                "Acceleration", SCORE_WEIGHT_ACCELERATION
            ),
            BEHAVIOUR_SUDDEN_LEFT: DimensionScore(
                "Turning", SCORE_WEIGHT_TURNING
            ),
            BEHAVIOUR_SUDDEN_RIGHT: DimensionScore(
                "Turning", SCORE_WEIGHT_TURNING
            ),
        }
        # Consistency tracks overall volatility (all event types)
        self._consistency = DimensionScore(
            "Consistency", SCORE_WEIGHT_CONSISTENCY
        )

        self._ema_score: float = 100.0
        self._total_events: int = 0
        self._total_valid_ms: int = 0
        self._total_invalid_ms: int = 0
        self._last_ts_ms: int = 0
        self._score_history: list[dict] = []

    # ------------------------------------------------------------------
    # Incremental update
    # ------------------------------------------------------------------

    def apply_event(self, event: DrivingEvent) -> None:
        """
        Apply a confirmed driving event penalty to the relevant dimension.
        """
        penalty = _PENALTY_MAP.get(event.severity, 0.0)
        if penalty <= 0.0:
            return

        # Route to dimension
        dim = self._dimensions.get(event.behaviour)
        if dim is not None:
            dim.score = max(0.0, dim.score - penalty)
            dim.total_events += 1
            dim.total_penalty += penalty

        # Consistency penalty: half-weight for any event
        cons_penalty = penalty * 0.5
        self._consistency.score = max(0.0, self._consistency.score - cons_penalty)
        self._consistency.total_events += 1
        self._consistency.total_penalty += cons_penalty

        self._total_events += 1

        # EMA update: target is current raw score
        raw = self._compute_raw()
        self._ema_score = (
            self._ema_alpha * raw + (1.0 - self._ema_alpha) * self._ema_score
        )

    def record_window(
        self,
        window_ms: int,
        is_valid: bool,
        timestamp_ms: int,
    ) -> None:
        """
        Record how much valid/invalid time has elapsed.
        Call once per classification window.
        """
        if is_valid:
            self._total_valid_ms += window_ms
        else:
            self._total_invalid_ms += window_ms
        self._last_ts_ms = timestamp_ms

    # ------------------------------------------------------------------
    # Score computation
    # ------------------------------------------------------------------

    def _compute_raw(self) -> float:
        """Weighted sum of all dimension scores."""
        # Turning dimension aggregates both left and right
        turn_dim_left = self._dimensions[BEHAVIOUR_SUDDEN_LEFT]
        turn_dim_right = self._dimensions[BEHAVIOUR_SUDDEN_RIGHT]
        turn_score = min(turn_dim_left.score, turn_dim_right.score)

        raw = (
            self._dimensions[BEHAVIOUR_HARSH_BRAKING].score * SCORE_WEIGHT_BRAKING
            + self._dimensions[BEHAVIOUR_RAPID_ACCELERATION].score * SCORE_WEIGHT_ACCELERATION
            + turn_score * SCORE_WEIGHT_TURNING
            + self._consistency.score * SCORE_WEIGHT_CONSISTENCY
        )
        return _clamp(raw, 0.0, 100.0)

    def snapshot(self, timestamp_ms: int | None = None) -> BehaviourScore:
        """Return the current score snapshot."""
        ts = timestamp_ms or self._last_ts_ms
        total_ms = self._total_valid_ms + self._total_invalid_ms
        total_minutes = max(total_ms / 60_000, 0.001)
        events_per_min = self._total_events / total_minutes

        turn_score = min(
            self._dimensions[BEHAVIOUR_SUDDEN_LEFT].score,
            self._dimensions[BEHAVIOUR_SUDDEN_RIGHT].score,
        )

        return BehaviourScore(
            overall=round(self._ema_score, 1),
            braking=round(self._dimensions[BEHAVIOUR_HARSH_BRAKING].score, 1),
            acceleration=round(self._dimensions[BEHAVIOUR_RAPID_ACCELERATION].score, 1),
            turning=round(turn_score, 1),
            consistency=round(self._consistency.score, 1),
            total_events=self._total_events,
            valid_duration_ms=self._total_valid_ms,
            invalid_duration_ms=self._total_invalid_ms,
            events_per_minute=round(events_per_min, 2),
            timestamp_ms=ts,
        )

    def trip_final_score(self) -> dict:
        """
        Compute the final trip-level score and return a detailed breakdown.
        """
        snap = self.snapshot()
        return {
            "final_score": snap.overall,
            "braking_score": snap.braking,
            "acceleration_score": snap.acceleration,
            "turning_score": snap.turning,
            "consistency_score": snap.consistency,
            "total_events": snap.total_events,
            "events_per_minute": snap.events_per_minute,
            "valid_duration_ms": snap.valid_duration_ms,
            "invalid_duration_ms": snap.invalid_duration_ms,
            "total_duration_ms": snap.valid_duration_ms + snap.invalid_duration_ms,
            "grade": _score_grade(snap.overall),
            "note": (
                "Prototype score. Not validated against automotive "
                "safety standards."
            ),
        }

    @property
    def ema_score(self) -> float:
        return self._ema_score

    @property
    def total_events(self) -> int:
        return self._total_events

    # ------------------------------------------------------------------
    # History
    # ------------------------------------------------------------------

    def record_history(self, timestamp_ms: int) -> None:
        """Append a snapshot to history for trend charts."""
        self._score_history.append(self.snapshot(timestamp_ms).to_dict())

    @property
    def history(self) -> list[dict]:
        return list(self._score_history)


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _score_grade(score: float) -> str:
    if score >= 90:
        return "Excellent"
    if score >= 75:
        return "Good"
    if score >= 60:
        return "Fair"
    if score >= 40:
        return "Poor"
    return "Critical"


# ---------------------------------------------------------------------------
# Convenience: score a completed session from a list of events
# ---------------------------------------------------------------------------

def score_session(
    events: list[DrivingEvent],
    total_duration_ms: int,
    invalid_duration_ms: int = 0,
) -> dict:
    """
    Compute a trip score from a list of confirmed events and
    duration information.
    """
    engine = ScoringEngine()
    engine.record_window(total_duration_ms - invalid_duration_ms, True, total_duration_ms)
    if invalid_duration_ms > 0:
        engine.record_window(invalid_duration_ms, False, total_duration_ms)
    for event in events:
        engine.apply_event(event)
    return engine.trip_final_score()
