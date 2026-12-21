"""Visual layer: theme CSS, HTML card builders and dashboard charts.

All text that comes from resumes (names, roles, emails) MUST go through
`esc()` before it is placed into HTML.
"""

import html
from datetime import date, timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

FOREST = "#0b3d26"
GREEN = "#1f7a4d"
MID = "#2e9962"
MINT = "#6cc79a"
CANVAS = "#eef0ee"
INK = "#14261c"
MUTED = "#6b7d72"
AMBER = "#c98a1b"
ROSE = "#b4483f"

AVATAR_COLORS = ["#cfe8d9", "#f3dcc4", "#d7dcf3", "#f1d3d8", "#dfe9c6", "#cdeaea"]

CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');

html, body, [class*="css"], .stApp, button, input, textarea, select {{
    font-family: 'Plus Jakarta Sans', 'Segoe UI', system-ui, sans-serif !important;
}}
.stApp {{ background: {CANVAS}; color: {INK}; }}
#MainMenu, footer, [data-testid="stMainMenu"],
[data-testid="stToolbarActions"], [data-testid="stAppDeployButton"] {{ visibility: hidden; }}
header[data-testid="stHeader"] {{ background: transparent; }}
.block-container {{ padding-top: 1.6rem; max-width: 1280px; }}

/* ---------- sidebar ---------- */
[data-testid="stSidebar"] {{
    background: #ffffff;
    border-right: none;
    border-radius: 0 24px 24px 0;
}}
[data-testid="stSidebar"] [role="radiogroup"] {{ gap: 2px; }}
[data-testid="stSidebar"] [role="radiogroup"] label {{
    padding: 10px 14px; border-radius: 12px; width: 100%;
    color: {MUTED}; font-weight: 600; cursor: pointer;
}}
[data-testid="stSidebar"] [role="radiogroup"] label > div:first-child {{ display: none; }}
[data-testid="stSidebar"] [role="radiogroup"] label:hover {{ background: #f1f5f2; }}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) {{
    background: #e6f2eb; color: {FOREST}; box-shadow: inset 3px 0 0 {GREEN};
}}
[data-testid="stSidebar"] [role="radiogroup"] label:last-of-type {{ margin-top: 22px; }}
.brand {{ display:flex; align-items:center; gap:10px; font-weight:800;
         font-size:1.25rem; color:{FOREST}; margin: 4px 0 18px 4px; }}
