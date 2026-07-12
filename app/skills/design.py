"""Application design skill (Phase 2 of the product flow).

Exposes two agent tools:
    design_application    — called only after the user has explicitly clicked
    "Start Application Design" in the UI (see app/ui/phase_views.py). Builds
    a structured AppDesign from the confirmed AppRequirements, pauses for
    approval (same interrupt()/Command pattern as requirements.py), then
    commits it to graph state and advances the phase to SANDBOX.

    derive_infra_options  — P2-6 placeholder (see docstring below), runs
    automatically once the phase reaches INFRA_SELECT and pauses for the
    user's infra pick before advancing to DEPLOYMENT.

SKILLS = [design_application, derive_infra_options]  <- picked up by app/skills/registry.py
"""
from typing import Annotated

from langchain_core.tools import tool, InjectedToolCallId
from langchain_core.messages import ToolMessage
from langgraph.prebuilt import InjectedState
from langgraph.types import Command, interrupt

from app.db.schemas import AppDesign, InfraConfig, InfraResource, COMPUTE_TARGET_BY_LABEL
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
    if state.get("app_design") is not None:
        return Command(update={
            "messages": [ToolMessage(
                content="Design was already approved earlier — do not regenerate it. "
                        "Call build_sandbox next if the user wants to proceed.",
                tool_call_id=tool_call_id,
            )],
        })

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
    # method="function_calling" (rather than the default strict json_schema
    # mode) because AppDesign has open-ended dict[str, str] fields (file_tree,
    # data_models, infrastructure_derivation_table) — OpenAI's strict schema
    # mode requires fixed/enumerated properties on every object and rejects
    # arbitrary-key dicts outright.
    structured_llm = get_reasoning_llm().with_structured_output(AppDesign, method="function_calling")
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


def _derive_infra_configs(design: AppDesign, monthly_budget_usd: float | None = None) -> list[InfraConfig]:
    """Deterministic placeholder for P2-6 (docs/tasks.md) — turns the design's
    infrastructure_derivation_table into 3 InfraConfig options. Person 2 owns
    the real gpt-4o-driven version; this keeps Phase 4 unblocked for Person 3's
    provisioning/deployment work (app/skills/provisioning.py) in the meantime.
    Swap this function out once the real one ships — InfraConfig is the only
    contract provisioning.py depends on.

    Costs are scaled off the user's stated monthly_budget_usd (falling back to
    a $20 baseline if it's missing) rather than a fixed $20 regardless of what
    the user actually said. `baseline` is the TOTAL target for the "balanced"
    option — split evenly across however many resources the design derives —
    not a per-resource cost, otherwise a 3-resource design multiplies the
    user's stated budget by 3x (e.g. $20 budget -> $36/$60/$120 shown instead
    of $12/$20/$40), which is what was happening before this fix.
    """
    baseline = monthly_budget_usd if monthly_budget_usd and monthly_budget_usd > 0 else 20.0

    decisions = design.infrastructure_derivation_table or {"app": "compute"}
    # The derivation table's `resource` text comes from Person 2's design-time LLM
    # call, which only ever names Lambda — it runs before an infra option (and
    # therefore a compute target) is even chosen. Detect which line item is the
    # actual compute resource so it can be swapped to EC2 for cost_optimized;
    # everything else (DynamoDB, S3, ...) is left exactly as derived.
    def is_compute(resource_desc: str) -> bool:
        return any(kw in resource_desc.lower() for kw in ("lambda", "api gateway", "ec2", "fargate"))

    def infer_type(resource_desc: str) -> str:
        text = resource_desc.lower()
        for keyword, slug in (("dynamodb", "dynamodb"), ("s3", "s3"), ("rds", "rds"), ("sqs", "sqs")):
            if keyword in text:
                return slug
        return "lambda" if is_compute(text) else "aws"

    base_resources = [
        InfraResource(type=infer_type(resource), spec=decision, monthly_cost_usd=0, rationale=resource)
        for decision, resource in decisions.items()
    ]

    n = max(len(base_resources), 1)
    per_resource_baseline = baseline / n

    def scale(multiplier: float, label: str, lambda_note: str, ec2_note: str) -> list[InfraResource]:
        compute_type = COMPUTE_TARGET_BY_LABEL.get(label, "lambda")
        resources = [
            InfraResource(
                type=compute_type if is_compute(r.rationale) else r.type,
                spec=(
                    f"{r.spec} ({ec2_note if compute_type == 'ec2' else lambda_note})"
                    if is_compute(r.rationale) else r.spec
                ),
                monthly_cost_usd=round(per_resource_baseline * multiplier, 2),
                rationale="Amazon EC2 (t3.micro, free tier)" if compute_type == "ec2" and is_compute(r.rationale) else r.rationale,
            )
            for r in base_resources
        ]
        return resources or [InfraResource(
            type=compute_type, spec=(ec2_note if compute_type == "ec2" else lambda_note),
            monthly_cost_usd=round(baseline * multiplier, 2), rationale="baseline compute",
        )]

    return [
        InfraConfig(
            label="cost_optimized",
            resources=scale(0.6, "cost_optimized", "128MB, no provisioned concurrency", "t3.micro, free tier"),
            total_monthly_usd=round(baseline * 0.6, 2),
            p95_latency_ms=800, scalability_ceiling_rps=20,
            trade_off_summary="Cheapest — runs on EC2 free tier; expect cold starts under bursty load.",
            compliance_satisfied=[],
        ),
        InfraConfig(
            label="balanced",
            resources=scale(1.0, "balanced", "256MB", "256MB"),
            total_monthly_usd=round(baseline * 1.0, 2),
            p95_latency_ms=400, scalability_ceiling_rps=60,
            trade_off_summary="Best value — moderate cost, moderate latency.",
            compliance_satisfied=[],
        ),
        InfraConfig(
            label="latency_optimized",
            resources=scale(2.0, "latency_optimized", "512MB, provisioned concurrency=1", "512MB"),
            total_monthly_usd=round(baseline * 2.0, 2),
            p95_latency_ms=150, scalability_ceiling_rps=150,
            trade_off_summary="Fastest — pays for provisioned concurrency to avoid cold starts.",
            compliance_satisfied=[],
        ),
    ]


