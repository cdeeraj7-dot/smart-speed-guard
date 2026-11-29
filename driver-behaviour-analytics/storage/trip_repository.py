"""
Trip Repository
================
High-level interface for trip lifecycle management. Used by the
dashboard and integration layer to persist and retrieve trip data
without dealing with raw SQL.

Provides:
  - TripSession  — holds live state for the current trip
  - TripRepository — CRUD + analytics on historical trips
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from storage.database import Database
from ai.driver_behavior.event_detector import DrivingEvent
from ai.driver_behavior.scoring import ScoringEngine, BehaviourScore
from config.settings import DATABASE_PATH


class TripSession:
    """
    Tracks all state for the currently-active trip and flushes it
    to the database when the trip ends.
    """

    def __init__(self, db: Database) -> None:
        self._db = db
        self._trip_id: int | None = None
        self._scoring = ScoringEngine()
        self._events: list[DrivingEvent] = []
        self._speeds: list[float] = []
        self._started_at_ms: int = 0
        self._score_tick_counter = 0
        self._score_persist_every = 10  # snapshot every 10 windows

    def start(
        self,
        data_source: str = "GENERATED_DEVELOPMENT_DATA",
        notes: str = "",
    ) -> int:
        """Open a new trip in the database. Returns trip_id."""
        self._started_at_ms = int(time.time() * 1000)
        self._trip_id = self._db.start_trip(
            started_at_ms=self._started_at_ms,
            data_source=data_source,
            notes=notes,
        )
        self._scoring = ScoringEngine()
        self._events = []
        self._speeds = []
        self._score_tick_counter = 0
        return self._trip_id

    @property
    def trip_id(self) -> int | None:
        return self._trip_id

    @property
    def is_active(self) -> bool:
        return self._trip_id is not None

    def record_window(
        self, window_ms: int, is_valid: bool, timestamp_ms: int
    ) -> None:
        self._scoring.record_window(window_ms, is_valid, timestamp_ms)
        self._score_tick_counter += 1
        if self._score_tick_counter % self._score_persist_every == 0:
            snap = self._scoring.snapshot(timestamp_ms)
            self._db.insert_score_snapshot(self._trip_id, snap.to_dict())

    def record_event(self, event: DrivingEvent) -> None:
        """Persist a confirmed event and apply its score penalty."""
        self._events.append(event)
        self._scoring.apply_event(event)
        if self._trip_id is not None:
            self._db.insert_event(self._trip_id, event.to_dict())

    def record_speed(self, speed_kmh: float) -> None:
        if speed_kmh >= 0:
            self._speeds.append(speed_kmh)

    def current_score(self) -> BehaviourScore:
        return self._scoring.snapshot()

    def end(self) -> dict:
        """Finalise the trip, persist summary, return final summary."""
        if self._trip_id is None:
            return {}

        ended_ms = int(time.time() * 1000)
        trip_score = self._scoring.trip_final_score()
        total_ms = ended_ms - self._started_at_ms
        total_valid_ms = self._scoring._total_valid_ms

        avg_speed = (
            sum(self._speeds) / len(self._speeds) if self._speeds else 0.0
        )
        max_speed = max(self._speeds) if self._speeds else 0.0
        valid_ratio = total_valid_ms / max(total_ms, 1)

        summary = {
            "ended_at_ms": ended_ms,
            "duration_ms": total_ms,
            "distance_km": None,  # not computed from synthetic speed
            "avg_speed_kmh": round(avg_speed, 1),
            "max_speed_kmh": round(max_speed, 1),
            "final_score": trip_score["final_score"],
            "braking_score": trip_score["braking_score"],
            "acceleration_score": trip_score["acceleration_score"],
            "turning_score": trip_score["turning_score"],
            "consistency_score": trip_score["consistency_score"],
            "total_events": trip_score["total_events"],
            "events_per_minute": trip_score["events_per_minute"],
            "valid_data_ratio": round(valid_ratio, 3),
            "grade": trip_score["grade"],
        }

        # Final score snapshot
        snap = self._scoring.snapshot(ended_ms)
        self._db.insert_score_snapshot(self._trip_id, snap.to_dict())
        self._db.complete_trip(self._trip_id, summary)

        result = dict(summary)
        result["trip_id"] = self._trip_id
        self._trip_id = None
        return result


class TripRepository:
    """
    Read-only interface for historical trip analytics.
    """

    def __init__(self, db: Database) -> None:
        self._db = db

    def list_trips(self, limit: int = 100) -> list[dict]:
        return self._db.list_trips(limit)

    def get_trip_detail(self, trip_id: int) -> dict | None:
        trip = self._db.get_trip(trip_id)
        if trip is None:
            return None
        events = self._db.get_trip_events(trip_id)
        scores = self._db.get_trip_scores(trip_id)
        return {
            "trip": trip,
            "events": events,
            "score_history": scores,
            "event_counts": self._db.count_events_by_type(trip_id),
        }

    def score_trend(self, limit: int = 50) -> list[dict]:
        return self._db.score_trend(limit)

    def statistics(self) -> dict:
        trips = self._db.list_trips(1000)
        completed = [t for t in trips if t.get("final_score") is not None]
        all_events = []
        for t in completed[:20]:  # sample last 20 trips for perf
            evts = self._db.get_trip_events(t["trip_id"])
            all_events.extend(evts)

        event_counts: dict[str, int] = {}
        for ev in all_events:
            b = ev["behaviour"]
            event_counts[b] = event_counts.get(b, 0) + 1

        avg_score = self._db.average_score()
        scores = [t["final_score"] for t in completed if t.get("final_score")]
        best = max(scores) if scores else None
        worst = min(scores) if scores else None

        return {
            "total_trips": len(trips),
            "completed_trips": len(completed),
            "total_events": self._db.event_count(),
            "average_score": round(avg_score, 1) if avg_score else None,
            "best_score": round(best, 1) if best else None,
            "worst_score": round(worst, 1) if worst else None,
            "event_distribution": event_counts,
        }

    def export_trip_report(self, trip_id: int) -> dict | None:
        """Return a full trip dict suitable for JSON/CSV export."""
        detail = self.get_trip_detail(trip_id)
        if detail is None:
            return None
        return {
            **detail,
            "exported_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "data_source": "GENERATED_DEVELOPMENT_DATA",
        }
