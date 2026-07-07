# Agent Infrastructure SaaS — Developer Task Breakdown
**Date:** 2026-06-30

Teams can work in parallel after Team 0 finishes. Each task lists exact files to own, credentials/MCPs needed, and what it hands off to downstream teams.

---

## Dependency Order

```
Team 0 (Foundation)
    │
    ├──► Team 1 (Requirements)     Phase 1 — Loop 1
    ├──► Team 2 (Design + RAG)     Phase 2 — Loop 2
    ├──► Team 3 (Sandbox)          Phase 3 — Loop 3
    ├──► Team 4 (Infra + Terraform) Phase 4 — Loop 4 (part A)
    ├──► Team 5 (Deploy)           Phase 5 — Loop 4 (part B)
    ├──► Team 6 (Monitoring)       Phase 6 — Loop 5
    ├──► Team 7 (UI / Streamlit)   runs alongside all teams
    └──► Team 8 (Evals + Observability)  cross-cutting, runs alongside all teams
```

---

## Team 0 — Foundation (Blocks Everything)

**Do this first. All other teams depend on these files being stable.**

### Tasks

- [ ] **T0-1** Initialise Poetry project
  - `pyproject.toml` with all deps (see §6.9 in design doc)
  - `.env.example` — all required vars with empty values
  - `README.md` — local setup instructions

- [ ] **T0-2** Shared data models (`app/db/schemas.py`)
  - `AppRequirements`, `AppDesign`, `InfraConfig`, `TechStack`, `APIEndpoint`, `LoadProfile`, `InfraResource`
  - These are the contracts between teams — freeze before other teams start

- [ ] **T0-3** AgentState + Phase constants (`app/state.py`, `app/persona.py`)
  - `AgentState` TypedDict with all fields
  - `Phase` constants: `REQUIREMENTS / DESIGN / SANDBOX / INFRA_SELECT / DEPLOYMENT / MONITORING`
  - `Persona` enum: `SA / PM / VIBECODER`

