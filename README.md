# YuktiFlow

YuktiFlow helps self-help groups manage bulk orders, worker availability, manufacturing and member earnings.

## Find your way around

| Area | Where to start |
| --- | --- |
| PostgreSQL backend | [Setup and API](backend_pg/README.md), [implementation checklist](backend_pg/IMPLEMENTATION_CHECKLIST.md), [Alembic migrations](backend_pg/migrations/versions) |
| Database design | [Editable Word blueprint](database-reference/YuktiFlow-Database-Blueprint-r021.docx), [Markdown table map](database-reference/YuktiFlow-Database-Blueprint-r021.md), [backend architecture context](database-reference/YUKTIFLOW_BACKEND_CONTEXT.md) |
| Frontend | [React source](frontend/src), [configuration example](frontend/.env.example), [order intake](frontend/ORDER_INTAKE.md) |
| SQLite demo | [Startup and stage guides](docs/legacy-sqlite/README.md), [SQLite migrations](sqlite_migrations) |
| UX review | [Browser audit](ux-audit/UI_UX_AUDIT.md), [improvements](ux-audit/UX_IMPROVEMENTS.md) |

## Start the frontend

~~~powershell
cd frontend
npm ci
npm run dev
~~~

The frontend defaults to synthetic sample data. Run `npm run dev:postgres` inside `frontend` for live PostgreSQL, including group setup, inventory, and the order-to-payout screens. See [workflow startup](frontend/POSTGRES_WORKFLOW.md). The backend migration head is revision 045. The revision 021 blueprint describes the original development baseline. Later migrations and [backend readiness](backend_pg/BACKEND_COMPLETION.md) describe subsequent implementation.

Keep the root launch scripts, database bootstrap files and legacy SQLite Python modules at their current paths. Some existing commands and imports rely on them.
