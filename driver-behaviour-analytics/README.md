# Smart Speed Guard — Driver Behaviour Analytics

An independent driver behaviour analytics module for the Smart Speed Guard
project. It classifies driving behaviour from vehicle telemetry, detects
driving events, calculates a decomposed driver score, and presents
everything in a professional automotive dashboard.

**This module is a monitoring and analysis layer.** It does not control
brakes, steering, throttle or any safety-critical system, and it does not
interact with the MCU firmware or the deterministic safety path.

All development data is **Generated Development Data** (synthetic).
It is never presented as real vehicle measurements.

---

## Features

- **Five behaviour classes:** normal driving, harsh braking, rapid
  acceleration, sudden left turn, sudden right turn.
- **Directional sensor analysis:** lateral and longitudinal axes are
  preserved separately, not reduced to magnitude.
- **Two trained models:** Decision Tree (deployed) and Random Forest,
  compared on identical data and split.
- **Portable JSON inference:** 6.1 KB model, pure-Python inference,
  no scikit-learn needed at runtime.
- **Event management:** state-machine detection with onset
  confirmation, duplicate suppression, cooldown and severity grading.
- **Driver Behaviour Score:** 0–100, decomposed into braking (30%),
  acceleration (25%), turning (25%) and consistency (20%), smoothed with
  EMA so it never jumps after a single sample.
- **SQLite history:** trips, events, score history and model metadata
  persist across restarts.
- **Automotive dashboard:** dark, emoji-free Streamlit UI with Plotly
  charts, live telemetry, event monitoring, score analytics, trip
  reports and system health.

---

## Directory Structure

```
driver-behaviour-analytics/
├── ai/
│   ├── synthetic/          # Dataset + live simulator
│   │   ├── generator.py
│   │   ├── scenarios.py
│   │   └── live_simulator.py
│   ├── preprocessing/      # Validation, filtering, gravity comp, windowing
│   │   ├── signal_processing.py
│   │   └── windowing.py
│   ├── features/           # 37-feature directional extractor
│   │   └── extractor.py
│   ├── driver_behavior/    # Train, compare, infer, detect events, score
│   │   ├── train.py
│   │   ├── compare_models.py
│   │   ├── inference.py
│   │   ├── event_detector.py
│   │   └── scoring.py
│   └── models/             # Trained artifacts (JSON + joblib)
├── data/
│   └── synthetic/          # Generated dataset + metadata
├── dashboard/
│   ├── app.py              # Streamlit entry point
│   ├── pipeline.py         # Live analytics integration layer
│   └── components/         # cockpit, telemetry, behavior, analytics, trips
├── storage/                # SQLite database + trip repository
│   ├── database.py
│   └── trip_repository.py
├── tests/                  # Automated unit and integration tests
├── docs/                   # Architecture, dataset, model evaluation
├── config/                 # Central settings
└── requirements.txt
```

The original Smart Speed Guard dashboard (`dashboard/app.py` at the
repository root) and `ai/` module are untouched. This is a fully
independent application with its own dependencies, dataset, models and
database.

---

## Installation (Ubuntu 24.04)

```bash
cd smart-speed-guard/driver-behaviour-analytics

python3 -m venv .venv
source .venv/bin/activate

pip install -r requirements.txt
```

Python 3.12 was used for development. Dependencies are pinned in
`requirements.txt`.

---

## Usage

### 1. Generate the synthetic dataset

```bash
PYTHONPATH=. python -m ai.synthetic.generator \
    data/synthetic/telemetry_dataset.csv 40 60000 42
```

Arguments: output path, sessions, samples, seed. Produces the CSV plus a
`*.meta.json` metadata file. The dataset is already committed under
`data/synthetic/` — regenerate only if you change the scenario mix.

### 2. Train both models

```bash
PYTHONPATH=. python -m ai.driver_behavior.train \
    --dataset data/synthetic/telemetry_dataset.csv \
    --output-dir ai/models
```

Trains Decision Tree and Random Forest with a session-based split,
evaluates on the held-out test sessions, and exports portable JSON
models, joblib models and `training_report.json`.

### 3. Compare models and select the deployment model

```bash
PYTHONPATH=. python -m ai.driver_behavior.compare_models
```

Validates JSON-vs-scikit-learn prediction parity, prints the comparison
table, and writes the winner to `ai/models/model_deployed.json`.

### 4. Run the tests

```bash
PYTHONPATH=. python -m pytest tests/ -v
```

### 5. Launch the dashboard

```bash
streamlit run dashboard/app.py
```

The dashboard opens in your browser. The live simulator starts
automatically; the cockpit, telemetry charts, events and score update
approximately twice per second.

---

## Dashboard Pages

