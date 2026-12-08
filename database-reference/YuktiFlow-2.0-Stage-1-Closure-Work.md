# YuktiFlow 2.0 Stage 1 closure work

**Stage 1 remains open.** These migrations and API changes extend the verified 008 baseline. They were exercised on disposable PostgreSQL 16 with synthetic fixtures. The active database was left untouched.

## Implemented changes

| Revision | Before | Implemented and tested | Boundary |
| --- | --- | --- | --- |
| yf20_009_lot_activity | Claims had no per-lot consumption or release history. | Immutable consumption, damage, and unused release tied to a lot claim and actor. Consumption and damage post the corresponding stock movement in the same transaction. Tests reconcile both balances, reject excess releases and reject a direct movement that bypasses the claim. | The new contract has no coordinator-facing stock mutation route. Handover, transfers, returns, finished goods, order-wide cancellation and reversal of posted claim movements are pending. |
| yf20_010_draft_lines | PostgreSQL rejected multi-item drafts. | Authorized draft creation, retrieval, editing, and evaluation now support additional lines. Evaluation deducts one line's materials and work suggestions before assessing the next. Verified a shared stock shortfall and that confirmation leaves the draft uncommitted. | Assessment is a candidate schedule or no schedule found. A failed greedy attempt is not an infeasibility proof. Equipment-aware planning and atomic multi-item confirmation remain blocked. |
| yf20_011_entitlement_views | No unified read of verified earning, net payouts and outstanding amount. | A scoped SQL view reconciles approved payout transactions to verified earnings using numeric arithmetic. Tested partial payment and exact reversal. The new authenticated compensation proposal endpoint is idempotent and writes the proposal and audit record atomically. Tests verify the original agreed rate remains unchanged. | This is an entitlement projection, not an authoritative cash ledger. It excludes unallocated advances and legacy payment rows. Member consent, collective approval, authorized adjustment posting, expense and cash reconciliation remain pending. |
| yf20_012_recovery_snapshot | Stored fingerprints were caller-supplied. | Canonical SHA-256 digest across order versions and scoped resources, with deterministic ordering and UTC timestamps. Tests verify lot additions, edits and removals change the digest as expected. Access remains restricted to trusted database administration. | Existing unsafe approval remains disabled. The calculation is not yet wired to simulation/approval, lacks authoritative cash state, and does not lock changing resources through an approval transaction. Consent revalidation, HTTP 409 and atomic execution remain open. |

## API and data representation

- Existing PostgreSQL order draft, edit, get and evaluate endpoints accept and return the supported multi-item drafts. Existing confirmation still accepts one item only.
- POST /api/v1/work/allocations/{id}/compensation-proposals accepts reason, payMethod and a decimal-string rate plus Idempotency-Key. Success creates a proposal pending member consent; it does not post compensation or earnings.
- Source files are backend_pg/api/orders.py, Alembic revisions 009–012 and backend_pg/tests/test_stage1_closure.py. Frontend source and SQLite were not changed.
- The [ER overlay](YuktiFlow-2.0-Closure-ER.md) describes the additional 2 tables and affected views. The preceding 58-table ER remains the reference for the unchanged entities. See the [verified PostgreSQL schema](postgresql-stage1-closure-verified.sql).
- No business rows were rewritten by the new migrations. Financial history remains attributed to its original sources. Revisions that introduce immutable activity/proposal records specify forward recovery. Destructive downgrade is inappropriate after new records exist.

## Acceptance checklist

- [x] Preserve restricted runtime, RLS, tenant context, historic compensation, payout safeguards and production completion guards.
- [x] Record partial lot consumption, damage and unused release atomically.
- [x] Evaluate unsupported shared resources conservatively and keep multi-item confirmation blocked.
- [x] Record compensation proposals without rewriting history and reconcile verified linked entitlements.
- [ ] Prove simultaneous multi-item confirmation and last-item rollback across materials, workforce and equipment.
- [ ] Complete inventory handover, transfer, return, finished goods, order cancellation and corrective movement workflow.
- [ ] Use current resource fingerprints and consent evidence inside the same transaction as recovery application.
- [ ] Unify customer receipts, member payments, material costs, expense allocation, funds commitments and authoritative cash history.
- [ ] Enable only authorized and consented compensation adjustments.
- [ ] Complete ORM mapping consistency and verify deployment grants, login, private backup and restore.

## Policy and release boundaries

No assumption was made about real SHG voting, identity, rework compensation or profit distribution. The tested approval and pay figures are synthetic. Lyzr integration, banking automation and broader costing engines are deferred.

| Decision | Verdict |
| --- | --- |
| Schema closure | **NO-GO**. Unsupported write paths remain blocked. |
| Full backend integration | **NO-GO**. Only the documented supported contracts are verified. |
| Active database deployment | **NO-GO**. Authentication, least-privilege grants and backup restoration remain separate deployment gates. |
| Hackathon prototype | **GO for the bounded synthetic single-item workflow**, including coordinator sign-in, quote, confirmation, allocation and disruption reporting. Multi-item estimation is draft-only. |

## Executed verification

- PostgreSQL 16.16 fresh installation through the legacy SQL and Alembic reached yf20_012_recovery_snapshot.
- Upgrade from yf20_008_runtime_scope retained identical original columns and rows across all 58 prior business tables. All 60 current business tables use PostgreSQL row-level security.
- All 37 backend tests and 4 frontend tests passed. The existing end-to-end single-item workflow also passed separately with a restricted non-owner database login. New multi-item draft and compensation proposal tests used that restricted role.
- Rollback of immutable activity or proposal history requires a forward migration. Tests did not apply any changes or credentials to the active database.
- SQLAlchemy SQL execution was tested through authenticated FastAPI routes. Complete ORM mapping coverage remains open.
