# RunwayAI — Complete Repository Guide

This document explains **every part of this repository** in plain language, folder by folder, then walks through
how the whole system works end-to-end. It is written for someone who has never seen this codebase before.

RunwayAI is a chat-driven agent (built with **LangGraph** + a **Streamlit** UI) that takes a plain-English app idea
from a user and walks it through 6 phases — requirements → design → sandbox code → infra selection → deployment →
monitoring — provisioning real AWS infrastructure with **Terraform** along the way.

---

## 1. Top-Level Layout

```
app/                  the entire application (Python package)
scripts/              one-off / operational CLI scripts (setup, seed, check, destroy infra)
templates/            Jinja2 Terraform (*.tf.j2) templates used to generate infra code
docs/                 design docs (this file included)
config.yaml           central runtime config (LLM, embedder, checkpointer, memory, mcp, evals)
mcp_servers.json      generic MCP server definitions (github, filesystem via npx) — not yet wired into the agent
.terraform_workspaces/  generated per-session Terraform working directories
.checkpoints.db        default SQLite file for LangGraph checkpointing (conversation state)
.local/dummy_store.db  local SQLite "dummy bundle" store (temporary stand-in, see below)
.sandbox_out/          example of generated sandbox output (FastAPI+Mangum app, Dockerfile, docker-compose)
.claude/               Claude Code settings only — no project-specific skills/agents defined here
```

There is no CI/CD pipeline file — deployment is driven interactively through the chat agent or manually via the
`scripts/` CLI tools.

---

## 2. Config & Entry Point (read these first)

### `config.yaml`
The single source of runtime configuration, loaded once by `app/config.py`. Controls:
- Which LLM/embedder provider and models to use (`llm`, `embedder`, `reasoning_llm`, `eval_llm`)
- Which **checkpointer** backend persists conversation state (`memory` / `sqlite` / `dynamodb`)
- Short-term **memory** compaction thresholds (`summarize_threshold`, `keep_last_messages`)
- MCP settings and eval settings

### `app/config.py`
Loads `config.yaml` once into a module-level `config` dict that every other module imports from.

### `app/main.py` — the entry point
A Streamlit app. On each page load it:
1. Generates or restores a `session_id` from the URL query params (so a browser refresh doesn't lose your place) —
   this `session_id` doubles as the LangGraph `thread_id`.
2. Calls `ensure_collections()` once per session to make sure the Qdrant vector DB collections exist.
3. Builds the LangGraph orchestrator via `build_orchestrator(checkpointer=get_checkpointer())` and caches it in
   `st.session_state` so it isn't rebuilt on every rerun.
4. Shows a persona picker (Solutions Architect / PM / Vibecoder) on first load.
5. Shows a sidebar: `user_id` field (placeholder for future personalization), a "Trust Mode" toggle + $ threshold
   (to auto-approve low-cost actions), and "Start Over".
6. Reads `graph.get_state(config)` each rerun. If the graph is paused on an `interrupt()`, stashes it as
   `state["_pending_interrupt"]`.
7. Dispatches to one of 6 phase-rendering functions in `app/ui/phase_views.py`, keyed by `state["phase"]`.

### `app/state.py` — the shared state schema
- `Phase`: the 6 phase names — `REQUIREMENTS, DESIGN, SANDBOX, INFRA_SELECT, DEPLOYMENT, MONITORING`.
- `AgentState(TypedDict)`: the LangGraph custom state. Holds the chat `messages` (via LangGraph's `add_messages`
  reducer), the ReAct loop's `remaining_steps`, short-term memory fields (`conversation_summary`,
  `summarized_up_to`), every phase's output (`app_requirements`, `app_design`, `app_code`, `sandbox_artifacts`,
  `infra_options`, `selected_infra`, `infra_resources`, `app_endpoint`), monitoring fields, cost-tracking fields,
  and trust-mode fields.

### `app/db/schemas.py` — the data contracts
Pydantic models that define every structured object the LLM produces or the system stores:
`TechStack`, `APIEndpoint`, `LoadProfile`, `AppRequirements`, `AppDesign`, `InfraResource`, `InfraConfig`,
`SandboxArtifacts`, `Recommendation`. Notably:
```
COMPUTE_TARGET_BY_LABEL = {"cost_optimized": "ec2", "balanced": "lambda", "latency_optimized": "lambda"}
```
This single mapping decides whether a chosen infra tier deploys to **EC2** or **Lambda** — it drives both the
Terraform template gating and the deployment-skill's choice of deploy function.

