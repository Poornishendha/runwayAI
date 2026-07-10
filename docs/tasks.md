# Agent Infrastructure SaaS — Developer Task Breakdown (4-Person Team)
**Date:** 2026-06-30

Person 1 ships Foundation first — everyone else unblocks in parallel after that. Each section lists exact files owned, credentials needed, what it depends on, and what it hands off.

---

## Dependency Order

```
Person 1 (Foundation + UI + Orchestrator)  ← ships first
    │
    ├──► Person 2 (Requirements + Design + RAG)   Phases 1 & 2
    ├──► Person 3 (Sandbox + Infra + Deployment)  Phases 3, 4 & 5
    └──► Person 4 (Monitoring + Evals + Observability)  Phase 6 + cross-cutting
```

---

## Person 1 — Foundation + UI + Orchestrator

**Ships first. Everything else depends on stable schemas, state, and the orchestrator skeleton.**

### Files owned
```
pyproject.toml
.env.example
app/
├── main.py                      Streamlit entry point + phase router
├── state.py                     AgentState TypedDict + Phase constants
├── persona.py                   Persona enum + display helpers
├── agents/
│   ├── orchestrator.py          create_react_agent(gpt-4o) + ALL_SKILLS list
│   └── checkpointer.py          DynamoDBSaver setup + session resume
├── db/
│   ├── schemas.py               AppRequirements, AppDesign, InfraConfig (shared contracts)
│   └── dynamo.py                DynamoDB table init + CRUD helpers
└── ui/
    ├── chat.py                  st.chat_input + st.chat_message wrappers
    ├── phase_views.py           one render_* function per phase
    └── monitoring_panel.py      st.tabs metrics dashboard
scripts/
└── setup_dynamo_tables.py       create all 5 DynamoDB tables (idempotent)
```

### Tasks

- [ ] **P1-1** Poetry project init
  - `pyproject.toml` with all deps (langchain, langgraph, langchain-openai, langchain-community, streamlit, qdrant-client, boto3, pypdf, pydantic, langsmith, streamlit-autorefresh, httpx, python-dotenv, langgraph-checkpoint-dynamodb — verify package name; `DynamoDBSaver` is not in core langgraph)
  - `.env.example` with all required env vars (empty values)

- [ ] **P1-2** Shared data models (`app/db/schemas.py`) — freeze before others start
  - `TechStack`, `APIEndpoint`, `LoadProfile`
  - `AppRequirements` — Phase 1 output
  - `AppDesign` — Phase 2 output (includes `infrastructure_derivation_table`)
  - `InfraResource`, `InfraConfig` — Phase 4 options

- [ ] **P1-3** AgentState + constants (`app/state.py`, `app/persona.py`)
  - `AgentState` TypedDict — all fields: `session_id`, `persona`, `phase`, `messages`, `app_requirements`, `app_design`, `app_code`, `infra_options`, `selected_infra`, `infra_resources`, `app_endpoint`, `metrics_snapshot`, `anomalies`, `recommendations`, `total_ai_cost_usd`, `daily_ai_budget_usd`
  - `Phase` constants: `REQUIREMENTS / DESIGN / SANDBOX / INFRA_SELECT / DEPLOYMENT / MONITORING`
  - `Persona` enum: `SA / PM / VIBECODER`

- [ ] **P1-4** DynamoDB setup (`app/db/dynamo.py`, `scripts/setup_dynamo_tables.py`)
  - Tables: `langgraph-checkpoints`, `llm_token_events`, `ai_cost_events`, `eval_events`, `api_token_events`, `terraform-state-locks`
  - `setup_dynamo_tables.py` creates all tables if not present; idempotent
  - Also bootstraps the Terraform state S3 bucket (`TF_STATE_BUCKET`, SSE-S3, public access blocked) — no other task creates it

- [ ] **P1-5** AWS credential rules (enforced in code, not just docs)
  - Platform AWS access: IAM instance profile on EC2 host — `boto3` picks up automatically; no key in env
  - User AWS creds: `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN` as session env vars; injected into MCP subprocesses at runtime; cleared on session end; never written to disk/DB/logs
  - Terraform state: S3 bucket (SSE-S3, public access blocked) + DynamoDB lock table `terraform-state-locks`; workspace `{session_id}-{stack_name}`

