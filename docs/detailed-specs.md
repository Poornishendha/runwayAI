# Agent Infrastructure SaaS — Design Document
**Date:** 2026-06-30  
**Project:** Group Project — Infra SaaS (Project 2)  
**Status:** In Progress — Steps appended as approved

---

## Step 0: Goal, Success Metrics, Level of Autonomy

### Goal

Build an Agentic Infrastructure SaaS where Solutions Architects, Product Managers, and Vibecoders describe project requirements in natural language, and the system designs an optimal AWS infrastructure stack, provisions it with explicit human approval, monitors it in real time, and surfaces actionable optimization recommendations — all through an interaction model tuned to each user persona.

---

### Target Personas & Interaction Design

**Solutions Architect**
- Needs: Full technical detail — raw Terraform HCL, VPC topology, IAM policy breakdown, CloudWatch metric queries
- Approval screens show: actual config diffs, resource ARNs, networking diagrams in ASCII, exact CLI commands
- Language: precise, terse, no hand-holding
- Example prompt: *"3-tier web app, t3.medium compute, RDS Postgres 13, us-east-1, $800/month budget"*

**Product Manager**
- Needs: Business impact language — cost in $/month, risk level (Low/Medium/High), timeline to deploy, before/after cost comparison
- Approval screens show: cost delta, plain-English description of what's changing and why, projected savings %
- No raw Terraform visible; configs exist behind a "View technical details" toggle
- Example prompt: *"We're launching a new analytics feature for 5,000 users next quarter"*

**Vibecoder**
- Needs: Opinionated defaults, guided flow, one-click actions, no infrastructure jargon
- Approval screens show: pre-selected recommended option with a single "Deploy this" button, plain English reasoning
- Example prompt: *"I'm building a RAG chatbot for my startup, maybe 100 users for now"*

---

### Success Metrics

| Metric | Target |
|---|---|
| First infra recommendation from NL input | < 45 seconds |
| Cost estimate accuracy vs AWS Pricing API | ± 20% |
| Configurations surfaced per recommendation | Exactly 3, ranked by cost / latency / scalability |
| Terraform plan generated post-selection | < 60 seconds |
| Infra live after terraform apply | < 10 minutes |
| Dashboard metric refresh from CloudWatch | Every 30 seconds |
| LLM token tracking variance vs actual OpenAI API `usage_metadata` | < 5% per-request |
| Optimization recommendations per monitoring cycle | ≥ 1 per 5-minute window |
| Full demo flow (NL → deployed → recommendation) | < 12 minutes |
| Persona-appropriate UI: SA sees HCL, PM sees cost delta, Vibecoder sees one button | All 3 personas demonstrable |

---

### Level of Autonomy: Level 1 — Human-in-the-Loop (Default)

**Every action requires explicit approval, regardless of cost impact or risk level.**

```
PHASE 1: REQUIREMENTS GATHERING  [Agent Autonomous — read + ask only]
  User shares NL + uploads requirement docs
  → Agent ingests docs into Qdrant
  → Agent conducts multi-turn clarification (one question at a time)
  → Agent extracts AppRequirements (app_type, tech_stack, load_profile, budget, ...)
  → PRESENT full requirements summary to user (persona-appropriate view)

  ▶ USER CONFIRMS requirements

PHASE 2: APPLICATION DESIGN  [Agent Autonomous — generate + present]
  Agent retrieves reference solutions from RAG
  → Agent designs full application (API spec, data models, infra derivation)
  → PRESENT complete AppDesign to user

  ▶ USER APPROVES design (or requests changes → agent re-designs)

PHASE 3: SANDBOX TESTING  [Agent Autonomous — local only, no cloud]
  Agent generates app code + Docker Compose (mock services, no real AWS)
  → PRESENT sandbox run instructions + sample requests to user
  → User runs sandbox locally and tests

  ▶ USER CLICKS "Ready to Deploy" when satisfied

PHASE 4: INFRASTRUCTURE SELECTION  [All Steps Gated]
  Agent derives 3 InfraConfig options from AppDesign
  → PRESENT 3 ranked configs (Cost-Optimized / Latency-Optimized / Balanced)

  ▶ USER SELECTS one config

  Agent generates Terraform HCL from selection
  → Agent runs terraform plan, streams output
  → PRESENT plan diff to user

  ▶ USER APPROVES terraform plan before apply

  Agent runs terraform apply, streams output
  → Health checks confirm infra live

PHASE 5: APPLICATION DEPLOYMENT  [All Steps Gated]
  Agent presents generated app code for review

  ▶ USER APPROVES app code before deploy

  Agent builds Docker image → pushes to ECR → deploys to provisioned infra
  → App health check confirms application live
  → NOTIFY user: live endpoint URL

PHASE 6: MONITORING + OPTIMIZATION  [Monitor Autonomous, Changes Gated]
  Agent polls CloudWatch + app metrics every 30s (read-only, no approval needed)
  Tracks: CPU/memory/latency/errors, AI token usage, infra + AI spend
  Detects: burn rate spikes, latency SLO breaches, budget threshold crossings

  Agent generates optimization recommendations every 5 minutes
  → PRESENT recommendation with projected savings to user

  ▶ USER APPROVES before any optimization change is applied

  Budget > 100%:
  → Agent ALERTS user immediately
  ▶ USER MUST APPROVE emergency scale-down
  → If no response: agent sends second alert only
     (never auto-acts without approval)
```

**Optional Trust Mode (per-session, opt-in):**
- User enables "Trust Mode" toggle in settings
- User sets a cost-impact threshold (default: $10/month)
- Actions below threshold auto-apply with a notification (no approval prompt)
- Actions above threshold still require explicit approval
- Trust Mode defaults OFF on every new session; revocable at any time

---

## Step 1: Functional Requirements

**End-to-end execution flow:**
```
Phase 1: REQUIREMENTS GATHERING
  User shares NL + uploads requirement docs
  Agent gathers ALL app + infra requirements via conversational clarification
  Output: complete AppRequirements spec confirmed by user

Phase 2: APPLICATION DESIGN
  Agent retrieves reference solutions, design docs from RAG
  Presents full application design (architecture, tech stack, API spec, data models)
  User approves or iterates design
  Output: approved AppDesign

Phase 3: SANDBOX TESTING
  Agent generates Docker Compose + app code from AppDesign
  User runs sandbox locally → tests the application
  User clicks "Ready to Deploy" when satisfied

Phase 4: INFRASTRUCTURE SELECTION + DEPLOYMENT
  Agent derives and LISTS infra options from AppDesign
  User SELECTS which infra config to deploy to
  Terraform provisions selected infra → app deployed to it
  Output: live application endpoint

Phase 5: MONITORING + RECOMMENDATIONS (in-app)
  Metrics monitored and shown inside the Streamlit app
  Optimization recommendations shown alongside metrics
  All within the same interface — no separate tool
```

