"""
Live Analytics Pipeline
=========================
Bridges the live telemetry simulator with ML inference, event detection,
scoring and storage. The dashboard calls this module to consume the latest
processed state without managing the underlying threads directly.

Thread model:
  - LiveSimulator runs in a background daemon thread (producer).
  - AnalyticsPipeline runs in the Streamlit main thread (consumer).
  - The pipeline pulls batches from the simulator buffer on each tick.
"""

from __future__ import annotations

import sys
import time
import uuid
from pathlib import Path

# Ensure the module root is importable when run from the dashboard dir.
_MODULE_ROOT = Path(__file__).resolve().parents[1]
if str(_MODULE_ROOT) not in sys.path:
    sys.path.insert(0, str(_MODULE_ROOT))

from ai.synthetic.live_simulator import LiveSimulator
from ai.preprocessing.signal_processing import preprocess_records
from ai.preprocessing.windowing import create_windows
from ai.features.extractor import extract_features, feature_vector
from ai.driver_behavior.inference import InferenceEngine
from ai.driver_behavior.event_detector import EventDetector
from ai.driver_behavior.scoring import ScoringEngine, BehaviourScore
from storage.database import Database
from storage.trip_repository import TripSession, TripRepository
from config.settings import (
    MODELS_DIR,
    DATABASE_PATH,
    WINDOW_DURATION_MS,
    WINDOW_OVERLAP,
    WINDOW_MIN_SAMPLES,
    FEATURE_NAMES,
    LIVE_BUFFER_SIZE,
    DATASET_SAMPLE_INTERVAL_MS,
)


