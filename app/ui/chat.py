import streamlit as st
from langgraph.types import Command


def render_chat_history(messages: list):
    for msg in messages:
        role = msg.get("role") or getattr(msg, "type", "assistant")
        content = msg.get("content") or getattr(msg, "content", "")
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
                result = graph.invoke(
                    {"messages": [{"role": "user", "content": prompt}]},
                    config,
                )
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
        graph.invoke(Command(resume=resume_value), config)
        st.rerun()
