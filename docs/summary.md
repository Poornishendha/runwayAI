# Agent Infrastructure SaaS — Design Summary
**Date:** 2026-06-30 | **Status:** Design Complete

---

## Goal

Users (Solutions Architects, Product Managers, Vibecoders) describe a project in natural language. The agent designs the application and AWS infrastructure, lets users test locally in a sandbox, deploys to production, then monitors with optimization recommendations — all in a single Streamlit interface with explicit approval gates.

---

## 6-Phase Execution Flow

```
Phase 1  REQUIREMENTS GATHERING
         NL chat + doc upload (PDF/MD/TXT) → multi-turn clarification → AppRequirements
         ▶ USER CONFIRMS requirements

Phase 2  APPLICATION DESIGN
         RAG retrieves reference solutions → agent designs API, data models, infra map
         ▶ USER APPROVES design (or iterates)

Phase 3  SANDBOX TESTING
         Agent generates app code + Docker Compose (LocalStack mocks, no real AWS)
         User runs locally: docker compose up → tests endpoints
         ▶ USER CLICKS "Ready to Deploy"

Phase 4  INFRASTRUCTURE SELECTION
         Agent derives 3 InfraConfigs from AppDesign → user picks one
         HCL generated → terraform plan shown
         ▶ USER APPROVES plan → terraform apply → infra live

Phase 5  APPLICATION DEPLOYMENT
         App code reviewed by user → Docker build → ECR push → deploy
         ▶ USER APPROVES code → GET /health → 200 OK → live endpoint shown

Phase 6  MONITORING + RECOMMENDATIONS (continuous, in-app)
         CloudWatch + app metrics every 30s; AI cost tracked per call
         Optimization recommendations every 5 min
         ▶ USER APPROVES before any recommendation is applied
```

---

## Level of Autonomy

**Level 1 — Human-in-the-Loop (always on)**
- Agent acts autonomously only for read/generate tasks (phases 1–3)
- Every write action (terraform apply, app deploy, optimization change) requires explicit approval
- **Trust Mode** (opt-in per session): user sets cost threshold (default $10/mo); actions below threshold auto-apply with notification

---

## Tech Stack

| Concern | Choice |
|---|---|
| Agent framework | LangGraph `StateGraph` + `create_react_agent` |
| LLM | `ChatOpenAI(model="gpt-4o", temperature=0)` |
| Embeddings | `OpenAIEmbeddings(model="text-embedding-3-small", dims=1536)` |
| Eval judge | `ChatOpenAI(model="gpt-4o").with_structured_output()` |
| Short-term memory | LangGraph `MemorySaver` (in-process) |
| Long-term memory | `DynamoDBSaver` checkpointer + Qdrant semantic memory |
| Vector DB | Qdrant Cloud free tier (5 collections) |
| Frontend | Streamlit only — `st_autorefresh(30000)` + LangGraph `interrupt()` / `Command(resume=True)` |
| IaC | `hashicorp/terraform-mcp-server` — init / validate / plan / apply / destroy |
| AWS ops | `awslabs/aws-mcp-server` — CloudWatch, health checks, Cost Explorer |
| Cloud | AWS only (boto3) |
| Observability | LangSmith (`LANGCHAIN_TRACING_V2=true`, project `infra-saas`) |
| Deps | Poetry + pipx |

---

## App Types Supported

`rag_pipeline` · `agentic_workflow` · `chat_application` · `web_app` · `ml_inference` · `data_pipeline` · `api_service`

---

## Core Data Models

```python
AppRequirements   # output of Phase 1: app_type, tech_stack, api_endpoints,
                  # load_profile, compliance_requirements, budget, region

AppDesign         # output of Phase 2: architecture, API spec, data models,
                  # integration clients, instrumentation spec,
                  # infrastructure_derivation_table (app decision → AWS resource)

InfraConfig       # 3 options in Phase 4: Cost-Optimized / Latency-Optimized / Balanced
                  # each: itemized cost, p95 latency, scalability ceiling, trade-off
```

**Key infra derivation rules (AppDesign → InfraConfig):**
```
FastAPI + uvicorn           → EC2 ASG + ALB        (not Lambda — cold start)
PostgreSQL/SQLAlchemy       → RDS Postgres Multi-AZ
vector_db: qdrant           → Qdrant Cloud external
compliance: SOC2            → RDS encryption, VPC private subnets, CloudTrail
GPU model inference         → p3.2xlarge + EFS
batch processing            → Lambda + SQS + S3 trigger
```