- [ ] **P1-6** Orchestrator skeleton (`app/agents/orchestrator.py`, `app/agents/checkpointer.py`)
  - `ALL_SKILLS = []` — placeholder; each person appends their `@tool` functions here
  - `build_orchestrator(checkpointer=None)` → `create_react_agent(ChatOpenAI("gpt-4o", temperature=0), tools=ALL_SKILLS, checkpointer)`
  - `DynamoDBSaver` wired to `langgraph-checkpoints` table

- [ ] **P1-7** Streamlit main app (`app/main.py`)
  - Persona selector on first load
  - Phase router: reads `AgentState.phase` → calls matching `render_*` function
  - Session init: `build_orchestrator()`, `session_id` via `uuid4`
  - `st_autorefresh(interval=30000)` active during `MONITORING` phase

- [ ] **P1-8** Phase views (`app/ui/phase_views.py`) — stub each function, fill as other persons deliver
  - `render_requirements_phase` — SA: full JSON; PM: summary; Vibecoder: pre-filled card + confirm
  - `render_design_phase` — architecture display, derivation table expander, Approve / Request Changes buttons
  - `render_sandbox_phase` — docker-compose code block, sandbox README, "Ready to Deploy" button
  - `render_infra_select_phase` — 3 `st.container(border=True)` cards, Select button per card
  - `render_deployment_phase` — terraform plan diff (`st.code`), app code review, `st.status()` per resource
  - `render_monitoring_phase` — delegates to `monitoring_panel.py`

- [ ] **P1-9** Monitoring panel (`app/ui/monitoring_panel.py`)
  - `st.tabs(["App Metrics", "Infra Metrics", "AI Costs", "Recommendations", "Evals"])`
  - App Metrics: `st.metric(latency_p95, cache_hit_rate, active_sessions)` + `st.line_chart`
  - AI Costs: `st.metric(daily_ai_spend vs budget)` + `st.bar_chart(cost_by_operation_type)`
  - Recommendations: approval cards + `st.button("Apply")`
  - Trust Mode: `st.toggle("Trust Mode")` + `st.number_input("Auto-approve threshold ($)", value=10)` in sidebar

- [ ] **P1-10** LangGraph approval gate pattern (used by all persons)
  - `graph.invoke(Command(resume=True), config)` on button click
  - Document the pattern clearly so Persons 2–4 can wire their own gates

- [ ] **P1-11** Sandbox + design doc export (gap: code shown in `st.code` is not runnable by the user)
  - `st.download_button` — zip of `app_code` files + `docker-compose.yml` + `.env.example` + `README.sandbox.md` so the user can actually run `docker compose up` locally
  - `st.download_button` — `AppDesign` rendered as a markdown design doc (the "design discussion doc" deliverable from the project overview)

- [ ] **P1-12** Trust Mode gate logic (P1-9 only builds the toggle UI)
  - Before each approval gate: if Trust Mode ON and estimated cost impact < threshold → auto `Command(resume=True)` + `st.toast` notification; otherwise render the normal gate
  - Defaults OFF on every new session; revocable at any time

- [ ] **P1-13** User identity (gap: `user_preferences` filters on `user_id` but nothing establishes it)
  - Stable `user_id`: sidebar `st.text_input("User ID")` persisted in `st.session_state`, fallback to generated UUID; no auth system in scope

### Credentials needed
| Secret | How |
|---|---|
| `OPENAI_API_KEY` | `.env` |
| `AWS_DEFAULT_REGION` | `.env` |
| Platform AWS access | IAM instance profile (no key in env) |
| `DYNAMO_CHECKPOINT_TABLE` | `.env` — `langgraph-checkpoints` |

### Hands off to everyone
- Stable `schemas.py` → all persons import from here, never redefine models
- Stable `state.py` → all persons use `Phase.*` and `AgentState` fields
- `ALL_SKILLS` list in `orchestrator.py` → each person appends their `@tool` functions
- `retrieve()` in `app/context/retrievers/retriever.py` (built by Person 2) → all persons call this, never instantiate QdrantClient directly

---

## Person 2 — Requirements + Application Design + RAG

**Phases 1 & 2. Owns all Qdrant/RAG infrastructure and the two AI-heavy intake loops.**

