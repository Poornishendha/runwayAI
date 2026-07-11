import streamlit as st

from app.agent.orchestrator_runtime import send_message, resume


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


def chat_input_box(graph, config: dict, placeholder: str = "Describe your project..."):
    """Render st.chat_input and invoke the graph on submit."""
    if prompt := st.chat_input(placeholder):
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.chat_message("assistant"):
            with st.spinner("Thinking..."):
                result = send_message(graph, config, prompt)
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


def approval_button(label: str, graph, config: dict, resume_value=True, key: str = "approve"):
    if st.button(label, key=key, type="primary"):
        resume(graph, config, resume_value)
        st.rerun()
