import uuid
from pathlib import Path
import streamlit as st
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")

from app.state import Phase
from app.persona import Persona, PERSONA_LABELS, PERSONA_DESCRIPTIONS, persona_from_str
from app.agent.factory import build_orchestrator
from app.agent.checkpointer import get_checkpointer, get_thread_config
from app.ui.phase_views import (
    render_requirements_phase,
    render_design_phase,
    render_sandbox_phase,
    render_infra_select_phase,
    render_deployment_phase,
    render_monitoring_phase,
)

st.set_page_config(
    page_title="RunwayAI",
    page_icon="🛫",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Session init ──────────────────────────────────────────────────────────────

# st.session_state is wiped on a browser refresh (it only lives in server
# memory for that connection), so a session_id generated fresh here every
# time would orphan an in-progress/deployed session and bounce the user back
# to persona selection. Round-trip session_id (and persona) through the URL
# query string instead, which survives a refresh — restoring the same
# LangGraph thread instead of starting a new empty one.
if "session_id" not in st.session_state:
    qp_session_id = st.query_params.get("session_id")
    st.session_state.session_id = qp_session_id or str(uuid.uuid4())
    st.query_params["session_id"] = st.session_state.session_id

# Create any missing Qdrant collections once per browser session (not on
# every Streamlit rerun, which would otherwise hit Qdrant on every click).
# Safe to skip if Qdrant isn't reachable yet — RAG-dependent skills just
# won't have anything to retrieve until this succeeds.
if "collections_ready" not in st.session_state:
    from app.context.client import ensure_collections
    try:
        ensure_collections()
        st.session_state.collections_ready = True
    except Exception as e:
        st.session_state.collections_ready = False
        st.warning(f"Could not verify Qdrant collections (check QDRANT_URL/QDRANT_API_KEY in .env): {e}")

if "graph" not in st.session_state:
    cp = get_checkpointer()
    st.session_state.graph = build_orchestrator(checkpointer=cp)

if "persona" not in st.session_state:
    st.session_state.persona = st.query_params.get("persona")

graph = st.session_state.graph
session_id = st.session_state.session_id
config = get_thread_config(session_id)

# ── Persona selector (first load) ─────────────────────────────────────────────

if not st.session_state.persona:
    st.title("🛫 RunwayAI")
    st.subheader("From idea to live AWS application — who are you?")
    cols = st.columns(3)
    for col, persona in zip(cols, Persona):
        with col:
            with st.container(border=True):
                st.markdown(f"### {PERSONA_LABELS[persona]}")
                st.caption(PERSONA_DESCRIPTIONS[persona])
                if st.button("Select", key=f"persona_{persona.value}", use_container_width=True):
                    st.session_state.persona = persona.value
                    st.query_params["persona"] = persona.value
                    st.rerun()
    st.stop()

persona = st.session_state.persona

# ── Sidebar ───────────────────────────────────────────────────────────────────

with st.sidebar:
    st.title("🛫 RunwayAI")
    st.caption(f"Session: `{session_id[:8]}…`")
    st.caption(f"Persona: **{PERSONA_LABELS[persona_from_str(persona)]}**")
    st.divider()

    # Manually-entered user_id, used to scope long-term memory (semantic /
    # episodic / procedural) across sessions once that's built — there's no
    # auth system yet, so this is a deliberate stand-in rather than
    # inferring identity from anything automatic.
    st.subheader("User")
    user_id = st.text_input(
        "User ID",
        value=st.session_state.get("user_id", ""),
        placeholder="e.g. your name or email",
        help="Used to recall your preferences and past sessions once long-term memory is built. Leave blank to skip.",
    )
    st.session_state.user_id = user_id
    st.divider()

    st.subheader("Trust Mode")
    trust_mode = st.toggle("Enable Trust Mode", value=False)
    trust_threshold = st.number_input(
        "Auto-approve below ($)", value=10.0, min_value=0.0, step=1.0,
        disabled=not trust_mode,
    )
    st.caption("Actions below this cost threshold apply automatically.")
    st.divider()

    if st.button("Start Over", type="secondary"):
        for key in list(st.session_state.keys()):
            del st.session_state[key]
        st.query_params.clear()
        st.rerun()

# ── Get current agent state ───────────────────────────────────────────────────

try:
    snapshot = graph.get_state(config)
    state = dict(snapshot.values) if snapshot else {}

    # Check whether the graph is currently paused at an interrupt() call
    # (e.g. extract_app_requirements waiting for confirmation). LangGraph
    # exposes pending interrupts on snapshot.tasks[i].interrupts — each
    # entry's .value is exactly what was passed to interrupt(...) in the
    # tool. We stash it under "_pending_interrupt" so phase renderers can
    # show the right confirmation UI instead of the normal chat box.
    pending_interrupt = None
    if snapshot:
        for task in snapshot.tasks:
            if task.interrupts:
                pending_interrupt = task.interrupts[0].value
                break
    state["_pending_interrupt"] = pending_interrupt
except Exception as e:
    # Surface this instead of silently falling back to "no pending interrupt" —
    # that fallback masks real bugs by making a paused graph look un-paused,
    # which sends the next chat message through graph.invoke() (a fresh run)
    # instead of resume()'s Command(resume=...), discarding the interrupt and
    # re-running the paused tool from scratch (visible as an infinite loop of
    # the same confirmation question).
    st.error(f"Could not read agent state: {e}")
    state = {"_pending_interrupt": None}

# Ensure trust mode + user identity are reflected in state
state["trust_mode"] = trust_mode
state["trust_threshold_usd"] = trust_threshold
state["persona"] = persona
state["user_id"] = user_id

# ── Phase router ──────────────────────────────────────────────────────────────

PHASE_LABELS = {
    Phase.REQUIREMENTS: "1 · Requirements",
    Phase.DESIGN:       "2 · Design",
    Phase.SANDBOX:      "3 · Sandbox",
    Phase.INFRA_SELECT: "4 · Infra Select",
    Phase.DEPLOYMENT:   "5 · Deploy",
    Phase.MONITORING:   "6 · Monitoring",
}

current_phase = state.get("phase", Phase.REQUIREMENTS)

# Progress indicator
phases = list(PHASE_LABELS.keys())
current_idx = phases.index(current_phase) if current_phase in phases else 0
st.progress((current_idx) / max(len(phases) - 1, 1), text=PHASE_LABELS.get(current_phase, ""))

st.divider()

# Auto-refresh during monitoring
if current_phase == Phase.MONITORING:
    from streamlit_autorefresh import st_autorefresh
    st_autorefresh(interval=30_000, key="monitoring_refresh")

# Route to the correct phase view
PHASE_RENDERERS = {
    Phase.REQUIREMENTS: render_requirements_phase,
    Phase.DESIGN:       render_design_phase,
    Phase.SANDBOX:      render_sandbox_phase,
    Phase.INFRA_SELECT: render_infra_select_phase,
    Phase.DEPLOYMENT:   render_deployment_phase,
    Phase.MONITORING:   render_monitoring_phase,
}

renderer = PHASE_RENDERERS.get(current_phase, render_requirements_phase)
try:
    renderer(state, graph, config)
except Exception as e:
    # Without this, a failure anywhere in a phase renderer (e.g. the LLM's
    # generated data not matching a Pydantic schema like InfraConfig) crashes
    # the whole script run with no visible feedback — the page just looks
    # like the click did nothing, and the button re-enables on next rerun
    # with no clue anything went wrong. Surface it instead.
    st.error(f"Something went wrong rendering this phase: {e}", icon=":material/error:")
    with st.expander("Details"):
        st.exception(e)