| Page | Contents |
|---|---|
| Cockpit | Driver score, speed, classification, confidence, event status |
| Live Telemetry | Accelerometer X/Y/Z, gyroscope X/Y/Z, speed charts |
| Event Monitoring | Per-class counters, severity distribution, event log |
| Score Analytics | Rolling score, dimension breakdown, trend chart |
| Trip Reports | Historical trips, comparisons, detail view, JSON export |
| System Health | Pipeline, model, database status; model evaluation results |

**End Trip & Save** finalises the current trip, writes it to SQLite, and
starts a fresh session.

---

## SQLite Storage

The database lives at `storage/dba.sqlite` (WAL mode, thread-safe).
Tables: `trips`, `events`, `score_history`, `telemetry_summaries`,
`models`, `meta`. High-frequency raw telemetry is never written to
SQLite; only structured trip/event records. The database persists
between dashboard restarts. It is local runtime history and is ignored by
Git; do not delete or reset it to resolve a dashboard issue.

---

## Synthetic-Data Limitations

- Event profiles are parametric approximations, not real recordings.
- No GPS; trip distance is unavailable.
- The real MPU6050 gyroscope is currently disabled in the project's
  firmware (hardware issue). The synthetic data includes gyro channels;
  real deployment must re-verify the model's gyro feature dependence.
- Scoring weights and severity thresholds are prototype values, not
  automotive-safety-calibrated parameters.
- No real-world driving validation has been performed.

---

## Arduino UNO Q Linux Deployment Considerations

The inference stack was designed for the UNO Q (QRB2210, 2 GB RAM):

- The deployed model is a 6.1 KB JSON file.
- Inference is pure Python standard library: no scikit-learn, numpy,
  pandas or plotly required on the device.
- Training happens on a laptop; only the JSON artifact, inference module
  and pipeline code deploy to the UNO Q.
- Measured inference latency (Ubuntu benchmark): 3.3 µs per window.

**Not yet verified on UNO Q hardware.** Deployment requires porting the
telemetry source from the synthetic simulator to the real bridge
receiver, sensor calibration and model retraining with real labelled
data.

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| `ModuleNotFoundError` | Run commands with `PYTHONPATH=.` from the module root |
| Model not loaded (System Health) | Run training: `python -m ai.driver_behavior.train` |
| Dashboard blank charts | Wait ~5 s for the simulator buffer to fill |
| Stale data after crash | Inspect logs and database health; preserve existing trip history while diagnosing the issue. |
| Port conflict | `streamlit run dashboard/app.py --server.port 8502` |

---

## Safety and Honesty Statement

This module is for monitoring, analysis and driver feedback only. The
deterministic MCU safety layer remains independent and authoritative.
Generated development data is always labelled as such in the dashboard,
metadata and database. The product is presented as Smart Speed Guard —
Driver Behaviour Analytics, not as a simulation product; the data-source
indicator ("Generated Development Data") communicates the true state of
the telemetry.

See `docs/DRIVER_BEHAVIOUR_ARCHITECTURE.md`, `docs/DATASET_SPECIFICATION.md`
and `docs/MODEL_EVALUATION.md` for full technical detail.

See [dashboard/README.md](dashboard/README.md) for page-by-page dashboard
operation, status semantics and real-telemetry integration guidance.

## Audit notes and real-telemetry contract

The checked-in generated dataset was independently counted as **60,000
samples across 40 sessions** (seed 42), producing 1,600 classification
windows. The current data source is a generator, not an MCU/Linux receiver.
The future receiver must provide ordered `timestamp_ms` (ms),
`vehicle_speed` (km/h), `accel_x/y/z` (m/s²), `gyro_x/y/z` (deg/s),
`sensor_valid`, `session_id`, and `data_source` fields. X is forward, Y is
left, and Z is up with gravity on Z. Invalid samples must remain explicit;
they must not be replaced with zeros.

The portable inference runtime needs the selected JSON model and standard
Python code; it does not require scikit-learn. Streamlit, Plotly and pandas
are dashboard dependencies, while laptop-side training requires NumPy,
scikit-learn and SciPy. UNO Q RAM/latency performance is **NOT YET MEASURED**.

### Scoring formula

The score is prototype logic, not an automotive standard. A confirmed event
deducts 2/5/10/18 points for LOW/MEDIUM/HIGH/CRITICAL severity from its
associated dimension and half that amount from consistency. Raw score is
`0.30 × braking + 0.25 × acceleration + 0.25 × min(left_turn, right_turn) +
0.20 × consistency`. The displayed overall score is an EMA of raw score with
alpha 0.08. A single critical event can therefore coexist temporarily with a
high rolling overall score; the event table and affected dimension show the
immediate impact. This behavior is mathematically intentional but requires
real-data calibration before consequential use.
