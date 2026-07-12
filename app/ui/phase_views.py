import streamlit as st
from app.persona import Persona
from app.agent.orchestrator_runtime import OrchestratorError, send_message, resume
from app.ui.chat import render_chat_history, chat_input_box, file_uploader_box, approval_button


def _resume_safe(graph, config: dict, resume_value) -> bool:
    """resume() wrapper for the direct (non-approval_button) call sites below.
    Returns False (and shows st.error) instead of raising, so a graph/tool
    failure surfaces as a message rather than a raw traceback or silent no-op."""
    try:
        resume(graph, config, resume_value)
        return True
    except OrchestratorError as e:
        st.error(str(e), icon=":material/error:")
        return False


def _show_last_tool_message(state: dict):
    """Surface the most recent tool message content on stalled screens.

    A stalled auto-chain is often NOT actually stuck — a tool ran, failed for
    a real reason (e.g. terraform init failing because TF_STATE_BUCKET is
    unset), and returned that failure as a plain ToolMessage. The LLM then
    often replies with a vague prose summary ("I cannot proceed...") as the
    actual last message, which buries the concrete error underneath it. Walk
    backwards to the most recent ToolMessage specifically — that's the one
    with the real, actionable error text — and show both."""
    messages = state.get("messages") or []
    if not messages:
        return

    def _get(msg, attr, dict_key):
        return msg.get(dict_key) if isinstance(msg, dict) else getattr(msg, attr, None)

    last = messages[-1]
    last_content = _get(last, "content", "content")
    last_role = _get(last, "type", "role")

    last_tool_content = None
    for msg in reversed(messages):
        role = _get(msg, "type", "role")
        if role == "tool":
            last_tool_content = _get(msg, "content", "content")
            break

    if not last_content and not last_tool_content:
        return

    with st.expander("Last agent message (may explain a stall)", icon=":material/info:"):
        if last_tool_content:
            st.write("**Tool result:**")
            st.code(str(last_tool_content), language="text")
        if last_content and last_role == "ai" and last_content != last_tool_content:
            st.write("**Agent reply:**")
            st.write(last_content)


def _stalled_nudge(state: dict, graph, config: dict, message: str, help_text: str, state_key: str):
    """Shown on phases that are supposed to auto-advance (the agent chains
    straight into the next tool call without a button) but haven't yet — e.g.
    the model replied in chat instead of calling the expected tool call. This
    is a real, recurring failure mode (seen at both the Sandbox->InfraSelect
    and InfraSelect->Deployment transitions) — nothing in the graph forces
    the LLM to chain a second tool call in the same turn.

    Fires the nudge automatically ONCE per stall (tracked via session_state,
    keyed by `state_key`) so the user doesn't have to notice and click
    something themselves. If that single automatic retry doesn't unstick it
    either, falls back to a manual "Try again" button rather than silently
    re-sending forever (which would burn LLM calls on a genuinely stuck turn)."""
    auto_key = f"_auto_nudged_{state_key}"
    already_tried = st.session_state.get(auto_key, False)

    st.caption(help_text)
    if already_tried:
        _show_last_tool_message(state)

    def _nudge():
        with st.spinner("Nudging the agent to continue…"):
            try:
                send_message(graph, config, message)
            except OrchestratorError as e:
                st.error(str(e), icon=":material/error:")
                return
        st.rerun()

    if not already_tried:
        st.session_state[auto_key] = True
        _nudge()
    elif st.button("Try again", key=f"nudge_{state_key}", icon=":material/refresh:"):
        _nudge()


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
            with st.spinner("Processing uploaded document…"):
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
            # Spinner matters here: resume() is synchronous and blocks until
            # the agent finishes — without feedback the page looks frozen and
            # invites another click/message, which would discard this paused
            # interrupt and restart extraction from scratch (see app/main.py).
            with st.spinner("Confirming requirements…"):
                if _resume_safe(graph, config, True):
                    st.rerun()
    with col2:
        if st.button("Keep Chatting / Revise", key="revise_req"):
            with st.spinner("Noted — reopening chat…"):
                if _resume_safe(graph, config, False):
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
        # design_application runs a reasoning-tier LLM call — can take a
        # while. The spinner is the only sign of life until it pauses at
        # the design_confirmation interrupt below.
        with st.spinner("Generating application design… this can take a minute"):
            try:
                send_message(
                    graph, config,
                    "Please proceed to generate the application design based on my confirmed requirements.",
                )
            except OrchestratorError as e:
                st.error(str(e), icon=":material/error:")
                return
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
            # Approving chains straight into build_sandbox (generates app
            # code + docker-compose) before pausing again — not instant.
            with st.spinner("Generating sandbox environment…"):
                if _resume_safe(graph, config, True):
                    st.rerun()
    with col2:
        if st.button("Request Changes", key="revise_design"):
            with st.spinner("Noted — you can start design again…"):
                if _resume_safe(graph, config, False):
                    st.rerun()


