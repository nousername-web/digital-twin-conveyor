"""Cockpit du Conveyor 2 drive (rôle D) : `streamlit run app.py`.

Ce que fait cette page :
1. affiche la télémétrie en direct (5 signaux + baseline) ;
2. envoie les commandes de scénario (start / stop / reset) ;
3. demande un diagnostic à C (en arrière-plan, pour que les courbes restent vivantes) ;
4. affiche le diagnostic par ses champs, les erreurs et les résultats obsolètes ;
5. tient un journal horodaté des diagnostics.

Règle d'or : `scenario_id` ne part jamais vers l'API de diagnostic.
"""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pandas as pd
import streamlit as st

from api_client import DiagnosticOutcome, RealApiClient, user_message
from config import Settings, load_settings
from mock_api import FORCED_CHOICES, MockApiClient
from telemetry import (
    DEFAULT_ONSET_S, DEFAULT_RAMP_S, DEFAULT_SEED, LABELS, SIGNALS,
    MockTelemetrySource, MqttTelemetrySource, build_bloc_a_command, build_command, get_profile,
)
from ui import (
    ACCENT, BAD, MUTED, NEUTRAL, OK, WARN, GLOBAL_CSS, actions_html, brand_html, side_heading, alert_html, empty_diag_html,
    evidence_html, fmt_age, fmt_utc, fmt_value, header_html, journal_style, kpis_html, legend_html,
    meta_html, pill, pills_html, references_html, scenario_desc_html, section_html, signal_chart,
    status_card_html, waiting_html,
)

st.set_page_config(page_title="Cockpit de diagnostic · Conveyor 2", layout="wide",
                   initial_sidebar_state="expanded")


# --------------------------------------------------------------------------- #
# Ressources partagées (créées une seule fois)
# --------------------------------------------------------------------------- #
@st.cache_resource
def get_settings() -> Settings:
    return load_settings()


@st.cache_resource
def get_source():
    s = get_settings()
    if s.telemetry_mode == "mqtt":
        source = MqttTelemetrySource(
            s.mqtt_host, s.mqtt_port, s.topic_telemetry, s.topic_control,
            topic_events=s.topic_events, profile=s.simulator_profile,
        )
        source.start()
        return source
    return MockTelemetrySource(asset_id=s.asset_id, profile=s.simulator_profile)


@st.cache_resource
def get_client():
    s = get_settings()
    if s.api_mode == "real":
        return RealApiClient(s.api_base_url, s.asset_id, s.window_minutes, s.api_timeout_s)
    return MockApiClient(asset_id=s.asset_id, profile=s.simulator_profile)


@st.cache_resource
def get_executor() -> ThreadPoolExecutor:
    return ThreadPoolExecutor(max_workers=2, thread_name_prefix="diagnostic")


@st.cache_data(ttl=10, show_spinner=False)
def api_health(mode: str) -> tuple:
    return get_client().health()


def init_state() -> None:
    ss = st.session_state
    ss.setdefault("history", [])          # journal des diagnostics
    ss.setdefault("last_outcome", None)   # dernière tentative (réussie ou non)
    ss.setdefault("last_good", None)      # dernier diagnostic valide
    ss.setdefault("pending", None)        # requête en cours : {"future", "started_at"}
    ss.setdefault("last_call_ts", 0.0)
    ss.setdefault("last_command_at", None)
    ss.setdefault("command_feedback", None)  # (ok, texte)
    ss.setdefault("last_command_json", None)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------- #