### `app/persona.py`
`Persona` enum (`SA`, `PM`, `VIBECODER`) with label/description text. Controls how much technical detail the UI
shows in each phase (e.g. an SA sees raw JSON/HCL/ARNs, a PM sees cost and plain-English framing, a Vibecoder gets
a minimal one-click experience).

---

## 3. Supporting Folders (infrastructure of the codebase itself)

### `app/llm/factory.py` — LLM & embedder factory
Config-driven functions:
- `get_llm()` — main chat model (`ChatOpenAI`, default `gpt-4o-mini`, temperature 0.2, 30s timeout, 1 retry)
- `get_embedder()` — `OpenAIEmbeddings` (`text-embedding-3-small`)
- `get_eval_llm()` — reserved for an LLM-judge eval layer (not yet implemented)
- `get_reasoning_llm()` — a stronger model for the design phase; falls back to `get_llm()` if not configured

Only the OpenAI provider is implemented; any other provider raises `ValueError`.

### `app/observability/logger.py`
`get_logger(name)` sets the root logger to WARNING (quiets noisy third-party libraries) while this app's own
modules log at DEBUG. LangSmith tracing (if enabled) is configured purely through environment variables
(`LANGSMITH_TRACING`, `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT`) — there's no manual instrumentation code; it rides
on LangChain/LangGraph's built-in tracing.

### `app/db/` — persistence layer
- **`dynamo.py`** — a boto3 DynamoDB client singleton plus a `TABLES` dict defining 5 tables (all env-var-named):
  `langgraph-checkpoints` (thread_id/checkpoint_id), `llm_token_events`, `ai_cost_events`, `eval_events`,
  `api_token_events` (session_id/timestamp). `put_item()` converts a plain dict into DynamoDB's typed attribute
  format. Table *creation* itself lives in `scripts/setup_dynamo_tables.py`.
- **`sqlite_store.py`** — a local SQLite "dummy bundle" store (`.local/dummy_store.db`, table `dummy_bundles`).
  This is an explicit temporary stand-in: it lets sandbox/Phase-3 work proceed without being blocked on the full
  requirements→design pipeline, by saving/loading a whole `AppRequirements → AppDesign → InfraConfig[3]` bundle as
  JSON keyed by `session_id`.
- **`schemas.py`** — see section 2 above.

### `app/evals/` — deterministic infra checks
`infra_evals.py` runs pass/fail checks (not LLM-judged, since generated infra artifacts are mechanically
checkable) after each infra-related phase:
- `eval_generated_app_code` — required files exist, code parses as valid Python (`ast.parse`), a `/health` route
  exists, a `Mangum` handler is exported, `requirements.txt` isn't empty, no hardcoded secrets (regex check).
- `eval_generated_hcl` — all 10 `.tf` files were rendered, no unresolved Jinja placeholders remain, exactly one of
  `lambda.tf`/`ec2.tf` is populated with the expected resources, no plaintext secrets, and a real
  `terraform validate` passes.
- `eval_terraform_plan` — plan succeeded, produced a resource summary, no unexpected destroys.
- `eval_deployment` — deploy succeeded, a compute identifier and app URL exist, health check passed.

