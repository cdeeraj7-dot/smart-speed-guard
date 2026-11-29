"""
Windowing
==========
Segments preprocessed telemetry records into overlapping time windows
for feature extraction and ML classification.

Window parameters are set for behaviour classification (1–2 s events).
The existing project uses a 5 s window; this module uses 1.5 s by default
to capture brief events like harsh braking and sudden turns.
"""

from __future__ import annotations

from typing import Any


def create_windows(
    records: list[dict[str, Any]],
    window_ms: int = 1500,
    overlap: float = 0.5,
    min_samples: int = 25,
    session_field: str = "session_id",
) -> list[list[dict[str, Any]]]:
    """
    Segment telemetry records into overlapping windows.

    Records are first partitioned by session_id (if present), then
    windowed within each session to prevent cross-session contamination.

    Args:
        records:      Preprocessed telemetry records (must have timestamp_ms).
        window_ms:    Window duration in milliseconds.
        overlap:      Fractional overlap [0, 1).
        min_samples:  Minimum samples required for a window to be kept.
        session_field: Field name used to group records into sessions.
                      Pass None to skip session separation.

    Returns:
        List of windows (each window is a list of records).
    """
    if window_ms <= 0:
        raise ValueError("window_ms must be positive")
    if not 0 <= overlap < 1:
        raise ValueError("overlap must be in [0, 1)")
    if min_samples <= 0:
        raise ValueError("min_samples must be positive")
    if not records:
        return []

    step_ms = window_ms * (1.0 - overlap)

    # Partition by session
    if session_field:
        sessions: dict[str, list[dict]] = {}
        for record in records:
            sid = record.get(session_field, "__no_session__")
            sessions.setdefault(sid, []).append(record)
    else:
        sessions = {"__all__": records}

    all_windows: list[list[dict[str, Any]]] = []

    for session_records in sessions.values():
        sorted_records = sorted(
            session_records, key=lambda r: r["timestamp_ms"]
        )
        if not sorted_records:
            continue

        start_time = sorted_records[0]["timestamp_ms"]
        end_time = sorted_records[-1]["timestamp_ms"]
        current_start = float(start_time)

        while current_start <= end_time:
            current_end = current_start + window_ms
            window = [
                r
                for r in sorted_records
                if current_start <= r["timestamp_ms"] < current_end
            ]
            if len(window) >= min_samples:
                all_windows.append(window)
            current_start += step_ms

    return all_windows


def window_session_ids(windows: list[list[dict[str, Any]]]) -> list[str]:
    """Return the session_id for each window (from its first record)."""
    return [
        w[0].get("session_id", "__no_session__")
        for w in windows
        if w
    ]


def split_sessions_by_fraction(
    all_sessions: list[str],
    train_frac: float = 0.70,
    val_frac: float = 0.15,
    seed: int = 42,
) -> tuple[set[str], set[str], set[str]]:
    """
    Split session IDs into train / validation / test sets.

    Splitting is done by complete session to prevent data leakage
    from overlapping windows that span adjacent samples.

    Returns:
        (train_sessions, val_sessions, test_sessions)
    """
    import random
    rng = random.Random(seed)
    unique = sorted(set(all_sessions))
    rng.shuffle(unique)

    n = len(unique)
    n_train = max(1, int(n * train_frac))
    n_val = max(1, int(n * val_frac))

    train_sessions = set(unique[:n_train])
    val_sessions = set(unique[n_train: n_train + n_val])
    test_sessions = set(unique[n_train + n_val:])

    # Edge case: ensure test is non-empty
    if not test_sessions and len(unique) >= 3:
        last = unique[-1]
        train_sessions.discard(last)
        val_sessions.discard(last)
        test_sessions.add(last)

    return train_sessions, val_sessions, test_sessions
