"""
Smart Speed Guard — Driver Behaviour Analytics
================================================
Streamlit dashboard entry point.

This dashboard is a monitoring and analysis layer. It does not
control brakes, steering, throttle or any safety-critical system.
Telemetry source is generated development data.

Launch:
    cd smart-speed-guard/driver-behaviour-analytics
    source .venv/bin/activate
    streamlit run dashboard/app.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

# ---------------------------------------------------------------------------
# Path setup — must happen before any project imports
# ---------------------------------------------------------------------------
_MODULE_ROOT = Path(__file__).resolve().parents[1]
if str(_MODULE_ROOT) not in sys.path:
    sys.path.insert(0, str(_MODULE_ROOT))

import streamlit as st

# ---------------------------------------------------------------------------
# Page configuration — must be the very first Streamlit call
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="Smart Speed Guard — Driver Behaviour Analytics",
    layout="wide",
    initial_sidebar_state="expanded",
)

from dashboard.components.theme import (
    BG, BG_CARD, BORDER, TEXT, TEXT_DIM, GREY,
    GREEN, RED, AMBER, BLUE, WHITE,
)
from dashboard.components.cockpit import render_cockpit
from dashboard.components.telemetry import render_telemetry
from dashboard.components.behavior import render_behavior
from dashboard.components.analytics import render_analytics
from dashboard.components.trip_history import render_trip_history
from dashboard.pipeline import AnalyticsPipeline

# ---------------------------------------------------------------------------
# Global CSS — dark automotive theme, no emojis anywhere
# ---------------------------------------------------------------------------
st.markdown(
    f"""
    <style>
    .stApp, [data-testid="stAppViewContainer"] {{
        background-color: {BG};
    }}
    section[data-testid="stSidebar"] {{
        background-color: {BG_CARD};
        border-right: 1px solid {BORDER};
    }}
    #MainMenu, footer, header {{display: none !important;}}
    [data-testid="stToolbar"] {{display: none !important;}}
    html, body, [class*="css"] {{
        font-family: "Inter", "Helvetica Neue", Helvetica, Arial, sans-serif;
        color: {TEXT};
    }}
    h1, h2, h3, h4 {{
        font-family: "Inter", "Helvetica Neue", Helvetica, Arial, sans-serif;
        font-weight: 600; color: {TEXT}; letter-spacing: -0.01em;
    }}
    [data-testid="stMetric"] {{
        background: {BG_CARD}; border: 1px solid {BORDER};
        border-radius: 4px; padding: 10px 14px;
    }}
    [data-testid="stMetricValue"] {{
        font-size: 24px !important; font-weight: 600 !important;
        color: {TEXT} !important;
    }}
    [data-testid="stMetricLabel"] {{
        font-size: 11px !important; text-transform: uppercase;
        letter-spacing: 0.07em; color: {TEXT_DIM} !important;
    }}
    [data-testid="stDataFrame"] {{
        border: 1px solid {BORDER}; border-radius: 4px;
    }}
    [data-testid="baseButton-secondary"] {{
        background: transparent !important; border: 1px solid {BORDER} !important;
        color: {TEXT_DIM} !important; font-size: 12px !important;
    }}
    [data-testid="baseButton-primary"] {{
        background: {BLUE} !important; border: 1px solid {BLUE} !important;
        color: #0D1117 !important; font-weight: 600 !important;
    }}
    .stAlert {{ border-radius: 4px; border: none; font-size: 13px; }}
    .modebar {{display: none;}}
    </style>
    """,
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------------------
# System Health page renderer — defined before it is called below
# ---------------------------------------------------------------------------
def render_system_health(pipeline: AnalyticsPipeline) -> None:
    st.markdown(
        f'<div style="font-size:13px;font-weight:600;color:{TEXT_DIM};'
        f'text-transform:uppercase;letter-spacing:0.07em;'
        f'margin-bottom:10px;">Application Status</div>',
        unsafe_allow_html=True,
    )

    status = pipeline.get_system_status()

    def _row(label: str, value: str, ok: bool | None = None) -> None:
        color = GREEN if ok is True else (RED if ok is False else TEXT_DIM)
        indicator = (" — OK" if ok is True else " — Error" if ok is False else "")
        st.markdown(
            f"""<div style="display:flex;justify-content:space-between;
                     padding:8px 0;border-bottom:1px solid {BORDER};
                     font-size:13px;">
                <span style="color:{TEXT_DIM};">{label}</span>
                <span style="color:{color};font-weight:500;">
                    {value}{indicator}
                </span></div>""",
            unsafe_allow_html=True,
        )

    _row("Pipeline status",
         "Running" if status["pipeline_running"] else "Stopped",
         status["pipeline_running"])
    _row("Telemetry feed",
         "Running" if status["simulator_running"] else "Stopped",
         status["simulator_running"])
    _row("Telemetry source", status["telemetry_source"])
    _row("Samples generated", f"{status['total_samples_generated']:,}")
    _row("Buffer fill", f"{status['buffer_fill']:,} samples")
    _row("Windows processed", f"{status['windows_processed']:,}")
    _row("Current trip ID",
         str(status["trip_id"]) if status["trip_id"] else "None")
    _row("Model loaded",
         "Yes" if status["model_loaded"] else "No — model not found",
         status["model_loaded"])
    _row("Model type",
         status["model_type"].replace("_", " ").title())
    _row("Model path", status.get("model_path", "—"))
    _row("Database", "OK" if status["database_ok"] else "Error",
         status["database_ok"])
    _row("Database path", str(status.get("db_path", "—")))

    # Model training report
    report_path = _MODULE_ROOT / "ai" / "models" / "training_report.json"
    if report_path.exists():
        import json as _json

        with open(report_path) as fh:
            report = _json.load(fh)

        st.markdown(
            f'<div style="font-size:13px;font-weight:600;color:{TEXT_DIM};'
            f'text-transform:uppercase;letter-spacing:0.07em;'
            f'margin-top:20px;margin-bottom:10px;">Model Evaluation Results</div>',
            unsafe_allow_html=True,
        )

        dt = report.get("decision_tree", {})
        rf = report.get("random_forest", {})

        col1, col2 = st.columns(2)
        with col1:
            st.markdown(
                f'<div style="font-size:12px;font-weight:600;'
                f'color:{GREEN};margin-bottom:8px;">'
                f'Decision Tree — Deployed</div>',
                unsafe_allow_html=True,
            )
            st.metric("Test Accuracy", f"{dt.get('accuracy', 0):.4f}")
            st.metric("Test Macro F1", f"{dt.get('f1_macro', 0):.4f}")
            st.metric("JSON model size",
                      f"{dt.get('model_size_bytes_json', 0) / 1024:.1f} KB")
            st.metric("Inference / sample",
                      f"{dt.get('inference_time_per_sample_us', 0):.1f} µs")

        with col2:
            st.markdown(
                f'<div style="font-size:12px;font-weight:600;'
                f'color:{TEXT_DIM};margin-bottom:8px;">'
                f'Random Forest</div>',
                unsafe_allow_html=True,
            )
            st.metric("Test Accuracy", f"{rf.get('accuracy', 0):.4f}")
            st.metric("Test Macro F1", f"{rf.get('f1_macro', 0):.4f}")
            st.metric("JSON model size",
                      f"{rf.get('model_size_bytes_json', 0) / 1024:.1f} KB")
            st.metric("Inference / sample",
                      f"{rf.get('inference_time_per_sample_us', 0):.1f} µs")

        st.markdown(
            f'<div style="margin-top:10px;font-size:11px;color:{TEXT_DIM};">'
            f'Trained: {report.get("trained_at_utc", "unknown")}<br/>'
            f'Dataset: {report.get("n_windows", 0):,} windows &middot; '
            f'{report.get("n_features", 0)} features &middot; '
            f'{report.get("feature_schema_version", "")} schema<br/>'
            f'Data source: {report.get("data_source", "unknown")}'
            f'</div>',
            unsafe_allow_html=True,
        )

    st.markdown(
        f"""
        <div style="margin-top:20px;padding:12px 14px;
                    background:{BG_CARD};border:1px solid {BORDER};
                    border-radius:4px;font-size:12px;color:{TEXT_DIM};">
            This dashboard is a monitoring and analysis layer. It does not
            control brakes, steering, throttle or any vehicle-safety system.
            The deployed model was trained exclusively on synthetically
            generated development data. Real-world deployment requires verified
            sensor communication, calibration and real labelled driving data.
        </div>
        """,
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------------------
# Session state initialisation — executes once per browser session
# ---------------------------------------------------------------------------
if "pipeline" not in st.session_state:
    st.session_state.pipeline = AnalyticsPipeline()
    st.session_state.pipeline.start()
    st.session_state.session_started_at = time.time()

pipeline: AnalyticsPipeline = st.session_state.pipeline

# ---------------------------------------------------------------------------
# Sidebar — navigation + controls
# ---------------------------------------------------------------------------
with st.sidebar:
    st.markdown(
        f"""
        <div style="padding:16px 0 20px 0;
                    border-bottom:1px solid {BORDER};
                    margin-bottom:16px;">
            <div style="font-size:11px;color:{TEXT_DIM};
                        letter-spacing:0.12em;text-transform:uppercase;
                        margin-bottom:4px;">Smart Speed Guard</div>
            <div style="font-size:17px;font-weight:700;color:{TEXT};
                        line-height:1.2;">Driver Behaviour Analytics</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    page = st.radio(
        "Navigation",
        [
            "Cockpit",
            "Live Telemetry",
            "Event Monitoring",
            "Score Analytics",
            "Trip Reports",
            "System Health",
        ],
        label_visibility="collapsed",
        key="nav_page",
    )

    st.markdown("<div style='margin-top:16px;'></div>", unsafe_allow_html=True)

    auto = st.toggle("Auto-refresh (live)", value=True, key="auto_refresh_toggle")

    st.markdown(
        f'<div style="margin-top:16px;border-top:1px solid {BORDER};'
        f'padding-top:14px;"></div>',
        unsafe_allow_html=True,
    )

    if st.button("End Trip & Save", key="btn_end_trip", type="primary"):
        summary = pipeline.stop()
        st.success(
            f"Trip saved. Score: {summary.get('final_score', 0):.0f} — "
            f"{summary.get('grade', '')}",
        )
        st.session_state.pipeline = AnalyticsPipeline()
        st.session_state.pipeline.start()
        st.rerun()

    if st.button("New Trip", key="btn_new_trip"):
        if pipeline.is_running:
            pipeline.stop()
        st.session_state.pipeline = AnalyticsPipeline()
        st.session_state.pipeline.start()
        st.rerun()

    st.markdown(
        f"""
        <div style="margin-top:24px;padding:10px 12px;
                    background:{BG};border:1px solid {BORDER};
                    border-radius:4px;font-size:11px;color:{TEXT_DIM};">
            <span style="font-weight:600;color:{AMBER};">Data Source</span><br/>
            Generated Development Data.<br/>Not real vehicle measurements.
        </div>
        <div style="margin-top:16px;font-size:10px;color:{TEXT_DIM};
                    line-height:1.5;">Version 1.0 &mdash; Development build<br/>
            Not a validated safety system.</div>
        """,
        unsafe_allow_html=True,
    )

