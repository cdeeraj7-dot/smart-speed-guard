"""
Tests: ML training, inference, and model comparison
"""
import tempfile
import json
from pathlib import Path
import numpy as np

import pytest

from ai.driver_behavior.train import build_window_dataset, export_decision_tree_to_json
from ai.driver_behavior.inference import InferenceEngine, validate_against_sklearn
from ai.preprocessing.signal_processing import load_telemetry_csv
from config.settings import BEHAVIOUR_CLASSES, FEATURE_NAMES


class TestMLPipeline:
    @pytest.fixture
    def small_dataset_path(self, tmp_path):
        from ai.synthetic.generator import generate_dataset
        out = tmp_path / "train_test.csv"
        generate_dataset(out, n_sessions=5, n_samples=1000, seed=123)
        return out

    def test_windowing_produces_features_and_labels(self, small_dataset_path):
        records = load_telemetry_csv(small_dataset_path)
        X, y, sessions = build_window_dataset(records)
        assert len(X) > 0
        assert len(X) == len(y)
        assert len(X) == len(sessions)
        assert len(X[0]) == len(FEATURE_NAMES)
        assert all(0 <= label < len(BEHAVIOUR_CLASSES) for label in y)

    def test_decision_tree_export_to_json(self, small_dataset_path):
        from sklearn.tree import DecisionTreeClassifier
        records = load_telemetry_csv(small_dataset_path)
        X, y, sessions = build_window_dataset(records)
        X_arr = np.array(X[:100])
        y_arr = np.array(y[:100])
        dt = DecisionTreeClassifier(max_depth=3, random_state=42)
        dt.fit(X_arr, y_arr)
        
        json_model = export_decision_tree_to_json(dt, FEATURE_NAMES, BEHAVIOUR_CLASSES)
        
        assert json_model["model_type"] == "decision_tree"
        assert json_model["classes"] == BEHAVIOUR_CLASSES
        assert json_model["feature_names"] == FEATURE_NAMES
        assert "root" in json_model

    def test_inference_engine_loads_json_model(self, tmp_path, small_dataset_path):
        from sklearn.tree import DecisionTreeClassifier
        records = load_telemetry_csv(small_dataset_path)
        X, y, sessions = build_window_dataset(records)
        X_arr = np.array(X[:100])
        y_arr = np.array(y[:100])
        
        dt = DecisionTreeClassifier(max_depth=3, random_state=42)
        dt.fit(X_arr, y_arr)
        
        json_model = export_decision_tree_to_json(dt, FEATURE_NAMES, BEHAVIOUR_CLASSES)
        model_path = tmp_path / "test_model.json"
        with open(model_path, "w") as f:
            json.dump(json_model, f)
        
        engine = InferenceEngine.from_file(model_path)
        assert engine.model_type == "decision_tree"
        assert engine.classes == BEHAVIOUR_CLASSES

    def test_inference_engine_predict_returns_label_and_confidence(self, tmp_path, small_dataset_path):
        from sklearn.tree import DecisionTreeClassifier
        records = load_telemetry_csv(small_dataset_path)
        X, y, sessions = build_window_dataset(records)
        X_arr = np.array(X[:100])
        y_arr = np.array(y[:100])
        
        dt = DecisionTreeClassifier(max_depth=3, random_state=42)
        dt.fit(X_arr, y_arr)
        
        json_model = export_decision_tree_to_json(dt, FEATURE_NAMES, BEHAVIOUR_CLASSES)
        model_path = tmp_path / "test_model.json"
        with open(model_path, "w") as f:
            json.dump(json_model, f)
        
        engine = InferenceEngine.from_file(model_path)
        result = engine.predict(X[0])
        
        assert result.label in BEHAVIOUR_CLASSES
        assert 0.0 <= result.confidence <= 1.0
        assert len(result.probabilities) == len(BEHAVIOUR_CLASSES)
        assert abs(sum(result.probabilities.values()) - 1.0) < 0.01

    def test_json_inference_matches_sklearn(self, tmp_path, small_dataset_path):
        from sklearn.tree import DecisionTreeClassifier
        import joblib
        
        records = load_telemetry_csv(small_dataset_path)
        X, y, sessions = build_window_dataset(records)
        X_arr = np.array(X[:100])
        y_arr = np.array(y[:100])
        
        dt = DecisionTreeClassifier(max_depth=5, random_state=42)
        dt.fit(X_arr, y_arr)
        
        json_model = export_decision_tree_to_json(dt, FEATURE_NAMES, BEHAVIOUR_CLASSES)
        json_path = tmp_path / "test_model.json"
        sklearn_path = tmp_path / "test_model.joblib"
        
        with open(json_path, "w") as f:
            json.dump(json_model, f)
        joblib.dump(dt, sklearn_path)
        
        parity = validate_against_sklearn(json_path, sklearn_path, X[:50])
        assert parity["agreement_rate"] == 1.0
        assert parity["max_probability_delta"] < 1e-6


