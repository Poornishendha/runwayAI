"""Parses mcp_servers.json (project root) and resolves ${VAR} placeholders
against environment variables.

Used by:
  - app/mcp/terraform.py / app/mcp/aws.py  — Person 3's domain-specific
    subprocess wrappers for provisioning + monitoring
  - any general-purpose MCP client wired up from config.yaml's `mcp:` block
    (github / filesystem / gmailserver / playwright selected_tools)
"""
import os
import re
import json
from pathlib import Path

from app.observability.logger import get_logger

logger = get_logger(__name__)

_CONFIG_PATH = Path(__file__).parent.parent.parent / "mcp_servers.json"


def load_mcp_config() -> dict:
    """Return the mcp_servers dict from mcp_servers.json with ${VAR} placeholders resolved."""
    if not _CONFIG_PATH.exists():
        logger.error(f"MCP config file not found: {_CONFIG_PATH}")
        return {}

    raw = json.loads(_CONFIG_PATH.read_text())
    return _resolve(raw.get("mcp_servers", {}))


def _resolve(value):
    """Recursively substitute ${VAR} placeholders in strings/dicts/lists with env vars."""
    if isinstance(value, str):
        return re.sub(r"\$\{(\w+)\}", lambda m: os.getenv(m.group(1), ""), value)
    if isinstance(value, dict):
        return {k: _resolve(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve(v) for v in value]
    return value