# ---------------------------------------------------------------------------
# Pipeline tick — consume new telemetry and run inference
# ---------------------------------------------------------------------------
if pipeline.is_running:
    pipeline.tick()

# ---------------------------------------------------------------------------
# Page header
# ---------------------------------------------------------------------------
_PAGE_TITLES = {
    "Cockpit": "Main Cockpit",
    "Live Telemetry": "Live Sensor Telemetry",
    "Event Monitoring": "Event Monitoring",
    "Score Analytics": "Driver Score Analytics",
    "Trip Reports": "Trip Reports",
    "System Health": "System Health",
}

st.markdown(
    f"""
    <div style="margin-bottom:20px;padding-bottom:14px;
                border-bottom:1px solid {BORDER};">
        <span style="font-size:11px;color:{TEXT_DIM};
                     text-transform:uppercase;letter-spacing:0.1em;">
            Smart Speed Guard  &mdash;  Driver Behaviour Analytics
        </span>
        <div style="font-size:22px;font-weight:600;color:{TEXT};margin-top:4px;">
            {_PAGE_TITLES.get(page, page)}
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

# ---------------------------------------------------------------------------
# Page dispatch
# ---------------------------------------------------------------------------
if page == "Cockpit":
    render_cockpit(pipeline)

elif page == "Live Telemetry":
    render_telemetry(pipeline)

elif page == "Event Monitoring":
    render_behavior(pipeline)

elif page == "Score Analytics":
    render_analytics(pipeline)

elif page == "Trip Reports":
    render_trip_history(pipeline.repo())

elif page == "System Health":
    render_system_health(pipeline)

# ---------------------------------------------------------------------------
# Auto-refresh — live update at ~2 FPS
# ---------------------------------------------------------------------------
if auto and pipeline.is_running:
    time.sleep(0.5)
    st.rerun()
