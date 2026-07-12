"""
List all AWS resources for a provisioned session so you can confirm they were
actually created (Lambda or EC2 compute, DynamoDB table, S3 artifacts bucket,
Secrets Manager entry, SNS topic, Function URL / app URL).

Usage:
    python scripts/check_infra.py <session_id> [stack_name]

If session_id is omitted, lists every session found in the Terraform state
bucket (TF_STATE_BUCKET) instead.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv()

import os
import boto3
from botocore.exceptions import ClientError

region = os.getenv("AWS_DEFAULT_REGION", "us-east-1")
state_bucket = os.getenv("TF_STATE_BUCKET", "")


def list_sessions() -> list[str]:
    if not state_bucket:
        print("TF_STATE_BUCKET is not set in .env — cannot discover sessions.")
        return []
    s3 = boto3.client("s3", region_name=region)
    paginator = s3.get_paginator("list_objects_v2")
    sessions = set()
    for page in paginator.paginate(Bucket=state_bucket):
        for obj in page.get("Contents", []):
            # keys look like "<session_id>/<stack_name>/terraform.tfstate"
            parts = obj["Key"].split("/")
            if len(parts) >= 1:
                sessions.add(parts[0])
    return sorted(sessions)


def check_session(session_id: str, stack_name: str = "app") -> None:
    prefix = f"{session_id}-{stack_name}"
    lambda_name = prefix
    table_name = f"{prefix}-data"
    bucket_name = f"{prefix}-artifacts"
    secret_name = f"{prefix}-secrets"
    topic_name = f"{prefix}-alerts"
    role_name = f"{prefix}-lambda-role"
    ec2_role_name = f"{prefix}-ec2-role"

    print(f"\n=== Session: {session_id} (stack: {stack_name}) ===")

    lam = boto3.client("lambda", region_name=region)
    found_lambda = False
    try:
        fn = lam.get_function(FunctionName=lambda_name)
        found_lambda = True
        cfg = fn["Configuration"]
        print(f"[OK] Lambda function       : {lambda_name}  (State={cfg['State']}, CodeSize={cfg['CodeSize']}B)")
        try:
            url_cfg = lam.get_function_url_config(FunctionName=lambda_name)
            print(f"     Function URL           : {url_cfg['FunctionUrl']}")
        except ClientError:
            print("     Function URL            : NOT FOUND")
    except ClientError:
        pass

    ec2 = boto3.client("ec2", region_name=region)
    found_ec2 = False
    try:
        resp = ec2.describe_instances(
            Filters=[
                {"Name": "tag:Name", "Values": [prefix]},
                {"Name": "instance-state-name", "Values": ["pending", "running", "stopping", "stopped"]},
            ]
        )
        instances = [i for r in resp.get("Reservations", []) for i in r.get("Instances", [])]
        if instances:
            found_ec2 = True
            for inst in instances:
                iid = inst["InstanceId"]
                state = inst["State"]["Name"]
                public_ip = inst.get("PublicIpAddress")
                print(f"[OK] EC2 instance          : {iid}  (State={state}, PublicIP={public_ip})")
                if public_ip:
                    print(f"     App URL                : http://{public_ip}:8000")
    except ClientError as e:
        print(f"[??] EC2 instance          : lookup failed ({e})")

    if not found_lambda and not found_ec2:
        print(f"[--] Compute (Lambda/EC2)  : {prefix}  NOT FOUND")

    ddb = boto3.client("dynamodb", region_name=region)
    try:
        t = ddb.describe_table(TableName=table_name)
        print(f"[OK] DynamoDB table        : {table_name}  (Status={t['Table']['TableStatus']})")
    except ClientError:
        print(f"[--] DynamoDB table        : {table_name}  NOT FOUND")

    s3 = boto3.client("s3", region_name=region)
    try:
        s3.head_bucket(Bucket=bucket_name)
        print(f"[OK] S3 artifacts bucket   : {bucket_name}")
    except ClientError:
        print(f"[--] S3 artifacts bucket   : {bucket_name}  NOT FOUND")

    sm = boto3.client("secretsmanager", region_name=region)
    try:
        sm.describe_secret(SecretId=secret_name)
        print(f"[OK] Secrets Manager entry : {secret_name}")
    except ClientError:
        print(f"[--] Secrets Manager entry : {secret_name}  NOT FOUND")

    sns = boto3.client("sns", region_name=region)
    try:
        acct = boto3.client("sts", region_name=region).get_caller_identity()["Account"]
        topic_arn = f"arn:aws:sns:{region}:{acct}:{topic_name}"
        sns.get_topic_attributes(TopicArn=topic_arn)
        print(f"[OK] SNS topic             : {topic_name}")
    except ClientError:
        print(f"[--] SNS topic             : {topic_name}  NOT FOUND")

    iam = boto3.client("iam", region_name=region)
    found_role = False
    for candidate in (role_name, ec2_role_name):
        try:
            iam.get_role(RoleName=candidate)
            print(f"[OK] IAM role              : {candidate}")
            found_role = True
        except ClientError:
            pass
    if not found_role:
        print(f"[--] IAM role              : {role_name} / {ec2_role_name}  NOT FOUND")


if __name__ == "__main__":
    if len(sys.argv) >= 2:
        session_id = sys.argv[1]
        stack_name = sys.argv[2] if len(sys.argv) >= 3 else "app"
        check_session(session_id, stack_name)
    else:
        sessions = list_sessions()
        if not sessions:
            print("No sessions found in terraform state bucket.")
        for sid in sessions:
            check_session(sid)
