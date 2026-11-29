"""
Behaviour Monitoring Component
================================
Event monitoring panel showing:
  - Per-behaviour event counters (harsh braking, rapid accel, turns)
  - Live event log table with severity, duration, timestamp, confidence
  - Event severity distribution bar chart
"""

from __future__ import annotations

import streamlit as st
import plotly.graph_objects as go

from dashboard.components.theme import (
    BEHAVIOUR_COLORS,
    SEVERITY_COLORS,
    behaviour_display_name,
    severity_display_name,
    apply_plotly_layout,
    BG_CARD,
    BORDER,
    TEXT,
    TEXT_DIM,
    GREEN,
    AMBER,
    RED,
    GREY,
    BLUE,
)
from config.settings import (
    BEHAVIOUR_HARSH_BRAKING,
    BEHAVIOUR_RAPID_ACCELERATION,
    BEHAVIOUR_SUDDEN_LEFT,
    BEHAVIOUR_SUDDEN_RIGHT,
)


_BEHAVIOUR_ORDER = [
    BEHAVIOUR_HARSH_BRAKING,
    BEHAVIOUR_RAPID_ACCELERATION,
    BEHAVIOUR_SUDDEN_LEFT,
    BEHAVIOUR_SUDDEN_RIGHT,
]


def _event_counter_card(col, label: str, count: int, color: str):
    with col:
        st.markdown(
            f"""
            <div style="
                background:{BG_CARD};
                border:1px solid {BORDER};
                border-top:3px solid {color};
                border-radius:4px;
                padding:14px 16px 10px;
            ">
                <div style="font-size:11px;color:{TEXT_DIM};
                            text-transform:uppercase;letter-spacing:0.08em;
                            margin-bottom:6px;">{label}</div>
                <div style="font-size:32px;font-weight:700;
                            color:{color};line-height:1;">{count}</div>
                <div style="font-size:11px;color:{TEXT_DIM};
                            margin-top:4px;">events</div>
            </div>
            """,
            unsafe_allow_html=True,
        )


def render_behavior(pipeline) -> None:
    event_counts = pipeline.get_event_counts()
    recent = pipeline.get_recent_events(n=50)
    sev_dist = pipeline.get_event_severity_distribution()

    # --- Event counters ---
    st.markdown(
        f'<div style="font-size:13px;font-weight:600;color:{TEXT_DIM};'
        f'text-transform:uppercase;letter-spacing:0.07em;'
        f'margin-bottom:10px;">Event Counters</div>',
        unsafe_allow_html=True,
    )

    c1, c2, c3, c4 = st.columns(4)
    for col, behaviour in zip((c1, c2, c3, c4), _BEHAVIOUR_ORDER):
        count = event_counts.get(behaviour, 0)
        color = BEHAVIOUR_COLORS.get(behaviour, GREY)
        _event_counter_card(col, behaviour_display_name(behaviour), count, color)

    st.markdown("<div style='margin-top:20px;'></div>", unsafe_allow_html=True)

    # --- Severity distribution ---
    if sev_dist:
        st.markdown(
            f'<div style="font-size:13px;font-weight:600;color:{TEXT_DIM};'
            f'text-transform:uppercase;letter-spacing:0.07em;'
            f'margin-bottom:8px;">Severity Distribution</div>',
            unsafe_allow_html=True,
        )
        sev_order = ["LOW", "MEDIUM", "HIGH", "CRITICAL"]
        sev_labels = [severity_display_name(s) for s in sev_order if s in sev_dist]
        sev_values = [sev_dist[s] for s in sev_order if s in sev_dist]
        sev_colors = [SEVERITY_COLORS[s] for s in sev_order if s in sev_dist]

        fig = go.Figure(go.Bar(
            x=sev_labels,
            y=sev_values,
            marker_color=sev_colors,
            width=0.5,
        ))
        apply_plotly_layout(fig, y_title="Event Count", x_title="Severity")
        fig.update_layout(height=200, showlegend=False)
        st.plotly_chart(fig, use_container_width=True, key="chart_sev_dist")

    # --- Event log table ---
    st.markdown(
        f'<div style="font-size:13px;font-weight:600;color:{TEXT_DIM};'
        f'text-transform:uppercase;letter-spacing:0.07em;'
        f'margin-top:8px;margin-bottom:8px;">Recent Events</div>',
        unsafe_allow_html=True,
    )

    if not recent:
        st.markdown(
            f'<div style="color:{GREEN};font-size:13px;padding:8px 0;">'
            f'No events recorded in this session.</div>',
            unsafe_allow_html=True,
        )
        return

    # Build a clean display table using st.dataframe
    import pandas as pd

    rows = []
    for ev in recent:
        rows.append({
            "Behaviour": behaviour_display_name(ev["behaviour"]),
            "Severity": severity_display_name(ev.get("severity", "LOW")),
            "Duration (s)": f"{ev.get('duration_ms', 0) / 1000:.1f}",
            "Confidence": f"{ev.get('confidence_mean', 0) * 100:.0f}%",
            "Windows": ev.get("window_count", 1),
            "Event ID": ev["event_id"][:8] + "...",
        })

    df = pd.DataFrame(rows)
    st.dataframe(
        df,
        use_container_width=True,
        hide_index=True,
        height=min(400, 44 + 35 * len(rows)),
    )
