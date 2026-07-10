import os
import boto3
from botocore.exceptions import ClientError

_client = None


def get_client():
    global _client
    if _client is None:
        _client = boto3.client("dynamodb", region_name=os.getenv("AWS_DEFAULT_REGION", "us-east-1"))
    return _client


TABLES = {
    os.getenv("DYNAMO_CHECKPOINT_TABLE", "langgraph-checkpoints"): {
        "KeySchema": [
            {"AttributeName": "thread_id", "KeyType": "HASH"},
            {"AttributeName": "checkpoint_id", "KeyType": "RANGE"},
        ],
        "AttributeDefinitions": [
            {"AttributeName": "thread_id", "AttributeType": "S"},
            {"AttributeName": "checkpoint_id", "AttributeType": "S"},
        ],
    },
    os.getenv("DYNAMO_TOKEN_EVENTS_TABLE", "llm_token_events"): {
        "KeySchema": [
            {"AttributeName": "session_id", "KeyType": "HASH"},
            {"AttributeName": "timestamp", "KeyType": "RANGE"},
        ],
        "AttributeDefinitions": [
            {"AttributeName": "session_id", "AttributeType": "S"},
            {"AttributeName": "timestamp", "AttributeType": "S"},
        ],
    },
    os.getenv("DYNAMO_AI_COST_TABLE", "ai_cost_events"): {
        "KeySchema": [
            {"AttributeName": "session_id", "KeyType": "HASH"},
            {"AttributeName": "timestamp", "KeyType": "RANGE"},
        ],
        "AttributeDefinitions": [
            {"AttributeName": "session_id", "AttributeType": "S"},
            {"AttributeName": "timestamp", "AttributeType": "S"},
        ],
    },
    os.getenv("DYNAMO_EVAL_TABLE", "eval_events"): {
        "KeySchema": [
            {"AttributeName": "session_id", "KeyType": "HASH"},
            {"AttributeName": "timestamp", "KeyType": "RANGE"},
        ],
        "AttributeDefinitions": [
            {"AttributeName": "session_id", "AttributeType": "S"},
            {"AttributeName": "timestamp", "AttributeType": "S"},
        ],
    },
    os.getenv("DYNAMO_API_TOKEN_TABLE", "api_token_events"): {
        "KeySchema": [
            {"AttributeName": "session_id", "KeyType": "HASH"},
            {"AttributeName": "timestamp", "KeyType": "RANGE"},
        ],
        "AttributeDefinitions": [
            {"AttributeName": "session_id", "AttributeType": "S"},
            {"AttributeName": "timestamp", "AttributeType": "S"},
        ],
    },
}


def put_item(table_env_var: str, item: dict):
    table_name = os.getenv(table_env_var, table_env_var)
    get_client().put_item(TableName=table_name, Item=_to_dynamo(item))


def _to_dynamo(obj: dict) -> dict:
    """Convert plain Python dict to DynamoDB attribute map."""
    result = {}
    for k, v in obj.items():
        if isinstance(v, str):
            result[k] = {"S": v}
        elif isinstance(v, (int, float)):
            result[k] = {"N": str(v)}
        elif isinstance(v, bool):
            result[k] = {"BOOL": v}
        elif v is None:
            result[k] = {"NULL": True}
        else:
            result[k] = {"S": str(v)}
    return result
