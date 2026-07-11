"""Short-term memory: keeps the LLM's per-turn context bounded without
losing anything from the persisted conversation.

Exposes compact_history(), wired into app/agent/factory.py's
build_orchestrator() as create_react_agent's `pre_model_hook`. LangGraph
calls this right before every LLM call in the ReAct loop.

Important distinction (this is *why* pre_model_hook and not just trimming
state["messages"] directly): returning "llm_input_messages" changes only
what the LLM sees on this turn — it does NOT touch the persisted
state["messages"], which app/ui/chat.py's render_chat_history() reads and
which future long-term-memory extraction will read. The full transcript
stays intact forever; only the LLM's immediate context gets compacted.
"""
from langchain_core.messages import SystemMessage

from app.config import config
from app.observability.logger import get_logger

logger = get_logger(__name__)


def _summarize_messages(messages: list, previous_summary: str | None) -> str:
    """Condense a batch of messages into a short summary via the main LLM,
    folding in any previous summary so nothing gets lost across repeated
    compactions as the conversation keeps growing.
    """
    from app.llm.factory import get_llm

    transcript = "\n".join(
        f"{getattr(m, 'type', 'unknown')}: {getattr(m, 'content', '')}"
        for m in messages
        if getattr(m, "content", None)
    )

    prompt = (
        "Summarize the key facts and decisions from this conversation in "
        "3-5 sentences. Focus on concrete details (app type, tech choices, "
        "budget, stated preferences) that would matter if referenced later "
        "in the conversation.\n\n"
    )
    if previous_summary:
        prompt += f"Previous summary (fold this in, don't drop it):\n{previous_summary}\n\n"
    prompt += f"New messages to summarize:\n{transcript}"

    return get_llm().invoke(prompt).content


def compact_history(state: dict) -> dict:
    """pre_model_hook: send a compacted view to the LLM once the
    conversation grows past config.yaml's memory.summarize_threshold,
    while state["messages"] itself stays completely untouched.

    Below the threshold: pass every message through unchanged, no LLM call.
    Above it: replace all but the last `keep_last_messages` with a running
    summary (reused across turns — only the newly-added older messages get
    folded in each time, not the whole history from scratch).
    """
    cfg = config.get("memory", {})
    threshold = cfg.get("summarize_threshold", 20)
    keep_last = cfg.get("keep_last_messages", 6)

    messages = state["messages"]
    if len(messages) <= threshold:
        return {"llm_input_messages": messages}

    older = messages[:-keep_last]
    recent = messages[-keep_last:]

    previous_summary = state.get("conversation_summary")
    already_summarized = state.get("summarized_up_to", 0)

    if previous_summary and already_summarized == len(older):
        # Nothing new has crossed into "older" since last time — reuse the
        # cached summary instead of re-summarizing on every single turn.
        logger.debug("Reusing cached conversation summary (nothing new to fold in)")
        summary = previous_summary
    else:
        new_portion = older[already_summarized:]
        logger.info(f"Summarizing {len(new_portion)} new older message(s) into running summary")
        summary = _summarize_messages(new_portion, previous_summary)

    llm_input = [SystemMessage(content=f"Summary of earlier conversation:\n{summary}")] + recent

    return {
        "llm_input_messages": llm_input,
        "conversation_summary": summary,
        "summarized_up_to": len(older),
    }