# ── Phase 3: Sandbox ─────────────────────────────────────────────────────────

def render_sandbox_phase(state: dict, graph, config: dict):
    st.subheader("Phase 3 — Sandbox testing")
    artifacts = state.get("sandbox_artifacts")

    if not artifacts:
        st.info("Generating sandbox environment…", icon=":material/build:")
        _stalled_nudge(
            state, graph, config,
            "Please generate the sandbox (app code + docker-compose) now.",
            "Taking longer than expected? The agent may be waiting on a nudge.",
            state_key="sandbox_gen",
        )
        return

    design = state.get("app_design")
    if design is not None:
        st.write(design.architecture_summary)

    st.badge("Local only — LocalStack, no AWS account needed", icon=":material/computer:", color="blue")

    with st.container(border=True):
        st.write("**1. Run it locally**")
        st.code("docker compose up --build", language="bash")
        st.write("**2. Try it**")
        st.code("curl http://localhost:8000/health", language="bash")

    with st.expander("docker-compose.yml", icon=":material/description:"):
        st.code(artifacts.docker_compose, language="yaml")

    if artifacts.env_example:
        with st.expander(".env.example", icon=":material/key:"):
            st.code(artifacts.env_example, language="bash")

    persona = state.get("persona", "vibecoder")
    if persona == Persona.VIBECODER:
        if st.button("Test it", key="test_sandbox", icon=":material/play_arrow:"):
            import requests
            try:
                r = requests.get("http://localhost:8000/health", timeout=3)
                if r.status_code == 200:
                    st.success("App is running locally!")
                else:
                    st.warning(f"App responded with status {r.status_code}")
            except Exception:
                st.error("App not reachable — make sure docker compose up is running.")

    st.caption("Once you're happy with the app, click **Ready to deploy** to pick a real infra option (Phase 4) and provision + deploy to AWS (Phase 5).")

    # build_sandbox (app/skills/sandbox.py) commits app_code/sandbox_artifacts
    # directly with no gate. confirm_sandbox_ready is the *separate* tool that
    # actually gates advancing — but nothing forces the LLM to call it right
    # after build_sandbox in the same turn (unlike a Command(resume=...),
    # which only does anything if a tool is already paused at interrupt()).
    # If confirm_sandbox_ready hasn't been called yet, its interrupt isn't
    # pending, and clicking a resume()-based button is a silent no-op — the
    # exact "click does nothing, no error" stall this branch exists to avoid.
    # Detect which case we're in and use the right primitive for each.
    pending = state.get("_pending_interrupt")
    if pending and pending.get("type") == "sandbox_ready_confirmation":
        approval_button(
            "Ready to deploy", graph, config, resume_value=True, key="sandbox_done",
            spinner_text="Deriving infrastructure options…",
        )
    else:
        if st.button("Ready to deploy", key="sandbox_done_start", type="primary"):
            with st.spinner("Confirming sandbox is ready…"):
                try:
                    send_message(graph, config, "I'm ready to deploy — please confirm the sandbox is ready and move to infrastructure selection.")
                except OrchestratorError as e:
                    st.error(str(e), icon=":material/error:")
                    st.stop()
            st.rerun()


