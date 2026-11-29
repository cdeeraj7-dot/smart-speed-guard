"""
Integration tests: dataset → preprocessing → inference →
event detection → scoring → storage
"""
import os
import sys

import pytest

from ai.synthetic.generator import generate_dataset
from ai.preprocessing.signal_processing import (
    load_telemetry_csv, preprocess_records,
)
from ai.preprocessing.windowing import create_windows, split_sessions_by_fraction
from ai.features.extractor import extract_features, feature_vector, extract_window_label
from ai.driver_behavior.inference import InferenceEngine
from ai.driver_behavior.event_detector import EventDetector
from ai.driver_behavior.scoring import ScoringEngine, score_session
from storage.database import Database
from storage.trip_repository import TripSession, TripRepository
from config.settings import (
    BEHAVIOUR_CLASSES, BEHAVIOUR_CLASS_INDEX, FEATURE_NAMES,
    WINDOW_DURATION_MS, WINDOW_OVERLAP, WINDOW_MIN_SAMPLES,
    MODELS_DIR,
)


@pytest.fixture(scope="module")
def dataset_path(tmp_path_factory):
    """Generate a small dataset once for this module."""
    out = tmp_path_factory.mktemp("data") / "integ.csv"
    generate_dataset(out, n_sessions=8, n_samples=4000, seed=777)
    return out


@pytest.fixture(scope="module")
def pipeline_state(dataset_path):
    """Run the offline analytics chain once; return all intermediates."""
    records = load_telemetry_csv(dataset_path)
    processed = preprocess_records(records)
    windows = create_windows(
        processed,
        window_ms=WINDOW_DURATION_MS,
        overlap=WINDOW_OVERLAP,
        min_samples=WINDOW_MIN_SAMPLES,
    )
    return records, processed, windows


class TestDatasetToPreprocessing:
    def test_full_chain_produces_windows(self, pipeline_state):
        _, processed, windows = pipeline_state
        assert len(processed) > 1000
        assert len(windows) > 10

    def test_processed_records_have_compensated_z(self, pipeline_state):
        _, processed, _ = pipeline_state
        valid = [r for r in processed if r.get("accel_z_comp") is not None]
        assert len(valid) > 0
        # Dynamic Z should hover near zero (gravity removed)
        mean_comp = sum(r["accel_z_comp"] for r in valid) / len(valid)
        assert abs(mean_comp) < 2.0


class TestPreprocessingToInference:
    def test_deployed_model_predicts_all_classes_valid(self, pipeline_state):
        _, _, windows = pipeline_state
        model_file = MODELS_DIR / "model_deployed.json"
        if not model_file.exists():
            pytest.skip("Deployed model not present")
        engine = InferenceEngine.from_file(model_file)

        predicted = set()
        for w in windows[:300]:
            feats = extract_features(w)
            if feats is None:
                continue
            result = engine.predict(feature_vector(feats, FEATURE_NAMES))
            assert result.label in BEHAVIOUR_CLASSES
            predicted.add(result.label)
        # Model should at least recognise normal driving
        assert "NORMAL" in predicted

    def test_braking_windows_classified_as_events(self, pipeline_state):
        """Windows whose ground truth is harsh braking should be
        classified as non-normal by the deployed model."""
        _, _, windows = pipeline_state
        model_file = MODELS_DIR / "model_deployed.json"
        if not model_file.exists():
            pytest.skip("Deployed model not present")
        engine = InferenceEngine.from_file(model_file)

        braking_windows = [
            w for w in windows
            if extract_window_label(w) == "HARSH_BRAKING"
        ] or windows[:5]

        non_normal = 0
        checked = 0
        for w in braking_windows[:50]:
            feats = extract_features(w)
            if feats is None:
                continue
            result = engine.predict(feature_vector(feats, FEATURE_NAMES))
            checked += 1
            if result.label != "NORMAL":
                non_normal += 1
        if checked:
            # At least some braking windows must be flagged
            assert non_normal > 0


