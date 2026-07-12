# Deploy Walkthrough — From Zero to a Live AWS App

A complete, copy-pasteable walkthrough for a teammate who has never run this
project before: install tools → get AWS keys → configure `.env` → (optional)
test the sandbox locally → provision AWS infra → deploy the app → verify
everything was actually created → test the live endpoint → tear it all down.

Written for Windows + PowerShell/Git Bash, since that's this project's dev
environment; swap the install commands for your OS's package manager if
you're on macOS/Linux.

---

## 1. Install required tools

| Tool | Why | Install |
|---|---|---|
| **Python 3.11+** | Runs the app | https://www.python.org/downloads/ (check "Add to PATH" on Windows) |
| **Poetry** | Dependency manager | `pipx install poetry` (install `pipx` first: `python -m pip install --user pipx && pipx ensurepath`) |
| **Git** | Clone the repo | https://git-scm.com/downloads |
| **Docker Desktop** | Only needed for the optional local sandbox (Phase 3) | https://www.docker.com/products/docker-desktop/ |
| **Terraform CLI 1.9+** | Provisions real AWS infra (Phases 4–5) | https://developer.hashicorp.com/terraform/install — download the Windows zip, unzip `terraform.exe` somewhere, and either add that folder to `PATH` or point `TERRAFORM_LOCAL_PATH` at it in `.env` |
| **AWS CLI v2** | Used for the verification/cleanup steps below | https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html |

Verify each is on `PATH`:

```bash
python --version
poetry --version
git --version
docker --version        # only if testing the sandbox
terraform --version     # must be >= 1.9
aws --version
```

---

## 2. Get AWS access (IAM user + access keys)

You need an **IAM user** with programmatic access — not the AWS root account.

1. Ask whoever owns the team's AWS account (or your own account if this is a personal sandbox) to create an IAM user for you, or create one yourself if you have IAM admin rights:
   - AWS Console → **IAM** → **Users** → **Create user**
   - Username: e.g. `<yourname>-local`
   - Attach a policy with permissions for Lambda, DynamoDB, S3, IAM (limited), Secrets Manager, CloudWatch, SNS — either an existing team policy, or `AdministratorAccess` for a disposable personal/sandbox account (not recommended for a shared team account).
2. On the user's page → **Security credentials** tab → **Access keys** → **Create access key** → choose **Command Line Interface (CLI)**.
3. Copy the **Access key ID** and **Secret access key** immediately — the secret is only shown once.
4. (Optional, for console login instead of just CLI) Same page → enable **console access** and set a password if you also want to browse the AWS Console UI directly.

Keep these values somewhere private — you'll paste them into `.env` in Step 4, and `.env` is git-ignored so they never get committed.

---

## 3. Clone and install the project

```bash
git clone <repo-url>
cd RunwayAI
poetry install
```

---

## 4. Configure `.env`

```bash
cp .env.example .env
```

Open `.env` and fill in:

| Variable | Value |
|---|---|
| `OPENAI_API_KEY` | required — get one at platform.openai.com |
| `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT` | required for tracing (free tier works) |
| `QDRANT_URL`, `QDRANT_API_KEY` | required for RAG (free tier works) |
| `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | from Step 2 |
| `AWS_DEFAULT_REGION` | e.g. `us-east-1` |
| `TF_STATE_BUCKET` | **a real, already-existing S3 bucket** for Terraform remote state (create it — see below) |
| `TF_LOCK_TABLE` | a DynamoDB table for state locking, e.g. `terraform-state-locks` (create it — see below) |
| `TF_ARTIFACTS_BUCKET` | a second S3 bucket for Lambda deployment zips (create it, or reuse one) |
| `TERRAFORM_LOCAL_PATH` | full path to `terraform.exe`, only if it's not already on `PATH` |

**Two of these must be created in AWS before anything else works** — this is the single most common source of confusing failures on this project:

```bash
# Terraform remote-state bucket (name must be globally unique)
aws s3 mb s3://<your-unique-bucket-name> --region us-east-1

# DynamoDB lock table
aws dynamodb create-table --table-name terraform-state-locks \
  --attribute-definitions AttributeName=LockID,AttributeType=S \
  --key-schema AttributeName=LockID,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST

# Artifacts bucket for Lambda zips
aws s3 mb s3://<your-artifacts-bucket-name> --region us-east-1
```

If `TF_STATE_BUCKET` is left blank, `terraform init` fails immediately with:
`Error: Invalid Value — the value cannot be empty or all whitespace`.

If `TF_LOCK_TABLE` doesn't actually exist, `terraform plan`/`apply` fails while
acquiring the state lock with `ResourceNotFoundException`.

**Sanity-check your `.env` actually loaded correctly** before moving on — a common mistake is saving the bucket name under a slightly different key than the code reads:

```bash
poetry run python -c "
from dotenv import load_dotenv; load_dotenv()
import os
print('TF_STATE_BUCKET     =', repr(os.getenv('TF_STATE_BUCKET')))
print('TF_LOCK_TABLE       =', repr(os.getenv('TF_LOCK_TABLE')))
print('TF_ARTIFACTS_BUCKET =', repr(os.getenv('TF_ARTIFACTS_BUCKET')))
"
```
None of these should print `None` or `''`.

Also create the app's own DynamoDB tables (checkpoints, token events, costs, evals) once:

```bash
poetry run python scripts/setup_dynamo_tables.py
```

---

## 5. (Optional) Test the app locally in a Docker sandbox — no AWS cost

This step is **optional** — you can skip straight to Step 6 if you just want to provision real AWS infra. It's useful if you want to see/test the generated app before spending anything in AWS.

Phase 3 of the flow generates a FastAPI app + `docker-compose.yml` that runs against **LocalStack** (mocked AWS services) — nothing here touches your real AWS account.

```bash
poetry run streamlit run app/main.py
```

Open http://localhost:8501, pick a persona, and walk through Phases 1–3 (requirements → design → sandbox). When the sandbox is generated, click through to test it, or run it manually:

```bash
cd .sandbox_out          # created by the sandbox phase
docker compose up --build
# in another terminal:
curl http://localhost:8000/health
docker compose down -v
```

When you're satisfied, click **"Ready to Deploy"** in the UI to move on to real AWS provisioning (Phase 4–5), or just proceed to Step 6 below and drive it from the CLI instead.

---

## 6. Provision real AWS infrastructure

You can do this either through the Streamlit UI (recommended — it shows the Terraform plan and gates `apply` behind your explicit approval), or from the CLI for scripting/testing.

### Via the UI
```bash
poetry run streamlit run app/main.py
```
Walk through the phases; at Phase 4 pick an infra option (Cost-Optimized / Balanced / Latency-Optimized), review the Terraform plan shown, and click **Approve & Apply**. Then review the generated app code and click **Deploy application**.

### Via the CLI (for a quick scripted run using the seeded dummy design)
```bash
# Seed a dummy AppDesign + InfraConfig bundle (skips needing Phase 1-2 to be built)
poetry run python scripts/seed_dummy_infra.py demo-session

# init + validate
poetry run python -c "
from app.skills.provisioning import run_terraform
print(run_terraform('init', 'demo-session', 'app'))
print(run_terraform('validate', 'demo-session', 'app'))
"

# plan — READ THIS OUTPUT before applying
poetry run python -c "
from app.skills.provisioning import run_terraform
print(run_terraform('plan', 'demo-session', 'app')['stdout'])
"

# apply — creates real AWS resources
poetry run python -c "
from app.skills.provisioning import run_terraform
print(run_terraform('apply', 'demo-session', 'app'))
"

# deploy the generated app code onto the now-existing Lambda
poetry run python -c "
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

`{'ok': True, ...}` from `app_health_check` means you have a live, real AWS endpoint.

---

## 7. Verify infra was actually created in AWS

**Preferred — one script, checks everything:**

```bash
poetry run python scripts/check_infra.py demo-session app
```

Prints `[OK]` / `[--] NOT FOUND` for the Lambda function (+ Function URL), DynamoDB table, S3 artifacts bucket, Secrets Manager entry, SNS topic, and IAM role. Run it with no arguments to auto-discover and check every session found in `TF_STATE_BUCKET`.

If you're driving through the UI, the same info is in the **"What was created in AWS (terraform outputs)"** expander on the Deploy phase screen — no separate lookup needed.

**Manual / AWS Console check**, if you want to see it with your own eyes:

1. Log into the AWS Console (see Step 2 above for console password setup if you skipped it), make sure the region selector (top right) matches your `AWS_DEFAULT_REGION`.
2. **Lambda** console → Functions → find `<session_id>-app` → should be `Active`, and `Code size` should be several MB (not ~1KB — a 1KB code size means only a placeholder stub deployed, not the real app).
3. **DynamoDB** console → Tables → `<session_id>-app-data` should exist.
4. **S3** console → Buckets → `<session_id>-app-artifacts` should exist.
5. **Secrets Manager** console → `<session_id>-app-secrets` should exist.
6. **CloudWatch** console → Log groups → `/aws/lambda/<session_id>-app`, and Alarms → 2 alarms prefixed with the session id.

Or via CLI:
```bash
aws lambda get-function --function-name demo-session-app --query 'Configuration.[State,LastUpdateStatus,CodeSize]'
aws lambda get-function-url-config --function-name demo-session-app --query FunctionUrl --output text
aws dynamodb describe-table --table-name demo-session-app-data --query 'Table.TableStatus'
aws s3api get-public-access-block --bucket demo-session-app-artifacts
aws logs tail /aws/lambda/demo-session-app --since 10m
```

