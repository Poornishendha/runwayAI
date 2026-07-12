"""Deterministic evals for Person 3's skills (sandbox, provisioning, deployment).

Unlike app/evals' intended gpt-4o judge (for subjective LLM outputs like
AppDesign or optimization recommendations), everything Person 3 generates is
template-based and mechanically checkable — so these evals are pass/fail
checks, not LLM-graded scores. No LLM call, no cost, safe to run every time.

Each eval_* function returns an EvalResult: an overall score in [0, 1] (the
fraction of checks that passed) plus the individual check results, so a
caller can log/display exactly what failed.
"""
import ast
import re
from pathlib import Path
from typing import Callable, NamedTuple

from app.mcp import terraform as tf


class CheckResult(NamedTuple):
    name: str
    passed: bool
    detail: str = ""


class EvalResult(NamedTuple):
    stage: str
    score: float
    passed: bool
    checks: list[CheckResult]

    def summary(self) -> str:
        lines = [f"[{self.stage}] score={self.score:.2f} passed={self.passed}"]
        for c in self.checks:
            mark = "PASS" if c.passed else "FAIL"
            lines.append(f"  {mark}  {c.name}" + (f" — {c.detail}" if c.detail else ""))
        return "\n".join(lines)


def _run_checks(stage: str, checks: list[CheckResult]) -> EvalResult:
    passed_count = sum(1 for c in checks if c.passed)
    score = passed_count / len(checks) if checks else 0.0
    return EvalResult(stage=stage, score=score, passed=all(c.passed for c in checks), checks=checks)


# ── Sandbox: generated app code ──────────────────────────────────────────

def eval_generated_app_code(app_code: dict[str, str]) -> EvalResult:
    """Checks the FastAPI scaffold from app/skills/sandbox.py:generate_app_code."""
    checks: list[CheckResult] = []

    required_files = {"main.py", "config.py", "requirements.txt", "Dockerfile"}
    missing = required_files - app_code.keys()
    checks.append(CheckResult(
        "required files present", not missing,
        f"missing: {sorted(missing)}" if missing else "",
    ))

    for path, content in app_code.items():
        if not path.endswith(".py"):
            continue
        try:
            ast.parse(content, filename=path)
            checks.append(CheckResult(f"{path} is valid Python", True))
        except SyntaxError as e:
            checks.append(CheckResult(f"{path} is valid Python", False, str(e)))

    main_py = app_code.get("main.py", "")
    checks.append(CheckResult(
        "/health route defined", '"/health"' in main_py or "'/health'" in main_py,
    ))
    checks.append(CheckResult(
        "Lambda handler exported (Mangum)", "handler = Mangum(app)" in main_py,
    ))

    requirements = app_code.get("requirements.txt", "")
    checks.append(CheckResult(
        "requirements.txt non-empty", bool(requirements.strip()),
    ))

    config_py = app_code.get("config.py", "")
    checks.append(CheckResult(
        "no hardcoded secrets in config.py",
        not re.search(r"(?i)(secret|password|api_key)\s*=\s*[\"'][^\"']+[\"']", config_py),
    ))

    return _run_checks("sandbox.generate_app_code", checks)


# ── Provisioning: generated HCL ──────────────────────────────────────────

