"""Seed the local SQLite dummy store with one realistic AppRequirements -> AppDesign
-> InfraConfig[] bundle so Person 3 can build/demo sandbox+infra+deployment without
waiting on Person 2's RAG pipeline. See app/db/sqlite_store.py for why this exists.

Usage:
    python scripts/seed_dummy_infra.py [session_id]
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.db.schemas import (
    AppRequirements, TechStack, APIEndpoint, LoadProfile,
    AppDesign, InfraConfig, InfraResource,
)
from app.db.sqlite_store import save_dummy_bundle

SESSION_ID = sys.argv[1] if len(sys.argv) > 1 else "demo-session"

app_requirements = AppRequirements(
    app_type="api_service",
    description="A small todo-list REST API with a health check endpoint",
    tech_stack=TechStack(language="python", framework="fastapi"),
    api_endpoints=[
        APIEndpoint(path="/health", method="GET", description="Liveness check"),
        APIEndpoint(path="/todos", method="GET", description="List todos"),
        APIEndpoint(path="/todos", method="POST", description="Create a todo"),
    ],
    external_dependencies=[],
    load_profile=LoadProfile(dau=50, expected_rps=1.0, latency_slo_ms=500),
    data_size_gb=0.1,
    compute_type="CPU",
    monthly_budget_usd=5.0,
    aws_region="us-east-1",
    compliance_requirements=[],
)

app_design = AppDesign(
    architecture_summary=(
        "Stateless FastAPI app packaged as an AWS Lambda zip, exposed via a Lambda "
        "Function URL. No VPC, no NAT gateway, no public IP — Lambda runs outside "
        "any VPC and reaches AWS APIs over the public AWS network directly. "
        "Todos are stored in a DynamoDB table (on-demand, free-tier eligible)."
    ),
    file_tree={
        "main.py": "Lambda handler + FastAPI app (via Mangum)",
        "models.py": "Pydantic models for Todo items",
        "config.py": "Env var placeholders (table name, region)",
        "middleware.py": "CloudWatch structured logging placeholder",
    },
    api_spec=app_requirements.api_endpoints,
    data_models={"Todo": "id: str, title: str, done: bool"},
    external_clients=[],
    instrumentation_spec="Structured JSON logs to stdout -> captured by Lambda's CloudWatch log group",
    infrastructure_derivation_table={
        "stateless api_service, low RPS": "AWS Lambda + Function URL",
        "small structured data, low DAU": "DynamoDB on-demand table",
        "app artifacts need durable storage": "S3 bucket (versioned, private)",
        "observability requirement": "CloudWatch log group + metric alarm",
        "no secrets in code": "Secrets Manager ARN placeholder",
    },
)

infra_options = [
    InfraConfig(
        label="cost_optimized",
        resources=[
            InfraResource(type="lambda", spec="128MB, on-demand", monthly_cost_usd=0.0, rationale="Free tier: 1M requests + 400K GB-s/mo"),
            InfraResource(type="dynamodb", spec="on-demand, 1 table", monthly_cost_usd=0.0, rationale="Free tier: 25GB storage"),
            InfraResource(type="s3", spec="standard, <1GB", monthly_cost_usd=0.0, rationale="Free tier: 5GB"),
            InfraResource(type="cloudwatch", spec="1 log group, 1 alarm", monthly_cost_usd=0.0, rationale="Free tier: 10 alarms, 5GB logs"),
        ],
        total_monthly_usd=0.0,
        p95_latency_ms=400,
        scalability_ceiling_rps=50,
        trade_off_summary="Cheapest possible — cold starts may add ~200-500ms occasionally.",
        compliance_satisfied=[],
    ),
    InfraConfig(
        label="latency_optimized",
        resources=[
            InfraResource(type="lambda", spec="512MB + provisioned concurrency=1", monthly_cost_usd=4.50, rationale="Provisioned concurrency removes cold starts"),
            InfraResource(type="dynamodb", spec="on-demand, 1 table", monthly_cost_usd=0.0, rationale="Free tier: 25GB storage"),
            InfraResource(type="s3", spec="standard, <1GB", monthly_cost_usd=0.0, rationale="Free tier: 5GB"),
            InfraResource(type="cloudwatch", spec="1 log group, 1 alarm", monthly_cost_usd=0.0, rationale="Free tier: 10 alarms, 5GB logs"),
        ],
        total_monthly_usd=4.50,
        p95_latency_ms=120,
        scalability_ceiling_rps=200,
        trade_off_summary="Consistent low latency via provisioned concurrency; small fixed monthly cost.",
        compliance_satisfied=[],
    ),
    InfraConfig(
        label="balanced",
        resources=[
            InfraResource(type="lambda", spec="256MB, on-demand", monthly_cost_usd=0.0, rationale="Free tier covers this workload's volume"),
            InfraResource(type="dynamodb", spec="on-demand, 1 table", monthly_cost_usd=0.0, rationale="Free tier: 25GB storage"),
            InfraResource(type="s3", spec="standard, <1GB", monthly_cost_usd=0.0, rationale="Free tier: 5GB"),
            InfraResource(type="cloudwatch", spec="1 log group, 2 alarms", monthly_cost_usd=0.0, rationale="Free tier: 10 alarms"),
        ],
        total_monthly_usd=0.0,
        p95_latency_ms=250,
        scalability_ceiling_rps=100,
        trade_off_summary="Best default for a demo — still $0, slightly more memory for headroom.",
        compliance_satisfied=[],
    ),
]

if __name__ == "__main__":
    save_dummy_bundle(SESSION_ID, app_requirements, app_design, infra_options)
    print(f"Seeded dummy bundle for session_id={SESSION_ID!r}")