### Files owned
```
app/
├── context/
│   ├── client.py             QdrantClient singleton + collection init
│   ├── embeddings.py         OpenAIEmbeddings(text-embedding-3-small) singleton
│   ├── indexers/
│   │   └── ingest.py         ingestion pipelines (doc upload + offline seeding)
│   ├── retrievers/
│   │   └── retriever.py      retrieve(collection, query, topK, filter) → list[dict]
│   └── memory/
│       └── semantic.py       post-approval upserts (user_preferences, infra_patterns)
└── skills/
    ├── requirements.py   ingest_requirements_doc, extract_app_requirements
    └── design.py         design_application, derive_infra_options
scripts/
├── ingest_reference_arches.py   seed reference_architectures collection
└── ingest_policies.py           seed policies collection
```

### Tasks

- [ ] **P2-1** Qdrant client + collections (`app/context/client.py`)
  - `QdrantClient` singleton (URL + API key from env)
  - Create all 5 collections on init if absent (1536 dims, cosine distance):
    - `user_requirements` — uploaded PRDs + requirement docs (filter: `session_id`)
    - `reference_architectures` — AWS reference patterns per `app_type` (filter: `app_type`)
    - `policies` — security, compliance, tagging rules (filter: `applicable_services`)
    - `user_preferences` — past user decisions (filter: `user_id`)
    - `infra_patterns` — previously deployed + approved configs (filter: `app_type`)

- [ ] **P2-2** Embeddings + retriever (`app/context/embeddings.py`, `app/context/retrievers/retriever.py`)
  - `get_embeddings()` → `OpenAIEmbeddings(model="text-embedding-3-small")` singleton
  - `retrieve(collection, query, topK, filter_dict)` → list of chunk payload dicts

- [ ] **P2-3** Doc ingestion skill (`app/skills/requirements.py` — `ingest_requirements_doc`)
  ```
  @tool ingest_requirements_doc(file_bytes, filename, session_id)
    PDF  → PyPDFLoader
    MD/TXT → TextLoader
    → RecursiveCharacterTextSplitter(chunk_size=512, chunk_overlap=50)
    → OpenAIEmbeddings → Qdrant upsert into user_requirements
      payload: {session_id, filename, chunk_index}
  ```

- [ ] **P2-4** Requirements extraction skill (`app/skills/requirements.py` — `extract_app_requirements`)
  ```
  @tool extract_app_requirements(conversation_history, session_id)
    retrieve("user_requirements", conversation_history, topK=10, filter={session_id})
    ChatOpenAI(gpt-4o).with_structured_output(AppRequirements)
    C5 sync eval via Person 4's run_eval() → raise if score < 3
    LangSmith: @traceable span {op_type: requirements_extraction}
  ```
  - Multi-turn clarification: system prompt instructs agent to identify missing fields, ask one question at a time
  - `app_type` values: `rag_pipeline | agentic_workflow | chat_application | web_app | ml_inference | data_pipeline | api_service`

- [ ] **P2-5** Application design skill (`app/skills/design.py` — `design_application`)
  ```
  @tool design_application(app_requirements, session_id, user_id)
    Parallel RAG retrieval:
      reference_architectures  topK=3  filter: app_type
      user_requirements        topK=10 filter: session_id
      policies                 topK=10 filter: applicable_services
      user_preferences         topK=5  filter: user_id
    ChatOpenAI(gpt-4o) → AppDesign:
      architecture_summary, api_spec, data_models,
      external_clients, instrumentation_spec,
      infrastructure_derivation_table (app decision → AWS resource)
    C5 async eval via Person 4's run_eval() → warning badge if < 3.5
  ```

- [ ] **P2-6** Infra option derivation skill (`app/skills/design.py` — `derive_infra_options`)
  ```
  @tool derive_infra_options(app_design)
    parse infrastructure_derivation_table
    boto3 pricing.get_products for each derived resource
    policies RAG (topK=10, filter: applicable_services)
    ChatOpenAI(gpt-4o) → 3 InfraConfigs:
      Cost-Optimized / Latency-Optimized / Balanced
      each: resources[], total_monthly_usd, p95_latency_ms,
            scalability_ceiling_rps, trade_off_summary, compliance_satisfied[]
  ```

- [ ] **P2-7** Post-approval upserts
  - Approved `AppDesign` → `qdrant.upsert("reference_architectures", ...)`
  - User design decisions → `qdrant.upsert("user_preferences", ...)`

