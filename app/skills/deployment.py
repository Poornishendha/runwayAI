"""Package + deploy the generated app to the provisioned compute target (Lambda or
EC2, see app/db/schemas.py:COMPUTE_TARGET_BY_LABEL), then health-check it
(docs/tasks.md P3-7, P3-8 — adapted: zip-to-S3 artifact deployment for both
targets instead of docker_build_push to ECR).
"""
import io
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Annotated

from langchain_core.tools import tool, InjectedToolCallId
from langchain_core.messages import ToolMessage
from langgraph.prebuilt import InjectedState
from langgraph.types import Command, interrupt

from app.mcp import aws as aws_mcp
from app.skills.provisioning import get_terraform_outputs
from app.state import Phase
from app.observability.logger import get_logger

logger = get_logger(__name__)

_ARTIFACTS_BUCKET_ENV = "TF_ARTIFACTS_BUCKET"


def package_app_zip(app_code: dict[str, str]) -> bytes:
    """Zip generated app files together with their third-party dependencies.
    sandbox.py's generated main.py imports fastapi + mangum (see requirements.txt
    it emits), so a zip deployment (unlike the Docker path) must vendor those
    packages into the zip root itself — Lambda's Python runtime only provides
    boto3 out of the box."""
    requirements = app_code.get("requirements.txt", "")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        if requirements.strip():
            req_file = tmp_path / "requirements.txt"
            req_file.write_text(requirements, encoding="utf-8")
            subprocess.run(
                [sys.executable, "-m", "pip", "install",
                 "-r", str(req_file), "--target", str(tmp_path),
                 "--only-binary=:all:", "--platform", "manylinux2014_x86_64",
                 "--python-version", "3.12", "--implementation", "cp"],
                check=True, capture_output=True, text=True,
            )

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for root, _, files in os.walk(tmp_path):
                for fname in files:
                    fpath = Path(root) / fname
                    zf.write(fpath, fpath.relative_to(tmp_path))
            for path, content in app_code.items():
                if path in ("Dockerfile", "requirements.txt"):
                    continue  # not part of the Lambda zip payload
                zf.writestr(path, content)
        return buf.getvalue()


def deploy_to_lambda(app_code: dict[str, str], session_id: str, stack_name: str = "app") -> dict:
    """Upload the packaged app to S3, point the Terraform-provisioned Lambda at it,
    and wait for the update to finish. Requires `run_terraform('apply', ...)` to have
    already run (the function + bucket must exist)."""
    outputs = get_terraform_outputs(session_id, stack_name)
    function_name = outputs.get("lambda_function_name")
    bucket = outputs.get("artifacts_bucket") or os.getenv(_ARTIFACTS_BUCKET_ENV)
    if not function_name or not bucket:
        raise RuntimeError(
            "No terraform outputs found — run run_terraform('apply', ...) before deploying code."
        )

    zip_bytes = package_app_zip(app_code)
    key = f"lambda-code/{session_id}/{stack_name}.zip"

    import tempfile
    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as f:
        f.write(zip_bytes)
        local_path = f.name
    try:
        aws_mcp.s3_upload_file(local_path, bucket, key, session_id, stack_name)
    finally:
        os.unlink(local_path)

    aws_mcp.lambda_update_function_code(function_name, bucket, key, session_id, stack_name)
    result = aws_mcp.lambda_wait_active(function_name)

    app_url = outputs.get("app_url") or outputs.get("function_url") or aws_mcp.lambda_get_function_url(function_name)
    return {
        "ok": result["ok"],
        "function_name": function_name,
        "app_url": app_url,
        "error": result.get("error"),
    }


