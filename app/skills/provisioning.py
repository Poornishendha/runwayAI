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
from typing import Annotated

import jinja2
from langchain_core.tools import tool, InjectedToolCallId
from langchain_core.messages import ToolMessage
from langgraph.prebuilt import InjectedState
from langgraph.types import Command, interrupt

from app.db.schemas import InfraConfig, AppDesign, COMPUTE_TARGET_BY_LABEL
from app.mcp import terraform as tf
from app.observability.logger import get_logger

logger = get_logger(__name__)

_TEMPLATE_DIR = Path(__file__).parent.parent.parent / "templates"
_WORKSPACE_ROOT = Path(os.getenv("TF_WORKSPACE_ROOT", ".terraform_workspaces"))

_TEMPLATE_FILES = [
    "backend.tf.j2",
    "variables.tf.j2",
    "iam.tf.j2",
    "lambda.tf.j2",
    "ec2.tf.j2",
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
        "compute_type": COMPUTE_TARGET_BY_LABEL.get(infra_config.label, "lambda"),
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


# ── @tool wrapper registered into ALL_SKILLS ─────────────────────────────────

@tool
def provision_infrastructure(
    state: Annotated[dict, InjectedState],
    tool_call_id: Annotated[str, InjectedToolCallId],
) -> Command:
    """Generate Terraform HCL for the selected InfraConfig, run init/validate/plan,
    then pause and surface the plan for human approval before ever calling apply.

    Call this automatically once infra is selected (derive_infra_options sets
    phase=DEPLOYMENT + selected_infra) — the interrupt() below is the real gate,
    matching the "NEVER apply infra changes without explicit user approval" rule.
    """
    if state.get("infra_resources") is not None:
        return Command(update={
            "messages": [ToolMessage(
                content="Infrastructure was already provisioned — do not call this again. "
                        "Call deploy_application next.",
                tool_call_id=tool_call_id,
            )],
        })

    design = state.get("app_design")
    infra_config = state.get("selected_infra")
    session_id = state.get("session_id")
    stack_name = "app"

    if design is None or infra_config is None:
        return Command(update={
            "messages": [ToolMessage(
                content="Missing app_design or selected_infra — cannot provision yet.",
                tool_call_id=tool_call_id,
            )],
        })

    rendered = generate_hcl(infra_config, design, session_id, stack_name)

    init_result = run_terraform("init", session_id, stack_name)
    if not init_result.get("ok"):
        error = init_result.get("stderr") or init_result.get("stdout")
        logger.error(f"terraform init failed: {error}")
        return Command(update={
            "messages": [ToolMessage(
                content=f"terraform init failed: {error}",
                tool_call_id=tool_call_id,
            )],
        })

    validate_result = run_terraform("validate", session_id, stack_name)
    if not validate_result.get("ok"):
        error = validate_result.get("stderr") or validate_result.get("stdout")
        logger.error(f"terraform validate failed: {error}")
        return Command(update={
            "messages": [ToolMessage(
                content=f"terraform validate failed: {error}",
                tool_call_id=tool_call_id,
            )],
        })

    plan_result = run_terraform("plan", session_id, stack_name)

    decision = interrupt({
        "type": "terraform_plan_confirmation",
        "files": rendered,
        "plan_output": plan_result.get("stdout") or plan_result.get("stderr") or "",
    })

    if decision is True:
        apply_result = run_terraform("apply", session_id, stack_name)
        if not apply_result.get("ok"):
            error = apply_result.get("stderr") or apply_result.get("stdout")
            logger.error(f"terraform apply failed: {error}")
            return Command(update={
                "messages": [ToolMessage(
                    content=f"terraform apply failed: {error}",
                    tool_call_id=tool_call_id,
                )],
            })

        outputs = get_terraform_outputs(session_id, stack_name)
        logger.info("Infrastructure provisioned — advancing to app deployment")
        return Command(update={
            "infra_resources": outputs,
            "messages": [ToolMessage(
                content="Infrastructure provisioned. Ready to deploy the application.",
                tool_call_id=tool_call_id,
            )],
        })

    logger.info(f"Terraform plan not approved (decision={decision!r}) — staying in DEPLOYMENT")
    return Command(update={
        "messages": [ToolMessage(
            content="The user rejected the terraform plan — infrastructure not applied.",
            tool_call_id=tool_call_id,
        )],
    })


PROVISIONING_SKILLS = [provision_infrastructure]
SKILLS = PROVISIONING_SKILLS  # picked up by app/skills/registry.py
