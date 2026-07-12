"""DEPRECATED — superseded by app/mcp/config.py.

This root-level file predates the modular restructure (and imported from a
nonexistent `my_claude` package — a leftover from a different project
template). Use `from app.mcp.config import load_mcp_config` instead.
Safe to delete once you've confirmed nothing external depends on it.
"""
from app.mcp.config import load_mcp_config  # noqa: F401 — re-exported for backward compatibility
