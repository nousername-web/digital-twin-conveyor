"""Briques d'affichage du cockpit (sans logique métier).

Principe visuel : interface claire et sobre, inspirée des IHM industrielles (ISA-101) et des
tableaux de bord d'entreprise. Fond neutre chaud, typographie unique, aucune icône décorative.
La couleur est réservée à ce qui demande l'attention (statut, écart, erreur).
Tout texte provenant de l'API ou de la télémétrie est échappé avant affichage.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from html import escape
from typing import Iterable, Optional

import pandas as pd
import plotly.graph_objects as go

from models import Diagnostic
from telemetry import BASELINES, LABELS, NOISE_SD, UNITS, get_profile

# --------------------------------------------------------------------------- #
# Palette (neutres chauds + ardoise ; couleurs d'état désaturées)
# --------------------------------------------------------------------------- #
BG = "#F4F1EA"          # fond beige clair
CARD = "#FFFFFF"        # cartes
CARD_2 = "#FAF8F3"      # zones secondaires
BORDER = "#E2DCD0"      # filets
INK = "#1E2329"         # texte principal
MUTED = "#6E6A62"       # texte secondaire
ACCENT = "#1F3A5F"      # ardoise (couleur de marque)
OK = "#2F6F4F"          # vert sobre
WARN = "#B26B00"        # ocre
BAD = "#A32A1F"         # rouge brique
NEUTRAL = "#7A7469"     # gris chaud
BASELINE_GREY = "#9A9388"
GRID = "#EEE9DF"
BAND = "rgba(31,58,95,0.06)"

FONT = "'IBM Plex Sans', 'Segoe UI', Helvetica, Arial, sans-serif"
MONO = "'IBM Plex Mono', Consolas, monospace"

# Statut du contrat -> (libellé affiché, couleur). Le code brut reste visible.
STATUS_STYLE = {
    "NORMAL": ("Normal", OK),
    "WARNING": ("À vérifier", WARN),
    "UNKNOWN": ("Indéterminé", NEUTRAL),
}
CONFIDENCE_FR = {"LOW": "Faible", "MEDIUM": "Moyenne", "HIGH": "Élevée"}
CONFIDENCE_LEVEL = {"LOW": 1, "MEDIUM": 2, "HIGH": 3}
SHORT_LABELS = {"motor_temp": "Temp. moteur", "belt_speed": "Vitesse courroie"}
BAND_SIGMA = 3  # plage habituelle tracée : référence ± 3 écarts-types du bruit


def _h(html: str) -> str:
    """Compacte un bloc HTML (évite que Markdown l'interprète comme du code)."""
    return " ".join(line.strip() for line in html.splitlines() if line.strip())


# --------------------------------------------------------------------------- #
# Formats
# --------------------------------------------------------------------------- #
def fmt_value(value: Optional[float], unit: Optional[str] = None, digits: int = 2) -> str:
    if value is None:
        return "—"
    text = f"{value:.{digits}f}"
    return f"{text} {unit}" if unit else text


def fmt_utc(dt: Optional[datetime]) -> str:
    return "—" if dt is None else dt.astimezone(timezone.utc).strftime("%H:%M:%S UTC")


def fmt_age(dt: datetime, now: Optional[datetime] = None) -> str:
    seconds = max(0, int(((now or datetime.now(timezone.utc)) - dt).total_seconds()))
    if seconds < 60:
        return f"il y a {seconds} s"
    return f"il y a {seconds // 60} min {seconds % 60:02d} s"


def _digits(signal: str) -> int:
    return {"throughput": 0, "belt_speed": 3, "motor_temp": 1}.get(signal, 2)


# --------------------------------------------------------------------------- #
# Style global
# --------------------------------------------------------------------------- #
GLOBAL_CSS = _h(f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=IBM+Plex+Sans:wght@400;500;600;700&display=swap');
html, body, .stApp, .stApp p, .stApp label, .stApp input, .stApp button, .stApp textarea,
.stApp select, [data-testid="stMarkdownContainer"], [data-testid="stWidgetLabel"] {{ font-family: {FONT} !important; }}
.stApp {{ background: {BG}; }}
.block-container {{ padding-top: 1.4rem; padding-bottom: 3rem; max-width: 1560px; }}
#MainMenu, footer, [data-testid="stAppDeployButton"], [data-testid="stDecoration"] {{ display: none !important; }}
[data-testid="stHeader"] {{ background: transparent; }}
[data-testid="stSidebar"] {{ background: {CARD_2}; border-right: 1px solid {BORDER}; }}
[data-testid="stSidebar"] .block-container {{ padding-top: 1rem; }}
div[data-testid="stPlotlyChart"] {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 6px;
  padding: 4px 4px 0 4px; overflow: hidden; }}
div[data-testid="stDataFrame"] {{ border: 1px solid {BORDER}; border-radius: 6px; }}
.stButton > button, .stDownloadButton > button {{ border-radius: 4px; font-weight: 500; letter-spacing: .2px;
  box-shadow: none; }}
.stButton > button[kind="primary"] {{ background: {ACCENT}; border-color: {ACCENT}; color: #FFFFFF; }}
.stButton > button[kind="primary"]:hover {{ background: #16304F; border-color: #16304F; }}
.stButton > button[kind="secondary"] {{ background: {CARD}; border-color: {BORDER}; color: {INK}; }}
[data-testid="stAlert"] {{ border-radius: 4px; }}

.ck-brand {{ font-size: .7rem; font-weight: 600; letter-spacing: 1.6px; text-transform: uppercase; color: {MUTED};
  padding-bottom: 10px; border-bottom: 1px solid {BORDER}; margin-bottom: 14px; }}
.ck-side-h {{ font-size: .7rem; font-weight: 600; letter-spacing: 1.4px; text-transform: uppercase; color: {MUTED};
  margin: 4px 0 8px; }}

.ck-header {{ display:flex; align-items:flex-end; justify-content:space-between; gap:24px;
  border-bottom: 2px solid {ACCENT}; padding: 4px 0 14px; margin-bottom: 18px; }}
.ck-eyebrow {{ font-size:.72rem; font-weight:600; letter-spacing:1.6px; text-transform:uppercase; color:{MUTED}; }}
.ck-title {{ font-size:1.6rem; font-weight:600; color:{INK}; letter-spacing:-.2px; margin-top:2px; }}
.ck-sub {{ color:{MUTED}; font-size:.86rem; margin-top:4px; }}
.ck-tags {{ display:flex; gap:8px; flex-wrap:nowrap; justify-content:flex-end; }}
.ck-tag {{ border:1px solid {BORDER}; background:{CARD}; color:{MUTED}; border-radius:3px;
  padding:4px 10px; font-size:.74rem; font-weight:500; white-space:nowrap; letter-spacing:.2px; }}
.ck-tag.warn {{ color:{WARN}; border-color:{WARN}66; background:#FBF3E4; font-weight:600; }}

.ck-section {{ display:flex; align-items:baseline; justify-content:space-between; gap:12px;
  margin:26px 0 10px; padding-bottom:6px; border-bottom:1px solid {BORDER}; }}
.ck-section h3 {{ margin:0; padding:0; font-size:.8rem; color:{INK}; font-weight:600; letter-spacing:1.4px;
  text-transform:uppercase; }}
.ck-section span {{ color:{MUTED}; font-size:.8rem; }}

.ck-status-bar {{ display:grid; grid-template-columns: repeat(4, minmax(0,1fr)); background:{CARD};
  border:1px solid {BORDER}; border-radius:6px; margin-bottom:6px; }}
.ck-cell {{ padding:12px 16px; border-right:1px solid {BORDER}; min-width:0; }}
.ck-cell:last-child {{ border-right:none; }}
.ck-cell .k {{ color:{MUTED}; font-size:.68rem; text-transform:uppercase; letter-spacing:1.2px; font-weight:600; }}
.ck-cell .v {{ color:{INK}; font-size:.9rem; font-weight:500; margin-top:5px; white-space:nowrap;
  overflow:hidden; text-overflow:ellipsis; }}
.ck-dot {{ display:inline-block; width:8px; height:8px; border-radius:50%; margin-right:8px; vertical-align:1px; }}
.ck-prog {{ height:3px; background:{GRID}; margin-top:8px; }}
.ck-prog > div {{ height:100%; }}

.ck-kpis {{ display:grid; grid-template-columns: repeat(5, minmax(0,1fr)); background:{CARD};
  border:1px solid {BORDER}; border-radius:6px; margin-bottom:12px; }}
.ck-kpi {{ padding:14px 16px; border-right:1px solid {BORDER}; min-width:0; position:relative; }}
.ck-kpi:last-child {{ border-right:none; }}
.ck-kpi::before {{ content:""; position:absolute; left:0; right:0; top:0; height:3px; background:var(--c); }}
.ck-kpi .lbl {{ color:{MUTED}; font-size:.72rem; font-weight:600; letter-spacing:1px; text-transform:uppercase;
  white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
.ck-kpi .val {{ color:{INK}; font-size:1.7rem; font-weight:500; line-height:1.15; margin-top:6px;
  font-family:{MONO}; font-variant-numeric: tabular-nums; letter-spacing:-.5px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
.ck-kpi .unit {{ color:{MUTED}; font-size:.72rem; font-weight:400; margin-left:5px; font-family:{FONT}; letter-spacing:0; }}
.ck-kpi .dev {{ font-size:.76rem; font-weight:600; margin-top:6px; color:var(--c); white-space:nowrap;
  overflow:hidden; text-overflow:ellipsis; }}
.ck-kpi .ref {{ color:{MUTED}; font-size:.72rem; margin-top:2px; white-space:nowrap; }}

.ck-card {{ background:{CARD}; border:1px solid {BORDER}; border-radius:6px; padding:16px 18px;
  overflow-x:auto; box-sizing:border-box; margin-bottom:12px; }}
.ck-card h4 {{ margin:0 0 12px; font-size:.7rem; color:{MUTED}; text-transform:uppercase;
  letter-spacing:1.3px; font-weight:600; }}

.ck-status {{ background:{CARD}; border:1px solid {BORDER}; border-left:4px solid var(--c);
  border-radius:6px; padding:18px 22px; margin-bottom:8px; }}
.ck-status .row {{ display:flex; align-items:center; gap:12px; }}
.ck-status .badge {{ display:inline-block; color:var(--c); border:1px solid var(--c); background:var(--bg);
  font-weight:600; border-radius:3px; padding:3px 10px; font-size:.74rem; letter-spacing:1.2px; text-transform:uppercase; }}
.ck-status .code {{ color:{MUTED}; font-size:.74rem; font-family:{MONO}; }}
.ck-status .cause {{ color:{INK}; font-size:1.35rem; font-weight:600; line-height:1.3; margin:12px 0 6px; }}
.ck-status .expl {{ color:#3E434A; font-size:.95rem; line-height:1.6; max-width:980px; }}
.ck-conf {{ display:flex; align-items:center; gap:10px; margin-top:14px; color:{MUTED}; font-size:.78rem; }}
.ck-conf .bars {{ display:flex; gap:3px; }}
.ck-conf .bars i {{ display:block; width:20px; height:5px; background:{GRID}; }}
.ck-stale {{ margin-top:14px; background:#F8ECEA; border-left:3px solid {BAD}; color:{BAD};
  padding:8px 12px; font-weight:500; font-size:.86rem; }}

.ck-meta {{ display:flex; flex-wrap:wrap; gap:0; margin:0 0 12px; background:{CARD}; border:1px solid {BORDER};
  border-radius:6px; }}
.ck-chip {{ padding:8px 16px; border-right:1px solid {BORDER}; color:{MUTED}; font-size:.76rem; }}
.ck-chip:last-child {{ border-right:none; }}
.ck-chip b {{ color:{INK}; font-weight:500; margin-left:6px; font-family:{MONO}; font-size:.76rem; }}

.ck-ev {{ width:100%; border-collapse:collapse; font-size:.86rem; }}
.ck-ev th {{ text-align:left; color:{MUTED}; font-weight:600; font-size:.68rem; text-transform:uppercase;
  letter-spacing:1px; padding:0 10px 8px 0; border-bottom:1px solid {BORDER}; }}
.ck-ev td {{ padding:10px 10px 10px 0; border-bottom:1px solid {GRID}; color:{INK}; vertical-align:middle; }}
.ck-ev tr:last-child td {{ border-bottom:none; }}
.ck-ev .obs {{ color:#3E434A; }}
.ck-ev .num {{ white-space:nowrap; font-family:{MONO}; font-size:.82rem; }}
.ck-bar {{ height:4px; background:{GRID}; width:80px; display:inline-block; vertical-align:middle; margin-right:10px; }}
.ck-bar > div {{ height:100%; }}

.ck-list {{ list-style:none; margin:0; padding:0; counter-reset: item; }}
.ck-list li {{ display:flex; gap:12px; padding:9px 0; border-bottom:1px solid {GRID}; color:{INK}; font-size:.9rem; }}
.ck-list li:last-child {{ border-bottom:none; }}
.ck-list .n {{ flex:none; width:30px; white-space:nowrap; color:{ACCENT}; font-weight:600; font-family:{MONO}; font-size:.8rem; padding-top:1px; }}
.ck-ref .t {{ color:{INK}; font-weight:500; }}
.ck-ref .w {{ color:{MUTED}; font-size:.78rem; }}
.ck-ref code {{ background:{CARD_2}; border:1px solid {BORDER}; color:{MUTED}; border-radius:3px; padding:0 5px;
  font-size:.72rem; font-family:{MONO}; }}
.ck-empty {{ color:{MUTED}; font-size:.86rem; }}

.ck-alert {{ background:{CARD}; border:1px solid {BORDER}; border-left:4px solid var(--c); border-radius:6px;
  padding:14px 18px; color:{INK}; margin-bottom:10px; }}
.ck-alert .t {{ font-weight:600; color:var(--c); margin-bottom:4px; font-size:.92rem; }}
.ck-alert .x {{ font-size:.9rem; color:#3E434A; }}
.ck-alert .d {{ color:{MUTED}; font-size:.76rem; margin-top:8px; font-family:{MONO}; }}

.ck-wait {{ display:flex; align-items:center; gap:14px; }}
.ck-spin {{ width:18px; height:18px; border:2px solid {GRID}; border-top-color:{ACCENT}; border-radius:50%;
  animation: ckspin .9s linear infinite; flex:none; }}
@keyframes ckspin {{ to {{ transform: rotate(360deg); }} }}

.ck-steps {{ display:grid; grid-template-columns: repeat(3, minmax(0,1fr)); gap:0; border:1px solid {BORDER}; }}
.ck-step {{ padding:14px 16px; color:#3E434A; font-size:.86rem; border-right:1px solid {BORDER}; background:{CARD_2}; }}
.ck-step:last-child {{ border-right:none; }}
.ck-step b {{ color:{ACCENT}; display:block; font-size:.7rem; letter-spacing:1.3px; text-transform:uppercase;
  margin-bottom:4px; }}

.ck-legend {{ display:flex; flex-direction:column; gap:11px; font-size:.84rem; color:#3E434A; }}
.ck-legend .sw {{ display:inline-block; width:24px; height:8px; margin-right:10px; vertical-align:middle; }}

.ck-side-desc {{ background:{CARD}; border:1px solid {BORDER}; border-left:3px solid {ACCENT}; border-radius:4px;
  padding:10px 12px; color:#3E434A; font-size:.8rem; line-height:1.5; margin:2px 0 12px; }}
.ck-side-desc b {{ color:{INK}; font-weight:600; display:block; margin-bottom:2px; }}
</style>
""")


# --------------------------------------------------------------------------- #
# En-tête, sections, barre sidebar
# --------------------------------------------------------------------------- #
def brand_html() -> str:
    return '<div class="ck-brand">Conveyor 2 drive · Jumeau numérique</div>'


def side_heading(text: str) -> str:
    return f'<div class="ck-side-h">{escape(text)}</div>'


def header_html(asset_id: str, telemetry_mode: str, api_mode: str) -> str:
    tel = "Télémétrie simulée" if telemetry_mode == "mock" else "Télémétrie MQTT"
    api = "Diagnostic simulé" if api_mode == "mock" else "Diagnostic : service IA"
    return _h(f"""
    <div class="ck-header">
      <div>
        <div class="ck-eyebrow">Ligne 1 · {escape(asset_id)}</div>
        <div class="ck-title">Cockpit de diagnostic</div>
        <div class="ck-sub">Aide au diagnostic humain · aucune commande d'arrêt</div>
      </div>
      <div class="ck-tags">
        <span class="ck-tag warn">Données synthétiques — prototype</span>
        <span class="ck-tag">{escape(tel)}</span>
        <span class="ck-tag">{escape(api)}</span>
      </div>
    </div>""")


def section_html(title: str, subtitle: str = "") -> str:
    return _h(f'<div class="ck-section"><h3>{escape(title)}</h3><span>{escape(subtitle)}</span></div>')


def pill(key: str, value: str, color: str, live: bool = False, progress: Optional[float] = None) -> str:
    bar = ""
    if progress is not None:
        bar = (f'<div class="ck-prog"><div style="width:{max(0.0, min(1.0, progress)) * 100:.0f}%;'
               f'background:{color};"></div></div>')
    return _h(f"""
    <div class="ck-cell"><div class="k">{escape(key)}</div>
    <div class="v" title="{escape(value)}"><span class="ck-dot" style="background:{color};"></span>{escape(value)}</div>
    {bar}</div>""")


def pills_html(items: Iterable[str]) -> str:
    return f'<div class="ck-status-bar">{"".join(items)}</div>'


# --------------------------------------------------------------------------- #
# Tuiles de mesures
# --------------------------------------------------------------------------- #
def kpi_tile(signal: str, value: Optional[float], profile: str = "standard") -> str:
    """Dernière valeur + écart à la référence. La couleur indique seulement si la mesure
    sort de la plage habituelle (référence ± 3 σ du bruit) : ce n'est PAS un diagnostic."""
    prof = get_profile(profile)
    base, unit, noise = prof["baselines"][signal], prof["units"][signal], prof["noise_sd"][signal]
    d = _digits(signal)
    if value is None:
        color, val, dev = NEUTRAL, "—", "Valeur manquante"
    else:
        gap = value - base
        pct = gap / base * 100 if base else 0.0
        outside = abs(gap) > BAND_SIGMA * noise
        color = WARN if outside else "#CFC8BB"
        state = "Hors plage" if outside else "Normal"
        val = f"{value:.{d}f}"
        dev = f"{pct:+.1f} % · {state}"
    dev_color = WARN if color == WARN else MUTED
    return _h(f"""
    <div class="ck-kpi" style="--c:{color};">
      <div class="lbl" title="{escape(LABELS[signal])}">{escape(SHORT_LABELS.get(signal, LABELS[signal]))}</div>
      <div class="val">{val}<span class="unit">{escape(unit)}</span></div>
      <div class="dev" style="color:{dev_color};">{escape(dev)}</div>
      <div class="ref">Référence {base:.{d}f} {escape(unit)}</div>
    </div>""")


def kpis_html(latest_values: dict, signals: Iterable[str], profile: str = "standard") -> str:
    return f'<div class="ck-kpis">{"".join(kpi_tile(s, latest_values.get(s), profile) for s in signals)}</div>'


def legend_html(n_samples: int, window_min: int, last_ts: str, missing: list) -> str:
    miss = ""
    if missing:
        miss = (f'<div style="color:{WARN};font-weight:600;">Valeur manquante : '
                f'{escape(", ".join(missing))}. La courbe est interrompue, jamais tracée à zéro.</div>')
    return _h(f"""
    <div class="ck-card" style="height:100%;margin-bottom:0;">
      <h4>Lecture des courbes</h4>
      <div class="ck-legend">
        <div><span class="sw" style="background:{ACCENT};height:2px;"></span>Mesure en direct, 1 Hz</div>
        <div><span class="sw" style="border-top:2px dashed {BASELINE_GREY};height:0;"></span>Valeur de référence</div>
        <div><span class="sw" style="background:{BAND};border:1px solid #D9D3C7;"></span>Plage habituelle (réf.&nbsp;±&nbsp;3σ)</div>
        <div><span class="sw" style="background:{WARN};height:2px;"></span>Dernière mesure hors plage</div>
        {miss}
        <div style="color:{MUTED};font-size:.76rem;margin-top:4px;">{n_samples} mesures sur {window_min} min · dernière à {escape(last_ts)}</div>
      </div>
    </div>""")


# --------------------------------------------------------------------------- #
# Courbes
# --------------------------------------------------------------------------- #
def signal_chart(signal: str, samples: list, window_seconds: int = 300,
                 profile: str = "standard") -> go.Figure:
    """Courbe d'un signal sur la fenêtre glissante, avec la référence et la plage habituelle.
    Une valeur manquante (None) crée un trou dans la courbe, jamais un zéro."""
    prof = get_profile(profile)
    right = samples[-1].timestamp if samples else datetime.now(timezone.utc)
    left = right - timedelta(seconds=window_seconds)
    base, band = prof["baselines"][signal], BAND_SIGMA * prof["noise_sd"][signal]
    unit = prof["units"][signal]
    xs = [s.timestamp for s in samples]
    ys = [s.values.get(signal) for s in samples]

    last = next((v for v in reversed(ys) if v is not None), None)
    outside = last is not None and abs(last - base) > band
    color = WARN if outside else ACCENT

    fig = go.Figure()
    fig.add_trace(go.Scatter(x=[left, right], y=[base + band] * 2, mode="lines",
                             line=dict(width=0), hoverinfo="skip", showlegend=False))
    fig.add_trace(go.Scatter(x=[left, right], y=[base - band] * 2, mode="lines", fill="tonexty",
                             fillcolor=BAND, line=dict(width=0), hoverinfo="skip", showlegend=False))
    fig.add_trace(go.Scatter(x=[left, right], y=[base] * 2, mode="lines", name="référence",
                             line=dict(color=BASELINE_GREY, width=1, dash="dash"), hoverinfo="skip"))
    fig.add_trace(go.Scatter(
        x=xs, y=ys, mode="lines", name=LABELS[signal], connectgaps=False,
        line=dict(color=color, width=1.6),
        hovertemplate=f"%{{y:.{_digits(signal)}f}} {unit}<br>%{{x|%H:%M:%S}}<extra></extra>",
    ))

    valid = [v for v in ys if v is not None] + [base + band, base - band]
    lo, hi = min(valid), max(valid)
    pad = (hi - lo) * 0.15 or band
    fig.update_layout(
        title=dict(text=(f"{LABELS[signal]}<span style='color:{MUTED};font-size:11px'>"
                         f"   {unit}</span>"),
                   font=dict(size=13, color=INK), x=0.02, y=0.95),
        height=230, margin=dict(l=12, r=34, t=40, b=10), showlegend=False,
        paper_bgcolor=CARD, plot_bgcolor=CARD, hovermode="x unified",
        hoverlabel=dict(bgcolor=CARD, bordercolor=BORDER, font=dict(color=INK, family=FONT)),
        xaxis=dict(range=[left, right], showgrid=False, tickformat="%H:%M:%S", color=MUTED,
                   linecolor=BORDER, tickfont=dict(size=10), nticks=5),
        yaxis=dict(gridcolor=GRID, zeroline=False, color=MUTED, range=[lo - pad, hi + pad],
                   tickfont=dict(size=10), nticks=5),
        font=dict(color=INK, family=FONT),
    )
    return fig


# --------------------------------------------------------------------------- #
# Diagnostic
# --------------------------------------------------------------------------- #
_STATUS_BG = {OK: "#EAF2EC", WARN: "#FBF1E0", NEUTRAL: "#F1EFEA"}


def status_card_html(title: str, status: str, confidence: Optional[str], explanation: str,
                     stale_note: Optional[str] = None) -> str:
    """Carte de statut. Le statut vient du champ `status`, jamais du texte."""
    label, color = STATUS_STYLE.get(status, (status, NEUTRAL))
    bg = _STATUS_BG.get(color, "#F1EFEA")
    opacity = "0.55" if stale_note else "1"
    conf = ""
    if confidence:
        level = CONFIDENCE_LEVEL.get(confidence, 0)
        bars = "".join(f'<i style="background:{ACCENT if i < level else GRID};"></i>' for i in range(3))
        conf = (f'<div class="ck-conf"><span>Confiance</span><div class="bars">{bars}</div>'
                f'<span style="color:{INK};font-weight:600;">{escape(CONFIDENCE_FR.get(confidence, confidence))}</span>'
                f'<span>· appréciation qualitative, non probabiliste</span></div>')
    stale = f'<div class="ck-stale">Obsolète : {escape(stale_note)}</div>' if stale_note else ""
    return _h(f"""
    <div class="ck-status" style="--c:{color};--bg:{bg};">
      <div style="opacity:{opacity};">
        <div class="row"><span class="badge">{escape(label)}</span><span class="code">status = {escape(status)}</span></div>
        <div class="cause">{escape(title)}</div>
        <div class="expl">{escape(explanation)}</div>
        {conf}
      </div>
      {stale}
    </div>""")


def meta_html(items: Iterable[tuple]) -> str:
    chips = "".join(f'<span class="ck-chip">{escape(k)}<b>{escape(v)}</b></span>' for k, v in items)
    return f'<div class="ck-meta">{chips}</div>'


def evidence_frame(diagnostic: Diagnostic) -> pd.DataFrame:
    rows = []
    for item in diagnostic.evidence:
        gap = ""
        if item.latest_value is not None and item.baseline not in (None, 0):
            gap = f"{(item.latest_value - item.baseline) / item.baseline * 100:+.0f} %"
        rows.append({
            "Signal": LABELS.get(item.signal, item.signal),
            "Observation": item.observation,
            "Dernière valeur": fmt_value(item.latest_value, item.unit),
            "Baseline": fmt_value(item.baseline, item.unit),
            "Écart": gap,
        })
    return pd.DataFrame(rows, columns=["Signal", "Observation", "Dernière valeur", "Baseline", "Écart"])


def evidence_html(diagnostic: Diagnostic) -> str:
    if not diagnostic.evidence:
        return _h('<div class="ck-card"><h4>Preuves mesurées</h4><div class="ck-empty">Aucune preuve fournie pour ce statut.</div></div>')
    rows = []
    for item in diagnostic.evidence:
        bar = '<span class="ck-empty">—</span>'
        if item.latest_value is not None and item.baseline not in (None, 0):
            pct = (item.latest_value - item.baseline) / item.baseline * 100
            color = WARN if abs(pct) >= 10 else ACCENT
            bar = (f'<span class="ck-bar"><div style="width:{min(abs(pct), 100):.0f}%;background:{color};"></div></span>'
                   f'<span style="color:{color};font-weight:500;">{pct:+.0f} %</span>')
        rows.append(
            f'<tr><td style="font-weight:500;">{escape(LABELS.get(item.signal, item.signal))}</td>'
            f'<td class="obs">{escape(item.observation)}</td>'
            f'<td class="num">{escape(fmt_value(item.latest_value, item.unit))}</td>'
            f'<td class="num" style="color:{MUTED};">{escape(fmt_value(item.baseline, item.unit))}</td>'
            f'<td class="num">{bar}</td></tr>'
        )
    return _h(f"""
    <div class="ck-card"><h4>Preuves mesurées</h4>
    <table class="ck-ev"><thead><tr><th>Signal</th><th>Observation</th><th>Dernière valeur</th>
    <th>Référence</th><th>Écart</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>""")


def actions_html(actions: list) -> str:
    if not actions:
        body = '<div class="ck-empty">Aucune action recommandée.</div>'
    else:
        body = '<ul class="ck-list">' + "".join(
            f'<li><span class="n">{i:02d}</span><span>{escape(a)}</span></li>' for i, a in enumerate(actions, 1)
        ) + "</ul>"
    return _h(f'<div class="ck-card" style="height:100%;"><h4>Actions recommandées · vérification humaine</h4>{body}</div>')


def references_html(references: list) -> str:
    if not references:
        body = '<div class="ck-empty">Aucune source documentaire retrouvée.</div>'
    else:
        items = []
        for i, ref in enumerate(references, 1):
            where = ", ".join(x for x in (ref.source_section, f"page {ref.page}" if ref.page else None) if x)
            proc = f" · procédure {escape(ref.procedure_id)}" if ref.procedure_id else ""
            items.append(
                f'<li class="ck-ref"><span class="n">[{i}]</span><span><span class="t">{escape(ref.source_title)}</span>'
                f'{proc}<br><span class="w">{escape(where) if where else "Emplacement non précisé"}</span> '
                f'<code>{escape(ref.chunk_id)}</code></span></li>'
            )
        body = '<ul class="ck-list">' + "".join(items) + "</ul>"
    return _h(f'<div class="ck-card" style="height:100%;"><h4>Sources documentaires</h4>{body}</div>')


def alert_html(title: str, text: str, color: str = BAD, detail: str = "") -> str:
    det = f'<div class="d">{escape(detail)}</div>' if detail else ""
    return _h(f'<div class="ck-alert" style="--c:{color};"><div class="t">{escape(title)}</div>'
              f'<div class="x">{escape(text)}</div>{det}</div>')


def waiting_html(elapsed: float, timeout: float) -> str:
    return _h(f"""
    <div class="ck-card"><div class="ck-wait"><div class="ck-spin"></div>
    <div><span style="color:{INK};font-weight:600;">Analyse en cours depuis {elapsed:.0f} s</span>
    <div style="color:{MUTED};font-size:.82rem;">Délai maximal {timeout:.0f} s. Les courbes continuent de se mettre à jour.</div>
    </div></div></div>""")


def empty_diag_html() -> str:
    return _h("""
    <div class="ck-steps">
      <div class="ck-step"><b>Étape 1</b>Choisir un scénario dans le panneau de gauche, puis « Démarrer le scénario ».</div>
      <div class="ck-step"><b>Étape 2</b>Laisser évoluer les courbes : délai de 30 s, puis dérive progressive sur 180 s.</div>
      <div class="ck-step"><b>Étape 3</b>« Lancer le diagnostic » : l'IA analyse les 5 dernières minutes de mesures.</div>
    </div>""")


def scenario_desc_html(scenario_id: str) -> str:
    desc = {
        "S0": "<b>Fonctionnement normal</b>Tous les signaux restent autour de leur référence. "
              "Attendu : statut Normal, aucune fausse alarme.",
        "S1": "<b>Usure de roulement</b>La vibration triple, la température et le courant montent "
              "légèrement ; vitesse et cadence inchangées. Attendu : à vérifier, roulement.",
        "S2": "<b>Dérive du capteur de température</b>Seule la température mesurée monte ; le reste "
              "est normal. Attendu : doute sur le capteur, aucun arrêt recommandé.",
        "S3": "<b>Scénario combiné</b>S1 et S2 superposés (optionnel).",
        "none": "<b>Fonctionnement normal</b>Température ~40 °C, vibration ~1,2 mm/s, courant ~2,0 A, "
                "débit ~120 bouteilles/min.",
        "misalignment": "<b>Désalignement (Bloc A)</b>Vibration 1,2 → 5,2 mm/s, courant 2,0 → 2,8 A, "
                        "température 40 → 53 °C, débit 120 → 105 bouteilles/min.",
        "overheat": "<b>Surchauffe (Bloc A)</b>Température 40 → 75 °C, vibration et courant quasi "
                    "stables, débit inchangé.",
    }.get(scenario_id, "")
    return f'<div class="ck-side-desc">{desc}</div>'


STATUS_TABLE_COLORS = {"NORMAL": OK, "WARNING": WARN, "UNKNOWN": NEUTRAL}


def journal_style(value: str) -> str:
    color = STATUS_TABLE_COLORS.get(value, BAD)
    return f"color:{color};font-weight:600;"
