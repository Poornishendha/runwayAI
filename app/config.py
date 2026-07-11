"""Loads app-wide settings from config.yaml at the project root.

Mirrors the educosys_claude reference pattern: a single module-level `config`
dict, loaded once and imported everywhere else (app/llm/factory.py,
app/context/*, etc.) instead of re-parsing YAML or scattering os.getenv()
calls across the codebase.

Usage:
    from app.config import config
    config["llm"]["model"]         # "gpt-4o"
    config["qdrant"]["collection_name"]
"""
import yaml
from pathlib import Path


def load_config() -> dict:
    """Load settings from config.yaml at the project root."""
    config_path = Path(__file__).parent.parent / "config.yaml"
    return yaml.safe_load(config_path.read_text())


config = load_config()
