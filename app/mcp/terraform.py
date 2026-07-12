"""Terraform execution wrapper.

docs/tasks.md specifies wrapping `hashicorp/terraform-mcp-server` over JSON-RPC.
For this POC we call the `terraform` CLI directly via subprocess instead — one
fewer moving part to install/debug on a local Windows demo box, and the function
signatures below match what the MCP wrapper would expose, so swapping in the real
MCP server later doesn't change any caller.

Security: user AWS creds (AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY / AWS_SESSION_TOKEN)
are read from the current process env (session env vars, per P1-5) and passed into the
subprocess env only — never logged, never written to disk.
"""
import os
import subprocess
from pathlib import Path

_TERRAFORM_BIN = os.getenv("TERRAFORM_LOCAL_PATH") or "terraform"
_APPLY_TIMEOUT_S = 900

_SECRET_ENV_KEYS = {"AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"}


def _subprocess_env() -> dict:
    env = os.environ.copy()
    env.setdefault("TF_IN_AUTOMATION", "true")
    return env


def _redact(text: str) -> str:
    secret = os.getenv("AWS_SECRET_ACCESS_KEY")
    if secret:
        text = text.replace(secret, "***")
    token = os.getenv("AWS_SESSION_TOKEN")
    if token:
        text = text.replace(token, "***")
    return text


def _run(args: list[str], working_dir: str, timeout: int) -> dict:
    working_dir = str(Path(working_dir))
    try:
        proc = subprocess.run(
            [_TERRAFORM_BIN, *args],
            cwd=working_dir,
            env=_subprocess_env(),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": _redact(proc.stdout),
            "stderr": _redact(proc.stderr),
        }
    except subprocess.TimeoutExpired as e:
        return {
            "ok": False,
            "returncode": None,
            "stdout": _redact(e.stdout or ""),
            "stderr": f"terraform {args[0]} timed out after {timeout}s",
        }
    except FileNotFoundError:
        return {
            "ok": False,
            "returncode": None,
            "stdout": "",
            "stderr": f"terraform binary not found at '{_TERRAFORM_BIN}'. Set TERRAFORM_LOCAL_PATH in .env.",
        }


def terraform_init(working_dir: str) -> dict:
    return _run(["init", "-input=false", "-no-color"], working_dir, timeout=120)


def terraform_validate(working_dir: str) -> dict:
    return _run(["validate", "-no-color"], working_dir, timeout=60)


def terraform_plan(working_dir: str) -> dict:
    result = _run(["plan", "-input=false", "-no-color", "-out=tfplan"], working_dir, timeout=180)
    return result


def terraform_apply(working_dir: str) -> dict:
    """Requires an existing tfplan from terraform_plan(). Caller must gate this on user approval."""
    return _run(["apply", "-input=false", "-no-color", "-auto-approve", "tfplan"], working_dir, timeout=_APPLY_TIMEOUT_S)


def terraform_destroy(working_dir: str) -> dict:
    return _run(["destroy", "-input=false", "-no-color", "-auto-approve"], working_dir, timeout=_APPLY_TIMEOUT_S)


def terraform_show(working_dir: str) -> dict:
    return _run(["show", "-no-color", "tfplan"], working_dir, timeout=60)


def terraform_output(working_dir: str) -> dict:
    return _run(["output", "-no-color", "-json"], working_dir, timeout=30)
