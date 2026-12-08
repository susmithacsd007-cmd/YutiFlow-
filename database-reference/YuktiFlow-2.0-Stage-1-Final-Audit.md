# YuktiFlow 2.0 Stage 1 final database audit

**Stage 1 remains open.** The six revisions create a useful schema foundation. The verified PostgreSQL catalog still permits cross-SHG reads under a granted runtime-style role, legacy member payments without collective approval, edits to existing allocation pay, duplicate completion under a new request key, and recovery approval after resource changes when a caller supplies the original fingerprint.

## Decisions

| Decision | Verdict | Evidence |
| --- | --- | --- |
| Database schema readiness | **NO-GO** | No RLS policies, two payment paths, mutable legacy pay, duplicate completion and stale recovery exposure. Several cutover tables have no services. |
| Backend integration readiness | **NO-GO** | Existing authenticated single-item API is usable. PostgreSQL endpoints for new finance, onboarding, staging, equipment, daily commitments and recovery application are absent. Frontend uses mock, legacy SQLite or the limited PostgreSQL API. |
| Active database deployment | **NO-GO** | Current active catalog, owner privileges, backups and authentication are unverified. This audit used the isolated instance on port 55489. |
| Hackathon prototype readiness | **GO for a bounded synthetic walkthrough** | Existing test verifies coordinator sign-in, single-item draft/edit, pricing and below-floor acknowledgment, confirmation, stock reservation, allocation, and disruption reporting. Use the same tested synthetic fixtures. Mark simulated UI and deferred actions as such. Keep live payouts, multi-item confirmation, recovery approval and external payment execution outside the demonstration. |

## Sources and verification scope

Reviewed the consolidated design review, the reference ZIP and both engine schemas, the prior ERD and Stage 1 report, all six Alembic revisions, current PostgreSQL catalog, SQLAlchemy mapping, FastAPI routes and the existing frontend/backend tests. The Word design defines intended modules and flags policy proposals. The two SQL references describe different engine implementations. The PostgreSQL catalog is authoritative for this audit.

- PostgreSQL 16.16, Alembic head yf20_006_configuration, **58 business tables** excluding Alembic metadata, four views and 165 foreign keys. Zero tables use RLS. The 32-table Stage 10 SQLite schema has demo-specific batch updates, reviewed settlements and dispatch/custody features. Its routes and protections cannot be inferred for PostgreSQL.
- Runtime uses pooled SQLAlchemy sessions with app-level tenant parameters. The only ORM business mapping is Shg with id and name. Most PostgreSQL workflows use SQL statements. No role grants or row security policy were present in the migrated schema. Real deployment role privileges were not authenticated.
- Legacy 001 and 002 SQL are prerequisites for the first Alembic revision. Empty alembic upgrade intentionally fails. A reproducible ordered install must explicitly bootstrap the baseline and both legacy migrations before Alembic. A reference schema-only export contains no production data and is not a replacement for the supported migration path.
- All original rows and original column values were compared in 26 business tables on the disposable upgrade, downgrade and re-upgrade. The reverse path drops new operational tables and columns once invoked. Treat it as an empty-copy rehearsal after new features accrue data. Prefer forward recovery and verified backup restoration when new data exists.

[Module requirement matrix](YuktiFlow-2.0-Module-Traceability.md) · [Table authority and risks](YuktiFlow-2.0-Table-Audit.md) · [Live catalog definitions](YuktiFlow-2.0-Catalog-Appendix.md) · [Corrected logical ER map](YuktiFlow-2.0-Audit-ER.md)

## Severity-ranked findings

