"""Visual identity for the Baladiya-Trust Streamlit command center.

Only presentation lives here: colours, CSS, hero/KPI helpers and the Plotly
layout. The data flow and the API client stay untouched.
"""
from __future__ import annotations

import html

import streamlit as st

# --------------------------------------------------------------------------- palette
CYAN = "#22D3EE"
BLUE = "#3B82F6"
AMBER = "#F59E0B"
ROSE = "#F43F5E"
GREEN = "#10B981"
VIOLET = "#A78BFA"
MUTED = "#9FB2CA"

SEVERITY_COLOR = {"CRITICAL": ROSE, "MEDIUM": AMBER, "LOW": GREEN}
SEVERITY_LABEL = {"CRITICAL": "Critique", "MEDIUM": "Moyenne", "LOW": "Faible"}
OUTCOME_COLOR = {
    "RELEASED": GREEN,
    "AWAITING_APPROVAL": AMBER,
    "HELD": ROSE,
    "REJECTED": ROSE,
    "NO_ACTION": BLUE,
    "ERROR": ROSE,
}
ROLE_LABEL = {
    "CITIZEN": "Citoyen",
    "MUNICIPAL_AUDITOR": "Auditeur municipal",
    "NATIONAL_ADMIN": "Administrateur national",
    "AGENT_SERVICE": "Service agent",
}

# --------------------------------------------------------------------------- CSS
CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');

/* Thème unique : sombre. */
:root,
[data-theme="dark"] {
  --bt-bg: #050B14;
  --bt-surface: #0B1324;
  --bt-surface-2: #111D33;
  --bt-border: rgba(148, 163, 184, .20);
  --bt-text: #EEF4FF;
  --bt-muted: #9FB2CA;
  --bt-cyan: #22D3EE;
  --bt-blue: #3B82F6;
  --bt-amber: #F59E0B;
  --bt-rose: #F43F5E;
  --bt-green: #10B981;
  --bt-violet: #A78BFA;
  color-scheme: dark;
}

html, body, [class*="css"] {
  font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif !important;
}
html, body { color: var(--bt-text); }

.stApp {
  background:
    radial-gradient(1100px 620px at 12% -12%, rgba(34, 211, 238, .13), transparent 55%),
    radial-gradient(900px 520px at 102% -5%, rgba(59, 130, 246, .12), transparent 52%),
    radial-gradient(800px 500px at 50% 110%, rgba(167, 139, 250, .06), transparent 55%),
    var(--bt-bg);
  color: var(--bt-text);
}

[data-testid="stHeader"] { background: transparent; }
[data-testid="stToolbar"] { right: 1rem; }
[data-testid="stAppDeployButton"], header [data-testid="stBaseButton-header"] { display: none !important; }
[data-testid="stDecoration"] { display: none !important; }
#MainMenu { visibility: hidden; }
footer { visibility: hidden; }

.block-container {
  padding-top: 2.1rem;
  padding-bottom: 3rem;
  max-width: 1420px;
}

/* ---------------------------------------------------------------- sidebar */
[data-testid="stSidebar"] {
  background: var(--bt-surface);
  border-right: 1px solid var(--bt-border);
}
[data-testid="stSidebar"] .block-container { padding-top: 1.3rem; }
[data-testid="stSidebar"] [data-testid="stForm"] {
  background: rgba(148, 163, 184, .05);
  padding: 16px;
}

.bt-brand { display: flex; align-items: center; gap: 12px; margin-bottom: 18px; }
.bt-brand-mark {
  width: 44px; height: 44px; border-radius: 13px; display: grid; place-items: center;
  font-size: 22px; background: linear-gradient(135deg, rgba(34,211,238,.25), rgba(59,130,246,.25));
  border: 1px solid rgba(34, 211, 238, .4); box-shadow: 0 8px 24px rgba(34, 211, 238, .18);
}
.bt-brand-name { font-size: 1.02rem; font-weight: 800; letter-spacing: -.01em; line-height: 1.15; }
.bt-brand-sub { font-size: .72rem; color: var(--bt-muted); letter-spacing: .08em; text-transform: uppercase; }