- [ ] **P2-8** Seed RAG collections (`scripts/ingest_reference_arches.py`, `scripts/ingest_policies.py`)
  - Reference architectures: one doc per `app_type` (7 types); run once at deploy
  - Policies: security (IMDSv2, encryption), compliance (SOC2, tagging), cost rules

- [ ] **P2-9 (stretch — optional)** Semantic prompt cache
  - `prompt_semantic_cache` collection (topK=1, cosine ≥ 0.95, 24h TTL via `expires_at` payload) + `query_semantic_cache` / `store_semantic_cache` skills
  - Referenced by detailed-specs Loop 5; descoped from v1 — skip unless ahead of schedule

### Credentials needed
| Secret | How |
|---|---|
| `OPENAI_API_KEY` | `.env` |
| `QDRANT_URL` | `.env` |
| `QDRANT_API_KEY` | `.env` |
| AWS Pricing API | IAM instance profile (boto3) |

### Depends on
- P1-2 (`AppRequirements`, `AppDesign`, `InfraConfig` schemas)
- P1-3 (`AgentState`, `Phase`, `Persona`)
- P4-2 (`run_eval()` — call after extraction + design)

### Hands off
- `AppRequirements` → Person 3 (`generate_app_code` input)
- `AppDesign` + `InfraConfig[]` → Person 3 (sandbox + provisioning input)
- `retrieve()` → Persons 3, 4 use it for policies RAG

---

## Person 3 — Sandbox + Infrastructure + Deployment

**Phases 3, 4 & 5. Owns the full "generate → test locally → provision → ship" pipeline.**

### Files owned
```
app/
├── mcp/
│   ├── terraform.py      hashicorp/terraform-mcp-server subprocess wrapper
│   └── aws.py            awslabs/aws-mcp-server subprocess wrapper
└── skills/
    ├── sandbox.py        generate_app_code, generate_docker_compose
    ├── provisioning.py   generate_hcl, run_terraform
    └── deployment.py     docker_build_push, deploy_to_ec2/ecs/lambda, app_health_check
```

### Tasks

- [ ] **P3-1** Terraform MCP wrapper (`app/mcp/terraform.py`)
  ```python
  # Wraps hashicorp/terraform-mcp-server via subprocess (JSON-RPC)
  # npm install -g @hashicorp/terraform-mcp-server  (once on host)
  def terraform_init(working_dir) → dict
  def terraform_validate(working_dir) → dict
  def terraform_plan(working_dir) → dict      # streams stdout to caller
  def terraform_apply(working_dir) → dict     # 900s timeout
  def terraform_destroy(working_dir) → dict
  # Injects user AWS creds from session env vars into subprocess env
  # Never logs AWS_SECRET_ACCESS_KEY
  ```

- [ ] **P3-2** AWS MCP wrapper (`app/mcp/aws.py`)
  ```python
  # Wraps awslabs/aws-mcp-server via subprocess (JSON-RPC)
  # pip install awslabs-mcp-server   # Python-based (AWS Labs MCP monorepo) — NOT an npm package; verify exact package name (see detailed-specs MCP-2)  (once on host)
  def cloudwatch_get_metrics(namespace, metric_name, dimensions, period) → dict
  def ec2_describe_instance_status(instance_ids) → dict
  def rds_describe_db_instances(db_ids) → dict
  def alb_describe_target_health(tg_arn) → dict
  def iam_simulate_principal_policy(role_arn, actions) → dict
  def ce_get_cost_and_usage(start, end, granularity) → dict
  ```

- [ ] **P3-3** App code generation skill (`app/skills/sandbox.py` — `generate_app_code`)
  ```
  @tool generate_app_code(app_design)
    ChatOpenAI(gpt-4o) generates full scaffold:
      main.py, models.py, {module}.py per external_client,
      middleware.py (CloudWatch instrumentation placeholder),
      config.py (env var placeholders — no real ARNs yet),
      Dockerfile, requirements.txt
    retrieve("policies", ..., topK=10) → inject security rules:
      no hardcoded secrets, CORS restricted, input validation on all endpoints
    returns dict[path → file_content]
  ```

- [ ] **P3-4** Docker Compose generation skill (`app/skills/sandbox.py` — `generate_docker_compose`)
  ```
  @tool generate_docker_compose(app_design, app_code)
    ChatOpenAI(gpt-4o) generates:
      docker-compose.yml:
        app container (from generated Dockerfile)
        LocalStack (S3/DynamoDB/Secrets Manager mocks)
        Qdrant container (if vector_db in tech_stack)
        PostgreSQL container (if database in tech_stack)
      .env.example (all vars, empty values)
      README.sandbox.md: docker compose up cmd + sample requests
    returns {docker_compose, env_example, sandbox_readme}
  ```