.brand-mark {{ width:34px; height:34px; border-radius:11px;
              background: linear-gradient(145deg,{GREEN},{FOREST});
              display:flex; align-items:center; justify-content:center; color:#fff; font-size:1rem; }}
.menu-label {{ color:#9aaaa0; font-size:.78rem; font-weight:700; margin: 6px 0 4px 6px; }}
.side-note {{ margin-top: 28px; padding: 18px; border-radius: 18px; color:#fff;
             background: radial-gradient(circle at 80% 0%, {MID}, {FOREST} 70%);
             font-size:.85rem; line-height:1.45; }}
.side-note b {{ display:block; font-size:1rem; margin-bottom:6px; }}

[data-testid="stExpandSidebarButton"],
[data-testid="stSidebarCollapsedControl"] {{
    display: flex !important; visibility: visible !important;
    position: fixed; top: 14px; left: 14px; z-index: 1000000;
    background: #ffffff; border-radius: 12px; padding: 4px;
}}

[data-testid="stSidebar"][aria-expanded="false"] {{ display: none; }}

/* ---------- headings ---------- */
.page-title {{ font-size: 2.05rem; font-weight: 800; letter-spacing: -.02em; margin: 0; color:{INK}; }}
.page-sub {{ color:{MUTED}; margin: 2px 0 14px 0; }}

/* ---------- KPI cards ---------- */
.kpi {{ background:#fff; border-radius: 20px; padding: 18px 20px; min-height: 132px;
       position: relative; }}
.kpi-title {{ font-weight: 600; font-size: .98rem; }}
.kpi-value {{ font-size: 2.9rem; font-weight: 700; line-height: 1.1; margin: 6px 0 4px; letter-spacing:-.02em; }}
.kpi-cap {{ font-size:.76rem; color:{GREEN}; font-weight:600; }}
.kpi-arrow {{ position:absolute; right:16px; top:16px; width:30px; height:30px; border-radius:50%;
             border:1px solid {FOREST}; display:flex; align-items:center; justify-content:center; font-size:.9rem; }}
.kpi.featured {{ background: linear-gradient(150deg, {GREEN} 0%, {FOREST} 100%); color:#fff; }}
.kpi.featured .kpi-cap {{ color:#bfe7d0; }}
.kpi.featured .kpi-arrow {{ background:#fff; color:{FOREST}; border:none; }}

/* ---------- panels (st.container(key="panel_...")) ---------- */
[class*="st-key-panel"] {{ background:#fff; border-radius: 20px; padding: 18px 20px; }}
.panel-title {{ font-weight: 700; font-size: 1.02rem; margin-bottom: 8px; }}
.st-key-panel_dark {{
    background: radial-gradient(circle at 85% 10%, {MID} 0%, {FOREST} 62%) !important; color:#fff; }}
.st-key-panel_dark .panel-title, .st-key-panel_dark p {{ color:#fff; }}
.big-number {{ font-size: 2.6rem; font-weight: 700; letter-spacing:-.02em; line-height:1.1; }}

/* ---------- list rows ---------- */
.row {{ display:flex; align-items:center; gap:12px; padding: 9px 0; border-bottom: 1px solid #f0f3f1; }}
.row:last-child {{ border-bottom: none; }}
.avatar {{ width:36px; height:36px; border-radius:50%; flex:none; display:flex;
          align-items:center; justify-content:center; font-weight:700; font-size:.82rem; color:{FOREST}; }}
.row-main {{ flex:1; min-width:0; }}
.row-name {{ font-weight:600; font-size:.92rem; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
.row-sub {{ font-size:.74rem; color:{MUTED}; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
.chip {{ font-size:.7rem; font-weight:600; padding:3px 10px; border-radius:999px; white-space:nowrap; border:1px solid; }}
.chip.Shortlisted {{ color:{GREEN}; background:#e9f5ee; border-color:#cfe6d8; }}
.chip.Pending {{ color:{AMBER}; background:#fdf4e2; border-color:#f3e2bd; }}
.chip.Rejected {{ color:{ROSE}; background:#fbeceb; border-color:#f0d0cd; }}
.score {{ font-weight:700; font-size:.95rem; min-width:48px; text-align:right; }}
.empty {{ color:{MUTED}; padding: 18px 0; }}

/* ---------- inputs, buttons, tables ---------- */
.stButton > button, .stDownloadButton > button {{
    border-radius: 999px; padding: .5rem 1.3rem; font-weight: 600; border: 1px solid {FOREST};
    background:#fff; color:{FOREST}; }}
.stButton > button[kind="primary"] {{ background:{FOREST}; color:#fff; border-color:{FOREST}; }}
.stButton > button:hover, .stDownloadButton > button:hover {{ border-color:{GREEN}; color:{GREEN}; }}
.stButton > button[kind="primary"]:hover {{ background:{GREEN}; color:#fff; }}
.st-key-panel_dark .stButton > button {{ background:#fff; border-color:#fff; }}
.st-key-panel_dark .stButton > button p,
.st-key-panel_dark .stButton > button span {{ color:{FOREST} !important; font-weight:600; }}
.st-key-panel_dark .stButton > button:hover {{ background:#e6f2eb; border-color:#e6f2eb; }}
[data-baseweb="input"], [data-baseweb="select"] > div, textarea {{ border-radius: 12px !important; }}
[data-testid="stMetric"] {{ background:#fff; border-radius:18px; padding:14px 18px; }}
[data-testid="stDataFrame"] {{ border-radius: 16px; overflow: hidden; }}
[data-testid="stExpander"] {{ background:#fff; border-radius:16px; border:none; }}
[data-testid="stFileUploaderDropzone"] {{ border-radius:16px; background:#fff; }}
@media (max-width: 900px) {{ .kpi-value {{ font-size: 2.2rem; }} }}
</style>
"""


def inject_css():
    st.markdown(CSS, unsafe_allow_html=True)


def esc(value):
    return html.escape("" if value is None else str(value))


# --------------------------------------------------
# HTML BUILDERS
# --------------------------------------------------

def brand():
    return (
        '<div class="brand"><div class="brand-mark">📑</div>'
        'Resume Parser</div>'
    )


def page_header(title, subtitle):
    st.markdown(
        f'<div class="page-title">{esc(title)}</div>'
        f'<div class="page-sub">{esc(subtitle)}</div>',
        unsafe_allow_html=True
    )


def kpi_card(title, value, caption, featured=False):
    return (
        f'<div class="kpi{" featured" if featured else ""}">'
        f'<div class="kpi-arrow">↗</div>'
        f'<div class="kpi-title">{esc(title)}</div>'
        f'<div class="kpi-value">{esc(value)}</div>'
        f'<div class="kpi-cap">{esc(caption)}</div></div>'
    )


def panel_title(text):
    return f'<div class="panel-title">{esc(text)}</div>'


def _initials(name):
    parts = [p for p in str(name or "?").split() if p]
    return (parts[0][0] + (parts[1][0] if len(parts) > 1 else "")).upper()


def avatar(name):
    color = AVATAR_COLORS[sum(map(ord, str(name or "?"))) % len(AVATAR_COLORS)]
    return (
        f'<div class="avatar" style="background:{color}">'
        f'{esc(_initials(name))}</div>'
    )


def status_chip(status):
    status = status if status in ("Shortlisted", "Pending", "Rejected") else "Pending"
    return f'<span class="chip {status}">{esc(status)}</span>'


def candidate_row(name, subtitle, status=None, score_text=None):
    right = ""
    if score_text is not None:
        right += f'<div class="score">{esc(score_text)}</div>'
    if status is not None:
        right += status_chip(status)
    return (
        f'<div class="row">{avatar(name)}'
        f'<div class="row-main"><div class="row-name">{esc(name or "Unknown")}</div>'
        f'<div class="row-sub">{esc(subtitle)}</div></div>{right}</div>'
    )


# --------------------------------------------------
# CHARTS
# --------------------------------------------------

def _clean_layout(fig, height):
    fig.update_layout(
        height=height, margin=dict(l=0, r=0, t=6, b=0),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        showlegend=False, font=dict(family="Plus Jakarta Sans, sans-serif", color=MUTED)
    )
    return fig


def weekly_activity_chart(df):
    """Screenings per day for the last 7 days; empty days are hatched."""

    today = date.today()
    days = [today - timedelta(days=offset) for offset in range(6, -1, -1)]

    counts = {day: 0 for day in days}

    if not df.empty:
        for stamp in df["screened_at"].dropna().str[:10]:
            try:
                day = date.fromisoformat(stamp)
            except ValueError:
                continue
            if day in counts:
                counts[day] += 1

    values = [counts[day] for day in days]
    peak = max(values) if values else 0
    labels = [day.strftime("%a") for day in days]

    colors, patterns = [], []

    for value in values:
        if value == 0:
            colors.append("#c9d2cc"); patterns.append("/")
        else:
            colors.append(FOREST if value == peak else MID if value > peak / 2 else MINT)
            patterns.append("")

    fig = go.Figure(go.Bar(
        x=labels, y=[v if v else max(peak, 1) * 0.8 for v in values],
        marker=dict(color=colors, pattern=dict(shape=patterns, bgcolor="#eef0ee", size=6)),
        text=[str(v) if v else "" for v in values], textposition="outside",
        customdata=values, hovertemplate="%{x}: %{customdata} screenings<extra></extra>"
    ))

    try:
        fig.update_layout(barcornerradius=22)
    except Exception:
        pass

    fig.update_layout(bargap=0.28)
    fig.update_xaxes(showgrid=False, showline=False)
    fig.update_yaxes(visible=False)

    return _clean_layout(fig, 230)


def review_progress_gauge(shortlisted, rejected, pending):
    """Half-donut: share of screenings that have a recruiter decision."""

    total = shortlisted + rejected + pending
    reviewed = shortlisted + rejected

    values = [shortlisted, rejected, pending, total or 1]

    fig = go.Figure(go.Pie(
        values=values, hole=0.62, sort=False, direction="clockwise", rotation=270,
        marker=dict(
            colors=[MID, FOREST, "#c9d2cc", "rgba(0,0,0,0)"],
            pattern=dict(shape=["", "", "/", ""], bgcolor="#eef0ee", size=6),
            line=dict(width=0)
        ),
        textinfo="none",
        hovertemplate="%{label}: %{value}<extra></extra>",
        labels=["Shortlisted", "Rejected", "Pending", ""]
    ))

    percent = round(reviewed / total * 100) if total else 0

    fig.add_annotation(
        text=f"<b>{percent}%</b><br><span style='font-size:12px'>Reviewed</span>",
        x=0.5, y=0.2, showarrow=False, font=dict(size=34, color=INK)
    )

    fig.update_layout(height=250)

    return _clean_layout(fig, 250)
