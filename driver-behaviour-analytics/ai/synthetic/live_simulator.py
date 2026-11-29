"""
Live Telemetry Simulator
========================
Provides a thread-safe buffer of synthetic telemetry for the dashboard.
The simulator runs in a background thread and fills a circular buffer
that the dashboard reads from at display-refresh cadence.

The circular buffer holds at most LIVE_BUFFER_SIZE samples (configurable
in config/settings.py). Once full, the oldest samples are discarded.

Usage:
    sim = LiveSimulator(seed=42)
    sim.start()

    # In dashboard loop:
    batch = sim.get_latest(n=1500)   # last 30 s at 50 Hz

    sim.stop()
"""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Deque

from ai.synthetic.generator import live_telemetry_stream
from config.settings import LIVE_BUFFER_SIZE, DATASET_SAMPLE_INTERVAL_MS


class LiveSimulator:
    """
    Thread-safe live telemetry producer.

    Generates synthetic driving data continuously in a background daemon
    thread and exposes the latest N samples to the dashboard.
    """

    def __init__(
        self,
        seed: int | None = 42,
        buffer_size: int = LIVE_BUFFER_SIZE,
        sample_interval_ms: int = DATASET_SAMPLE_INTERVAL_MS,
    ) -> None:
        self._seed = seed
        self._buffer_size = buffer_size
        self._sample_interval_ms = sample_interval_ms
        self._buffer: Deque[dict] = deque(maxlen=buffer_size)
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._running = False
        self._total_samples = 0

    # ------------------------------------------------------------------
    # Thread control
    # ------------------------------------------------------------------

    def start(self) -> None:
        """Start the background generation thread."""
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(
            target=self._run, daemon=True, name="LiveSimulator"
        )
        self._thread.start()

    def stop(self) -> None:
        """Signal the background thread to stop and join it."""
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def is_running(self) -> bool:
        return self._running and (
            self._thread is not None and self._thread.is_alive()
        )

    # ------------------------------------------------------------------
    # Data access
    # ------------------------------------------------------------------

    def get_latest(self, n: int | None = None) -> list[dict]:
        """
        Return the most recent N records from the buffer.

        If n is None, return all buffered records.
        Returns a stable snapshot (copy) so the caller can process
        without holding the lock.
        """
        with self._lock:
            buf = list(self._buffer)
        if n is None:
            return buf
        return buf[-n:]

    def get_latest_record(self) -> dict | None:
        """Return the single most recent record, or None if buffer empty."""
        with self._lock:
            if not self._buffer:
                return None
            return self._buffer[-1]

    def get_since(self, sample_index: int) -> tuple[int, list[dict]]:
        """Return records produced after ``sample_index`` and the new cursor.

        The returned cursor is monotonic even after the circular buffer starts
        discarding old records. A consumer that falls behind receives every
        record still retained in the buffer and can continue from the returned
        cursor without stalling.
        """
        with self._lock:
            next_index = self._total_samples
            oldest_index = next_index - len(self._buffer)
            start_index = max(sample_index, oldest_index)
            records = list(self._buffer)[start_index - oldest_index:]
        return next_index, records

    @property
    def total_samples_generated(self) -> int:
        return self._total_samples

    @property
    def buffer_fill(self) -> int:
        with self._lock:
            return len(self._buffer)

    # ------------------------------------------------------------------
    # Background thread
    # ------------------------------------------------------------------

    def _run(self) -> None:
        """Main loop: generate samples and push into buffer."""
        interval_s = self._sample_interval_ms / 1000.0
        gen = live_telemetry_stream(
            seed=self._seed,
            sample_interval_ms=self._sample_interval_ms,
        )
        for record in gen:
            if not self._running:
                break
            with self._lock:
                self._buffer.append(record)
                self._total_samples += 1
            # Throttle to simulated real-time (50 Hz)
            time.sleep(interval_s)