def deploy_to_ec2(app_code: dict[str, str], session_id: str, stack_name: str = "app") -> dict:
    """Upload the packaged app to S3, then pull + restart it on the provisioned EC2
    instance over SSM Run Command (no SSH key pair needed). Requires
    `run_terraform('apply', ...)` to have already run (instance + bucket must exist)."""
    outputs = get_terraform_outputs(session_id, stack_name)
    instance_id = outputs.get("ec2_instance_id")
    bucket = outputs.get("artifacts_bucket") or os.getenv(_ARTIFACTS_BUCKET_ENV)
    if not instance_id or not bucket:
        raise RuntimeError(
            "No terraform outputs found — run run_terraform('apply', ...) before deploying code."
        )

    zip_bytes = package_app_zip(app_code)
    key = f"ec2-code/{session_id}/{stack_name}.zip"

    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as f:
        f.write(zip_bytes)
        local_path = f.name
    try:
        aws_mcp.s3_upload_file(local_path, bucket, key, session_id, stack_name)
    finally:
        os.unlink(local_path)

    result = aws_mcp.ssm_deploy_zip(instance_id, bucket, key, session_id, stack_name)

    app_url = outputs.get("app_url")
    return {
        "ok": result["ok"],
        "instance_id": instance_id,
        "app_url": app_url,
        "error": result.get("error"),
    }


def app_health_check(function_url: str, retries: int = 20, interval_s: int = 3) -> dict:
    """GET {function_url}health — Lambda cold starts (or EC2 boot/service restart) can
    take a few seconds on first hit."""
    import time
    import httpx

    url = function_url.rstrip("/") + "/health"
    last_error = None
    for _ in range(retries):
        try:
            resp = httpx.get(url, timeout=5)
            if resp.status_code == 200:
                return {"ok": True, "live_endpoint_url": function_url}
            last_error = f"status {resp.status_code}"
        except httpx.HTTPError as e:
            last_error = str(e)
        time.sleep(interval_s)
    return {"ok": False, "error": last_error}


# ── @tool wrapper registered into ALL_SKILLS ─────────────────────────────────

@tool
def deploy_application(
    state: Annotated[dict, InjectedState],
    tool_call_id: Annotated[str, InjectedToolCallId],
) -> Command:
    """Pause for the user's "Deploy Application" click in the Phase 5 UI, then
    package + upload the generated app code to the provisioned Lambda and
    health-check it before marking the app live.

    Call this automatically once infra_resources are set (provision_infrastructure
    succeeded) — the interrupt() below is the real approval gate.
    """
    if state.get("app_endpoint") is not None:
        return Command(update={
            "messages": [ToolMessage(
                content="The application is already deployed and live — do not deploy again.",
                tool_call_id=tool_call_id,
            )],
        })

    app_code = state.get("app_code")
    infra_resources = state.get("infra_resources")
    session_id = state.get("session_id")

    if not app_code or not infra_resources:
        return Command(update={
            "messages": [ToolMessage(
                content="App code or provisioned infrastructure not ready yet — cannot deploy.",
                tool_call_id=tool_call_id,
            )],
        })

    decision = interrupt({"type": "deploy_confirmation"})

    if decision is True:
        deploy_fn = deploy_to_ec2 if "ec2_instance_id" in infra_resources else deploy_to_lambda
        result = deploy_fn(app_code, session_id)
        if not result.get("ok"):
            return Command(update={
                "messages": [ToolMessage(
                    content=f"Deployment failed: {result.get('error')}", tool_call_id=tool_call_id,
                )],
            })

        health = app_health_check(result["app_url"])
        if not health.get("ok"):
            return Command(update={
                "messages": [ToolMessage(
                    content=f"Deployed but health check failed: {health.get('error')}",
                    tool_call_id=tool_call_id,
                )],
            })

        logger.info("Application deployed and healthy — advancing to MONITORING")
        return Command(update={
            "app_endpoint": health["live_endpoint_url"],
            "phase": Phase.MONITORING,
            "messages": [ToolMessage(
                content=f"Application is live at {health['live_endpoint_url']}.",
                tool_call_id=tool_call_id,
            )],
        })

    logger.info(f"Deploy not approved (decision={decision!r}) — staying in DEPLOYMENT")
    return Command(update={
        "messages": [ToolMessage(
            content="The user has not approved deployment yet.", tool_call_id=tool_call_id,
        )],
    })


DEPLOYMENT_SKILLS = [deploy_application]
SKILLS = DEPLOYMENT_SKILLS  # picked up by app/skills/registry.py