- [ ] **T0-4** AWS credential setup
  - IAM instance profile on EC2 host (for platform's own AWS access) — **no hardcoded keys**
  - User AWS creds: accepted as session-scoped env vars `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`
  - Injected into terraform-mcp-server subprocess at runtime; cleared on session end
  - Terraform state backend: S3 bucket (SSE-S3, public access blocked) + DynamoDB lock table `terraform-state-locks`
  - Workspace per session: `{session_id}-{stack_name}`

- [ ] **T0-5** DynamoDB table setup (`app/db/dynamo.py`, `scripts/setup_dynamo_tables.py`)
  - Tables to create: `langgraph-checkpoints`, `llm_token_events`, `ai_cost_events`, `eval_events`, `api_token_events`
  - Script creates tables if they don't exist; idempotent

- [ ] **T0-6** Orchestrator skeleton (`app/agents/orchestrator.py`, `app/agents/checkpointer.py`)
  - `build_orchestrator(checkpointer)` → `create_react_agent(ChatOpenAI("gpt-4o"), tools=[], checkpointer)`
  - `ALL_SKILLS = []` — placeholder list; each team appends their skills
  - `DynamoDBSaver` wired to `langgraph-checkpoints` table

### Credentials needed
| Secret | Where | How |
|---|---|---|
| `OPENAI_API_KEY` | `.env` / Secrets Manager | All LLM + embedding calls |
| `AWS_DEFAULT_REGION` | `.env` | boto3 default |
| Platform AWS access | IAM instance profile (no key in env) | EC2 host role |

### Hands off
- Stable `schemas.py` → Teams 1–6 can import models
- Stable `state.py` → Teams 1–6 + Team 7 can use Phase/Persona
- Working `orchestrator.py` skeleton → Teams 1–6 register their skills into `ALL_SKILLS`
- DynamoDB tables live → Teams 6, 8 can write to them

---

## Team 1 — Requirements Gathering (Phase 1, Loop 1)

### Files owned
```
app/skills/requirements.py
app/rag/client.py
app/rag/embeddings.py
app/rag/retriever.py
app/rag/ingest.py
scripts/setup_qdrant_collections.py
```

### Tasks

- [ ] **T1-1** Qdrant client + collections (`app/rag/client.py`)
  - `QdrantClient` singleton (URL + API key from env)
  - Create all 5 collections on init if not present:
    - `user_requirements` (1536 dims, cosine)
    - `reference_architectures` (1536 dims, cosine)
    - `policies` (1536 dims, cosine)
    - `user_preferences` (1536 dims, cosine)
    - `infra_patterns` (1536 dims, cosine)

- [ ] **T1-2** Embeddings + retriever (`app/rag/embeddings.py`, `app/rag/retriever.py`)
  - `OpenAIEmbeddings(model="text-embedding-3-small")` singleton
  - `retrieve(collection, query, topK, filter_dict)` → list of chunk dicts

- [ ] **T1-3** Doc ingestion skill (`app/skills/requirements.py` — `ingest_requirements_doc`)
  ```
  @tool ingest_requirements_doc(file_bytes, filename, session_id)
    PDF  → PyPDFLoader
    MD/TXT → TextLoader
    → RecursiveCharacterTextSplitter(chunk_size=512, chunk_overlap=50)
    → OpenAIEmbeddings → Qdrant upsert into user_requirements
           payload: {session_id, filename, chunk_index}
  ```

- [ ] **T1-4** Requirements extraction skill (`app/skills/requirements.py` — `extract_app_requirements`)
  ```
  @tool extract_app_requirements(conversation_history, session_id)
    retrieve user_requirements (topK=10, filter: session_id)
    ChatOpenAI(gpt-4o).with_structured_output(AppRequirements)
    _eval_requirements(result) → score; raise if < 3
  ```

- [ ] **T1-5** Multi-turn clarification prompt in orchestrator
  - System prompt tells agent: identify missing AppRequirements fields, ask one question at a time
  - Continues until `extract_app_requirements` passes eval

- [ ] **T1-6** Seed RAG collections (`scripts/ingest_reference_arches.py`, `scripts/ingest_policies.py`)
  - Ingest AWS reference architecture docs per `app_type` into `reference_architectures`
  - Ingest security/compliance/tagging policy docs into `policies`
  - Run once at deploy; idempotent

### Credentials needed
| Secret | Where |
|---|---|
| `OPENAI_API_KEY` | `.env` |
| `QDRANT_URL` | `.env` |
| `QDRANT_API_KEY` | `.env` |

### Depends on
- T0-2 (`AppRequirements` schema)
- T0-3 (`AgentState`, `Phase`)

### Hands off
- `AppRequirements` object → Team 2 (`design_application`)
- Working `retrieve()` function → Teams 2, 4, 6 use it

---

## Team 2 — Application Design (Phase 2, Loop 2)

### Files owned
```
app/skills/design.py
```

### Tasks

- [ ] **T2-1** Application design skill (`design_application`)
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
      infrastructure_derivation_table
  ```

- [ ] **T2-2** Infra option derivation skill (`derive_infra_options`)
  ```
  @tool derive_infra_options(app_design)
    parse infrastructure_derivation_table
    boto3 pricing.get_products for each derived AWS resource
    policies RAG (topK=10) → compliance constraints
    ChatOpenAI(gpt-4o) → 3 InfraConfigs:
      Cost-Optimized / Latency-Optimized / Balanced
      each: resources[], total_monthly_usd, p95_latency_ms,
            scalability_ceiling_rps, trade_off_summary,
            compliance_satisfied[]
  ```

- [ ] **T2-3** Upsert approved design to RAG
  - On user approval: `qdrant.upsert("reference_architectures", AppDesign)`
  - On user preference noted: `qdrant.upsert("user_preferences", decision)`

### Credentials needed
| Secret | Where |
|---|---|
| `OPENAI_API_KEY` | `.env` |
| `QDRANT_URL` / `QDRANT_API_KEY` | `.env` |
| AWS (boto3 Pricing API) | IAM instance profile |

### Depends on
- T0-2 (`AppDesign`, `InfraConfig` schemas)
- T1-2 (retriever)
- T1-1 (Qdrant collections exist)

### Hands off
- `AppDesign` → Teams 3, 4
- `InfraConfig[]` (3 options) → Team 4 (user selects one)

---

## Team 3 — Sandbox Testing (Phase 3, Loop 3)

### Files owned
```
app/skills/sandbox.py
```

### Tasks

- [ ] **T3-1** App code generation skill (`generate_app_code`)
  ```
  @tool generate_app_code(app_design)
    ChatOpenAI(gpt-4o) generates full app scaffold:
      main.py, models.py, {module}.py per external_client,
      middleware.py (CloudWatch instrumentation placeholder),
      config.py (env var placeholders — no real ARNs yet),
      Dockerfile, requirements.txt
    policies RAG: inject security rules
      (no hardcoded secrets, CORS restricted, input validation)
    returns dict[path → file_content]
  ```

- [ ] **T3-2** Docker Compose generation skill (`generate_docker_compose`)
  ```
  @tool generate_docker_compose(app_design, app_code)
    ChatOpenAI(gpt-4o) generates:
      docker-compose.yml:
        app container (from Dockerfile)
        LocalStack (S3 / DynamoDB / Secrets Manager mocks)
        Qdrant container (if vector_db in tech_stack)
        PostgreSQL container (if database in tech_stack)
      .env.example (all vars, empty values)
      README.sandbox.md:
        docker compose up command
        sample requests per endpoint
        what to verify per user story
    returns {docker_compose, env_example, sandbox_readme}
  ```

- [ ] **T3-3** Sandbox health poll helper (Vibecoder persona)
  - `GET http://localhost:8000/health` → return status string
  - Called from UI when user clicks "Test It"

### Credentials needed
| Secret | Where |
|---|---|
| `OPENAI_API_KEY` | `.env` |
| `QDRANT_URL` / `QDRANT_API_KEY` | `.env` (for policies RAG) |

### Depends on
- T0-2 (`AppDesign` schema)
- T2-1 (AppDesign output)
- T1-2 (retriever — policies collection)

### Hands off
- `app_code` dict + `sandbox_artifacts` → Team 4 (deployment uses same generated code)
- `docker-compose.yml` → Team 7 (shown in Streamlit sandbox view)

---

## Team 4 — Infrastructure Provisioning (Phase 4, Loop 4 — Part A)

### Files owned
```
app/skills/provisioning.py
app/mcp/terraform.py
```

### Tasks

- [ ] **T4-1** Terraform MCP wrapper (`app/mcp/terraform.py`)
  ```python
  # subprocess wrapper around hashicorp/terraform-mcp-server
  # Install: npm install -g @hashicorp/terraform-mcp-server
  def terraform_init(working_dir)   → dict
  def terraform_validate(working_dir) → dict
  def terraform_plan(working_dir)   → dict   # stream stdout to caller
  def terraform_apply(working_dir)  → dict   # 900s timeout
  def terraform_destroy(working_dir) → dict
  # Injects user AWS creds from session env vars into subprocess env
  # Never logs AWS_SECRET_ACCESS_KEY
  ```

- [ ] **T4-2** HCL generation skill (`generate_hcl`)
  ```
  @tool generate_hcl(infra_config, app_design)
    policies RAG (topK=10, filter: applicable_services)
    ChatOpenAI(gpt-4o) → 7 HCL modules:
      modules/vpc/        CIDR 10.0.0.0/16, 2 pub + 2 priv subnets, IGW, NAT
      modules/compute/    EC2 ASG + ALB  OR  Lambda + function URL
      modules/database/   RDS Multi-AZ  OR  DynamoDB autoscaling
      modules/storage/    S3 + versioning + Intelligent-Tiering
      modules/iam/        least-privilege instance profile
      modules/monitoring/ CloudWatch log groups + alarms + SNS
      modules/secrets/    Secrets Manager ARN placeholders
    Security rules baked in: IMDSv2 required, RDS encrypted,
      no public S3, API keys → Secrets Manager ARNs (never plaintext)
    S3 backend + workspace {session_id}-{stack_name} in provider.tf
  ```

- [ ] **T4-3** Terraform execution skill (`run_terraform`)
  ```
  @tool run_terraform(op, working_dir)
    terraform_init → terraform_validate
    FAIL: inject error into gpt-4o, regenerate HCL (max 2 retries)
    PASS: terraform_plan → stream to caller
    THEN (after user gate): terraform_apply (900s timeout)
    TIMEOUT: terraform_show → surface "Destroy partial?" prompt
  ```

### Credentials needed
| Secret | Where | Notes |
|---|---|---|
| `OPENAI_API_KEY` | `.env` | HCL generation |
| `QDRANT_URL` / `QDRANT_API_KEY` | `.env` | Policies RAG |
| User `AWS_ACCESS_KEY_ID` + `AWS_SECRET_ACCESS_KEY` | session env vars | Injected into terraform subprocess |
| `TF_STATE_BUCKET` | `.env` | S3 backend bucket name |
| `TF_LOCK_TABLE` | `.env` | Default: `terraform-state-locks` |

### MCP Server
```bash
# Install (run once on host)
npm install -g @hashicorp/terraform-mcp-server
# Also install Terraform CLI
wget https://releases.hashicorp.com/terraform/1.9.0/terraform_1.9.0_linux_amd64.zip
```

### Depends on
- T0-2 (`InfraConfig` schema)
- T2-2 (`derive_infra_options` output — user-selected `InfraConfig`)
- T1-2 (policies retriever)

### Hands off
- Terraform output (resource ARNs, endpoints) → Team 5 (app deployment target)
- `infra_resources` dict → Team 6 (monitoring target IDs)
- Upsert approved `InfraConfig` to Qdrant `infra_patterns`

---

## Team 5 — Application Deployment (Phase 5, Loop 4 — Part B)

### Files owned
```
app/skills/deployment.py
app/mcp/aws.py
```

### Tasks

- [ ] **T5-1** AWS MCP wrapper (`app/mcp/aws.py`)
  ```python
  # subprocess wrapper around awslabs/aws-mcp-server
  # Install: npm install -g @aws/aws-mcp-server
  def cloudwatch_get_metrics(namespace, metric_name, dimensions, period) → dict
  def ec2_describe_instance_status(instance_ids) → dict
  def rds_describe_db_instances(db_ids) → dict
  def alb_describe_target_health(tg_arn) → dict
  def iam_simulate_principal_policy(role_arn, actions) → dict
  def ce_get_cost_and_usage(start, end, granularity) → dict
  ```

- [ ] **T5-2** Docker build + ECR push skill
  ```
  @tool docker_build_push(app_code, session_id, aws_region)
    write app_code files to temp working dir
    docker build -t {session_id}-app .
    ecr_get_authorization_token (boto3)
    docker tag → ECR repo URI
    docker push → ECR
    return ecr_image_uri
  ```

- [ ] **T5-3** Deploy to infra skills (one per compute type)
  ```
  @tool deploy_to_ec2(ecr_image_uri, infra_resources)
    zip app → S3 app-artifacts/{session_id}/
    user data script: pulls image from ECR, starts uvicorn :8000

  @tool deploy_to_ecs(ecr_image_uri, infra_resources)
    ecs_register_task_definition
    ecs_update_service → wait RUNNING

  @tool deploy_to_lambda(app_code, infra_resources)
    zip code → S3
    lambda_update_function_code from S3 zip
  ```

- [ ] **T5-4** Health check skill
  ```
  @tool app_health_check(alb_endpoint)
    GET {alb_endpoint}/health (10s × 60 retries)
    → HTTP 200 = "Application Live"
    return live_endpoint_url
  ```

- [ ] **T5-5** Post-deploy Qdrant upsert
  - `qdrant.upsert("reference_architectures", AppDesign)` — approved design
  - `qdrant.upsert("user_preferences", user_decisions)` — for future sessions

### Credentials needed
| Secret | Where | Notes |
|---|---|---|
| User `AWS_ACCESS_KEY_ID` + `AWS_SECRET_ACCESS_KEY` | session env vars | ECR push, ECS/Lambda deploy |
| `AWS_DEFAULT_REGION` | `.env` | ECR registry region |
| `QDRANT_URL` / `QDRANT_API_KEY` | `.env` | Post-deploy upsert |

### MCP Server
```bash
npm install -g @aws/aws-mcp-server
```

### Depends on
- T4-3 (infra live, `infra_resources` with ARNs)
- T3-1 (`app_code` from sandbox generation)
- T0-2 (`AppDesign`, `InfraConfig` schemas)

### Hands off
- `app_endpoint` (live ALB URL) → Team 7 (shown in UI)
- `infra_resources` (instance IDs, RDS endpoint, ALB ARN) → Team 6 (monitoring targets)

---

## Team 6 — Monitoring + Optimization (Phase 6, Loop 5)

### Files owned
```
app/skills/monitoring.py
app/skills/optimization.py
app/ui/monitoring_panel.py
```

### Tasks

- [ ] **T6-1** CloudWatch poller (`cloudwatch_poll`)
  ```
  asyncio.create_task — every 30s
  awslabs/aws-mcp-server cloudwatch_get_metric_statistics:
    EC2:    CPUUtilization, MemoryUtilization, NetworkIn/Out
    RDS:    DatabaseConnections, ReadLatency, WriteLatency
    ALB:    TargetResponseTime, HTTPCode_Target_5XX_Count, RequestCount
    Lambda: Duration, Errors, Throttles (if Lambda deploy)
    App:    {app_name}/AppMetrics — AppRequestLatencyMs, CacheHitRate, etc.
  boto3 ce.get_cost_and_usage (hourly) → actual infra spend
  → update AgentState.metrics_snapshot
  ```

- [ ] **T6-2** Anomaly detector (`detect_anomaly`)
  ```
  @traceable detect_anomaly(metrics_snapshot)
    5-min rolling baseline maintained in-process
    triggers:
      LLM token burn > 2× baseline     → st.warning
      app latency > latency_slo_ms     → st.warning
      5xx rate > 5% over 5-min window  → st.error
      infra spend > 80% monthly budget → st.warning
      infra spend > 100%               → st.error + pause
  ```

- [ ] **T6-3** AI token interceptor (`track_ai_cost`)
  ```
  @traceable track_ai_cost(usage_metadata, operation_type, session_id)
    input: response.usage_metadata from ChatOpenAI call
    compute cost: (input_tokens × $0.003 + output_tokens × $0.015) / 1000
    write to DynamoDB ai_cost_events:
      {cost_id, session_id, operation_type, model,
       input_tokens, output_tokens, cost_usd, timestamp}
    running daily total → at 100%: signal orchestrator to pause
      monitoring_analysis + async evals
  ```

- [ ] **T6-4** Optimization engine (`generate_optimization`)
  ```
  asyncio.create_task — every 5 min
  query DynamoDB llm_token_events + api_token_events (30-min window)
  ChatOpenAI(gpt-4o):
    analyse token patterns + CloudWatch metrics
    output: {id, type, description, projected_savings_pct, delta_hcl}
  recommendation types:
    model downsizing, prompt compression, semantic cache,
    EC2 right-sizing, Reserved Instance opportunity
  → Team 8 evals; suppress if score < 3
  → surface as approval-gated card in UI
  ```

- [ ] **T6-5** Apply recommendation skill (`apply_recommendation`)
  ```
  @tool apply_recommendation(recommendation_id)
    fetch delta_hcl from recommendation
    generate_hcl (delta only) → terraform_plan → [GATE] → terraform_apply
    upsert updated InfraConfig to qdrant infra_patterns
  ```

### Credentials needed
| Secret | Where | Notes |
|---|---|---|
| `OPENAI_API_KEY` | `.env` | Optimization LLM call |
| AWS (CloudWatch, Cost Explorer, DynamoDB) | IAM instance profile | Polling + token storage |
| `DYNAMO_TOKEN_EVENTS_TABLE` | `.env` | `llm_token_events` |
| `DYNAMO_AI_COST_TABLE` | `.env` | `ai_cost_events` |

### Depends on
- T5-4 (app live, `infra_resources` with CloudWatch dimension IDs)
- T4-1 (AWS MCP wrapper — `cloudwatch_get_metrics`)
- T0-5 (DynamoDB tables exist)

### Hands off
- `metrics_snapshot` + `recommendations` → Team 7 (monitoring panel renders these)
- `track_ai_cost` → Team 8 (wired as LangSmith `@traceable`)

---

## Team 7 — Streamlit UI + Persona Layer (runs throughout)

### Files owned
```
app/main.py
app/ui/chat.py
app/ui/phase_views.py
app/ui/monitoring_panel.py
```

### Tasks

- [ ] **T7-1** Main app shell (`app/main.py`)
  - Persona selector on first load (SA / PM / Vibecoder)
  - Phase router: reads `AgentState.phase` → calls the right `render_*` function
  - Session init: `build_orchestrator()`, `DynamoDBSaver` config, `session_id` generation
  - `st_autorefresh(interval=30000)` for monitoring phase

- [ ] **T7-2** Chat panel (`app/ui/chat.py`)
  - `st.chat_input` → `graph.invoke({"messages": [...]}, config)`
  - `st.file_uploader(type=["pdf","md","txt"])` → `graph.invoke({"tool": "ingest_requirements_doc", ...})`
  - `st.chat_message` rendering for message history

- [ ] **T7-3** Phase view: Requirements (`render_requirements_phase`)
  - SA: full `AppRequirements` JSON in `st.code`
  - PM: plain-English summary paragraph
  - Vibecoder: pre-filled summary card, `st.button("Confirm")`

- [ ] **T7-4** Phase view: Application Design (`render_design_phase`)
  - `st.markdown(app_design.architecture_summary)`
  - `st.expander("Infrastructure Derivation")` — derivation table
  - SA: full API spec + data models
  - PM: "Your app handles /query, uses FastAPI + RDS"
  - Vibecoder: "Here's what we'll build. Looks good?"
  - `st.button("Approve Design")` + `st.button("Request Changes")`

- [ ] **T7-5** Phase view: Sandbox (`render_sandbox_phase`)
  - `st.code(docker_compose, language="yaml")`
  - `st.markdown(sandbox_readme)` with sample requests
  - Vibecoder: `st.button("Test It")` → health poll → `st.success/error`
  - `st.button("Ready to Deploy")`

- [ ] **T7-6** Phase view: Infra Selection (`render_infra_select_phase`)
  - 3 `st.container(border=True)` cards per InfraConfig
  - SA: full resource table + derivation rationale
  - PM: cost/risk comparison
  - Vibecoder: "Cheapest" / "Fastest" / "Best Value" labels
  - `st.button("Select")` per card → `Command(resume=cfg.label)`

- [ ] **T7-7** Phase view: Deployment (`render_deployment_phase`)
  - Terraform plan: `st.code(plan_diff, language="hcl")`; `st.button("Approve & Provision")`
  - App code review: `st.code` per file + `st.expander` per module
  - `st.status()` per resource during apply + deploy
  - "Application Live" → show ALB endpoint URL

- [ ] **T7-8** Monitoring panel (`app/ui/monitoring_panel.py`)
  ```
  st.tabs(["App Metrics", "Infra Metrics", "AI Costs", "Recommendations", "Evals"])
    App Metrics:    st.metric(latency_p95, cache_hit_rate, active_sessions)
                    st.line_chart(request_volume_history)
    Infra Metrics:  st.metric(ec2_cpu, rds_connections, alb_5xx_rate)
    AI Costs:       st.metric(daily_ai_spend vs budget)
                    st.bar_chart(cost_by_operation_type)
    Recommendations: approval cards with projected savings + st.button("Apply")
    Evals:          pass rate table, last 5 failures
  ```

- [ ] **T7-9** Trust Mode toggle
  - `st.toggle("Trust Mode")` in sidebar settings
  - `st.number_input("Auto-approve threshold ($)")` default $10
  - Stored in `AgentState`; consulted before every approval gate

### Depends on
- T0-3 (`Phase`, `Persona` constants)
- T0-6 (orchestrator `graph` object + `Command(resume=...)`)
- All teams' `render_*` functions consume their phase outputs from `AgentState`

---

## Team 8 — Evals + Observability (cross-cutting, runs throughout)

### Files owned
```
app/agents/evaluator.py
```

### Tasks

- [ ] **T8-1** LangSmith setup
  - Set `LANGCHAIN_TRACING_V2=true`, `LANGCHAIN_PROJECT=infra-saas`, `LANGCHAIN_API_KEY` in env
  - Zero-code auto-traces: every `ChatOpenAI` call, every `@tool` invocation, every LangGraph node
  - Manual `@traceable` wrappers on: `detect_anomaly`, `generate_optimization`, `run_eval`, `track_ai_cost`

- [ ] **T8-2** Eval judge (`app/agents/evaluator.py`)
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
    response → SCORE: N\nREASON: ...
    write to DynamoDB eval_events
    return (score, reason)
  ```

- [ ] **T8-3** Wire evals into each skill (coordinate with each team)
  | Call site | Mode | Threshold | Action on fail |
  |---|---|---|---|
  | After `extract_app_requirements` (Team 1) | Sync | score < 3 | Raise — re-ask user |
  | After `design_application` (Team 2) | Async | score < 3.5 | Warning badge in UI |
  | After `generate_hcl` (Team 4) | Sync (`terraform validate`) | binary fail | Regenerate HCL (max 2 retries) |
  | After `generate_optimization` (Team 6) | Async | score < 3 | Suppress from UI |

- [ ] **T8-4** AI cost tracking integration (coordinate with Team 6)
  - Wrap every `ChatOpenAI` call in orchestrator + skills with `track_ai_cost(response.usage_metadata, operation_type, session_id)`
  - `operation_type` tags: `requirements / design / sandbox / hcl / recommendation / eval`
  - At 80% daily budget → `st.warning` in sidebar; at 100% → pause `monitoring_analysis` + async evals

### Credentials needed
| Secret | Where |
|---|---|
| `LANGCHAIN_API_KEY` | `.env` |
| `LANGCHAIN_PROJECT` | `.env` — set to `infra-saas` |
| `OPENAI_API_KEY` | `.env` (eval judge calls) |
| AWS DynamoDB write | IAM instance profile |

### Depends on
- T0-5 (DynamoDB `eval_events` table)
- T0-6 (orchestrator wired, LangSmith auto-traces on)

---

## Shared Interfaces (contract between teams)

**AgentState fields each team reads/writes:**

| Field | Written by | Read by |
|---|---|---|
| `app_requirements` | Team 1 | Teams 2, 7 |
| `app_design` | Team 2 | Teams 3, 4, 7 |
| `infra_options` | Team 2 | Teams 4, 7 |
| `app_code` | Team 3 | Teams 4, 5, 7 |
| `sandbox_artifacts` | Team 3 | Team 7 |
| `selected_infra` | Team 4 (from user gate) | Teams 4, 5 |
| `infra_resources` | Team 4 | Teams 5, 6 |
| `app_endpoint` | Team 5 | Teams 6, 7 |
| `metrics_snapshot` | Team 6 | Teams 7, 8 |
| `recommendations` | Team 6 | Teams 7, 8 |
| `total_ai_cost_usd` | Team 6/8 | Teams 7, 8 |

**All teams must:**
- Import `AppRequirements`, `AppDesign`, `InfraConfig` from `app/db/schemas.py` — never redefine
- Register skills into `ALL_SKILLS` list in `app/agents/orchestrator.py`
- Use `retrieve()` from `app/rag/retriever.py` — never instantiate QdrantClient directly
- Never hardcode AWS credentials — use IAM instance profile or session env vars

---

## Environment Variables Quick Reference

```bash
# OpenAI (all teams)
OPENAI_API_KEY=

# LangSmith (Team 8, auto-traces everything)
LANGCHAIN_TRACING_V2=true
LANGCHAIN_PROJECT=infra-saas
LANGCHAIN_API_KEY=

# Qdrant (Teams 1, 2, 4, 5)
QDRANT_URL=
QDRANT_API_KEY=

# AWS region (Teams 4, 5, 6)
AWS_DEFAULT_REGION=us-east-1
# AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY are NOT set here
# They come from IAM instance profile (platform) or session env vars (user target)

# Terraform state (Team 4)
TF_STATE_BUCKET=
TF_LOCK_TABLE=terraform-state-locks

# DynamoDB tables (Teams 6, 8)
DYNAMO_CHECKPOINT_TABLE=langgraph-checkpoints
DYNAMO_TOKEN_EVENTS_TABLE=llm_token_events
DYNAMO_AI_COST_TABLE=ai_cost_events
DYNAMO_EVAL_TABLE=eval_events

# App config (Teams 6, 7)
DAILY_AI_BUDGET_USD=10.00
PERSONA=vibecoder
```

---

## MCP Servers — Install Once on Host

```bash
# Terraform MCP (Team 4)
npm install -g @hashicorp/terraform-mcp-server

# AWS MCP (Team 5, used by Team 6 too)
npm install -g @aws/aws-mcp-server

# Terraform CLI
wget https://releases.hashicorp.com/terraform/1.9.0/terraform_1.9.0_linux_amd64.zip
unzip terraform_1.9.0_linux_amd64.zip && mv terraform /usr/local/bin/
```
