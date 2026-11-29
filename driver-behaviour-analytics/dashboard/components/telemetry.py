"""
Live Sensor Telemetry Component
=================================
Live-updating charts for all six sensor axes:
  Accelerometer X / Y / Z   (m/s²)
  Gyroscope     X / Y / Z   (deg/s)

Design rules:
  - Consistent channel colour assignment across all chart types.
  - Each channel's colour is defined in theme.py once.
  - Missing / invalid samples are shown as gaps, not as zeroes.
  - Axes are labelled with units.
"""

from __future__ import annotations

import streamlit as st
import plotly.graph_objects as go

from dashboard.components.theme import (
    CHANNEL_COLORS,
    apply_plotly_layout,
    BG_CARD,
    BORDER,
    TEXT_DIM,
    GREY,
)


def _time_axis(records: list[dict]) -> list[float]:
    """Relative time in seconds from the first record."""
    if not records:
        return []
    t0 = records[0]["timestamp_ms"]
    return [(r["timestamp_ms"] - t0) / 1000.0 for r in records]


def _extract_channel(records: list[dict], field: str) -> list[float | None]:
    """Extract a channel, substituting None for invalid samples."""
    out = []
    for r in records:
        if not r.get("sensor_valid", True):
            out.append(None)
        else:
            v = r.get(field)
            out.append(float(v) if v is not None else None)
    return out


def render_telemetry(pipeline) -> None:
    buf = pipeline.get_telemetry_buffer(n=750)   # ~15 s at 50 Hz

    if not buf:
        st.info("Waiting for telemetry data...")
        return

    t = _time_axis(buf)

    # --- Accelerometer ---
    st.markdown(
        f'<div style="font-size:13px;font-weight:600;color:{TEXT_DIM};'
        f'text-transform:uppercase;letter-spacing:0.07em;'
        f'margin-bottom:8px;">Accelerometer &mdash; m/s&sup2;</div>',
        unsafe_allow_html=True,
    )

    fig_a = go.Figure()
    for axis, label in (("accel_x", "X (Longitudinal)"),
                        ("accel_y", "Y (Lateral)"),
                        ("accel_z", "Z (Vertical, raw)")):
        y = _extract_channel(buf, axis)
        fig_a.add_trace(go.Scatter(
            x=t, y=y,
            mode="lines",
            name=label,
            line=dict(color=CHANNEL_COLORS[axis], width=1.4),
            connectgaps=False,  # gaps show invalid samples
        ))
    apply_plotly_layout(fig_a, y_title="m/s²")
    fig_a.update_layout(height=240)
    st.plotly_chart(fig_a, use_container_width=True, key="chart_accel")

    # --- Gyroscope ---
    st.markdown(
        f'<div style="font-size:13px;font-weight:600;color:{TEXT_DIM};'
        f'text-transform:uppercase;letter-spacing:0.07em;'
        f'margin-bottom:8px;">Gyroscope &mdash; deg/s</div>',
        unsafe_allow_html=True,
    )

    fig_g = go.Figure()
    for axis, label in (("gyro_x", "X (Pitch)"),
                        ("gyro_y", "Y (Roll)"),
                        ("gyro_z", "Z (Yaw)")):
        y = _extract_channel(buf, axis)
        fig_g.add_trace(go.Scatter(
            x=t, y=y,
            mode="lines",
            name=label,
            line=dict(color=CHANNEL_COLORS[axis], width=1.4),
            connectgaps=False,
        ))
    apply_plotly_layout(fig_g, y_title="deg/s")
    fig_g.update_layout(height=240)
    st.plotly_chart(fig_g, use_container_width=True, key="chart_gyro")

    # --- Speed ---
    st.markdown(
        f'<div style="font-size:13px;font-weight:600;color:{TEXT_DIM};'
        f'text-transform:uppercase;letter-spacing:0.07em;'
        f'margin-bottom:8px;">Vehicle Speed &mdash; km/h</div>',
        unsafe_allow_html=True,
    )

    fig_s = go.Figure()
    spd = [r.get("vehicle_speed") for r in buf]
    fig_s.add_trace(go.Scatter(
        x=t, y=spd,
        mode="lines",
        name="Speed",
        line=dict(color=CHANNEL_COLORS["speed"], width=1.5),
        fill="tozeroy",
        fillcolor="rgba(245,247,250,0.04)",
    ))
    apply_plotly_layout(fig_s, y_title="km/h")
    fig_s.update_layout(height=200)
    st.plotly_chart(fig_s, use_container_width=True, key="chart_speed")

    # --- Telemetry quality ---
    n_total = len(buf)
    n_valid = sum(1 for r in buf if r.get("sensor_valid", True))
    pct = 100.0 * n_valid / max(n_total, 1)

    latest = buf[-1] if buf else {}
    ax = latest.get("accel_x", 0.0) or 0.0
    ay = latest.get("accel_y", 0.0) or 0.0
    azc = (latest.get("accel_z", 9.81) or 9.81) - 9.81

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Accel X (latest)", f"{ax:+.3f} m/s²")
    c2.metric("Accel Y (latest)", f"{ay:+.3f} m/s²")
    c3.metric("Accel Z comp (latest)", f"{azc:+.3f} m/s²")
    c4.metric("Sensor validity", f"{pct:.1f}%")