# Barre latérale : contrôle du scénario et outils de test
# --------------------------------------------------------------------------- #
def sidebar(settings: Settings) -> None:
    source, client, ss = get_source(), get_client(), st.session_state
    prof = get_profile(settings.simulator_profile)
    scenarios = prof["scenarios"]
    is_bloc_a = settings.simulator_profile == "bloc_a"
    sb = st.sidebar

    sb.markdown(brand_html(), unsafe_allow_html=True)
    sb.markdown(side_heading("Contrôle du scénario"), unsafe_allow_html=True)
    if is_bloc_a:
        options = ["none", "misalignment", "overheat"]
    else:
        options = ["S0", "S1", "S2"] + (["S3"] if settings.enable_s3 else [])
    scenario_id = sb.selectbox("Scénario à lancer", options, key="sel_scenario",
                               format_func=lambda k: f"{k} · {scenarios[k]}")
    sb.markdown(scenario_desc_html(scenario_id), unsafe_allow_html=True)

    with sb.expander("Paramètres avancés", expanded=False):
        if is_bloc_a:
            ramp = st.number_input("Durée de la dérive (s)", min_value=10, max_value=1800,
                                   value=prof["default_ramp_s"], step=10, key="inp_ramp")
            onset, seed = 0, DEFAULT_SEED
        else:
            onset = st.number_input("Délai avant la dérive (s)", min_value=0, max_value=600,
                                    value=DEFAULT_ONSET_S, step=5, key="inp_onset")
            ramp = st.number_input("Durée de la dérive (s)", min_value=10, max_value=1800,
                                   value=DEFAULT_RAMP_S, step=10, key="inp_ramp")
            seed = st.number_input("Graine (rejeu identique)", min_value=0, value=DEFAULT_SEED,
                                   step=1, key="inp_seed")

    commands = {}
    if sb.button("Démarrer le scénario", type="primary", width="stretch", key="btn_start"):
        commands["start"] = (
            build_bloc_a_command("start", scenario_id, ramp) if is_bloc_a
            else build_command("start", scenario_id, onset, ramp, seed)
        )
    c2, c3 = sb.columns(2)
    if c2.button("Arrêter", width="stretch", key="btn_stop"):
        commands["stop"] = build_bloc_a_command("stop") if is_bloc_a else build_command("stop")
    if c3.button("Réinitialiser", width="stretch", key="btn_reset"):
        commands["reset"] = build_bloc_a_command("reset") if is_bloc_a else build_command("reset")

    for command in commands.values():
        result = source.send(command)
        ss.command_feedback = (result.ok, result.message)
        ss.last_command_json = {"topic": result.topic, "message": command}
        if result.ok:
            ss.last_command_at = utcnow()

    if ss.command_feedback:
        ok, text = ss.command_feedback
        (sb.success if ok else sb.error)(text)
    if ss.last_command_json:
        with sb.expander("Dernier message envoyé"):
            st.code(json.dumps(ss.last_command_json["message"], indent=2), language="json")
            if ss.last_command_json["topic"]:
                st.caption(f"Topic : {ss.last_command_json['topic']}")

    if settings.telemetry_mode == "mock" or settings.api_mode == "mock":
        sb.divider()
        sb.markdown(side_heading("Outils de test"), unsafe_allow_html=True)
        sb.caption("Provoquer volontairement des situations dégradées (mode simulé uniquement).")
    if settings.telemetry_mode == "mock":
        dropped = sb.multiselect("Simuler la perte d'un signal", SIGNALS, key="dropped",
                                 format_func=lambda k: LABELS[k])
        source.dropped_signals = set(dropped)
    if settings.api_mode == "mock":
        forced = sb.selectbox("Simuler une réponse de l'API", list(FORCED_CHOICES), key="forced",
                              format_func=lambda k: FORCED_CHOICES[k])
        client.forced = forced

    if settings.telemetry_mode == "mqtt":
        sb.divider()
        with sb.expander("Statistiques MQTT"):
            st.write(source.stats)


