# Smart Speed Guard — Driver Behaviour Analytics
# Architecture Reference

## 1. Purpose

The Driver Behaviour Analytics (DBA) module is an independent, self-contained
application within the Smart Speed Guard repository. It analyses vehicle
telemetry to classify driving behaviour, calculate a decomposed driver score,
detect driving events, and display results in a professional automotive
dashboard.

This module operates as an AI analytics enhancement layer. It does not
interact with, modify or override any MCU firmware, deterministic safety
logic, or real-time control systems.

---

## 2. High-Level Architecture

```
                        ┌──────────────────────────────────┐
                        │  Synthetic Telemetry Generator   │
                        │  (50 Hz, 5 behaviour classes)    │
                        └────────────────┬─────────────────┘
                                         │
                        ┌────────────────▼─────────────────┐
                        │   Signal Processing Pipeline     │
                        │   - Validation                   │
                        │   - Unit normalisation           │
                        │   - Low-pass filtering (15 Hz)   │
                        │   - Gravity compensation (Z)     │
                        └────────────────┬─────────────────┘
                                         │
                        ┌────────────────▼─────────────────┐
                        │   Windowing (1.5 s, 50% overlap) │
                        └────────────────┬─────────────────┘
                                         │
                        ┌────────────────▼─────────────────┐
                        │   Feature Extraction (37 feats)  │
                        │   - Directional accel X, Y, Z    │
                        │   - Jerk, magnitude              │
                        │   - Gyroscope X, Y, Z (yaw)      │
                        │   - Speed, speed delta           │
                        └────────────────┬─────────────────┘
                                         │
                   ┌─────────────────────▼──────────────────────┐
                   │                                            │
       ┌───────────▼──────────┐             ┌──────────────────▼──┐
       │  Decision Tree        │             │  Random Forest      │
       │  (Deployed — 6.1 KB) │             │  (491 KB)           │
       │  Macro F1: 0.875     │             │  Macro F1: 0.879    │
       │  Infer:    3.3 µs    │             │  Infer:   58.5 µs   │
       └───────────┬──────────┘             └─────────────────────┘
                   │ JSON portable inference (no sklearn needed)
                   ▼
       ┌───────────────────────┐
       │  Event Detector       │
       │  IDLE → ONSET →       │
       │  ACTIVE → RECOVERY    │
       │  Cooldown, severity   │
       └───────────┬───────────┘
                   │
       ┌───────────▼───────────┐
       │  Scoring Engine       │
       │  Braking    30%       │
       │  Acceleration 25%     │
       │  Turning    25%       │
       │  Consistency 20%      │
       │  EMA smoothing        │
       └───────────┬───────────┘
                   │
       ┌───────────▼───────────┐
       │  SQLite Storage       │
       │  trips / events /     │
       │  score_history /      │
       │  models               │
       └───────────┬───────────┘
                   │
       ┌───────────▼───────────┐
       │  Streamlit Dashboard  │
       │  6 pages              │
       │  Plotly charts        │
       │  Auto-refresh 2 FPS   │
       └───────────────────────┘
```

---

## 3. Component Responsibilities

### 3.1 Synthetic Telemetry Generator (`ai/synthetic/`)

- Generates realistic 50 Hz timestamped IMU telemetry.
- Produces physically plausible event profiles using half-sine, spike and
  ramp-up/down acceleration shapes.
- Preserves directional acceleration (not collapsed to magnitude).
- Includes sensor noise, bias, drift, road vibration and dropouts.
- Two modes: **dataset mode** (reproducible CSV) and **live mode**
  (continuous generator for dashboard).

### 3.2 Signal Processing (`ai/preprocessing/signal_processing.py`)

- Validates all incoming records; flags invalid fields explicitly.
- Applies a 1st-order IIR low-pass filter at 15 Hz per axis.
- Removes the 9.81 m/s² gravity component from the Z axis.
- Does not silently zero invalid measurements.

### 3.3 Windowing (`ai/preprocessing/windowing.py`)

- 1.5 s windows with 50% overlap at 50 Hz → 75 samples per window.
- Partitions records by session to prevent cross-session contamination.
- Session-based train/val/test split avoids data leakage from overlapping
  windows across adjacent samples.

### 3.4 Feature Extractor (`ai/features/extractor.py`)

- Extracts 37 directional features from each window.
- Preserves axis sign: lateral left vs right are distinguishable.
- Returns `None` for windows with fewer than 5 valid samples.