| ID | Failure and evidence | Correction and regression |
| --- | --- | --- |
| **P0-1 Tenant boundary** | Diagnostic role with an ordinary SELECT grant and no tenant context sees both test SHG rows. FK scope controls relationships, not access. No RLS. backend_pg/db/session.py and backend_pg/api/prototype.py pass app filters but set no transaction-local tenant context. Deployed role unknown. | Review a non-owner, non-BYPASSRLS runtime role, apply grants and deny-by-default RLS, set transaction-local identity from verified login, and isolate global identity and finance reads. Run A→B→missing-context on the same physical connection plus cross-tenant mutation checks. |
| **P0-2 Legacy payout bypass** | A same-tenant member advance inserted into payments without a proposal and vote passed. 001 scopes actors. 004 protects payout_transactions separately. PostgreSQL exposes no payout action today. The SQLite settlement API connects to its own engine and cannot authorize these PostgreSQL writes. | Restrict legacy member payments to historical reads and a reviewed reconciliation/import path, route all new payouts to one authorization and posting service, validate fingerprints, and deny writes across direct, service and assisted paths. Test every payout kind under no approval, stale approval, wrong actor and concurrent attempts. |
| **P0-3 Recovery stale/shared-resource application** | After adding a verified lot and a worker, legacy approve_recovery_plan accepted the original caller-supplied fingerprint. The function verifies equality and order revision, changes approval state and increments order version; it does not compute live resource state or apply operational changes. The 005 resource snapshots are not consulted. Verify in the PostgreSQL snapshot and backend_pg/engines/recovery.py. | Recompute a canonical snapshot under locks, bind the approval request to candidate, version, resources and payload hash, store stale outcomes safely, and atomically apply changes after scoped human consent. Test changes to stock, worker windows, equipment, funds and simultaneous plans. |
| **P0-4 Historic pay can change** | Updating an active seeded work_allocations.pay_rate passed. Legacy trg_alloc_checks validates version, slot and hours. It does not freeze pay terms on acceptance. 004 earnings snapshots are immutable after insertion but cannot repair modified source terms. | Freeze accepted/started terms and write explicit approved compensating adjustments. Validate earnings against accepted evidence and applicable immutable rate calculation. Test rate edits before and after acceptance and evidence and repeated earnings generation. |
| **P1-1 Multi-item cutover unavailable** | backend_pg/api/orders.py rejects multi-item draft input. Direct confirmation of an SQL-created multi-line draft was rejected before any line was committed. yuktiflow_require_legacy_order and allocation logic still anchor on the header. | Freeze an item-level quote and commit stock, workforce and equipment for every item in one transaction. Leave legacy guard enabled until a last-line rollback test proves no remainder and retry is safe. |
| **P1-2 Split production semantics** | 003 records report, collection and inspection. Same-key replay rejected. A fresh key for identical work was accepted. Batch lacks stock-only lineage and legacy production_events remains API-visible accepted-output source. | Add an evidence identity and cumulative allocation limits plus an audited void/reversal process. Cut over accepted output once from final-stage inspection. Test distinct-key completion, exact replay, multiple dispositions and rework earnings. |
| **P1-3 Incomplete inventory lifecycle** | reserve_material serialized one same-material race. 005 rejects ineligible and excessive new lot claims. Existing legacy balance and release paths do not manage per-lot consumption or transfer and can leave claim semantics ambiguous; inventory movements lack a location transfer pair and lot reachability. | Unify lot balances and reservation releases atomically, govern all write paths and use canonical lock order. Race simultaneous lot claims, receipt edits, withdrawals against held stock and cross-location transfers. |
| **P1-4 Partial delivery bypass** | 005 order_item_deliveries checks positive quantity and acknowledgment date only. There is no cumulative cap, stock link, item balance or cancellation release. Existing SQLite dispatch differs. | Require finished-stock or final-QC provenance, cumulative dispatch/ack caps, immutable correction and order item status. Test two simultaneous partial deliveries, returns and cancellation with held resources. |
| **P1-5 Financial authority and reconciliation missing** | payments and payout_transactions both exist; no unified verified ledger, funding commitment, failed/uncertain state, acknowledgment, dispute or profit distribution cap. 004 payout_items permits earning, advance and profit without a funds ledger. | Define authoritative ledger and entitlement projections, reserve funds, reconcile externally verified evidence before retry, enforce available cash and approved distribution limits. Simulate write failure after confirmed external payment without sending money. |
| **P1-6 Outbox delivery and replay** | Event insertion creates an outbox row transactionally and duplicate event key fails. A second read returns the same pending event. No consumer claim, lease, retry/backoff or processed-event inbox. backend_pg routes do not emit these event rows. | Write mission-critical events in the business transaction, add claim/lease and consumer dedupe keyed by event and consumer, and test duplicate delivery after worker crash. |
| **P1-7 Global worker and assisted privacy** | A verified worker can Join only one SHG/day under concurrency. Coordinator-created links have no consent or identity proof record; daily confirmed minutes are not allocated by the existing window-based API. No private member/worker earnings access endpoint. | Tie cross-group linking to proof and recorded consent; expose Busy only as a boolean. Add daily capacity plus archived member access routes and test privacy on multiple groups and shared phones. |
| **P1-8 Approval evidence and policy application** | 004 freezes items and votes after approval. Before approval, eligible rows and votes can be inserted by an actor allowed by basic FK scope. No approval fingerprint binds evidence, policy or balance at execution. Percentage uses recorded votes, not a separately selected eligible-set denominator. | Agree approved quorum and evidence policies. Freeze eligible set before voting, bind verified approval to canonical proposal state, and deny unsupported policy choices. Test coordinator-only insertion, disputed and expired votes, modified eligibility and policy version changes. |
| **P2-1 Install, roles and authorization drift** | Alembic-only install on blank database rejects absent legacy SQL. Legacy users.role is trusted by login while shg_role_assignments is only backfilled. New groups/users can diverge from prior grants. ORM models cover only Shg id/name. | Ship reproducible bootstrap and non-superuser role setup; choose one source of role authority, exercise the read and write paths against migrated catalog in CI. |
| **P2-2 Procurement and manufacturing gaps** | 006 validates partial receipt quantity against a verified lot. Historical unit price and lot quantity can still diverge from policy and later edits. product_tasks has predecessor/active/passive fields, but no verified multi-stage scheduler or task-to-equipment rule. | Preserve authoritative receipt cost evidence and link capacity to versioned stages. Test changing verified receipt/lot, wrong-stage equipment reservations and passive processing dependencies. |
| **P3-1 Duplicate sources extend maintenance** | orders/order_items, production_events/new evidence, payments/new payouts, role fields, and operation requests/audit payloads coexist. Quotations and stakeholder contact fields remain partial. | Document read/write ownership in migrations and ADRs, use replay-safe bridges during a deliberate cutover, then retain historical tables on read-only paths. Add contract tests for each bridge. |

