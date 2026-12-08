"""
Baladiya-Trust command center (Streamlit).

    streamlit run dashboard/streamlit_command_center.py

Talks to the Django API over HTTP with a JWT (it never touches the database), so it shows
exactly what each role is allowed to see. Demo accounts: see `seed_demo`.
"""
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # make `dashboard` importable
load_dotenv(ROOT / ".env")

import pandas as pd  # noqa: E402
import plotly.express as px  # noqa: E402
import streamlit as st  # noqa: E402

from dashboard.api import APIError, BaladiyaAPI  # noqa: E402
from dashboard.theme import (  # noqa: E402
    SEVERITY_COLOR,
    SEVERITY_LABEL,
    OUTCOME_COLOR,
    ROLE_LABEL,
    banner,
    hero,
    inject,
    kpi,
    section,
    style_fig,
    trace,
)

API_URL = os.getenv("BALADIYA_API_URL", "http://localhost:8000")
CONTRACT_ADDRESS = os.getenv("CONTRACT_ADDRESS", "")
COORDS = {  # same municipalities as the simulator
    "Kasserine": (35.1676, 8.8365), "Sidi_Bouzid": (35.0382, 9.4849), "Gafsa": (34.4250, 8.7842),
    "Kairouan": (35.6781, 10.0963), "Tozeur": (33.9197, 8.1335), "Tunis": (36.8065, 10.1815),
}
KIND_LABEL = {
    "SYBIL_VOTES": "Votes sybil",
    "PROGRESS_LAG": "Retard de chantier",
    "DUPLICATE_PHOTO": "Photo réutilisée",
}

st.set_page_config(page_title="Baladiya-Trust — Centre de contrôle", page_icon="🏛️", layout="wide")
inject()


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


def money(value) -> str:
    try:
        return f"{float(value):,.0f} TND".replace(",", " ")
    except (TypeError, ValueError):
        return "—"


# ---------------------------------------------------------------- session
claims = api().claims()
role = claims.get("role", "")
is_auditor = role in ("MUNICIPAL_AUDITOR", "NATIONAL_ADMIN")
role_label = ROLE_LABEL.get(role, role or "Invité")

with st.sidebar:
    st.markdown(
        '<div class="bt-brand"><div class="bt-brand-mark">🏛️</div>'
        '<div><div class="bt-brand-name">Baladiya-Trust</div>'
        '<div class="bt-brand-sub">Centre de contrôle</div></div></div>',
        unsafe_allow_html=True,
    )
    if claims:
        st.markdown(
            f'<div class="bt-side-card"><div class="bt-side-user">{api().username}</div>'
            f'<div class="bt-side-role">{role_label}</div>'
            f'<div class="bt-side-row"><span>Municipalité</span><b>{claims.get("municipality", "—")}</b></div>'
            f'<div class="bt-side-row"><span>Session</span><b>JWT actif</b></div></div>',
            unsafe_allow_html=True,
        )
        if st.button("Rafraîchir les données", use_container_width=True):
            st.cache_data.clear()
            st.rerun()
        if st.button("Se déconnecter", use_container_width=True, type="secondary"):
            st.session_state.pop("api")
            st.rerun()
    else:
        st.caption("Connectez-vous pour accéder au pilotage des budgets participatifs.")
    st.markdown(
        f'<div class="bt-api"><span class="bt-dot{' off' if not claims else ''}"></span>'
        f'API · {API_URL}</div>',
        unsafe_allow_html=True,
    )

# ---------------------------------------------------------------- login
if not claims:
    hero(
        "Le budget municipal, en toute transparence",
        "Suivez les propositions citoyennes, les chantiers publics et les preuves on-chain "
        "de la municipalité. Une plateforme de confiance pour le budget participatif.",
        chips=[("Plateforme", "Baladiya-Trust"), ("Track", "4 · Budget participatif"), ("API", API_URL)],
    )
    left, middle, right = st.columns([1, 1.15, 1])
    with middle:
        with st.form("login"):
            st.markdown("#### Connexion")
            st.caption("Utilisez un compte de démonstration créé par `seed_demo`.")
            username = st.text_input("Utilisateur", value="demo_auditor")
            password = st.text_input("Mot de passe", type="password", placeholder="••••••••")
            submitted = st.form_submit_button("Se connecter", use_container_width=True)
        if submitted:
            try:
                api().login(username, password)
                st.rerun()
            except APIError as exc:
                st.error(exc.detail)
            except Exception as exc:
                st.error(f"API injoignable : {exc}")
        st.markdown(
            '<div class="bt-demo"><span><code>demo_auditor</code> · audit</span>'
            '<span><code>demo_admin</code> · national</span>'
            '<span><code>demo_citizen</code> · citoyen</span></div>',
            unsafe_allow_html=True,
        )
    st.stop()

