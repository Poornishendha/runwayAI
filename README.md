# 🛫 RunwayAI

**From idea to live AWS application — designed, sandboxed, deployed, and monitored by an agent.**

RunwayAI is an agentic Infrastructure SaaS. You describe your project in plain language (optionally uploading a PRD), and the agent gathers requirements, designs the application, generates a local Docker sandbox for you to test, provisions AWS infrastructure with Terraform, deploys the app, and then continuously monitors traffic, AI token spend, and infra cost — surfacing optimization recommendations you approve with one click.

Every write action (terraform apply, deploy, optimization change) is gated behind explicit human approval. An optional **Trust Mode** auto-approves changes below a cost threshold you set.

---

## The 6-Phase Flow

```
1. REQUIREMENTS   NL chat + doc upload → multi-turn clarification → AppRequirements
                  ▶ you confirm
2. DESIGN         RAG-grounded application design + infra derivation table
                  ▶ you approve (or iterate)
3. SANDBOX        Generated app code + Docker Compose (LocalStack mocks — no AWS cost)
                  ▶ you test locally, click "Ready to Deploy"
4. INFRA SELECT   3 priced options: Cost-Optimized / Latency-Optimized / Balanced
                  ▶ you pick one → terraform plan shown → you approve → apply
5. DEPLOYMENT     Docker build → ECR push → deploy → health checks → live URL
                  ▶ you approve the app code first
6. MONITORING     CloudWatch + app metrics every 30s, AI cost per call,
                  optimization recommendations every 5 min
                  ▶ you approve before anything is applied
```

---

## Architecture

```
┌──────────────────────────────────────────────────────────────┐
│                    STREAMLIT UI (app/main.py)                 │
│   persona selector · phase router · approval gates ·         │
│   trust mode · monitoring dashboard (30s autorefresh)        │
└──────────────────────────────┬───────────────────────────────┘
                               │ graph.invoke() / Command(resume=True)
                               ▼
┌──────────────────────────────────────────────────────────────┐
│         ORCHESTRATOR — LangGraph create_react_agent           │
│                 ChatOpenAI(gpt-4o, temperature=0)             │
│                                                               │
│  Skills (LangChain @tool, registered in ALL_SKILLS):          │
│  requirements · design · sandbox · provisioning ·             │
│  deployment · monitoring · optimization                       │
│                                                               │
│  Memory: DynamoDB checkpointer (SQLite/in-memory fallback)    │
│  Observability: LangSmith auto-tracing                        │
│  Evals: gpt-4o judge scores every major output                │
└────┬──────────────┬──────────────┬───────────────┬────────────┘
     ▼              ▼              ▼               ▼
  Qdrant RAG    terraform-     aws-mcp-        DynamoDB
  (5 collec-    mcp-server     server          (token events,
  tions)        (plan/apply)   (CloudWatch,    AI costs, evals,
                               health, cost)   checkpoints)
```

Full design docs live in [docs/](docs/): [summary.md](docs/summary.md) (start here), [detailed-specs.md](docs/detailed-specs.md) (complete spec), [tasks.md](docs/tasks.md) (4-person task breakdown).

---

## Implementation Status

| Area | Status |
|---|---|
| Streamlit shell — persona selector, phase router, trust mode, phase views, monitoring panel | ✅ Implemented |
| Orchestrator skeleton — `create_react_agent(gpt-4o)` + system prompt | ✅ Implemented |
| Shared contracts — `AgentState`, `Phase`, Pydantic schemas | ✅ Implemented |
| Checkpointer — DynamoDB → SQLite → in-memory fallback | ✅ Implemented |
| DynamoDB table setup script | ✅ Implemented |
| Skills (`app/skills/`) — requirements, design, sandbox, provisioning, deployment, monitoring, optimization | 🚧 Stubs — `ALL_SKILLS` is empty |
| Context layer (`app/context/`) — Qdrant client, embeddings, indexers, retrievers, semantic memory | 🚧 Stubs |
| MCP wrappers (`app/mcp/`) — terraform-mcp-server, aws-mcp-server | 🚧 Stubs |
| Observability (`app/observability/`) — LangSmith tracing, AI cost tracking | 🚧 Stubs |
| Evals (`app/evals/`) — gpt-4o judge scoring agent outputs | 🚧 Stubs |
| Background tasks (`app/tasks/`) — CloudWatch poller, optimization engine | 🚧 Stubs |
| Tests (`tests/`) | 🚧 Empty |

> Until skills land, the app boots to the persona selector and phase UI, but the agent has no tools bound — the end-to-end flow is not yet functional. See [docs/tasks.md](docs/tasks.md) for who owns what.

---

## Prerequisites

- **Python 3.11+**
- **Poetry** (`pipx install poetry`)
- **Docker** — for running generated sandboxes (Phase 3)
- **Terraform CLI 1.9+** and **Node.js/npm** — only needed for real AWS provisioning (Phases 4–5)
- API keys: **OpenAI** (required), **LangSmith** (tracing), **Qdrant Cloud** (RAG) — free tiers work
- An **AWS account** — only for deploy/monitoring phases; local dev runs without one

## Setup

