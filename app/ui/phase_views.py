import streamlit as st
from app.persona import Persona
from app.agent.orchestrator_runtime import send_message, resume
from app.ui.chat import render_chat_history, chat_input_box, file_uploader_box, approval_button


# ── Phase 1: Requirements ────────────────────────────────────────────────────

def render_requirements_phase(state: dict, graph, config: dict):
    st.subheader("Phase 1 — Requirements Gathering")
    render_chat_history(state.get("messages", []))

    # extract_app_requirements (app/skills/requirements.py) calls interrupt()
    # once the agent decides it has enough info — main.py detects that
    # paused state and hands us the interrupt's payload here. While it's
    # pending, show the confirmation UI instead of the normal chat box.
    pending = state.get("_pending_interrupt")
    if pending and pending.get("type") == "requirements_confirmation":
        render_requirements_confirmation(pending, state, graph, config)
    else:
        # Chat is the primary, default path for every persona — rendered
        # first and always visible, since talking through the idea is how
        # everyone (not just users with a formal doc) is expected to start.
        chat_input_box(graph, config, placeholder="Describe your project...")

    # Doc upload is a secondary, optional path (an SA or PM persona might
    # have an actual PRD; a Vibecoder usually won't) — tucked into a
    # collapsed expander below the chat so it reads as optional, not as a
    # required first step. Extract text + index it into the
    # user_requirements Qdrant collection directly here (plain application
    # logic, not something the agent decides to do), then feed the
    # extracted text into the conversation so the agent can use it right
    # away without waiting on a retrieval round-trip.
    with st.expander("Have a requirements doc? Upload it (optional)"):
        file_bytes, filename = file_uploader_box(graph, config)
        if file_bytes:
            from app.skills.requirements import extract_text_from_upload, index_requirements_doc

            session_id = config["configurable"]["thread_id"]
            text = extract_text_from_upload(file_bytes, filename)
            n_chunks = index_requirements_doc(text, session_id=session_id, filename=filename)

            # Truncate what goes into the chat message itself (context
            # budget) — the FULL text is what got chunked and indexed above.
            preview = text[:6000]
            send_message(graph, config, f"[Uploaded {filename}]\n\n{preview}")
            st.success(f"Indexed {n_chunks} chunk(s) from {filename}")
            st.rerun()


def render_requirements_confirmation(pending: dict, state: dict, graph, config: dict):
    """Show the draft AppRequirements the agent extracted and let the user
    confirm (advance to Design) or ask for changes (keep chatting).

    pending["requirements"] is a plain dict — interrupt() payloads must be
    JSON-serializable, so the tool sent AppRequirements.model_dump() rather
    than the Pydantic object itself. We rebuild it here just for display.
    """
    from app.db.schemas import AppRequirements

    req = AppRequirements(**pending["requirements"])
    persona = state.get("persona", "vibecoder")

    st.divider()
    st.markdown("**Here's what I've gathered — please confirm:**")

    if persona == Persona.SA:
        st.code(req.model_dump_json(indent=2), language="json")
    elif persona == Persona.PM:
        st.info(
            f"Building a **{req.app_type.replace('_', ' ')}** for "
            f"{req.load_profile.dau:,} daily users, "
            f"budget ${req.monthly_budget_usd:.0f}/mo, region {req.aws_region}."
        )
    else:
        st.success(f"Got it! You're building: {req.description}")

    col1, col2 = st.columns(2)
    with col1:
        if st.button("Confirm Requirements", key="confirm_req", type="primary"):
            # resume(..., True) becomes extract_app_requirements' `decision`
            # variable — True commits app_requirements and advances the phase.
            resume(graph, config, True)
            st.rerun()
    with col2:
        if st.button("Keep Chatting / Revise", key="revise_req"):
            # Any non-True value keeps the phase at REQUIREMENTS so the
            # conversation (and re-extraction) can continue.
            resume(graph, config, False)
            st.rerun()


# ── Phase 2: Application Design ─────────────────────────────────────────────

def render_design_phase(state: dict, graph, config: dict):
    st.subheader("Phase 2 — Application Design")

    # design_application (app/skills/design.py) calls interrupt() once it's
    # built a draft — same pattern as the requirements confirmation.
    pending = state.get("_pending_interrupt")
    if pending and pending.get("type") == "design_confirmation":
        render_design_confirmation(pending, state, graph, config)
        return

    if state.get("app_design"):
        # Already approved (normally you won't linger here — approval
        # advances the phase to SANDBOX — but this is a harmless fallback).
        st.success("Design approved.")
        return

    # Explicit gate: confirming requirements does NOT automatically start
    # design generation. The user asked for a deliberate, separate approval
    # before any more agent work happens — so we wait for a real click here
    # instead of auto-chaining or silently nudging the agent.
    st.info("Requirements confirmed! Ready to generate your application design?")
    if st.button("Start Application Design", key="start_design", type="primary"):
        send_message(
            graph, config,
            "Please proceed to generate the application design based on my confirmed requirements.",
        )
        st.rerun()


