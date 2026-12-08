# YuktiFlow Stage 10 — Release readiness

## Verdict

- December 5 mentor meeting — CONDITIONAL GO for a local, synthetic, single-item demonstration using manual deterministic recovery. Run the walkthrough once from a fresh copy. Use live Lyzr only after its account check passes.
- December 13 final submission — NO-GO against the full Stage 10 scope. Multi-item allocation and confirmation, additional recovery strategies, and real Lyzr verification are incomplete. Separate end-to-end pickle pricing, supported-device Telugu audio, and production deployment security have not been verified.

## Architecture and changes

React, TypeScript, Vite and Tailwind use the existing typed adapters and FastAPI service. SQLite persists operational records on one locally hosted application instance. The optional Lyzr chat call is server-side. The local tool broker only dispatches validated investigation calls within the signed-in SHG. Human-facing writes require the coordinator.

Migration 005 adds allocation_material_events and order_dispatches. The release file has 32 public SQLite tables, schema version 5, and passed integrity and foreign-key checks. It is a separate copy of yuktiflow-stage09.db. The earlier databases and backup were preserved.

- stage10_release.py implements partial and unexpected verified receipts, allocation material custody, reasoned stock corrections, single-line dispatch and verified delivery closure, and readiness.
- sqlite_migrations/005_inventory_dispatch.sql and migrate_stage10.py add the release schema and verified backup/restore copy command. stage05_api.py mounts the API. stage08_production.py prevents reversal below dispatched accepted quantity, stage09_earnings.py supports the new schema version, and sqlite_database.py includes custody in recovery fingerprints.
- Frontend Setup.tsx exposes inventory actions, FulfilmentPanel.tsx and OrderDetail.tsx handle dispatch/closure, and YuktiAI.tsx displays selected structured investigation facts. Existing major tabs and dependency declarations are preserved.
- test_stage10.py includes the release integration tests. lyzr_evaluation.csv and evaluate_lyzr.py provide the optional live evaluation. .env.example documents server-only settings.

## Inventory and fulfilment

- POST /api/v1/inventory/expected/{lot}/receive splits a verified partial receipt into its own physical lot and leaves the remaining quantity expected. POST /api/v1/inventory/unexpected records a verified physical receipt with supplier and unit cost.
- GET /api/v1/inventory shows verified lot balances, stock held by workers, and reservation references. POST /api/v1/inventory/allocations/{id} issues, returns, or consumes material from an active matching reservation. An issue moves custody, a return reverses custody, and only consumption deducts the physical balance. The issue path also protects other lot-specific reservations.
- POST /api/v1/inventory/lots/{id}/correct requires a reason and rejects negative corrections that would take stock below commitments or custody. Corrections on lots with active lot-specific reservations are deliberately conservative.
- GET /api/v1/orders/{id}/fulfilment reads dispatch balance. POST /dispatch under the order limits quantity to accepted undispatched units and records a date and unique reference. POST /complete requires full acceptance and dispatch, explicit customer delivery confirmation, and no issued material left against active reservations. Closure releases remaining active reservations and leaves financial settlement separate.
- Multi-item drafts remain available. Confirmation remains blocked in both UI and API because item-level assignments, production, and atomic capacity reservation have not been integrated. Additional reassignment, rescheduling and partial-delivery recovery actions remain disabled. The verified recovery action is deadline extension with customer agreement.

## Startup and deployment preparation

No deployment or public exposure was performed. Use one FastAPI worker, a local persistent SQLite path outside cross-machine file synchronization, and loopback networking for the demo. Keep credentials in the backend environment. Keep setup disabled by omitting YUKTIFLOW_SETUP_CODE when registration is unnecessary.

From the workspace root in PowerShell 7:

~~~powershell
python -m pip install -r requirements.txt
# Create a fresh demo copy using a new destination filename.
python -B migrate_stage10.py yuktiflow-rehearsal.db
$env:YUKTIFLOW_DB_PATH = (Resolve-Path .\yuktiflow-rehearsal.db).Path
$env:YUKTIFLOW_DEMO_PASSWORD = Read-Host 'Synthetic demo password (12+ characters)' -MaskInput
python -B -m uvicorn stage05_api:app --host 127.0.0.1 --port 8000
~~~

The supplied yuktiflow-stage10.db can also be used as the initial synthetic database. Verify GET /api/v1/health and GET /api/v1/readiness. The second check requires schema v5 and the synthetic marker.

From frontend in a separate terminal:

~~~powershell
npm.cmd ci
$env:VITE_DATA_MODE='live'
$env:VITE_API_BASE_URL='http://127.0.0.1:8000/api/v1'
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
~~~

On a supported build host run npm.cmd run typecheck and npm.cmd run build. For an authorized deployment later, serve dist with React Router history fallback, route /api/v1 to the private single-worker backend, build with VITE_API_BASE_URL=/api/v1, and terminate HTTPS at the same-origin edge. Configure the secret store and persistent SQLite directory before starting the service. Do not expose the development server or setup code. Mock mode remains separate and does not save SQLite changes.

### Backup and restore

The copy command uses SQLite online backup rather than a file copy and refuses an existing target. It checks integrity and foreign keys before and after the copy. Keep the backup private.

~~~powershell
python -B migrate_stage10.py private-stage10-backup.db --source yuktiflow-rehearsal.db --backup-only
python -B migrate_stage10.py stage10-restored.db --source private-stage10-backup.db --backup-only
~~~

Stop FastAPI before switching YUKTIFLOW_DB_PATH to the restored file. Verify readiness and sign in again. Session tokens are in process memory and do not survive server restart.

## Lyzr status and evaluation

No live account values were present for LYZR_API_KEY, LYZR_AGENT_ID, or LYZR_USER_ID. No live tool runs or measured accuracy are available. Follow STAGE06.md to create one Yukti AI agent from the reference prompt, set these three values in the backend shell, and try a material delay and a member absence. Confirm the backend tool trace is real before demonstrating it. After those two checks, run the optional full evaluation in a fresh process so their calls do not consume the evaluator's in-process allowance:

~~~powershell
python -B evaluate_lyzr.py --live --database yuktiflow-stage10.db
~~~

The dataset contains 20 cases: seven English, seven Telugu and six mixed-language inputs, including missing context and an injection-like request. The evaluator scores exact order/type extraction and exact tool sets separately by language. It reports failed case IDs and provider error codes without printing prompts or credentials. Provider failures count against the denominator. Use manual disruption reporting if Lyzr is unavailable.

## Security and reliability findings

- Synthetic coordinator endpoints require tenant-scoped sessions. Tests exercised expiry, an injection-shaped order ID, cross-SHG access, idempotent retries, stale recovery and settlement protection, concurrent reservations, receipts and payments, rollback, and backup/restore. Scoped SQL values use parameters. Record writes run inside serialized SQLite write transactions.
- Lyzr secrets remain on the server. Mocked malicious tool selection was rejected by the local allowlist tests. Prompt defenses were not measured with real provider outputs or adversarial live testing. The local tool paths exclude approvals and payments. The app is a local synthetic prototype, not a public multi-worker deployment. Internet-facing authentication throttling, real-user provisioning and external security review remain release gates.
- Printing was checked via Edge print-media styling, with navigation hidden and only the selected statement visible. Physical printer output and Telugu audio were not tested. Use written or verbal assisted review with the existing text statement.

## Mentor demonstration

Sign in as demo@synthetic.invalid. Select the synthetic tote and a priced manufacturing version, create one single-item order, evaluate it and confirm it. Assign an available phone-free member and use combined batch reporting, receipt and inspection. Record a material issue or partial receipt if demonstrating inventory. In Yukti AI, record a disruption manually, select a new deadline and approve it with explicit customer agreement. Dispatch verified units, close only when the customer confirms all deliveries, then create and approve a settlement revision before recording an actual payment. Use only synthetic agreement and payment references.

## Executed verification

- Before code changes, all 30 existing backend tests passed. After the final changes, all 34 backend tests passed using disposable copies. The new API walkthrough registered a synthetic SHG, configured a phone-free member and variants, received stock, priced and confirmed a single line, allocated work, issued/returned/consumed stock, inspected and reworked units, approved manual deadline recovery, dispatched in two parts, closed on customer evidence, approved settlement and recorded payment.
- Additional checks covered competing partial receipts, persistent idempotency, protection of another order's lot-specific commitment, session expiry, cross-SHG rejection, readiness, and SQLite backup/restore.
- Edge at 360 px and 1440 px passed combined production, two partial dispatches, explicit delivery closure, statement print isolation, partial receipt and overflow checks. The earlier stages' browser workflows were not all repeated in this release run.
- npm.cmd run typecheck passed. No lint or repository frontend test script is configured. Native npm.cmd run build was blocked by Windows Application Control. The isolated official Rollup WebAssembly production build succeeded, and the browser checks used that build.
- The release copy passed integrity and foreign-key checks. The Stage 09, Stage 08, demo, original and backup database hashes were unchanged.