# --------------------------------------------------------------------------- #
# Zone live : état des connexions, mesures, courbes
# --------------------------------------------------------------------------- #
def connection_pills(settings: Settings, source) -> str:
    prof = get_profile(settings.simulator_profile)
    age = source.age_s()
    if settings.telemetry_mode == "mock":
        telemetry = pill("Télémétrie", "Simulée · 1 Hz", OK)
    elif not source.connected:
        telemetry = pill("Télémétrie", f"Broker non connecté ({settings.mqtt_host}:{settings.mqtt_port})", BAD)
    elif age is None:
        telemetry = pill("Télémétrie", "Connecté, aucune mesure reçue", WARN)
    elif age > 5:
        telemetry = pill("Télémétrie", f"Interrompue depuis {age:.0f} s", BAD)
    else:
        telemetry = pill("Télémétrie", "Reçue par MQTT · 1 Hz", OK)

    healthy, detail = api_health(settings.api_mode)
    api = pill("API de diagnostic", str(detail), OK if healthy else BAD)

    status = source.status()
    normal_label = f"{prof['normal_id']} · normal"
    if status["scenario_id"] is None:
        scenario = pill("Scénario lancé", "Inconnu (aucune mesure)", WARN)
        phase = pill("Phase", "—", NEUTRAL)
    elif not status["running"]:
        scenario = pill("Scénario lancé", normal_label, NEUTRAL)
        phase = pill("Phase", "Aucun scénario actif", NEUTRAL)
    else:
        sid = status["scenario_id"]
        short = prof["short_scenarios"].get(sid, prof["scenarios"].get(sid, sid))
        scenario = pill("Scénario lancé", f"{sid} · {short}" if short != sid else sid, ACCENT)
        ph, prog = status.get("phase"), status.get("progress")
        if ph == "dérive en cours" and prog is not None:
            phase = pill("Phase", f"Dérive en cours · {prog * 100:.0f} %", WARN, progress=prog)
        elif ph == "plateau":
            phase = pill("Phase", "Plateau (dérive terminée)", WARN, progress=1.0)
        elif ph:
            phase = pill("Phase", ph.capitalize(), ACCENT, progress=0.0)
        else:
            phase = pill("Phase", "Pilotée par le simulateur de A", ACCENT)
    return pills_html([telemetry, api, scenario, phase])


@st.fragment(run_every=2)
def live_panel() -> None:
    settings, source = get_settings(), get_source()
    source.poll()
    window = source.samples(last_seconds=settings.window_minutes * 60)

    st.markdown(connection_pills(settings, source), unsafe_allow_html=True)

    if not window:
        st.markdown(alert_html("En attente de télémétrie",
                               "Les mesures apparaissent dès la réception du premier message.", NEUTRAL),
                    unsafe_allow_html=True)
        return

    latest = window[-1]
    profile = settings.simulator_profile
    st.markdown(section_html("Mesures en direct", f"fenêtre glissante de {settings.window_minutes} min"),
                unsafe_allow_html=True)
    st.markdown(kpis_html(latest.values, SIGNALS, profile=profile), unsafe_allow_html=True)

    seconds = settings.window_minutes * 60
    row1 = st.columns(3, gap="small")
    for col, name in zip(row1, ("motor_temp", "vibration_rms", "motor_current")):
        col.plotly_chart(signal_chart(name, window, seconds, profile=profile), width="stretch",
                         key=f"chart_{name}", config={"displayModeBar": False})
    row2 = st.columns(3, gap="small")
    for col, name in zip(row2, ("belt_speed", "throughput")):
        col.plotly_chart(signal_chart(name, window, seconds, profile=profile), width="stretch",
                         key=f"chart_{name}", config={"displayModeBar": False})
    missing = [LABELS[n] for n in SIGNALS if latest.values.get(n) is None]
    row2[2].markdown(legend_html(len(window), settings.window_minutes, fmt_utc(latest.timestamp), missing),
                     unsafe_allow_html=True)


# --------------------------------------------------------------------------- #
# Diagnostic : appel en arrière-plan, affichage, obsolescence
# --------------------------------------------------------------------------- #
def register_outcome(outcome: DiagnosticOutcome, settings: Settings) -> None:
    ss = st.session_state
    ss.last_outcome = outcome
    if outcome.ok:
        ss.last_good = outcome
        d = outcome.diagnostic
        result, detail = d.status, d.diagnosis.likely_cause
        sources = "; ".join(r.source_title for r in d.references)
    else:
        result = outcome.kind
        detail = outcome.message or user_message(outcome, settings.api_timeout_s)
        sources = ""
    ss.history.insert(0, {
        "Heure (UTC)": fmt_utc(outcome.received_at),
        "Résultat": result,
        "Cause ou message": detail,
        "Sources": sources,
        "Durée (ms)": outcome.duration_ms,
        "Origine": "service de C" if settings.api_mode == "real" else "simulé (mock)",
    })
    del ss.history[100:]


