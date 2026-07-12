"""App code + docker-compose sandbox generation (docs/tasks.md P3-3, P3-4).

Deviation from the doc: generation is template-based (deterministic) rather than
a raw ChatOpenAI(gpt-4o) free-form scaffold. A demo needs the generated app to
reliably boot and pass its health check every run; an LLM pass can be layered on
top later (e.g. to flesh out business logic per endpoint) without changing the
shape of what's returned (dict[path -> content]).
"""
import textwrap

from langchain_core.tools import tool

from app.db.schemas import AppDesign
from app.db.schemas import SandboxArtifacts
from app.db.sqlite_store import get_dummy_bundle


def generate_app_code(app_design: AppDesign) -> dict[str, str]:
    """Generate a runnable FastAPI-on-Lambda scaffold (via Mangum) matching app_design.api_spec.
    Returns dict[path -> file_content]. No hardcoded secrets; DynamoDB table name and the
    Secrets Manager ARN come from env vars set by Terraform (app/skills/provisioning.py)."""
    endpoints = app_design.api_spec

    route_blocks = []
    for ep in endpoints:
        if ep.path == "/health":
            continue
        fn_name = ep.path.strip("/").replace("/", "_").replace("{", "").replace("}", "") or "root"
        method = ep.method.lower()
        if method == "get":
            route_blocks.append(textwrap.dedent(f'''
                @app.get("{ep.path}")
                def {fn_name}_get():
                    """{ep.description}"""
                    items = table.scan().get("Items", [])
                    return {{"items": items}}
            '''))
        elif method == "post":
            route_blocks.append(textwrap.dedent(f'''
                @app.post("{ep.path}")
                def {fn_name}_post(payload: dict):
                    """{ep.description}"""
                    item = {{"id": str(uuid.uuid4()), **payload}}
                    table.put_item(Item=item)
                    return item
            '''))
        else:
            route_blocks.append(textwrap.dedent(f'''
                @app.{method}("{ep.path}")
                def {fn_name}_{method}():
                    """{ep.description}"""
                    raise HTTPException(status_code=501, detail="not implemented in sandbox scaffold")
            '''))

    main_py = textwrap.dedent('''\
        import uuid
        import boto3
        from fastapi import FastAPI, HTTPException
        from mangum import Mangum

        from config import DYNAMODB_TABLE, AWS_REGION

        app = FastAPI(title="RunwayAI generated app")

        _dynamodb = boto3.resource("dynamodb", region_name=AWS_REGION)
        table = _dynamodb.Table(DYNAMODB_TABLE)


        @app.get("/health")
        def health():
            return {"status": "ok"}

    ''') + "\n".join(route_blocks) + textwrap.dedent('''

        # AWS Lambda entrypoint. Terraform (app/skills/provisioning.py) sets handler = "main.handler".
        handler = Mangum(app)
    ''')

    config_py = textwrap.dedent('''\
        import os

        # Populated by Terraform via Lambda environment variables (app/skills/provisioning.py).
        # Never hardcode values here — this file only reads from the environment.
        DYNAMODB_TABLE = os.environ.get("DYNAMODB_TABLE", "local-dev-table")
        APP_SECRET_ARN = os.environ.get("APP_SECRET_ARN", "")
        AWS_REGION = os.environ.get("AWS_REGION", os.environ.get("AWS_DEFAULT_REGION", "us-east-1"))
    ''')

    models_py = "\n".join(
        f"# {name}: {schema}" for name, schema in app_design.data_models.items()
    ) or "# no data models specified"

    requirements_txt = "fastapi>=0.110\nmangum>=0.17\nboto3>=1.35\nuvicorn[standard]>=0.30\n"

    dockerfile = textwrap.dedent('''\
        FROM public.ecr.aws/lambda/python:3.12
        COPY requirements.txt ${LAMBDA_TASK_ROOT}
        RUN pip install -r requirements.txt
        COPY main.py config.py models.py ${LAMBDA_TASK_ROOT}
        CMD ["main.handler"]
    ''')

    return {
        "main.py": main_py,
        "config.py": config_py,
        "models.py": models_py,
        "requirements.txt": requirements_txt,
        "Dockerfile": dockerfile,
    }


