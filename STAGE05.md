# Stage 05 — SQLite mentor integration

## Local startup

From the workspace root in PowerShell 7:

~~~powershell
python -m pip install -r requirements.txt
python -B seed_stage05.py
$env:YUKTIFLOW_DEMO_PASSWORD = Read-Host 'Choose a demo coordinator password (12+ characters)' -MaskInput
python -B -m uvicorn stage05_api:app --host 127.0.0.1 --port 8000
~~~

Sign in as demo@synthetic.invalid with the password configured on the server. The API only authenticates the synthetic coordinator. Sessions expire after an hour and end when the backend restarts. The password is never front-end configuration. Run one local Uvicorn worker for this demonstration.

From a separate PowerShell terminal in frontend:

~~~powershell
npm.cmd ci
$env:VITE_DATA_MODE='live'
$env:VITE_API_BASE_URL='http://127.0.0.1:8000/api/v1'
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
~~~

Use http://127.0.0.1:5173. Use VITE_DATA_MODE=mock for the browser-only demo. Vite reads these settings at startup and build time. Live errors are surfaced directly. Windows Application Control can block the native Rollup dependency. Follow the organization's supported build environment if that occurs. A separate copy was used to verify the official Rollup WebAssembly package.

## Mentor walkthrough

1. Open Home to see records from yuktiflow-demo.db. Pending handovers are unavailable because this schema has no verified handover stage.
2. Create a draft with SYNTHETIC Tote · Small Blue, Version 3, quantity 2, unit price ₹40, and a delivery deadline after the December 5 synthetic work window. Version 3 is an additive synthetic manufacturing fixture with an explicit BOM and wage. Older published versions retain their original IDs and data. Profiles without sufficient costing data are rejected for evaluation.
3. Evaluate the draft. The unit cost should be ₹37 and the 20% margin floor ₹46.25. Acknowledge the below-floor quote, enter the reason, then confirm. Confirmation rechecks resources under a write lock and reserves verified materials. It gives no promise of a particular work slot.
4. Under Work, choose the confirmed order, the priced task, and the confirmed window for SYNTHETIC Member 2, who has no registered phone. Choose a slot within the window and record their agreement. The API validates quantity, revision, window, tenant, pay terms and capacity before saving.
5. Under Yukti AI, use the manual disruption form to record an issue against the order, or edit a simulated extraction and explicitly record the result. The resulting comparison is a mock illustration. Approval is disabled.

## API coverage

All paths below use the /api/v1 prefix.

- Health and local coordinator session — GET /health, POST /auth/login, GET /auth/me, POST /auth/logout.
- Dashboard and supporting reads — GET /dashboard, /members, /availability, /product-profiles.
- Orders — GET and POST /orders, GET /orders/{identifier}, POST /orders/{identifier}/evaluate and /confirm.
- Work — GET /work and /orders/{identifier}/tasks, POST /work/allocations.
- Manual disruptions — POST /disruptions.

Protected reads derive the synthetic SHG from the server session. Writes persist idempotency receipts using Idempotency-Key. Order confirmation and allocation require the expected revision. Direct SQLite writes, inventory adjustments, multi-line confirmation, staged production and real recovery apply are outside this stage. The stock race check covers concurrent confirmation via this API. Feasibility checks aggregate confirmed hours, and allocation separately enforces specific time slots. Existing unreserved orders' remaining BOM commitments are deducted conservatively.

Testing writes use copies of the synthetic database. The original SQLite file and its v1 backup are preserved. To rerun the suites, install httpx for FastAPI TestClient and run python -B -m unittest -v test_stage05_api test_sqlite_prototype from the workspace root.
