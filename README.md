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

Full design docs live in [docs/](docs/): [summary.md](docs/summary.md) (start here), [detailed-specs.md](docs/detailed-specs.md) (complete spec), [tasks.md](docs/tasks.md) (4-person task breakdown), [DEPLOY_WALKTHROUGH.md](docs/DEPLOY_WALKTHROUGH.md) (step-by-step: tool install → AWS keys → provision → verify → test → destroy, for anyone running this for the first time).

---

## Implementation Status

| Area | Status |
|---|---|
| Streamlit shell — persona selector, phase router, trust mode, phase views, monitoring panel | ✅ Implemented |
| Orchestrator skeleton — `create_react_agent(gpt-4o)` + system prompt | ✅ Implemented |
| Shared contracts — `AgentState`, `Phase`, Pydantic schemas | ✅ Implemented |
| Checkpointer — DynamoDB → SQLite → in-memory fallback | ✅ Implemented |
| DynamoDB table setup script | ✅ Implemented |
| Skills (`app/skills/`) — sandbox, provisioning, deployment (Person 3) | ✅ Implemented — registered in `ALL_SKILLS` |
| Skills (`app/skills/`) — requirements, design, monitoring, optimization (Persons 2, 4) | 🚧 Stubs |
| Context layer (`app/context/`) — Qdrant client, embeddings, indexers, retrievers, semantic memory | 🚧 Stubs |
| Local dummy design store (`app/db/sqlite_store.py`) — unblocks Person 3 until Person 2 ships | ✅ Implemented |
| MCP wrappers (`app/mcp/`) — direct `terraform` CLI + boto3 (not the JSON-RPC MCP servers — see Person 3 section below) | ✅ Implemented |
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
- **Terraform CLI 1.9+** — only needed for real AWS provisioning (Phases 4–5); set `TERRAFORM_LOCAL_PATH` in `.env` if it's not on `PATH`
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

## Person 3 — Sandbox, Provisioning & Deployment

**What this owns:** turning an `AppDesign` + selected `InfraConfig` into a running AWS Lambda application — generate app code → generate a local Docker sandbox → generate Terraform HCL → run terraform (human-approved) → deploy code to Lambda → health-check it.

**Compute target:** AWS Lambda + Function URL. No VPC, no NAT gateway, no public IP, no ALB — free-tier friendly and the simplest infra shape that still demos a real deployed endpoint. Storage is a DynamoDB table (on-demand) + an S3 bucket for deployment artifacts; secrets live in Secrets Manager (never plaintext); alarms go to CloudWatch + SNS.

**Files:**
```
app/db/sqlite_store.py         local SQLite stand-in for Person 2's AppDesign/InfraConfig output
scripts/seed_dummy_infra.py    seeds one realistic AppRequirements→AppDesign→InfraConfig[3] bundle
app/mcp/terraform.py           terraform CLI subprocess wrapper (init/validate/plan/apply/destroy)
app/mcp/aws.py                 boto3 wrapper (lambda update/wait, s3 upload, cloudwatch metrics)
app/skills/sandbox.py          generate_app_code, generate_docker_compose
app/skills/provisioning.py     generate_hcl, run_terraform
app/skills/deployment.py       deploy_to_lambda, app_health_check
templates/*.tf.j2              Jinja2 Terraform templates (backend, iam, lambda, dynamodb, storage, secrets, monitoring, outputs)
```

Why direct `terraform`/`boto3` instead of the `terraform-mcp-server` / `aws-mcp-server` JSON-RPC servers named in [docs/tasks.md](docs/tasks.md): fewer moving parts to install and debug on a local Windows demo box. The function names/signatures match what those MCP servers would expose, so swapping them in later doesn't touch any caller.

### 1. One-time setup

```bash
poetry install
cp .env.example .env
```

