"""Application design skill (Phase 2 of the product flow).

Exposes one agent tool:
    design_application — called only after the user has explicitly clicked
    "Start Application Design" in the UI (see app/ui/phase_views.py). Builds
    a structured AppDesign from the confirmed AppRequirements, pauses for
    approval (same interrupt()/Command pattern as requirements.py), then
    commits it to graph state and advances the phase to SANDBOX.

SKILLS = [design_application]  <- picked up by app/skills/registry.py
"""
from typing import Annotated

from langchain_core.tools import tool, InjectedToolCallId
from langchain_core.messages import ToolMessage
from langgraph.prebuilt import InjectedState
from langgraph.types import Command, interrupt

from app.db.schemas import AppDesign
from app.llm.factory import get_reasoning_llm
from app.state import Phase
from app.observability.logger import get_logger

logger = get_logger(__name__)


DESIGN_PROMPT = """You are designing the application architecture for RunwayAI.

The user's confirmed requirements are below. Produce a complete AppDesign:
- architecture_summary: 2-4 sentence plain-English description of the design
- file_tree: dict mapping file paths to a one-line description of what each contains
- api_spec: list of API endpoints (method, path, description) matching the requirements
- data_models: dict mapping model name to a one-line schema description
- external_clients: list of external services/APIs the app will call (e.g. "openai", "qdrant")
- instrumentation_spec: one paragraph on what should be logged/traced/measured
- infrastructure_derivation_table: dict mapping each design decision to the AWS
  resource it implies (e.g. "Needs a vector store" -> "OpenSearch Serverless",
  "Needs chat history" -> "DynamoDB") — this table is what later phases use to
  derive infrastructure options, so be concrete and specific.

Confirmed requirements:
{requirements}
"""


@tool
def design_application(
    state: Annotated[dict, InjectedState],
    tool_call_id: Annotated[str, InjectedToolCallId],
) -> Command:
    """Generate the application design from the confirmed requirements.

    Call this ONLY when the user has explicitly asked to start the design
    phase (e.g. by clicking "Start Application Design" in the UI) — never
    call this on your own initiative, even right after requirements are
    confirmed. Design generation is a deliberate, user-triggered step.
    """
    requirements = state.get("app_requirements")
    if requirements is None:
        logger.warning("design_application called with no confirmed app_requirements in state")
        return Command(update={
            "messages": [
                ToolMessage(
                    content="No confirmed requirements found yet — requirements must "
                            "be confirmed before design can start.",
                    tool_call_id=tool_call_id,
                )
            ],
        })

    logger.info("Generating AppDesign from confirmed requirements")
    # Design benefits from more deliberate reasoning than the main
    # conversational loop — uses config.yaml's `reasoning_llm` (falls back
    # to the standard llm until a reasoning model is configured).
    structured_llm = get_reasoning_llm().with_structured_output(AppDesign)
    design: AppDesign = structured_llm.invoke(
        DESIGN_PROMPT.format(requirements=requirements.model_dump_json(indent=2))
    )

    # Pause here the same way extract_app_requirements does — the UI shows
    # the proposed design with Approve/Request Changes buttons.
    decision = interrupt({
        "type": "design_confirmation",
        "design": design.model_dump(),
    })

    if decision is True:
        logger.info("Design approved — advancing to SANDBOX phase")
        return Command(update={
            "app_design": design,
            "phase": Phase.SANDBOX,
            "messages": [
                ToolMessage(content="Design approved. Moving to the sandbox phase.", tool_call_id=tool_call_id)
            ],
        })

    # Anything other than True means the user asked for changes — stay in
    # DESIGN phase (nothing committed to app_design) so the next click of
    # "Start Application Design" regenerates it.
    logger.info(f"Design not approved (decision={decision!r}) — staying in DESIGN phase")
    return Command(update={
        "messages": [
            ToolMessage(
                content="The user requested changes to the design instead of approving it.",
                tool_call_id=tool_call_id,
            )
        ],
    })


SKILLS = [design_application]