def render_design_confirmation(pending: dict, state: dict, graph, config: dict):
    """Show the draft AppDesign and let the user approve (advance to
    Sandbox) or request changes (regenerate on the next Start click).

    pending["design"] is a plain dict for the same reason as requirements'
    interrupt payload — interrupt() values must be JSON-serializable, so
    the tool sent AppDesign.model_dump() rather than the Pydantic object.
    """
    from app.db.schemas import AppDesign

    design = AppDesign(**pending["design"])
    persona = state.get("persona", "vibecoder")

    st.divider()
    st.markdown("**Here's the proposed application design — please review:**")

    if persona == Persona.SA:
        st.markdown(design.architecture_summary)
        with st.expander("Infrastructure Derivation Table"):
            for decision, resource in design.infrastructure_derivation_table.items():
                st.write(f"**{decision}** → {resource}")
        with st.expander("API Spec"):
            for ep in design.api_spec:
                st.write(f"`{ep.method} {ep.path}` — {ep.description}")
        with st.expander("Data Models"):
            for name, schema in design.data_models.items():
                st.write(f"**{name}**: {schema}")
    elif persona == Persona.PM:
        st.markdown(design.architecture_summary)
        st.caption("Infrastructure is derived from your app's needs — no over-provisioning.")
    else:
        st.success("Here's what we'll build!")
        st.markdown(design.architecture_summary)

    col1, col2 = st.columns(2)
    with col1:
        if st.button("Approve Design", key="approve_design", type="primary"):
            resume(graph, config, True)
            st.rerun()
    with col2:
        if st.button("Request Changes", key="revise_design"):
            resume(graph, config, False)
            st.rerun()


# ── Phase 3: Sandbox ─────────────────────────────────────────────────────────

def render_sandbox_phase(state: dict, graph, config: dict):
    st.subheader("Phase 3 — Sandbox Testing")
    artifacts = state.get("sandbox_artifacts")

    if not artifacts:
        st.info("Generating sandbox environment…")
        return

    st.markdown(artifacts.sandbox_readme)

    with st.expander("docker-compose.yml"):
        st.code(artifacts.docker_compose, language="yaml")

    persona = state.get("persona", "vibecoder")
    if persona == Persona.VIBECODER:
        if st.button("Test It", key="test_sandbox"):
            import requests
            try:
                r = requests.get("http://localhost:8000/health", timeout=3)
                if r.status_code == 200:
                    st.success("App is running locally!")
                else:
                    st.warning(f"App responded with status {r.status_code}")
            except Exception:
                st.error("App not reachable — make sure docker compose up is running.")

    approval_button("Ready to Deploy", graph, config, resume_value=True, key="sandbox_done")


# ── Phase 4: Infrastructure Selection ────────────────────────────────────────

def render_infra_select_phase(state: dict, graph, config: dict):
    st.subheader("Phase 4 — Select Infrastructure")
    options = state.get("infra_options") or []

    if not options:
        st.info("Deriving infrastructure options…")
        return

    persona = state.get("persona", "vibecoder")
    labels = {
        "cost_optimized":    ("Cheapest",   "🟢"),
        "latency_optimized": ("Fastest",    "⚡"),
        "balanced":          ("Best Value", "⭐"),
    }

    for cfg in options:
        friendly, icon = labels.get(cfg.label, (cfg.label, ""))
        with st.container(border=True):
            st.write(f"{icon} **{friendly}** — ${cfg.total_monthly_usd:.0f}/mo")
            if persona == Persona.SA:
                st.caption(f"p95 {cfg.p95_latency_ms}ms · max {cfg.scalability_ceiling_rps} RPS")
                for r in cfg.resources:
                    st.write(f"  • {r.type}: {r.spec} — ${r.monthly_cost_usd:.0f}/mo ({r.rationale})")
            elif persona == Persona.PM:
                st.caption(cfg.trade_off_summary)
            else:
                st.caption(cfg.trade_off_summary)

            if st.button("Select", key=f"select_{cfg.label}"):
                resume(graph, config, cfg.label)
                st.rerun()


# ── Phase 5: Deployment ──────────────────────────────────────────────────────

def render_deployment_phase(state: dict, graph, config: dict):
    st.subheader("Phase 4–5 — Provision & Deploy")
    persona = state.get("persona", "vibecoder")
    app_code = state.get("app_code") or {}
    infra_resources = state.get("infra_resources")
    app_endpoint = state.get("app_endpoint")

    if app_endpoint:
        st.success(f"Application Live: [{app_endpoint}]({app_endpoint})")
        return

    if app_code and not infra_resources:
        # Waiting for infra — show app code review gate
        st.markdown("**Review generated app code before deployment:**")
        if persona == Persona.SA:
            for path, content in app_code.items():
                with st.expander(path):
                    lang = "python" if path.endswith(".py") else "yaml" if path.endswith((".yml", ".yaml")) else "text"
                    st.code(content, language=lang)
        elif persona == Persona.PM:
            st.info(f"Your app is ready — {len(app_code)} files generated. Click Deploy to ship it.")
        else:
            st.success("Your app is ready to deploy!")

        approval_button("Deploy Application", graph, config, resume_value=True, key="deploy_app")

    elif not app_code:
        st.info("Generating application code…")


# ── Phase 6: Monitoring ──────────────────────────────────────────────────────

def render_monitoring_phase(state: dict, graph, config: dict):
    from app.ui.monitoring_panel import render_monitoring_panel
    render_monitoring_panel(state, graph, config)