def generate_docker_compose(app_design: AppDesign, app_code: dict[str, str]) -> SandboxArtifacts:
    """Generate a docker-compose.yml for *local* sandbox testing only (LocalStack mocks
    S3/DynamoDB/Secrets Manager so the app is fully testable without touching real AWS).
    This is separate from the Terraform-provisioned real infra."""
    needs_qdrant = bool(app_design.external_clients) and any(
        "qdrant" in c.lower() for c in app_design.external_clients
    )

    compose_services = textwrap.dedent('''\
        version: "3.8"

        services:
          localstack:
            image: localstack/localstack:3
            ports:
              - "4566:4566"
            environment:
              - SERVICES=s3,dynamodb,secretsmanager
              - DEFAULT_REGION=us-east-1
            volumes:
              - localstack_data:/var/lib/localstack

          app:
            build: .
            ports:
              - "8000:8000"
            env_file:
              - .env
            environment:
              - AWS_ENDPOINT_URL=http://localstack:4566
              - DYNAMODB_TABLE=local-dev-table
              - AWS_ACCESS_KEY_ID=test
              - AWS_SECRET_ACCESS_KEY=test
              - AWS_REGION=us-east-1
            depends_on:
              - localstack
            entrypoint: []  # override the Lambda base image's runtime-interface-client entrypoint for local dev
            command: ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
    ''')

    if needs_qdrant:
        compose_services += textwrap.dedent('''
          qdrant:
            image: qdrant/qdrant:latest
            ports:
              - "6333:6333"
        ''')

    compose_services += textwrap.dedent('''
        volumes:
          localstack_data:
    ''')

    env_example = "\n".join(f"{k.upper()}=" for k in ["OPENAI_API_KEY"]) + "\n"

    readme = textwrap.dedent(f'''\
        # Sandbox — {app_design.architecture_summary.splitlines()[0] if app_design.architecture_summary else "generated app"}

        Run locally (uses LocalStack, not real AWS — safe, free, no account needed):

        ```bash
        docker compose up --build
        ```

        Then try it:

        ```bash
        curl http://localhost:8000/health
        ```

        Once you're happy with the app, click **Ready to Deploy** to move on to
        Phase 4 (pick a real infra option) and Phase 5 (provision + deploy to AWS).
    ''')

    return SandboxArtifacts(
        docker_compose=compose_services,
        env_example=env_example,
        sandbox_readme=readme,
    )


# ── @tool wrappers registered into ALL_SKILLS ────────────────────────────────
# See app/skills/provisioning.py header comment: reads app_design from the
# local dummy store until Person 2's design_application is live.

@tool
def generate_app_code_tool(session_id: str) -> dict:
    """Generate the app code scaffold (FastAPI on Lambda) for a session's approved design."""
    bundle = get_dummy_bundle(session_id)
    if not bundle:
        raise ValueError(f"No design bundle for session_id={session_id!r}. Run scripts/seed_dummy_infra.py first.")
    return generate_app_code(bundle["app_design"])


@tool
def generate_docker_compose_tool(session_id: str) -> dict:
    """Generate docker-compose.yml + .env.example + README.sandbox.md for local testing."""
    bundle = get_dummy_bundle(session_id)
    if not bundle:
        raise ValueError(f"No design bundle for session_id={session_id!r}. Run scripts/seed_dummy_infra.py first.")
    app_code = generate_app_code(bundle["app_design"])
    artifacts = generate_docker_compose(bundle["app_design"], app_code)
    return artifacts.model_dump()


SANDBOX_SKILLS = [generate_app_code_tool, generate_docker_compose_tool]
