# Driver Behaviour Analytics Dashboard

`dashboard/app.py` is the Streamlit entry point for Smart Speed Guard — Driver
Behaviour Analytics. It is a Linux-side monitoring display; it does not control
the vehicle or replace deterministic MCU safety alerts.

## Pages

1. **Cockpit** — score, speed, current classification/confidence, latest event
   and telemetry/model/database/data-source status.
2. **Live Telemetry** — acceleration X/Y/Z (m/s²), gyroscope X/Y/Z (deg/s),
   speed, timestamps and sensor-validity coverage.
3. **Event Monitoring** — event type, severity, duration, confidence and
   peak-motion context.
4. **Score Analytics** — rolling score, the four dimensions, weighted impact
   and valid-data coverage.
5. **Trip Reports** — persisted trips, score/event history and JSON export.
6. **System Health** — actual pipeline, telemetry feed, model and SQLite
   status, plus the saved model-evaluation record.

## Data flow

`LiveSimulator` currently supplies generated development data at 50 Hz.
`AnalyticsPipeline` reads only newly produced records, preprocesses them,
forms 1.5-second overlapping windows, runs JSON inference, confirms events,
updates the score, and writes trip summaries/events/periodic scores to SQLite.
The bounded telemetry buffer uses a monotonic cursor so processing continues
after the 30-second display buffer rolls over.

To connect real telemetry later, replace the source behind the pipeline with a
receiver that supplies ordered timestamps in milliseconds, vehicle speed in
km/h, acceleration in m/s², gyroscope rate in deg/s, and explicit sensor
validity. Do not present the result as real sensor data until MCU/Linux
communication, units, timestamp semantics and calibration are verified.

## Launch and troubleshooting

```bash
cd smart-speed-guard/driver-behaviour-analytics
source .venv/bin/activate
streamlit run dashboard/app.py --server.port 8502
```

- A blank chart at startup normally means the live buffer has not accumulated
  enough records yet.
- “Model not found” means `ai/models/model_deployed.json` is absent; restore a
  selected artifact or retrain deliberately on a laptop.
- SQLite history persists at `storage/dba.sqlite`. Do not delete it to resolve
  a display issue; it is local historical data.
- The System Health page reports component state; a green status is based on
  pipeline/model/database checks, not on real vehicle integration.