def stale_reason(outcome: DiagnosticOutcome) -> str | None:
    """Pourquoi un diagnostic ne doit plus être lu comme actuel (None = à jour)."""
    command_at = st.session_state.last_command_at
    if command_at and command_at > outcome.received_at:
        return "un scénario a été modifié après ce diagnostic. Relance le diagnostic."
    return None


def render_diagnostic(outcome: DiagnosticOutcome, stale_note: str | None) -> None:
    d = outcome.diagnostic
    st.markdown(
        status_card_html(d.diagnosis.likely_cause, d.status, d.diagnosis.confidence,
                         d.diagnosis.explanation, stale_note),
        unsafe_allow_html=True,
    )
    st.markdown(meta_html([
        ("Généré à", f"{fmt_utc(d.generated_at)} ({fmt_age(d.generated_at)})"),
        ("Fenêtre analysée", f"{fmt_utc(d.data_window.start)} → {fmt_utc(d.data_window.end)}"),
        ("Couverture des données", fmt_value(d.data_quality.overall_coverage_pct, "%", 1)),
    ]), unsafe_allow_html=True)
    if d.data_quality.sufficient_for_diagnosis is False:
        st.markdown(alert_html("Qualité des données insuffisante",
                               "Le backend indique que la qualité des données est insuffisante pour un diagnostic fiable.",
                               WARN), unsafe_allow_html=True)
    if d.data_quality.data_is_fresh is False:
        st.markdown(alert_html("Données non récentes",
                               "Les mesures analysées dans InfluxDB ne sont plus fraîches.",
                               WARN), unsafe_allow_html=True)
    for warning in d.data_quality.warnings:
        st.markdown(alert_html("Qualité des données", warning, WARN), unsafe_allow_html=True)

    st.markdown(evidence_html(d), unsafe_allow_html=True)
    left, right = st.columns(2, gap="small")
    left.markdown(actions_html(d.recommended_actions), unsafe_allow_html=True)
    right.markdown(references_html(d.references), unsafe_allow_html=True)


ERROR_TITLES = {
    "invalid_request": "Requête invalide (400)",
    "no_data": "Équipement sans données (404)",
    "unavailable": "Service temporairement indisponible (503)",
    "internal": "Erreur du service de diagnostic (500)",
    "timeout": "Délai dépassé",
    "network": "Service injoignable",
    "bad_response": "Réponse non conforme au contrat",
}


def render_error(outcome: DiagnosticOutcome, settings: Settings) -> None:
    text = user_message(outcome, settings.api_timeout_s)
    technical = [f"HTTP {outcome.http_status}" if outcome.http_status else None,
                 outcome.code, outcome.message, f"request_id : {outcome.request_id}" if outcome.request_id else None]
    detail = " · ".join(x for x in technical if x)
    if outcome.kind == "insufficient_data":
        st.markdown(status_card_html("Données insuffisantes pour diagnostiquer", "UNKNOWN", None, text),
                    unsafe_allow_html=True)
        if detail:
            st.caption(detail)
    else:
        title = ERROR_TITLES.get(outcome.kind, "Échec du diagnostic")
        st.markdown(alert_html(title, text, BAD, detail), unsafe_allow_html=True)
    for warning in outcome.warnings:
        st.markdown(alert_html("Qualité des données", warning, WARN), unsafe_allow_html=True)


