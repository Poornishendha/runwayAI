"""Builds the LangGraph checkpointer specified in config.yaml.

Checkpointer selection lives in config.yaml -> `checkpointer.provider`
(memory | sqlite | dynamodb) instead of being inferred purely from which
env vars happen to be set — that made it impossible to deliberately run
SQLite locally while DYNAMO_CHECKPOINT_TABLE still sits in .env for later
use. Switching backends is now a one-line change in config.yaml.
"""
import os
import sqlite3

from langgraph.checkpoint.memory import MemorySaver

from app.config import config
from app.observability.logger import get_logger

logger = get_logger(__name__)


def get_checkpointer():
    """Return the checkpointer instance for config.yaml's `checkpointer.provider`.

    provider: "memory"    -> MemorySaver() — lost on every restart, useful for quick tests
    provider: "sqlite"    -> SqliteSaver backed by a local .db file (default)
    provider: "dynamodb"  -> DynamoDBSaver — production backend; needs the
                             table env var set (see checkpointer.dynamodb.table_env_var)

    Falls back to MemorySaver (with a logged warning) if the configured
    provider can't actually be built, so a config/env mistake degrades
    gracefully instead of crashing the whole app at startup.
    """
    cfg = config.get("checkpointer", {})
    provider = cfg.get("provider", "memory")
    logger.info(f"Building checkpointer, provider={provider}")

    if provider == "memory":
        return MemorySaver()

    if provider == "sqlite":
        from langgraph.checkpoint.sqlite import SqliteSaver
        db_path = cfg.get("sqlite", {}).get("path", ".checkpoints.db")
        # check_same_thread=False: Streamlit can reuse the underlying script
        # thread across reruns within one session, so the sqlite3 connection
        # must tolerate being used from more than one thread.
        conn = sqlite3.connect(db_path, check_same_thread=False)
        logger.info(f"Using SQLite checkpointer at: {db_path}")
        return SqliteSaver(conn)

    if provider == "dynamodb":
        table_env_var = cfg.get("dynamodb", {}).get("table_env_var", "DYNAMO_CHECKPOINT_TABLE")
        table = os.getenv(table_env_var)
        if not table:
            logger.warning(
                f"checkpointer.provider is 'dynamodb' but {table_env_var} "
                f"isn't set in .env — falling back to MemorySaver"
            )
            return MemorySaver()
        try:
            # NOTE: package name is still unverified — see docs/tasks.md
            # P1-1 — and it's not in pyproject.toml. This branch falls back
            # gracefully rather than crashing if it isn't installed.
            from langgraph.checkpoint.dynamodb import DynamoDBSaver
            return DynamoDBSaver.from_conn_info(table_name=table)
        except ImportError:
            logger.warning("langgraph-checkpoint-dynamodb isn't installed — falling back to MemorySaver")
            return MemorySaver()

    logger.warning(f"Unknown checkpointer.provider '{provider}' in config.yaml — falling back to MemorySaver")
    return MemorySaver()


def get_thread_config(session_id: str) -> dict:
    """LangGraph config dict scoped to a session.

    Every graph.invoke()/graph.get_state() call needs this — it's how
    LangGraph knows which conversation's checkpoint history to read/write.
    """
    return {"configurable": {"thread_id": session_id}}