- [ ] **P3-5** HCL generation skill (`app/skills/provisioning.py` — `generate_hcl`)
  ```
  @tool generate_hcl(infra_config, app_design)
    retrieve("policies", str(services), topK=10, filter: applicable_services)
    ChatOpenAI(gpt-4o) → 7 HCL modules:
      modules/vpc/        CIDR 10.0.0.0/16, 2 pub + 2 priv subnets, IGW, NAT
      modules/compute/    EC2 ASG + ALB  OR  Lambda + function URL
      modules/database/   RDS Multi-AZ  OR  DynamoDB autoscaling
      modules/storage/    S3 + versioning + Intelligent-Tiering
      modules/iam/        least-privilege instance profile
      modules/monitoring/ CloudWatch log groups + alarms + SNS
      modules/secrets/    Secrets Manager ARN placeholders (never plaintext)
    S3 backend + workspace {session_id}-{stack_name} in provider.tf
  ```

- [ ] **P3-6** Terraform execution skill (`app/skills/provisioning.py` — `run_terraform`)
  ```
  @tool run_terraform(op, working_dir)
    terraform_init → terraform_validate
      FAIL: inject error into gpt-4o, regenerate HCL (max 2 retries)
    terraform_plan → stream output to AgentState
    [GATE: user approves plan]
    terraform_apply (900s timeout) → stream output
      TIMEOUT: terraform_show → surface "Destroy partial resources?" prompt
    Health checks post-apply (awslabs/aws-mcp-server, 10s × 60):
      EC2 → ok, RDS → available, ALB target → healthy, IAM → allowed
    "Infrastructure Live" → upsert InfraConfig to qdrant infra_patterns
  ```

- [ ] **P3-7** Docker build + ECR push skill (`app/skills/deployment.py`)
  ```
  @tool docker_build_push(app_code, session_id, aws_region)
    write app_code files to temp working dir
    docker build -t {session_id}-app .
    boto3 ecr.get_authorization_token
    docker tag → ECR repo URI
    docker push → ECR
    return ecr_image_uri
  ```

- [ ] **P3-8** Deploy + health check skills (`app/skills/deployment.py`)
  ```
  @tool deploy_to_ec2(ecr_image_uri, infra_resources)
    zip app → S3 app-artifacts/{session_id}/
    user data script: pulls from ECR, starts uvicorn :8000

  @tool deploy_to_ecs(ecr_image_uri, infra_resources)
    ecs_register_task_definition → ecs_update_service → wait RUNNING

  @tool deploy_to_lambda(app_code, infra_resources)
    zip → S3 → lambda_update_function_code

  @tool app_health_check(alb_endpoint)
    GET {alb_endpoint}/health (10s × 60 retries)
    → HTTP 200 = "Application Live" → return live_endpoint_url
  ```

- [ ] **P3-9** Post-deploy Qdrant upserts
  - `qdrant.upsert("reference_architectures", AppDesign)`
  - `qdrant.upsert("user_preferences", user_decisions)`

### Credentials needed
| Secret | How |
|---|---|
| `OPENAI_API_KEY` | `.env` — HCL + code generation |
| `QDRANT_URL` / `QDRANT_API_KEY` | `.env` — policies RAG + post-deploy upserts |
| User `AWS_ACCESS_KEY_ID` + `AWS_SECRET_ACCESS_KEY` | Session env vars — injected into terraform + AWS MCP subprocesses |
| `TF_STATE_BUCKET` | `.env` |
| `TF_LOCK_TABLE` | `.env` — default `terraform-state-locks` |

### MCP servers (install once on host)
```bash
npm install -g @hashicorp/terraform-mcp-server
pip install awslabs-mcp-server   # Python-based (AWS Labs MCP monorepo) — NOT an npm package; verify exact package name (see detailed-specs MCP-2)

# Terraform CLI
wget https://releases.hashicorp.com/terraform/1.9.0/terraform_1.9.0_linux_amd64.zip
unzip terraform_1.9.0_linux_amd64.zip && mv terraform /usr/local/bin/
```

