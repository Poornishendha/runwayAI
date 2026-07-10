"""
Run once to create all DynamoDB tables.
Idempotent — skips tables that already exist.

Usage:
    python scripts/setup_dynamo_tables.py
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv()

import boto3
import os
from botocore.exceptions import ClientError
from app.db.dynamo import TABLES

client = boto3.client("dynamodb", region_name=os.getenv("AWS_DEFAULT_REGION", "us-east-1"))

for table_name, schema in TABLES.items():
    try:
        client.create_table(
            TableName=table_name,
            KeySchema=schema["KeySchema"],
            AttributeDefinitions=schema["AttributeDefinitions"],
            BillingMode="PAY_PER_REQUEST",
        )
        print(f"Created: {table_name}")
    except ClientError as e:
        if e.response["Error"]["Code"] == "ResourceInUseException":
            print(f"Exists:  {table_name}")
        else:
            raise

print("Done.")