# ── Phase 4: Infrastructure Selection ────────────────────────────────────────

def render_infra_select_phase(state: dict, graph, config: dict):
    st.subheader("Phase 4 — Select Infrastructure")

    # derive_infra_options (app/skills/design.py) calls interrupt() with the
    # generated options — same pattern as requirements/design confirmation.
    pending = state.get("_pending_interrupt")
    if pending and pending.get("type") == "infra_options_confirmation":
        render_infra_options_confirmation(pending, state, graph, config)
        return

    st.info("Deriving infrastructure options…", icon=":material/dns:")
    _stalled_nudge(
        state, graph, config,
        "Please derive the infrastructure options now.",
        "Taking longer than expected? The agent may be waiting on a nudge.",
        state_key="infra_select",
    )


def render_infra_options_confirmation(pending: dict, state: dict, graph, config: dict):
    from app.db.schemas import InfraConfig

    options = [InfraConfig(**o) for o in pending["options"]]
    persona = state.get("persona", "vibecoder")
    labels = {
        "cost_optimized":    ("Cheapest",   "🟢"),
        "latency_optimized": ("Fastest",    "⚡"),
        "balanced":          ("Best Value", "⭐"),
    }

    budget_used = pending.get("budget_used_usd")
    if pending.get("budget_source") == "fallback":
        st.caption(f"No budget found in your requirements — pricing below uses a ${budget_used:.0f}/mo default.")
    elif budget_used is not None:
        st.caption(f"Pricing below is anchored to your stated ${budget_used:.0f}/mo budget — \"Best value\" ≈ that amount.")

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
                # Selecting chains straight into provision_infrastructure:
                # generate_hcl + terraform init/validate/plan — can take
                # well over a minute, so this spinner really matters.
                with st.spinner("Provisioning infrastructure… generating Terraform and running plan (this can take a minute or two)"):
                    if _resume_safe(graph, config, cfg.label):
                        st.rerun()


# ── Phase 5: Provision & Deploy ──────────────────────────────────────────────

def render_deployment_phase(state: dict, graph, config: dict):
    st.subheader("Phase 4–5 — Provision & deploy")
    persona = state.get("persona", "vibecoder")
    app_code = state.get("app_code") or {}
    infra_resources = state.get("infra_resources")
    app_endpoint = state.get("app_endpoint")
    pending = state.get("_pending_interrupt")

    if app_endpoint:
        st.success(f"Application live: [{app_endpoint}]({app_endpoint})", icon=":material/check_circle:")
        _render_infra_resources(infra_resources)
        return

    # provision_infrastructure (app/skills/provisioning.py) generates the HCL,
    # runs plan, then pauses here with the rendered files + plan output —
    # apply only ever runs after this button resumes with True.
    if pending and pending.get("type") == "terraform_plan_confirmation":
        render_terraform_plan_confirmation(pending, state, graph, config)
        return

    # deploy_application (app/skills/deployment.py) pauses here once infra is
    # provisioned — apply already ran, this only gates shipping the app code.
    if pending and pending.get("type") == "deploy_confirmation":
        st.success("Infrastructure provisioned in AWS.", icon=":material/check_circle:")
        _render_infra_resources(infra_resources)

        st.write("**Review generated app code before deployment:**")
        st.markdown(f"{len(app_code)} file(s) generated:")
        for path in sorted(app_code.keys()):
            st.markdown(f"- `{path}`")
        if persona == Persona.SA:
            with st.expander("View full file contents"):
                for path, content in sorted(app_code.items()):
                    with st.expander(path):
                        lang = "python" if path.endswith(".py") else "yaml" if path.endswith((".yml", ".yaml")) else "text"
                        st.code(content, language=lang)

        approval_button(
            "Deploy application", graph, config, resume_value=True, key="deploy_app",
            spinner_text="Uploading app code and running health checks… this can take a minute",
        )
        return

    # These three states are transient — each corresponds to a chained tool
    # call the agent runs automatically before pausing at the next interrupt
    # above. Labeling them tells the user something real is happening in AWS
    # instead of leaving them staring at a generic spinner.
    if not app_code:
        st.info("Generating application code…", icon=":material/code:")
        _stalled_nudge(
            state, graph, config, "Please generate the sandbox app code now.",
            "Taking longer than expected? The agent may be waiting on a nudge.",
            state_key="deploy_appcode",
        )
    elif not infra_resources:
        st.info("Provisioning infrastructure…", icon=":material/dns:")
        _stalled_nudge(
            state, graph, config, "Please provision the selected infrastructure now.",
            "Taking longer than expected? The agent may be waiting on a nudge.",
            state_key="deploy_provision",
        )
    else:
        # app_code + infra_resources are both set but there's no app_endpoint
        # and no pending interrupt — this isn't necessarily "in progress": it's
        # also what a *failed* deploy attempt looks like (e.g. the health check
        # timed out) once the interrupt has already been consumed. Surface the
        # last tool result up front so a real failure doesn't look identical to
        # "still working" and silently loop the user back to the Deploy button.
        st.info("Deploying application…", icon=":material/rocket_launch:")
        _show_last_tool_message(state)
        _stalled_nudge(
            state, graph, config, "Please deploy the application now.",
            "Taking longer than expected? The agent may be waiting on a nudge.",
            state_key="deploy_ship",
        )