.bt-side-card {
  border: 1px solid var(--bt-border); border-radius: 16px; padding: 14px;
  background: linear-gradient(160deg, rgba(255,255,255,.045), rgba(255,255,255,.012));
  margin-bottom: 14px;
}
.bt-side-user { font-weight: 700; font-size: .95rem; margin-bottom: 2px; }
.bt-side-role { font-size: .78rem; color: var(--bt-cyan); margin-bottom: 10px; }
.bt-side-row { display: flex; justify-content: space-between; gap: 10px; font-size: .78rem; color: var(--bt-muted); padding: 3px 0; }
.bt-side-row b { color: var(--bt-text); font-weight: 600; text-align: right; }

.bt-api {
  display: flex; align-items: center; gap: 8px; font-size: .74rem; color: var(--bt-muted);
  border-top: 1px solid var(--bt-border); margin-top: 16px; padding-top: 14px; word-break: break-all;
}
.bt-dot { width: 8px; height: 8px; border-radius: 99px; background: var(--bt-green); box-shadow: 0 0 10px var(--bt-green); flex: none; }
.bt-dot.off { background: var(--bt-rose); box-shadow: 0 0 10px var(--bt-rose); }

/* ---------------------------------------------------------------- hero */
.bt-hero {
  position: relative; overflow: hidden; border: 1px solid var(--bt-border); border-radius: 24px;
  padding: 30px 34px; margin-bottom: 22px;
  background: linear-gradient(115deg, rgba(34,211,238,.13), rgba(59,130,246,.08) 48%, rgba(167,139,250,.07));
  box-shadow: 0 22px 60px rgba(0, 0, 0, .38);
}
.bt-hero::before {
  content: ""; position: absolute; width: 420px; height: 420px; right: -140px; top: -220px;
  background: radial-gradient(circle, rgba(34,211,238,.28), transparent 65%); pointer-events: none;
}
.bt-hero::after {
  content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: 4px;
  background: linear-gradient(180deg, var(--bt-cyan), var(--bt-blue), var(--bt-violet));
}
.bt-eyebrow {
  font-size: .72rem; font-weight: 700; letter-spacing: .16em; text-transform: uppercase;
  color: var(--bt-cyan); margin-bottom: 8px;
}
.bt-hero h1 {
  font-size: clamp(1.55rem, 2.4vw, 2.25rem); line-height: 1.12; letter-spacing: -.03em;
  font-weight: 800; margin: 0 0 8px; color: var(--bt-text);
}
.bt-hero p { color: var(--bt-muted); font-size: .95rem; max-width: 78ch; margin: 0; }
.bt-chips { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 18px; }
.bt-chip {
  border: 1px solid var(--bt-border); background: rgba(7, 13, 24, .55); color: var(--bt-muted);
  border-radius: 99px; padding: 5px 12px; font-size: .76rem;
}
.bt-chip b { color: var(--bt-text); font-weight: 600; }
.bt-chip.live { border-color: rgba(16, 185, 129, .45); color: #A7F3D0; }
.bt-chip.live::before { content: "●"; color: var(--bt-green); margin-right: 6px; }

/* ---------------------------------------------------------------- section */
.bt-section-wrap { margin: 10px 0 16px; }
.bt-section { display: flex; align-items: center; gap: 12px; }
.bt-section .bar { flex: none; width: 4px; height: 1.15rem; border-radius: 999px; background: linear-gradient(180deg, var(--bt-cyan), var(--bt-blue)); }
.bt-section h3 { margin: 0; color: var(--bt-text); font-size: 1.08rem; font-weight: 700; letter-spacing: -.01em; }
.bt-section h3 span { color: inherit; }
.bt-section-subtitle { display: block; color: var(--bt-muted); font-size: .82rem; margin: 5px 0 0 16px; }

/* ---------------------------------------------------------------- KPI cards */
.bt-kpi {
  --accent: var(--bt-cyan);
  position: relative; overflow: hidden; border: 1px solid var(--bt-border); border-radius: 22px;
  padding: 20px 22px 18px; min-height: 116px;
  background: linear-gradient(160deg, rgba(34,211,238,.045), rgba(255,255,255,.018) 45%, rgba(59,130,246,.035));
  box-shadow: 0 18px 44px rgba(0, 0, 0, .30), inset 0 1px 0 rgba(255,255,255,.05);
  transition: transform .15s ease;
}
.bt-kpi:hover { transform: translateY(-2px); }
.bt-kpi::after { content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: 3px; background: var(--accent); }
.bt-kpi .top { display: flex; align-items: center; gap: 8px; font-size: .76rem; letter-spacing: .05em; text-transform: uppercase; color: var(--bt-muted); font-weight: 600; }
.bt-kpi .icon { font-size: .95rem; }
.bt-kpi .value { font-size: 2rem; font-weight: 800; letter-spacing: -.04em; color: var(--bt-text); line-height: 1.15; margin-top: 8px; }
.bt-kpi .hint { font-size: .76rem; color: var(--bt-muted); margin-top: 4px; }
.bt-cyan { --accent: var(--bt-cyan); }
.bt-blue { --accent: var(--bt-blue); }
.bt-amber { --accent: var(--bt-amber); }
.bt-rose { --accent: var(--bt-rose); }
.bt-green { --accent: var(--bt-green); }
.bt-violet { --accent: var(--bt-violet); }

/* ---------------------------------------------------------------- tabs */
.stTabs [role="tablist"],
.stTabs [data-baseweb="tab-list"] {
  gap: 6px; background: rgba(148, 163, 184, .06); padding: 6px; border-radius: 999px;
  border: 1px solid var(--bt-border); margin-bottom: 6px;
  display: flex; overflow-x: auto; scrollbar-width: none;
}
.stTabs [role="tablist"]::-webkit-scrollbar { display: none; }
.stTabs [role="tab"],
.stTabs [data-baseweb="tab"] {
  border-radius: 999px; padding: 9px 18px; color: var(--bt-muted); font-weight: 600; font-size: .88rem;
  background: transparent; transition: transform .12s ease;
  white-space: nowrap; min-height: 2.45rem;
}
.stTabs [role="tab"]:hover,
.stTabs [data-baseweb="tab"]:hover { color: var(--bt-text); background: rgba(148, 163, 184, .08); }
.stTabs [role="tab"]:active,
.stTabs [data-baseweb="tab"]:active { transform: scale(.97); }
.stTabs [aria-selected="true"] {
  background: linear-gradient(135deg, rgba(34,211,238,.24), rgba(59,130,246,.24)) !important;
  color: #FFFFFF !important; box-shadow: inset 0 0 0 1px rgba(34, 211, 238, .42);
  border-radius: 999px !important;
}
.stTabs [role="tab"] .react-aria-SelectionIndicator,
.stTabs [data-baseweb="tab-highlight"],
.stTabs [data-baseweb="tab-border"] { display: none; }
.stTabs [role="tab"] p { color: inherit; }

/* ---------------------------------------------------------------- buttons */
.stButton > button, .stFormSubmitButton > button {
  border-radius: 999px; border: 1px solid rgba(34, 211, 238, .38);
  background: linear-gradient(135deg, #0E7490, #2563EB); color: #FFFFFF;
  font-weight: 600; font-size: .88rem; padding: .55rem 1.1rem;
  transition: transform .12s ease;
}
.stButton > button:hover, .stFormSubmitButton > button:hover {
  transform: translateY(-1px); box-shadow: 0 10px 26px rgba(34, 211, 238, .16); color: #FFFFFF;
}
.stButton > button:active, .stFormSubmitButton > button:active { transform: scale(.97); }

.stButton > button[kind="secondary"] {
  background: rgba(148, 163, 184, .08); border-color: var(--bt-border); color: var(--bt-text);
  border-radius: 999px;
}
.stButton > button[kind="secondary"]:hover { box-shadow: none; background: rgba(148, 163, 184, .14); }

/* ---------------------------------------------------------------- inputs */
[data-baseweb="input"], [data-baseweb="textarea"], [data-baseweb="select"] { border-radius: 12px; }
.stTextInput input, .stTextArea textarea, .stNumberInput input {
  background: rgba(5, 11, 20, .72) !important; color: var(--bt-text) !important;
}
[data-baseweb="select"] > div { background: rgba(5, 11, 20, .72) !important; }
.stTextInput input:focus, .stTextArea textarea:focus { border-color: rgba(34, 211, 238, .55) !important; }

/* ---------------------------------------------------------------- containers */
[data-testid="stForm"] {
  background: linear-gradient(160deg, rgba(255,255,255,.045), rgba(255,255,255,.012));
  border: 1px solid var(--bt-border); border-radius: 20px; padding: 22px;
  box-shadow: 0 18px 44px rgba(0, 0, 0, .26);
}
[data-testid="stVerticalBlockBorderWrapper"] { border-radius: 18px; }
[data-testid="stExpander"] {
  border: 1px solid var(--bt-border); border-radius: 14px; background: rgba(148, 163, 184, .04);
  overflow: hidden;
}
[data-testid="stDataFrame"] { border-radius: 14px; overflow: hidden; border: 1px solid var(--bt-border); }
.stAlert { border-radius: 14px; }
hr { border-color: var(--bt-border) !important; }

/* native metric fallback (still used in a few places) */
[data-testid="stMetric"] {
  background: linear-gradient(160deg, rgba(255,255,255,.05), rgba(255,255,255,.015));
  border: 1px solid var(--bt-border); border-radius: 16px; padding: 14px 16px;
}

/* ---------------------------------------------------------------- banners */
.bt-banner {
  display: flex; align-items: center; gap: 12px; border-radius: 14px; padding: 13px 16px;
  border: 1px solid var(--bt-border); background: rgba(148, 163, 184, .06); margin: 4px 0 14px;
}
.bt-banner .tag { font-size: .7rem; letter-spacing: .1em; text-transform: uppercase; font-weight: 700; color: var(--bt-muted); }
.bt-banner .val { font-weight: 700; font-size: .95rem; }
.bt-banner.green { border-color: rgba(16,185,129,.4); background: rgba(16,185,129,.10); }
.bt-banner.green .val { color: #6EE7B7; }
.bt-banner.amber { border-color: rgba(245,158,11,.4); background: rgba(245,158,11,.10); }
.bt-banner.amber .val { color: #FCD34D; }
.bt-banner.rose { border-color: rgba(244,63,94,.4); background: rgba(244,63,94,.10); }
.bt-banner.rose .val { color: #FDA4AF; }
.bt-banner.blue { border-color: rgba(59,130,246,.4); background: rgba(59,130,246,.10); }
.bt-banner.blue .val { color: #93C5FD; }

.bt-trace { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin: 8px 0 4px; }
.bt-step {
  font-size: .76rem; padding: 5px 10px; border-radius: 99px; color: #CFFAFE;
  border: 1px solid rgba(34, 211, 238, .30); background: rgba(34, 211, 238, .08);
}
.bt-arrow { color: var(--bt-muted); font-size: .8rem; }

.bt-demo { display: flex; flex-wrap: wrap; gap: 8px; justify-content: center; margin-top: 16px; }
.bt-demo span {
  font-size: .76rem; color: var(--bt-muted); border: 1px dashed var(--bt-border);
  border-radius: 99px; padding: 5px 12px;
}
.bt-demo code { color: var(--bt-cyan); }

/* plotly: transparent, no modebar clutter */
.js-plotly-plot .plotly .modebar { display: none !important; }




/* ---------------------------------------------------------------- focus + motion */
.stButton > button:focus-visible,
.stFormSubmitButton > button:focus-visible,
.stTabs [data-baseweb="tab"]:focus-visible,
.stTextInput input:focus-visible,
.stTextArea textarea:focus-visible,
.stNumberInput input:focus-visible,
[data-baseweb="select"]:focus-visible {
  outline: 2px solid var(--bt-cyan); outline-offset: 2px;
}

@media (prefers-reduced-motion: reduce) {
  .stButton > button,
  .stFormSubmitButton > button,
  .stTabs [data-baseweb="tab"],
  .bt-kpi { transition: none; }
  .stButton > button:hover,
  .stFormSubmitButton > button:hover,
  .stButton > button:active,
  .stFormSubmitButton > button:active,
  .stTabs [data-baseweb="tab"]:active,
  .bt-kpi:hover { transform: none; }
}
</style>
"""


def inject() -> None:
    """Inject global CSS and select the dark theme."""
    st.session_state.theme_mode = "dark"
    st.markdown(CSS, unsafe_allow_html=True)

    try:
        import streamlit.components.v1 as components

        components.html(
            """<script>
            (function () {
                const root = window.parent.document.documentElement;
                root.setAttribute("data-theme", "dark");
                root.style.colorScheme = "dark";
            })();
            </script>""",
            height=0,
        )
    except Exception:
        # CSS remains applied; only the JS synchronization is skipped.
        pass

def _escape(value) -> str:
    return html.escape(str(value))


def hero(title: str, subtitle: str, chips=None, eyebrow: str = "DS2 2026–2027 · Track 4") -> None:
    chips = chips or []
    parts = []
    for chip in chips:
        label = chip[0]
        value = chip[1] if len(chip) > 1 else None
        kind = chip[2] if len(chip) > 2 else None
        body = f"<b>{_escape(label)}</b>" + ("" if value is None else " " + _escape(value))
        parts.append(f'<span class="bt-chip{" live" if kind == "live" else ""}">{body}</span>')
    chip_html = "".join(parts)
    st.markdown(
        f'<div class="bt-hero"><div class="bt-eyebrow">{_escape(eyebrow)}</div>'
        f"<h1>{_escape(title)}</h1><p>{_escape(subtitle)}</p>"
        f'<div class="bt-chips">{chip_html}</div></div>',
        unsafe_allow_html=True,
    )


def section(title: str, subtitle: str = "") -> None:
    subtitle_html = (
        f'<span class="bt-section-subtitle">{_escape(subtitle)}</span>' if subtitle else ""
    )
    st.markdown(
        '<div class="bt-section-wrap">'
        f'<div class="bt-section"><div class="bar"></div><h3>{_escape(title)}</h3></div>'
        f'{subtitle_html}</div>',
        unsafe_allow_html=True,
    )


def kpi(label: str, value, hint: str = "", icon: str = "", tone: str = "cyan") -> None:
    st.markdown(
        f'<div class="bt-kpi bt-{tone}"><div class="top"><span class="icon">{_escape(icon)}</span>'
        f'{_escape(label)}</div><div class="value">{_escape(value)}</div>'
        f'<div class="hint">{_escape(hint)}</div></div>',
        unsafe_allow_html=True,
    )


def banner(label: str, value: str, tone: str = "blue") -> None:
    st.markdown(
        f'<div class="bt-banner {tone}"><span class="tag">{_escape(label)}</span>'
        f'<span class="val">{_escape(value)}</span></div>',
        unsafe_allow_html=True,
    )


def trace(steps) -> None:
    if not steps:
        return
    parts = [f'<span class="bt-step">{_escape(step)}</span>' for step in steps]
    st.markdown(f'<div class="bt-trace">{"<span class=\'bt-arrow\'>→</span>".join(parts)}</div>', unsafe_allow_html=True)


def style_fig(fig, height: int = 360, title: str | None = None):
    """Apply the shared dark Plotly look to a figure."""
    if title:
        fig.update_layout(title=title)
    fig.update_layout(
        template="plotly_dark",
        height=height,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, sans-serif", color="#CBD5E1", size=12),
        margin=dict(l=14, r=14, t=54, b=16),
        colorway=[CYAN, BLUE, AMBER, ROSE, GREEN, VIOLET],
        title=dict(font=dict(size=15, color="#E2E8F0"), x=0.01, xanchor="left"),
        legend=dict(
            orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1,
            bgcolor="rgba(0,0,0,0)", font=dict(size=11, color=MUTED),
        ),
        hoverlabel=dict(bgcolor="#0B1324", bordercolor="rgba(148,163,184,.3)", font=dict(color="#EEF4FF")),
    )
    fig.update_xaxes(gridcolor="rgba(148,163,184,.12)", zeroline=False, linecolor="rgba(148,163,184,.2)")
    fig.update_yaxes(gridcolor="rgba(148,163,184,.12)", zeroline=False, linecolor="rgba(148,163,184,.2)")
    return fig
