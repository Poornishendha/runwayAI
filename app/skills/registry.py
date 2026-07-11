"""Assembles the full list of agent-callable tools from every skills/*.py module.

Each skill file (requirements.py, design.py, sandbox.py, provisioning.py,
deployment.py, monitoring.py, optimization.py) must expose its @tool-decorated
functions in a module-level `SKILLS: list` variable, e.g.:

    # app/skills/requirements.py
    from langchain.tools import tool

    @tool
    def extract_app_requirements(...): ...

    SKILLS = [ingest_requirements_doc, extract_app_requirements]

This registry imports each module and concatenates those lists, replacing the
old pattern where every file mutated a shared `ALL_SKILLS = []` global at
import time (fragile — depended on import order).

A skill module that hasn't been implemented yet is skipped with a warning
instead of crashing the whole app, so the Streamlit shell keeps booting while
Persons 2-4 are still building their skills (matches README's incremental
"🚧 Stubs" status).
"""
from importlib import import_module

from app.observability.logger import get_logger

logger = get_logger(__name__)

# Skill modules in phase order — each must expose a module-level `SKILLS: list`
_SKILL_MODULES = [
    "app.skills.requirements",   # Person 2 — Phase 1
    "app.skills.design",         # Person 2 — Phase 2
    "app.skills.sandbox",        # Person 3 — Phase 3
    "app.skills.provisioning",   # Person 3 — Phase 4
    "app.skills.deployment",     # Person 3 — Phase 5
    "app.skills.monitoring",     # Person 4 — Phase 6
    "app.skills.optimization",   # Person 4 — Phase 6
]


def get_all_skills() -> list:
    """Import every skill module and return the combined list of @tool functions."""
    tools: list = []
    for module_path in _SKILL_MODULES:
        try:
            module = import_module(module_path)
        except ModuleNotFoundError:
            logger.warning(f"Skill module not found, skipping: {module_path}")
            continue
        except Exception as e:
            logger.error(f"Failed to import {module_path}: {e}")
            continue

        module_skills = getattr(module, "SKILLS", None)
        if not module_skills:
            logger.warning(f"{module_path} has no `SKILLS` list yet — skipping")
            continue

        tools.extend(module_skills)
        logger.info(f"Loaded {len(module_skills)} skill(s) from {module_path}")

    return tools
