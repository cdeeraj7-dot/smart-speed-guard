"""
Tests: Synthetic dataset generation
"""
import os
import csv
import json
import tempfile
from pathlib import Path

import pytest

from ai.synthetic.generator import generate_dataset, live_telemetry_stream, TELEMETRY_COLUMNS
from ai.synthetic.scenarios import SCENARIO_MIX, BEHAVIOUR_NORMAL
from config.settings import BEHAVIOUR_CLASSES


class TestDatasetGeneration:
    def test_generates_expected_column_set(self, tmp_path):
        out = tmp_path / "test.csv"
        generate_dataset(out, n_sessions=2, n_samples=200, seed=1)
        with open(out) as f:
            reader = csv.DictReader(f)
            row = next(reader)
        for col in TELEMETRY_COLUMNS:
            assert col in row, f"Missing column: {col}"

    def test_generates_approximate_sample_count(self, tmp_path):
        out = tmp_path / "test.csv"
        meta = generate_dataset(out, n_sessions=4, n_samples=400, seed=42)
        # Allow ±20% tolerance (scenario durations vary)
        assert 300 <= meta["n_samples_generated"] <= 600

    def test_all_five_behaviour_classes_present(self, tmp_path):
        out = tmp_path / "test.csv"
        # Use larger dataset to guarantee all classes appear
        meta = generate_dataset(out, n_sessions=10, n_samples=5000, seed=42)
        labels = set(meta["label_distribution"].keys())
        for cls in BEHAVIOUR_CLASSES:
            assert cls in labels, f"Missing class: {cls}"

    def test_reproducibility_with_same_seed(self, tmp_path):
        out1 = tmp_path / "a.csv"
        out2 = tmp_path / "b.csv"
        generate_dataset(out1, n_sessions=3, n_samples=300, seed=99)
        generate_dataset(out2, n_sessions=3, n_samples=300, seed=99)
        assert out1.read_bytes() == out2.read_bytes()

    def test_different_seeds_produce_different_data(self, tmp_path):
        out1 = tmp_path / "a.csv"
        out2 = tmp_path / "b.csv"
        generate_dataset(out1, n_sessions=3, n_samples=300, seed=1)
        generate_dataset(out2, n_sessions=3, n_samples=300, seed=2)
        assert out1.read_bytes() != out2.read_bytes()

    def test_timestamps_monotonically_increasing_per_session(self, tmp_path):
        out = tmp_path / "test.csv"
        generate_dataset(out, n_sessions=3, n_samples=300, seed=42)
        rows = []
        with open(out) as f:
            for r in csv.DictReader(f):
                rows.append(r)
        # Group by session
        sessions: dict[str, list[int]] = {}
        for r in rows:
            sid = r["session_id"]
            sessions.setdefault(sid, []).append(int(r["timestamp_ms"]))
        for sid, times in sessions.items():
            assert times == sorted(times), f"Non-monotonic timestamps in {sid}"

    def test_data_source_always_generated_development(self, tmp_path):
        out = tmp_path / "test.csv"
        generate_dataset(out, n_sessions=2, n_samples=100, seed=5)
        with open(out) as f:
            for row in csv.DictReader(f):
                assert row["data_source"] == "GENERATED_DEVELOPMENT_DATA"

    def test_session_separation_in_timestamps(self, tmp_path):
        out = tmp_path / "test.csv"
        generate_dataset(out, n_sessions=3, n_samples=300, seed=7)
        rows = []
        with open(out) as f:
            rows = list(csv.DictReader(f))
        session_ids = sorted(set(r["session_id"] for r in rows))
        assert len(session_ids) == 3
        # Each session should start after the previous one ends
        session_max: dict[str, int] = {}
        session_min: dict[str, int] = {}
        for r in rows:
            sid = r["session_id"]
            ts = int(r["timestamp_ms"])
            session_max[sid] = max(session_max.get(sid, 0), ts)
            session_min[sid] = min(session_min.get(sid, ts), ts)
        for i in range(1, len(session_ids)):
            assert session_min[session_ids[i]] > session_max[session_ids[i-1]]

    def test_metadata_file_saved(self, tmp_path):
        out = tmp_path / "test.csv"
        generate_dataset(out, n_sessions=2, n_samples=200, seed=42)
        meta_path = tmp_path / "test.meta.json"
        assert meta_path.exists()
        with open(meta_path) as f:
            meta = json.load(f)
        assert meta["data_source"] == "GENERATED_DEVELOPMENT_DATA"
        assert meta["seed"] == 42
        assert "label_distribution" in meta

    def test_sensor_valid_field_is_boolean(self, tmp_path):
        out = tmp_path / "test.csv"
        generate_dataset(out, n_sessions=2, n_samples=200, seed=42)
        with open(out) as f:
            for row in csv.DictReader(f):
                assert row["sensor_valid"] in ("True", "False")

    def test_some_invalid_sensor_samples_present(self, tmp_path):
        """Dropout simulation should produce ~0.5% invalid samples."""
        out = tmp_path / "test.csv"
        generate_dataset(out, n_sessions=10, n_samples=5000, seed=42)
        invalid = 0
        total = 0
        with open(out) as f:
            for row in csv.DictReader(f):
                total += 1
                if row["sensor_valid"] == "False":
                    invalid += 1
        # Should have at least a few invalid samples in 5000
        assert invalid > 0, "No sensor dropouts generated"


class TestLiveSimulator:
    def test_live_stream_yields_dicts(self):
        gen = live_telemetry_stream(seed=1)
        for _ in range(10):
            rec = next(gen)
            assert isinstance(rec, dict)
            assert "timestamp_ms" in rec
            assert "accel_x" in rec
            assert "behaviour_label" in rec

    def test_live_stream_data_source(self):
        gen = live_telemetry_stream(seed=1)
        rec = next(gen)
        assert rec["data_source"] == "GENERATED_DEVELOPMENT_DATA"

    def test_scenario_mix_weights_sum_positive(self):
        total = sum(w for _, w in SCENARIO_MIX)
        assert total > 0
