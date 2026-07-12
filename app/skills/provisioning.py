"""HCL generation + Terraform execution (docs/tasks.md P3-5, P3-6).

Deviation from the doc: only 5 flat root-module .tf files are generated (iam,
lambda, dynamodb, storage, secrets + monitoring + outputs), not 7 nested
`modules/*` directories with a vpc/compute-choice/database split. There is no
VPC module because the chosen compute target is Lambda + Function URL (no
public IP, no NAT gateway — see architecture decision), and no separate
"compute choice" module because Lambda is the only target for this POC.
Flat files avoid Terraform module-source path issues inside a generated temp
workspace, which matters more for reliability here than doc-parity.
"""
import io
import os
import zipfile
from pathlib import Path

import jinja2
from langchain_core.tools import tool

from app.db.schemas import InfraConfig, AppDesign
from app.db.sqlite_store import get_dummy_bundle
from app.mcp import terraform as tf

_TEMPLATE_DIR = Path(__file__).parent.parent.parent / "templates"
_WORKSPACE_ROOT = Path(os.getenv("TF_WORKSPACE_ROOT", ".terraform_workspaces"))

_TEMPLATE_FILES = [
    "backend.tf.j2",
    "variables.tf.j2",
    "iam.tf.j2",
    "lambda.tf.j2",
    "dynamodb.tf.j2",
    "storage.tf.j2",
    "secrets.tf.j2",
    "monitoring.tf.j2",
    "outputs.tf.j2",
]

_MEMORY_BY_LABEL = {"cost_optimized": 128, "balanced": 256, "latency_optimized": 512}
_PROVISIONED_CONCURRENCY_BY_LABEL = {"cost_optimized": 0, "balanced": 0, "latency_optimized": 1}


def workspace_dir(session_id: str, stack_name: str) -> Path:
    return _WORKSPACE_ROOT / f"{session_id}-{stack_name}"


def generate_hcl(infra_config: InfraConfig, app_design: AppDesign, session_id: str, stack_name: str = "app") -> dict[str, str]:
    """Render Terraform files for the selected InfraConfig into a per-session workspace.
    Returns dict[filename -> rendered content] for UI review (P1's terraform plan diff view)."""
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(str(_TEMPLATE_DIR)), keep_trailing_newline=True)
    ctx = {
        "session_id": session_id,
        "stack_name": stack_name,
        "aws_region": os.getenv("AWS_DEFAULT_REGION", "us-east-1"),
        "tf_state_bucket": os.getenv("TF_STATE_BUCKET", ""),
        "tf_lock_table": os.getenv("TF_LOCK_TABLE", "terraform-state-locks"),
        "backend_key": f"{session_id}/{stack_name}/terraform.tfstate",
        "lambda_memory_mb": _MEMORY_BY_LABEL.get(infra_config.label, 256),
        "provisioned_concurrency": _PROVISIONED_CONCURRENCY_BY_LABEL.get(infra_config.label, 0),
    }

    out_dir = workspace_dir(session_id, stack_name)
    out_dir.mkdir(parents=True, exist_ok=True)

    rendered: dict[str, str] = {}
    for template_name in _TEMPLATE_FILES:
        content = env.get_template(template_name).render(**ctx)
        out_name = template_name.removesuffix(".j2")
        (out_dir / out_name).write_text(content, encoding="utf-8")
        rendered[out_name] = content

    _write_placeholder_zip(out_dir / "placeholder.zip")
    return rendered


def _write_placeholder_zip(path: Path) -> None:
    """Lambda requires *some* deployable code at create time. This stub handler is
    immediately overwritten by deployment.py's package_app_zip + lambda update-function-code
    once the app code is generated and approved — terraform's `ignore_changes` on the
    function's filename/hash keeps it from fighting that out-of-band update."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("main.py", "def handler(event, context):\n    return {'statusCode': 200, 'body': 'placeholder'}\n")
    path.write_bytes(buf.getvalue())


def run_terraform(op: str, session_id: str, stack_name: str = "app") -> dict:
    """op in {'init', 'validate', 'plan', 'apply', 'destroy'}.
    'apply' must only be called after the caller has surfaced the plan and the human
    has clicked Approve (P1's LangGraph approval gate pattern) — this function does
    not itself gate anything, it just executes."""
    wd = str(workspace_dir(session_id, stack_name))
    if op == "init":
        return tf.terraform_init(wd)
    if op == "validate":
        return tf.terraform_validate(wd)
    if op == "plan":
        return tf.terraform_plan(wd)
    if op == "apply":
        return tf.terraform_apply(wd)
    if op == "destroy":
        return tf.terraform_destroy(wd)
    raise ValueError(f"unknown terraform op: {op}")


def get_terraform_outputs(session_id: str, stack_name: str = "app") -> dict:
    import json
    result = tf.terraform_output(str(workspace_dir(session_id, stack_name)))
    if not result["ok"]:
        return {}
    parsed = json.loads(result["stdout"] or "{}")
    return {k: v.get("value") for k, v in parsed.items()}


# ── @tool wrappers registered into ALL_SKILLS ────────────────────────────────
# Until Person 2's design_application/derive_infra_options are live, these read
# app_design/InfraConfig from the local dummy store (app/db/sqlite_store.py)
# keyed by session_id, instead of from AgentState. Swap the lookup to AgentState
# once Person 2 ships — the generate_hcl/run_terraform core functions don't change.

@tool
def generate_hcl_tool(session_id: str, infra_label: str, stack_name: str = "app") -> dict:
    """Generate Terraform HCL for a session's selected infrastructure option.
    infra_label must be one of: cost_optimized, latency_optimized, balanced."""
    bundle = get_dummy_bundle(session_id)
    if not bundle:
        raise ValueError(
            f"No design bundle for session_id={session_id!r}. "
            "Run `python scripts/seed_dummy_infra.py {session_id}` or complete Phase 2 first."
        )
    infra_config = next((c for c in bundle["infra_options"] if c.label == infra_label), None)
    if not infra_config:
        raise ValueError(f"No infra option labeled {infra_label!r} for session {session_id!r}")
    rendered = generate_hcl(infra_config, bundle["app_design"], session_id, stack_name)
    return {"files": list(rendered.keys()), "workspace": str(workspace_dir(session_id, stack_name))}


@tool
def run_terraform_tool(op: str, session_id: str, stack_name: str = "app") -> dict:
    """Run a terraform operation for a session's stack: init, validate, plan, apply, or destroy.
    NEVER call op='apply' without explicit prior human approval of the plan output."""
    return run_terraform(op, session_id, stack_name)


PROVISIONING_SKILLS = [generate_hcl_tool, run_terraform_tool]