# ---------------------------------------------------------------- header
hero(
    "Centre de contrôle Baladiya-Trust",
    "Pilotage des budgets participatifs, audit des chantiers et vérification des règlements "
    "on-chain. Toutes les données affichées respectent les permissions de votre rôle.",
    chips=[
        ("Rôle", role_label, "live"),
        ("Municipalité", claims.get("municipality", "—")),
        ("Utilisateur", api().username),
    ],
    eyebrow="Tableau de bord · Municipalité",
)

tabs = st.tabs(["🏙️ Vue d'ensemble", "📈 Analyse", "🤖 Agent IA", "✅ Approbations", "⛓️ Blockchain", "📡 Temps réel"])


@st.cache_data(ttl=10, show_spinner=False)
def load(_api, path, token):  # token is part of the cache key so roles never share cached data
    return _api.list_all(path)


def table(path):
    return load(api(), path, api().token)


# ---------------------------------------------------------------- overview
with tabs[0]:
    municipalities = safe(lambda: table("/api/v1/municipalities/"), [])
    proposals = safe(lambda: table("/api/v1/proposals/"), [])
    anomalies = safe(lambda: table("/api/v1/anomalies/"), [], quiet=True) if is_auditor else []
    muni_name = {m["id"]: m["name"] for m in municipalities}
    prop_name = {p["id"]: p["project_code"] for p in proposals}
    prop_muni = {p["id"]: muni_name.get(p["municipality"], "?") for p in proposals}
    stats = {}
    for a in anomalies:
        row = stats.setdefault(prop_muni.get(a["proposal"], "?"), {"n": 0, "worst": "LOW"})
        row["n"] += 1
        if a["severity"] == "CRITICAL" or (a["severity"] == "MEDIUM" and row["worst"] == "LOW"):
            row["worst"] = a["severity"]

    total_budget = sum(float(m.get("total_budget_tnd") or 0) for m in municipalities)
    critical = sum(a["severity"] == "CRITICAL" for a in anomalies)
    cards = st.columns(4)
    with cards[0]:
        kpi("Propositions", len(proposals), "dossiers citoyens", "📋", "cyan")
    with cards[1]:
        kpi("Anomalies", len(anomalies) if is_auditor else "—", "signaux détectés", "🚨", "amber")
    with cards[2]:
        kpi("Critiques", critical if is_auditor else "—", "à traiter en priorité", "⛔", "rose")
    with cards[3]:
        kpi("Budget municipal", money(total_budget), f"{len(municipalities)} municipalités", "💰", "green")

    section("Carte des signaux", "Nombre d'anomalies par municipalité · couleur = gravité max · cliquez pour le détail")
    try:
        import folium
        from folium.plugins import Fullscreen
        from streamlit_folium import st_folium

        # Esri "World Dark Gray" is keyless (unlike CARTO basemaps, which now
        # require an API key) and matches the dark command-centre theme.
        ESRI_BASE = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}"
        ESRI_REF = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}"

        fmap = folium.Map(location=[34.9, 9.5], zoom_start=6, tiles=None, control_scale=True)
        folium.TileLayer(
            tiles=ESRI_BASE,
            attr="Tiles © Esri — Esri, DeLorme, NAVTEQ",
            name="Esri Dark Gray",
            max_zoom=16,
        ).add_to(fmap)
        folium.TileLayer(  # street names + place labels on top
            tiles=ESRI_REF,
            attr="Tiles © Esri",
            name="Labels",
            max_zoom=16,
            overlay=True,
            control=True,
            show=True,
        ).add_to(fmap)

        muni_rows = {m["name"]: m for m in municipalities}
        kind_by_muni = {name: {} for name in COORDS}
        sev_by_muni = {name: {"CRITICAL": 0, "MEDIUM": 0, "LOW": 0} for name in COORDS}
        for a in anomalies:
            mname = prop_muni.get(a.get("proposal"), "?")
            if mname not in kind_by_muni:
                continue
            kind = KIND_LABEL.get(a.get("kind", "?"), a.get("kind", "?"))
            kind_by_muni[mname][kind] = kind_by_muni[mname].get(kind, 0) + 1
            sev = a.get("severity") or "LOW"
            sev_by_muni[mname][sev] = sev_by_muni[mname].get(sev, 0) + 1

        props_by_muni = {name: 0 for name in COORDS}
        for p in proposals:
            mname = muni_name.get(p.get("municipality"), "?")
            if mname in props_by_muni:
                props_by_muni[mname] += 1

        all_points = [[lat, lon] for lat, lon in COORDS.values()]
        fmap.fit_bounds(all_points, padding=(30, 30))

        for name, (lat, lon) in COORDS.items():
            info = stats.get(name, {"n": 0, "worst": "LOW"})
            n = info["n"]
            worst = info["worst"]
            accent = SEVERITY_COLOR.get(worst, SEVERITY_COLOR["LOW"])
            mrow = muni_rows.get(name, {})
            budget = float(mrow.get("total_budget_tnd") or 0)
            governorate = mrow.get("governorate") or "—"
            size = 30 + min(n, 30)

            sev_items = "".join(
                "<li style='margin:3px 0'>"
                f"<span style='display:inline-block;width:8px;height:8px;border-radius:50%;background:{SEVERITY_COLOR[s]};margin-right:6px'></span>"
                f"{SEVERITY_LABEL[s]} <b>{sev_by_muni[name].get(s, 0)}</b></li>"
                for s in ("CRITICAL", "MEDIUM", "LOW")
            )
            kind_items = "".join(
                f"<li style='margin:3px 0'>{k} <b>{v}</b></li>"
                for k, v in sorted(kind_by_muni[name].items(), key=lambda kv: -kv[1])
            ) or "<li style='opacity:.55'>Aucune anomalie</li>"

            badge = folium.DivIcon(
                html=(
                    f"<div style='width:{size}px;height:{size}px;border-radius:50%;"
                    f"background:{accent};color:#070b14;border:2px solid rgba(255,255,255,.75);"
                    f"box-shadow:0 0 14px {accent};display:flex;align-items:center;justify-content:center;"
                    f"font-weight:800;font-size:12px;font-family:system-ui,sans-serif;line-height:1'>{n}</div>"
                ),
                icon_size=(size, size),
                icon_anchor=(size // 2, size // 2),
            )

            cell = (
                "background:#eef2f7;border-radius:6px;padding:6px 8px;min-width:90px"
            )
            popup_html = f"""
            <div style="min-width:240px;max-width:290px;color:#0a0e17;font-family:system-ui,sans-serif">
                <div style="background:{accent};color:#070b14;padding:8px 10px;border-radius:8px 8px 0 0;
                            margin:-8px -8px 8px -8px;font-weight:800;font-size:14px">{name}</div>
                <div style="font-size:12px;margin-bottom:8px;opacity:.7">{governorate}</div>
                <div style="display:flex;gap:6px;margin-bottom:8px;flex-wrap:wrap">
                    <div style="{cell}"><b style="font-size:15px">{n}</b><br><span style="font-size:10px">Anomalies</span></div>
                    <div style="{cell}"><b style="font-size:15px">{props_by_muni[name]}</b><br><span style="font-size:10px">Projets</span></div>
                    <div style="{cell};flex-basis:100%"><b style="font-size:15px">{money(budget)}</b><br><span style="font-size:10px">Budget municipal</span></div>
                </div>
                <ul style="list-style:none;padding:0;margin:0;font-size:12px">{sev_items}</ul>
                <hr style="border:none;border-top:1px solid #d7dde8;margin:8px 0">
                <div style="font-size:10px;text-transform:uppercase;letter-spacing:.06em;opacity:.55;margin-bottom:4px">Types d'anomalies</div>
                <ul style="list-style:none;padding:0;margin:0;font-size:12px">{kind_items}</ul>
            </div>"""

            folium.Marker(
                [lat, lon],
                tooltip=f"{name} — {n} anomalie(s) · {props_by_muni[name]} projet(s)",
                popup=folium.Popup(popup_html, max_width=300),
                icon=badge,
            ).add_to(fmap)

        legend_dots = "".join(
            f"<div style='margin:3px 0'><span style='display:inline-block;width:10px;height:10px;"
            f"border-radius:50%;background:{SEVERITY_COLOR[s]};margin-right:7px'></span>{SEVERITY_LABEL[s]}</div>"
            for s in ("CRITICAL", "MEDIUM", "LOW")
        )
        fmap.get_root().html.add_child(folium.Element(
            "<div style='position:fixed;top:12px;right:12px;z-index:9999;background:rgba(11,15,23,.9);"
            "color:#e6edf3;border:1px solid rgba(255,255,255,.14);border-radius:10px;padding:10px 12px;"
            "font:12px system-ui,sans-serif;box-shadow:0 4px 18px rgba(0,0,0,.45);backdrop-filter:blur(4px)'>"
            "<div style='font-weight:800;margin-bottom:6px;color:#22d3ee'>Gravité max</div>"
            + legend_dots
            + "<div style='margin-top:6px;opacity:.65'>Taille du badge = nombre d'anomalies</div></div>"
        ))
        Fullscreen(position="topleft").add_to(fmap)
        folium.LayerControl(collapsed=True).add_to(fmap)

        st_folium(fmap, height=500, use_container_width=True, returned_objects=[])
    except ImportError:
        st.warning("streamlit-folium n'est pas installé.")

    if anomalies:
        section("Dernières anomalies", "Triées de la plus récente à la plus ancienne")
        adf = pd.DataFrame(anomalies).copy()
        adf["Chantier"] = adf["proposal"].map(prop_name)
        adf["Type"] = adf["kind"].map(KIND_LABEL).fillna(adf["kind"])
        adf["Gravité"] = adf["severity"].map(
            lambda s: f"● {SEVERITY_LABEL.get(s, s)}"
        )
        adf["Détectée le"] = pd.to_datetime(adf["detected_at"], errors="coerce").dt.strftime("%d/%m %H:%M")
        adf = adf.sort_values("detected_at", ascending=False).head(8)
        st.dataframe(
            adf[["Détectée le", "Chantier", "Type", "Gravité", "isolation_forest_score"]].rename(
                columns={"isolation_forest_score": "Score"}
            ),
            hide_index=True,
            use_container_width=True,
        )

# ---------------------------------------------------------------- analysis
with tabs[1]:
    if proposals:
        df = pd.DataFrame(proposals)
        df["raised_tnd"] = pd.to_numeric(df["raised_tnd"], errors="coerce").fillna(0.0)
        df["votes_count"] = pd.to_numeric(df["votes_count"], errors="coerce").fillna(0).astype(int)
        left, right = st.columns(2)
        top = df.sort_values("raised_tnd", ascending=False).head(10)
        bar = px.bar(
            top, x="project_code", y="raised_tnd",
            labels={"project_code": "Chantier", "raised_tnd": "Fonds collectés (TND)"},
            color="raised_tnd", color_continuous_scale=["#164E63", "#22D3EE"],
        )
        bar.update_coloraxes(showscale=False)
        bar.update_traces(marker_line_width=0, hovertemplate="%{x}<br>%{y:,.0f} TND<extra></extra>")
        left.plotly_chart(
            style_fig(bar, height=380, title="Top 10 — fonds collectés"),
            use_container_width=True, config={"displayModeBar": False},
        )
        if anomalies:
            adf = pd.DataFrame(anomalies).copy()
            adf["Type"] = adf["kind"].map(KIND_LABEL).fillna(adf["kind"])
            hist = px.histogram(
                adf, x="Type", color="severity", barmode="group",
                color_discrete_map=SEVERITY_COLOR,
                labels={"severity": "Gravité", "count": "Nombre"},
            )
            hist.update_traces(marker_line_width=0)
            right.plotly_chart(
                style_fig(hist, height=380, title="Anomalies par type et gravité"),
                use_container_width=True, config={"displayModeBar": False},
            )
        else:
            right.info("Aucune anomalie visible pour ce rôle.")

        section("Suivi d'un chantier", "Avancement déclaré vs paiements réellement libérés")
        code = st.selectbox("Chantier", df["project_code"].tolist())
        pid = int(df.loc[df["project_code"] == code, "id"].iloc[0])
        miles = safe(lambda: api().list_all("/api/v1/milestones/", {"proposal": pid}), [])
        if miles:
            mdf = pd.DataFrame(miles).sort_values("timestamp")
            mdf["retard (pts)"] = mdf["paid_pct"] - mdf["progress_pct"]
            mdf = mdf.rename(columns={"progress_pct": "Avancement (%)", "paid_pct": "Payé (%)"})
            line = px.line(
                mdf, x="timestamp", y=["Avancement (%)", "Payé (%)", "retard (pts)"],
                labels={"timestamp": "Date", "value": "Valeur", "variable": "Série"},
                color_discrete_map={
                    "Avancement (%)": "#22D3EE",
                    "Payé (%)": "#F59E0B",
                    "retard (pts)": "#F43F5E",
                },
            )
            line.update_traces(line=dict(width=2.4))
            line.add_hline(y=20, line_dash="dot", line_color="#F43F5E",
                           annotation_text="Seuil de retard 20 pts",
                           annotation_font_color="#FDA4AF", annotation_font_size=11)
            st.plotly_chart(
                style_fig(line, height=420, title=f"{code} — avancement et paiements"),
                use_container_width=True, config={"displayModeBar": False},
            )
        else:
            st.caption("Aucun rapport de jalon pour ce chantier.")
    else:
        st.info("Aucune proposition chargée.")

# ---------------------------------------------------------------- agent console
with tabs[2]:
    section("Console de l'agent LangGraph", "Darja, arabizi, arabe ou français → intention → politique → preuve")
    if role not in ("NATIONAL_ADMIN", "AGENT_SERVICE"):
        st.info(
            "Le déclenchement de l'agent est réservé à NATIONAL_ADMIN / AGENT_SERVICE. "
            "Connectez-vous avec `demo_admin` pour tester le cycle complet."
        )
    else:
        form_col, result_col = st.columns([1, 1.15])
        with form_col:
            with st.form("agent"):
                municipality = st.selectbox("Municipalité", list(COORDS))
                code = st.text_input("Code projet", value="SIM-0002", placeholder="SIM-0002")
                audio = st.audio_input(
                    "Message vocal (optionnel)",
                    help="Enregistre une note vocale en darja : Groq Whisper la transcrit, "
                    "puis l'agent l'analyse. Si un vocal est présent, il remplace le texte.",
                )
                text = st.text_area(
                    "Message citoyen",
                    "khlass tranche SIM-0002 3andi el progress",
                    help="Darja, arabizi, arabe ou français. Groq comprend la langue, la politique reste déterministe.",
                )
                launched = st.form_submit_button("Lancer l'agent", use_container_width=True)
            if launched:
                if audio is not None:
                    result = safe(
                        lambda: api().run_agent_audio(
                            municipality,
                            code,
                            audio.getvalue(),
                            audio.name or "voice.wav",
                            audio.type or "audio/wav",
                        )
                    )
                else:
                    result = safe(lambda: api().run_agent(municipality, code, text))
                if result:
                    st.session_state.last_run = result
        with result_col:
            run = st.session_state.get("last_run")
            if not run:
                st.markdown(
                    '<div class="bt-side-card"><div class="bt-side-role">En attente</div>'
                    "Lancez une demande pour voir l'intention extraite, les outils MCP appelés, "
                    "le passage de politique et la preuve ZK.</div>",
                    unsafe_allow_html=True,
                )
            else:
                outcome = run.get("outcome", "?")
                banner("Résultat", outcome, OUTCOME_COLOR.get(outcome, "blue"))
                if run.get("darja_input"):
                    st.caption("Message analysé (texte ou transcription Groq Whisper)")
                    st.info(run["darja_input"])
                st.write(run.get("final_explanation", ""))
                if run.get("hold_reasons"):
                    st.write("**Raisons du blocage :**", ", ".join(run["hold_reasons"]))
                steps = run.get("skills_trace", [])
                if steps:
                    st.caption("Chemin du graphe")
                    trace(steps)
                st.progress(
                    min(max(float(run.get("confidence", 0)), 0.0), 1.0),
                    text=f"Confiance des contrôles : {run.get('confidence', 0):.0%}",
                )
                st.caption(f"Thread : {run.get('thread_id', '—')}")
                with st.expander("Trace JSON complète"):
                    st.json(run)

# ---------------------------------------------------------------- approvals + trace
with tabs[3]:
    if not is_auditor:
        st.info("Réservé aux auditeurs municipaux et à l'administrateur national.")
    else:
        pending = safe(lambda: api().list_all("/api/v1/agent-executions/", {"outcome": "AWAITING_APPROVAL"}), [])
        section(f"Approbations en attente ({len(pending)})", "Le human gate bloque tout paiement non validé")
        if not pending:
            st.success("Aucune tranche en attente : tous les dossiers sont traités.")
        for ex in pending:
            with st.container(border=True):
                head, conf = st.columns([3, 1])
                head.markdown(f"**{ex['proposal_code']}** · thread `{ex['thread_id']}`")
                conf.metric("Confiance", f"{ex.get('confidence_score', 0):.0%}")
                st.write(ex["final_recommendation"])
                ok_col, no_col = st.columns(2)
                if ok_col.button("✅ Approuver et libérer", key=f"ok-{ex['id']}", use_container_width=True):
                    res = safe(lambda: api().approve(ex["thread_id"]))
                    if res:
                        st.success(f"{res['outcome']} — tx {res.get('tx_hash')}")
                        st.cache_data.clear()
                if no_col.button("⛔ Refuser", key=f"no-{ex['id']}", use_container_width=True, type="secondary"):
                    res = safe(lambda: api().reject(ex["thread_id"]))
                    if res:
                        st.warning(res["outcome"])
                        st.cache_data.clear()

        section("Inspecteur de trace", "Comment l'IA a raisonné, outil par outil")
        history = safe(lambda: api().list_all("/api/v1/agent-executions/"), [])
        if history:
            pick = st.selectbox(
                "Exécution",
                history,
                format_func=lambda e: f"{e['created_at'][:19]} · {e['proposal_code']} · {e['outcome']}",
            )
            trace(pick.get("skills_executed") or [])
            st.json({
                k: pick[k] for k in (
                    "thread_id", "outcome", "parsed_intent_json", "mcp_tools_invoked",
                    "skills_executed", "confidence_score", "final_recommendation",
                )
            })
        else:
            st.caption("Aucune exécution enregistrée.")

# ---------------------------------------------------------------- blockchain
with tabs[4]:
    receipts = safe(lambda: table("/api/v1/zk-receipts/"), [])
    cards = st.columns(3)
    with cards[0]:
        kpi("Reçus on-chain", len(receipts), "règlements ancrés", "⛓️", "cyan")
    with cards[1]:
        kpi("Réseau", "Anvil 31337", "EVM locale", "🕸️", "violet")
    with cards[2]:
        kpi("Contrat", f"{CONTRACT_ADDRESS[:8]}…" if CONTRACT_ADDRESS else "—", CONTRACT_ADDRESS or "non configuré", "📜", "green")

    if not receipts:
        banner("Blockchain", "Aucun reçu on-chain pour l'instant — normal tant qu'aucune tranche n'est validée.", "amber")
    else:
        section("Règlements vérifiés", "Chaque commitment relie la décision Django à la transaction EVM")
        st.dataframe(
            pd.DataFrame(receipts)[["tx_hash", "block_number", "network_name", "zk_commitment_hash"]].rename(
                columns={
                    "tx_hash": "Transaction",
                    "block_number": "Bloc",
                    "network_name": "Réseau",
                    "zk_commitment_hash": "Commitment ZK",
                }
            ),
            hide_index=True,
            use_container_width=True,
        )
        pick = st.selectbox("Reçu à vérifier", receipts, format_func=lambda r: r["tx_hash"][:18] + "…")
        if st.button("Vérifier directement sur la chaîne", use_container_width=False):
            try:
                from contracts.web3_zk_client import LedgerClient

                check = LedgerClient().verify_receipt(pick["tx_hash"], pick["zk_commitment_hash"])
                (st.success if check.get("commitment_matches") and check.get("tx_succeeded") else st.error)(
                    "Le commitment on-chain correspond à la base de données" if check.get("commitment_matches")
                    else "Aucune correspondance on-chain"
                )
                st.json(check)
            except Exception as exc:
                st.error(f"Vérification impossible : {exc}")

# ---------------------------------------------------------------- live
with tabs[5]:
    section("Flux temps réel", "SSE `GET /api/v1/stream/` · WebSocket `ws://…/ws/live/`")
    st.write(
        "Les votes, jalons et anomalies sont poussés en direct. Lancez une écoute puis déclenchez "
        "un événement (vote, paquet gRPC) pour le voir apparaître."
    )
    seconds = st.slider("Durée d'écoute (s)", 5, 60, 20)
    if st.button("Écouter le flux") and is_auditor:
        box, events = st.empty(), []
        try:
            for event in api().stream_events(seconds):
                events.insert(0, event)
                box.dataframe(pd.DataFrame(events), use_container_width=True, hide_index=True)
            if not events:
                box.info("Aucun événement pendant la fenêtre d'écoute.")
        except Exception as exc:
            st.error(f"Flux indisponible : {exc}")
    elif not is_auditor:
        st.info("Flux réservé aux auditeurs / administrateurs.")

st.markdown(
    '<div style="text-align:center;color:#8FA3BF;font-size:.75rem;margin-top:26px">'
    "Baladiya-Trust · DS2 2026–2027 · ISG Tunis · Django 6 + LangGraph + FastMCP + Web3/ZK</div>",
    unsafe_allow_html=True,
)
