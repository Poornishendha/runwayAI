"""Package + deploy the generated app to the provisioned Lambda, then health-check it
(docs/tasks.md P3-7, P3-8 — adapted: zip-to-S3-to-Lambda instead of docker_build_push
to ECR + deploy_to_ec2/ecs/lambda, since the only compute target in this POC is Lambda).
"""
import io
import os
import zipfile

from langchain_core.tools import tool

from app.mcp import aws as aws_mcp
from app.skills.provisioning import get_terraform_outputs

_ARTIFACTS_BUCKET_ENV = "TF_ARTIFACTS_BUCKET"


def package_app_zip(app_code: dict[str, str]) -> bytes:
    """Zip generated app files (dependencies are baked into the Lambda's own image/layer
    in a real build; for this POC scaffold the handler has no third-party imports beyond
    boto3, which Lambda's Python runtime already provides)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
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
        aws_mcp.s3_upload_file(local_path, bucket, key)
    finally:
        os.unlink(local_path)

    aws_mcp.lambda_update_function_code(function_name, bucket, key)
    result = aws_mcp.lambda_wait_active(function_name)

    function_url = outputs.get("function_url") or aws_mcp.lambda_get_function_url(function_name)
    return {
        "ok": result["ok"],
        "function_name": function_name,
        "function_url": function_url,
        "error": result.get("error"),
    }


def app_health_check(function_url: str, retries: int = 20, interval_s: int = 3) -> dict:
    """GET {function_url}health — Lambda cold starts can take a few seconds on first hit."""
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


# ── @tool wrappers registered into ALL_SKILLS ────────────────────────────────

@tool
def deploy_to_lambda_tool(session_id: str, stack_name: str = "app") -> dict:
    """Deploy the session's generated app code to its provisioned Lambda function.
    Must run after run_terraform('apply', ...) has succeeded."""
    from app.db.sqlite_store import get_dummy_bundle
    from app.skills.sandbox import generate_app_code

    bundle = get_dummy_bundle(session_id)
    if not bundle:
        raise ValueError(f"No design bundle for session_id={session_id!r}. Run scripts/seed_dummy_infra.py first.")
    app_code = generate_app_code(bundle["app_design"])
    return deploy_to_lambda(app_code, session_id, stack_name)


@tool
def app_health_check_tool(function_url: str) -> dict:
    """Poll the deployed app's /health endpoint until it responds 200 or retries are exhausted."""
    return app_health_check(function_url)


DEPLOYMENT_SKILLS = [deploy_to_lambda_tool, app_health_check_tool]