Fill in `.env`:
- `OPENAI_API_KEY` — only used by other persons' skills; Person 3's skills don't call the LLM
- `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` — your IAM user's keys
- `AWS_DEFAULT_REGION` — e.g. `us-east-1`
- `TF_STATE_BUCKET` — **must be set to a real, already-existing S3 bucket name** (create one first if you don't have one: `aws s3 mb s3://<your-unique-bucket-name> --region us-east-1`). If this is left blank, `terraform init` fails immediately with `Error: Invalid Value — the value cannot be empty or all whitespace`.
- `TF_LOCK_TABLE` — a DynamoDB table for state locking, **must actually exist before you provision** or `terraform plan`/`apply` fails with `ResourceNotFoundException` while trying to acquire the state lock. Create it with:
  ```bash
  aws dynamodb create-table --table-name terraform-state-locks \
    --attribute-definitions AttributeName=LockID,AttributeType=S \
    --key-schema AttributeName=LockID,KeyType=HASH \
    --billing-mode PAY_PER_REQUEST
  ```
- `TF_ARTIFACTS_BUCKET` — a second S3 bucket (or reuse one you have) for Lambda deployment zips
- `TERRAFORM_LOCAL_PATH` — full path to your local `terraform.exe` if it's not on `PATH`

Double-check both bucket/table names actually match what's in `.env` — a common mistake is saving the right value under a slightly different key name (e.g. typing `S3_TF_STATE_BUCKET` instead of `TF_STATE_BUCKET`), which silently leaves the variable the code reads (`TF_STATE_BUCKET`) empty. Run this sanity check after filling in `.env`:
```bash
poetry run python -c "
from dotenv import load_dotenv; load_dotenv()
import os
print('TF_STATE_BUCKET   =', repr(os.getenv('TF_STATE_BUCKET')))
print('TF_LOCK_TABLE     =', repr(os.getenv('TF_LOCK_TABLE')))
print('TF_ARTIFACTS_BUCKET =', repr(os.getenv('TF_ARTIFACTS_BUCKET')))
"
```
None of these should print `None` or `''`.

Seed the dummy design bundle that unblocks Person 3 until Person 2's design pipeline lands:

```bash
poetry run python scripts/seed_dummy_infra.py demo-session
```

This writes `.local/dummy_store.db` with one `AppRequirements` → `AppDesign` → 3× `InfraConfig` bundle (a small FastAPI todo API) keyed by session id `demo-session`.

### 2. Test locally — no AWS, no cost

```bash
python -c "
from app.db.sqlite_store import get_dummy_bundle
from app.skills.sandbox import generate_app_code, generate_docker_compose
b = get_dummy_bundle('demo-session')
code = generate_app_code(b['app_design'])
artifacts = generate_docker_compose(b['app_design'], code)
import pathlib
out = pathlib.Path('.sandbox_out'); out.mkdir(exist_ok=True)
for name, content in code.items(): (out / name).write_text(content)
(out / 'docker-compose.yml').write_text(artifacts.docker_compose)
(out / 'README.sandbox.md').write_text(artifacts.sandbox_readme)
print('written to .sandbox_out/')
"
cd .sandbox_out
docker compose up --build
# in another terminal:
curl http://localhost:8000/health
curl -X POST http://localhost:8000/todos -H "Content-Type: application/json" -d '{"title":"test"}'
curl http://localhost:8000/todos
docker compose down -v
```

This runs the generated app against **LocalStack** (mocked S3/DynamoDB/Secrets Manager) — nothing touches your real AWS account.

Also sanity-check HCL generation without calling AWS:

```bash
python -c "
from app.db.sqlite_store import get_dummy_bundle
from app.skills.provisioning import generate_hcl, workspace_dir
b = get_dummy_bundle('demo-session')
cfg = next(c for c in b['infra_options'] if c.label == 'cost_optimized')
files = generate_hcl(cfg, b['app_design'], 'demo-session', 'app')
print('rendered:', list(files.keys()))
print('workspace:', workspace_dir('demo-session', 'app'))
"
```

Inspect the generated `.tf` files under `.terraform_workspaces/demo-session-app/` before going anywhere near real AWS.

### 3. Provision real AWS infra (this costs nothing at demo scale, but is real)

```bash
python -c "
from app.skills.provisioning import run_terraform
print(run_terraform('init', 'demo-session', 'app'))
print(run_terraform('validate', 'demo-session', 'app'))
"
```

Review the plan **before** applying — this is the human-approval gate the whole system is built around:

```bash
python -c "
from app.skills.provisioning import run_terraform
result = run_terraform('plan', 'demo-session', 'app')
print(result['stdout'])
"
```

Read the plan output. Confirm it only creates: 1 Lambda function + function URL, 1 IAM role/policy, 1 DynamoDB table, 1 S3 bucket, 1 Secrets Manager secret, CloudWatch log group + 2 alarms, 1 SNS topic. If it looks right:

```bash
python -c "
from app.skills.provisioning import run_terraform
print(run_terraform('apply', 'demo-session', 'app'))
"
```

Then push the generated app code onto the now-existing Lambda and hit it:

```bash
python -c "
from app.db.sqlite_store import get_dummy_bundle
from app.skills.sandbox import generate_app_code
from app.skills.deployment import deploy_to_lambda, app_health_check
b = get_dummy_bundle('demo-session')
code = generate_app_code(b['app_design'])
result = deploy_to_lambda(code, 'demo-session', 'app')
print(result)
print(app_health_check(result['function_url']))
"
```

A `{'ok': True, ...}` from `app_health_check` means you have a live, real AWS endpoint — open `function_url + '/health'` in a browser or `curl` it directly.

### 4. Verify resources were actually created in AWS

**Preferred — one script, checks everything:**

```bash
poetry run python scripts/check_infra.py demo-session app
```

Prints `[OK]` / `[--] NOT FOUND` for the Lambda function (+ Function URL), DynamoDB table, S3 artifacts bucket, Secrets Manager entry, SNS topic, and IAM role. Run it with no arguments (`poetry run python scripts/check_infra.py`) to auto-discover and check every session found in `TF_STATE_BUCKET`.

You'll also see the same information in the app's own UI: once provisioning succeeds, the **"What was created in AWS (terraform outputs)"** expander on the Deploy phase screen lists every resource's real name/ARN — no separate lookup needed if you're driving through the UI.

**Manual / CLI equivalent**, if you want to double-check by hand:

```bash
# Lambda exists and is Active
aws lambda get-function --function-name demo-session-app --query 'Configuration.[State,LastUpdateStatus,CodeSize]'

# Function URL responds
aws lambda get-function-url-config --function-name demo-session-app --query FunctionUrl --output text

# DynamoDB table exists
aws dynamodb describe-table --table-name demo-session-app-data --query 'Table.TableStatus'

# S3 buckets have public access blocked (should all be true)
aws s3api get-public-access-block --bucket demo-session-app-artifacts

# CloudWatch log group is receiving invocations
aws logs tail /aws/lambda/demo-session-app --since 10m

# Cost sanity check — should be ~$0 at demo volume (cost_optimized/balanced) or a few cents (latency_optimized)
aws ce get-cost-and-usage --time-period Start=$(date +%Y-%m-01),End=$(date +%Y-%m-%d) --granularity MONTHLY --metrics UnblendedCost
```

Or just open the AWS Console → Lambda → `demo-session-app` → check it's Active, click the Function URL, and watch **Monitor → Logs** for live invocations as you `curl` it.

**Important:** `CodeSize` in the Lambda config should be several MB (the app code + its `fastapi`/`mangum` dependencies), not ~1KB — a 1KB `CodeSize` means only the placeholder stub was deployed and `deploy_application` hasn't successfully shipped real app code yet.

### 5. Test the deployed application end-to-end

1. Get the Function URL — either from `scripts/check_infra.py` output, the UI's "What was created in AWS" expander, or:
   ```bash
   aws lambda get-function-url-config --function-name demo-session-app --query FunctionUrl --output text
   ```
2. Hit the health check (Lambda cold starts can take a few seconds on the first request):
   ```bash
   curl https://<function-url>/health
   ```
   Expect `200 OK`.
3. Exercise the actual generated API routes the same way, e.g.:
   ```bash
   curl -X POST https://<function-url>/todos -H "Content-Type: application/json" -d '{"title":"test"}'
   curl https://<function-url>/todos
   ```
4. Tail Lambda logs in another terminal while you `curl`, to confirm invocations are landing:
   ```bash
   aws logs tail /aws/lambda/demo-session-app --follow
   ```

If you're driving through the Streamlit UI instead of the CLI, the live URL is shown directly once deployment finishes: **"Application live: `<url>`"** on the Deploy phase screen.

### 6. Clean up — always do this after a demo

**Do not just delete resources by hand in the console** — use `terraform destroy` (or the wrapper script below) so Terraform's own state stays in sync and nothing gets orphaned silently.

**Preferred — one script, handles versioned S3 buckets automatically:**

```bash
poetry run python scripts/destroy_infra.py demo-session app   # destroy one session's stack
poetry run python scripts/destroy_infra.py --all               # destroy every local workspace found under .terraform_workspaces/
```

This re-runs `terraform init` (to reconnect to remote state), empties the per-session S3 artifacts bucket first (a versioned bucket with objects in it will otherwise block `terraform destroy` with `BucketNotEmpty` — this bites people every time), then runs `terraform destroy -auto-approve`. It never touches the shared backend resources (see note below).

**Manual equivalent:**

```bash
python -c "
from app.skills.provisioning import run_terraform
result = run_terraform('destroy', 'demo-session', 'app')
print(result['stdout'])
print(result['stderr'])
"
```

Then verify nothing was left behind (or just re-run `scripts/check_infra.py demo-session app` — every line should read `[--] NOT FOUND`):

```bash
aws lambda get-function --function-name demo-session-app                      # should error: ResourceNotFoundException
aws dynamodb describe-table --table-name demo-session-app-data                # should error: ResourceNotFoundException
aws s3 ls | grep demo-session-app-artifacts                                   # should print nothing
aws secretsmanager list-secrets --query "SecretList[?Name=='demo-session-app-secrets']"   # should be empty
aws logs describe-log-groups --log-group-name-prefix /aws/lambda/demo-session-app        # should be empty
aws cloudwatch describe-alarms --alarm-name-prefix demo-session-app          # should be empty
```

If `terraform destroy` fails partway (e.g. network blip), re-run it — it's idempotent and will pick up where it left off. If it still won't converge, delete the specific stuck resource manually with the AWS CLI and re-run `destroy` so the state file reconciles.

Two S3 buckets are **not** managed by this per-session Terraform stack and won't be touched by `destroy` or `scripts/destroy_infra.py` — they're shared across sessions and you created them yourself: the `TF_STATE_BUCKET` (Terraform remote state) and `TF_ARTIFACTS_BUCKET` (Lambda zips, if you're reusing one). Those are meant to persist; only empty/delete them manually if you're tearing down the whole project, not after each demo.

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
│   ├── setup_dynamo_tables.py  idempotent DynamoDB table creation
│   ├── check_infra.py          verify Lambda/DynamoDB/S3/Secrets/SNS/IAM were actually created for a session
│   └── destroy_infra.py        terraform destroy wrapper — empties versioned S3 buckets first, per-session or --all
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
| **AWS** (boto3) | Lambda, DynamoDB, S3, Secrets Manager, CloudWatch, Cost Explorer |
| **Terraform CLI** (direct subprocess, `app/mcp/terraform.py`) | init / validate / plan / apply / destroy |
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