@tool
def derive_infra_options(
    state: Annotated[dict, InjectedState],
    tool_call_id: Annotated[str, InjectedToolCallId],
) -> Command:
    """Derive 3 infrastructure options (cost/balanced/latency) from the approved
    AppDesign and pause for the user to pick one in the Phase 4 UI.

    Call this automatically once the phase becomes INFRA_SELECT — no explicit
    user click starts this step, only the final selection is a real gate.
    """
    if state.get("selected_infra") is not None:
        return Command(update={
            "messages": [ToolMessage(
                content="Infrastructure was already selected — do not call this again. "
                        "Call provision_infrastructure next.",
                tool_call_id=tool_call_id,
            )],
        })

    design = state.get("app_design")
    if design is None:
        return Command(update={
            "messages": [ToolMessage(
                content="No approved app_design yet — design must be approved before deriving infra options.",
                tool_call_id=tool_call_id,
            )],
        })

    requirements = state.get("app_requirements")
    stated_budget = getattr(requirements, "monthly_budget_usd", None)
    options = _derive_infra_configs(design, monthly_budget_usd=stated_budget)

    decision = interrupt({
        "type": "infra_options_confirmation",
        "options": [o.model_dump() for o in options],
        # Surfaced so the UI can show whether pricing came from the user's
        # actual stated budget or the $20 fallback (only used if
        # app_requirements is missing entirely — never overrides a real value).
        "budget_source": "user" if stated_budget else "fallback",
        "budget_used_usd": stated_budget or 20.0,
    })

    selected = next((o for o in options if o.label == decision), None)
    if selected is None:
        logger.info(f"No matching infra option for decision={decision!r} — staying in INFRA_SELECT")
        return Command(update={
            "messages": [ToolMessage(
                content="No valid infra option selected yet.", tool_call_id=tool_call_id,
            )],
        })

    logger.info(f"Infra option {selected.label!r} selected — advancing to DEPLOYMENT (provisioning)")
    return Command(update={
        "infra_options": options,
        "selected_infra": selected,
        "phase": Phase.DEPLOYMENT,
        "messages": [ToolMessage(
            content=f"Infra option '{selected.label}' selected. Provisioning infrastructure now.",
            tool_call_id=tool_call_id,
        )],
    })


SKILLS = [design_application, derive_infra_options]
