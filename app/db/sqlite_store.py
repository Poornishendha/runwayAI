"""Local SQLite stand-in for Person 2's RAG-derived AppDesign / InfraConfig output.

Person 3 (sandbox + infra + deployment) depends on Person 2 (requirements + design)
per docs/tasks.md. Until Person 2 ships `design_application` / `derive_infra_options`,
this store lets Person 3 develop and demo end-to-end using a seeded, realistic
bundle instead of blocking. Swap-out point: once Person 2's skills are live, the
orchestrator should populate AgentState.app_design / infra_options directly and
this module becomes unnecessary — no other module should depend on it long-term.

Not used for anything AWS-facing or secret; safe to keep as a flat file (.local/dummy_store.db).
"""
import json
import os
import sqlite3
from pathlib import Path

from app.db.schemas import AppRequirements, AppDesign, InfraConfig

_DB_PATH = Path(os.getenv("DUMMY_STORE_PATH", ".local/dummy_store.db"))

_SCHEMA = """
CREATE TABLE IF NOT EXISTS dummy_bundles (
    session_id          TEXT PRIMARY KEY,
    app_requirements_json TEXT NOT NULL,
    app_design_json        TEXT NOT NULL,
    infra_options_json     TEXT NOT NULL,
    created_at              TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


def _connect() -> sqlite3.Connection:
    _DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(_DB_PATH)
    conn.execute(_SCHEMA)
    return conn


def save_dummy_bundle(
    session_id: str,
    app_requirements: AppRequirements,
    app_design: AppDesign,
    infra_options: list[InfraConfig],
) -> None:
    with _connect() as conn:
        conn.execute(
            """INSERT INTO dummy_bundles (session_id, app_requirements_json, app_design_json, infra_options_json)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(session_id) DO UPDATE SET
                 app_requirements_json = excluded.app_requirements_json,
                 app_design_json       = excluded.app_design_json,
                 infra_options_json    = excluded.infra_options_json""",
            (
                session_id,
                app_requirements.model_dump_json(),
                app_design.model_dump_json(),
                json.dumps([cfg.model_dump() for cfg in infra_options]),
            ),
        )


def get_dummy_bundle(session_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT app_requirements_json, app_design_json, infra_options_json FROM dummy_bundles WHERE session_id = ?",
            (session_id,),
        ).fetchone()
    if row is None:
        return None
    req_json, design_json, infra_json = row
    return {
        "app_requirements": AppRequirements.model_validate_json(req_json),
        "app_design": AppDesign.model_validate_json(design_json),
        "infra_options": [InfraConfig.model_validate(cfg) for cfg in json.loads(infra_json)],
    }


def list_session_ids() -> list[str]:
    with _connect() as conn:
        return [r[0] for r in conn.execute("SELECT session_id FROM dummy_bundles ORDER BY created_at DESC")]