class AnalyticsPipeline:
    """
    Main integration layer for the DBA dashboard.

    Manages:
      - LiveSimulator (background telemetry producer)
      - InferenceEngine (JSON model, no sklearn needed)
      - EventDetector (state machine)
      - ScoringEngine (EMA score)
      - TripSession (SQLite persistence)
      - In-memory buffers for dashboard charts
    """

    def __init__(
        self,
        db_path: str | Path = DATABASE_PATH,
        model_path: str | Path | None = None,
        simulator_seed: int = 42,
    ) -> None:
        # Telemetry source
        self._simulator = LiveSimulator(
            seed=simulator_seed,
            buffer_size=LIVE_BUFFER_SIZE,
        )
        self._last_consumed_index: int = 0

        # ML inference
        if model_path is None:
            model_path = MODELS_DIR / "model_deployed.json"
        model_path = Path(model_path)
        self._model_loaded = model_path.exists()
        if self._model_loaded:
            self._engine = InferenceEngine.from_file(model_path)
            self._model_path = model_path
        else:
            self._engine = None
            self._model_path = model_path

        # Event detection + scoring
        self._event_detector = EventDetector(session_id="live_session")
        self._scoring = ScoringEngine()

        # Persistent storage
        self._db = Database(db_path)
        self._trip_session = TripSession(self._db)
        self._repo = TripRepository(self._db)

        # State
        self._current_label: str = "NORMAL"
        self._current_confidence: float = 1.0
        self._current_speed: float = 0.0
        self._is_running: bool = False
        self._trip_id: int | None = None
        self._window_count: int = 0
        self._last_tick_ts: float = 0.0
        self._start_wall_time: float = 0.0

        # In-memory chart buffers (most recent 1500 samples ≈ 30 s at 50 Hz)
        self._telemetry_buffer: list[dict] = []
        self._score_buffer: list[dict] = []
        self._event_log: list[dict] = []
        self._recent_events: list[dict] = []  # last 50 events for the UI

        # Recent raw record for cockpit display
        self._latest_record: dict | None = None

        # Unprocessed record queue (pulled from simulator but not yet windowed)
        self._pending_records: list[dict] = []
        self._processed_until_ms: int = 0

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        if self._is_running:
            return
        self._simulator.start()
        self._trip_id = self._trip_session.start(
            notes="Live dashboard session",
        )
        self._start_wall_time = time.time()
        self._is_running = True

    def stop(self) -> dict:
        """Stop the pipeline and finalise the current trip."""
        self._is_running = False
        self._simulator.stop()
        final_event = self._event_detector.flush()
        if final_event:
            self._on_event(final_event)
        result = self._trip_session.end()
        return result

    @property
    def is_running(self) -> bool:
        return self._is_running

    @property
    def model_loaded(self) -> bool:
        return self._model_loaded

    @property
    def model_type(self) -> str:
        if self._engine:
            return self._engine.model_type
        return "none"

    @property
    def model_path(self) -> str:
        return str(self._model_path)

    # ------------------------------------------------------------------
    # Tick — called by dashboard on each refresh
    # ------------------------------------------------------------------

    def tick(self) -> None:
        """
        Pull new records from the simulator, run the full analytics
        pipeline, and update all internal state.

        Call this once per dashboard refresh cycle.
        """
        if not self._is_running:
            return

        # Pull latest records from simulator buffer
        all_records = self._simulator.get_latest(n=LIVE_BUFFER_SIZE)
        if not all_records:
            return

        # Feed telemetry display buffer
        self._telemetry_buffer = all_records[-1500:]  # last 30 s
        if all_records:
            self._latest_record = all_records[-1]
            self._current_speed = self._latest_record.get("vehicle_speed", 0.0)

        # Determine which records are new since the last tick. The simulator
        # uses a bounded circular buffer, so this must use its monotonic
        # production cursor rather than the current buffer length.
        self._last_consumed_index, new_records = self._simulator.get_since(
            self._last_consumed_index
        )
        if not new_records:
            return
        self._pending_records.extend(new_records)

        # Build windows from pending records
        if not self._pending_records:
            return

        processed = preprocess_records(
            self._pending_records,
            lpf_cutoff_hz=15.0,
            sample_interval_ms=DATASET_SAMPLE_INTERVAL_MS,
        )

        windows = create_windows(
            processed,
            window_ms=WINDOW_DURATION_MS,
            overlap=WINDOW_OVERLAP,
            min_samples=WINDOW_MIN_SAMPLES,
            session_field=None,  # single live session
        )

        # Keep only records that extend beyond the last processed window
        if windows and processed:
            last_window_end_ms = (
                windows[-1][-1]["timestamp_ms"] if windows[-1] else 0
            )
            self._pending_records = [
                r for r in self._pending_records
                if r["timestamp_ms"] > last_window_end_ms - WINDOW_DURATION_MS
            ]
            # Limit pending buffer to avoid unbounded growth
            if len(self._pending_records) > 10_000:
                self._pending_records = self._pending_records[-5000:]

        # Process each new window through inference + event detection
        for window in windows:
            if not window:
                continue

            window_start_ms = window[0]["timestamp_ms"]
            window_end_ms = window[-1]["timestamp_ms"]

            if window_end_ms <= self._processed_until_ms:
                continue
            self._processed_until_ms = window_end_ms

            # Feature extraction
            features = extract_features(window)
            if features is None:
                self._trip_session.record_window(
                    WINDOW_DURATION_MS, False, window_end_ms
                )
                self._scoring.record_window(
                    WINDOW_DURATION_MS, False, window_end_ms
                )
                continue

            # Inference
            if self._engine is not None:
                fvec = feature_vector(features, FEATURE_NAMES)
                result = self._engine.predict(fvec)
                self._current_label = result.label
                self._current_confidence = result.confidence
            else:
                from ai.driver_behavior.inference import PredictionResult
                result = PredictionResult(
                    label="NORMAL",
                    confidence=1.0,
                    probabilities={"NORMAL": 1.0},
                    is_uncertain=True,
                    inference_time_us=0.0,
                    model_type="none",
                    feature_schema_version="unknown",
                )

            # Event detection
            event = self._event_detector.process(
                result, window, window_start_ms, window_end_ms
            )
            if event is not None:
                self._on_event(event)

            # Scoring
            self._scoring.record_window(
                WINDOW_DURATION_MS, True, window_end_ms
            )
            self._trip_session.record_window(
                WINDOW_DURATION_MS, True, window_end_ms
            )
            self._trip_session.record_speed(self._current_speed)
            self._window_count += 1

            # Score snapshot for dashboard trend
            snap = self._scoring.snapshot(window_end_ms)
            self._score_buffer.append(snap.to_dict())
            if len(self._score_buffer) > 500:
                self._score_buffer = self._score_buffer[-300:]

    # ------------------------------------------------------------------
    # Event callback
    # ------------------------------------------------------------------

    def _on_event(self, event) -> None:
        d = event.to_dict()
        self._event_log.append(d)
        self._recent_events.insert(0, d)
        if len(self._recent_events) > 50:
            self._recent_events = self._recent_events[:50]
        self._scoring.apply_event(event)
        self._trip_session.record_event(event)

    # ------------------------------------------------------------------
    # Dashboard data accessors
    # ------------------------------------------------------------------

    def get_telemetry_buffer(self, n: int = 750) -> list[dict]:
        """Latest n raw telemetry records for the live chart."""
        return self._telemetry_buffer[-n:]

    def get_latest_record(self) -> dict | None:
        return self._latest_record

    def get_current_score(self) -> BehaviourScore:
        return self._scoring.snapshot()

    def get_score_history(self) -> list[dict]:
        return list(self._score_buffer)

    def get_recent_events(self, n: int = 20) -> list[dict]:
        return self._recent_events[:n]

    def get_current_classification(self) -> tuple[str, float]:
        return self._current_label, self._current_confidence

    def get_current_speed(self) -> float:
        return self._current_speed

    def get_trip_duration_s(self) -> float:
        return time.time() - self._start_wall_time

    def get_event_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for ev in self._event_log:
            b = ev["behaviour"]
            counts[b] = counts.get(b, 0) + 1
        return counts

    def get_event_severity_distribution(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for ev in self._event_log:
            s = ev["severity"]
            counts[s] = counts.get(s, 0) + 1
        return counts

    def get_system_status(self) -> dict:
        return {
            "pipeline_running": self._is_running,
            "simulator_running": self._simulator.is_running(),
            "model_loaded": self._model_loaded,
            "model_type": self.model_type,
            "model_path": self.model_path,
            "database_ok": self._db.path.exists(),
            "db_path": str(self._db.path),
            "telemetry_source": "Generated Development Data",
            "total_samples_generated": self._simulator.total_samples_generated,
            "windows_processed": self._window_count,
            "buffer_fill": self._simulator.buffer_fill,
            "trip_id": self._trip_id,
        }

    def get_trip_analytics(self) -> dict:
        total_events = len(self._event_log)
        duration_s = self.get_trip_duration_s()
        avg_speed = (
            sum(r.get("vehicle_speed", 0) for r in self._telemetry_buffer[-300:])
            / max(len(self._telemetry_buffer[-300:]), 1)
        )
        max_speed = max(
            (r.get("vehicle_speed", 0) for r in self._telemetry_buffer),
            default=0.0,
        )
        return {
            "duration_s": round(duration_s, 1),
            "total_events": total_events,
            "avg_speed_kmh": round(avg_speed, 1),
            "max_speed_kmh": round(max_speed, 1),
            "event_counts": self.get_event_counts(),
            "severity_distribution": self.get_event_severity_distribution(),
        }

    def repo(self) -> TripRepository:
        return self._repo