def _render_infra_resources(infra_resources: dict | None):
    """Surface the actual terraform outputs (ARNs, table/function names, URLs)
    so the user can see concretely what was created in AWS, instead of just a
    "provisioned" message with no evidence behind it."""
    if not infra_resources:
        return
    with st.expander("What was created in AWS (terraform outputs)", icon=":material/inventory:", expanded=False):
        for key, value in infra_resources.items():
            st.write(f"**{key}**")
            st.code(str(value), language="text")


def render_terraform_plan_confirmation(pending: dict, state: dict, graph, config: dict):
    persona = state.get("persona", "vibecoder")
    files = pending.get("files", {})
    plan_output = pending.get("plan_output", "")

    st.markdown("**Review the Terraform plan before provisioning AWS infrastructure:**")

    if persona == Persona.SA:
        for filename, content in files.items():
            with st.expander(filename):
                st.code(content, language="hcl")
        with st.expander("terraform plan output", expanded=True):
            st.code(plan_output, language="text")
    elif persona == Persona.PM:
        st.info(f"{len(files)} Terraform file(s) generated. Review the plan output below before approving spend.")
        with st.expander("terraform plan output"):
            st.code(plan_output, language="text")
    else:
        st.success(f"{len(files)} infrastructure file(s) ready — this will create real AWS resources.")
        with st.expander("What's about to change (terraform plan)"):
            st.code(plan_output, language="text")

    col1, col2 = st.columns(2)
    with col1:
        if st.button("Approve & Apply", key="approve_terraform", type="primary"):
            # terraform apply against real AWS resources — this is the
            # slowest step in the whole pipeline, easily 1-5+ minutes. The
            # call to resume() is one blocking round-trip (no incremental
            # progress is available from the tool), so st.status here just
            # names the AWS-side stage the user is waiting on instead of a
            # bare spinner with no indication real infrastructure is involved.
            with st.status("Provisioning AWS infrastructure…", expanded=True) as status:
                st.write("Running `terraform apply` — creating the IAM role, compute resource (Lambda or EC2), DynamoDB table, S3 bucket, and Secrets Manager entry defined in the plan above.")
                ok = _resume_safe(graph, config, True)
                if ok:
                    status.update(label="Infrastructure provisioned", state="complete")
                else:
                    status.update(label="Provisioning failed", state="error")
            if ok:
                st.rerun()
    with col2:
        if st.button("Reject", key="reject_terraform"):
            with st.spinner("Rejecting plan — no AWS resources will be created…"):
                if _resume_safe(graph, config, False):
                    st.rerun()


# ── Phase 6: Monitoring ──────────────────────────────────────────────────────

def render_monitoring_phase(state: dict, graph, config: dict):
    from app.ui.monitoring_panel import render_monitoring_panel
    render_monitoring_panel(state, graph, config)
