"""AWS API helpers used by Person 3's deployment + health-check skills.

docs/tasks.md specifies wrapping `awslabs/aws-mcp-server` over JSON-RPC. For this
POC we call boto3 directly instead — same reasoning as app/mcp/terraform.py: fewer
moving parts to install on a local demo box. Function names match what the MCP
wrapper would expose so this is a drop-in swap later.

Credentials: uses whatever boto3's default chain resolves — session env vars
(AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY / AWS_SESSION_TOKEN) for the user's
target account per P1-5. Never pass keys as arguments; never log them.
"""
import os
import time
from datetime import datetime, timedelta, timezone

import boto3

_REGION = os.getenv("AWS_DEFAULT_REGION", "us-east-1")


def _client(service: str):
    return boto3.client(service, region_name=_REGION)


def lambda_update_function_code(function_name: str, s3_bucket: str, s3_key: str) -> dict:
    return _client("lambda").update_function_code(
        FunctionName=function_name, S3Bucket=s3_bucket, S3Key=s3_key,
    )


def lambda_wait_active(function_name: str, timeout_s: int = 120, interval_s: int = 3) -> dict:
    """Poll GetFunction until State/LastUpdateStatus settle, instead of a blind sleep."""
    client = _client("lambda")
    deadline = time.time() + timeout_s
    last = {}
    while time.time() < deadline:
        last = client.get_function(FunctionName=function_name)
        cfg = last["Configuration"]
        if cfg.get("State") == "Active" and cfg.get("LastUpdateStatus") == "Successful":
            return {"ok": True, "configuration": cfg}
        if cfg.get("State") == "Failed" or cfg.get("LastUpdateStatus") == "Failed":
            return {"ok": False, "configuration": cfg, "error": cfg.get("StateReasonCode")}
        time.sleep(interval_s)
    return {"ok": False, "configuration": last.get("Configuration", {}), "error": "timeout"}


def lambda_get_function_url(function_name: str) -> str | None:
    try:
        resp = _client("lambda").get_function_url_config(FunctionName=function_name)
        return resp.get("FunctionUrl")
    except _client("lambda").exceptions.ResourceNotFoundException:
        return None


def s3_upload_file(local_path: str, bucket: str, key: str) -> None:
    _client("s3").upload_file(local_path, bucket, key)


def ssm_deploy_zip(instance_id: str, bucket: str, key: str, timeout_s: int = 120) -> dict:
    """Pull the app zip from S3, unpack it into /opt/app, install deps, and
    (re)start the systemd service — the EC2 equivalent of lambda_update_function_code.
    Runs over SSM Run Command so no SSH key pair is needed."""
    ssm = _client("ssm")
    commands = [
        f"aws s3 cp s3://{bucket}/{key} /opt/app/app.zip",
        "unzip -o /opt/app/app.zip -d /opt/app",
        "pip3.11 install -r /opt/app/requirements.txt --target /opt/app || true",
        "systemctl restart runwayai-app",
    ]
    send = ssm.send_command(
        InstanceIds=[instance_id],
        DocumentName="AWS-RunShellScript",
        Parameters={"commands": commands},
    )
    command_id = send["Command"]["CommandId"]

    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            invocation = ssm.get_command_invocation(CommandId=command_id, InstanceId=instance_id)
        except ssm.exceptions.InvocationDoesNotExist:
            time.sleep(2)
            continue
        status = invocation["Status"]
        if status in ("Success", "Cancelled", "TimedOut", "Failed"):
            return {
                "ok": status == "Success",
                "status": status,
                "error": invocation.get("StandardErrorContent") if status != "Success" else None,
            }
        time.sleep(2)
    return {"ok": False, "status": "Timeout", "error": "SSM command did not complete in time"}


def ec2_get_public_ip(instance_id: str) -> str | None:
    resp = _client("ec2").describe_instances(InstanceIds=[instance_id])
    reservations = resp.get("Reservations", [])
    if not reservations or not reservations[0].get("Instances"):
        return None
    return reservations[0]["Instances"][0].get("PublicIpAddress")


def cloudwatch_get_metrics(namespace: str, metric_name: str, dimensions: list[dict], period: int = 60) -> dict:
    """Thin wrapper Person 4 can reuse for their poller; kept here since it lives on the
    same boto3 client pattern as the rest of this module."""
    end = datetime.now(timezone.utc)
    start = end - timedelta(hours=1)
    return _client("cloudwatch").get_metric_statistics(
        Namespace=namespace,
        MetricName=metric_name,
        Dimensions=dimensions,
        StartTime=start,
        EndTime=end,
        Period=period,
        Statistics=["Average", "Maximum"],
    )