class TestScoring:
    def test_score_starts_at_100(self):
        from ai.driver_behavior.scoring import ScoringEngine
        engine = ScoringEngine()
        snap = engine.snapshot(1000)
        assert snap.overall == 100.0
        assert snap.braking == 100.0

    def test_score_decreases_after_event(self):
        from ai.driver_behavior.scoring import ScoringEngine
        from ai.driver_behavior.event_detector import DrivingEvent
        engine = ScoringEngine()
        event = DrivingEvent(
            event_id="test",
            behaviour="HARSH_BRAKING",
            severity="HIGH",
            start_time_ms=0,
            end_time_ms=1000,
            duration_ms=1000,
            peak_accel_x=8.0,
            peak_accel_y=0.5,
            peak_gyro_z=5.0,
            confidence_mean=0.95,
            window_count=1,
            session_id="test",
        )
        engine.apply_event(event)
        snap = engine.snapshot(1000)
        assert snap.overall < 100.0
        assert snap.braking < 100.0

    def test_score_bounded_0_to_100(self):
        from ai.driver_behavior.scoring import ScoringEngine
        from ai.driver_behavior.event_detector import DrivingEvent
        engine = ScoringEngine()
        # Apply many critical events
        for i in range(20):
            event = DrivingEvent(
                event_id=f"test{i}",
                behaviour="HARSH_BRAKING",
                severity="CRITICAL",
                start_time_ms=i*1000,
                end_time_ms=i*1000+500,
                duration_ms=500,
                peak_accel_x=15.0,
                peak_accel_y=0.5,
                peak_gyro_z=5.0,
                confidence_mean=0.99,
                window_count=1,
                session_id="test",
            )
            engine.apply_event(event)
        snap = engine.snapshot(20000)
        assert 0.0 <= snap.overall <= 100.0
        assert 0.0 <= snap.braking <= 100.0


class TestEventDetector:
    def test_requires_min_window_agreement(self):
        from ai.driver_behavior.event_detector import EventDetector
        from ai.driver_behavior.inference import PredictionResult
        
        detector = EventDetector(min_window_agreement=3)
        window = [{"timestamp_ms": 0, "accel_x": 0, "accel_y": 0, "gyro_z": 0, "sensor_valid": True}]
        
        pred = PredictionResult(
            label="HARSH_BRAKING",
            confidence=0.95,
            probabilities={"HARSH_BRAKING": 0.95},
            is_uncertain=False,
            inference_time_us=1.0,
            model_type="test",
            feature_schema_version="1.0",
        )
        
        # First window
        ev1 = detector.process(pred, window, 0, 1000)
        assert ev1 is None  # not confirmed yet
        
        # Second window
        ev2 = detector.process(pred, window, 1000, 2000)
        assert ev2 is None  # still not confirmed
        
        # Third window
        ev3 = detector.process(pred, window, 2000, 3000)
        assert ev3 is None  # confirmed but active, not closed yet
        
        # Return to normal
        normal_pred = PredictionResult(
            label="NORMAL",
            confidence=1.0,
            probabilities={"NORMAL": 1.0},
            is_uncertain=False,
            inference_time_us=1.0,
            model_type="test",
            feature_schema_version="1.0",
        )
        ev_closed = detector.process(normal_pred, window, 3000, 4000)
        assert ev_closed is not None
        assert ev_closed.behaviour == "HARSH_BRAKING"

    def test_event_cooldown_prevents_duplicate(self):
        from ai.driver_behavior.event_detector import EventDetector
        from ai.driver_behavior.inference import PredictionResult
        
        detector = EventDetector(min_window_agreement=2, cooldown_ms=5000)
        window = [{"timestamp_ms": 0, "accel_x": 8.0, "accel_y": 0, "gyro_z": 0, "sensor_valid": True}]
        
        pred = PredictionResult(
            label="HARSH_BRAKING",
            confidence=0.95,
            probabilities={},
            is_uncertain=False,
            inference_time_us=1.0,
            model_type="test",
            feature_schema_version="1.0",
        )
        
        # Trigger first event
        detector.process(pred, window, 0, 1000)
        detector.process(pred, window, 1000, 2000)
        normal = PredictionResult("NORMAL", 1.0, {}, False, 1.0, "test", "1.0")
        ev1 = detector.process(normal, window, 2000, 3000)
        assert ev1 is not None
        
        # Try to trigger same event immediately (should be blocked by cooldown)
        detector.process(pred, window, 3000, 4000)
        detector.process(pred, window, 4000, 5000)
        ev2 = detector.process(normal, window, 5000, 6000)
        assert ev2 is None  # cooldown active
