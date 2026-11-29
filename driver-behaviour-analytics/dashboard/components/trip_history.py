"""
Trip History Component
========================
Historical trip reports:
  - List of previous trips
  - Trip detail view (events, score history)
  - Trip score comparison chart
  - Export trip report as JSON download
"""

from __future__ import annotations

import csv
import io
import json

import streamlit as st
import plotly.graph_objects as go

from dashboard.components.theme import (
    score_color,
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


def _score_elapsed_seconds(scores: list[dict]) -> list[float]:
    """Return score-history timestamps as elapsed seconds from trip start."""
    if not scores:
        return []
    start_ms = scores[0]["timestamp_ms"]
    return [round((score["timestamp_ms"] - start_ms) / 1000.0, 3)
            for score in scores]


def _events_csv(events: list[dict]) -> str:
    """Create a CSV export from persisted event records without alteration."""
    fields = [
        "event_id", "behaviour", "severity", "start_time_ms", "end_time_ms",
        "duration_ms", "peak_accel_x", "peak_accel_y", "peak_gyro_z",
        "confidence_mean",
    ]
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    writer.writerows({field: event.get(field) for field in fields}
                    for event in events)
    return output.getvalue()


def render_trip_history(repository) -> None:
    trips = repository.list_trips(limit=100)

    if not trips:
        st.info(
            "No completed trips yet. A trip is recorded each time the "
            "live session runs and is stopped, or after an end-of-trip."
        )
        return

    # --- Trip summary table ---
    st.markdown(
        f'<div style="font-size:13px;font-weight:600;color:{TEXT_DIM};'
        f'text-transform:uppercase;letter-spacing:0.07em;'
        f'margin-bottom:8px;">Trip History</div>',
        unsafe_allow_html=True,
    )

    import pandas as pd

    completed = [t for t in trips if t.get("final_score") is not None]

    if completed:
        # --- Score comparison chart ---
        st.markdown(
            f'<div style="font-size:13px;font-weight:600;color:{TEXT_DIM};'
            f'text-transform:uppercase;letter-spacing:0.07em;'
            f'margin-bottom:8px;">Trip Score Comparison</div>',
            unsafe_allow_html=True,
        )
        trip_ids = [t["trip_id"] for t in reversed(completed)]
        scores = [t["final_score"] for t in reversed(completed)]

        fig = go.Figure(go.Bar(
            x=[f"Trip {tid}" for tid in trip_ids],
            y=scores,
            marker_color=[score_color(s) for s in scores],
        ))
        apply_plotly_layout(fig, y_title="Final Score", x_title="Trip")
        fig.update_yaxes(range=[0, 105])
        fig.update_layout(height=240, showlegend=False)
        st.plotly_chart(fig, use_container_width=True, key="chart_trip_scores")

        # --- Event count comparison ---
        event_counts = []
        for t in reversed(completed):
            event_counts.append(t.get("total_events") or 0)
        fig_e = go.Figure(go.Bar(
            x=[f"Trip {tid}" for tid in trip_ids],
            y=event_counts,
            marker_color=AMBER,
        ))
        apply_plotly_layout(fig_e, y_title="Event Count", x_title="Trip")
        fig_e.update_layout(height=220, showlegend=False)
        st.plotly_chart(fig_e, use_container_width=True, key="chart_trip_events")

    # --- Statistics ---
    stats = repository.statistics()
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total trips", stats["total_trips"])
    c2.metric("Total events", stats["total_events"])
    c3.metric("Average score",
              f"{stats['average_score']:.1f}"
              if stats["average_score"] is not None else "N/A")
    c4.metric("Best / Worst",
              f"{stats['best_score']:.0f} / {stats['worst_score']:.0f}"
              if stats["best_score"] is not None else "N/A")

    st.markdown("<div style='margin-top:16px;'></div>", unsafe_allow_html=True)

    # --- Trip selection + detail view ---
    st.markdown(
        f'<div style="font-size:13px;font-weight:600;color:{TEXT_DIM};'
        f'text-transform:uppercase;letter-spacing:0.07em;'
        f'margin-bottom:8px;">Trip Details</div>',
        unsafe_allow_html=True,
    )

    options = {}
    for trip in trips:
        if trip.get("ended_at_ms") is None:
            label = f"Trip {trip['trip_id']} — in progress"
        else:
            label = (
                f"Trip {trip['trip_id']} — score {trip['final_score']:.1f} — "
                f"{trip.get('total_events', 0)} events"
            )
        options[label] = trip["trip_id"]

    selected_label = st.selectbox(
        "Select a trip to open",
        list(options.keys()),
        key="trip_selector",
    )
    selected_id = options.get(selected_label)

    if selected_id is not None:
        detail = repository.get_trip_detail(selected_id)
        if detail:
            trip = detail["trip"]
            events = detail["events"]
            scores = detail["score_history"]

            if trip.get("ended_at_ms") is None:
                st.info(
                    "This trip is in progress. Duration, speed summary, "
                    "event total, and final score are saved when the trip "
                    "is ended."
                )
            else:
                # Trip summary metrics are meaningful only after finalization.
                c1, c2, c3, c4, c5 = st.columns(5)
                duration_s = trip["duration_ms"] / 1000
                c1.metric("Duration", f"{duration_s:.0f}s")
                c2.metric("Avg speed", f"{trip['avg_speed_kmh']:.1f} km/h")
                c3.metric("Max speed", f"{trip['max_speed_kmh']:.1f} km/h")
                c4.metric("Events", trip["total_events"])
                c5.metric("Grade", trip["grade"])

            # Score breakdown
            if trip.get("final_score") is not None:
                st.markdown(
                    f'<div style="font-size:13px;font-weight:600;'
                    f'color:{TEXT_DIM};text-transform:uppercase;'
                    f'letter-spacing:0.07em;margin-top:12px;'
                    f'margin-bottom:8px;">Score Breakdown</div>',
                    unsafe_allow_html=True,
                )
                cc1, cc2, cc3, cc4, cc5 = st.columns(5)
                cc1.metric("Final",
                           f"{trip['final_score']:.1f}")
                cc2.metric("Braking", f"{trip.get('braking_score') or 0:.1f}")
                cc3.metric("Acceleration",
                           f"{trip.get('acceleration_score') or 0:.1f}")
                cc4.metric("Turning", f"{trip.get('turning_score') or 0:.1f}")
                cc5.metric("Consistency",
                           f"{trip.get('consistency_score') or 0:.1f}")

            # Score history chart
            if scores:
                st.markdown(
                    f'<div style="font-size:13px;font-weight:600;'
                    f'color:{TEXT_DIM};text-transform:uppercase;'
                    f'letter-spacing:0.07em;margin-top:12px;'
                    f'margin-bottom:8px;">Score Progression</div>',
                    unsafe_allow_html=True,
                )
                fig_h = go.Figure()
                fig_h.add_trace(go.Scatter(
                    x=_score_elapsed_seconds(scores),
                    y=[s["overall"] for s in scores],
                    mode="lines",
                    name="Overall",
                    line=dict(color=BLUE, width=1.6),
                ))
                apply_plotly_layout(fig_h, y_title="Score",
                                     x_title="Elapsed time (s)")
                fig_h.update_layout(height=240)
                st.plotly_chart(fig_h, use_container_width=True,
                                key=f"chart_trip_scores_h_{selected_id}")

            # Events table
            if events:
                st.markdown(
                    f'<div style="font-size:13px;font-weight:600;'
                    f'color:{TEXT_DIM};text-transform:uppercase;'
                    f'letter-spacing:0.07em;margin-top:12px;'
                    f'margin-bottom:8px;">Events ({len(events)})</div>',
                    unsafe_allow_html=True,
                )
                ev_rows = []
                for ev in events:
                    ev_rows.append({
                        "Behaviour": behaviour_display_name(ev["behaviour"]),
                        "Severity": severity_display_name(ev["severity"]),
                        "Duration (s)": f"{ev['duration_ms'] / 1000:.1f}",
                        "Confidence": f"{(ev.get('confidence_mean') or 0) * 100:.0f}%",
                        "Peak Accel X": f"{ev.get('peak_accel_x') or 0:.2f}",
                        "Peak Accel Y": f"{ev.get('peak_accel_y') or 0:.2f}",
                    })
                st.dataframe(
                    pd.DataFrame(ev_rows),
                    use_container_width=True,
                    hide_index=True,
                    height=min(400, 44 + 35 * len(ev_rows)),
                )
            else:
                st.markdown(
                    f'<div style="color:{GREEN};font-size:13px;'
                    f'padding:8px 0;">No events in this trip.</div>',
                    unsafe_allow_html=True,
                )

            # Export
            st.markdown("<div style='margin-top:8px;'></div>",
                        unsafe_allow_html=True)
            report = repository.export_trip_report(selected_id)
            if report:
                st.download_button(
                    label="Export Trip Report (JSON)",
                    data=json.dumps(report, indent=2, default=str),
                    file_name=f"trip_{selected_id}_report.json",
                    mime="application/json",
                    key=f"export_{selected_id}",
                )
                st.download_button(
                    label="Export Events (CSV)",
                    data=_events_csv(events),
                    file_name=f"trip_{selected_id}_events.csv",
                    mime="text/csv",
                    key=f"export_csv_{selected_id}",
                )

            # Delete option
            if st.button(
                "Delete Trip",
                key=f"delete_{selected_id}",
                type="secondary",
            ):
                repository._db.delete_trip(selected_id)
                st.rerun()
