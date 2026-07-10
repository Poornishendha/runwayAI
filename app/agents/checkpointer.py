import os
import boto3
from langgraph.checkpoint.memory import MemorySaver


def get_checkpointer():
    """
    Return DynamoDB checkpointer in production (when DYNAMO_CHECKPOINT_TABLE is set),
    otherwise fall back to in-process MemorySaver for local dev.
    """
    table = os.getenv("DYNAMO_CHECKPOINT_TABLE")
    if not table:
        return MemorySaver()

    try:
        from langgraph.checkpoint.dynamodb import DynamoDBSaver
        return DynamoDBSaver.from_conn_info(table_name=table)
    except ImportError:
        # langgraph-checkpoint-dynamodb not installed — use SQLite locally
        try:
            from langgraph.checkpoint.sqlite import SqliteSaver
            return SqliteSaver.from_conn_string(".checkpoints.db")
        except ImportError:
            return MemorySaver()


def get_thread_config(session_id: str) -> dict:
    """LangGraph config dict scoped to a session."""
    return {"configurable": {"thread_id": session_id}}