Dispatched via `run_infra_eval(stage, *args, **kwargs)`. An LLM-judge eval layer for subjective outputs (design
quality, optimization suggestions) is planned but not yet implemented (see `app/evals/infra_evals.py` opened in
the IDE — it's the concrete example of this eval layer).

### `app/tasks/`
Empty placeholder package, intended for future background asyncio loops (e.g. periodic monitoring polling). No
implementation yet.

### `app/agents/`
Legacy/empty folder — superseded entirely by `app/agent/` (singular), which holds the real LangGraph
orchestrator construction.

---

## 4. The LangGraph Orchestrator — `app/agent/`

This is the heart of the system. Important nuance: **there is no hand-built multi-node `StateGraph` here.** The
"6 phases" are enforced by the system prompt and by each tool's own state-guard logic, not by separate graph
nodes/edges. LangGraph is used via the prebuilt `create_react_agent` (a standard agent+tools loop) plus the
`interrupt()` / `Command(resume=...)` human-in-the-loop primitive, used repeatedly as approval gates.

### `app/agent/factory.py`
`build_orchestrator(checkpointer=None)` builds the graph:
- `model=get_llm()`
- `tools=get_all_skills()` — every skill (tool) across all phases, dynamically collected
- `checkpointer=cp` — persists conversation/thread state (falls back to `MemorySaver()`)
- `prompt=SYSTEM_PROMPT` — a strict phase-ordering prompt that insists the model must actually **call** the next
  phase-advancing tool, not just describe progress in the chat
- `pre_model_hook=compact_history` — short-term memory compaction (see Context/Memory section)
- `state_schema=AgentState` — the custom state schema, so that `Command(update={...})` writes to phase-output
  keys aren't silently dropped by the default ReAct state schema

### `app/agent/checkpointer.py`
`get_checkpointer()` reads `config.yaml`'s `checkpointer.provider`:
- `memory` → `MemorySaver()` (in-process only, lost on restart)
- `sqlite` → `SqliteSaver` against `.checkpoints.db` (`check_same_thread=False`, needed for Streamlit's threading)
- `dynamodb` → `DynamoDBSaver` (falls back to `MemorySaver` with a warning if the package isn't installed or the
  env var isn't set)

`get_thread_config(session_id)` returns `{"configurable": {"thread_id": session_id}}` — this is what ties a
browser session to a specific LangGraph conversation thread.

### `app/agent/orchestrator_runtime.py`
The thin wrapper all UI code calls into:
- `MAX_STEPS_PER_TURN = 12` — recursion limit per turn, catches `GraphRecursionError` if the agent loops too long
- `send_message(graph, config, content, extra=None)` — builds `{"messages":[...], "session_id": thread_id}` and
  calls `graph.invoke(...)`
- `resume(graph, config, resume_value=True)` — calls `graph.invoke(Command(resume=resume_value), config)` to
  unblock a paused `interrupt()`
- Raises `OrchestratorError` on failure so the UI can surface a real error instead of failing silently

---

## 5. Skills — the agent's tools (`app/skills/`)

"Skills" here means **LangChain `@tool` functions** bound directly to the ReAct agent — not Claude Code skills.
`registry.py`'s `get_all_skills()` imports each phase module in a fixed order (`requirements`, `design`, `sandbox`,
`provisioning`, `deployment`, `monitoring`, `optimization`) and concatenates their `SKILLS` lists. Missing/broken
modules are skipped with a logged warning, not a crash — `monitoring.py` and `optimization.py` don't exist yet
(stubs only), so those two phases have no tools implemented.

Every phase-advancing tool follows the same **idempotency guard** pattern: if its phase output already exists in
state, it short-circuits and returns a `ToolMessage` telling the LLM which tool to call next, instead of
re-running the work.

### Phase 1 — `requirements.py`
- `extract_app_requirements` (`@tool`): builds a transcript from `state["messages"]`, calls
  `get_llm().with_structured_output(AppRequirements)`, then pauses with
  `interrupt({"type": "requirements_confirmation", "requirements": ...})`. On `True`, commits `app_requirements`
  and advances `phase → DESIGN` via `Command(update={...})`.
- `extract_text_from_upload` — pulls text out of an uploaded PDF (via `pypdf`) or md/txt file.
- `index_requirements_doc` — chunks the uploaded doc (`RecursiveCharacterTextSplitter`) and upserts it into the
  Qdrant `user_requirements` collection for later retrieval.

### Phase 2 — `design.py`
- `design_application` (`@tool`): uses `get_reasoning_llm().with_structured_output(AppDesign,
  method="function_calling")` — function-calling mode is required because `AppDesign` has open-ended
  `dict[str,str]` fields. Pauses with `interrupt({"type":"design_confirmation", ...})`. On approval, commits
  `app_design` and advances `phase → SANDBOX`.
- `derive_infra_options` (`@tool`): deterministic (no LLM) — `_derive_infra_configs()` turns the design's
  `infrastructure_derivation_table` into 3 priced `InfraConfig` options (`cost_optimized` / `balanced` /
  `latency_optimized`), scaled against `monthly_budget_usd` (default $20 if unset). It detects the compute line
  item and swaps it to EC2 for the `cost_optimized` tier per `COMPUTE_TARGET_BY_LABEL`. Pauses with
  `interrupt({"type":"infra_options_confirmation", ...})`; on a valid label choice, commits `selected_infra` and
  advances `phase → DEPLOYMENT`.

### Phase 3 — `sandbox.py` (template-based, no LLM)
- `generate_app_code(app_design)` — builds a FastAPI + Mangum (AWS Lambda adapter) scaffold from the design's
  `api_spec`: `main.py`, `config.py`, `models.py`, `requirements.txt`, `Dockerfile`.
- `generate_docker_compose` — builds a LocalStack-based `docker-compose.yml` (mocks S3, DynamoDB, Secrets
  Manager) + `.env.example` + README, adding a Qdrant service if `external_clients` mentions it.
- `build_sandbox` (`@tool`) — commits `app_code`/`sandbox_artifacts`, no approval gate (fully automatic).
- `confirm_sandbox_ready` (`@tool`) — pauses with `interrupt({"type":"sandbox_ready_confirmation"})`; on `True`
  advances `phase → INFRA_SELECT`.

### Phase 4 — `provisioning.py`
- `generate_hcl(infra_config, app_design, session_id, stack_name)` — renders 10 Jinja2 templates from
  `templates/*.tf.j2` into a per-session workspace `.terraform_workspaces/{session_id}-{stack_name}/`, plus writes
  a placeholder Lambda zip.
- `run_terraform(op, ...)` — dispatches to `app/mcp/terraform.py`'s init/validate/plan/apply/destroy wrappers.
- `provision_infrastructure` (`@tool`): renders HCL, runs `init` + `validate` + `plan`, pauses with
  `interrupt({"type":"terraform_plan_confirmation", "files":..., "plan_output":...})` so a human reviews the plan.
  On approval, runs `apply`, reads outputs via `terraform output -json`, commits `infra_resources`.

### Phase 5 — `deployment.py`
- `package_app_zip` — pip-installs dependencies into a temp dir and zips them with the app code (restricted to
  `manylinux2014_x86_64` / `cp3.12` wheels for Lambda compatibility).
- `deploy_to_lambda` / `deploy_to_ec2` — upload the zip to S3, then either call
  `lambda_update_function_code` + `lambda_wait_active`, or `ssm_deploy_zip` (an AWS SSM Run Command that pulls the
  zip onto the EC2 instance, unzips, pip-installs, and restarts the `runwayai-app` systemd service).
- `app_health_check` — polls `{url}/health` with retries.
- `deploy_application` (`@tool`): pauses with `interrupt({"type":"deploy_confirmation"})` for a final human click.
  On approval, picks the deploy function based on whether `ec2_instance_id` is present in `infra_resources`,
  health-checks the result, sets `app_endpoint`, advances `phase → MONITORING`.

### Phase 6 — `monitoring.py` / `optimization.py`
Referenced by `registry.py` and the README's status table but **not yet implemented** — stubs only.

---

## 6. Context / RAG & Memory — `app/context/`

This is the retrieval-augmented-generation (vector search) layer, built on **Qdrant**.

### `client.py`
`get_qdrant_client()` (cached singleton) and the `COLLECTIONS` registry — 5 vector collections, each 1536-dim
(matching the OpenAI embedding size), cosine distance:

| Collection | top_k | filter key | purpose |
|---|---|---|---|
| `user_requirements` | 10 | `session_id` | chunks of uploaded requirement docs for this session |
| `reference_architectures` | 3 | `app_type` | example architectures to ground the design phase |
| `policies` | 10 | `applicable_services` | org/security policies relevant to chosen AWS services |
| `user_preferences` | 5 | `user_id` | (future) personalization — currently unused beyond the placeholder field |
| `infra_patterns` | 3 | `app_type` | reusable infra patterns to inform provisioning |

`ensure_collections()` creates any collection that doesn't already exist.

### `indexers/qdrant_indexer.py`
`upsert_chunks(collection, chunks)` — batch-embeds text via `embedder.embed_documents()`, builds `PointStruct`s,
and upserts them.

### `retrievers/qdrant_retriever.py`
`retrieve(collection, query, top_k=None, filter_dict=None)` — embeds the query, builds a Qdrant `Filter` from
`filter_dict`, calls `client.query_points()` (the modern API, not the deprecated `.search()`), and returns payload
dicts annotated with a similarity `score`.

`indexers/factory.py` and `retrievers/factory.py` are thin indirection layers so calling code never imports
Qdrant types directly (keeps the vector-DB implementation swappable).

### `memory/short_term.py` — conversation compaction
`compact_history(state)` is the `pre_model_hook` wired into `build_orchestrator`. Below
`config.yaml`'s `memory.summarize_threshold` (20 messages), everything passes through unchanged. Above it, the
last `keep_last_messages` (6) stay raw, and everything older is folded into a running LLM-generated summary —
only the newly-crossed-over messages get re-summarized each time, and the running summary is cached in
`state["conversation_summary"]` / `state["summarized_up_to"]`. Crucially it returns
`{"llm_input_messages": ...}`, so only what the *LLM sees* is compacted — the persisted `state["messages"]`
transcript itself is never mutated or lost.

There is **no long-term/semantic memory** implementation yet — the `user_id` sidebar field is a placeholder for
future personalization work.

---

## 7. MCP — `app/mcp/`

Despite the folder name, most of this is **not** a real JSON-RPC MCP server — it's direct subprocess/boto3
wrappers whose function signatures deliberately mirror what `terraform-mcp-server` / `aws-mcp-server` would
expose, so a future swap to real MCP servers wouldn't change any calling code.

- **`terraform.py`** — `terraform_init/validate/plan/apply/destroy/show/output`, each via
  `subprocess.run([terraform_bin, ...], cwd=workspace, env=...)`. Redacts `AWS_SECRET_ACCESS_KEY` /
  `AWS_SESSION_TOKEN` from captured output; sets `TF_IN_AUTOMATION=true`.
- **`aws.py`** — `lambda_update_function_code`, `lambda_wait_active` (polls Lambda state), `lambda_get_function_url`,
  `s3_upload_file`, `ssm_deploy_zip` (SSM Run Command for EC2 deploys), `ec2_get_public_ip`,
  `cloudwatch_get_metrics`.
- **`config.py`** — `load_mcp_config()` loads the root `mcp_servers.json` (real MCP definitions for generic
  `github` and `filesystem` servers, launched via `npx @modelcontextprotocol/server-github` /
  `server-filesystem`), substituting `${VAR}` placeholders from environment variables. **These real MCP servers
  are not currently wired into the orchestrator's tool list** — they exist as config/scaffolding for future use.

---

## 8. UI — `app/ui/`

- **`chat.py`** — `render_chat_history` (handles both plain dicts and LangChain message objects),
  `chat_input_box`, `file_uploader_box`, `approval_button` (disables itself in `session_state` while a `resume()`
  call is in flight, to prevent a double-click racing an in-progress interrupt resume).
- **`phase_views.py`** — one `render_*_phase` function per phase. Each handles: the pending-interrupt confirmation
  UI, an "auto-chain stalled" recovery path (`_stalled_nudge()` — retries once automatically by sending a nudge
  message, then falls back to a manual "Try again" button), and `_show_last_tool_message()` (surfaces the last
  `ToolMessage` so a genuine tool failure isn't mistaken for "still working"). Rendering differs by `Persona`: SA
  sees raw JSON/HCL/ARNs, PM sees cost/plain-English framing, Vibecoder sees a minimal one-click flow.
- **`monitoring_panel.py`** — 4 tabs (App Metrics, Infra Metrics, AI Costs, Recommendations) reading
  `state["metrics_snapshot"]`, `anomalies`, `recommendations`, and cost totals against
  `daily_ai_budget_usd`. Clicking "Apply" on a recommendation calls `resume(graph, config, rec.id)` — though the
  optimization engine that would produce recommendations is itself still a stub.

---

## 9. Infra & Terraform — `templates/*.tf.j2`

Rendered per-session into `.terraform_workspaces/{session_id}-{stack_name}/` by
`app/skills/provisioning.py::generate_hcl`. The 10 templates:

| File | Purpose |
|---|---|
| `backend.tf` | S3 remote state + DynamoDB lock table |
| `variables.tf` | input variables |
| `iam.tf` | IAM roles/policies for the chosen compute target |
| `lambda.tf` | *(gated: `compute_type == "lambda"`)* CloudWatch log group, `aws_lambda_function` with a placeholder zip (`ignore_changes=[filename, source_code_hash]` so Terraform doesn't fight the out-of-band code push done in `deployment.py`), public Function URL, optional provisioned concurrency |
| `ec2.tf` | *(gated: `compute_type == "ec2"`)* free-tier `t3.micro` AL2023 instance, security group open on port 8000, IAM instance profile, `user_data` bootstraps `amazon-ssm-agent` + a `runwayai-app` systemd service — no SSH keys used |
| `dynamodb.tf` | app-level DynamoDB tables, if the design calls for them |
| `storage.tf` | S3 buckets for app storage |
| `secrets.tf` | Secrets Manager — no plaintext secrets ever written to HCL |
| `monitoring.tf` | SNS topic + CloudWatch alarms, gated per compute type (Lambda Errors/Throttles alarms, or EC2 StatusCheckFailed alarm) |
| `outputs.tf` | Terraform outputs consumed by `deployment.py` |

Exactly one of `lambda.tf` / `ec2.tf` is active per stack, chosen by the selected `InfraConfig.label` via
`COMPUTE_TARGET_BY_LABEL` (section 2).

Deployment sequence: `terraform init` (S3 backend + DynamoDB lock) → `validate` → `plan` (human reviews via the
chat UI) → `apply` → app code pushed out-of-band (S3 upload + `lambda update-function-code`, or SSM Run Command to
EC2) → health check polling `/health`.

### `scripts/` — operational CLI tools
- `setup_dynamo_tables.py` — idempotently creates the 5 DynamoDB tables listed in section 3.
- `seed_dummy_infra.py` — seeds `.local/dummy_store.db` with a demo requirements→design→infra bundle.
- `check_infra.py` — verifies that Lambda/DynamoDB/S3/Secrets/SNS/IAM actually exist for a given session (or
  auto-discovers all sessions).
- `destroy_infra.py` — empties versioned S3 buckets first, then runs `terraform destroy` (supports `--all` to tear
  down every session's stack).

---

## 10. Agents Summary — what "agent" means here

There is **one** LangGraph agent in this system: the single ReAct agent built by `build_orchestrator()`
(section 4). It is not a multi-agent, multi-node graph — the appearance of "6 phase agents" comes entirely from:
1. The system prompt instructing the LLM to only call tools appropriate to the current phase, in order.
2. Each phase's tools being scoped to that phase's concerns (requirements, design, sandbox, provisioning,
   deployment — monitoring/optimization not yet built).
3. `interrupt()` pausing execution at approval-gated tools, and `Command(resume=value)` unpausing exactly that
   tool call with the human's decision.

So "the flow" is: one agent loop, repeatedly deciding which tool to call next based on `state["phase"]` and what's
already been filled in, pausing for human approval at each consequential step (extracting requirements,
committing a design, approving an infra option, approving a Terraform plan, approving a final deploy).

---

## 11. End-to-End Flow (concrete walkthrough)

1. User opens the Streamlit app (`app/main.py`), picks a persona, and describes their app idea in chat
   (Phase = REQUIREMENTS). Each message goes through `send_message()` → `graph.invoke()`; the LLM may ask
   clarifying questions across several turns.
2. Once confident, the LLM calls `extract_app_requirements` → a structured-output LLM call produces
   `AppRequirements` → `interrupt()` pauses the graph → UI shows Confirm/Revise → `resume(True)` commits
   `app_requirements` and sets `phase = DESIGN`.
3. User clicks "Start Application Design" → LLM calls `design_application` (using the stronger reasoning LLM) →
   `interrupt()` → UI shows Approve/Request Changes → `resume(True)` commits `app_design`, sets `phase = SANDBOX`.
4. The agent auto-chains into `build_sandbox` (template code generation, no approval gate needed) then
   `confirm_sandbox_ready` pauses at "Ready to deploy?" → `resume(True)` sets `phase = INFRA_SELECT`.
5. The agent auto-calls `derive_infra_options` (deterministic 3-tier pricing, no LLM) → `interrupt()` → user picks
   a tier label → `resume(label)` sets `selected_infra`, `phase = DEPLOYMENT`.
6. The agent auto-calls `provision_infrastructure`: renders the 10 `.tf.j2` templates, runs
   `terraform init/validate/plan`, `interrupt()` shows the plan diff → `resume(True)` runs `terraform apply`,
   captures outputs into `infra_resources`.
7. The agent auto-calls `deploy_application`: `interrupt()` for a final deploy confirmation → `resume(True)` zips
   the app code, uploads to S3, updates the Lambda function (or SSM-deploys to the EC2 instance), health-checks
   `/health`, sets `app_endpoint`, `phase = MONITORING`.
8. The Monitoring phase renders `monitoring_panel.py`'s 4 tabs. Recommendation "Apply" buttons call
   `resume(graph, config, rec.id)` — though the optimization engine that would generate real recommendations is
   still a stub.

Every state-advancing step uses the same LangGraph primitive: `interrupt(payload)` inside a `@tool` pauses the
single compiled graph mid-tool-call; the UI reads the pending interrupt off
`graph.get_state(config).tasks[i].interrupts`, and clicking Approve/Reject calls
`graph.invoke(Command(resume=value), config)` to unpause exactly that tool call with `decision = value`.

---

## 12. What's Implemented vs. Stubbed (as of this writing)

| Area | Status |
|---|---|
| Requirements, Design, Sandbox, Provisioning, Deployment skills | ✅ Implemented |
| Monitoring / Optimization skills | 🚧 Stub — files not yet created |
| Deterministic infra evals (`app/evals/infra_evals.py`) | ✅ Implemented |
| LLM-judge evals for subjective outputs (design quality, optimization) | 🚧 Stub |
| Short-term memory (conversation compaction) | ✅ Implemented |
| Long-term / semantic memory (user preferences) | 🚧 Stub (placeholder `user_id` field only) |
| Qdrant RAG collections & retrieval | ✅ Implemented |
| Real MCP servers (github, filesystem) | Configured (`mcp_servers.json`) but **not wired** into the agent's tools |
| "MCP-shaped" Terraform/AWS wrappers | ✅ Implemented (direct subprocess/boto3, not real MCP protocol) |
| CI/CD pipeline | Not present — deployment is interactive/manual only |
| Background monitoring tasks (`app/tasks/`) | 🚧 Stub — empty package |

---

## 13. Quick File Index

```
app/main.py                       Streamlit entry point, session/thread wiring, phase dispatch
app/state.py                      Phase enum + AgentState (LangGraph state schema)
app/persona.py                    Persona enum (SA/PM/Vibecoder) for UI detail level
app/config.py                     Loads config.yaml

app/agent/factory.py              build_orchestrator() — the single ReAct LangGraph agent
app/agent/checkpointer.py         get_checkpointer() — memory/sqlite/dynamodb state persistence
app/agent/orchestrator_runtime.py send_message() / resume() — UI's interface to the graph

app/skills/registry.py            get_all_skills() — collects tools from every phase module
app/skills/requirements.py        Phase 1 tools
app/skills/design.py              Phase 2 tools
app/skills/sandbox.py             Phase 3 tools (template codegen)
app/skills/provisioning.py        Phase 4 tools (Terraform)
app/skills/deployment.py          Phase 5 tools (Lambda/EC2 deploy)
app/skills/monitoring.py          Phase 6 — NOT YET CREATED
app/skills/optimization.py        Phase 6 — NOT YET CREATED

app/context/client.py             Qdrant client + 5 collection definitions
app/context/indexers/             upsert_chunks() — writes to Qdrant
app/context/retrievers/           retrieve() — reads from Qdrant
app/context/memory/short_term.py  compact_history() — conversation summarization hook

app/db/schemas.py                 Pydantic contracts (AppRequirements, AppDesign, InfraConfig, ...)
app/db/dynamo.py                  DynamoDB tables (checkpoints, cost/token/eval events)
app/db/sqlite_store.py            Local dummy bundle store (.local/dummy_store.db)

app/mcp/terraform.py              Terraform CLI wrappers (init/plan/apply/destroy/output)
app/mcp/aws.py                    boto3 wrappers (Lambda, S3, SSM, EC2, CloudWatch)
app/mcp/config.py                 Loads mcp_servers.json (real MCP: github, filesystem — unused by agent)

app/llm/factory.py                get_llm() / get_embedder() / get_reasoning_llm() / get_eval_llm()
app/observability/logger.py       get_logger()

app/ui/chat.py                    Chat rendering, input box, approval button
app/ui/phase_views.py             Per-phase render functions + interrupt/approval handling
app/ui/monitoring_panel.py        Monitoring dashboard (metrics, costs, recommendations)

app/evals/infra_evals.py          Deterministic pass/fail checks for generated code/HCL/plan/deploy

templates/*.tf.j2                 10 Jinja2 Terraform templates (backend, iam, lambda, ec2, dynamodb,
                                   storage, secrets, monitoring, variables, outputs)

scripts/setup_dynamo_tables.py    Creates DynamoDB tables
scripts/seed_dummy_infra.py       Seeds a demo bundle into the dummy store
scripts/check_infra.py            Verifies AWS resources exist for a session
scripts/destroy_infra.py          Tears down a session's (or all sessions') AWS infra

config.yaml                       Central runtime config
mcp_servers.json                  Generic MCP server definitions (not yet wired into the agent)
```
