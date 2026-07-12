"""Requirements-gathering skill (Phase 1 of the product flow).

Exposes one agent tool:
    extract_app_requirements — called by the agent once it believes it has
    gathered enough detail through conversation. Builds a structured
    AppRequirements object, pauses for the user to confirm it (the
    approval-gate pattern), then commits it to graph state and advances
    the phase.

Plus two plain (non-agent) helpers used directly by app/ui/phase_views.py
when a user uploads a requirements doc:
    extract_text_from_upload — pulls plain text out of a PDF/MD/TXT upload
    index_requirements_doc   — chunks + embeds that text into the
                                user_requirements Qdrant collection

SKILLS = [extract_app_requirements]  <- this is what app/skills/registry.py
looks for; it's how this file's tool gets bound to the orchestrator.
"""
import io
from typing import Annotated

from langchain_core.tools import tool, InjectedToolCallId
from langchain_core.messages import ToolMessage
from langgraph.prebuilt import InjectedState
from langgraph.types import Command, interrupt

from app.db.schemas import AppRequirements
from app.llm.factory import get_llm
from app.state import Phase
from app.observability.logger import get_logger

logger = get_logger(__name__)


REQUIREMENTS_EXTRACTION_PROMPT = """You are extracting structured application requirements
from a conversation between RunwayAI and a user describing the app they want built.

Read the full conversation below and fill in every field of the AppRequirements
schema as accurately as possible. Use sensible defaults ONLY when the user has
given enough context to infer them confidently (e.g. "a chatbot for our support
docs" clearly implies app_type="rag_pipeline"). Do not invent numbers the user
never mentioned or implied — use conservative estimates if load/budget is unclear.

Conversation:
{conversation}
"""


@tool
def extract_app_requirements(
    state: Annotated[dict, InjectedState],
    tool_call_id: Annotated[str, InjectedToolCallId],
) -> Command:
    """Extract structured app requirements from the conversation so far, then
    pause for the user to confirm them before moving to the Design phase.

    Call this ONLY once you've asked enough clarifying questions to be
    confident about: app type, tech stack, API surface, external
    dependencies, expected load, data size, compute type, monthly budget,
    AWS region, and any compliance needs. Do not call this on the very
    first user message — gather more detail first.
    """
    # Guard against re-extraction once requirements are already confirmed —
    # a confused model re-calling this instead of design_application should
    # get an immediate, cheap correction instead of burning an LLM call and
    # re-triggering a confirmation the user already gave.
    if state.get("app_requirements") is not None:
        return Command(update={
            "messages": [ToolMessage(
                content="Requirements were already confirmed earlier in this conversation. "
                        "Do not call extract_app_requirements again — call design_application instead "
                        "if the user has asked to start the design phase.",
                tool_call_id=tool_call_id,
            )],
        })

    # state["messages"] holds LangChain message objects (HumanMessage,
    # AIMessage, ToolMessage, ...) once they've passed through the graph's
    # add_messages reducer — flatten them into a plain-text transcript.
    transcript_lines = []
    for msg in state["messages"]:
        role = getattr(msg, "type", "unknown")
        content = getattr(msg, "content", "")
        if content:
            transcript_lines.append(f"{role}: {content}")
    conversation = "\n".join(transcript_lines)

    logger.info("Extracting structured AppRequirements from conversation")

    # with_structured_output() makes the LLM return a validated
    # AppRequirements instance directly (via function-calling under the
    # hood) instead of us hand-parsing free-form text.
    structured_llm = get_llm().with_structured_output(AppRequirements)
    requirements: AppRequirements = structured_llm.invoke(
        REQUIREMENTS_EXTRACTION_PROMPT.format(conversation=conversation)
    )

    # Pause the graph right here and hand the draft requirements to the UI
    # (app/ui/phase_views.py renders them per-persona with Confirm/Revise
    # buttons). Execution stays paused until
    # app/agent/orchestrator_runtime.resume() calls
    # graph.invoke(Command(resume=value), config) — whatever value is
    # passed to resume() becomes this interrupt() call's return value below.
    decision = interrupt({
        "type": "requirements_confirmation",
        "requirements": requirements.model_dump(),
    })

    if decision is True:
        logger.info("Requirements confirmed by user — advancing to DESIGN phase")
        # Returning a Command lets a tool update top-level graph state
        # directly (app_requirements, phase) instead of only being able to
        # return a message — this is how tool results become state changes.
        return Command(update={
            "app_requirements": requirements,
            "phase": Phase.DESIGN,
            "messages": [
                ToolMessage(
                    content="Requirements confirmed. The design phase is now unlocked — "
                            "wait for the user to explicitly start it.",
                    tool_call_id=tool_call_id,
                )
            ],
        })

    # Anything other than True (False, a revision request string, etc.)
    # means: stay in the REQUIREMENTS phase and let the agent keep
    # refining the conversation instead of hard-failing.
    logger.info(f"Requirements not confirmed (decision={decision!r}) — staying in REQUIREMENTS phase")
    return Command(update={
        "messages": [
            ToolMessage(
                content="The user has not confirmed these requirements yet. "
                        "Continue the conversation to refine them based on their feedback.",
                tool_call_id=tool_call_id,
            )
        ],
    })


def extract_text_from_upload(file_bytes: bytes, filename: str) -> str:
    """Pull plain text out of an uploaded requirements doc (PDF/MD/TXT).

    Called directly from app/ui/phase_views.py's upload handler — this is
    plain data processing, not something the agent decides to invoke.
    """
    if filename.lower().endswith(".pdf"):
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(file_bytes))
        return "\n".join(page.extract_text() or "" for page in reader.pages)

    # .md / .txt are already plain text
    return file_bytes.decode("utf-8", errors="ignore")


def index_requirements_doc(text: str, session_id: str, filename: str) -> int:
    """Chunk and index an uploaded requirements doc into the
    user_requirements Qdrant collection, scoped by session_id (that
    collection's filter_key — see app/context/client.py COLLECTIONS) so
    later retrieval only pulls back this session's own uploaded docs.
    """
    from langchain_text_splitters import RecursiveCharacterTextSplitter
    from app.context.indexers.factory import get_indexer

    splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=150)
    pieces = splitter.split_text(text)

    chunks = [
        {"content": piece, "session_id": session_id, "filename": filename}
        for piece in pieces
    ]
    upsert_chunks = get_indexer()
    return upsert_chunks("user_requirements", chunks)


SKILLS = [extract_app_requirements]