> **Phase numbering note:** this 5-phase FR flow maps onto the 6 UI `Phase` constants in `app/state.py` — FR Phase 4 spans `INFRA_SELECT` + `DEPLOYMENT`; FR Phase 5 = `MONITORING` (matches Step 0 and summary.md's 6-phase flow).

---

### FR-1 [Priority 1]: Requirements Gathering — Conversational Multi-Turn Intake
*Agent gathers ALL application and infrastructure requirements before design begins. Nothing is assumed.*

- Entry point: `st.chat_input` for NL + `st.file_uploader(type=["pdf","md","txt"])` for requirement docs
- Uploaded docs: `PyPDFLoader` (PDFs) / `TextLoader` (MD/TXT) → `RecursiveCharacterTextSplitter(chunk_size=512, chunk_overlap=50)` → `OpenAIEmbeddings(text-embedding-3-small)` → Qdrant `user_requirements` (partitioned by `session_id`)
- Agent conducts **multi-turn clarification loop** — does not extract requirements in one shot:
  - Turn 1: user states intent → agent identifies gaps and asks one clarifying question at a time
  - Continues until all required fields are populated
  - Example gaps surfaced: "What database does your app need?", "Any compliance requirements (SOC2, HIPAA)?", "Expected concurrent users at peak?"
- Once all fields confirmed, agent outputs `AppRequirements` via `ChatOpenAI(gpt-4o).with_structured_output(AppRequirements)`:
  ```json
  {
    "app_type": "rag_pipeline | agentic_workflow | chat_application | web_app | ml_inference | data_pipeline | api_service",
    "description": "RAG chatbot over internal knowledge base",
    "tech_stack": { "language": "python", "framework": "fastapi",
                    "llm_provider": "openai", "vector_db": "qdrant", "database": "postgresql" },
    "api_endpoints": [
      {"path": "/query",  "method": "POST"},
      {"path": "/ingest", "method": "POST"},
      {"path": "/health", "method": "GET"}
    ],
    "external_dependencies": ["openai_api", "qdrant_cloud"],
    "load_profile": {"dau": 10000, "expected_rps": 12, "latency_slo_ms": 2000},
    "data_size_gb": 500,
    "compute_type": "CPU",
    "monthly_budget_usd": 800,
    "aws_region": "us-east-1",
    "compliance_requirements": ["SOC2"]
  }
  ```
- C5 sync eval: `AppRequirements` scored by `gpt-4o` judge before presented to user; re-gathers if score < 3
- Persona-adaptive confirmation: SA → full JSON review; PM → plain-English summary; Vibecoder → pre-filled card, one-click confirm

---

### FR-2 [Priority 2]: Application Design — RAG-Grounded Design Presentation
*Agent retrieves reference solutions and design docs from RAG, then presents a complete application design for user approval.*

- **RAG retrieval (parallel):**
  - `reference_architectures`: topK=3, filter `app_type == AppRequirements.app_type` → proven reference solutions
  - `user_requirements`: topK=10, filter `session_id` → full uploaded requirements context
  - `policies`: topK=10, filter `applicable_services` → compliance rules baked in from the start
  - `user_preferences`: topK=5, filter `user_id` → past decisions inform defaults
- `ChatOpenAI(gpt-4o)` generates `AppDesign` using retrieved context:
  - **Architecture section**: component diagram (ASCII), data flow, external integrations
  - **API layer**: each endpoint — path, method, request/response schema, auth
  - **Data layer**: database schema, ORM models (SQLAlchemy/Pydantic), migration strategy
  - **Integration layer**: clients per `external_dependencies` (OpenAI, Qdrant, RDS) with retry + timeout config
  - **Instrumentation spec**: `middleware.py` design — per-request metrics to emit to CloudWatch `{app_name}/AppMetrics`
  - **Infrastructure derivation table**: explicit mapping of each app design decision → AWS resource choice
    - FastAPI + uvicorn → EC2 ASG + ALB (not Lambda — cold start incompatible)
    - PostgreSQL/SQLAlchemy → RDS Postgres Multi-AZ
    - `compliance: SOC2` → RDS encryption, VPC private subnets, CloudTrail enabled
    - `vector_db: qdrant` → Qdrant Cloud external (no infra to provision)
- C5 async eval: AppDesign scored; warning badge if quality < 3.5
- Presented to user in Streamlit with full design doc — user approves or requests iteration
- Approved `AppDesign` upserted to Qdrant `reference_architectures` for future sessions

---

### FR-3 [Priority 3]: Sandbox Environment — Test Before You Deploy
*Agent generates a runnable local sandbox from the AppDesign so the user can test before committing to production infra.*

- `ChatOpenAI(gpt-4o)` generates complete app code + Docker Compose from `AppDesign`:
  - Full application scaffold (all modules match AppDesign spec)
  - `middleware.py` instrumentation included
  - `docker-compose.yml`: app container + local mock services (LocalStack for S3/DynamoDB, local Qdrant container)
  - `.env.example` with all required variables
- User runs sandbox: `docker compose up` (instructions shown in `st.code`)
- Streamlit shows: sandbox health status (`GET /health` → 200), local endpoint URL, mock request examples
- Sandbox is for **functional testing** only — no real AWS resources, no cost
- User tests the app against the design spec:
  - SA: can inspect API responses, check data flow, validate schema
  - PM: can see "it works — the chatbot answers questions"
  - Vibecoder: can try the endpoint directly from Streamlit (`st.button("Test it")` → sample request)
- `st.button("Ready to Deploy")` → sandbox phase complete → proceeds to infra selection

---

### FR-4 [Priority 4]: Infrastructure Selection + Production Deployment
*After sandbox approval, infra options are listed and user selects. Then app is deployed to that infra.*

- Agent derives 3 `InfraConfig` options from `AppDesign.infrastructure_derivation_table` + AWS Pricing API:
  - Config 1: Cost-Optimized — smallest viable instances, single AZ
  - Config 2: Latency-Optimized — larger instances, Multi-AZ, ElastiCache if needed
  - Config 3: Balanced — recommended middle ground
  - Each: itemized monthly cost, p95 latency estimate, scalability ceiling, 3-sentence trade-off
  - Policies RAG (topK=10) enforced — compliance constraints visible in each config
- User **selects** one config → Terraform HCL generated from selection:
  - `modules/vpc/`, `modules/compute/`, `modules/database/`, `modules/storage/`, `modules/iam/`, `modules/monitoring/`, `modules/secrets/`
  - All policy rules embedded (IMDSv2, encryption, required tags)
- `hashicorp/terraform-mcp-server`: `terraform_init` → `terraform_validate` → `terraform_plan` → **[GATE: user approves]** → `terraform_apply` (900s timeout)
- `awslabs/aws-mcp-server` health checks: EC2 `ok`, RDS `available`, ALB target `healthy`
- App deployment: Docker build → ECR push → deploy to provisioned infra (EC2 user data / ECS / Lambda)
- App health check: `GET /health` on ALB → HTTP 200 → "Application Live"
- Live endpoint URL shown in Streamlit; `InfraConfig` upserted to Qdrant `infra_patterns`

---

### FR-5 [Priority 5]: In-App Monitoring + Recommendations
*Once live, metrics are shown inside the Streamlit app alongside optimization recommendations. No separate tool.*

**App-first metrics (from `middleware.py` → CloudWatch `{app_name}/AppMetrics`):**
- `AppRequestLatencyMs` (p50/p95/p99), `RAGRetrievalLatencyMs`, `EmbeddingLatencyMs`, `LLMCallLatencyMs`
- `LLMInputTokens` / `LLMOutputTokens` per request, `CacheHitRate`, `AppErrorRate`, `ActiveSessions`

**Supporting infra metrics (from CloudWatch via `awslabs/aws-mcp-server`):**
- EC2: `CPUUtilization`, `MemoryUtilization` | RDS: `ReadLatency`, `DatabaseConnections` | ALB: `TargetResponseTime`, `HTTPCode_Target_5XX_Count`

**Token + cost tracking:**
- Every `ChatOpenAI` call: `response.usage_metadata` → DynamoDB `llm_token_events` + `ai_cost_events`
- External API calls: `httpx` middleware → DynamoDB `api_token_events`

**Anomaly detection (every 30s poll):**
- App latency > `latency_slo_ms` → `st.warning`
- LLM token burn > 2× 5-min baseline → `st.warning`
- 5xx rate > 5% → `st.error`
- Infra budget > 80% → `st.warning` | > 100% → `st.error`

**Optimization recommendations (every 5 min, `gpt-4o` over 30-min metric window):**
- Model downsizing, prompt compression, semantic cache, EC2 right-sizing, Reserved Instance opportunity
- Each with projected savings % and implementation steps
- Shown as approval-gated cards in the monitoring panel — user approves → delta Terraform apply

**Streamlit in-app layout (monitoring phase):**
```
┌────────────────────────────────────────────────────────────┐
│  st.tabs(["App Metrics", "Infra Metrics", "AI Costs",      │
│           "Recommendations", "Eval"])                       │
│                                                             │
│  App Metrics tab:                                           │
│    st.metric(latency_p95, delta=vs_5min_ago)               │
│    st.line_chart(request_volume_history)                    │
│    st.metric(cache_hit_rate) st.metric(active_sessions)    │
│                                                             │
│  Recommendations tab:                                       │
│    [Recommendation card] projected savings + st.button     │
│                                                             │
│  AI Costs tab:                                              │
│    st.metric(daily_ai_spend vs budget)                      │
│    st.bar_chart(cost_by_operation_type)                     │
└────────────────────────────────────────────────────────────┘
```

---

## Step 2: Non-Functional Requirements
1. LLM Evaluation Framework
2. Reliability & Fault Tolerance
3. AI Usage Cost Tracking
4. Security & Credential Handling

---

### NFR-1 [Priority 1]: LLM Evaluation Framework
*Every major agent output is scored before reaching the user — bad recommendations cost real money when acted on.*

**Eval dimensions and judges:**

| Agent Output | Evaluator | Scoring | Trigger Mode |
|---|---|---|---|
| NL param extraction | `gpt-4o` as judge | 5-point per extracted field: correct type, correct value range, no hallucinated params | Synchronous — blocks pipeline if avg score < 3; re-prompts user for missing context |
| Infra recommendation (3 configs) | `gpt-4o` as judge | 3 sub-scores (1–5): fits use_case + DAU constraints, cost estimate within AWS Pricing API range, trade-off summary accurate | Async — warning badge on recommendation card if avg score < 3.5 |
| Terraform HCL correctness | `terraform validate` (deterministic) | Binary pass/fail; tracked per config type (EC2 ASG, Lambda, RDS Multi-AZ) | Synchronous — blocks `terraform apply`; re-generates HCL with validation error injected into gpt-4o prompt |
| Optimization recommendation | `gpt-4o` as judge | 3 sub-scores (1–5): grounded in observed metric values, savings estimate arithmetically plausible, implementation steps actionable without ambiguity | Async — suppressed from UI if avg score < 3 |

**Eval judge prompt structure:**
```
System: You are a senior AWS solutions architect evaluating AI-generated infrastructure outputs.
        Be strict. Score 1 = wrong/harmful, 3 = acceptable, 5 = expert-level.
User:   Original input: [NL input or 30-min metric snapshot]
        Agent output:   [extraction JSON / recommendation config / HCL snippet / recommendation text]
        Return JSON: {"scores": {"dimension_1": N, ...}, "rationale": "...", "passed": true/false}
```

**Eval storage:** DynamoDB table `eval_events`
- Schema: `{eval_id (UUID), session_id, eval_type, model_evaluated, judge_model, scores (map), rationale, passed (bool), timestamp}`
- Partition key: `session_id`; sort key: `timestamp`
- Eval costs logged to `ai_cost_events` under `operation_type: eval_judge`

**Eval dashboard tab (SA persona default; PM/Vibecoder opt-in):**
- Pass rate per eval type over last 24 hours
- Last 5 failed evals with rationale for debugging
- HCL `terraform validate` success rate by config type

--- 

### NFR-2 [Priority 2]: Reliability & Fault Tolerance
*The monitoring loop runs continuously — silent failures destroy trust.*

**CloudWatch poll failures:**
- Exponential backoff retry: base 2s, max 3 retries; after 3 failures display staleness badge "Last updated 90s ago" — dashboard never crashes or shows stale data as fresh
- If no successful poll in > 120s: emit "Monitoring Interrupted" alert in notification panel

**DynamoDB token event writes:**
- On write failure: buffer in-process `collections.deque(maxlen=500)` for up to 60s; background retry thread flushes
- Persistent failure (> 60s): log to CloudWatch Logs `/infra-saas/token-events-dlq`; never silently drop token data

**Terraform operation resilience:**
- `terraform apply` hard timeout: 15 minutes enforced in `hashicorp/terraform-mcp-server` process config; on timeout surface "Apply timed out — destroy partial resources?" — never leave orphaned AWS resources
- Apply mid-failure: surface `terraform show` state diff, offer "Destroy partial resources" button before any retry

**Agent reasoning failures:**
- OpenAI API error or timeout: surface explicit error card with retry button; no silent empty recommendations
- `awslabs/aws-mcp-server` health check failure post-apply: never emit "Infrastructure Live" until all checks pass; surface per-resource status (EC2: ✓, RDS: ⏳, ALB: ✓)

---

### NFR-3 [Priority 3]: AI Usage Cost Tracking
*The agent must account for every AI dollar spent — a cost-monitoring SaaS that can't track its own AI spend is not credible.*

Track every AI API call made by the orchestrator and eval judge. Non-AI infra costs (EC2, DynamoDB WCU, CloudWatch API) are excluded from this NFR.

**AI cost sources tracked:**

| AI Cost Source | Tracking Method | Unit Cost |
|---|---|---|
| `gpt-4o` — requirements extraction | `response.usage_metadata` input/output tokens per call; tagged `operation_type: requirements` | $2.50/1M input, $10/1M output |
| `gpt-4o` — application design | Same extraction; tagged `operation_type: design` | $2.50/1M input, $10/1M output |
| `gpt-4o` — sandbox code generation | Same extraction; tagged `operation_type: sandbox` | $2.50/1M input, $10/1M output |
| `gpt-4o` — HCL generation | Same extraction; tagged `operation_type: hcl` | $2.50/1M input, $10/1M output |
| `gpt-4o` — recommendation engine | Same extraction; tagged `operation_type: recommendation` | $2.50/1M input, $10/1M output |
| `gpt-4o` — monitoring analysis | Same extraction; tagged `operation_type: monitoring_analysis` | $2.50/1M input, $10/1M output |
| `gpt-4o` — eval judge | Same extraction; tagged `operation_type: eval` | $2.50/1M input, $10/1M output |
| `text-embedding-3-small` — embeddings | Token count per embedding call | $0.02/1M tokens |

**Storage:** DynamoDB table `ai_cost_events`
- Schema: `{cost_id (UUID), session_id, operation_type, model, input_tokens, output_tokens, cost_usd, prompt_hash, timestamp}`
- Partition key: `session_id`; sort key: `timestamp`

**AI cost budget:**
- Configurable daily AI spend budget (default: $10/day)
- Alert at 80% of daily AI budget → in-dashboard warning
- Alert at 100% → "AI budget exceeded" notification; agent pauses non-critical AI calls (monitoring analysis, async evals); critical path calls (NL extraction, HCL generation) continue

**AI cost dashboard panel:**
- Real-time cost breakdown by `operation_type`: NL extraction vs HCL generation vs recommendation vs monitoring analysis vs eval judge
- Per-model cost split: `gpt-4o` vs `text-embedding-3-small`
- Hourly AI burn rate chart (last 24 hours)
- Projected daily AI total vs daily budget
- Per-session AI cost: total AI spend to serve each user session
- Prompt-to-completion token ratio per operation type (flags prompt compression opportunities)

---



### NFR-4 [Priority 4]: Security & Credential Handling
*Non-negotiable — real AWS accounts and API keys are at stake.*

**Platform credentials (SaaS app's own AWS access):**
- IAM instance profile on the EC2 host running the backend; no hardcoded credentials anywhere in code
- OpenAI API key stored in AWS Secrets Manager at path `infra-saas/openai-api-key`; fetched once via `boto3` `get_secret_value` at startup, not per-request

**User credentials (for provisioning user's target infra):**
- Accepted as session-scoped env vars (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`) injected into `hashicorp/terraform-mcp-server` subprocess at runtime
- Never written to disk, database, or logs; cleared from process memory on session end
- Cross-account provisioning: AWS STS `assume_role` via `awslabs/aws-mcp-server`; session token TTL 1 hour max

**Terraform state:**
- S3 backend with SSE-S3 encryption; bucket policy blocks public access
- DynamoDB lock table `terraform-state-locks` prevents concurrent applies per workspace
- Workspace naming: `{session_id}-{stack_name}` isolates state per user deployment

**Generated HCL:**
- All API keys in generated configs reference AWS Secrets Manager ARNs, never plaintext values
- IAM roles scoped least-privilege: EC2 role limited to required S3 buckets and CloudWatch log groups only

---

## Step 3: Core Components

### Technology Stack

| Layer | Technology | Role |
|---|---|---|
| Agent Framework | LangGraph `langgraph` + LangChain `langchain` + `langchain_openai` | Agent creation, tool use, phase state machine, skill toolkits |
| Agent Creation | LangGraph `create_react_agent` (shallow) + custom `StateGraph` (deep multi-agent) | Standard single-agent tasks; deep multi-step reasoning subgraphs |
| LLM — Orchestrator | `ChatOpenAI(model="gpt-4o")` | NL extraction, HCL generation, recommendations, monitoring analysis |
| LLM — Eval Judge | `ChatOpenAI(model="gpt-4o")` with structured output | Scores all agent outputs via LLM-as-judge |
| Short-Term Memory | LangGraph `MemorySaver` (in-process checkpointer) | Within-session message history and phase state |
| Long-Term Memory | LangGraph `DynamoDBSaver` checkpointer + Qdrant semantic memory | Cross-session preferences, past deployments, reusable infra patterns |
| Observability | LangSmith (`langsmith` SDK, `LANGCHAIN_TRACING_V2=true`) | Traces every LLM call, tool invocation, token usage, latency |
| Vector DB | Qdrant (`qdrant-client`) on Qdrant Cloud free tier | Semantic prompt cache + long-term infra pattern library |
| Embeddings | `OpenAIEmbeddings(model="text-embedding-3-small")` (1536 dims) | Embeds prompts for Qdrant cache + pattern retrieval |
| Dashboard UI | Streamlit | Persona-adaptive interface, approval gates, real-time metric views |
| IaC Execution | `hashicorp/terraform-mcp-server` MCP | `terraform init/validate/plan/apply/destroy` |
| AWS Operations | `awslabs/aws-mcp-server` MCP | CloudWatch polling, health checks, Cost Explorer |
| Cloud Provider | AWS `boto3` | EC2, RDS, S3, DynamoDB, Secrets Manager, Pricing API |
| Dependency Mgmt | Poetry (`pyproject.toml` + `poetry.lock`) | All Python deps, virtualenv, reproducible installs |
| CLI Tool Installer | pipx | `awscli`, `pre-commit`, `ruff`; Terraform via HashiCorp `.deb`/`.zip` |

---

### C1: Orchestrator Agent
*Brain of the system — drives all four phases via LangGraph state machine and LangChain tool use.*

**Technology:** LangGraph `StateGraph` + LangChain `ChatOpenAI(model="gpt-4o")` + LangChain `@tool` decorators

**LangGraph `StateGraph` phase nodes:**
```
AgentState (TypedDict):
  session_id, persona, nl_input, extracted_params,
  recommendations, selected_config, hcl_files,
  terraform_plan, infra_resources, metrics_snapshot,
  pending_recommendation, phase, messages (LangChain message history)

Nodes (each = Python function receiving AgentState):
  awaiting_input → extracting_params → awaiting_param_confirmation
  → generating_recommendation → awaiting_config_selection
  → generating_hcl → awaiting_plan_approval → provisioning
  → monitoring  ←──────────────────────────────────────┐
  → awaiting_rec_approval → applying_recommendation ───┘

Edges: conditional edges check AgentState.phase;
       human-in-the-loop nodes use LangGraph interrupt()
       to pause graph execution until Streamlit button clicked
```

**LangChain `@tool` registry (bound to `ChatOpenAI`):**

| Tool | Delegates To | Purpose |
|---|---|---|
| `extract_requirements(nl_text)` | C2 | NL → structured JSON params |
| `query_aws_pricing(params)` | C2 + `boto3` | Fetch costs from AWS Pricing API |
| `generate_recommendations(params, costs)` | C2 | Produce 3 ranked configs |
| `generate_hcl(config)` | C3 | Generate Terraform HCL across 7 modules |
| `run_terraform(op, workspace)` | C3 → `hashicorp/terraform-mcp-server` | Execute terraform validate/plan/apply/destroy |
| `check_infra_health(resources)` | C3 → `awslabs/aws-mcp-server` | Post-deploy health verification |
| `get_cloudwatch_metrics(resources)` | C4 → `awslabs/aws-mcp-server` | Pull 30s CloudWatch snapshot |
| `generate_optimization(metrics)` | C4 | Produce recommendation from 30-min metric window |
| `run_eval(output, eval_type)` | C5 | Score output via `gpt-4o` judge |
| `track_ai_cost(usage, op_type)` | C5 | Log token usage to DynamoDB `ai_cost_events` |
| `query_semantic_cache(prompt)` | C7: Qdrant | Check cache before any LLM call *(stretch — P2-9)* |
| `store_semantic_cache(prompt, response)` | C7: Qdrant | Store response post-call |

**Approval gate:** LangGraph `interrupt()` suspends graph at human-in-the-loop nodes; Streamlit `st.button("Approve")` click resumes graph via `graph.invoke(Command(resume=True), config)` — no polling needed.

---

### C2: Infra Design Engine
*Converts NL requirements into 3 priced, ranked AWS infrastructure configurations.*

**Technology:** `ChatOpenAI(model="gpt-4o")` structured output + `boto3` `pricing.get_products`

**Sub-component A — NL Extractor:**
- Input: raw NL string
- Output: validated JSON `{use_case, dau, expected_rps, latency_slo_ms, data_size_gb, compute_type, monthly_budget_usd, aws_region, llm_calls_per_request}`
- Missing optional fields filled with persona-appropriate defaults (SA: prompts for each; Vibecoder: silent defaults)
- Sync eval (C5): scored before confirmation shown; re-extracts if avg field score < 3

**Sub-component B — Recommendation Generator:**
- `boto3` `pricing.get_products` calls: EC2 (filter `instanceType`, `location`, `operatingSystem=Linux`, `tenancy=Shared`), RDS (filter `instanceType`, `databaseEngine`, `deploymentOption`), ElastiCache (`cacheNodeType`), ALB ($0.008/LCU-hour fixed)
- LLM cost: OpenAI pricing table hardcoded, refreshed monthly in config
- Output: 3 ranked configs (Cost-Optimized / Latency-Optimized / Balanced) — each with itemized monthly cost, p95 latency estimate, scalability ceiling, 3-sentence trade-off
- Async eval (C5): warning badge if avg recommendation score < 3.5
- Persona adapter: SA → full resource table | PM → cost comparison + risk badge | Vibecoder → single pre-selected card with one CTA

---

### C3: Provisioning Engine
*Generates Terraform HCL and executes against real AWS via MCP servers with approval gates at every step.*

**Technology:** `ChatOpenAI(model="gpt-4o")` (HCL generation) + `hashicorp/terraform-mcp-server` + `awslabs/aws-mcp-server`

**Sub-component A — HCL Generator:**
- Input: user-selected config object from C2
- Uses cached skeleton templates (~60% token reduction); gpt-4o fills resource-specific values
- 7 modules generated: `vpc` (CIDR `10.0.0.0/16`, 2 public + 2 private subnets, IGW, NAT GW), `compute` (EC2 ASG with launch template OR Lambda + function URL), `database` (RDS Multi-AZ OR DynamoDB with autoscaling), `storage` (S3 + versioning + Intelligent-Tiering lifecycle), `iam` (least-privilege instance profile), `monitoring` (CloudWatch log groups + alarms + SNS topic), `secrets` (Secrets Manager placeholders)
- S3 backend + workspace `{session_id}-{stack_name}` auto-injected into `provider.tf`
- Sync eval: `terraform_validate` via `hashicorp/terraform-mcp-server`; fail → error injected into gpt-4o prompt → regenerate (max 2 retries)

**Sub-component B — Terraform Executor (`hashicorp/terraform-mcp-server`):**
```
terraform_init → terraform_validate → stream terraform_plan via SSE
▶ AWAITING_PLAN_APPROVAL
terraform_apply (15-min hard timeout) → stream stdout/stderr line-by-line
```
- Timeout or mid-apply failure: surface `terraform show` state diff + "Destroy partial resources?" — never leave orphaned AWS resources

**Sub-component C — Health Checker (`awslabs/aws-mcp-server`):**
- 10s polling loop, max 60 attempts post-apply
- Checks: EC2 `describe_instance_status` → `ok`, RDS `describe_db_instances` → `available`, ALB `describe_target_health` → all targets `healthy`, IAM `simulate_principal_policy` → required actions allowed
- "Infrastructure Live" status emitted (Streamlit `st.status`) only when all 4 pass; per-resource status shown throughout

---

### C4: Monitoring & Token Tracking Agent
*Continuous async loop — polls CloudWatch, intercepts token usage, detects anomalies, generates optimization recommendations.*

**Technology:** Python `asyncio` + `awslabs/aws-mcp-server` + `boto3` DynamoDB + `httpx` middleware

**Sub-component A — CloudWatch Poller (`asyncio.create_task`, 30s interval):**
- `awslabs/aws-mcp-server` `cloudwatch_get_metric_statistics`
- Metrics: EC2 `CPUUtilization`/`MemoryUtilization`/`NetworkIn`/`NetworkOut`, RDS `DatabaseConnections`/`ReadLatency`/`WriteLatency`, ALB `TargetResponseTime`/`HTTPCode_Target_5XX_Count`/`RequestCount`, Lambda `Duration`/`Errors`/`Throttles`
- Updates `AgentState.metrics_snapshot`; Streamlit `st_autorefresh(30s)` rerun renders the latest snapshot
- `boto3` `ce.get_cost_and_usage` hourly for actual infra spend vs `monthly_budget_usd`

**Sub-component B — Token Interceptor:**
- Wraps every `ChatOpenAI` invocation: extracts `response.usage_metadata` `input_tokens` + `output_tokens` + `model` on every call → emits to C5 AI Cost Tracker with `operation_type` from orchestrator context
- `httpx.AsyncClient` middleware: intercepts external API calls, reads token headers (`x-ratelimit-used-tokens`), writes to DynamoDB `api_token_events` `{event_id, session_id, service, endpoint, tokens_sent, tokens_received, cost_usd, timestamp}` with 30-day TTL

**Sub-component C — Anomaly Detector (inline, after each poll):**
- 5-min rolling baseline per metric maintained in-process dict
- Triggers: LLM token burn > 2× baseline, API token burn > 2× baseline, p95 latency > `latency_slo_ms`, 5xx rate > 5% over 5-min window, projected infra spend > 80% (`WARN`) or > 100% (`CRITICAL`)
- All alerts surfaced via `st.warning` / `st.error` in the sidebar; require user acknowledgement

**Sub-component D — Optimization Engine (`asyncio.create_task`, 5-min interval):**
- Queries DynamoDB `llm_token_events` + `api_token_events` for last 30-min window (scoped to `session_id`)
- `gpt-4o` generates recommendation: model downsizing, prompt compression, ElastiCache Redis semantic cache, EC2 right-sizing, Reserved Instance opportunity
- Each recommendation: description, projected savings %, implementation steps, delta HCL change
- Async eval (C5): suppressed from UI if avg score < 3
- On user approval: orchestrator (C1) invokes `run_terraform(apply)` with delta HCL

---

### C5: AI Observability Layer
*Scores all agent outputs before they reach users; tracks every AI dollar spent by operation type.*

**Technology:** `ChatOpenAI(model="gpt-4o")` (eval judge) + `boto3` DynamoDB

**Sub-component A — Eval Engine:**
- Sync evals (block pipeline): NL extraction (score < 3 → re-extract), HCL (`terraform validate` fail → regenerate)
- Async evals (background): infra recommendation (badge if avg < 3.5), optimization recommendation (suppress if avg < 3)
- Judge prompt returns structured JSON `{scores: {dim_1: N, ...}, rationale: "...", passed: bool}`
- Writes to DynamoDB `eval_events`: `{eval_id, session_id, eval_type, model_evaluated, judge_model, scores, rationale, passed, timestamp}`
- Eval token usage forwarded to Sub-component B with `operation_type: eval_judge`

**Sub-component B — AI Cost Tracker:**
- Receives `(usage: {input_tokens, output_tokens, model}, operation_type, session_id)` from C4 token interceptor and C5-A eval engine
- Cost computation:
  - `gpt-4o`: `(input × $2.50 + output × $10.00) / 1_000_000`
  - `text-embedding-3-small`: `tokens × $0.02 / 1_000_000`
- Writes to DynamoDB `ai_cost_events`: `{cost_id, session_id, operation_type, model, input_tokens, output_tokens, cost_usd, prompt_hash, timestamp}`
- Running daily total in-process; at 100% of daily AI budget: signals orchestrator to pause `monitoring_analysis` + async evals; NL extraction + HCL generation continue uninterrupted

---

### C6: Dashboard & API Server
*Exposes orchestrator state via persona-adaptive UI; bridges frontend approval actions to orchestrator gates.*

**Technology:** Streamlit (single process — final decision)

> **Superseded:** the FastAPI + React + WebSocket design below is retained for reference only. The implemented frontend is Streamlit — see the "Frontend: Streamlit" subsection at the end of C6.

**FastAPI REST endpoints:**

| Method | Path | Triggers |
|---|---|---|
| `POST` | `/session/start` | Creates session, sets persona, returns `session_id` |
| `POST` | `/session/{id}/requirements` | C2 NL extraction |
| `GET` | `/session/{id}/recommendations` | Returns 3 configs (persona-formatted) |
| `POST` | `/session/{id}/select/{config_n}` | C3 HCL generation |
| `POST` | `/session/{id}/approve-plan` | C3 `terraform apply` |
| `POST` | `/session/{id}/approve-recommendation/{rec_id}` | C3 delta apply |
| `GET` | `/session/{id}/metrics` | Latest CloudWatch snapshot |
| `GET` | `/session/{id}/ai-costs` | `ai_cost_events` for session |
| `GET` | `/session/{id}/evals` | `eval_events` for session |

**WebSocket** `ws://backend/ws/{session_id}`: server-push for metric updates, alerts, phase transitions, approval requests

**React frontend layout:**
```
┌─────────────────────────────────────────────────────┐
│  Persona selector (first load)                       │
│  [ Solutions Architect ]  [ Product Manager ]  [ Vibecoder ] │
└─────────────────────────────────────────────────────┘
                    ↓ on select
┌──────────────────┬──────────────────────────────────┐
│  CHAT PANEL      │  MAIN PANEL                      │
│                  │                                  │
│  NL input        │  Phase view (switches per state):│
│  Param confirm   │  • Config comparison cards       │
│  Status stream   │  • Terraform plan diff viewer    │
│  Alert inbox     │  • Real-time metrics (Recharts)  │
│                  │  • Recommendation approval cards │
│                  │  • AI cost breakdown panel       │
│                  │  • Eval tab (SA default)         │
└──────────────────┴──────────────────────────────────┘
```

**Frontend: Streamlit (replaces React/FastAPI/WebSocket)**
- `st.session_state` holds `session_id`, `persona`, `phase`, `agent_thread_id`, metric snapshots
- `st.chat_input` / `st.chat_message` for NL input and agent responses
- `st_autorefresh(interval=30000)` drives 30s metric refresh — no WebSocket needed
- `st.button("Approve")` → `graph.invoke(Command(resume=True), config)` for LangGraph interrupt resume
- `st.metric` + `st.line_chart` for CloudWatch data; `st.code` for Terraform plan diffs
- `st.tabs(["Monitoring", "AI Costs", "Evals", "Recommendations"])` for panel switching
- Persona rendering: `st.session_state.persona` gate controls which widgets render per view

**Persona rendering rules:**
- **SA**: `st.code(terraform_plan, language="hcl")`, raw metric values, p50/p95/p99 columns, Evals tab visible
- **PM**: `st.metric` cost cards with delta arrows, risk badge via `st.badge`, plain-English status text, Evals tab opt-in
- **Vibecoder**: Single `st.button("Deploy this")`, `st.progress` bar, costs as `"$4.13 today"` string, no HCL visible

---

## Step 4: APIs and MCP Servers

---

### MCP Servers

#### MCP-1: `hashicorp/terraform-mcp-server`
*Executes all Terraform operations; owns the IaC lifecycle.*

- **Repo:** `github.com/hashicorp/terraform-mcp-server`
- **Install:** `npm install -g @hashicorp/terraform-mcp-server` (invoked as subprocess by LangChain tool)
- **Auth:** AWS credentials injected as env vars (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`) into the server process at session start; never stored

**Tools used:**

| Tool | When Called | Key Params |
|---|---|---|
| `terraform_init` | After HCL written to disk | `working_dir`, `backend_config` (S3 bucket + DynamoDB lock table) |
| `terraform_validate` | After `terraform_init`; sync eval gate | `working_dir` |
| `terraform_plan` | After validate passes; streamed to `st.code` | `working_dir`, `out=plan.tfplan` |
| `terraform_apply` | After user clicks `st.button("Approve Plan")` | `working_dir`, `plan_file=plan.tfplan`, timeout=900s |
| `terraform_show` | On partial apply failure | `working_dir`, `plan_file` |
| `terraform_destroy` | User clicks "Destroy" or budget overrun gate | `working_dir`, `auto_approve=False` |

**State backend config injected into `provider.tf`:**
```hcl
terraform {
  backend "s3" {
    bucket         = "infra-saas-tfstate-{session_id}"
    key            = "{stack_name}/terraform.tfstate"
    region         = var.aws_region
    dynamodb_table = "terraform-state-locks"
    encrypt        = true
  }
}
```

---

#### MCP-2: `awslabs/aws-mcp-server`
*Handles all AWS API operations post-deploy — monitoring, health checks, cost data.*

- **Repo:** `github.com/awslabs/mcp` (AWS Labs MCP monorepo)
- **Install:** `pip install awslabs-mcp-server` (Python-based, invoked via LangChain MCP tool adapter)
- **Auth:** IAM instance profile on the SaaS EC2 host; cross-account via STS `AssumeRole` response credentials injected per-session

**Tools used:**

| Tool | When Called | Key Params |
|---|---|---|
| `cloudwatch_get_metric_statistics` | Every 30s by C4 poller | `Namespace`, `MetricName`, `Dimensions`, `Period=30`, `Statistics=["Average","p95"]` |
| `cloudwatch_describe_alarms` | On alert fetch | `AlarmNamePrefix="infra-saas-{session_id}"` |
| `ec2_describe_instance_status` | Post-apply health check | `InstanceIds` |
| `rds_describe_db_instances` | Post-apply health check | `DBInstanceIdentifier` |
| `elbv2_describe_target_health` | Post-apply health check | `TargetGroupArn` |
| `iam_simulate_principal_policy` | Post-apply IAM verification | `PolicySourceArn`, `ActionNames` |
| `ce_get_cost_and_usage` | Hourly budget burn check | `TimePeriod`, `Granularity=HOURLY`, `Filter` by session tag |
| `sts_assume_role` | Cross-account provisioning | `RoleArn`, `RoleSessionName`, `DurationSeconds=3600` |

**CloudWatch metrics polled per resource type:**
```
EC2:      CPUUtilization, MemoryUtilization, NetworkIn, NetworkOut
RDS:      DatabaseConnections, ReadLatency, WriteLatency, FreeStorageSpace
ALB:      TargetResponseTime, HTTPCode_Target_5XX_Count, RequestCount
Lambda:   Duration, Errors, Throttles, ConcurrentExecutions
```

---

### External APIs

#### API-1: OpenAI API
*LLM backbone for all reasoning and embeddings.*

- **SDK:** `openai` Python SDK + `langchain_openai`
- **Auth:** `OPENAI_API_KEY` from AWS Secrets Manager `infra-saas/openai-api-key` at startup
- **Rate limits:** `gpt-4o` — 30,000 RPM, 150M TPM (Tier 2); `text-embedding-3-small` — 5,000 RPM

**Models and usage:**

| Model | LangChain Class | Used For | Avg tokens/call |
|---|---|---|---|
| `gpt-4o` | `ChatOpenAI(model="gpt-4o", temperature=0)` | NL extraction, HCL generation, recommendations, monitoring analysis | 2,000–8,000 |
| `gpt-4o` | `ChatOpenAI(model="gpt-4o", temperature=0)` with `.with_structured_output()` | Eval judge — structured JSON scoring | 1,000–3,000 |
| `text-embedding-3-small` | `OpenAIEmbeddings(model="text-embedding-3-small")` | Qdrant prompt embedding (1536 dims) | N/A |

**Token cost tracking:** every `ChatOpenAI` response exposes `response.usage_metadata.input_tokens` + `output_tokens`; intercepted by C4 token middleware → logged to DynamoDB `ai_cost_events` with `operation_type` tag

**Pricing (hardcoded, refreshed monthly):**
- `gpt-4o`: $2.50/1M input, $10.00/1M output
- `text-embedding-3-small`: $0.02/1M tokens

---

#### API-2: AWS Pricing API
*Fetches on-demand instance pricing for infra cost estimation in C2.*

- **SDK:** `boto3` `pricing` client (must use `us-east-1` region — only region where Pricing API is available)
- **Auth:** IAM instance profile with `pricing:GetProducts` permission
- **Endpoint:** `https://api.pricing.us-east-1.amazonaws.com`
- **Method:** `pricing.get_products(ServiceCode, Filters, FormatVersion="aws_v1", MaxResults=100)`
- **Called by:** C2 Infra Design Engine Sub-component B on every recommendation request
- **Cost:** Free

**Filter patterns:**
```python
# EC2 example
pricing.get_products(
    ServiceCode="AmazonEC2",
    Filters=[
        {"Type": "TERM_MATCH", "Field": "instanceType",    "Value": "m5.xlarge"},
        {"Type": "TERM_MATCH", "Field": "location",        "Value": "US East (N. Virginia)"},
        {"Type": "TERM_MATCH", "Field": "operatingSystem", "Value": "Linux"},
        {"Type": "TERM_MATCH", "Field": "tenancy",         "Value": "Shared"},
        {"Type": "TERM_MATCH", "Field": "capacitystatus",  "Value": "Used"},
    ]
)
# RDS, ElastiCache follow same pattern with ServiceCode="AmazonRDS" / "AmazonElastiCache"
```

---

#### API-3: LangSmith API
*Observability — traces every LangChain/LangGraph call automatically.*

- **SDK:** `langsmith` Python SDK (auto-instrumented via env vars)
- **Auth:** `LANGCHAIN_API_KEY` from AWS Secrets Manager `infra-saas/langsmith-api-key`
- **Endpoint:** `https://api.smith.langchain.com`
- **Activation:** set `LANGCHAIN_TRACING_V2=true`, `LANGCHAIN_PROJECT="infra-saas"` at process start — zero code changes required
- **What's traced automatically:** every `ChatOpenAI` call (input, output, token counts, latency), every `@tool` invocation, every LangGraph node transition, every `create_react_agent` step
- **What's added manually:** `@traceable` decorator on C4 optimization engine and C5 eval engine for custom span metadata (`session_id`, `operation_type`, `eval_score`)
- **Cost:** Free tier — 5,000 traces/month; paid at $0.005/trace beyond that

---

#### API-4: Qdrant Cloud API
*Vector storage for semantic prompt cache and long-term infra pattern library.*

- **SDK:** `qdrant-client` Python SDK
- **Auth:** `QDRANT_API_KEY` + `QDRANT_URL` from AWS Secrets Manager `infra-saas/qdrant-credentials`
- **Deployment:** Qdrant Cloud free tier (1 cluster, 1GB storage, 1M vectors)

**Collections:**

| Collection | Vector Dims | Distance | Purpose | TTL |
|---|---|---|---|---|
| `user_requirements` | 1536 | Cosine | Uploaded PRDs/specs, chunked 512/50; topK=10, filter `session_id` | Session-scoped |
| `reference_architectures` | 1536 | Cosine | AWS reference patterns per `app_type`; topK=3, filter `app_type` | No TTL |
| `policies` | 1536 | Cosine | Security/compliance/cost/tagging rules (atomic, unchunked); topK=10, filter `applicable_services` | No TTL |
| `infra_patterns` | 1536 | Cosine | Long-term store of successful infra configs; seeded into C2 recommendation context; topK=3 | No TTL — grows over time |
| `user_preferences` | 1536 | Cosine | Persona-specific preferences from past sessions; retrieved at session start; topK=5 | 90-day sliding TTL |
| `prompt_semantic_cache` *(stretch — tasks P2-9)* | 1536 | Cosine | Cache LLM responses by prompt embedding; hit threshold cosine similarity ≥ 0.95, topK=1 | 24h via `expires_at` payload field filtered on query |

**Cache lookup flow (before every `gpt-4o` call):**
```python
query_vec = OpenAIEmbeddings().embed_query(prompt)
hits = qdrant.search("prompt_semantic_cache", query_vec, limit=1, score_threshold=0.95)
if hits:
    return hits[0].payload["cached_response"]   # skip LLM call
else:
    response = ChatOpenAI("gpt-4o").invoke(prompt)
    qdrant.upsert("prompt_semantic_cache", points=[
        PointStruct(id=uuid4(), vector=query_vec,
                    payload={"cached_response": response, "expires_at": now+86400})
    ])
    return response
```

---

#### API-5: AWS DynamoDB API
*Persistent storage for all token events, eval results, AI cost records, and long-term agent memory.*

- **SDK:** `boto3` `dynamodb` resource
- **Auth:** IAM instance profile with `dynamodb:PutItem`, `dynamodb:Query`, `dynamodb:GetItem` on specific table ARNs only

**Tables:**

| Table | Partition Key | Sort Key | TTL Field | Purpose |
|---|---|---|---|---|
| `llm_token_events` | `session_id` | `timestamp` | `ttl` (30 days) | LLM token usage per request |
| `api_token_events` | `session_id` | `timestamp` | `ttl` (30 days) | External API token usage |
| `ai_cost_events` | `session_id` | `timestamp` | — | AI spend per operation type |
| `eval_events` | `session_id` | `timestamp` | — | Eval scores and rationale |
| `langgraph-checkpoints` | `thread_id` | `checkpoint_id` | — | LangGraph `DynamoDBSaver` checkpoints — session resume + cross-session memory |
| `eval_events` | `session_id` | `timestamp` | — | Eval scores and rationale (also listed above) |
| `terraform-state-locks` | `LockID` | — | — | Terraform S3 backend lock table |

---

## Step 5: High-Level Agentic Architecture Design

---

### 5.1 System Architecture Overview

```
┌──────────────────────────────────────────────────────────────────────────┐
│                         STREAMLIT FRONTEND                                │
│  st.chat_input │ st.button (approval gates) │ st.metric / st.line_chart  │
│  st_autorefresh(30s) │ st.tabs │ st.session_state                        │
└─────────────────────────────┬────────────────────────────────────────────┘
                               │  LangGraph graph.invoke() / Command(resume)
                               ▼
┌──────────────────────────────────────────────────────────────────────────┐
│                      C1: ORCHESTRATOR AGENT                               │
│         LangGraph StateGraph  +  create_react_agent(gpt-4o)              │
│                                                                           │
│  ┌─────────────────┐  ┌──────────────────┐  ┌────────────────────────┐  │
│  │  SHORT-TERM MEM │  │  LONG-TERM MEM   │  │  OBSERVABILITY         │  │
│  │  MemorySaver    │  │  DynamoDBSaver   │  │  LangSmith             │  │
│  │  (AgentState)   │  │  + Qdrant Cloud  │  │  LANGCHAIN_TRACING=on  │  │
│  └─────────────────┘  └──────────────────┘  └────────────────────────┘  │
│                                                                           │
│  Skill Toolkits bound to gpt-4o:                                         │
│  [InfraDesignSkills] [ProvisioningSkills] [MonitoringSkills]             │
│  [ObservabilitySkills] [terraform-mcp tools] [aws-mcp tools]            │
└───────┬─────────────┬───────────────┬─────────────────┬──────────────────┘
        │             │               │                 │
        ▼             ▼               ▼                 ▼
┌───────────┐  ┌───────────┐  ┌────────────┐  ┌──────────────────┐
│    C2     │  │    C3     │  │     C4     │  │       C5         │
│  Infra    │  │ Provision │  │ Monitoring │  │  AI Observ.      │
│  Design   │  │  Engine   │  │  + Token   │  │  Eval Engine     │
│  Engine   │  │           │  │  Tracking  │  │  AI Cost Tracker │
└─────┬─────┘  └─────┬─────┘  └─────┬──────┘  └────────┬─────────┘
      │               │              │                   │
      │        ┌──────┴──────┐  ┌───┴────────┐    ┌────┴────────┐
      │        │  MCP-1      │  │  MCP-2     │    │  C7: Qdrant │
      │        │ terraform   │  │  aws-mcp   │    │  - cache    │
      │        │ -mcp-server │  │  -server   │    │  - patterns │
      │        └──────┬──────┘  └───┬────────┘    │  - prefs    │
      │               │             │              └─────────────┘
      ▼               ▼             ▼
  AWS Pricing     AWS IaC       AWS CloudWatch
  API             Resources     / Cost Explorer
  (boto3)         (EC2,RDS,S3)  (awslabs/aws-mcp)
```

---

### 5.2 Skills Architecture

Each skill is a LangChain `@tool` with a typed Pydantic `args_schema`. Skills are grouped into `BaseToolkit` subclasses and all bound to the `create_react_agent` at startup.

```
InfraDesignSkills (BaseToolkit)
  ├── extract_requirements(nl_text: str) → InfraParams
  ├── query_aws_pricing(params: InfraParams) → PricingResult
  └── generate_recommendations(params, pricing) → List[InfraConfig]

ProvisioningSkills (BaseToolkit)
  └── generate_hcl(config: InfraConfig) → HCLFiles
      (terraform tools come from MCPToolkit below)

MonitoringSkills (BaseToolkit)
  ├── detect_anomaly(metrics: MetricsSnapshot) → List[Alert]
  └── generate_optimization(metrics: MetricsWindow) → Recommendation

ObservabilitySkills (BaseToolkit)
  ├── run_eval(output: str, eval_type: EvalType) → EvalResult
  ├── track_ai_cost(usage: TokenUsage, op_type: str) → None
  ├── query_semantic_cache(prompt: str) → Optional[str]
  └── store_semantic_cache(prompt: str, response: str) → None

MCPToolkit("hashicorp/terraform-mcp-server")   → terraform_init, validate, plan, apply, show, destroy
MCPToolkit("awslabs/aws-mcp-server")           → cloudwatch_*, ec2_*, rds_*, elbv2_*, iam_*, ce_*, sts_*

# Agent creation
orchestrator = create_react_agent(
    model=ChatOpenAI(model="gpt-4o", temperature=0),
    tools=all_skills + terraform_mcp_tools + aws_mcp_tools,
    checkpointer=CompositeCheckpointer(
        short_term=MemorySaver(),
        long_term=DynamoDBSaver(table="langgraph-checkpoints")
    )
)
```

---

### 5.3 Agentic Loop 1 — Requirements Gathering (multi-turn conversational, single session)

```
  Streamlit: st.chat_input + st.file_uploader (PDF/MD/TXT)
       │
       ▼
  C1 Orchestrator (create_react_agent)
       │
       ├─► [IF doc uploaded] ingest_requirements_doc(file)
       │      PyPDFLoader / TextLoader → RecursiveCharacterTextSplitter(512, 50)
       │      OpenAIEmbeddings(text-embedding-3-small) → Qdrant upsert
       │        into user_requirements collection (filter: session_id)
       │      LangSmith: span {op_type: doc_ingestion}
       │
       ├─► CLARIFICATION LOOP (repeats until all required fields covered):
       │      Query Qdrant user_requirements: topK=10, filter: session_id
       │      ChatOpenAI(gpt-4o) identifies missing fields in AppRequirements
       │      Asks ONE clarifying question → st.chat_message("assistant")
       │      User answers → st.chat_input → next turn
       │      LangSmith: span {op_type: requirements_clarification}
       │
       ├─► [WHEN all fields populated] extract_app_requirements(conversation_history)
       │      ChatOpenAI(gpt-4o).with_structured_output(AppRequirements)
       │      C5 sync eval → re-extracts if avg field score < 3
       │      LangSmith: span {op_type: requirements_extraction}
       │
       └─► LangGraph interrupt()   [GATE: Requirements Confirmation]
              SA:      full AppRequirements JSON in st.code block
              PM:      "Building a RAG chatbot for 10K daily users, $800/mo budget"
              Vibecoder: pre-filled summary card, one-click confirm
              st.button("Confirm Requirements")
              → Command(resume=True) → Loop 2
```

---

### 5.4 Agentic Loop 2 — Application Design (RAG-grounded, single pass)

```
  C1 resumes with (app_requirements)
       │
       ├─► [PARALLEL RAG retrieval]
       │      Qdrant reference_architectures: topK=3, filter: app_type
       │        → proven reference solutions matching this app type
       │      Qdrant user_requirements: topK=10, filter: session_id
       │        → full uploaded requirements context
       │      Qdrant policies: topK=10, filter: applicable_services
       │        → compliance rules baked in from design stage
       │      Qdrant user_preferences: topK=5, filter: user_id
       │        → past decisions inform defaults
       │
       ├─► design_application(app_requirements, rag_context)
       │      ChatOpenAI(gpt-4o) generates AppDesign:
       │        architecture section (ASCII component diagram, data flow)
       │        API layer (endpoints, request/response schemas, auth)
       │        data layer (DB schema, ORM models, migration strategy)
       │        integration layer (clients per external_dependencies)
       │        instrumentation spec (middleware.py → CloudWatch namespace)
       │        infrastructure_derivation_table (app decision → AWS resource)
       │      C5 async eval → warning badge if design quality < 3.5
       │      LangSmith: span {op_type: app_design}
       │
       └─► LangGraph interrupt()   [GATE: Design Approval]
              Streamlit: full AppDesign doc shown (st.markdown)
              SA:      architecture + derivation table + API spec
              PM:      "Your chatbot handles /query, /ingest. Uses FastAPI + RDS."
              Vibecoder: "Here's what we'll build. Looks good?"
              st.button("Approve Design") | st.button("Request Changes")
              → Command(resume=True) → Loop 3 (sandbox)
              → Command(resume="revise") → back to design_application
```

---

### 5.5 Agentic Loop 3 — Sandbox Testing (Docker Compose, local test)

```
  C1 resumes with (app_design)
       │
       ├─► generate_app_code(app_design)
       │      ChatOpenAI(gpt-4o) generates full app scaffold:
       │        main.py  (FastAPI endpoints matching api_endpoints spec)
       │        models.py (Pydantic schemas from data layer)
       │        {module}.py per integration client (openai, qdrant, rds)
       │        middleware.py (CloudWatch custom metrics instrumentation)
       │        config.py (env vars as placeholders — no real AWS resources yet)
       │        Dockerfile, requirements.txt (from tech_stack)
       │      Qdrant policies: security rules injected (no hardcoded secrets,
       │        CORS restricted, input validation on all endpoints)
       │      LangSmith: span {op_type: app_code_generation}
       │
       ├─► generate_docker_compose(app_design, app_code)
       │      docker-compose.yml:
       │        app container (built from generated Dockerfile)
       │        local mock services:
       │          LocalStack (for S3 / DynamoDB / Secrets Manager mocks)
       │          local Qdrant container (for vector DB mock)
       │          local PostgreSQL container (for RDS mock)
       │        .env.example with all required variables (no real credentials)
       │      ChatOpenAI(gpt-4o) generates README.sandbox.md with:
       │        docker compose up command
       │        sample request examples per endpoint
       │        what to verify for each user story
       │
       ├─► LangGraph interrupt()   [GATE: Sandbox Handoff]
       │      Streamlit shows:
       │        st.code("docker compose up", language="bash")
       │        st.code(README.sandbox.md contents)
       │        "Try these sample requests:" → st.code per endpoint example
       │      SA:      file tree + "Inspect any file with st.code"
       │      PM:      "Start the sandbox and try your chatbot at localhost:8000"
       │      Vibecoder: st.button("Test It") → sends sample request to /health
       │      User tests app locally (no time limit)
       │      → st.button("Ready to Deploy") → Command(resume=True) → Loop 4
       │
       ├─► Sandbox health poll (Vibecoder only, optional):
       │      GET http://localhost:8000/health → st.success / st.error
       │      Automatic detection: Vibecoder sees green badge when app is up
       │
       └─► On "Ready to Deploy": DynamoDBSaver checkpoint with app_code artifacts
```

---

### 5.6 Agentic Loop 4 — Infrastructure Selection + Production Deployment

```
  C1 resumes with (app_design, app_code)
       │
       ├─► derive_infra_options(app_design)
       │      parse app_design.infrastructure_derivation_table
       │      boto3 pricing.get_products → itemized AWS costs per resource
       │      Qdrant policies: topK=10, filter: applicable_services
       │      ChatOpenAI(gpt-4o) → 3 ranked InfraConfigs:
       │        Config 1: Cost-Optimized (smallest viable, single AZ)
       │        Config 2: Latency-Optimized (larger instances, Multi-AZ, cache)
       │        Config 3: Balanced (recommended middle ground)
       │        Each: monthly cost breakdown, p95 latency estimate,
       │              scalability ceiling, 3-sentence trade-off, compliance status
       │      LangSmith: span {op_type: infra_derivation}
       │
       ├─► LangGraph interrupt()   [GATE: Infra Selection]
       │      SA:      full resource table + derivation rationale per config
       │      PM:      cost comparison table + risk rating per config
       │      Vibecoder: 3 cards — "Cheapest", "Fastest", "Best Value"
       │      st.radio or st.button per config
       │      → Command(resume=selected_config) — user picks one
       │
       ├─► generate_hcl(selected_infra_config, app_design)
       │      Qdrant policies: topK=10 → compliance baked into HCL
       │      ChatOpenAI(gpt-4o) generates 7 HCL modules:
       │        modules/vpc/ modules/compute/ modules/database/
       │        modules/storage/ modules/iam/ modules/monitoring/ modules/secrets/
       │      All policy rules enforced (IMDSv2, encryption, required tags)
       │      LangSmith: span {op_type: hcl_generation}
       │
       ├─► terraform_init → terraform_validate (hashicorp/terraform-mcp-server)
       │      FAIL → inject error into gpt-4o prompt, regenerate (max 2 retries)
       │
       ├─► terraform_plan → stream to st.empty()
       │
       ├─► LangGraph interrupt()   [GATE: Infra Plan Approval]
       │      SA:      st.code(plan_diff, language="hcl") + resource count + cost
       │      PM:      "Creates 4 resources, ~$340/mo, Risk: Low"
       │      Vibecoder: "Ready to set up your cloud!"
       │      st.button("Approve & Provision")
       │      → Command(resume=True)
       │
       ├─► terraform_apply (900s timeout) → stream to st.empty()
       │      Timeout → terraform_show → st.error + "Destroy partial infra?"
       │
       ├─► Health checks (awslabs/aws-mcp-server, 10s × 60):
       │      ec2 → ok, rds → available, alb → healthy, iam → allowed
       │      st.status() per resource
       │
       ├─► "Infrastructure Live"
       │      Qdrant: upsert infra_config → infra_patterns collection
       │      DynamoDBSaver: checkpoint with infra_resources
       │
       ├─► LangGraph interrupt()   [GATE: App Deployment Review]
       │      SA:      st.code per generated file + full file tree review
       │      PM:      "A RAG API will be deployed at /query — handles 10K DAU"
       │      Vibecoder: "Your app is ready. Click Deploy!"
       │      st.button("Deploy Application")
       │      → Command(resume=True)
       │
       ├─► docker build → docker tag → ecr_get_authorization_token
       │      → docker push to ECR (streamed to st.empty())
       │
       ├─► Deployment by infra type:
       │      EC2 ASG: zip → S3 app-artifacts/{session_id}/
       │               user data script pulls + starts uvicorn :8000
       │      ECS:     ecs_register_task_definition
       │               → ecs_update_service → wait RUNNING
       │      Lambda:  lambda_update_function_code from S3 zip
       │
       ├─► App health check: GET /health on ALB → HTTP 200
       │      st.status() per check
       │
       └─► "Application Live" — ALB endpoint URL shown in Streamlit
              Qdrant: upsert AppDesign → reference_architectures
              Qdrant: upsert user decisions → user_preferences
              DynamoDBSaver: checkpoint with app_endpoint
              → Loop 5 starts (in-app monitoring)
```

---

### 5.7 Agentic Loop 5 — In-App Monitoring & Optimization (continuous, async)

```
  Three asyncio.create_task() launched after "Infrastructure Live":

  ══════════════════════════════════════════════════════════
  TASK A: CloudWatch Poller  (every 30s)
  ══════════════════════════════════════════════════════════
  awslabs/aws-mcp-server: cloudwatch_get_metric_statistics
       │   EC2 CPU/Mem/Net │ RDS Latency/Conn │ ALB 5xx/RT
       │
       ├─► AgentState.metrics_snapshot updated
       │
       ├─► st_autorefresh(30000) triggers Streamlit rerun
       │      st.metric(cpu, delta=vs_5min_ago)
       │      st.line_chart(latency_history)
       │
       └─► detect_anomaly(metrics_snapshot)
              Compare vs 5-min rolling baseline in AgentState
              Triggers:
                LLM token burn > 2× → st.warning in sidebar
                p95 latency > SLO   → st.warning in sidebar
                5xx > 5%            → st.error in sidebar
                budget > 80%        → st.warning
                budget > 100%       → st.error + pause monitoring_analysis

  ══════════════════════════════════════════════════════════
  TASK B: AI Cost + Token Tracking  (every API call, async)
  ══════════════════════════════════════════════════════════
  Token interceptor wraps every ChatOpenAI call:
       response.usage_metadata → {input_tokens, output_tokens}
       track_ai_cost(usage, op_type) → DynamoDB ai_cost_events
       Running daily total vs daily_ai_budget
       At 100%: orchestrator pauses monitoring_analysis + async evals
                NL extraction + HCL generation continue uninterrupted

  ══════════════════════════════════════════════════════════
  TASK C: Optimization Engine  (every 5 min)
  ══════════════════════════════════════════════════════════
  Query DynamoDB llm_token_events + api_token_events (30-min window)
       │
       ├─► [OPTIONAL — stretch P2-9] query_semantic_cache(metrics_summary_prompt)
       │      Hit → return cached recommendation (skip gpt-4o call)
       │      Miss → proceed
       │
       ├─► generate_optimization(metrics_window)
       │      ChatOpenAI(gpt-4o): analyze tokens + CloudWatch metrics
       │      Output: {type, description, projected_savings_pct, delta_hcl}
       │      store_semantic_cache(prompt, response)
       │      LangSmith: @traceable span {op_type: monitoring_analysis}
       │
       ├─► C5 async eval: gpt-4o judge scores recommendation
       │      Score < 3 → suppress, loop continues
       │      Score ≥ 3 → proceed to gate
       │
       └─► LangGraph interrupt()   [GATE: Recommendation Approval]
              Streamlit: recommendation card (persona-adaptive)
              st.button("Apply Recommendation")
              → Command(resume=True)
                   │
                   ├─► generate_hcl(delta_config)
                   ├─► terraform_plan → terraform_apply (hashicorp/terraform-mcp-server)
                   ├─► C7 Qdrant: update infra_patterns with new config
                   └─► Return to MONITORING state → Loop continues
```

---

### 5.8 Memory Architecture

```
  PER SESSION (short-term — MemorySaver, in-process):
  ┌─────────────────────────────────────────────────────┐
  │ AgentState (TypedDict)                              │
  │  session_id, persona, phase                         │
  │  messages: List[BaseMessage]   ← conversation buf   │
  │  nl_input, extracted_params                         │
  │  recommendations, selected_config                   │
  │  hcl_files, terraform_plan, infra_resources         │
  │  metrics_snapshot, pending_recommendation           │
  │  ai_cost_running_total, eval_results                │
  └─────────────────────────────────────────────────────┘
  Survives Streamlit reruns (st_autorefresh) via
  DynamoDBSaver checkpoint per thread_id=session_id

  CROSS SESSION (long-term):
  ┌─────────────────────────────────────────────────────┐
  │ DynamoDBSaver  →  langgraph-checkpoints table       │
  │  thread_id PK + checkpoint_id SK                    │
  │  Stores: past deployment summaries, budget history  │
  │  Retrieved at session start: load_memory(user_id)   │
  └─────────────────────────────────────────────────────┘
  ┌─────────────────────────────────────────────────────┐
  │ Qdrant Cloud (3 collections)                        │
  │  infra_patterns  → successful configs (no TTL)      │
  │    topK=3 seeded into C2 recommendation context     │
  │  user_preferences → persona prefs (90-day TTL)      │
  │    topK=5 loaded at persona selection               │
  │  prompt_semantic_cache → LLM cache (24h TTL)        │
  │    topK=1, cosine ≥ 0.95 threshold                  │
  └─────────────────────────────────────────────────────┘
  Embeddings: OpenAIEmbeddings(text-embedding-3-small, 1536 dims)
```

---

### 5.9 RAG Architecture

RAG is the knowledge backbone for policy-compliant, preference-aware, pattern-grounded infrastructure recommendations. Four Qdrant collections serve different retrieval purposes; all use `OpenAIEmbeddings(model="text-embedding-3-small")` (1536 dims).

---

#### Collections, Chunking, and Retrieval Strategy

**Collection 0: `user_requirements`**
- **Content:** User-uploaded requirements documents — PRDs, architecture specs, existing system docs, compliance requirements
- **Doc structure per chunk:**
  ```json
  { "chunk_text": "...", "session_id": "sess_abc", "filename": "prd-v2.pdf", "page": 3 }
  ```
- **Chunking:** `RecursiveCharacterTextSplitter(chunk_size=512, chunk_overlap=50)` — same strategy as reference architectures; preserves sentence boundaries across requirement descriptions
- **Ingestion:** online, at document upload time via `st.file_uploader`; `PyPDFLoader` for PDFs, `TextLoader` for MD/TXT; indexed before requirements extraction begins
- **Retrieval:** topK=10, filter `session_id == current_session_id`; all chunks retrieved to give the agent full requirements context
- **When:** injected into FR-1 `extract_app_requirements` prompt; gives grounding beyond NL chat alone

---

**Collection 1: `reference_architectures`**
- **Content:** AWS Well-Architected Framework whitepapers, AWS reference architecture PDFs, and curated pattern docs covering: RAG pipeline, agentic approval workflow, chat application (LLM-backed), 3-tier web app, ML inference API, data pipeline, serverless event-driven, microservices on ECS
- **Doc structure per chunk:**
  ```json
  {
    "chunk_text": "...",
    "title": "Agentic Workflow on AWS — Reference Architecture",
    "use_case_type": "agentic_workflow",
    "service_tier": "production",
    "source": "aws-reference-arch-agentic.pdf",
    "page": 4
  }
  ```
  `use_case_type` values: `rag_pipeline | agentic_workflow | chat_application | web_app | ml_inference | data_pipeline | api_service`
- **Chunking:** `RecursiveCharacterTextSplitter(chunk_size=512, chunk_overlap=50)` from `langchain_text_splitters` — respects paragraph and sentence boundaries; 50-token overlap preserves cross-chunk context
- **Ingestion:** offline batch via `langchain_community.document_loaders.PyPDFLoader` (PDFs) + `DirectoryLoader` with `UnstructuredMarkdownLoader` (MD files); run once at deploy, re-run when new docs added
- **Retrieval:** topK=3, cosine similarity, metadata filter `use_case_type == extracted_params.use_case`
- **When:** injected into C2 `generate_recommendations` as architectural context

---

**Collection 2: `policies`**
- **Content:** compliance rules (SOC2 Type II controls, HIPAA safeguards, GDPR data residency), cost guardrails (max instance size per tier, reserved instance requirements), security policies (S3 Block Public Access mandatory, IMDSv2 required on EC2, VPC Flow Logs mandatory, KMS encryption for RDS), tagging standards (required tags: `cost-center`, `environment`, `owner`, `project`)
- **Doc structure per policy rule (no chunking — each rule is atomic):**
  ```json
  {
    "policy_id": "SEC-001",
    "policy_type": "security",
    "rule_text": "All EC2 instances must use IMDSv2. Set metadata_options { http_tokens = 'required' } in launch template.",
    "severity": "HIGH",
    "applicable_services": ["ec2"],
    "terraform_hint": "metadata_options { http_tokens = \"required\" http_put_response_hop_limit = 1 }"
  }
  ```
- **Chunking:** none — each policy rule is a single vector (avg 80–150 tokens; rules must not be split to preserve meaning)
- **Ingestion:** offline from `policies/` directory of markdown rule files; re-indexed whenever policy set changes
- **Retrieval:** topK=10, metadata filter `applicable_services` intersects with services in `selected_config`; all policy_types retrieved simultaneously (security + cost + compliance + tagging)
- **When:** injected into C3 `generate_hcl` prompt — ensures every generated Terraform module is policy-compliant before `terraform_validate`

---

**Collection 3: `user_preferences`**
- **Content:** per-user past decisions — chosen instance types, preferred AWS regions, accepted/rejected recommendations, custom budget thresholds, approved Terraform patterns, persona-specific config choices
- **Doc structure per preference (no chunking):**
  ```json
  {
    "user_id": "usr_abc123",
    "preference_type": "instance_preference",
    "preference_value": "Prefers t3 family over m5 for dev environments",
    "context": "User rejected m5.xlarge twice, selected t3.large",
    "session_id": "sess_xyz",
    "timestamp": "2026-07-01T10:00:00Z"
  }
  ```
- **Chunking:** none — each preference record is a single vector
- **Ingestion:** online, written to Qdrant after every user decision (config selection, recommendation approval/rejection, persona switch)
- **Retrieval:** topK=5, filtered by `user_id`, cosine similarity on preference context; retrieved at session start and before every recommendation
- **When:** injected into C2 NL extraction (personalizes defaults) and `generate_recommendations` (avoids rejected patterns, promotes accepted ones)

---

**Collection 4: `prompt_semantic_cache`** *(stretch/optional — see Step 4 and tasks P2-9; descoped from v1)*
- Cosine similarity ≥ 0.95 threshold, topK=1, 24h TTL
- Reduces redundant `gpt-4o` calls for repeated or near-identical prompts

---

#### RAG Retrieval Integration in Agentic Loops

**Loop 2 — Application Design (RAG at design step):**
```
app_requirements → AppRequirements{app_type="agentic_workflow|rag_pipeline|chat_application|...", dau=10000, ...}
      │
      ▼  [PARALLEL RAG RETRIEVAL]
  ┌───────────────────────────────────────────────────────────┐
  │  reference_architectures  topK=3  filter: app_type       │
  │  user_requirements        topK=10 filter: session_id     │
  │  policies                 topK=10 filter: all services    │
  │  user_preferences         topK=5  filter: user_id        │
  └───────────────────────────────────────────────────────────┘
      │
      ▼  [CONTEXT ASSEMBLY]
  RAG context injected into design_application prompt:
  "Given these reference patterns: [arch_1..3]
   Following these policies: [SEC-001, COST-003, TAG-001...]
   Respecting these preferences: [pref_1..5]
   Design full application for: {app_requirements}"
      │
      ▼
  ChatOpenAI(gpt-4o) → AppDesign with infrastructure_derivation_table
```

**Loop 4 — Infrastructure Selection (RAG at HCL generation step):**
```
selected_infra_config → {services: [ec2, rds, alb, s3]}
      │
      ▼  [POLICY RAG RETRIEVAL]
  policies: topK=10, filter: applicable_services ∩ {ec2, rds, alb, s3}
  → [SEC-001: IMDSv2, SEC-004: RDS encryption, COST-002: S3 lifecycle,
     TAG-001: required tags, SEC-007: VPC Flow Logs...]
      │
      ▼
  generate_hcl prompt:
  "Generate Terraform HCL enforcing these policies: [policy_rules]
   For config: {selected_infra_config} derived from {app_design}"
  → gpt-4o generates HCL with policy constraints baked in
  → terraform_validate confirms structural correctness
```

**Loop 5 — Monitoring (RAG at preference update step):**
```
User approves/rejects recommendation
      │
      ▼  [ONLINE PREFERENCE WRITE]
  qdrant.upsert("user_preferences", PointStruct(
      vector=embed("User accepted EC2 right-sizing from m5.xlarge to t3.medium"),
      payload={user_id, preference_type, context, timestamp}
  ))
  → enriches future design recommendations for this user
```

---

#### RAG Ingestion Pipeline

**Offline (run once at deploy, re-run when docs/policies updated):**
```
knowledge_base/
  reference_architectures/
    aws-rag-pipeline-reference.pdf
    aws-3tier-web-reference.pdf
    aws-ml-inference-reference.pdf
    aws-data-pipeline-reference.pdf
  policies/
    security-policies.md      ← SEC-001 through SEC-020
    cost-policies.md          ← COST-001 through COST-010
    compliance-policies.md    ← COMP-001 through COMP-015
    tagging-standards.md      ← TAG-001 through TAG-005

scripts/ingest_rag.py:
  1. Load PDFs via PyPDFLoader, MD via UnstructuredMarkdownLoader
  2. reference_architectures: RecursiveCharacterTextSplitter(chunk_size=512, chunk_overlap=50)
  3. policies: load as atomic records (no split — each rule = one vector)
  4. Embed all via OpenAIEmbeddings(model="text-embedding-3-small")
  5. Upsert to Qdrant collections with metadata payload
  Run: poetry run python scripts/ingest_rag.py
```

**Online (triggered at runtime):**
```
user_requirements ingestion (on st.file_uploader submit):
  PyPDFLoader / TextLoader → RecursiveCharacterTextSplitter(512, 50)
  → OpenAIEmbeddings → Qdrant upsert into user_requirements
  Metadata: {session_id, filename, page}
  Happens before requirements extraction begins

user_preferences update (after each user decision):
  qdrant.upsert("user_preferences", vector=embed(decision_context),
                payload={user_id, preference_type, value, timestamp})
  Triggered on: config selection, recommendation approval/rejection,
                persona switch, custom threshold setting

app + infra patterns update (after successful deployment):
  AppDesign → upsert into reference_architectures
  InfraConfig → upsert into infra_patterns
  Grows knowledge base with each successful deployment
```

---

```
  Environment: LANGCHAIN_TRACING_V2=true
               LANGCHAIN_PROJECT="infra-saas"
               LANGCHAIN_API_KEY=<from Secrets Manager>

  Auto-traced (zero code changes):
    Every ChatOpenAI(gpt-4o) call   → input, output, tokens, latency
    Every @tool invocation           → args, return value, duration
    Every LangGraph node transition  → phase, state snapshot
    Every create_react_agent step    → full ReAct trace (thought/action/obs)

  Manually traced (@traceable decorator):
    C4 detect_anomaly()              → {metric, threshold, triggered: bool}
    C4 generate_optimization()       → {metrics_window_size, rec_type}
    C5 run_eval()                    → {eval_type, score, passed}
    C5 track_ai_cost()               → {op_type, model, cost_usd}

  LangSmith Dashboard shows:
    Token usage by op_type (NL extraction vs HCL vs recommendation vs eval)
    p50/p95 latency per tool call
    Eval pass rates over time
    Full ReAct reasoning trace for every session
    Cost per session (input + output tokens × pricing)
```

---

## Step 6: Deeper Implementation Specification

---

### 6.1 Project Structure

```
infra-saas/
├── pyproject.toml              # Poetry deps — all packages declared here
├── .env.example                # required env vars (no values)
├── app/
│   ├── main.py                 # Streamlit entry point
│   ├── state.py                # AgentState TypedDict + phase enum
│   ├── persona.py              # Persona enum + display helpers
│   ├── agents/
│   │   ├── orchestrator.py     # create_react_agent(gpt-4o) + MemorySaver
│   │   └── checkpointer.py     # DynamoDBSaver setup + session resume
│   ├── evals/
│   │   └── evaluator.py        # C5 sync/async eval judge (gpt-4o judge)
│   ├── observability/
│   │   ├── tracing.py          # LangSmith setup + @traceable helpers
│   │   └── cost.py             # track_ai_cost + llm/api token event writers
│   ├── tasks/
│   │   ├── cloudwatch_poller.py    # 30s CloudWatch poll loop (asyncio)
│   │   └── optimization_engine.py  # 5-min optimization loop (asyncio)
│   ├── skills/
│   │   ├── requirements.py     # ingest_requirements_doc, extract_app_requirements
│   │   ├── design.py           # design_application, derive_infra_options
│   │   ├── sandbox.py          # generate_app_code, generate_docker_compose
│   │   ├── provisioning.py     # generate_hcl, terraform_* wrappers
│   │   ├── deployment.py       # docker build/push/deploy, health_check
│   │   ├── monitoring.py       # cloudwatch_poll, detect_anomaly, token_tracker
│   │   └── optimization.py     # generate_optimization, apply_recommendation
│   ├── context/
│   │   ├── client.py           # QdrantClient singleton + collection init
│   │   ├── embeddings.py       # OpenAIEmbeddings(text-embedding-3-small)
│   │   ├── indexers/
│   │   │   └── ingest.py       # ingestion pipelines (doc upload + offline seeding)
│   │   ├── retrievers/
│   │   │   └── retriever.py    # retrieve(collection, query, topK, filter)
│   │   └── memory/
│   │       └── semantic.py     # post-approval upserts (user_preferences, infra_patterns)
│   ├── mcp/
│   │   ├── terraform.py        # hashicorp/terraform-mcp-server subprocess wrapper
│   │   └── aws.py              # awslabs/aws-mcp-server subprocess wrapper
│   ├── db/
│   │   ├── dynamo.py           # DynamoDB table init + CRUD helpers
│   │   └── schemas.py          # Pydantic models: AppRequirements, AppDesign, InfraConfig
│   └── ui/
│       ├── chat.py             # st.chat_input + st.chat_message wrappers
│       ├── phase_views.py      # one render function per phase
│       └── monitoring_panel.py # st.tabs metrics dashboard
├── scripts/
│   ├── ingest_reference_arches.py   # seed reference_architectures collection
│   ├── ingest_policies.py           # seed policies collection
│   └── setup_dynamo_tables.py       # create DynamoDB tables if not exist
└── tests/
    ├── unit/
    │   ├── test_extract_requirements.py
    │   ├── test_derive_infra.py
    │   └── test_generate_hcl.py
    └── integration/
        ├── test_requirements_loop.py  # Loop 1 end-to-end with real gpt-4o
        └── test_sandbox_loop.py       # Loop 3 docker-compose generation
```

---

### 6.2 Core Data Models (`app/db/schemas.py`)

```python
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
    description: str

class LoadProfile(BaseModel):
    dau: int
    expected_rps: float
    latency_slo_ms: int

class AppRequirements(BaseModel):
    app_type: Literal["rag_pipeline", "agentic_workflow", "chat_application",
                      "web_app", "ml_inference", "data_pipeline", "api_service"]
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

class InfraResource(BaseModel):
    type: str          # e.g. "ec2", "rds", "alb", "s3"
    spec: str          # e.g. "m5.large × 2"
    monthly_cost_usd: float
    rationale: str     # which app decision drove this

class InfraConfig(BaseModel):
    label: Literal["cost_optimized", "latency_optimized", "balanced"]
    resources: list[InfraResource]
    total_monthly_usd: float
    p95_latency_ms: int
    scalability_ceiling_rps: int
    trade_off_summary: str
    compliance_satisfied: list[str]

class AppDesign(BaseModel):
    architecture_summary: str
    file_tree: dict[str, str]        # path → module purpose
    api_spec: list[APIEndpoint]
    data_models: dict[str, str]      # model name → schema description
    external_clients: list[str]
    instrumentation_spec: str        # middleware.py design description
    infrastructure_derivation_table: dict[str, str]  # app decision → AWS resource
```

---

### 6.3 AgentState (`app/state.py`)

```python
from typing import TypedDict, Optional, Annotated
from langgraph.graph.message import add_messages
from app.db.schemas import AppRequirements, AppDesign, InfraConfig

class Phase:
    REQUIREMENTS   = "requirements"
    DESIGN         = "design"
    SANDBOX        = "sandbox"
    INFRA_SELECT   = "infra_select"
    DEPLOYMENT     = "deployment"
    MONITORING     = "monitoring"

class AgentState(TypedDict):
    # session identity
    session_id:          str
    user_id:             str
    persona:             str   # "sa" | "pm" | "vibecoder"
    phase:               str   # Phase constant

    # conversation
    messages:            Annotated[list, add_messages]

    # phase outputs
    app_requirements:    Optional[AppRequirements]
    app_design:          Optional[AppDesign]
    app_code:            Optional[dict[str, str]]   # path → file content
    infra_options:       Optional[list[InfraConfig]]
    selected_infra:      Optional[InfraConfig]
    infra_resources:     Optional[dict]             # ARNs + endpoints from terraform output
    app_endpoint:        Optional[str]              # live ALB URL

    # monitoring
    metrics_snapshot:    Optional[dict]
    anomalies:           list[dict]
    recommendations:     list[dict]

    # cost tracking
    total_ai_cost_usd:   float
    daily_ai_budget_usd: float
```

---

### 6.4 Orchestrator Setup (`app/agents/orchestrator.py`)

```python
from langgraph.prebuilt import create_react_agent
from langgraph.checkpoint.memory import MemorySaver
from langchain_openai import ChatOpenAI
from app.skills import (
    ingest_requirements_doc, extract_app_requirements,
    design_application, derive_infra_options,
    generate_app_code, generate_docker_compose,
    generate_hcl, terraform_init, terraform_validate,
    terraform_plan, terraform_apply,
    docker_build_push, deploy_to_ec2, deploy_to_ecs, deploy_to_lambda,
    cloudwatch_poll, detect_anomaly, track_ai_cost,
    generate_optimization, apply_recommendation,
)

llm = ChatOpenAI(model="gpt-4o", temperature=0)

ALL_SKILLS = [
    ingest_requirements_doc, extract_app_requirements,
    design_application, derive_infra_options,
    generate_app_code, generate_docker_compose,
    generate_hcl, terraform_init, terraform_validate,
    terraform_plan, terraform_apply,
    docker_build_push, deploy_to_ec2, deploy_to_ecs, deploy_to_lambda,
    cloudwatch_poll, detect_anomaly, track_ai_cost,
    generate_optimization, apply_recommendation,
]

def build_orchestrator(checkpointer=None):
    return create_react_agent(
        model=llm,
        tools=ALL_SKILLS,
        checkpointer=checkpointer or MemorySaver(),
    )
```

---

### 6.5 Key Skill Implementations

#### `extract_app_requirements` (`app/skills/requirements.py`)
```python
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from app.db.schemas import AppRequirements
from app.context.retrievers.retriever import retrieve
from langsmith import traceable

judge = ChatOpenAI(model="gpt-4o", temperature=0)

@tool
@traceable(name="extract_app_requirements")
def extract_app_requirements(conversation_history: str, session_id: str) -> AppRequirements:
    """Extract structured AppRequirements from conversation history + uploaded doc chunks."""
    doc_context = retrieve("user_requirements", conversation_history, topK=10,
                           filter={"session_id": session_id})
    extractor = ChatOpenAI(model="gpt-4o", temperature=0)
    result = extractor.with_structured_output(AppRequirements).invoke(
        f"Extract AppRequirements from:\n{conversation_history}\n\nDoc context:\n{doc_context}"
    )
    # C5 sync eval — re-extract if quality too low
    score = _eval_requirements(result)
    if score < 3:
        raise ValueError(f"Requirements extraction quality too low (score={score}). Ask for more details.")
    return result

def _eval_requirements(req: AppRequirements) -> float:
    prompt = f"Score this AppRequirements completeness 1-5 (5=complete): {req.model_dump_json()}"
    response = judge.invoke(prompt)
    try:
        return float(response.content.strip().split()[0])
    except Exception:
        return 3.0
```

#### `generate_docker_compose` (`app/skills/sandbox.py`)
```python
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from app.db.schemas import AppDesign
from langsmith import traceable

@tool
@traceable(name="generate_docker_compose")
def generate_docker_compose(app_design: AppDesign, app_code: dict[str, str]) -> dict:
    """Generate docker-compose.yml + .env.example for local sandbox testing."""
    llm = ChatOpenAI(model="gpt-4o", temperature=0)
    prompt = f"""Generate a docker-compose.yml for local sandbox testing.
App design: {app_design.model_dump_json()}
App files: {list(app_code.keys())}

Requirements:
- App container built from Dockerfile in app_code
- LocalStack container for S3/DynamoDB/Secrets Manager mocks (image: localstack/localstack)
- Qdrant container for vector DB (image: qdrant/qdrant)
- PostgreSQL container if database in tech_stack (image: postgres:15)
- .env.example with all required vars as empty placeholders
- README.sandbox.md with: docker compose up command, sample requests per endpoint

Return JSON: {{"docker_compose": "...", "env_example": "...", "sandbox_readme": "..."}}"""
    response = llm.invoke(prompt)
    import json
    return json.loads(response.content)
```

#### `generate_hcl` (`app/skills/provisioning.py`)
```python
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from app.db.schemas import InfraConfig, AppDesign
from app.context.retrievers.retriever import retrieve
from langsmith import traceable

@tool
@traceable(name="generate_hcl")
def generate_hcl(infra_config: InfraConfig, app_design: AppDesign) -> dict[str, str]:
    """Generate Terraform HCL modules for selected InfraConfig.
    Returns dict of module_path → hcl_content."""
    services = [r.type for r in infra_config.resources]
    policy_context = retrieve("policies", str(services), topK=10,
                              filter={"applicable_services": services})
    llm = ChatOpenAI(model="gpt-4o", temperature=0)
    prompt = f"""Generate production-ready Terraform HCL for:
InfraConfig: {infra_config.model_dump_json()}
AppDesign derivation: {app_design.infrastructure_derivation_table}
Compliance policies to enforce: {policy_context}

Required modules: vpc, compute, database, storage, iam, monitoring, secrets
Security rules: IMDSv2 required, RDS encrypted, no public S3, VPC only,
                all API keys reference Secrets Manager ARNs (never plaintext),
                Terraform state: S3 backend + DynamoDB lock table

Return JSON: {{"modules/vpc/main.tf": "...", "modules/compute/main.tf": "...", ...}}"""
    import json
    response = llm.invoke(prompt)
    return json.loads(response.content)
```

---

### 6.6 Streamlit Phase Rendering (`app/ui/phase_views.py`)

```python
import streamlit as st
from langgraph.types import Command

def render_requirements_phase(state, graph, config):
    st.subheader("Phase 1 — Requirements Gathering")
    uploaded = st.file_uploader("Upload requirements doc (PDF/MD/TXT)",
                                type=["pdf", "md", "txt"])
    if uploaded:
        graph.invoke({"tool": "ingest_requirements_doc", "file": uploaded}, config)
        st.success("Document indexed.")

    if prompt := st.chat_input("Describe your project..."):
        graph.invoke({"messages": [{"role": "user", "content": prompt}]}, config)

    for msg in state["messages"]:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

def render_design_phase(state, graph, config):
    st.subheader("Phase 2 — Application Design")
    design = state.get("app_design")
    if design:
        st.markdown(design.architecture_summary)
        with st.expander("Infrastructure Derivation"):
            for decision, resource in design.infrastructure_derivation_table.items():
                st.write(f"**{decision}** → {resource}")
        col1, col2 = st.columns(2)
        if col1.button("Approve Design"):
            graph.invoke(Command(resume=True), config)
        if col2.button("Request Changes"):
            graph.invoke(Command(resume="revise"), config)

def render_sandbox_phase(state, graph, config):
    st.subheader("Phase 3 — Sandbox Testing")
    sandbox = state.get("sandbox_artifacts", {})
    if sandbox.get("sandbox_readme"):
        st.markdown(sandbox["sandbox_readme"])
    if sandbox.get("docker_compose"):
        st.code(sandbox["docker_compose"], language="yaml")
    if st.button("Ready to Deploy"):
        graph.invoke(Command(resume=True), config)

def render_infra_select_phase(state, graph, config):
    st.subheader("Phase 4 — Select Infrastructure")
    options = state.get("infra_options", [])
    for i, cfg in enumerate(options):
        with st.container(border=True):
            st.write(f"**{cfg.label.replace('_', ' ').title()}**")
            st.write(f"${cfg.total_monthly_usd:.0f}/mo · p95 {cfg.p95_latency_ms}ms · "
                     f"max {cfg.scalability_ceiling_rps} RPS")
            st.caption(cfg.trade_off_summary)
            if st.button(f"Select", key=f"infra_{i}"):
                graph.invoke(Command(resume=cfg.label), config)

def render_monitoring_phase(state, graph, config):
    st.subheader("Phase 5 — Live Monitoring")
    from streamlit_autorefresh import st_autorefresh
    st_autorefresh(interval=30000)
    metrics = state.get("metrics_snapshot", {})
    recs = state.get("recommendations", [])

    tab_app, tab_infra, tab_cost, tab_recs = st.tabs(
        ["App Metrics", "Infra Metrics", "AI Costs", "Recommendations"])

    with tab_app:
        st.metric("p95 Latency (ms)", metrics.get("app_latency_p95_ms", "—"))
        st.metric("Cache Hit Rate", f"{metrics.get('cache_hit_rate', 0):.0%}")
        st.metric("Active Sessions", metrics.get("active_sessions", "—"))

    with tab_infra:
        st.metric("EC2 CPU %", metrics.get("ec2_cpu_pct", "—"))
        st.metric("RDS Connections", metrics.get("rds_connections", "—"))
        st.metric("ALB 5xx Rate", f"{metrics.get('alb_5xx_rate', 0):.1%}")

    with tab_cost:
        st.metric("Daily AI Spend", f"${metrics.get('daily_ai_usd', 0):.2f}")
        st.metric("Monthly Infra Spend", f"${metrics.get('monthly_infra_usd', 0):.0f}")

    with tab_recs:
        for rec in recs:
            with st.container(border=True):
                st.write(rec["description"])
                st.caption(f"Projected savings: {rec['projected_savings_pct']}%")
                if st.button("Apply", key=rec["id"]):
                    graph.invoke(Command(resume=rec["id"]), config)
```

---

### 6.7 MCP Server Subprocess Wrappers (`app/mcp/`)

```python
# app/mcp/terraform.py
import subprocess, json, os

TERRAFORM_MCP_CMD = ["npx", "-y", "@hashicorp/terraform-mcp-server"]

def _mcp_call(method: str, params: dict) -> dict:
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    result = subprocess.run(
        TERRAFORM_MCP_CMD, input=payload, capture_output=True, text=True, timeout=960,
        env={**os.environ}   # inherits AWS creds from IAM instance profile
    )
    return json.loads(result.stdout)

def terraform_init(working_dir: str) -> dict:
    return _mcp_call("terraform_init", {"working_directory": working_dir})

def terraform_validate(working_dir: str) -> dict:
    return _mcp_call("terraform_validate", {"working_directory": working_dir})

def terraform_plan(working_dir: str) -> dict:
    return _mcp_call("terraform_plan", {"working_directory": working_dir})

def terraform_apply(working_dir: str) -> dict:
    return _mcp_call("terraform_apply", {"working_directory": working_dir, "auto_approve": False})
```

```python
# app/mcp/aws.py
import subprocess, json, os

AWS_MCP_CMD = ["npx", "-y", "@aws/aws-mcp-server"]

def _mcp_call(method: str, params: dict) -> dict:
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    result = subprocess.run(
        AWS_MCP_CMD, input=payload, capture_output=True, text=True, timeout=30,
        env={**os.environ}
    )
    return json.loads(result.stdout)

def cloudwatch_get_metrics(namespace: str, metric_name: str,
                            dimensions: list, period: int = 60) -> dict:
    return _mcp_call("cloudwatch_get_metric_statistics", {
        "Namespace": namespace, "MetricName": metric_name,
        "Dimensions": dimensions, "Period": period,
        "Statistics": ["Average", "p95"], "StartTime": "-30min"
    })

def health_check_ec2(instance_id: str) -> str:
    r = _mcp_call("ec2_describe_instance_status", {"InstanceIds": [instance_id]})
    return r.get("InstanceStatuses", [{}])[0].get("InstanceStatus", {}).get("Status", "unknown")
```

---

### 6.8 C5 LLM Evaluation (`app/evals/evaluator.py`)

```python
from langchain_openai import ChatOpenAI
from langsmith import traceable
from app.db.schemas import AppRequirements, AppDesign, InfraConfig

judge = ChatOpenAI(model="gpt-4o", temperature=0)

EVAL_RUBRICS = {
    "requirements": "Score 1-5: are all required fields populated with specific, non-generic values?",
    "app_design": "Score 1-5: does the design include API spec, data models, infra derivation table, instrumentation spec?",
    "infra_config": "Score 1-5: does each config have itemized costs, latency estimate, trade-offs, and compliance status?",
    "optimization": "Score 1-5: is the recommendation specific, actionable, and includes projected savings with evidence?",
}

@traceable(name="run_eval")
def run_eval(eval_type: str, content: str) -> tuple[float, str]:
    """Returns (score, reasoning). Score < 3 = block; 3-4 = warn; ≥ 4 = pass."""
    rubric = EVAL_RUBRICS.get(eval_type, "Score 1-5: is this output high quality and complete?")
    response = judge.invoke(
        f"{rubric}\n\nContent to evaluate:\n{content}\n\n"
        "Respond with: SCORE: <number>\nREASON: <one sentence>"
    )
    lines = response.content.strip().split("\n")
    score = float(lines[0].replace("SCORE:", "").strip())
    reason = lines[1].replace("REASON:", "").strip() if len(lines) > 1 else ""
    return score, reason
```

---

### 6.9 Poetry Dependencies (`pyproject.toml`)

```toml
[tool.poetry]
name = "infra-saas"
version = "0.1.0"
description = "Agent Infrastructure SaaS"
python = "^3.11"

[tool.poetry.dependencies]
# LLM + Agent framework
langchain = "^0.3"
langchain-openai = "^0.2"
langchain-community = "^0.3"
langgraph = "^0.2"
langgraph-checkpoint-dynamodb = "*"   # DynamoDBSaver — community package, verify exact name
langsmith = "^0.1"
openai = "^1.0"

# Frontend
streamlit = "^1.40"
streamlit-autorefresh = "^1.0"

# Vector DB
qdrant-client = "^1.12"

# AWS
boto3 = "^1.35"

# Document parsing
pypdf = "^4.0"

# Data validation
pydantic = "^2.0"

# Utilities
python-dotenv = "^1.0"
httpx = "^0.27"

[tool.poetry.dev-dependencies]
pytest = "^8.0"
pytest-asyncio = "^0.23"
```

---

### 6.10 Environment Variables (`.env.example`)

```bash
# OpenAI
OPENAI_API_KEY=

# LangSmith observability
LANGCHAIN_TRACING_V2=true
LANGCHAIN_PROJECT=infra-saas
LANGCHAIN_API_KEY=

# Qdrant Cloud
QDRANT_URL=
QDRANT_API_KEY=

# AWS (IAM instance profile on EC2 — do not hardcode keys)
AWS_DEFAULT_REGION=us-east-1
# AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY are NOT set here
# They are injected via IAM instance profile at runtime

# Terraform state backend (populated by setup script)
TF_STATE_BUCKET=
TF_LOCK_TABLE=terraform-state-locks

# DynamoDB tables (populated by setup script)
DYNAMO_CHECKPOINT_TABLE=langgraph-checkpoints
DYNAMO_TOKEN_EVENTS_TABLE=llm_token_events
DYNAMO_AI_COST_TABLE=ai_cost_events
DYNAMO_EVAL_TABLE=eval_events
DYNAMO_API_TOKEN_TABLE=api_token_events

# App config
DAILY_AI_BUDGET_USD=10.00
PERSONA=vibecoder
```

---

### 6.11 Local Setup + Run

```bash
# Install Poetry (via pipx)
pipx install poetry

# Install deps
poetry install

# Seed RAG collections (run once)
poetry run python scripts/ingest_reference_arches.py
poetry run python scripts/ingest_policies.py

# Create DynamoDB tables
poetry run python scripts/setup_dynamo_tables.py

# Run app
poetry run streamlit run app/main.py
```

---
