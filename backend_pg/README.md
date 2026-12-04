# YuktiFlow PostgreSQL backend

This directory contains the FastAPI application for PostgreSQL 16. Authentication, dashboard and catalog reads, single-item drafts, pricing, feasibility, order confirmation, work allocation and manual disruption reporting are implemented. PostgreSQL recovery approval, production, quality and settlement integration are pending.

## Local setup

From the repository root in PowerShell, install the dependencies and run the connection script. Enter your database password at the hidden prompt.

~~~powershell
python -m pip install -r backend_pg/requirements.txt
.\backend_pg\connect-local.ps1
~~~

For a fresh, empty local database named `yuktiflow` dedicated to synthetic development, run the same script with `-InitializeSynthetic`. It backs up the target before initialization. The current synthetic coordinator is `coordinator@synthetic.invalid` with password `yukti-demo`. Use that account only for the local synthetic demo.

FastAPI listens on http://127.0.0.1:8001 by default. Check `/ready` for database connectivity and `/docs` for the API.

## Backend file inventory

- `api/` contains status, prototype read/authentication and order workflow routes.
- `core/`, `db/`, `models/`, `schemas/` and `services/` contain application configuration, PostgreSQL session setup, models, API types and authentication.
- `engines/` contains deterministic pricing, feasibility and recovery calculations.
- `migrations/` contains Alembic scaffolding. The baseline, additive SQL migrations and synthetic seed remain at the repository root because the PowerShell setup script reads them there.
- `tests/` contains unit tests and the disposable PostgreSQL integration test.
- `STEP1.md` is a historical record of the initial setup.