class TestInferenceToEventManagement:
    def test_event_pipeline_from_windows(self, pipeline_state):
        """Feed windows through inference → detector → score."""
        _, _, windows = pipeline_state
        model_file = MODELS_DIR / "model_deployed.json"
        if not model_file.exists():
            pytest.skip("Deployed model not present")

        engine = InferenceEngine.from_file(model_file)
        detector = EventDetector(min_window_agreement=2, cooldown_ms=2000)
        scoring = ScoringEngine()

        events = []
        for w in windows:
            feats = extract_features(w)
            if feats is None:
                continue
            result = engine.predict(feature_vector(feats, FEATURE_NAMES))
            start_ms = w[0]["timestamp_ms"]
            end_ms = w[-1]["timestamp_ms"]
            event = detector.process(result, w, start_ms, end_ms)
            if event is not None:
                events.append(event)
                scoring.apply_event(event)

        final_event = detector.flush()
        if final_event is not None:
            events.append(final_event)
            scoring.apply_event(final_event)

        # Any events recorded must be well-formed
        for ev in events:
            assert ev.behaviour in BEHAVIOUR_CLASSES
            assert ev.severity in ("LOW", "MEDIUM", "HIGH", "CRITICAL")
            assert ev.duration_ms >= 0
            assert 0.0 <= ev.confidence_mean <= 1.0

        snap = scoring.snapshot()
        assert 0.0 <= snap.overall <= 100.0


class TestScoringToStorage:
    def test_scored_session_persists(self, pipeline_state, tmp_path):
        _, _, windows = pipeline_state
        model_file = MODELS_DIR / "model_deployed.json"
        if not model_file.exists():
            pytest.skip("Deployed model not present")

        db = Database(tmp_path / "integ.sqlite")
        session = TripSession(db)
        trip_id = session.start()
        engine = InferenceEngine.from_file(model_file)
        detector = EventDetector(min_window_agreement=2, cooldown_ms=2000)

        for w in windows[:200]:
            feats = extract_features(w)
            if feats is None:
                session.record_window(WINDOW_DURATION_MS, False, w[-1]["timestamp_ms"])
                continue
            result = engine.predict(feature_vector(feats, FEATURE_NAMES))
            event = detector.process(
                result, w, w[0]["timestamp_ms"], w[-1]["timestamp_ms"]
            )
            if event is not None:
                session.record_event(event)
            session.record_window(WINDOW_DURATION_MS, True, w[-1]["timestamp_ms"])

        final_event = detector.flush()
        if final_event is not None:
            session.record_event(final_event)

        summary = session.end()
        assert summary["trip_id"] == trip_id

        repo = TripRepository(db)
        trips = repo.list_trips()
        assert len(trips) == 1
        detail = repo.get_trip_detail(trip_id)
        assert detail is not None
        db.close()


class TestLiveSimulatorIntegration:
    def test_live_simulator_feeds_pipeline(self):
        from ai.synthetic.live_simulator import LiveSimulator

        sim = LiveSimulator(seed=99)
        sim.start()
        try:
            import time
            deadline = time.time() + 3.0
            while time.time() < deadline:
                if sim.buffer_fill >= 100:
                    break
                time.sleep(0.05)
            assert sim.buffer_fill > 0
            batch = sim.get_latest(n=100)
            assert len(batch) > 0
            rec = batch[-1]
            assert "accel_x" in rec
            assert "behaviour_label" in rec
            assert rec["data_source"] == "GENERATED_DEVELOPMENT_DATA"
        finally:
            sim.stop()

    def test_live_simulator_cursor_advances_after_buffer_rollover(self):
        """A bounded buffer must not cause a consumer cursor to stall."""
        from ai.synthetic.live_simulator import LiveSimulator

        sim = LiveSimulator(seed=99, buffer_size=3)
        with sim._lock:
            for index in range(5):
                sim._buffer.append({"sample": index})
                sim._total_samples += 1

        cursor, records = sim.get_since(0)
        assert cursor == 5
        assert [record["sample"] for record in records] == [2, 3, 4]

        with sim._lock:
            sim._buffer.append({"sample": 5})
            sim._total_samples += 1

        next_cursor, next_records = sim.get_since(cursor)
        assert next_cursor == 6
        assert [record["sample"] for record in next_records] == [5]