### 3.5 ML Models (`ai/driver_behavior/train.py`)

- Trains both a Decision Tree and a Random Forest on the same dataset.
- Session-based split: 70% / 15% / 15%.
- `class_weight="balanced"` for imbalanced class distribution.
- Primary evaluation metric: macro F1 (not accuracy).
- Exports both models to portable JSON.

### 3.6 Portable Inference (`ai/driver_behavior/inference.py`)

- Pure Python tree traversal from the JSON representation.
- Zero scikit-learn dependency at inference time.
- Validated to 100% agreement with scikit-learn's `predict_proba()`.
- Decision Tree selected for deployment: 6.1 KB, 3.3 µs/sample.

### 3.7 Event Detector (`ai/driver_behavior/event_detector.py`)

- State machine: IDLE → ONSET → ACTIVE → RECOVERY.
- An event is confirmed only after `min_window_agreement` consecutive
  agreeing windows (default: 2).
- Per-behaviour cooldown (default: 2 s) suppresses duplicate entries.
- Severity assigned from peak sensor values, not from model confidence.

### 3.8 Scoring Engine (`ai/driver_behavior/scoring.py`)

- Four dimensions with configurable weights (prototype values).
- Exponential moving average (alpha=0.08) prevents sharp score jumps.
- Invalid data periods are excluded from scoring, not penalised.
- Trip-level final score computed at session end.

### 3.9 SQLite Storage (`storage/`)

- Thread-safe WAL-mode SQLite database.
- Stores structured trip and event records, not raw telemetry samples.
- Detailed telemetry stays in CSV for performance.
- Persists across dashboard restarts.

### 3.10 Dashboard (`dashboard/`)

- Streamlit app with six pages.
- Single `AnalyticsPipeline` instance in Streamlit session state.
- Background `LiveSimulator` thread produces generated development telemetry; main thread
  runs inference on each `tick()` call.
- Auto-refresh at ~2 FPS using `time.sleep(0.5) + st.rerun()`.

---

## 4. IMU Coordinate Frame

```
              ↑ Z (up, +9.81 m/s² gravity)
              │
              │
  Y (left) ───┼──────────────────▶ X (forward)
              │
```

- **X axis (longitudinal):** Positive = acceleration forward.
  Braking produces negative X (deceleration).
- **Y axis (lateral):** Positive = leftward centripetal force.
  Left turns produce positive Y; right turns produce negative Y.
- **Z axis (vertical):** Gravity adds +9.81 m/s² at rest.
  Feature extractor uses gravity-compensated `accel_z_comp`.

For real sensor integration with a different MCU mounting, update
`GRAVITY_AXIS` in `config/settings.py`.

---

## 5. Data Flow for a Live Session

```
LiveSimulator thread
  → 50 Hz samples into deque(maxlen=1500)

Dashboard main thread (every 0.5 s)
  → tick() pulls new records through a monotonic buffer cursor
  → preprocess_records()
  → create_windows()
  → extract_features() per window
  → InferenceEngine.predict()
  → EventDetector.process()
  → ScoringEngine.apply_event() / record_window()
  → TripSession.record_event() → Database.insert_event()
  → Streamlit components read snapshot
```

---

## 6. Deployment Notes

### 6.1 Current Status

- Validated on Ubuntu 24.04 LTS, Python 3.12.
- Not validated on Arduino UNO Q Linux hardware.

### 6.2 UNO Q Considerations

The inference runtime requires:
- Python 3.x
- `model_deployed.json` (6.1 KB Decision Tree)
- `dashboard/pipeline.py` and its imports (no scikit-learn needed)

The full training stack (scikit-learn, pandas, numpy) is only needed to
retrain models. Training is expected to run on a laptop; the trained JSON
artifact is then deployed to the UNO Q.

Inference latency recorded in the current training artifact: 3.3 µs per
window (Decision Tree, Ubuntu benchmark). Runtime memory use is **NOT YET
MEASURED** on UNO Q hardware.

---

## 7. Safety Statement

This module is an analytics and monitoring layer. It does not:
- Control brakes, steering or throttle.
- Override or interact with MCU firmware.
- Suppress deterministic safety alerts.

The driver behaviour score and event classifications are prototype outputs
derived from synthetic development data. They have not been validated
against real vehicle measurements, automotive safety standards, or
real-world driving conditions.
