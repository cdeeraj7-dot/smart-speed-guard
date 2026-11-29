"""
Tests: Preprocessing and feature engineering
"""
import math

import pytest

from ai.preprocessing.signal_processing import (
    preprocess_records,
    validate_record,
    normalize_units,
    gravity_compensate,
    LowPassFilter,
    load_telemetry_csv,
)
from ai.preprocessing.windowing import (
    create_windows,
    split_sessions_by_fraction,
)
from ai.features.extractor import (
    extract_features,
    feature_vector,
    extract_window_label,
)
from config.settings import FEATURE_NAMES, BEHAVIOUR_CLASS_INDEX


def _make_record(
    ts=0, ax=0.0, ay=0.0, az=9.81, gx=0.0, gy=0.0, gz=0.0,
    speed=40.0, valid=True, label="NORMAL", session="S1",
):
    return {
        "timestamp_ms": ts,
        "session_id": session,
        "vehicle_speed": speed,
        "accel_x": ax,
        "accel_y": ay,
        "accel_z": az,
        "gyro_x": gx,
        "gyro_y": gy,
        "gyro_z": gz,
        "behaviour_label": label,
        "sensor_valid": valid,
        "data_source": "GENERATED_DEVELOPMENT_DATA",
    }


class TestValidation:
    def test_valid_record_passes(self):
        rec = _make_record()
        ok, reasons = validate_record(rec)
        assert ok

    def test_missing_timestamp_fails(self):
        rec = _make_record()
        del rec["timestamp_ms"]
        ok, reasons = validate_record(rec)
        assert not ok

    def test_nan_acceleration_flagged(self):
        rec = _make_record(ax=float("nan"))
        ok, reasons = validate_record(rec)
        assert not ok
        assert any("accel_x" in r for r in reasons)

    def test_negative_timestamp_flagged(self):
        rec = _make_record(ts=-5)
        ok, reasons = validate_record(rec)
        assert not ok

    def test_speed_out_of_range_flagged(self):
        rec = _make_record(speed=500.0)
        ok, reasons = validate_record(rec)
        assert any("vehicle_speed" in r for r in reasons)


class TestSignalProcessing:
    def test_gravity_removed_from_z(self):
        rec = _make_record(az=9.81 + 1.5)  # 1.5 m/s² dynamic
        out = gravity_compensate(rec)
        assert abs(out["accel_z_comp"] - 1.5) < 0.01

    def test_invalid_sensor_yields_none_accel(self):
        rec = _make_record(valid=False)
        out = preprocess_records([rec])[0]
        assert out["accel_x"] is None
        assert out["accel_z_comp"] is None

    def test_low_pass_filter_attenuates_noise(self):
        lpf = LowPassFilter(cutoff_hz=5.0, sample_interval_ms=20)
        # 50-sample alternating high-frequency signal (1 s worth at 50 Hz).
        # The 1st-order IIR needs time to converge; check the tail, not the head.
        values = [10.0, -10.0] * 25
        filtered = [lpf.filter("test", v) for v in values]
        # After settling, the steady-state amplitude must be clearly attenuated
        tail = filtered[-10:]
        assert all(abs(f) < 9.0 for f in tail)

    def test_low_pass_filter_passes_dc(self):
        lpf = LowPassFilter(cutoff_hz=5.0, sample_interval_ms=20)
        values = [5.0] * 20
        filtered = [lpf.filter("dc", v) for v in values]
        assert abs(filtered[-1] - 5.0) < 0.5

    def test_timestamp_gap_flagged(self):
        recs = [_make_record(ts=0), _make_record(ts=500)]
        out = preprocess_records(recs)
        assert out[1]["gap_flag"] is True

    def test_records_sorted_by_timestamp(self):
        recs = [_make_record(ts=1000), _make_record(ts=0), _make_record(ts=500)]
        out = preprocess_records(recs)
        times = [r["timestamp_ms"] for r in out]
        assert times == sorted(times)


class TestWindowing:
    def _session_records(self, n=200, session="S1"):
        return [_make_record(ts=i * 20, session=session) for i in range(n)]

    def test_window_count_and_sizes(self):
        recs = self._session_records(200)  # 4 s of data
        windows = create_windows(recs, window_ms=1500, overlap=0.5, min_samples=25)
        assert len(windows) >= 3
        for w in windows:
            assert 25 <= len(w) <= 80  # 1.5 s at 50 Hz = 75 max

    def test_windows_do_not_cross_sessions(self):
        recs = self._session_records(100, "S1")
        # Session 2 starts at a much later timestamp
        recs += [_make_record(ts=100000 + i * 20, session="S2") for i in range(100)]
        windows = create_windows(recs, window_ms=1500, overlap=0.5, min_samples=25)
        for w in windows:
            sids = set(r["session_id"] for r in w)
            assert len(sids) == 1, "Window spans multiple sessions"

    def test_session_split_no_overlap(self):
        sessions = [f"S{i}" for i in range(20)]
        train, val, test = split_sessions_by_fraction(sessions)
        assert len(train) >= 10
        assert len(val) >= 1
        assert len(test) >= 1
        assert not (train & val)
        assert not (train & test)
        assert not (val & test)
        assert train | val | test == set(sessions)


class TestFeatureExtraction:
    def _window(self, label="NORMAL", ay=0.3, ax=0.1):
        return [
            _make_record(ts=i * 20, ax=ax, ay=ay, gz=2.0, label=label)
            for i in range(75)
        ]

    def test_feature_vector_has_all_names(self):
        feats = extract_features(self._window())
        assert feats is not None
        for name in FEATURE_NAMES:
            assert name in feats

    def test_ordered_vector_length(self):
        feats = extract_features(self._window())
        vec = feature_vector(feats, FEATURE_NAMES)
        assert len(vec) == len(FEATURE_NAMES)

    def test_lateral_acceleration_preserved(self):
        """Direction must not be reduced to magnitude."""
        feats = extract_features(self._window(ay=4.0))
        assert feats["accel_y_mean"] > 2.0  # lateral signal retained

    def test_negative_lateral_distinguishable(self):
        """Left (+Y) vs right (-Y) must be distinguishable."""
        left = extract_features(self._window(ay=4.0))
        right = extract_features(self._window(ay=-4.0))
        assert left["accel_y_mean"] > 0 > right["accel_y_mean"]

    def test_yaw_direction_preserved(self):
        win_left = [
            _make_record(ts=i * 20, gz=50.0) for i in range(75)
        ]
        win_right = [
            _make_record(ts=i * 20, gz=-50.0) for i in range(75)
        ]
        fl = extract_features(win_left)
        fr = extract_features(win_right)
        assert fl["yaw_rate_mean"] > 0 > fr["yaw_rate_mean"]

    def test_insufficient_valid_samples_returns_none(self):
        win = [_make_record(ts=i * 20, valid=False) for i in range(75)]
        assert extract_features(win) is None

    def test_gravity_compensated_z_near_zero(self):
        win = self._window()  # az = 9.81 exactly
        feats = extract_features(win)
        assert abs(feats["accel_z_comp_mean"]) < 1.0

    def test_window_label_majority_vote(self):
        win = [_make_record(ts=i * 20, label="NORMAL") for i in range(75)]
        assert extract_window_label(win) == "NORMAL"

    def test_window_label_event_wins_when_majority(self):
        win = [
            _make_record(ts=i * 20, label="HARSH_BRAKING")
            for i in range(75)
        ]
        assert extract_window_label(win) == "HARSH_BRAKING"
