"""Thin invoke/resume helpers used by the Streamlit UI layer (app/ui/*).

Keeps app/ui/* free of LangGraph-specific invocation details (Command,
graph.invoke signatures) — UI code calls these functions instead of talking
to the compiled graph object directly. Mirrors the reference project's
agent/orchestrator.py `handle_query()` entry-point role.
"""
from langgraph.errors import GraphRecursionError
from langgraph.types import Command

from app.observability.logger import get_logger

logger = get_logger(__name__)

# Hard ceiling on how many supersteps (LLM call + tool call, repeated) a
# single invoke()/resume() may take. Without this, a confused model that
# won't call the expected tool (e.g. it stalls instead of chaining into the
# next phase) burns LLM calls silently until LangGraph's own default limit
# (25) — this makes that failure fast and visible instead of a multi-minute
# "nothing is happening" freeze, and caps token spend on a stuck turn.
MAX_STEPS_PER_TURN = 12


class OrchestratorError(RuntimeError):
    """Raised when a graph turn fails or is aborted by the step guard above,
    so the UI layer can show a real error instead of silently doing nothing."""


def _invoke(graph, payload, config: dict):
    turn_config = {**config, "recursion_limit": MAX_STEPS_PER_TURN}
    try:
        return graph.invoke(payload, turn_config)
    except GraphRecursionError as e:
        logger.error(f"Graph exceeded {MAX_STEPS_PER_TURN} steps without pausing or finishing — aborting turn: {e}")
        raise OrchestratorError(
            f"The agent didn't reach a stopping point after {MAX_STEPS_PER_TURN} steps "
            "(it may be stuck retrying a tool call). No further LLM calls were made — "
            "try again or rephrase."
        ) from e
    except Exception as e:
        logger.error(f"Graph invocation failed: {e}")
        raise OrchestratorError(f"The agent hit an error: {e}") from e


def send_message(graph, config: dict, content: str, extra: dict | None = None) -> dict:
    """Send a user chat message into the graph and return the resulting state.

    `extra` merges additional top-level state keys into the invoke payload
    (e.g. {"_upload": {"bytes": ..., "name": ...}} for doc uploads).
    """
    thread_id = config.get("configurable", {}).get("thread_id")
    # thread_id IS the session_id (see app/agent/checkpointer.py::get_thread_config)
    # but LangGraph only threads runs by config, not state — several skills
    # (Person 3's provisioning/deployment, Person 2's requirements indexing)
    # read state["session_id"] directly, so it must be committed into state too.
    payload = {"messages": [{"role": "user", "content": content}], "session_id": thread_id}
    if extra:
        payload.update(extra)

    logger.info(f"Invoking graph for thread {thread_id}")
    return _invoke(graph, payload, config)


def resume(graph, config: dict, resume_value=True) -> dict:
    """Resume a graph paused at an approval gate (interrupt())."""
    logger.info(f"Resuming graph with value: {resume_value!r}")
    return _invoke(graph, Command(resume=resume_value), config)
