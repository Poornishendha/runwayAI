import os
import sqlite3
import boto3
from langgraph.checkpoint.memory import MemorySaver


def get_checkpointer():
    """
    Return DynamoDB checkpointer in production (when DYNAMO_CHECKPOINT_TABLE is set),
    otherwise fall back to local SQLite / in-memory for local dev.
    """
    table = os.getenv("DYNAMO_CHECKPOINT_TABLE")
    if not table:
        return MemorySaver()

    try:
        from langgraph.checkpoint.dynamodb import DynamoDBSaver
        return DynamoDBSaver.from_conn_info(table_name=table)
    except ImportError:
        # langgraph-checkpoint-dynamodb isn't installed — package name is
        # still unverified (see docs/tasks.md P1-1) and not in pyproject.toml.
        # Fall back to local SQLite instead.
        try:
            from langgraph.checkpoint.sqlite import SqliteSaver
            # NOTE: SqliteSaver.from_conn_string() is a @contextmanager —
            # calling it directly (without a `with` block) returns a
            # _GeneratorContextManager, not a saver instance, which breaks
            # create_react_agent(). We need a saver that stays alive for the
            # whole Streamlit session, so we open the sqlite3 connection
            # ourselves and pass it straight to the SqliteSaver constructor.
            conn = sqlite3.connect(".checkpoints.db", check_same_thread=False)
            return SqliteSaver(conn)
        except ImportError:
            return MemorySaver()


def get_thread_config(session_id: str) -> dict:
    """LangGraph config dict scoped to a session."""
    return {"configurable": {"thread_id": session_id}}
