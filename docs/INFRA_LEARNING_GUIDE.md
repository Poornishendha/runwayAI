# Infra Learning Guide (Terraform + AWS in this repo)

This doc explains, in plain language, every infra-related file that exists in this
branch, why it's there, how the pieces connect, and how you can test them yourself.
Written for someone new to Terraform/AWS — no code was changed to produce this.

---

## 1. The big picture

This project (RunwayAI) is an AI agent that turns "I want an app" into a **running
app on AWS**. The infra portion does three things, in order:

1. **Generate Terraform files** (HCL) describing the AWS resources needed (Lambda,
   DynamoDB, S3, IAM, etc.) — this is "infrastructure as code."
2. **Run Terraform** (`init` → `plan` → `apply`) to actually create those resources
   in a real AWS account.
3. **Deploy the app code** into the Lambda function Terraform just created, then
   health-check it.

There's also a **local sandbox** path (Docker Compose + LocalStack) so you can test
the generated app *without* touching real AWS at all — good for learning.

## 2. File-by-file map

| File | Purpose |
|---|---|
| `templates/*.tf.j2` | Jinja2 templates that get rendered into real `.tf` (Terraform) files |
| `app/skills/provisioning.py` | Renders the templates → runs `terraform init/plan/apply` |
| `app/mcp/terraform.py` | Thin wrapper that actually shells out to the `terraform` CLI |
| `app/mcp/aws.py` | Thin wrapper around `boto3` (AWS's Python SDK) — used after infra exists, to deploy code and check health |
| `app/skills/deployment.py` | Zips the generated app, uploads to S3, points Lambda at it, health-checks it |
| `app/skills/sandbox.py` | Generates the actual app code (FastAPI) + a `docker-compose.yml` for local-only testing |
| `app/db/sqlite_store.py` | A **fake/stand-in data source** so infra work can be tested before the "design" teammate's part is ready |
| `scripts/seed_dummy_infra.py` | Fills that fake store with one realistic example (a todo-list API) |
| `docker-compose.yaml` (root) | An older/different compose file — see note in §6 |
| `app/agents/orchestrator.py` | Wires all the `@tool` functions above into one LangGraph agent the LLM can call |

## 3. The Terraform templates (`templates/*.tf.j2`)

Terraform files describe AWS resources declaratively. `.tf.j2` means it's a Jinja2
template — placeholders like `{{ aws_region }}` get filled in with real values by
`provisioning.py` before Terraform ever sees the file.

- **`backend.tf.j2`** — tells Terraform *where to store its state* (an S3 bucket +
  a DynamoDB table used as a lock, so two people can't `apply` at once). Also
  declares "we need the AWS provider, version ~>5.0."
- **`variables.tf.j2`** — declares input variables (region, memory size, etc.)
- **`iam.tf.j2`** — the IAM role/policy the Lambda function runs as (permissions).
- **`lambda.tf.j2`** — the actual compute: a Lambda function + a public Function
  URL (like an HTTP endpoint) + a CloudWatch log group. Notably:
  - It ships with a **placeholder.zip** as its code, because Terraform needs
    *some* code to create the function. The real app code is uploaded later by
    `deployment.py` (outside Terraform), and `lifecycle { ignore_changes = [...] }`
    tells Terraform "don't try to undo that."
  - If `provisioned_concurrency > 0`, it also creates an alias + provisioned
    concurrency config (keeps the function "warm," avoiding cold starts, at a
    small $ cost).
- **`dynamodb.tf.j2`** — the NoSQL table the app stores data in.
- **`storage.tf.j2`** — an S3 bucket (used to hold the app's zipped code and any
  file artifacts).
- **`secrets.tf.j2`** — an AWS Secrets Manager secret (placeholder ARN so the app
  never hardcodes credentials).
- **`monitoring.tf.j2`** — CloudWatch alarms (e.g., error rate, latency).
- **`outputs.tf.j2`** — values Terraform prints after `apply` (function name,
  function URL, bucket name) — these are read back by Python via
  `terraform output -json`.

## 4. How the Python code drives Terraform

**`app/mcp/terraform.py`** is the lowest layer — it just runs the `terraform`
binary as a subprocess (`terraform init`, `plan`, `apply`, etc.) and returns
stdout/stderr, with any AWS secret values redacted from the output before it's
logged or shown anywhere.

**`app/skills/provisioning.py`** sits above that:
- `generate_hcl(...)` — takes an `InfraConfig` (one of 3 pre-computed options:
  cost_optimized / balanced / latency_optimized) and an `AppDesign`, renders all
  9 `.tf.j2` templates into a real directory
  (`.terraform_workspaces/<session_id>-<stack_name>/`), and also writes the
  `placeholder.zip` Lambda needs to be created.
- `run_terraform(op, session_id, stack_name)` — calls into `terraform.py` for
  whichever op you ask for (`init`, `validate`, `plan`, `apply`, `destroy`).
  **Important:** this function does *not* stop you from calling `apply` — the
  code comment says the caller (the agent/UI) must get human approval first.
- `get_terraform_outputs(...)` — runs `terraform output -json` and returns it as
  a plain dict, so later steps (deployment) know the Lambda's name, the bucket
  name, etc.

## 5. How deployment works (`app/skills/deployment.py` + `app/mcp/aws.py`)

Once Terraform has created the Lambda + bucket (`apply` succeeded):

1. `package_app_zip(app_code)` — zips up the generated Python files (skips
   `Dockerfile`/`requirements.txt` since Lambda's Python runtime doesn't need
   them zipped in).
2. `deploy_to_lambda(...)` — reads the Terraform outputs to find the real bucket
   + function name, uploads the zip to S3 (`aws_mcp.s3_upload_file`), then calls
   `aws_mcp.lambda_update_function_code` to point the Lambda at that new zip.
3. `lambda_wait_active(...)` — polls AWS every few seconds until the Lambda
   reports it's finished updating (instead of a blind `sleep`).
4. `app_health_check(...)` — repeatedly `GET`s `<function_url>/health` until it
   gets a `200` (Lambda's first request after a deploy is often a slow "cold
   start," hence retries).

`app/mcp/aws.py` is just the boto3 (AWS SDK) calls these steps need: update
Lambda code, poll its status, get its public URL, upload to S3, and (for a
future monitoring step) read CloudWatch metrics.

## 6. The two `docker-compose` files — don't confuse them

- **`docker-compose.yaml` (repo root)** — looks like an *older/unrelated* compose
  file (Postgres + a generic `./app` Dockerfile). It doesn't match anything else
  in this branch (no Postgres appears anywhere else) — likely leftover from
  earlier scaffolding. Worth asking a teammate whether it's still needed.
- **The *real* one for this feature** is generated at runtime by
  `generate_docker_compose()` in `app/skills/sandbox.py`. It spins up:
  - **LocalStack** — a fake AWS running in a container (mocks S3, DynamoDB,
    Secrets Manager) so you can test the generated app **without any real AWS
    account, keys, or cost.**
  - **app** — builds the generated app's `Dockerfile` and runs it with
    `AWS_ENDPOINT_URL=http://localstack:4566` so all AWS calls go to the fake
    LocalStack instead of real AWS.
  - Optionally **qdrant** if the app design needs a vector DB.

This is the "Sandbox" phase — meant to prove the app works *before* you spend
real AWS money provisioning it for real.

## 7. The "dummy store" — why it exists

`app/skills/sandbox.py` / `provisioning.py` / `deployment.py` all need an
`AppDesign` (what the app looks like) and `InfraConfig` options (what AWS
resources to use) as input. Normally another teammate's code ("Person 2":
requirements gathering + design) would produce these from a real conversation
with the LLM. Since that part isn't finished yet, `app/db/sqlite_store.py` +
`scripts/seed_dummy_infra.py` let you **fake it** — a hardcoded example
("a small todo-list REST API") is saved to a local SQLite file
(`.local/dummy_store.db`) under a `session_id`, so all the infra/sandbox code
can be developed and tested end-to-end independently.

This is a temporary scaffold — once the real design step exists, this file
becomes unnecessary.

## 8. How the agent ties it together (`app/agents/orchestrator.py`)

Every `@tool`-decorated function above (`generate_hcl_tool`, `run_terraform_tool`,
`generate_app_code_tool`, `deploy_to_lambda_tool`, etc.) is collected into
`ALL_SKILLS`. `build_orchestrator()` creates a LangGraph "ReAct" agent — the LLM
(GPT-4o) reads the system prompt (the 6 phases: requirements → design → sandbox →
infra select → deployment → monitoring) and decides which tool to call and when,
based on the conversation with the user. Approval gates (like "never `apply`
without human approval") are enforced by *instructions in the prompt*, not by
code — worth knowing, since it means the LLM has to actually follow the rule.

## 9. End-to-end flow (what actually happens, in order)

```
1. scripts/seed_dummy_infra.py demo-session
      → writes a fake AppDesign + 3 InfraConfig options into .local/dummy_store.db

2. generate_docker_compose_tool("demo-session")
      → generates app code (main.py, config.py, ...) + docker-compose.yml
      → you run `docker compose up --build` locally against LocalStack
      → curl http://localhost:8000/health   (proves the app works, no AWS needed)

3. generate_hcl_tool("demo-session", "balanced")
      → renders the 9 .tf.j2 templates into .terraform_workspaces/demo-session-app/

4. run_terraform_tool("init", "demo-session")
   run_terraform_tool("plan", "demo-session")   → review the plan!
   run_terraform_tool("apply", "demo-session")  → creates real AWS resources
      (needs real AWS credentials in your environment)

5. deploy_to_lambda_tool("demo-session")
      → zips app code, uploads to the real S3 bucket Terraform made,
        points the real Lambda at it

6. app_health_check_tool(function_url)
      → hits the real Lambda's /health endpoint until it responds

7. run_terraform_tool("destroy", "demo-session")
      → tears everything down again (don't forget this — avoids AWS charges!)
```

## 10. How you can test this yourself, step by step

### A. Sandbox-only (safe, free, no AWS account needed)

```bash
# from repo root
python scripts/seed_dummy_infra.py demo-session
```
This just writes to a local SQLite file — nothing touches the network.

To actually generate + run the sandbox app you'd currently need to call the
Python functions directly (there's no CLI entrypoint yet), e.g. in a Python shell:

```python
from app.db.sqlite_store import get_dummy_bundle
from app.skills.sandbox import generate_app_code, generate_docker_compose

bundle = get_dummy_bundle("demo-session")
app_code = generate_app_code(bundle["app_design"])
artifacts = generate_docker_compose(bundle["app_design"], app_code)

print(artifacts.docker_compose)   # inspect what would be written
```

To actually run it, you'd write `app_code` + `artifacts` to a folder and then:
```bash
docker compose up --build
curl http://localhost:8000/health
```

### B. Terraform-only, without AWS credentials (safest way to learn Terraform)

```python
from app.skills.provisioning import generate_hcl
# pass bundle["infra_options"][0] (cost_optimized) and bundle["app_design"]
generate_hcl(infra_config, app_design, "demo-session")
```
This writes real `.tf` files into `.terraform_workspaces/demo-session-app/`.
**Open those files and read them** — this is the best way to learn Terraform
syntax, since they're now plain, readable HCL (no more `{{ }}` placeholders).

You can even run `terraform validate` (checks syntax, no AWS calls, no
credentials needed) inside that folder once you `terraform init` — though
`init` will fail without a real S3 backend bucket/table unless you comment out
the `backend "s3"` block temporarily and use local state instead.

### C. Full flow against real AWS (costs may apply — be careful)

Only do this once you're comfortable with A and B:

1. Get AWS credentials (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`) — ideally
   a personal free-tier account, **never production**.
2. Create the two backend resources Terraform needs first (an S3 bucket + a
   DynamoDB table for locking), and set `TF_STATE_BUCKET` / `TF_LOCK_TABLE`
   env vars accordingly (see `.env.example`).
3. Run the flow in §9, steps 3–6.
4. **Always run step 7 (`destroy`) when done** so you don't get billed for
   resources left running.

### D. Testing without AWS at all — just check the code runs

```bash
python -c "from app.mcp import terraform as tf; print(tf.terraform_init('.'))"
```
This will fail gracefully (no `main.tf` in repo root) but proves the wrapper
and `terraform` CLI are wired correctly — useful for a first smoke test.

## 11. Key terms, in plain language

- **Terraform** — a tool that reads text files describing "I want these cloud
  resources" and creates/updates/destroys them to match, tracking what it made
  in a "state file."
- **HCL** — HashiCorp Configuration Language, the syntax `.tf` files use.
- **`init`** — downloads the AWS provider plugin, sets up the backend (where
  state is stored).
- **`plan`** — a dry run: "here's what I would create/change/destroy," nothing
  actually happens.
- **`apply`** — actually makes the changes in AWS.
- **`destroy`** — deletes everything Terraform created (important to run when
  you're done experimenting, to avoid ongoing costs).
- **Lambda** — AWS's "serverless function" service — you give it code, it runs
  it on demand, you don't manage servers.
- **Function URL** — a public HTTPS endpoint AWS gives a Lambda, no extra
  gateway service needed.
- **DynamoDB** — AWS's managed NoSQL database.
- **IAM role** — defines *what a resource is allowed to do* (e.g., "this Lambda
  can write to this DynamoDB table but nothing else").
- **boto3** — AWS's official Python SDK (what `app/mcp/aws.py` uses).
- **LocalStack** — a Docker container that mimics AWS services locally, for
  free, offline testing.
