"""
Event Detector
===============
Tracks behaviour classification windows over time and raises discrete
driving events. Responsibilities:

  - Accumulate consecutive windows with the same non-normal classification
  - Confirm an event only when MIN_WINDOW_AGREEMENT consecutive windows agree
  - Suppress duplicate entries during a sustained event
  - Enforce a cooldown period after each event ends
  - Assign severity from peak sensor values
  - Track event onset, peak, and recovery phases

An "event" in this context is a discrete recordable incident, not just one
classification window. The event lifecycle:

  IDLE → ONSET (n windows agree) → ACTIVE → RECOVERY → IDLE

Design: event detection and ML classification are intentionally separate
layers. This module consumes PredictionResult objects and manages state.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from ai.driver_behavior.inference import PredictionResult
from config.settings import (
    BEHAVIOUR_NORMAL,
    EVENT_MIN_WINDOW_AGREEMENT,
    EVENT_COOLDOWN_MS,
    SEVERITY_THRESHOLDS,
    CONFIDENCE_THRESHOLD,
)


class EventState(str, Enum):
    IDLE = "IDLE"
    ONSET = "ONSET"
    ACTIVE = "ACTIVE"
    RECOVERY = "RECOVERY"


@dataclass
class DrivingEvent:
    """
    A confirmed driving event record.
    """
    event_id: str
    behaviour: str
    severity: str
    start_time_ms: int
    end_time_ms: int
    duration_ms: int
    peak_accel_x: float
    peak_accel_y: float
    peak_gyro_z: float
    confidence_mean: float
    window_count: int
    session_id: str
    data_source: str = "GENERATED_DEVELOPMENT_DATA"

    @property
    def duration_s(self) -> float:
        return self.duration_ms / 1000.0

    def to_dict(self) -> dict:
        return {
            "event_id": self.event_id,
            "behaviour": self.behaviour,
            "severity": self.severity,
            "start_time_ms": self.start_time_ms,
            "end_time_ms": self.end_time_ms,
            "duration_ms": self.duration_ms,
            "duration_s": round(self.duration_s, 3),
            "peak_accel_x": round(self.peak_accel_x, 4),
            "peak_accel_y": round(self.peak_accel_y, 4),
            "peak_gyro_z": round(self.peak_gyro_z, 4),
            "confidence_mean": round(self.confidence_mean, 4),
            "window_count": self.window_count,
            "session_id": self.session_id,
            "data_source": self.data_source,
        }


def _assign_severity(
    behaviour: str,
    peak_accel_x: float,
    peak_accel_y: float,
) -> str:
    """Assign severity from peak acceleration magnitudes."""
    thresholds = SEVERITY_THRESHOLDS.get(behaviour)
    if not thresholds:
        return "NONE"

    if behaviour in ("HARSH_BRAKING",):
        value = abs(peak_accel_x)
    elif behaviour in ("RAPID_ACCELERATION",):
        value = abs(peak_accel_x)
    else:  # turns
        value = abs(peak_accel_y)

    if value >= thresholds.get("HIGH", 999):
        return "CRITICAL"
    if value >= thresholds.get("MEDIUM", 999):
        return "HIGH"
    if value >= thresholds.get("LOW", 999):
        return "MEDIUM"
    return "LOW"


class EventDetector:
    """
    Stateful event detector that processes one classification window
    at a time and emits confirmed DrivingEvent objects.
    """

    def __init__(
        self,
        min_window_agreement: int = EVENT_MIN_WINDOW_AGREEMENT,
        cooldown_ms: int = EVENT_COOLDOWN_MS,
        session_id: str = "unknown",
    ) -> None:
        self._min_agree = min_window_agreement
        self._cooldown_ms = cooldown_ms
        self._session_id = session_id

        # State machine
        self._state = EventState.IDLE
        self._candidate_label: str = BEHAVIOUR_NORMAL
        self._agreement_count: int = 0

        # Active event accumulator
        self._active_start_ms: int = 0
        self._active_last_ms: int = 0
        self._active_peak_ax: float = 0.0
        self._active_peak_ay: float = 0.0
        self._active_peak_gz: float = 0.0
        self._active_confidences: list[float] = []
        self._active_window_count: int = 0

        # Cooldown tracking per behaviour type
        self._last_event_time_ms: dict[str, int] = {}

        # Emitted events
        self._confirmed_events: list[DrivingEvent] = []

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def process(
        self,
        prediction: PredictionResult,
        window: list[dict[str, Any]],
        window_start_ms: int,
        window_end_ms: int,
    ) -> DrivingEvent | None:
        """
        Feed one classification window into the detector.

        Returns a completed DrivingEvent if one was just confirmed and
        closed, otherwise returns None.
        """
        label = prediction.label
        confidence = prediction.confidence

        # Treat uncertain predictions as normal
        if prediction.is_uncertain:
            label = BEHAVIOUR_NORMAL

        # Compute window signal peaks
        peak_ax = max(
            (abs(r.get("accel_x", 0.0) or 0.0) for r in window),
            default=0.0,
        )
        peak_ay = max(
            (abs(r.get("accel_y", 0.0) or 0.0) for r in window),
            default=0.0,
        )
        peak_gz = max(
            (abs(r.get("gyro_z", 0.0) or 0.0) for r in window),
            default=0.0,
        )

        # Check cooldown for the current label
        in_cooldown = self._in_cooldown(label, window_start_ms)

        return self._update_state(
            label=label,
            confidence=confidence,
            window_start_ms=window_start_ms,
            window_end_ms=window_end_ms,
            peak_ax=peak_ax,
            peak_ay=peak_ay,
            peak_gz=peak_gz,
            in_cooldown=in_cooldown,
        )

    def flush(self) -> DrivingEvent | None:
        """
        Force-close any active event (call at end of session).
        Returns the closed event if one was active.
        """
        if self._state in (EventState.ACTIVE, EventState.ONSET):
            return self._close_event(self._active_last_ms)
        return None

    @property
    def confirmed_events(self) -> list[DrivingEvent]:
        return list(self._confirmed_events)

    @property
    def current_state(self) -> EventState:
        return self._state

    @property
    def current_label(self) -> str:
        return self._candidate_label

    def set_session_id(self, session_id: str) -> None:
        self._session_id = session_id

    # ------------------------------------------------------------------
    # State machine
    # ------------------------------------------------------------------

    def _in_cooldown(self, label: str, ts_ms: int) -> bool:
        if label == BEHAVIOUR_NORMAL:
            return False
        last = self._last_event_time_ms.get(label, -999_999)
        return (ts_ms - last) < self._cooldown_ms

    def _update_state(
        self,
        label: str,
        confidence: float,
        window_start_ms: int,
        window_end_ms: int,
        peak_ax: float,
        peak_ay: float,
        peak_gz: float,
        in_cooldown: bool,
    ) -> DrivingEvent | None:
        is_event_label = label != BEHAVIOUR_NORMAL
        same_label = label == self._candidate_label

        if self._state == EventState.IDLE:
            if is_event_label and not in_cooldown:
                self._candidate_label = label
                self._agreement_count = 1
                self._state = EventState.ONSET
                self._start_accumulator(
                    window_start_ms, window_end_ms,
                    peak_ax, peak_ay, peak_gz, confidence,
                )
            return None

        if self._state == EventState.ONSET:
            if is_event_label and same_label and not in_cooldown:
                self._agreement_count += 1
                self._update_accumulator(
                    window_end_ms, peak_ax, peak_ay, peak_gz, confidence
                )
                if self._agreement_count >= self._min_agree:
                    self._state = EventState.ACTIVE
            else:
                # Agreement broken before confirmation — reset
                self._state = EventState.IDLE
                self._agreement_count = 0
            return None

        if self._state == EventState.ACTIVE:
            if is_event_label and same_label and not in_cooldown:
                # Event continues
                self._update_accumulator(
                    window_end_ms, peak_ax, peak_ay, peak_gz, confidence
                )
                return None
            else:
                # Event ended: start recovery observation
                self._state = EventState.RECOVERY
                return self._close_event(window_start_ms)

        if self._state == EventState.RECOVERY:
            # One window of recovery is enough to officially close
            self._state = EventState.IDLE
            self._agreement_count = 0
            # Might immediately start a new onset
            if is_event_label and not in_cooldown:
                self._candidate_label = label
                self._agreement_count = 1
                self._state = EventState.ONSET
                self._start_accumulator(
                    window_start_ms, window_end_ms,
                    peak_ax, peak_ay, peak_gz, confidence,
                )
            return None

        return None

    def _start_accumulator(
        self,
        start_ms: int,
        end_ms: int,
        peak_ax: float,
        peak_ay: float,
        peak_gz: float,
        confidence: float,
    ) -> None:
        self._active_start_ms = start_ms
        self._active_last_ms = end_ms
        self._active_peak_ax = peak_ax
        self._active_peak_ay = peak_ay
        self._active_peak_gz = peak_gz
        self._active_confidences = [confidence]
        self._active_window_count = 1

    def _update_accumulator(
        self,
        end_ms: int,
        peak_ax: float,
        peak_ay: float,
        peak_gz: float,
        confidence: float,
    ) -> None:
        self._active_last_ms = end_ms
        self._active_peak_ax = max(self._active_peak_ax, peak_ax)
        self._active_peak_ay = max(self._active_peak_ay, peak_ay)
        self._active_peak_gz = max(self._active_peak_gz, peak_gz)
        self._active_confidences.append(confidence)
        self._active_window_count += 1

    def _close_event(self, end_ms: int) -> DrivingEvent:
        mean_conf = (
            sum(self._active_confidences) / len(self._active_confidences)
            if self._active_confidences
            else 0.0
        )
        severity = _assign_severity(
            self._candidate_label,
            self._active_peak_ax,
            self._active_peak_ay,
        )
        duration_ms = max(0, end_ms - self._active_start_ms)
        event = DrivingEvent(
            event_id=str(uuid.uuid4()),
            behaviour=self._candidate_label,
            severity=severity,
            start_time_ms=self._active_start_ms,
            end_time_ms=end_ms,
            duration_ms=duration_ms,
            peak_accel_x=self._active_peak_ax,
            peak_accel_y=self._active_peak_ay,
            peak_gyro_z=self._active_peak_gz,
            confidence_mean=mean_conf,
            window_count=self._active_window_count,
            session_id=self._session_id,
        )
        self._confirmed_events.append(event)
        self._last_event_time_ms[self._candidate_label] = end_ms

        # Reset
        self._state = EventState.RECOVERY
        self._candidate_label = BEHAVIOUR_NORMAL
        self._agreement_count = 0

        return event
