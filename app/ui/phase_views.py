import streamlit as st
from langgraph.types import Command
from app.persona import Persona
from app.ui.chat import render_chat_history, chat_input_box, file_uploader_box, approval_button


# ── Phase 1: Requirements ────────────────────────────────────────────────────

def render_requirements_phase(state: dict, graph, config: dict):
    st.subheader("Phase 1 — Requirements Gathering")
    render_chat_history(state.get("messages", []))

    # Doc upload — Person 2 wires ingest_requirements_doc
    file_bytes, filename = file_uploader_box(graph, config)
    if file_bytes:
        graph.invoke(
            {"messages": [{"role": "user", "content": f"[uploaded: {filename}]"}],
             "_upload": {"bytes": file_bytes, "name": filename}},
            config,
        )
        st.success(f"Indexed: {filename}")

    chat_input_box(graph, config, placeholder="Describe your project...")

    req = state.get("app_requirements")
    if req:
        persona = state.get("persona", "vibecoder")
        st.divider()
        if persona == Persona.SA:
            st.code(req.model_dump_json(indent=2), language="json")
        elif persona == Persona.PM:
            r = req
            st.info(
                f"Building a **{r.app_type.replace('_', ' ')}** for "
                f"{r.load_profile.dau:,} daily users, "
                f"budget ${r.monthly_budget_usd:.0f}/mo, "
                f"region {r.aws_region}."
            )
        else:
            st.success(f"Got it! You're building: {req.description}")

        approval_button("Confirm Requirements", graph, config, resume_value=True, key="confirm_req")


# ── Phase 2: Application Design ─────────────────────────────────────────────

def render_design_phase(state: dict, graph, config: dict):
    st.subheader("Phase 2 — Application Design")
    design = state.get("app_design")

    if not design:
        st.info("Generating application design…")
        return

    persona = state.get("persona", "vibecoder")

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
        approval_button("Approve Design", graph, config, resume_value=True, key="approve_design")
    with col2:
        if st.button("Request Changes", key="revise_design"):
            graph.invoke(Command(resume="revise"), config)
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
                graph.invoke(Command(resume=cfg.label), config)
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
