"""
Destroy the AWS resources Terraform created for one session (or all sessions),
by running `terraform destroy` against each session's workspace under
.terraform_workspaces/. Does NOT touch the shared backend (TF_STATE_BUCKET,
TF_LOCK_TABLE, TF_ARTIFACTS_BUCKET) — those persist across sessions/demos.

Usage:
    python scripts/destroy_infra.py <session_id> [stack_name]   # one session
    python scripts/destroy_infra.py --all                       # every workspace found locally

Requires the `terraform` CLI on PATH (or TERRAFORM_LOCAL_PATH set in .env).
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv()

import os
import subprocess
import boto3
from botocore.exceptions import ClientError

_WORKSPACE_ROOT = Path(os.getenv("TF_WORKSPACE_ROOT", ".terraform_workspaces"))
_TERRAFORM_BIN = os.getenv("TERRAFORM_LOCAL_PATH") or "terraform"


def empty_bucket_versions(bucket_name: str, region: str) -> None:
    """S3 buckets with versioning enabled block `terraform destroy` unless every
    object version + delete marker is removed first."""
    s3 = boto3.client("s3", region_name=region)
    try:
        s3.head_bucket(Bucket=bucket_name)
    except ClientError:
        return  # bucket doesn't exist / already gone
    paginator = s3.get_paginator("list_object_versions")
    to_delete = []
    for page in paginator.paginate(Bucket=bucket_name):
        for v in page.get("Versions", []) + page.get("DeleteMarkers", []):
            to_delete.append({"Key": v["Key"], "VersionId": v["VersionId"]})
    for i in range(0, len(to_delete), 1000):  # delete_objects caps at 1000/request
        batch = to_delete[i:i + 1000]
        if batch:
            s3.delete_objects(Bucket=bucket_name, Delete={"Objects": batch})
            print(f"  emptied {len(batch)} object version(s) from {bucket_name}")


def destroy_workspace(workspace_dir: Path) -> bool:
    session_stack = workspace_dir.name  # "<session_id>-<stack_name>"
    print(f"\n=== Destroying: {session_stack} ===")

    region = os.getenv("AWS_DEFAULT_REGION", "us-east-1")
    artifacts_bucket = f"{session_stack}-artifacts"
    empty_bucket_versions(artifacts_bucket, region)

    init = subprocess.run(
        [_TERRAFORM_BIN, "init", "-input=false", "-no-color"],
        cwd=str(workspace_dir), capture_output=True, text=True,
    )
    if init.returncode != 0:
        print(f"  init failed:\n{init.stderr or init.stdout}")
        return False

    destroy = subprocess.run(
        [_TERRAFORM_BIN, "destroy", "-input=false", "-no-color", "-auto-approve"],
        cwd=str(workspace_dir), capture_output=True, text=True,
    )
    print(destroy.stdout[-3000:])
    if destroy.returncode != 0:
        print(f"  destroy failed:\n{destroy.stderr[-3000:]}")
        return False

    print(f"  done: {session_stack}")
    return True


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    if sys.argv[1] == "--all":
        if not _WORKSPACE_ROOT.exists():
            print(f"No workspace root found at {_WORKSPACE_ROOT}")
            sys.exit(0)
        dirs = [d for d in _WORKSPACE_ROOT.iterdir() if d.is_dir()]
        if not dirs:
            print("No local workspaces found.")
        for d in dirs:
            destroy_workspace(d)
    else:
        session_id = sys.argv[1]
        stack_name = sys.argv[2] if len(sys.argv) >= 3 else "app"
        workspace_dir = _WORKSPACE_ROOT / f"{session_id}-{stack_name}"
        if not workspace_dir.exists():
            print(f"No local workspace found at {workspace_dir} — cannot run terraform destroy "
                  f"without the generated .tf files. Was this session ever provisioned?")
            sys.exit(1)
        destroy_workspace(workspace_dir)