## Devil’s advocate results

| # | Expected | Observed and evidence |
| --- | --- | --- |
| 1 | Concurrent oversubscribed reservations leave exactly one winner. | **Pass for legacy same-material path.** Two sessions called reserve_material; one succeeded and one failed. No claim that multi-lot orchestration was tested. |
| 2 | Same verified worker gets one daily Join across two SHGs. | **Pass.** test_stage1_batches.py races two transactions; one Join and one busy conflict. |
| 3 | Final-line failure rolls back every commitment. | **Blocked by deliberate single-item guard.** Two-line draft direct confirmation rejected with P0001 before final-line execution. No last-item atomicity proof. |
| 4 | Payout without collective approval is rejected. | **Pass for new ledger path.** Existing payout test rejected preapproval, accepted partial payment only after a recorded vote, blocked excess, and permitted an exact reversal. |
| 5 | Legacy writer cannot bypass new requirements. | **Fail at database layer.** Synthetic same-SHG member advance was accepted by legacy payments without votes. No PostgreSQL legacy payout HTTP endpoint exists to replay; SQLite is a separate connection. |
| 6 | Duplicate work cannot credit production. | **Partial.** Same key rejected with 23505; same evidence under a fresh key accepted. Earnings effect was not executed. |
| 7 | Reinspection cannot count more than the parent’s rework. | **Pass for the staged quantity constraint.** Existing test uses two reinspection attempts and rejects the excess. End-to-end earnings dedupe remains unverified. |
| 8 | Previously assigned agreed rate cannot be edited. | **Fail.** Existing allocation pay_rate update was accepted without a change approval. No production data changed. |
| 9 | Adding resources invalidates recovery approval. | **Fail.** After a new lot and worker, passing the original fingerprint to legacy approval still resulted in approved. |
| 10 | Missing tenant context denies reads, including after pool reuse. | **Fail at database boundary.** Same-session synthetic role with SELECT grant read both SHGs with no tenant context. A→B request reuse over the deployed pool was not executed. |
| 11 | A successful external payment whose DB write fails is reconciled before retry. | **Missing.** No external transfer was sent and no end-to-end failure state exists. Current reference uniqueness is useful only after a transaction has been recorded. |
| 12 | Outbox event can be retried safely without reapplying its effects. | **Schema atomicity passed; consumer behavior missing.** Duplicate insert rejected, but pending event appeared in successive reads. Existing rollback test verifies event and outbox vanish together. |

