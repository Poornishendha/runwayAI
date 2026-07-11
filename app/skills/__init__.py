"""Agent-callable skills, one file per capability area.

Convention: every module in this package must expose a module-level
`SKILLS: list` containing its @tool-decorated functions. See registry.py
for how these are collected and bound to the orchestrator.

    requirements.py   Person 2 — ingest_requirements_doc, extract_app_requirements
    design.py         Person 2 — design_application, derive_infra_options
    sandbox.py        Person 3 — generate_app_code, generate_docker_compose
    provisioning.py   Person 3 — generate_hcl, run_terraform
    deployment.py     Person 3 — docker_build_push, deploy_to_*, app_health_check
    monitoring.py     Person 4 — detect_anomaly
    optimization.py   Person 4 — generate_optimization, apply_recommendation
"""