### Depends on
- P1-2 (`AppDesign`, `InfraConfig` schemas)
- P1-6 (`ALL_SKILLS` list to register into)
- P2-2 (`retrieve()` for policies RAG)
- P2-5 (`AppDesign` output as input)
- P2-6 (user-selected `InfraConfig` as input)

### Hands off
- `app_code` dict → Person 1 (rendered in sandbox + deployment UI views)
- `infra_resources` (ARNs, instance IDs, ALB ARN) → Person 4 (monitoring targets)
- `app_endpoint` (live ALB URL) → Person 1 (shown in UI)

---

## Person 4 — Monitoring + Optimization + Evals + Observability

**Phase 6 + cross-cutting. CloudWatch polling, token cost tracking, gpt-4o eval judge, LangSmith tracing. Runs continuously after deployment; eval hooks wire into every other person's skills.**

### Files owned
```
app/
├── evals/
│   └── evaluator.py             run_eval() — gpt-4o judge, sync + async modes
├── observability/
│   ├── tracing.py               LangSmith setup + @traceable helpers
│   └── cost.py                  track_ai_cost + llm/api token event writers
├── tasks/
│   ├── cloudwatch_poller.py     30s CloudWatch poll loop (asyncio)
│   └── optimization_engine.py   5-min optimization loop (asyncio)
└── skills/
    ├── monitoring.py            detect_anomaly @tool
    └── optimization.py          generate_optimization, apply_recommendation @tools
```

### Tasks

- [ ] **P4-1** LangSmith observability setup (`app/observability/tracing.py`)
  - Env: `LANGCHAIN_TRACING_V2=true`, `LANGCHAIN_PROJECT=infra-saas`, `LANGCHAIN_API_KEY`
  - Zero-code auto-traces (no changes needed): every `ChatOpenAI` call, every `@tool` invocation, every LangGraph node transition
  - Manual `@traceable` wrappers to add: `detect_anomaly`, `generate_optimization`, `run_eval`, `track_ai_cost`
  - Coordinate with Persons 2 + 3 to add `@traceable` to their key skills

- [ ] **P4-2** Eval judge (`app/evals/evaluator.py`)
  ```python
  judge = ChatOpenAI(model="gpt-4o", temperature=0)

  @traceable(name="run_eval")
  def run_eval(eval_type, content) → tuple[float, str]:
    rubrics = {
      "requirements": "Score 1-5: all fields populated with specific non-generic values?",
      "app_design":   "Score 1-5: includes API spec, data models, infra derivation table?",
      "infra_config": "Score 1-5: itemized costs, latency estimate, trade-offs, compliance?",
      "optimization": "Score 1-5: specific, actionable, projected savings with evidence?",
    }
    response: "SCORE: N\nREASON: ..."
    write to DynamoDB eval_events:
      {eval_id, session_id, eval_type, model, scores, rationale, passed, timestamp}
    return (score, reason)
  ```

- [ ] **P4-3** Eval wiring (coordinate with Persons 2 + 3)
  | Where | Type | Threshold | Action on fail |
  |---|---|---|---|
  | After `extract_app_requirements` (P2) | Sync | score < 3 | Raise — agent re-asks user |
  | After `design_application` (P2) | Async | score < 3.5 | Warning badge in UI |
  | After `generate_hcl` (P3) | Sync (`terraform validate`) | binary | Regenerate HCL, max 2 retries |
  | After `generate_optimization` (P4) | Async | score < 3 | Suppress from UI |

- [ ] **P4-4** CloudWatch poller (`app/tasks/cloudwatch_poller.py` — `cloudwatch_poll`)
  ```
  asyncio.create_task — every 30s
  awslabs/aws-mcp-server cloudwatch_get_metric_statistics:
    EC2:    CPUUtilization, MemoryUtilization, NetworkIn/Out
    RDS:    DatabaseConnections, ReadLatency, WriteLatency
    ALB:    TargetResponseTime, HTTPCode_Target_5XX_Count, RequestCount
    Lambda: Duration, Errors, Throttles (if Lambda deploy)
    App:    {app_name}/AppMetrics — AppRequestLatencyMs, CacheHitRate, ActiveSessions
  boto3 ce.get_cost_and_usage (hourly) → actual infra spend
  → update AgentState.metrics_snapshot
  ```