def eval_generated_hcl(rendered_files: dict[str, str], workspace_dir: str | Path) -> EvalResult:
    """Checks HCL from app/skills/provisioning.py:generate_hcl. Runs `terraform
    validate` for the real syntax/reference check, plus a few static checks
    that don't require the terraform binary to be installed."""
    checks: list[CheckResult] = []

    required = {
        "backend.tf", "variables.tf", "iam.tf", "lambda.tf", "ec2.tf", "dynamodb.tf",
        "storage.tf", "secrets.tf", "monitoring.tf", "outputs.tf",
    }
    missing = required - rendered_files.keys()
    checks.append(CheckResult(
        "all 10 template files rendered", not missing,
        f"missing: {sorted(missing)}" if missing else "",
    ))

    for name, content in rendered_files.items():
        unresolved = re.findall(r"{{\s*[\w.]+\s*}}|{%\s*[\w\s]+%}", content)
        checks.append(CheckResult(
            f"{name} has no unresolved Jinja placeholders", not unresolved,
            f"found: {unresolved}" if unresolved else "",
        ))

    # Exactly one of lambda.tf/ec2.tf renders non-empty per stack — which template
    # files are jinja-gated on `compute_type` (see templates/lambda.tf.j2, ec2.tf.j2).
    lambda_tf = rendered_files.get("lambda.tf", "")
    ec2_tf = rendered_files.get("ec2.tf", "")
    if lambda_tf.strip():
        checks.append(CheckResult(
            "lambda.tf ignores out-of-band code updates",
            "ignore_changes" in lambda_tf and "filename" in lambda_tf,
        ))
    elif ec2_tf.strip():
        checks.append(CheckResult(
            "ec2.tf defines the app instance and security group",
            "aws_instance" in ec2_tf and "aws_security_group" in ec2_tf,
        ))
    else:
        checks.append(CheckResult(
            "compute template rendered (lambda.tf or ec2.tf)", False,
            "both lambda.tf and ec2.tf rendered empty",
        ))

    secrets_tf = rendered_files.get("secrets.tf", "")
    checks.append(CheckResult(
        "no plaintext secret values in secrets.tf",
        not re.search(r"secret_string\s*=\s*\"[^\"$][^\"]{2,}\"", secrets_tf),
    ))

    result = tf.terraform_validate(str(workspace_dir))
    if result["ok"]:
        checks.append(CheckResult("terraform validate", True))
    elif "terraform binary not found" in result["stderr"]:
        checks.append(CheckResult("terraform validate", True, "skipped — terraform CLI not installed"))
    else:
        checks.append(CheckResult("terraform validate", False, result["stderr"][:500]))

    return _run_checks("provisioning.generate_hcl", checks)


# ── Provisioning: terraform plan ─────────────────────────────────────────

def eval_terraform_plan(plan_result: dict) -> EvalResult:
    """Checks the dict returned by app/skills/provisioning.py:run_terraform('plan', ...)."""
    checks: list[CheckResult] = []
    checks.append(CheckResult("plan command succeeded", plan_result.get("ok", False), plan_result.get("stderr", "")[:500]))

    stdout = plan_result.get("stdout", "")
    checks.append(CheckResult(
        "plan produced a resource summary",
        bool(re.search(r"Plan:\s*\d+\s*to add", stdout)) or "No changes" in stdout,
    ))
    checks.append(CheckResult(
        "no resources destroyed unexpectedly",
        not re.search(r"Plan:\s*\d+\s*to add,\s*\d+\s*to change,\s*[1-9]\d*\s*to destroy", stdout),
    ))

    return _run_checks("provisioning.run_terraform.plan", checks)


# ── Deployment: deploy + health check ────────────────────────────────────

def eval_deployment(deploy_result: dict, health_result: dict | None = None) -> EvalResult:
    """Checks the dicts returned by app/skills/deployment.py:deploy_to_lambda /
    deploy_to_ec2 and app_health_check. Both deploy functions return the same
    shape except for their compute-specific identifier key (function_name vs
    instance_id), so this checks whichever one is present rather than assuming
    Lambda."""
    checks: list[CheckResult] = []

    checks.append(CheckResult("code update succeeded", deploy_result.get("ok", False), deploy_result.get("error", "") or ""))
    checks.append(CheckResult(
        "compute identifier present (function_name or instance_id)",
        bool(deploy_result.get("function_name") or deploy_result.get("instance_id")),
    ))
    checks.append(CheckResult("app_url present", bool(deploy_result.get("app_url"))))

    if health_result is not None:
        checks.append(CheckResult("health check passed", health_result.get("ok", False), health_result.get("error", "") or ""))

    return _run_checks("deployment.deploy_to_lambda_or_ec2", checks)


# ── Dispatcher, mirrors the run_eval() naming used for Person 2/4 skills ──

_EVAL_FNS: dict[str, Callable[..., EvalResult]] = {
    "generate_app_code": eval_generated_app_code,
    "generate_hcl": eval_generated_hcl,
    "terraform_plan": eval_terraform_plan,
    "deployment": eval_deployment,
}


def run_infra_eval(stage: str, *args, **kwargs) -> EvalResult:
    """stage in {'generate_app_code', 'generate_hcl', 'terraform_plan', 'deployment'}."""
    fn = _EVAL_FNS.get(stage)
    if fn is None:
        raise ValueError(f"unknown infra eval stage: {stage!r}. known: {sorted(_EVAL_FNS)}")
    return fn(*args, **kwargs)
