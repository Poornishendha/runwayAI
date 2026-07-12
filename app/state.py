from typing import TypedDict, Optional, Annotated
from langgraph.graph.message import add_messages
from langgraph.managed.is_last_step import RemainingSteps
from app.db.schemas import (
    AppRequirements, AppDesign, InfraConfig,
    SandboxArtifacts, Recommendation,
)


class Phase:
    REQUIREMENTS = "requirements"
    DESIGN       = "design"
    SANDBOX      = "sandbox"
    INFRA_SELECT = "infra_select"
    DEPLOYMENT   = "deployment"
    MONITORING   = "monitoring"


class AgentState(TypedDict):
    # session identity
    session_id:          str
    user_id:             str
    persona:             str        # "sa" | "pm" | "vibecoder"
    phase:               str        # Phase constant

    # conversation history (LangGraph managed)
    messages:            Annotated[list, add_messages]
    remaining_steps:     RemainingSteps  # required by create_react_agent's ReAct loop

    # short-term memory (app/context/memory/short_term.py compact_history)
    conversation_summary: Optional[str]   # running summary of "older" messages
    summarized_up_to:     int             # how many messages are already folded into the summary above

    # phase outputs — set by each person's skills
    app_requirements:    Optional[AppRequirements]
    app_design:          Optional[AppDesign]
    app_code:            Optional[dict[str, str]]    # path → file content
    sandbox_artifacts:   Optional[SandboxArtifacts]
    infra_options:       Optional[list[InfraConfig]]
    selected_infra:      Optional[InfraConfig]
    infra_resources:     Optional[dict]              # ARNs + endpoints from terraform output
    app_endpoint:        Optional[str]               # live ALB URL

    # monitoring
    metrics_snapshot:    Optional[dict]
    anomalies:           list[dict]
    recommendations:     list[Recommendation]

    # cost tracking
    total_ai_cost_usd:   float
    daily_ai_budget_usd: float

    # trust mode
    trust_mode:          bool
    trust_threshold_usd: float