---

## RAG Collections (Qdrant, all using `text-embedding-3-small`)

| Collection | Content | Retrieval |
|---|---|---|
| `user_requirements` | Uploaded PRDs, architecture docs, specs | topK=10, filter: session_id |
| `reference_architectures` | AWS reference patterns per app_type | topK=3, filter: app_type |
| `policies` | Security, compliance, tagging rules | topK=10, filter: applicable_services |
| `user_preferences` | Past user decisions across sessions | topK=5, filter: user_id |
| `infra_patterns` | Previously deployed + approved configs | topK=3, filter: app_type |

---

## Agentic Loops

| Loop | Phase | Key Gate |
|---|---|---|
| Loop 1 | Requirements Gathering | `interrupt()` → user confirms AppRequirements |
| Loop 2 | Application Design | `interrupt()` → user approves AppDesign |
| Loop 3 | Sandbox Testing | `interrupt()` → user clicks "Ready to Deploy" |
| Loop 4 | Infra Select + Provision + App Deploy | 3 gates: select config → approve plan → approve app code |
| Loop 5 | Monitoring + Optimization | continuous; `interrupt()` per recommendation |

---

## Personas

| | SA | PM | Vibecoder |
|---|---|---|---|
| Requirements | Full JSON review | Plain-English summary | Pre-filled, one-click confirm |
| Design | Full spec + derivation table | "Your API handles X, uses FastAPI + RDS" | "Here's what we'll build" |
| Infra options | Full resource table + rationale | Cost comparison + risk rating | 3 cards: Cheapest / Fastest / Best Value |
| Monitoring | Raw metrics + eval scores | Cost delta + trend | Green/red status badges |

---

## LLM Evals (C5 — gpt-4o judge)

| Output | Mode | Pass threshold |
|---|---|---|
| AppRequirements extraction | Sync — blocks pipeline | avg score ≥ 3 |
| AppDesign quality | Async — warning badge | avg score ≥ 3.5 |
| InfraConfig correctness | Sync (`terraform validate`) | binary pass |
| Optimization recommendation | Async — suppressed if fails | avg score ≥ 3 |

---

## AI Cost Tracking

- Every `ChatOpenAI` call: `response.usage_metadata` → DynamoDB `ai_cost_events`
  - tagged by `operation_type`: requirements / design / hcl / sandbox / recommendation / eval
- Daily AI budget (default $10/day): at 80% → warning; at 100% → pause non-critical calls
- Monitoring panel: cost by operation type, hourly burn rate, per-session total

---

## Security (non-negotiable)

- Platform AWS access: IAM instance profile on EC2 host — no hardcoded credentials
- User AWS credentials: session-scoped env vars injected into terraform-mcp-server subprocess; never written to disk, DB, or logs
- Terraform state: S3 backend (SSE-S3) + DynamoDB lock table `terraform-state-locks`
- Generated HCL: all secrets reference Secrets Manager ARNs, never plaintext
- IAM policies: least-privilege; workspace isolated per `{session_id}-{stack_name}`

---

## Key Files (implementation)

```
app/
├── main.py                     Streamlit entry point
├── state.py                    AgentState TypedDict + Phase constants
├── agents/orchestrator.py      create_react_agent + ALL_SKILLS list
├── evals/evaluator.py          C5 gpt-4o eval judge
├── observability/              LangSmith tracing + AI cost / token tracking
├── tasks/                      long-running asyncio loops (poller, optimizer)
├── skills/                     requirements, design, sandbox, provisioning,
│                               deployment, monitoring, optimization
├── context/                    QdrantClient + embeddings; indexers / retrievers / memory
├── mcp/terraform.py            hashicorp/terraform-mcp-server subprocess wrapper
├── mcp/aws.py                  awslabs/aws-mcp-server subprocess wrapper
├── db/schemas.py               AppRequirements, AppDesign, InfraConfig Pydantic models
└── ui/phase_views.py           Streamlit render function per phase
```

---

## Run Locally

```bash
pipx install poetry
poetry install
poetry run python scripts/ingest_reference_arches.py   # seed RAG once
poetry run python scripts/ingest_policies.py
poetry run python scripts/setup_dynamo_tables.py
poetry run streamlit run app/main.py
```
