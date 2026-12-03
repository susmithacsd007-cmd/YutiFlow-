# Stage 07 — SHG setup

## Run locally

Use the dependencies and frontend settings in STAGE05.md. To enable registration, set a server-side setup code of at least 12 characters before starting FastAPI. The existing synthetic demo login continues to use its separate password.

~~~powershell
python -m pip install -r requirements.txt
$env:YUKTIFLOW_DEMO_PASSWORD = Read-Host 'Existing demo login password' -MaskInput
$env:YUKTIFLOW_SETUP_CODE = Read-Host 'Synthetic SHG setup code' -MaskInput
python -B -m uvicorn stage05_api:app --host 127.0.0.1 --port 8000
~~~

In frontend, use the existing dependencies.

~~~powershell
npm.cmd ci
$env:VITE_DATA_MODE = 'live'
$env:VITE_API_BASE_URL = 'http://127.0.0.1:8000/api/v1'
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
~~~

Use a fictional coordinator email ending in .invalid and set a password of at least 12 characters. Register, sign in, and use Members, Products and pay, and Materials under Home. Add a member, register the product and its materials, save a reusable attribute set, create a variant, then draft and publish its manufacturing version. The version requires a per-unit material list and one final task with unit or hourly pay. Return to the dashboard when ready. All setup records persist between sessions; Home remains available during partial setup.

## API and database

- POST /api/v1/auth/register creates the synthetic SHG and coordinator together. Passwords use salted PBKDF2-SHA256. Registration can be disabled by leaving YUKTIFLOW_SETUP_CODE unset. Existing sign-in and session endpoints recognize the new synthetic coordinator.
- GET /api/v1/setup reads tenant-scoped setup state. POST /api/v1/setup/members creates a member; POST /api/v1/setup/members/{id} edits; /deactivate archives. Nested /default-schedule and /availability save weekly references and dated capacity; /availability/{window_id}/cancel records a dated exception and respects allocations.
- POST /api/v1/setup/products, /materials and /attributes add catalog records. POST /api/v1/setup/products/{id}/variants adds an attributed variant. POST /api/v1/setup/variants/{id}/versions creates a draft with BOM and pay terms. POST /api/v1/setup/versions/{id}/publish publishes it.
- No migration or new table. Member defaults are stored as scoped structured settings on the SHG. Dated records preserve their source as an availability note. Material catalog creation is audited and starts with zero stock. The inventory display uses the existing stock and commitment calculation and keeps expected receipts separate.

Weekly defaults are a reference and never create capacity automatically. Dated confirmed windows are usable for allocation. Individual member authentication is deferred; members use the assisted coordinator flow. Stock receipts, issues, returns, corrections, and multi-item confirmation remain unavailable. The setup forms support one final manufacturing task; existing complex manufacturing versions remain intact. Lyzr and recovery behavior are outside this stage.

Run python -B -m unittest -v test_stage07 test_stage06 test_stage05_api test_sqlite_prototype after installing the TestClient dependency from the Stage 05 instructions. Tests run on synthetic copies. Windows Application Control continues to restrict the native Rollup executable on this machine.