def diagnostic_body() -> None:
    ss, settings = st.session_state, get_settings()
    source, client = get_source(), get_client()
    auto, interval = ss.get("auto_diag", False), ss.get("auto_interval", 60)

    # 1. Récupérer une requête terminée.
    pending = ss.pending
    if pending and pending["future"].done():
        try:
            outcome = pending["future"].result()
        except Exception as exc:  # erreur imprévue côté client : jamais de faux succès
            outcome = DiagnosticOutcome(False, "unexpected", message=str(exc)[:200])
        register_outcome(outcome, settings)
        ss.pending = None
        st.rerun()

    # 2. Lancer une requête (clic ou rafraîchissement automatique).
    outcome, good = ss.last_outcome, ss.last_good
    label = "Réessayer le diagnostic" if (outcome is not None and not outcome.ok) else "Lancer le diagnostic"
    clicked = st.button(label, type="primary", disabled=bool(ss.pending), key="btn_diag")
    now = time.time()
    due = auto and not ss.pending and (now - ss.last_call_ts >= interval - 0.5)
    if (clicked or due) and not ss.pending:
        snapshot = source.samples(last_seconds=settings.window_minutes * 60)
        ss.pending = {"future": get_executor().submit(client.diagnose, snapshot), "started_at": now}
        ss.last_call_ts = now
        st.rerun()

    # 3. Afficher.
    if ss.pending:
        st.markdown(waiting_html(now - ss.pending["started_at"], settings.api_timeout_s),
                    unsafe_allow_html=True)

    if outcome is None:
        if not ss.pending:
            st.markdown(empty_diag_html(), unsafe_allow_html=True)
    elif outcome.ok:
        render_diagnostic(outcome, stale_reason(outcome))
    else:
        render_error(outcome, settings)
        st.caption(f"Tentative {fmt_age(outcome.received_at)}.")
        if good:
            st.markdown(section_html("Dernier diagnostic valide", "conservé pour information, plus à jour"),
                        unsafe_allow_html=True)
            render_diagnostic(good, "la dernière requête a échoué, ce résultat n'est plus à jour.")


def diagnostic_section() -> None:
    ss = st.session_state
    st.markdown(section_html("Diagnostic",
                             "analyse des 5 dernières minutes · le scénario n'est jamais transmis"),
                unsafe_allow_html=True)
    c1, c2, _ = st.columns([1.6, 1.3, 3])
    auto = c1.toggle("Diagnostic automatique", key="auto_diag")
    c2.selectbox("Intervalle", [30, 60, 120], index=1, key="auto_interval",
                 format_func=lambda x: f"toutes les {x} s", disabled=not auto,
                 label_visibility="collapsed")
    # Rafraîchissement toutes les secondes seulement s'il y a quelque chose à surveiller.
    run_every = 1 if (ss.pending or auto) else None
    st.fragment(run_every=run_every)(diagnostic_body)()


def journal_section() -> None:
    history = st.session_state.history
    st.markdown(section_html("Journal des diagnostics", f"{len(history)} entrée(s) · traçabilité horodatée"),
                unsafe_allow_html=True)
    if not history:
        st.caption("Le journal se remplit à chaque diagnostic demandé.")
        return
    frame = pd.DataFrame(history)
    styled = frame.style.map(journal_style, subset=["Résultat"])
    st.dataframe(styled, hide_index=True, width="stretch",
                 column_config={
                     "Heure (UTC)": st.column_config.TextColumn(width="small"),
                     "Résultat": st.column_config.TextColumn(width="small"),
                     "Cause ou message": st.column_config.TextColumn(width="large"),
                     "Durée (ms)": st.column_config.NumberColumn(format="%d ms", width="small"),
                     "Origine": st.column_config.TextColumn(width="small"),
                 })
    st.download_button("Exporter en CSV", frame.to_csv(index=False).encode("utf-8"),
                       file_name="journal_diagnostics.csv", mime="text/csv")


# --------------------------------------------------------------------------- #
# Page
# --------------------------------------------------------------------------- #
def main() -> None:
    settings = get_settings()
    init_state()
    st.markdown(GLOBAL_CSS, unsafe_allow_html=True)
    sidebar(settings)

    st.markdown(header_html(settings.asset_id, settings.telemetry_mode, settings.api_mode),
                unsafe_allow_html=True)
    live_panel()
    diagnostic_section()
    journal_section()


main()
