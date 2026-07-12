from pydantic import BaseModel
from typing import Literal, Optional


class TechStack(BaseModel):
    language: str
    framework: str
    llm_provider: Optional[str] = None
    vector_db: Optional[str] = None
    database: Optional[str] = None


class APIEndpoint(BaseModel):
    path: str
    method: Literal["GET", "POST", "PUT", "DELETE"]
    description: str = ""


class LoadProfile(BaseModel):
    dau: int
    expected_rps: float
    latency_slo_ms: int


class AppRequirements(BaseModel):
    app_type: Literal[
        "rag_pipeline",
        "agentic_workflow",
        "chat_application",
        "web_app",
        "ml_inference",
        "data_pipeline",
        "api_service",
    ]
    description: str
    tech_stack: TechStack
    api_endpoints: list[APIEndpoint]
    external_dependencies: list[str]
    load_profile: LoadProfile
    data_size_gb: float
    compute_type: Literal["CPU", "GPU"]
    monthly_budget_usd: float
    aws_region: str
    compliance_requirements: list[str] = []


class AppDesign(BaseModel):
    architecture_summary: str
    file_tree: dict[str, str]                      # path → module purpose
    api_spec: list[APIEndpoint]
    data_models: dict[str, str]                    # model name → schema description
    external_clients: list[str]
    instrumentation_spec: str                      # middleware.py design
    infrastructure_derivation_table: dict[str, str]  # app decision → AWS resource


class InfraResource(BaseModel):
    type: str            # e.g. "ec2", "rds", "alb"
    spec: str            # e.g. "m5.large × 2"
    monthly_cost_usd: float
    rationale: str       # which app decision drove this


class InfraConfig(BaseModel):
    label: Literal["cost_optimized", "latency_optimized", "balanced"]
    resources: list[InfraResource]
    total_monthly_usd: float
    p95_latency_ms: int
    scalability_ceiling_rps: int
    trade_off_summary: str
    compliance_satisfied: list[str]


# Single source of truth for which compute target each infra option provisions
# on (app/skills/design.py's option cards + app/skills/provisioning.py's
# Terraform rendering both read this, so the UI label always matches what
# actually gets built). cost_optimized -> EC2 free tier (cheapest, no
# per-invocation cost); balanced/latency_optimized stay on Lambda (faster to
# iterate, provisioned concurrency has no EC2 equivalent).
COMPUTE_TARGET_BY_LABEL = {"cost_optimized": "ec2", "balanced": "lambda", "latency_optimized": "lambda"}


class SandboxArtifacts(BaseModel):
    docker_compose: str
    env_example: str
    sandbox_readme: str


class Recommendation(BaseModel):
    id: str
    type: str                      # e.g. "model_downsizing", "ec2_rightsizing"
    description: str
    projected_savings_pct: float
    delta_hcl: Optional[str] = None
    eval_score: Optional[float] = None