---

## 8. Test the deployed application

1. Get the Function URL from `scripts/check_infra.py`, the UI's terraform-outputs expander, or:
   ```bash
   aws lambda get-function-url-config --function-name demo-session-app --query FunctionUrl --output text
   ```
2. Hit the health check (first request may be slow — Lambda cold start):
   ```bash
   curl https://<function-url>/health
   ```
   Expect `200 OK`.
3. Exercise the generated API routes, e.g. (routes depend on what was generated for your app):
   ```bash
   curl -X POST https://<function-url>/todos -H "Content-Type: application/json" -d '{"title":"test"}'
   curl https://<function-url>/todos
   ```
4. Tail Lambda logs in another terminal while you `curl`, to confirm invocations are actually landing:
   ```bash
   aws logs tail /aws/lambda/demo-session-app --follow
   ```

If you're driving through the Streamlit UI, the live URL is shown directly once deployment finishes: **"Application live: `<url>`"** on the Deploy phase screen.

---

## 9. Clean up — always do this after a demo/test

**Do not delete resources by hand in the console.** Use the destroy script (or `terraform destroy` directly) so Terraform's own state stays in sync and nothing gets silently orphaned (and keeps costing money).

**Preferred — one script, handles versioned S3 buckets automatically:**

```bash
poetry run python scripts/destroy_infra.py demo-session app   # destroy one session's stack
poetry run python scripts/destroy_infra.py --all               # destroy every local workspace under .terraform_workspaces/
```

This re-runs `terraform init` (to reconnect to remote state), empties the per-session S3 artifacts bucket first (a versioned bucket with objects in it blocks `terraform destroy` with `BucketNotEmpty` otherwise — this trips people up every time), then runs `terraform destroy -auto-approve`.

**Manual equivalent:**
```bash
poetry run python -c "
from app.skills.provisioning import run_terraform
result = run_terraform('destroy', 'demo-session', 'app')
print(result['stdout'])
print(result['stderr'])
"
```

**Verify nothing was left behind** — re-run `scripts/check_infra.py demo-session app`; every line should read `[--] NOT FOUND`. Or manually:
```bash
aws lambda get-function --function-name demo-session-app                      # should error: ResourceNotFoundException
aws dynamodb describe-table --table-name demo-session-app-data                # should error: ResourceNotFoundException
aws s3 ls | grep demo-session-app-artifacts                                   # should print nothing
aws secretsmanager list-secrets --query "SecretList[?Name=='demo-session-app-secrets']"   # should be empty
aws logs describe-log-groups --log-group-name-prefix /aws/lambda/demo-session-app        # should be empty
aws cloudwatch describe-alarms --alarm-name-prefix demo-session-app          # should be empty
```

If `terraform destroy` fails partway (e.g. network blip), just re-run it — it's idempotent. If it still won't converge, delete the specific stuck resource manually via the AWS CLI/Console and re-run `destroy` so the state file reconciles.

**Two S3 buckets are never touched by destroy** — they're shared across sessions/demos and were created once in Step 4: `TF_STATE_BUCKET` (Terraform remote state) and `TF_ARTIFACTS_BUCKET`. Only delete those manually if you're retiring the whole project, not after each demo.

---

## Troubleshooting quick-reference

| Symptom | Cause | Fix |
|---|---|---|
| `terraform init` fails: `Error: Invalid Value — bucket cannot be empty` | `TF_STATE_BUCKET` is blank in `.env` | Set it to a real, already-created S3 bucket name (Step 4) |
| `terraform plan`/`apply` fails acquiring state lock, `ResourceNotFoundException` | `TF_LOCK_TABLE` DynamoDB table doesn't exist | Create it (Step 4 command) |
| `terraform destroy` fails with `BucketNotEmpty` | Per-session S3 artifacts bucket has (versioned) objects in it | Use `scripts/destroy_infra.py`, which empties it first, or empty it manually before destroying |
| Lambda `CodeSize` is ~1KB after deploy | Real app code / dependencies never got uploaded — only the placeholder stub is deployed | Re-run the deploy step; check `deploy_application` logs for errors |
| Function URL returns `403 Forbidden` | Resource policy propagation delay, or `AuthType` mismatch | Wait a few seconds and retry; check `aws lambda get-policy --function-name <name>` allows `lambda:InvokeFunctionUrl` for `Principal: "*"` |
| Invoking the Lambda directly errors `No module named 'fastapi'` (or similar) | Deployment zip didn't bundle third-party dependencies | Should already be fixed in `app/skills/deployment.py`'s `package_app_zip` (bundles `requirements.txt` via `pip install --target`) — if you still see this, check that fix is present |
