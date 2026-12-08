# Stage 08 — Production, quality and risk monitoring

## Startup

The supplied yuktiflow-stage08.db is an upgraded copy of the Stage 07 synthetic demo. The Stage 07 demo, original database, and v1 backup were preserved. To upgrade another synthetic copy, run python -B migrate_stage08.py PATH_TO_COPY before starting FastAPI. Keep the original and backup outside the migration command.

From the workspace root in PowerShell 7:

~~~powershell
python -m pip install -r requirements.txt
$env:YUKTIFLOW_DB_PATH = (Resolve-Path .\yuktiflow-stage08.db).Path
$env:YUKTIFLOW_DEMO_PASSWORD = Read-Host 'Synthetic demo login password' -MaskInput
python -B -m uvicorn stage05_api:app --host 127.0.0.1 --port 8000
~~~

From frontend in a separate terminal:

~~~powershell
npm.cmd ci
$env:VITE_DATA_MODE='live'
$env:VITE_API_BASE_URL='http://127.0.0.1:8000/api/v1'
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
~~~

Use the synthetic coordinator email demo@synthetic.invalid. If Windows Application Control blocks native Rollup, use an approved build environment. A production build was also exercised using the official Rollup WebAssembly checkout. No frontend dependency changes are required for this stage.

## APIs and workflows

- GET /api/v1/production lists active allocations, staged totals, separate legacy totals and append-only history. POST /api/v1/production/{allocation} records report, receipt, inspection, rework completion, reinspection, combined entry, freshness confirmation, or reversal of the latest effective quantity change with a reason. Batch totals and order revision update under one SQLite write transaction. Rework can enter reinspection only after being flagged and then recorded complete. Already accepted units do not re-enter that pool.
- POST /api/v1/work/allocations accepts an optional timezone-aware handover deadline bounded by the allocation end and order deadline. Work links to the existing member availability manager for exceptions.
- GET /api/v1/risks computes on-demand allocation, material, quality, handover and freshness signals. The Home dashboard shows pending handover batches and routes affected orders to Yukti AI and its manual disruption form. An unanswered checkpoint or past expected receipt is a request to confirm status unless a confirmed operational event exists.
- GET /api/v1/materials/expected lists incoming lots. POST /api/v1/materials/expected/{lot}/receive verifies the full expected lot, with the coordinator as verifier. The operation adds physical inventory once, emits an audit event and does not edit reservations. Open Home → Materials to use it.

## Database and files

sqlite_migrations/003_production.sql adds one append-only production_batch_updates table and its effective-event view, and updates the accepted-output view to aggregate legacy and staged inspections. Existing production IDs, published terms and allocation rates stay intact. SQLAlchemy reflection reads the migrated schema as before. Production writes affect recovery fingerprints as well as the order version. Inventory and availability changes continue to affect the fingerprint.

New backend files are stage08_production.py, migrate_stage08.py and test_stage08.py. The FastAPI app mounts the new handlers and supports the separate demo path. The frontend adds ProductionPanel and updates Work, Home, Materials and the alert-to-Yukti AI link.

## Remaining support

Full expected-lot receipts are enabled. Partial or unexpected receipts, allocation-linked material issues, returns, consumption and stock corrections remain disabled until custody, stock-ledger and reservation safeguards are tested together. Dispatch and completion are unavailable. Earlier inspected production remains visible without fabricated receipt stages. Settlement, payment and multi-item confirmation remain outside this stage.

## Actual verification

- python -B -m unittest -q test_stage08 test_stage07 test_stage06 test_stage05_api test_sqlite_prototype — 25 passed. The new tests cover reporting before inspection, handover, combined entry, quantity/quality guards, rework and reversal, replay, restart, atomic rejection, stale-plan invalidation, and two concurrent receipt requests with existing reservation totals preserved.
- Edge at 360 px and 1440 px against loopback FastAPI and a disposable migrated database — passed report, premature inspection rejection with input retained, handover, inspection, dashboard, receipt visibility and overflow checks. The mobile run recorded the full receipt and the desktop run verified that the lot was no longer expected.
- npm.cmd run typecheck — passed. npm.cmd run build was blocked by Windows Application Control on the native Rollup binary. The official Rollup WebAssembly build passed in the isolated checkout.
- The delivered v3 database contains 28 tables and passed SQLite integrity and foreign-key checks. The original, backup, and Stage 07 demo checksums were unchanged.