- [ ] **P4-5** Anomaly detector (`app/skills/monitoring.py` — `detect_anomaly`)
  ```
  @traceable detect_anomaly(metrics_snapshot)
    5-min rolling baseline maintained in-process
    triggers:
      LLM token burn > 2× baseline     → st.warning
      app latency > latency_slo_ms     → st.warning
      5xx rate > 5% over 5-min window  → st.error
      infra spend > 80% budget         → st.warning
      infra spend > 100%               → st.error + require acknowledgement
  ```

- [ ] **P4-6** AI token + cost tracker (`app/observability/cost.py` — `track_ai_cost`)
  ```
  @traceable track_ai_cost(usage_metadata, operation_type, session_id)
    cost = (input_tokens × $2.50 + output_tokens × $10.00) / 1_000_000   # gpt-4o pricing (was mistakenly Claude pricing)
    write to DynamoDB ai_cost_events:
      {cost_id, session_id, operation_type, model,
       input_tokens, output_tokens, cost_usd, timestamp}
    operation_type tags: requirements / design / sandbox / hcl / recommendation / eval
    running daily total → at 80%: st.warning; at 100%: pause monitoring_analysis + async evals
  ```
  - Call `track_ai_cost` after every `ChatOpenAI` call across all skills — coordinate with Persons 2 + 3

- [ ] **P4-7** Optimization engine (`app/tasks/optimization_engine.py` loop → `app/skills/optimization.py` — `generate_optimization`)
  ```
  asyncio.create_task — every 5 min
  query DynamoDB llm_token_events + api_token_events (30-min window, session_id)
  ChatOpenAI(gpt-4o): analyse token patterns + CloudWatch metrics
  output: {id, type, description, projected_savings_pct, delta_hcl}
  recommendation types:
    model downsizing, prompt compression, semantic cache,
    EC2 right-sizing, Reserved Instance opportunity
  → run_eval("optimization", ...) → suppress if score < 3
  → surface as approval-gated card via AgentState.recommendations
  ```

- [ ] **P4-8** Apply recommendation skill (`app/skills/optimization.py` — `apply_recommendation`)
  ```
  @tool apply_recommendation(recommendation_id)
    fetch delta_hcl from recommendation
    call Person 3's generate_hcl (delta only)
    terraform_plan → [GATE: user approves] → terraform_apply
    upsert updated InfraConfig to qdrant infra_patterns
  ```

- [ ] **P4-9** Token event writers (gap: P4-7 queries `llm_token_events` + `api_token_events` but nothing writes them)
  - `llm_token_events` — write per-request LLM token usage (30-day TTL) alongside `track_ai_cost`
  - `api_token_events` — `httpx` client middleware intercepting external API calls; `{event_id, session_id, service, endpoint, tokens_sent, tokens_received, cost_usd, timestamp}` (30-day TTL); coordinate with Person 3's instrumentation spec for the generated app

- [ ] **P4-10** Reliability & fault tolerance (NFR-2 — previously unassigned)
  - CloudWatch poll: exponential backoff (base 2s, max 3 retries) → staleness badge "Last updated Xs ago"; no successful poll > 120s → "Monitoring Interrupted" alert
  - DynamoDB event writes: on failure buffer in `collections.deque(maxlen=500)` up to 60s + background retry flush; persistent failure → CloudWatch Logs DLQ `/infra-saas/token-events-dlq` — never silently drop token data
  - OpenAI API error/timeout: explicit error card with retry button — never silent empty recommendations

### Credentials needed
| Secret | How |
|---|---|
| `OPENAI_API_KEY` | `.env` — optimization + eval judge calls |
| `LANGCHAIN_API_KEY` | `.env` |
| `LANGCHAIN_PROJECT` | `.env` — `infra-saas` |
| AWS CloudWatch + Cost Explorer | IAM instance profile |
| `DYNAMO_TOKEN_EVENTS_TABLE` | `.env` — `llm_token_events` |
| `DYNAMO_AI_COST_TABLE` | `.env` — `ai_cost_events` |
| `DYNAMO_EVAL_TABLE` | `.env` — `eval_events` |

### Depends on
- P1-5 (DynamoDB tables exist)
- P1-6 (`ALL_SKILLS` list to register into)
- P3-2 (`aws.py` MCP wrapper — `cloudwatch_get_metrics`)
- P3-8 (app live, `infra_resources` with CloudWatch dimension IDs)