```bash
# 1. Clone and install
git clone <repo-url> && cd runwayai
poetry install

# 2. Configure environment
cp .env.example .env
#    then fill in: OPENAI_API_KEY (required),
#    LANGSMITH_API_KEY, QDRANT_URL, QDRANT_API_KEY
```

### Minimal local run (no AWS account)

Comment out `DYNAMO_CHECKPOINT_TABLE` in `.env` — the checkpointer then falls back to local SQLite (`.checkpoints.db`) / in-memory, and no AWS calls are made:

```bash
poetry run streamlit run app/main.py
```

Open http://localhost:8501, pick a persona, and start chatting.

### Full setup (AWS-backed)

```bash
# One-time: create DynamoDB tables (checkpoints, token events, AI costs, evals)
poetry run python scripts/setup_dynamo_tables.py

# One-time: seed RAG collections (once app/context/indexers scripts land)
# poetry run python scripts/ingest_reference_arches.py
# poetry run python scripts/ingest_policies.py

# One-time: MCP servers for provisioning (Phases 4–5)
npm install -g @hashicorp/terraform-mcp-server
# aws-mcp-server is Python-based — see docs/detailed-specs.md § MCP-2

poetry run streamlit run app/main.py
```

AWS credentials: in production the platform uses an **IAM instance profile** (no keys in env). For local dev, export `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` in your shell or `.env` — never commit them. Credentials for *your target account* (the one being provisioned) are supplied per-session in the UI and are never written to disk, database, or logs.

## Running Tests

```bash
poetry run pytest tests/unit          # fast, no external calls
poetry run pytest tests/integration   # hits real gpt-4o — costs tokens
```

---

## Project Structure

```
runwayai/
├── app/
│   ├── main.py                 Streamlit entry point — persona selector + phase router
│   ├── state.py                AgentState TypedDict + Phase constants
│   ├── persona.py              Persona enum (SA / PM / Vibecoder) + display helpers
│   ├── agents/
│   │   ├── orchestrator.py     create_react_agent(gpt-4o) + ALL_SKILLS registry
│   │   └── checkpointer.py     DynamoDB checkpointer with SQLite/memory fallback
│   ├── skills/                 agent @tool functions (requirements → optimization)
│   ├── context/                knowledge layer — Qdrant client + embeddings
│   │   ├── indexers/           ingestion pipelines (doc upload + offline seeding)
│   │   ├── retrievers/         retrieve(collection, query, topK, filter)
│   │   └── memory/             long-term semantic memory (preferences, patterns)
│   ├── observability/          LangSmith tracing + AI cost / token tracking
│   ├── evals/                  gpt-4o eval judge (run_eval)
│   ├── tasks/                  long-running asyncio loops (poller, optimizer)
│   ├── mcp/                    terraform-mcp-server + aws-mcp-server wrappers
│   ├── db/
│   │   ├── schemas.py          AppRequirements, AppDesign, InfraConfig (shared contracts)
│   │   └── dynamo.py           DynamoDB table definitions + CRUD helpers
│   └── ui/
│       ├── chat.py             chat input/message wrappers
│       ├── phase_views.py      one render_* function per phase
│       └── monitoring_panel.py metrics dashboard (App / Infra / AI Costs / Recs / Evals)
├── scripts/
│   └── setup_dynamo_tables.py  idempotent DynamoDB table creation
├── tests/                      unit + integration
├── docs/                       design docs, specs, task breakdown
└── .env.example                all required environment variables
```

## Tools & APIs Used

| Tool / API | Purpose |
|---|---|
| **OpenAI** `gpt-4o` | Orchestrator reasoning, design/code/HCL generation, eval judge |
| **OpenAI** `text-embedding-3-small` | Embeddings for all RAG collections (1536 dims) |
| **LangGraph / LangChain** | Agent loop, tool binding, approval-gate interrupts, checkpointing |
| **LangSmith** | Tracing every LLM call, tool invocation, and token count |
| **Streamlit** | Entire UI — chat, approval gates, monitoring dashboard |
| **Qdrant Cloud** | RAG: requirements docs, reference architectures, policies, user preferences, infra patterns |
| **AWS** (boto3) | DynamoDB, Pricing API, CloudWatch, Cost Explorer, ECR, EC2/ECS/Lambda |
| **hashicorp/terraform-mcp-server** | terraform init / validate / plan / apply / destroy |
| **awslabs aws-mcp-server** | CloudWatch polling, health checks, cost data |
| **LocalStack + Docker Compose** | Zero-cost local sandbox mocks (S3/DynamoDB/Secrets Manager) |

## Security Notes

- Platform AWS access via IAM instance profile — no hardcoded credentials anywhere
- User AWS credentials are session-scoped env vars injected into MCP subprocesses; cleared on session end
- Terraform state in S3 (SSE-S3, public access blocked) + DynamoDB lock table, workspace-isolated per session
- All generated HCL references Secrets Manager ARNs — never plaintext secrets

## Team

Built by a 4-person team — ownership, dependencies, and hand-offs are mapped in [docs/tasks.md](docs/tasks.md).

## Reflection Note

_To be written before submission — what worked, what didn't, key design decisions, and what we'd improve with more time (see [docs/tasks.md](docs/tasks.md) D-5)._
