# YuktiFlow PostgreSQL backend

The development backend uses FastAPI and PostgreSQL 16. Revision 024 includes the verified foundation, onboarding and Settings, workforce management, and manufacturing catalogue and pricing through B3.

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
- [Business services](services), [deterministic engines](engines), [migrations](migrations/versions), [tests](tests)
- [Historical bootstrap notes](STEP1.md) and [database planning context](../database-reference/YUKTIFLOW_BACKEND_CONTEXT.md)

B3 manufacturing profiles can be quoted through the catalogue API. The legacy single-item order workflow uses its existing profiles. Production, settlement and recovery execution on PostgreSQL remain in later stages.
