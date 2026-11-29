"""
Main Cockpit Component
========================
Large-format instrument panel showing:
  - Driver Behaviour Score
  - Current vehicle speed
  - Current driving classification
  - Current event status
  - System status indicator
  - Data-source status
"""

from __future__ import annotations

import streamlit as st

from dashboard.components.theme import (
    score_color,
    score_grade,
    behaviour_display_name,
    severity_display_name,
    BEHAVIOUR_COLORS,
    SEVERITY_COLORS,
    GREEN,
    AMBER,
    RED,
    GREY,
    BLUE,
    TEXT,
    TEXT_DIM,
    BG_CARD,
    BORDER,
)


def _metric_block(col, label: str, value: str, color: str = TEXT):
    with col:
        st.markdown(
            f"""
            <div style="
                background:{BG_CARD};
                border:1px solid {BORDER};
                border-radius:4px;
                padding:14px 16px 10px 16px;
                margin-bottom:0;
            ">
                <div style="font-size:11px;color:{TEXT_DIM};
                            letter-spacing:0.08em;text-transform:uppercase;
                            margin-bottom:4px;">{label}</div>
                <div style="font-size:26px;font-weight:600;
                            color:{color};line-height:1.1;">{value}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )


def _status_badge(label: str, status: str, color: str):
    return (
        f'<span style="'
        f"display:inline-block;padding:3px 10px;"
        f"border-radius:3px;border:1px solid {color};"
        f"color:{color};font-size:12px;font-weight:500;"
        f'margin-right:6px;">{label}: {status}</span>'
    )


def render_cockpit(pipeline) -> None:
    latest = pipeline.get_latest_record()
    score = pipeline.get_current_score()
    label, confidence = pipeline.get_current_classification()
    speed = pipeline.get_current_speed()
    status = pipeline.get_system_status()
    events = pipeline.get_recent_events(n=1)

    # --- Score bar ---
    overall = score.overall
    s_color = score_color(overall)
    grade = score_grade(overall)

    st.markdown(
        f"""
        <div style="
            background:{BG_CARD};
            border:1px solid {BORDER};
            border-radius:4px;
            padding:20px 24px 16px 24px;
            margin-bottom:16px;
        ">
            <div style="display:flex;align-items:baseline;
                        justify-content:space-between;">
                <div>
                    <div style="font-size:11px;color:{TEXT_DIM};
                                letter-spacing:0.08em;
                                text-transform:uppercase;margin-bottom:4px;">
                        Driver Behaviour Score
                    </div>
                    <div style="font-size:52px;font-weight:700;
                                color:{s_color};line-height:1;">
                        {overall:.0f}
                        <span style="font-size:18px;font-weight:400;
                                     color:{TEXT_DIM};">/100</span>
                    </div>
                </div>
                <div style="text-align:right;">
                    <div style="font-size:22px;font-weight:600;
                                color:{s_color};">{grade}</div>
                    <div style="font-size:11px;color:{TEXT_DIM};
                                margin-top:4px;">Overall Rating</div>
                </div>
            </div>
            <div style="margin-top:12px;background:#2A313C;
                        border-radius:2px;height:6px;">
                <div style="width:{min(overall, 100):.0f}%;height:6px;
                            background:{s_color};border-radius:2px;
                            transition:width 0.4s;"></div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # --- Primary instruments ---
    c1, c2, c3, c4 = st.columns(4)

    behav_color = BEHAVIOUR_COLORS.get(label, GREY)
    _metric_block(c1, "Speed", f"{speed:.0f} km/h")
    _metric_block(c2, "Classification", behaviour_display_name(label), behav_color)
    _metric_block(c3, "Confidence", f"{confidence * 100:.0f}%",
                  GREEN if confidence >= 0.7 else AMBER)
    _metric_block(c4, "Events (trip)", str(len(pipeline.get_recent_events(100))))

    st.markdown("<div style='margin-top:12px;'></div>", unsafe_allow_html=True)

    # --- Current event ---
    if events:
        ev = events[0]
        sev = ev.get("severity", "LOW")
        sev_color = SEVERITY_COLORS.get(sev, GREY)
        st.markdown(
            f"""
            <div style="
                background:{BG_CARD};
                border-left:3px solid {sev_color};
                border-top:1px solid {BORDER};
                border-right:1px solid {BORDER};
                border-bottom:1px solid {BORDER};
                border-radius:0 4px 4px 0;
                padding:10px 16px;
                margin-bottom:12px;
            ">
                <span style="font-size:11px;color:{TEXT_DIM};
                             text-transform:uppercase;letter-spacing:0.08em;">
                    Last Event
                </span>
                <span style="margin-left:12px;font-size:14px;
                             font-weight:600;color:{sev_color};">
                    {behaviour_display_name(ev['behaviour'])}
                </span>
                <span style="margin-left:8px;font-size:12px;color:{TEXT_DIM};">
                    Severity: {severity_display_name(sev)}
                    &nbsp;|&nbsp; Duration: {ev.get('duration_ms', 0)/1000:.1f}s
                </span>
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            f"""
            <div style="
                background:{BG_CARD};
                border-left:3px solid {GREEN};
                border-top:1px solid {BORDER};
                border-right:1px solid {BORDER};
                border-bottom:1px solid {BORDER};
                border-radius:0 4px 4px 0;
                padding:10px 16px;margin-bottom:12px;
            ">
                <span style="font-size:12px;color:{GREEN};">
                    No events recorded
                </span>
            </div>
            """,
            unsafe_allow_html=True,
        )

    # --- Status bar ---
    sim_color = GREEN if status.get("simulator_running") else RED
    model_color = GREEN if status.get("model_loaded") else AMBER
    db_color = GREEN if status.get("database_ok") else RED

    badges = (
        _status_badge("Telemetry", "Running" if status.get("simulator_running") else "Stopped", sim_color)
        + _status_badge("Model", status.get("model_type", "none").replace("_", " ").title(), model_color)
        + _status_badge("Database", "OK" if status.get("database_ok") else "Error", db_color)
        + _status_badge("Source", "Generated Development Data", GREY)
    )
    st.markdown(
        f'<div style="margin-top:4px;margin-bottom:16px;">{badges}</div>',
        unsafe_allow_html=True,
    )
