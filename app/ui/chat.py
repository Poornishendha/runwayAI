import streamlit as st

from app.agent.orchestrator_runtime import OrchestratorError, send_message, resume


def render_chat_history(messages: list):
    """Render every message in the conversation as a Streamlit chat bubble.

    `messages` can contain two different shapes:
      - plain dicts, e.g. {"role": "user", "content": "..."} — what we pass
        INTO graph.invoke()
      - LangChain message objects (HumanMessage, AIMessage, SystemMessage) —
        what LangGraph's `add_messages` reducer actually stores in state,
        and what comes back OUT of graph.get_state()/graph.invoke()

    LangChain message objects are Pydantic models, not dicts, so calling
    .get("role") on one raises AttributeError (that's the bug this fixes).
    We branch on type instead of assuming one shape everywhere.
    """
    for msg in messages:
        if isinstance(msg, dict):
            role = msg.get("role", "assistant")
            content = msg.get("content", "")
        else:
            # LangChain message objects expose the role via `.type`:
            # "human" for user messages, "ai" for assistant replies.
            role = getattr(msg, "type", "assistant")
            content = getattr(msg, "content", "")

        if role in ("human", "user"):
            with st.chat_message("user"):
                st.markdown(content)
        elif role in ("ai", "assistant"):
            with st.chat_message("assistant"):
                st.markdown(content)


MAX_CHAT_INPUT_CHARS = 4000


def chat_input_box(graph, config: dict, placeholder: str = "Describe your project..."):
    """Render st.chat_input and invoke the graph on submit.

    max_chars caps what Streamlit will even submit; the empty-after-strip
    check catches whitespace-only input that would otherwise burn a model
    call for nothing.
    """
    if prompt := st.chat_input(placeholder, max_chars=MAX_CHAT_INPUT_CHARS):
        if not prompt.strip():
            return None
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.chat_message("assistant"):
            with st.spinner("Thinking..."):
                try:
                    result = send_message(graph, config, prompt)
                except OrchestratorError as e:
                    st.error(str(e), icon=":material/error:")
                    return None
        st.rerun()
        return result
    return None


def file_uploader_box(graph, config: dict):
    """Render doc uploader. Returns uploaded file bytes + name, or (None, None)."""
    uploaded = st.file_uploader(
        "Upload requirements doc (PDF, MD, or TXT)",
        type=["pdf", "md", "txt"],
        key="req_uploader",
    )
    if uploaded:
        return uploaded.read(), uploaded.name
    return None, None


def approval_button(
    label: str, graph, config: dict, resume_value=True, key: str = "approve",
    spinner_text: str = "Working…",
):
    """resume() is synchronous and can block for a while (e.g. terraform apply,
    a Lambda deploy + health check retries) — the spinner is the only signal
    the user gets that something is happening, so they don't re-click or type
    into chat instead (which would discard the paused interrupt and restart
    the tool from scratch — see app/main.py's pending-interrupt handling).

    `disabled` is driven by a session_state flag set the instant the button
    is clicked (before resume() runs) so a rerun triggered mid-flight (or a
    slow browser re-render) shows a disabled button rather than one that
    looks clickable again while work is still in progress."""
    busy_key = f"_busy_{key}"
    is_busy = st.session_state.get(busy_key, False)

    if st.button(label, key=key, type="primary", disabled=is_busy):
        st.session_state[busy_key] = True
        with st.spinner(spinner_text):
            try:
                resume(graph, config, resume_value)
            except OrchestratorError as e:
                st.session_state[busy_key] = False
                st.error(str(e), icon=":material/error:")
                return
        st.session_state[busy_key] = False
        st.rerun()
