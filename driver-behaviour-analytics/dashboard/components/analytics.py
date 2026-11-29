"""
Driver Score Analytics Component
===================================
Score dimension breakdown + trend:
  - Rolling score trend chart
  - Braking / acceleration / turning / consistency dimension bars
  - Contribution breakdown (weighted share)
"""

from __future__ import annotations

import streamlit as st
import plotly.graph_objects as go

from dashboard.components.theme import (
    score_color,
    score_grade,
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
    WHITE,
)


_DIMENSION_COLORS = {
    "Braking": RED,
    "Acceleration": AMBER,
    "Turning": BLUE,
    "Consistency": GREEN,
}


def _render_dimension_score(label: str, score: float, weight: float) -> None:
    """Render one score dimension with native Streamlit widgets."""
    pct = max(0, min(100, round(score)))
    st.metric(label, f"{score:.0f}/100")
    st.caption(f"Weight {weight * 100:.0f}%")
    st.progress(pct)


def render_analytics(pipeline) -> None:
    score = pipeline.get_current_score()
    history = pipeline.get_score_history()

    # --- Current rolling score ---
    s_color = score_color(score.overall)
    st.markdown(
        f"""
        <div style="
            background:{BG_CARD};
            border:1px solid {BORDER};
            border-radius:4px;
            padding:16px 20px;
            margin-bottom:16px;
        ">
            <div style="display:flex;justify-content:space-between;
                        align-items:baseline;">
                <div>
                    <div style="font-size:11px;color:{TEXT_DIM};
                                text-transform:uppercase;
                                letter-spacing:0.08em;">Rolling Score</div>
                    <div style="font-size:36px;font-weight:700;
                                color:{s_color};line-height:1.2;">
                        {score.overall:.1f}
                    </div>
                </div>
                <div style="text-align:right;font-size:12px;
                            color:{TEXT_DIM};">
                    <div>Grade: <span style="color:{s_color};
                        font-weight:600;">{score_grade(score.overall)}</span></div>
                    <div style="margin-top:4px;">
                        Events: {score.total_events} &middot;
                        {score.events_per_minute:.1f}/min
                    </div>
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # --- Dimension breakdown ---
    st.markdown(
        f'<div style="font-size:13px;font-weight:600;color:{TEXT_DIM};'
        f'text-transform:uppercase;letter-spacing:0.07em;'
        f'margin-bottom:10px;">Score Dimensions</div>',
        unsafe_allow_html=True,
    )

    dims = [
        ("Braking", score.braking, 0.30),
        ("Acceleration", score.acceleration, 0.25),
        ("Turning", score.turning, 0.25),
        ("Consistency", score.consistency, 0.20),
    ]

    for left, right in ((dims[0], dims[1]), (dims[2], dims[3])):
        left_col, right_col = st.columns(2)
        with left_col:
            _render_dimension_score(*left)
        with right_col:
            _render_dimension_score(*right)
        st.markdown("<div style='margin-bottom:12px;'></div>",
                    unsafe_allow_html=True)

    # --- Weighted contribution chart ---
    contributions = {
        label: val * weight for label, val, weight in dims
    }
    fig_c = go.Figure(go.Bar(
        x=list(contributions.keys()),
        y=[round(v, 1) for v in contributions.values()],
        marker_color=[_DIMENSION_COLORS[k] for k in contributions],
        width=0.5,
    ))
    apply_plotly_layout(
        fig_c, y_title="Weighted Contribution (points)", x_title="Dimension"
    )
    fig_c.update_layout(height=220, showlegend=False)
    st.plotly_chart(fig_c, use_container_width=True, key="chart_contrib")

    # --- Score trend ---
    st.markdown(
        f'<div style="font-size:13px;font-weight:600;color:{TEXT_DIM};'
        f'text-transform:uppercase;letter-spacing:0.07em;'
        f'margin-bottom:8px;">Score Trend</div>',
        unsafe_allow_html=True,
    )

    if len(history) < 2:
        st.info("Score trend will appear once enough windows are processed.")
    else:
        fig_t = go.Figure()
        xs = list(range(len(history)))
        fig_t.add_trace(go.Scatter(
            x=xs,
            y=[h["overall"] for h in history],
            mode="lines",
            name="Overall",
            line=dict(color=WHITE, width=1.6),
        ))
        for key, color in (
            ("braking", RED),
            ("acceleration", AMBER),
            ("turning", BLUE),
            ("consistency", GREEN),
        ):
            fig_t.add_trace(go.Scatter(
                x=xs,
                y=[h[key] for h in history],
                mode="lines",
                name=key.capitalize(),
                line=dict(color=color, width=1.0),
            ))
        apply_plotly_layout(fig_t, y_title="Score (0–100)",
                             x_title="Window Index")
        fig_t.update_yaxes(range=[0, 105])
        fig_t.update_layout(height=300)
        st.plotly_chart(fig_t, use_container_width=True, key="chart_trend")

    # --- Data validity ---
    total_ms = score.valid_duration_ms + score.invalid_duration_ms
    if total_ms > 0:
        valid_pct = 100.0 * score.valid_duration_ms / total_ms
        c1, c2, c3 = st.columns(3)
        c1.metric("Valid data", f"{valid_pct:.1f}%")
        c2.metric("Invalid data", f"{100 - valid_pct:.1f}%")
        c3.metric("Analysed duration",
                  f"{total_ms / 1000:.0f} s")
        if valid_pct < 90:
            st.warning(
                "Sensor data validity below 90%. Invalid periods are "
                "excluded from scoring and flagged, not scored."
            )
