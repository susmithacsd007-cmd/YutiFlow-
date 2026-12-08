# Stage 09 — Earnings, assisted reviews and collective settlement

## Startup

The supplied yuktiflow-stage09.db is an unchanged-data copy of the Stage 08 synthetic database with migration 004 applied. To upgrade a fresh synthetic Stage 08 copy, run python -B migrate_stage09.py PATH_TO_COPY. The migration command rejects the known earlier database filenames.

From the workspace root in PowerShell 7:

~~~powershell
python -m pip install -r requirements.txt
$env:YUKTIFLOW_DB_PATH = (Resolve-Path .\yuktiflow-stage09.db).Path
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

Sign in as demo@synthetic.invalid with the backend password. When the native Rollup executable is blocked by Windows Application Control, use a supported build environment. The application's workspace dependencies are unchanged.

## Walkthrough

1. In Work, use the synthetic allocation for DEMO-1 to report, receive and inspect a batch. Accept two units to produce ₹24 of eligible earnings at the historical ₹12 rate.
2. In Earnings, select DEMO-1. Create a revision and open the member's private statement. Confirm the accepted units, allocation rate, any advances, later payments and pending balance. The display uses server-calculated eligible earnings. It does not estimate unfinished work.
3. Record an assisted review with verbal or written evidence. If the member objects, record the objection, its resolution, and a fresh agreement. The coordinator's recording is not independent member authentication. Printing uses the selected statement only.
4. Record the meeting date, attendance, resolution reference, approval evidence and explicit group confirmation. The demo policy requires each included member's assisted agreement and a minimum attendance of two. A tenant can set a positive integer settlementMinimumAttendance in its existing SHG settings. Attendance by itself never approves the revision.
5. Record a payment or advance only after it has actually occurred, with a distinct payment reference. The current approved balance includes advances and payments across all prior revisions. Correct a recording through a reasoned reversal. The ledger keeps the old payment and audit record.
6. If production changes, create a new revision and repeat assisted review and approval. Existing approved snapshots and payment references remain available. Applying a settlement approval does not mark the order shipped or completed.

## APIs and changed files

- GET /api/v1/orders/{id}/earnings returns accepted-unit earnings, settlement snapshots, review history and ledger rows.
- POST /api/v1/orders/{id}/settlements creates a revision. POST /api/v1/settlements/{id}/reviews appends a review. POST /api/v1/settlements/{id}/approve records approved meeting evidence.
- POST /api/v1/settlements/{id}/payments records an actual advance or payment. POST /api/v1/payments/{id}/reverse records an auditable correction.
- stage09_earnings.py adds the scoped API and calculations. stage05_api.py mounts its endpoints and recognizes the v4 health schema. stage08_production.py continues to serve production on v4.
- sqlite_migrations/004_settlement.sql adds two tables and links the existing payments ledger to settlement revisions. Database triggers preserve snapshots and reviews and enforce an approved member revision on new linked payment inserts. migrate_stage09.py applies the migration. frontend/src/pages/Earnings.tsx, frontend/src/api/earnings.ts, App.tsx and styles.css implement the Earnings tab. test_stage09.py exercises the new workflow.

## Scope

Only accepted-unit compensation is supported. Hourly, fixed and other methods are flagged and block approval if accepted work would be omitted. Amounts are rounded to paise per allocation, using the agreed rate. Rework does not create a separate cost deduction. Existing advances are read from the ledger and new entries of either kind require approval. No money is transferred. Optional Telugu audio and independent member login are unavailable. Mock mode does not simulate payouts.

## Actual test results

- python -B -m unittest -q test_stage09 test_stage08 test_stage07 test_stage06 test_stage05_api test_sqlite_prototype — 30 passed. Covers accepted-unit earnings, historical rates, rework, legacy advances, disputes, approval evidence, stale revisions, duplicate and excessive payments, cross-SHG isolation, concurrent requests, rollback, reversal and restart.
- Edge at 360 px and 1440 px against a disposable migrated copy — passed selected statement, verbal objection and resolution, approval, payment, reversal, persistence across reload, and no horizontal overflow. Print output and Telugu audio were not browser-tested.
- npm.cmd run typecheck — passed. Native npm.cmd run build was blocked by Windows Application Control. The isolated official Rollup WebAssembly production build passed.
- The delivered database has 30 tables and passed integrity and foreign-key checks. Prior database checksums were unchanged.