## Missing coverage and priorities

1. **Before exposing broader workflows:** tenant grants/RLS, pooled A→B→no context, owner and privileged bypass, role authorization, legacy payout denial, immutable pay and stale recovery races.
2. **Before order/production cutover:** final-line rollback, multi-resource lock order, dual lot writers, location transfers, consumption/release races, equipment overlap with actual manufacturing dependencies, duplicate accepted output and partial dispatch caps.
3. **Before finance cutover:** verified hourly/daily/batch earnings, immutable evidence allocation, policy snapshots, vote evidence and eligibility, simultaneous payouts across all entitlements, partial and uncertain external recording, authorized reversals, disputes and cash-capped distribution.
4. **Before scalable recovery:** approved per-resource fingerprints, stale persistence, concurrent plans, atomic recovery actions, transaction-coupled events and idempotent consumer traces. Verify AI credentials cannot obtain a direct write route.
5. **Release rehearsal:** credential-safe active-backup restore, role checks, legacy bootstrap plus Alembic, strict migration behavior on populated new tables, CI and a browser exercise of the bounded demo with no actual transfers.

## Unresolved business decisions

- Verified worker identity, consent, shared or absent phones, timing and cancellation of future daily commitments.
- Vote quorum denominator, abstentions, eligibility snapshot time, assisted vote evidence, approval expiry and conflicts of interest.
- Rework compensation, hourly/daily evidence policy, rate change approvals and earning adjustments.
- Below-floor exception authority, inventory expiry and over-receipt policies, allocation of joint costs and supplier quotation freshness.
- Tax, recognition and reconciliation rules, opening balances, advance allocations, cash reserve and profit distribution eligibility/caps.
- Rights and retention for worker contact information and sanitized AI traces; buyer consent for deadline/pricing changes.

## Acceptance checklist

- [x] Inspect actual PostgreSQL 16 catalog and independently verify migration head.
- [x] Validate original row preservation and legacy regression on synthetic data.
- [x] Exercise a bounded existing single-item order and allocation.
- [x] Verify composite actor FKs, worker daily exclusivity and new payout cap.
- [ ] Reconcile active schema, grant strategy and authenticated deployment backup.
- [ ] Enforce tenant reads, scoped authorization and least-privilege writes.
- [ ] Eliminate legacy payout bypass and freeze accepted compensation.
- [ ] Prove final-item rollback, custody and dispatch lifecycle, and evidence replay safety.
- [ ] Validate full resource changes at recovery approval and transactional execution.
- [ ] Resolve required business policies and verify integrated API/client behavior.

No migrations, business code, active database records, credentials or external payments were changed for this audit. Disposable diagnostics were added separately.

## Executed suite results

- Backend suite: 27 passed, including the authenticated PostgreSQL single-item scenario and separate payout and worker races.
- Frontend suite: four passed. Browser deployment, live writes and active database privileges were not verified.
- Independent Alembic round trip and exact original-record comparison passed. Alembic-only installation on a blank database requires the documented legacy bootstrap, as tested.
- Synthetic diagnostic script: [audit_stage1_diagnostics.py](audit_stage1_diagnostics.py).

- Fresh installation through the v3.1 baseline, legacy SQL 001 and 002, and Alembic passed at yf20_006_configuration with 58 business tables.
- The active endpoint responded to a read-only connection attempt but required a password. No credentials were supplied and no active SQL executed.

## Post-audit remediation

The audit results above describe the pre-remediation baseline. See the [remediation record, regression evidence and current decisions](YuktiFlow-2.0-Stage-1-Remediation.md).
