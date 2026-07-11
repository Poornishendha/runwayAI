"""DEPRECATED — superseded by app/config.py.

This root-level file predates the modular restructure and is no longer
imported anywhere in the codebase. Use `from app.config import config`
instead. Safe to delete once you've confirmed nothing external depends on it.
"""
from app.config import config  # noqa: F401 — re-exported for backward compatibility
