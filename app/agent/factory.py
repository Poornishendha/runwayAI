"""Builds the LangGraph orchestrator agent and binds its tools.

Companion files:
    checkpointer.py         DynamoDB → SQLite → in-memory persistence
    orchestrator_runtime.py invoke/resume helpers used by app/ui/*
"""
from langgraph.prebuilt import create_react_agent
from langgraph.checkpoint.memory import MemorySaver

from app.skills.sandbox import SANDBOX_SKILLS
from app.skills.provisioning import PROVISIONING_SKILLS
from app.skills.deployment import DEPLOYMENT_SKILLS

from app.llm.factory import get_llm
from app.skills.registry import get_all_skills
from app.context.memory.short_term import compact_history
from app.observability.logger import get_logger

logger = get_logger(__name__)
# Each person appends their @tool functions to this list before build_orchestrator() is called.
# Person 2: requirements + design skills
# Person 3: sandbox + provisioning + deployment skills (registered below)
# Person 4: monitoring + optimization skills
ALL_SKILLS: list = [*SANDBOX_SKILLS, *PROVISIONING_SKILLS, *DEPLOYMENT_SKILLS]

_llm = ChatOpenAI(model="gpt-4o", temperature=0)

SYSTEM_PROMPT = """You are RunwayAI, an agentic infrastructure platform.
You help users go from a project idea to a live, monitored AWS application.

You work through 6 phases in order:
1. REQUIREMENTS  — gather all app + infra requirements via conversation
2. DESIGN        — design the application and derive infrastructure from it
3. SANDBOX       — generate app code + Docker Compose for local testing
4. INFRA_SELECT  — list 3 infra options; user selects one; provision it
5. DEPLOYMENT    — deploy the app to provisioned infra
6. MONITORING    — monitor metrics and surface optimization recommendations

Rules:
- Ask one clarifying question at a time during requirements gathering
- Never hardcode AWS credentials — reference Secrets Manager ARNs
- Never apply infrastructure or deployment changes without explicit user approval
- Always call run_eval() after extract_app_requirements, design_application, and generate_optimization
- Always call track_ai_cost() after every LLM call using the response usage_metadata
"""


def build_orchestrator(checkpointer=None):
    """Return a compiled LangGraph agent. Uses MemorySaver if no checkpointer given."""
    cp = checkpointer or MemorySaver()
    tools = get_all_skills()
    logger.info(f"Building orchestrator with {len(tools)} skill(s) bound")
    return create_react_agent(
        model=get_llm(),
        tools=tools,
        checkpointer=cp,
        prompt=SYSTEM_PROMPT,
        # Short-term memory: compacts what the LLM sees once the
        # conversation grows past config.yaml's memory.summarize_threshold,
        # without touching the persisted messages state (see
        # app/context/memory/short_term.py for why that distinction matters).
        pre_model_hook=compact_history,
    )