### Hands off
- `run_eval()` → Persons 2 + 3 call this after their key outputs
- `track_ai_cost()` → wired into every `ChatOpenAI` call across all skills
- `metrics_snapshot` + `recommendations` in `AgentState` → Person 1 renders in monitoring panel

---

## Submission Deliverables & Tests (required by project_details.md — previously unowned)

- [ ] **D-1** `README.md` — setup instructions, architecture overview, tools & APIs used, how to run locally *(Person 1)*
- [ ] **D-2** Architecture diagram — export the §5.1 system diagram from detailed-specs (digital or hand-drawn), embed in README *(Person 2)*
- [ ] **D-3** Tests (`tests/` per detailed-specs §6.1)
  - `tests/unit/test_extract_requirements.py` *(Person 2)*
  - `tests/unit/test_derive_infra.py` *(Person 2)*
  - `tests/unit/test_generate_hcl.py` *(Person 3)*
  - `tests/integration/test_requirements_loop.py` — Loop 1 end-to-end with real gpt-4o *(Person 2)*
  - `tests/integration/test_sandbox_loop.py` — Loop 3 docker-compose generation *(Person 3)*
  - Unit coverage for `run_eval` response parsing, cost math, anomaly thresholds *(Person 4)*
- [ ] **D-4** Demo video — 5–10 min screen recording of the full flow (NL input → design → sandbox → deploy → recommendation; target < 12 min per success metrics); YouTube unlisted or Drive *(all)*
- [ ] **D-5** Reflection note — what worked, what didn't, key design decisions, what you'd improve *(all)*
- [ ] **D-6** End-to-end dry run + teardown — full demo rehearsal against a real AWS account, then `terraform destroy` verified clean (no orphaned resources / surprise bills) *(Person 3 leads)*

---

## Shared Contracts

**AgentState field ownership:**

| Field | Written by | Read by |
|---|---|---|
| `app_requirements` | Person 2 | Persons 2, 3, 1 (UI) |
| `app_design` | Person 2 | Persons 2, 3, 1 (UI) |
| `infra_options` | Person 2 | Persons 3, 1 (UI) |
| `app_code` | Person 3 | Persons 3, 1 (UI) |
| `selected_infra` | Person 3 (from gate) | Person 3 |
| `infra_resources` | Person 3 | Persons 4, 1 (UI) |
| `app_endpoint` | Person 3 | Persons 4, 1 (UI) |
| `metrics_snapshot` | Person 4 | Persons 4, 1 (UI) |
| `recommendations` | Person 4 | Persons 4, 1 (UI) |
| `total_ai_cost_usd` | Person 4 | Person 1 (UI) |

**Rules everyone must follow:**
- Import all Pydantic models from `app/db/schemas.py` — never redefine locally
- Register skills into `ALL_SKILLS` in `app/agents/orchestrator.py`
- Use `retrieve()` from `app/context/retrievers/retriever.py` — never instantiate `QdrantClient` directly
- Never hardcode AWS credentials — IAM instance profile for platform; session env vars for user target
- All generated HCL must reference Secrets Manager ARNs, never plaintext values
- Call `track_ai_cost(response.usage_metadata, operation_type, session_id)` after every `ChatOpenAI` call

---

## Environment Variables

```bash
# OpenAI (everyone)
OPENAI_API_KEY=

# LangSmith (Person 4, auto-traces everything)
LANGCHAIN_TRACING_V2=true
LANGCHAIN_PROJECT=infra-saas
LANGCHAIN_API_KEY=

# Qdrant (Persons 2, 3)
QDRANT_URL=
QDRANT_API_KEY=

# AWS — region only; keys come from IAM instance profile or session env vars
AWS_DEFAULT_REGION=us-east-1

# Terraform state (Person 3)
TF_STATE_BUCKET=
TF_LOCK_TABLE=terraform-state-locks

# DynamoDB tables (Persons 1, 4)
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

## MCP Servers — Install Once on Host

```bash
# Person 3
npm install -g @hashicorp/terraform-mcp-server
pip install awslabs-mcp-server   # Python-based (AWS Labs MCP monorepo) — NOT an npm package; verify exact package name (see detailed-specs MCP-2)

# Terraform CLI
wget https://releases.hashicorp.com/terraform/1.9.0/terraform_1.9.0_linux_amd64.zip
unzip terraform_1.9.0_linux_amd64.zip && mv terraform /usr/local/bin/
```
