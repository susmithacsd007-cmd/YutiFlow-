# YuktiFlow PostgreSQL backend

The development backend uses FastAPI and PostgreSQL 16. See [frontend startup](../frontend/POSTGRES_WORKFLOW.md) and [supported backend scope](BACKEND_COMPLETION.md).

## Start from the repository root

~~~powershell
python -m pip install -r backend_pg/requirements.txt
$env:DATABASE_URL = Read-Host 'PostgreSQL URL for the restricted runtime login' -MaskInput
python -m uvicorn backend_pg.main:app --host 127.0.0.1 --port 8001
~~~

Use a development database that has been upgraded to the current Alembic revision by the migration operator. The API login must inherit the existing yukti_runtime role. See the [environment example](.env.example) and [implementation checklist](IMPLEMENTATION_CHECKLIST.md).

- GET /health checks application liveness.
- GET /ready checks PostgreSQL 16 connectivity using the runtime login.
- /docs displays the available API endpoints.

## Source

- [API routers](api), [validation schemas](schemas), [database sessions](db), [security and HTTP handling](core)
- [Business services](services), [deterministic engines](engines), [migrations](migrations/versions)
- [Historical bootstrap notes](STEP1.md) and [database planning context](../database-reference/YUKTIFLOW_BACKEND_CONTEXT.md)

Manufacturing profiles can be quoted through the catalogue API. The live frontend uses `/planned-orders`; confirmation supports single-item, single-stage piece work. Production, inspection, collective payout approval and external payment recording are connected. The [Lyzr integration](LYZR_INTEGRATION.md) connects these records to Yukti AI explanations and supports recovery review for confirmed piece-work withdrawals.
