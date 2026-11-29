"""
Design System — Smart Speed Guard DBA
=======================================
Unified dark automotive visual identity for every dashboard page.
No emojis, no decorative Unicode symbols. Colour is always paired
with a readable text label.

Colour semantics (mandatory across the app):
  GREEN  — normal / healthy
  AMBER  — warning / moderate
  RED    — critical / error
  GREY   — inactive / unavailable / neutral
  BLUE   — informational
"""

from __future__ import annotations

# Colour palette (hex, no alpha games)
BG          = "#101216"   # near-black background
BG_CARD     = "#171B21"   # card surface
BG_CARD_ALT = "#1C222B"   # elevated surface
BORDER      = "#2A313C"   # subtle borders
TEXT        = "#E8EAED"   # primary text
TEXT_DIM    = "#9AA3AF"   # secondary text
TEXT_FAINT  = "#6B7480"   # tertiary text

GREEN  = "#34D399"
AMBER  = "#FBBF24"
RED    = "#F87171"
GREY   = "#9AA3AF"
BLUE   = "#60A5FA"
WHITE  = "#F5F7FA"

# Sensor channel colour assignments (consistent across all charts)
CHANNEL_COLORS = {
    "accel_x": "#60A5FA",   # blue — longitudinal
    "accel_y": "#FBBF24",   # amber — lateral
    "accel_z": "#A78BFA",   # violet — vertical
    "gyro_x":  "#34D399",   # green
    "gyro_y":  "#F472B6",   # pink
    "gyro_z":  "#38BDF8",   # sky — yaw
    "speed":   "#F5F7FA",   # white
}

# Behaviour → colour mapping
BEHAVIOUR_COLORS = {
    "NORMAL":               GREEN,
    "HARSH_BRAKING":        RED,
    "RAPID_ACCELERATION":   AMBER,
    "SUDDEN_LEFT_TURN":     BLUE,
    "SUDDEN_RIGHT_TURN":    "#A78BFA",
}

SEVERITY_COLORS = {
    "NONE":     GREEN,
    "LOW":      GREEN,
    "MEDIUM":   AMBER,
    "HIGH":     RED,
    "CRITICAL": "#EF4444",
}


def behaviour_display_name(label: str) -> str:
    """Convert a behaviour key to a clean display name."""
    mapping = {
        "NORMAL": "Normal Driving",
        "HARSH_BRAKING": "Harsh Braking",
        "RAPID_ACCELERATION": "Rapid Acceleration",
        "SUDDEN_LEFT_TURN": "Sudden Left Turn",
        "SUDDEN_RIGHT_TURN": "Sudden Right Turn",
    }
    return mapping.get(label, label.replace("_", " ").title())


def severity_display_name(sev: str) -> str:
    mapping = {
        "NONE": "None",
        "LOW": "Low",
        "MEDIUM": "Medium",
        "HIGH": "High",
        "CRITICAL": "Critical",
    }
    return mapping.get(sev, sev)


def score_color(score: float) -> str:
    if score >= 90:
        return GREEN
    if score >= 75:
        return BLUE
    if score >= 60:
        return AMBER
    return RED


def score_grade(score: float) -> str:
    if score >= 90:
        return "Excellent"
    if score >= 75:
        return "Good"
    if score >= 60:
        return "Fair"
    if score >= 40:
        return "Poor"
    return "Critical"


# ---------------------------------------------------------------------------
# Plotly shared layout
# ---------------------------------------------------------------------------

PLOTLY_LAYOUT = dict(
    template="plotly_dark",
    paper_bgcolor=BG_CARD,
    plot_bgcolor=BG_CARD,
    font=dict(color=TEXT, family="Inter, Helvetica, Arial, sans-serif", size=12),
    margin=dict(l=48, r=16, t=32, b=40),
    showlegend=True,
    legend=dict(
        bgcolor="rgba(0,0,0,0)",
        font=dict(size=11, color=TEXT_DIM),
        orientation="h",
        y=-0.18,
    ),
    xaxis=dict(
        gridcolor=BORDER,
        zerolinecolor=BORDER,
        showgrid=True,
        tickfont=dict(size=10, color=TEXT_DIM),
    ),
    yaxis=dict(
        gridcolor=BORDER,
        zerolinecolor=BORDER,
        showgrid=True,
        tickfont=dict(size=10, color=TEXT_DIM),
    ),
)


def apply_plotly_layout(fig, y_title: str | None = None, x_title: str = "Time (s)"):
    fig.update_layout(**PLOTLY_LAYOUT)
    fig.update_xaxes(title_text=x_title)
    if y_title:
        fig.update_yaxes(title_text=y_title)
    return fig
