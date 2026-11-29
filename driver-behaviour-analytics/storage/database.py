"""
SQLite Database Layer
======================
Persistent storage for trips, events, score history and model metadata.

Schema:
  trips        — one row per completed driving session
  events       — one row per confirmed behaviour event (FK → trips)
  score_history— rolling score snapshots over a trip (FK → trips)
  models       — metadata about deployed model versions

Design decisions:
  - High-frequency raw telemetry is NOT stored in SQLite. Detailed
    telemetry is written to CSV when needed; SQLite holds only
    structured trip/event records.
  - All timestamps are stored as integer milliseconds (epoch UTC).
  - Access is guarded by a thread lock (Streamlit reruns, simulator
    thread, and the storage layer may interleave).
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from config.settings import DATABASE_PATH

_SCHEMA_VERSION = 1

_SCHEMA = """
CREATE TABLE IF NOT EXISTS trips (
    trip_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at_ms      INTEGER NOT NULL,
    ended_at_ms        INTEGER,
    duration_ms        INTEGER,
    distance_km        REAL,
    avg_speed_kmh      REAL,
    max_speed_kmh      REAL,
    final_score        REAL,
    braking_score      REAL,
    acceleration_score REAL,
    turning_score      REAL,
    consistency_score  REAL,
    total_events       INTEGER,
    events_per_minute  REAL,
    valid_data_ratio   REAL,
    grade              TEXT,
    data_source        TEXT NOT NULL DEFAULT 'GENERATED_DEVELOPMENT_DATA',
    notes              TEXT
);

CREATE TABLE IF NOT EXISTS events (
    event_id       TEXT PRIMARY KEY,
    trip_id        INTEGER NOT NULL REFERENCES trips(trip_id),
    behaviour      TEXT NOT NULL,
    severity       TEXT NOT NULL,
    start_time_ms  INTEGER NOT NULL,
    end_time_ms    INTEGER NOT NULL,
    duration_ms    INTEGER NOT NULL,
    peak_accel_x   REAL,
    peak_accel_y   REAL,
    peak_gyro_z    REAL,
    confidence_mean REAL,
    created_at_ms  INTEGER
);

CREATE INDEX IF NOT EXISTS idx_events_trip ON events(trip_id);

CREATE TABLE IF NOT EXISTS score_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id     INTEGER NOT NULL REFERENCES trips(trip_id),
    timestamp_ms INTEGER NOT NULL,
    overall     REAL,
    braking     REAL,
    acceleration REAL,
    turning     REAL,
    consistency REAL
);

CREATE INDEX IF NOT EXISTS idx_score_trip ON score_history(trip_id);

CREATE TABLE IF NOT EXISTS telemetry_summaries (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id         INTEGER NOT NULL REFERENCES trips(trip_id),
    csv_path        TEXT,
    n_samples       INTEGER,
    valid_samples   INTEGER,
    sample_rate_hz  REAL,
    accel_peak_x    REAL,
    accel_peak_y    REAL,
    gyro_peak_z     REAL
);

