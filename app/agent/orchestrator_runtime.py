"""Thin invoke/resume helpers used by the Streamlit UI layer (app/ui/*).

Keeps app/ui/* free of LangGraph-specific invocation details (Command,
graph.invoke signatures) — UI code calls these functions instead of talking
to the compiled graph object directly. Mirrors the reference project's
agent/orchestrator.py `handle_query()` entry-point role.
"""
from langgraph.types import Command

from app.observability.logger import get_logger

logger = get_logger(__name__)


def send_message(graph, config: dict, content: str, extra: dict | None = None) -> dict:
    """Send a user chat message into the graph and return the resulting state.

    `extra` merges additional top-level state keys into the invoke payload
    (e.g. {"_upload": {"bytes": ..., "name": ...}} for doc uploads).
    """
    payload = {"messages": [{"role": "user", "content": content}]}
    if extra:
        payload.update(extra)

    thread_id = config.get("configurable", {}).get("thread_id")
    logger.info(f"Invoking graph for thread {thread_id}")
    return graph.invoke(payload, config)


def resume(graph, config: dict, resume_value=True) -> dict:
    """Resume a graph paused at an approval gate (interrupt())."""
    logger.info(f"Resuming graph with value: {resume_value!r}")
    return graph.invoke(Command(resume=resume_value), config)
