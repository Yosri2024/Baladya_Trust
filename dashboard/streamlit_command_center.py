"""
Baladiya-Trust command center (Streamlit).

    streamlit run dashboard/streamlit_command_center.py

Talks to the Django API over HTTP with a JWT (it never touches the database), so it shows
exactly what each role is allowed to see. Demo accounts: see `seed_demo`.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # make `dashboard` importable

import pandas as pd  # noqa: E402
import plotly.express as px  # noqa: E402
import streamlit as st  # noqa: E402

from dashboard.api import APIError, BaladiyaAPI  # noqa: E402

API_URL = os.getenv("BALADIYA_API_URL", "http://localhost:8000")
COORDS = {  # same municipalities as the simulator
    "Kasserine": (35.1676, 8.8365), "Sidi_Bouzid": (35.0382, 9.4849), "Gafsa": (34.4250, 8.7842),
    "Kairouan": (35.6781, 10.0963), "Tozeur": (33.9197, 8.1335), "Tunis": (36.8065, 10.1815),
}
SEVERITY_COLOR = {"CRITICAL": "red", "MEDIUM": "orange", "LOW": "green"}

st.set_page_config(page_title="Baladiya-Trust", page_icon="🏛️", layout="wide")


def api() -> BaladiyaAPI:
    if "api" not in st.session_state:
        st.session_state.api = BaladiyaAPI(API_URL)
    return st.session_state.api


def safe(call, default=None, quiet=False):
    """Run an API call; show a friendly message instead of a traceback."""
    try:
        return call()
    except APIError as exc:
        if not quiet:
            st.warning(f"{exc.status}: {exc.detail} — ce rôle n'a peut-être pas accès à cette vue.")
    except Exception as exc:  # network down, etc.
        st.error(f"API injoignable ({API_URL}) : {exc}")
    return default


# ---------------------------------------------------------------- sidebar / login
with st.sidebar:
    st.title("🏛️ Baladiya-Trust")
    claims = api().claims()
    if claims:
        st.success(f"Connecté : {api().username} ({claims.get('role', '?')})")
        if st.button("Se déconnecter"):
            st.session_state.pop("api")
            st.rerun()
    else:
        with st.form("login"):
            username = st.text_input("Utilisateur", value="demo_auditor")
            password = st.text_input("Mot de passe", type="password")
            if st.form_submit_button("Connexion"):
                try:
                    api().login(username, password)
                    st.rerun()
                except APIError as exc:
                    st.error(exc.detail)
                except Exception as exc:
                    st.error(f"API injoignable : {exc}")
        st.caption("Comptes de démonstration : demo_auditor, demo_admin, demo_citizen (voir `seed_demo`).")
if not claims:
    st.info("Connecte-toi pour afficher le centre de contrôle.")
    st.stop()

role = claims.get("role", "")
is_auditor = role in ("MUNICIPAL_AUDITOR", "NATIONAL_ADMIN")

tabs = st.tabs(["🗺️ Carte", "📈 Analyse", "🤖 Agent", "✅ Approbations", "⛓️ Blockchain", "📡 Direct"])


@st.cache_data(ttl=10, show_spinner=False)
def load(_api, path, token):  # token is part of the cache key so roles never share cached data
    return _api.list_all(path)


def table(path):
    return load(api(), path, api().token)


# ---------------------------------------------------------------- map
with tabs[0]:
    municipalities = safe(lambda: table("/api/v1/municipalities/"), [])
    proposals = safe(lambda: table("/api/v1/proposals/"), [])
    anomalies = safe(lambda: table("/api/v1/anomalies/"), [], quiet=True) if is_auditor else []
    muni_name = {m["id"]: m["name"] for m in municipalities}
    prop_muni = {p["id"]: muni_name.get(p["municipality"], "?") for p in proposals}
    stats = {}
    for a in anomalies:
        row = stats.setdefault(prop_muni.get(a["proposal"], "?"), {"n": 0, "worst": "LOW"})
        row["n"] += 1
        if a["severity"] == "CRITICAL" or (a["severity"] == "MEDIUM" and row["worst"] == "LOW"):
            row["worst"] = a["severity"]
    try:
        import folium
        from streamlit_folium import st_folium

        fmap = folium.Map(location=[34.9, 9.5], zoom_start=6)
        for name, (lat, lon) in COORDS.items():
            info = stats.get(name, {"n": 0, "worst": "LOW"})
            folium.CircleMarker(
                [lat, lon], radius=8 + min(info["n"], 40) / 2, color=SEVERITY_COLOR[info["worst"]],
                fill=True, popup=f"{name}: {info['n']} anomalies",
            ).add_to(fmap)
        st_folium(fmap, height=430, use_container_width=True, returned_objects=[])
    except ImportError:
        st.warning("streamlit-folium n'est pas installé.")
    cols = st.columns(3)
    cols[0].metric("Propositions", len(proposals))
    cols[1].metric("Anomalies", len(anomalies) if is_auditor else "—")
    cols[2].metric("Critiques", sum(a["severity"] == "CRITICAL" for a in anomalies) if is_auditor else "—")

# ---------------------------------------------------------------- analysis
with tabs[1]:
    if proposals:
        df = pd.DataFrame(proposals)
        left, right = st.columns(2)
        top = df.sort_values("raised_tnd", ascending=False).head(10)
        left.plotly_chart(px.bar(top, x="project_code", y="raised_tnd", title="Fonds collectés (TND)"),
                          use_container_width=True)
        if anomalies:
            right.plotly_chart(
                px.histogram(pd.DataFrame(anomalies), x="kind", color="severity", color_discrete_map=SEVERITY_COLOR,
                             title="Anomalies par type"), use_container_width=True)
        code = st.selectbox("Chantier", df["project_code"].tolist())
        pid = int(df.loc[df["project_code"] == code, "id"].iloc[0])
        miles = safe(lambda: api().list_all("/api/v1/milestones/", {"proposal": pid}), [])
        if miles:
            mdf = pd.DataFrame(miles).sort_values("timestamp")
            mdf["retard (points)"] = mdf["paid_pct"] - mdf["progress_pct"]
            st.plotly_chart(px.line(mdf, x="timestamp", y=["progress_pct", "paid_pct", "retard (points)"],
                                    title=f"{code} : avancement vs paiement (seuil de retard : 20 points)"),
                            use_container_width=True)
        else:
            st.caption("Aucun rapport de jalon pour ce chantier.")

# ---------------------------------------------------------------- agent console
with tabs[2]:
    st.subheader("Console de l'agent LangGraph")
    if role not in ("NATIONAL_ADMIN", "AGENT_SERVICE"):
        st.info("Le déclenchement de l'agent est réservé à NATIONAL_ADMIN / AGENT_SERVICE (connecte-toi avec demo_admin).")
    with st.form("agent"):
        municipality = st.selectbox("Municipalité", list(COORDS))
        code = st.text_input("Code projet", placeholder="SIM-0001")
        text = st.text_area("Message (Darja, arabizi, arabe ou français)", "khlass tranche SIM-0001 3andi el progress")
        if st.form_submit_button("Lancer l'agent"):
            result = safe(lambda: api().run_agent(municipality, code, text))
            if result:
                st.session_state.last_run = result
    run = st.session_state.get("last_run")
    if run:
        outcome = run.get("outcome", "?")
        (st.success if outcome in ("RELEASED", "AWAITING_APPROVAL") else st.error)(f"Résultat : {outcome}")
        st.write(run.get("final_explanation", ""))
        if run.get("hold_reasons"):
            st.write("Raisons :", ", ".join(run["hold_reasons"]))
        st.write("Chemin du graphe :", " → ".join(run.get("skills_trace", [])))
        st.caption(f"Confiance (contrôles de politique réussis) : {run.get('confidence', 0):.0%} · thread {run.get('thread_id')}")

# ---------------------------------------------------------------- approvals + trace
with tabs[3]:
    if not is_auditor:
        st.info("Réservé aux auditeurs municipaux et à l'administrateur national.")
    else:
        pending = safe(lambda: api().list_all("/api/v1/agent-executions/", {"outcome": "AWAITING_APPROVAL"}), [])
        st.subheader(f"Tranches en attente d'approbation ({len(pending)})")
        for ex in pending:
            with st.expander(f"{ex['proposal_code']} — thread {ex['thread_id']}"):
                st.write(ex["final_recommendation"])
                ok_col, no_col = st.columns(2)
                if ok_col.button("✅ Approuver et libérer", key=f"ok-{ex['id']}"):
                    res = safe(lambda: api().approve(ex["thread_id"]))
                    if res:
                        st.success(f"{res['outcome']} — tx {res.get('tx_hash')}")
                        st.cache_data.clear()
                if no_col.button("⛔ Refuser", key=f"no-{ex['id']}"):
                    res = safe(lambda: api().reject(ex["thread_id"]))
                    if res:
                        st.warning(res["outcome"])
                        st.cache_data.clear()
        st.divider()
        st.subheader("Inspecteur de trace")
        history = safe(lambda: api().list_all("/api/v1/agent-executions/"), [])
        if history:
            pick = st.selectbox("Exécution", history, format_func=lambda e: f"{e['created_at'][:19]} {e['proposal_code']} {e['outcome']}")
            st.json({k: pick[k] for k in ("thread_id", "outcome", "parsed_intent_json", "mcp_tools_invoked",
                                          "skills_executed", "confidence_score", "final_recommendation")})

# ---------------------------------------------------------------- blockchain
with tabs[4]:
    receipts = safe(lambda: table("/api/v1/zk-receipts/"), [])
    if not receipts:
        st.caption("Aucun reçu on-chain pour l'instant.")
    else:
        st.dataframe(pd.DataFrame(receipts)[["tx_hash", "block_number", "network_name", "zk_commitment_hash"]],
                     use_container_width=True)
        pick = st.selectbox("Reçu à vérifier", receipts, format_func=lambda r: r["tx_hash"][:18] + "…")
        if st.button("Vérifier directement sur la chaîne"):
            try:
                from contracts.web3_zk_client import LedgerClient

                check = LedgerClient().verify_receipt(pick["tx_hash"], pick["zk_commitment_hash"])
                (st.success if check.get("commitment_matches") and check.get("tx_succeeded") else st.error)(
                    "Le commitment on-chain correspond à la base de données" if check.get("commitment_matches")
                    else "Aucune correspondance on-chain")
                st.json(check)
            except Exception as exc:
                st.error(f"Vérification impossible : {exc}")

# ---------------------------------------------------------------- live
with tabs[5]:
    st.write("Flux temps réel (SSE, `GET /api/v1/stream/`). Les clients navigateur peuvent aussi utiliser `ws://…/ws/live/`.")
    seconds = st.slider("Durée d'écoute (s)", 5, 60, 20)
    if st.button("Écouter le flux") and is_auditor:
        box, events = st.empty(), []
        try:
            for event in api().stream_events(seconds):
                events.insert(0, event)
                box.dataframe(pd.DataFrame(events), use_container_width=True)
            if not events:
                box.info("Aucun événement pendant la fenêtre d'écoute.")
        except Exception as exc:
            st.error(f"Flux indisponible : {exc}")
    elif not is_auditor:
        st.info("Flux réservé aux auditeurs / administrateurs.")