CREATE TABLE IF NOT EXISTS models (
    model_name        TEXT PRIMARY KEY,
    model_type        TEXT NOT NULL,
    model_version     TEXT,
    feature_schema_version TEXT,
    trained_at        TEXT,
    size_bytes        INTEGER,
    metrics           TEXT,
    is_deployed       INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""


class Database:
    """Thread-safe wrapper around a SQLite database file."""

    def __init__(self, db_path: str | Path = DATABASE_PATH) -> None:
        self._path = Path(db_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self._connect()
        self._init_schema()

    # ------------------------------------------------------------------
    # Connection management
    # ------------------------------------------------------------------

    def _connect(self) -> None:
        self._conn = sqlite3.connect(str(self._path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                ("schema_version", str(_SCHEMA_VERSION)),
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    @property
    def path(self) -> Path:
        return self._path

    # ------------------------------------------------------------------
    # Generic helpers
    # ------------------------------------------------------------------

    def execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur

    def query(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    # ------------------------------------------------------------------
    # Trips
    # ------------------------------------------------------------------

    def start_trip(
        self,
        started_at_ms: int | None = None,
        data_source: str = "GENERATED_DEVELOPMENT_DATA",
        notes: str = "",
    ) -> int:
        """Create a new trip row, return its trip_id."""
        ts = started_at_ms or int(time.time() * 1000)
        cur = self.execute(
            """
            INSERT INTO trips (started_at_ms, data_source, notes)
            VALUES (?, ?, ?)
            """,
            (ts, data_source, notes),
        )
        return int(cur.lastrowid)

    def complete_trip(self, trip_id: int, summary: dict[str, Any]) -> None:
        """Update a trip row with the final trip summary."""
        self.execute(
            """
            UPDATE trips SET
                ended_at_ms = ?,
                duration_ms = ?,
                distance_km = ?,
                avg_speed_kmh = ?,
                max_speed_kmh = ?,
                final_score = ?,
                braking_score = ?,
                acceleration_score = ?,
                turning_score = ?,
                consistency_score = ?,
                total_events = ?,
                events_per_minute = ?,
                valid_data_ratio = ?,
                grade = ?
            WHERE trip_id = ?
            """,
            (
                summary.get("ended_at_ms"),
                summary.get("duration_ms"),
                summary.get("distance_km"),
                summary.get("avg_speed_kmh"),
                summary.get("max_speed_kmh"),
                summary.get("final_score"),
                summary.get("braking_score"),
                summary.get("acceleration_score"),
                summary.get("turning_score"),
                summary.get("consistency_score"),
                summary.get("total_events"),
                summary.get("events_per_minute"),
                summary.get("valid_data_ratio"),
                summary.get("grade"),
                trip_id,
            ),
        )

    def get_trip(self, trip_id: int) -> dict | None:
        rows = self.query("SELECT * FROM trips WHERE trip_id = ?", (trip_id,))
        if not rows:
            return None
        return dict(rows[0])

    def list_trips(self, limit: int = 100) -> list[dict]:
        rows = self.query(
            "SELECT * FROM trips ORDER BY started_at_ms DESC LIMIT ?", (limit,)
        )
        return [dict(r) for r in rows]

    def delete_trip(self, trip_id: int) -> None:
        self.execute("DELETE FROM events WHERE trip_id = ?", (trip_id,))
        self.execute("DELETE FROM score_history WHERE trip_id = ?", (trip_id,))
        self.execute("DELETE FROM telemetry_summaries WHERE trip_id = ?", (trip_id,))
        self.execute("DELETE FROM trips WHERE trip_id = ?", (trip_id,))

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------

    def insert_event(self, trip_id: int, event: dict[str, Any]) -> None:
        self.execute(
            """
            INSERT OR REPLACE INTO events (
                event_id, trip_id, behaviour, severity,
                start_time_ms, end_time_ms, duration_ms,
                peak_accel_x, peak_accel_y, peak_gyro_z,
                confidence_mean, created_at_ms
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event["event_id"],
                trip_id,
                event["behaviour"],
                event["severity"],
                event["start_time_ms"],
                event["end_time_ms"],
                event["duration_ms"],
                event.get("peak_accel_x"),
                event.get("peak_accel_y"),
                event.get("peak_gyro_z"),
                event.get("confidence_mean"),
                int(time.time() * 1000),
            ),
        )

    def get_trip_events(self, trip_id: int) -> list[dict]:
        rows = self.query(
            "SELECT * FROM events WHERE trip_id = ? ORDER BY start_time_ms",
            (trip_id,),
        )
        return [dict(r) for r in rows]

    def count_events_by_type(self, trip_id: int) -> dict[str, int]:
        rows = self.query(
            """
            SELECT behaviour, COUNT(*) AS n
            FROM events WHERE trip_id = ?
            GROUP BY behaviour
            """,
            (trip_id,),
        )
        return {r["behaviour"]: r["n"] for r in rows}

    # ------------------------------------------------------------------
    # Score history
    # ------------------------------------------------------------------

    def insert_score_snapshot(
        self, trip_id: int, snapshot: dict[str, Any]
    ) -> None:
        self.execute(
            """
            INSERT INTO score_history (
                trip_id, timestamp_ms, overall, braking,
                acceleration, turning, consistency
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trip_id,
                snapshot.get("timestamp_ms", int(time.time() * 1000)),
                snapshot.get("overall"),
                snapshot.get("braking"),
                snapshot.get("acceleration"),
                snapshot.get("turning"),
                snapshot.get("consistency"),
            ),
        )

    def get_trip_scores(self, trip_id: int) -> list[dict]:
        rows = self.query(
            "SELECT * FROM score_history WHERE trip_id = ? ORDER BY timestamp_ms",
            (trip_id,),
        )
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Model metadata
    # ------------------------------------------------------------------

    def upsert_model(self, model_meta: dict[str, Any]) -> None:
        self.execute(
            """
            INSERT OR REPLACE INTO models (
                model_name, model_type, model_version,
                feature_schema_version, trained_at, size_bytes,
                metrics, is_deployed
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                model_meta["model_name"],
                model_meta["model_type"],
                model_meta.get("model_version"),
                model_meta.get("feature_schema_version"),
                model_meta.get("trained_at"),
                model_meta.get("size_bytes"),
                json.dumps(model_meta.get("metrics", {})),
                int(model_meta.get("is_deployed", 0)),
            ),
        )

    def get_deployed_model(self) -> dict | None:
        rows = self.query("SELECT * FROM models WHERE is_deployed = 1")
        if not rows:
            return None
        d = dict(rows[0])
        d["metrics"] = json.loads(d.get("metrics") or "{}")
        return d

    def get_all_models(self) -> list[dict]:
        rows = self.query("SELECT * FROM models ORDER BY model_name")
        out = []
        for r in rows:
            d = dict(r)
            d["metrics"] = json.loads(d.get("metrics") or "{}")
            out.append(d)
        return out

    # ------------------------------------------------------------------
    # Health / analytics queries
    # ------------------------------------------------------------------

    def trip_count(self) -> int:
        rows = self.query("SELECT COUNT(*) AS n FROM trips")
        return rows[0]["n"]

    def event_count(self) -> int:
        rows = self.query("SELECT COUNT(*) AS n FROM events")
        return rows[0]["n"]

    def score_trend(self, limit: int = 50) -> list[dict]:
        rows = self.query(
            """
            SELECT trip_id, started_at_ms, final_score, grade
            FROM trips
            WHERE final_score IS NOT NULL
            ORDER BY started_at_ms DESC LIMIT ?
            """,
            (limit,),
        )
        return [dict(r) for r in reversed(rows)]

    def average_score(self) -> float | None:
        rows = self.query(
            "SELECT AVG(final_score) AS avg_s FROM trips WHERE final_score IS NOT NULL"
        )
        val = rows[0]["avg_s"]
        return float(val) if val is not None else None
