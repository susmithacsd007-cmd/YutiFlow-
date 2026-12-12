# PostgreSQL order-to-payout workflow

The live PostgreSQL frontend uses the guarded `/planned-orders`, member, production and payout APIs. Sample mode and the legacy SQLite frontend remain available separately.

## Run against a development database

1. Upgrade a PostgreSQL **16** development database to the current Alembic head using its migration operator.
2. Start the API from the repository root with `DATABASE_URL` set to a restricted login inheriting `yukti_runtime`:

   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn backend_pg.main:app --host 127.0.0.1 --port 8001
   ```

3. Start the frontend:

   ```powershell
   cd frontend
   npm ci
   npm run dev:postgres
   ```

4. Sign in with a linked coordinator or member account. The frontend targets `http://127.0.0.1:8001/api/v1`; override `VITE_API_BASE_URL` for another development backend. `npm run dev` retains the existing default sample mode. `npm run build:postgres` builds the live variant; set `VITE_API_BASE_URL` to the deployment API before building for a hosted environment. Never put database credentials in Vite variables.

## Group setup and inventory

Create an account to start an empty group. Your first sign-in opens a form for the group name, organization type, member count and product names. Add individual people from Members on Home. Saving group details replaces the list shown on Home and adds new product names to the catalogue. Existing catalogue records are retained for order history. A product still needs a published production profile before it can be quoted.

In Inventory, type stock details, dictate in a supported browser, or use a photo containing written quantities and item names. Dictation appends each phrase to the editable text. Select Stop listening when finished. Photo text recognition runs in the browser. Edit the text before preparing and reviewing the items. The coordinator confirms the stock addition and may leave the cost blank if unknown. The API records the additions in the group's shared stockroom in one transaction.

When `LYZR_INVENTORY_AGENT_ID`, `LYZR_API_KEY` and `LYZR_USER_ID` are configured on the backend, the inventory assistant sends the edited stock text to that agent for interpretation. The built-in interpreter supports simple item and quantity phrases when Lyzr is unavailable. The agent only returns suggestions. Stock is saved through the authenticated confirmation endpoint.

## Supported journey

- Coordinator: create/edit a single-item draft; calculate price; check feasibility; propose initial piece rates for group approval; confirm the current evaluation and reserve resources.
- Member: vote on initial rates; review and accept a work offer; report partial completed quantities. Work and batch references survive a page refresh.
- Coordinator: collect reported output; inspect it; record rework/reinspection; verify accepted-work earnings; propose a payout.
- Group: linked members vote privately; coordinators can record an offline member's actual vote with a required confirmation reference.
- Coordinator: record the collective resolution and external cash/UPI payments, including partial payments.
- Member: view private verified earnings, payments and outstanding balance; acknowledge or dispute a recorded payment.
- Yukti AI: review a current draft quotation and feasibility, explain workload, production and quality records, and prepare an editable disruption report.
- Recovery: report unavailability in My Work, compare verified withdrawal scenarios in the order's Yukti AI section, share an option, collect both members’ consent in My Work and apply the approved option.

The backend checks permissions, resource freshness, collective policy, approved balances and idempotency. A 409 asks the user to refresh and review evidence. A lost payment response can be retried with the same payload-bound key. The frontend never transfers money.

The supported commitment model is one item, one active final stage, and collectively approved per-start piece pay. The recovery simulator handles verified withdrawals on confirmed piece-work orders. For other disruption types, the website records the issue and displays verified production evidence for coordinator review. Existing operator setup is still required for accounts, voter rosters, verified cash, published catalogue, stock and confirmed availability. An empty catalogue shows an explicit setup message.

The repository includes backend and frontend regression tests. The [backend readiness report](../backend_pg/BACKEND_COMPLETION.md) records what they verified.
