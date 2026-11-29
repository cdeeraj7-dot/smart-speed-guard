"""
Tests: SQLite storage and trip repository
"""
import os

import pytest

from storage.database import Database
from storage.trip_repository import TripSession, TripRepository
from ai.driver_behavior.event_detector import DrivingEvent


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "test.sqlite")
    yield database
    database.close()


@pytest.fixture
def sample_event():
    return DrivingEvent(
        event_id="evt-001",
        behaviour="HARSH_BRAKING",
        severity="HIGH",
        start_time_ms=1000,
        end_time_ms=2500,
        duration_ms=1500,
        peak_accel_x=8.2,
        peak_accel_y=0.4,
        peak_gyro_z=4.1,
        confidence_mean=0.93,
        window_count=3,
        session_id="S1",
    )


class TestDatabase:
    def test_initialization_creates_tables(self, db):
        tables = db.query(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
        names = {t["name"] for t in tables}
        assert {"trips", "events", "score_history",
                "telemetry_summaries", "models", "meta"} <= names

    def test_trip_insertion_and_retrieval(self, db):
        trip_id = db.start_trip(started_at_ms=1000)
        assert trip_id >= 1
        trip = db.get_trip(trip_id)
        assert trip is not None
        assert trip["started_at_ms"] == 1000
        assert trip["data_source"] == "GENERATED_DEVELOPMENT_DATA"

    def test_trip_completion_updates_summary(self, db):
        trip_id = db.start_trip(started_at_ms=1000)
        db.complete_trip(trip_id, {
            "ended_at_ms": 61000,
            "duration_ms": 60000,
            "final_score": 87.5,
            "total_events": 3,
            "grade": "Good",
            "avg_speed_kmh": 42.0,
            "max_speed_kmh": 80.0,
        })
        trip = db.get_trip(trip_id)
        assert trip["final_score"] == 87.5
        assert trip["total_events"] == 3
        assert trip["grade"] == "Good"

    def test_event_insertion_and_retrieval(self, db, sample_event):
        trip_id = db.start_trip(started_at_ms=0)
        db.insert_event(trip_id, sample_event.to_dict())
        events = db.get_trip_events(trip_id)
        assert len(events) == 1
        assert events[0]["behaviour"] == "HARSH_BRAKING"
        assert events[0]["severity"] == "HIGH"

    def test_event_count_by_type(self, db, sample_event):
        trip_id = db.start_trip(started_at_ms=0)
        db.insert_event(trip_id, sample_event.to_dict())
        e2 = sample_event.to_dict()
        e2["event_id"] = "evt-002"
        e2["behaviour"] = "SUDDEN_LEFT_TURN"
        db.insert_event(trip_id, e2)
        counts = db.count_events_by_type(trip_id)
        assert counts["HARSH_BRAKING"] == 1
        assert counts["SUDDEN_LEFT_TURN"] == 1

    def test_score_history_roundtrip(self, db):
        trip_id = db.start_trip(started_at_ms=0)
        db.insert_score_snapshot(trip_id, {
            "timestamp_ms": 1000, "overall": 95.0, "braking": 100.0,
            "acceleration": 90.0, "turning": 95.0, "consistency": 92.0,
        })
        scores = db.get_trip_scores(trip_id)
        assert len(scores) == 1
        assert scores[0]["overall"] == 95.0

    def test_model_metadata_upsert(self, db):
        db.upsert_model({
            "model_name": "dba_dt",
            "model_type": "decision_tree",
            "model_version": "1.0",
            "feature_schema_version": "1.0",
            "trained_at": "2026-11-29T00:00:00Z",
            "size_bytes": 6200,
            "metrics": {"f1_macro": 0.875},
            "is_deployed": 1,
        })
        m = db.get_deployed_model()
        assert m is not None
        assert m["model_type"] == "decision_tree"
        assert m["metrics"]["f1_macro"] == 0.875

    def test_restart_persistence(self, tmp_path, sample_event):
        """Data must survive a close/reopen cycle."""
        db_path = tmp_path / "persist.sqlite"
        db1 = Database(db_path)
        tid = db1.start_trip(started_at_ms=0)
        db1.insert_event(tid, sample_event.to_dict())
        db1.complete_trip(tid, {"final_score": 80.0, "grade": "Good"})
        db1.close()

        db2 = Database(db_path)
        trip = db2.get_trip(tid)
        events = db2.get_trip_events(tid)
        assert trip is not None and trip["final_score"] == 80.0
        assert len(events) == 1
        db2.close()

    def test_delete_trip_cascades(self, db, sample_event):
        trip_id = db.start_trip(started_at_ms=0)
        db.insert_event(trip_id, sample_event.to_dict())
        db.insert_score_snapshot(trip_id, {
            "timestamp_ms": 1, "overall": 90.0,
        })
        db.delete_trip(trip_id)
        assert db.get_trip(trip_id) is None
        assert db.get_trip_events(trip_id) == []
        assert db.get_trip_scores(trip_id) == []


class TestTripRepository:
    def test_trip_session_lifecycle(self, db, sample_event):
        session = TripSession(db)
        trip_id = session.start()
        assert trip_id >= 1
        assert session.is_active

        session.record_window(1500, True, 1000)
        session.record_window(1500, True, 2500)
        session.record_speed(45.0)
        session.record_event(sample_event)

        summary = session.end()
        assert not session.is_active
        assert summary["final_score"] is not None
        assert summary["total_events"] == 1

    def test_repository_lists_completed_trips(self, db, sample_event):
        session = TripSession(db)
        session.start()
        session.record_window(1500, True, 1000)
        session.record_event(sample_event)
        session.end()

        repo = TripRepository(db)
        trips = repo.list_trips()
        assert len(trips) == 1
        assert trips[0]["final_score"] is not None

    def test_trip_detail_includes_events(self, db, sample_event):
        session = TripSession(db)
        session.start()
        session.record_event(sample_event)
        session.end()

        repo = TripRepository(db)
        trips = repo.list_trips()
        detail = repo.get_trip_detail(trips[0]["trip_id"])
        assert detail is not None
        assert len(detail["events"]) == 1

    def test_export_report_structure(self, db, sample_event):
        session = TripSession(db)
        session.start()
        session.record_event(sample_event)
        session.end()

        repo = TripRepository(db)
        tid = repo.list_trips()[0]["trip_id"]
        report = repo.export_trip_report(tid)
        assert "trip" in report
        assert "events" in report
        assert report["data_source"] == "GENERATED_DEVELOPMENT_DATA"
        assert "exported_at_utc" in report

    def test_statistics(self, db, sample_event):
        session = TripSession(db)
        session.start()
        session.record_event(sample_event)
        session.end()

        repo = TripRepository(db)
        stats = repo.statistics()
        assert stats["total_trips"] == 1
        assert stats["completed_trips"] == 1
        assert stats["total_events"] >= 1
        assert stats["average_score"] is not None


class TestTripReportPresentation:
    def test_score_history_uses_elapsed_seconds(self):
        from dashboard.components.trip_history import _score_elapsed_seconds

        scores = [
            {"timestamp_ms": 1_700_000_000_000},
            {"timestamp_ms": 1_700_000_001_500},
        ]
        assert _score_elapsed_seconds(scores) == [0.0, 1.5]

    def test_event_csv_export_preserves_event_values(self, sample_event):
        from dashboard.components.trip_history import _events_csv

        csv_text = _events_csv([sample_event.to_dict()])
        assert "HARSH_BRAKING" in csv_text
        assert "evt-001" in csv_text
