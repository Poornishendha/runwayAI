from langchain_openai import ChatOpenAI
from langgraph.prebuilt import create_react_agent
from langgraph.checkpoint.memory import MemorySaver

from app.skills.sandbox import SANDBOX_SKILLS
from app.skills.provisioning import PROVISIONING_SKILLS
from app.skills.deployment import DEPLOYMENT_SKILLS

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
    return create_react_agent(
        model=_llm,
        tools=ALL_SKILLS,
        checkpointer=cp,
        prompt=SYSTEM_PROMPT,
    )
