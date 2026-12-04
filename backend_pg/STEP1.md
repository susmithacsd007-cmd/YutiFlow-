# PostgreSQL backend step 1

## What was verified

The existing React app supports mock mode and a working FastAPI/SQLite synthetic demo. The separate PostgreSQL app supplies health and readiness only. The frontend badge now checks the configured backend rather than inferring an engine from live mode. PostgreSQL displays as verified only after a successful version-checked read. Existing business routes still belong to the SQLite demo.

A read-only psql connection attempt to localhost:5432 reached PostgreSQL authentication, but no database password was supplied. The actual database name, engine version and schema remain unverified. Installed PostgreSQL directories were 18 and 19. No PostgreSQL 16 instance was demonstrated. No live backup, migration, seed or database modification was attempted. Do not use the reference SQL as proof of the live schema.

## Reference schema findings

The checked-in v3.1 SQL defines 23 tables, composite tenant keys, confirmed-capacity checks with row locking, btree_gist booking exclusion, immutable published manufacturing configuration, reservation and inventory controls, recovery candidates and audit events. Existing 001/002 SQL files are additive prototypes. Migration 001 deliberately keeps additional order lines in draft. Migration 002 adds optional account and work-mode links and tenant checks on disruption resources.

| Area | Reference status |
| --- | --- |
| Variants and multi-line orders | Baseline single line; migration 001 adds variants and draft lines. Item-level execution is pending. |
| Members and shared capacity | Phone is nullable. Baseline confirmed windows and allocation locking protect shared slots. Flexible home-work windows and template workflows are incomplete. |
| Inventory | Expected/verified lots, reservation and consumption exist. Physical issue/return custody and enforcing one write path need verification. |
| Production and rework | Inspected events impose an immediate outcome balance. Separate physical handover, reporting, and batch stages are absent from the reference. |
| Recovery | Order versions and fingerprint fields exist. Approval locks order and plan and marks a stale result before applying anything. The caller computes the fingerprint and must do resource changes in the same transaction. Key replay does not validate a complete payload hash in the reference. |
| Settlement and payments | Settlement stores a JSON snapshot and revision counter. Immutable reviewed revisions, payment-revision links and payment deduplication are missing from the reference. |
| Security | Scoped constraints cover selected references. Live authorization, SQLSTATE/error mappings, session invalidation and operation-wide idempotency require further work. |

If they match the verified target schema, reuse reserve_material for material serialization and dated supply checks, approve_recovery_plan for locked plan status/version validation, and settle_order for its snapshot lifecycle. Validate actor and payload, enumerate relevant resources in the canonical fingerprint and hold locks before invoking approval. Treat a returned stale status as a business outcome and apply no operational changes. Existing functions raise generic PL/pgSQL exceptions on some validation paths; bind error mapping to verified SQLSTATE and constraint names before exposing business routes.

## Run from the workspace root

~~~powershell
python -m pip install -r backend_pg/requirements.txt
$env:DATABASE_URL = Read-Host 'PostgreSQL 16 connection URL' -MaskInput
python -B -m uvicorn backend_pg.main:app --host 127.0.0.1 --port 8001
~~~

Use postgresql+psycopg:// as the scheme. Provide the actual PostgreSQL 16 host, port, database name and authorized role with its credentials through the local shell. URL-encode password characters where required. Use a role with read access for this foundation. backend_pg/.env.example documents the explicit CORS origin override; the sample file is not read automatically. Keep the working SQLite API on port 8000.

- GET http://127.0.0.1:8001/health checks application liveness.
- GET http://127.0.0.1:8001/ready returns ready only when SELECT version() confirms PostgreSQL 16 and a read-only SHG query succeeds. A missing credential or failed probe yields 503 and a request ID without database details.
- Alembic configuration and a revision template are provided. No revision was invented or stamped against the uninspected live database. No create_all is used.

## Verification and next step

The 11 existing schema tests passed on a fresh disposable PostgreSQL 18.4 database loaded from the v3.1 reference, with btree_gist present. This included the three two-session races. Four new HTTP foundation tests passed using TestClient, including configuration rejection, request IDs, CORS, sanitized readiness errors, and mocked readiness outcomes. The PostgreSQL 16 connection and database tests are pending.

With authenticated PostgreSQL 16 access, first inventory the catalog and take a private custom-format pg_dump backup. Restore it into a separately named test database, compare constraints and function bodies, run the existing suite there, and translate only confirmed gaps into reviewed Alembic revisions. For synthetic rehearsal use seed-postgres-demo.sql on its designated disposable database with compatible reference migrations and only after verifying the live schema. The seed is separate from migrations.

After that, implement tenant-scoped coordinator authentication and read-only dashboard and catalog APIs as the next backend step. Keep the frontend demo available until those endpoints are verified.
