# Stage 1 critical remediation

Stage 1 remains open. Revisions yf20_007_evidence and yf20_008_runtime_scope extend the existing chain without adding business tables. The active database was not modified.

| Original audit finding | Implemented correction | Regression evidence and remaining work |
| --- | --- | --- |
| P0-1 unscoped tenant reads | RLS on all 58 business tables, parent-derived predicates, invoker balance views and dedicated yukti_runtime grants. FastAPI sets a transaction-local scope after server-side session authentication. Global worker and financial tables remain inaccessible to the current runtime role. | Direct role test checks A→B→no context on the same connection and denial of cross-SHG updates. FastAPI test authenticates two SHGs. The current coordinator backend is trusted to set the GUC. This is not an impersonation boundary against a party holding the runtime SQL password. Active privileges need verification. Private member earnings still require a member authorization model. |
| P0-2 legacy member payment | Legacy member inserts, changes and deletes are rejected. Existing records and customer transactions remain intact. New PostgreSQL payouts remain subject to the 004 collective approval and balance controls and are not granted to the coordinator role. | Legacy advance and payment attempts rejected. Existing tests cover new preapproval denial, concurrency, partial payment and reversal. A verified funds ledger and external reconciliation remain open. |
| P0-4 mutable agreed rates | Legacy allocation terms including basis, compensation, assigned quantity and hours, and consent fields are frozen. History is retained; deletion is rejected. | Direct SQL edits and deletes rejected. No new correction API exists. Policy-version association and separately audited adjustment/reconsent workflow remain open. No term backfill is fabricated. |
| P0-3 caller-supplied stale fingerprint | Legacy approvals that reach the approval transition are rejected by a trigger and execution privilege is revoked for the runtime path. No replacement approval was enabled. | Regression changes available resources and resubmits the historical fingerprint. Approval and candidate state remain unchanged. Canonical resource fingerprint, HTTP 409 and atomic action application remain open. |
| P1-2 duplicate production evidence | Staged reports require a stable SHG-scoped business event key. Allocation lock enforces remaining quantity. Complete mode records the remaining quantity; separate partial events may use equal quantities. New staged and legacy evidence may not both accrue on an allocation. | Repeat with a different HTTP key fails by event identity, two legitimate partials pass, excess fails, concurrent complete reports produce one winner, and collection/reinspection tests still pass. New production API and independent proof of final output, correction and downstream earnings remain open. |

## Schema and backfill

No new business entities or foreign-key relationships are introduced, so the existing catalog ER diagram continues to describe the 58 tables. See [ER overlay](YuktiFlow-2.0-Remediation-ER.md) and the [observed PostgreSQL 16 schema](postgresql-stage1-remediation-verified.sql).

The production report backfill assigns a stable legacy-prefixed key from the existing row ID. The prefix is reserved for migrations. Old quantities, timestamps and identities are preserved. For scope, parent-derived links reuse existing primary and tenant foreign keys. The current private backend alone may use the restricted application login; its configured scope is derived from the authenticated session and rechecked against the scoped users row. Migration owners and superusers retain administrative access. They are not runtime identities.

## Deployment and forward recovery

Provision a distinct non-owner, non-superuser login that inherits only yukti_runtime, with credentials supplied through the existing local secret mechanism. A private restricted SQL login is a deployment prerequisite. The migration defines a group role and database grants and does not provision a password. The default PostgreSQL owner login is for migrations and verification only.

Apply only on an authenticated, backed-up database after verifying inheritance and table ownership using a disposable restored copy. A bootstrap install loads the legacy baseline and SQL 001 and 002 before Alembic. Revisions 007 and 008 intentionally require forward recovery. Rehearse backup restoration for an aborted deployment. A reviewed corrective migration is necessary after production evidence or authorization changes exist. Never restore an older backup over a database with newer financial records without reconciliation.

## Remaining gates

- **P0:** Active least-privilege role, ownership and grants remain unverified. Legacy stale recovery is closed to new approvals, but canonical fingerprints, current constraints, consents and atomic recovery still need implementation. Financial balances and payout reconciliation remain incomplete.
- **P1:** Atomic multi-item confirmation, full lot consumption and release, production and delivery cutover, finished-stock dispatch caps, daily equipment/workforce integration, rate adjustments and private member endpoints. Event outbox insert is atomic; consumers and operation-level payload replay are unfinished.
- **P2/P3:** Remaining task/equipment and procurement history behavior, ORM/model coverage, role assignment cutover, and duplicate legacy/new sources of truth.
- **Policy blocked:** Verified worker consent, quorum and evidence, rework/daily pay, available treasury funds, and profit distribution policy. No new default policies were introduced.
- **Deferred prototype scope:** Multi-item, production mutations through new tables, banking and external settlement, and recovery approval. Existing authenticated single-item pricing, confirmation, allocation and disruption reporting remain the bounded synthetic MVP.

## Acceptance checklist

- [x] Disposable migrations, cross-SHG authorization and session reset.
- [x] Legacy member payout and historical compensation guard tests.
- [x] Stable report identity, cumulative cap and concurrent completion regressions.
- [x] Fail-closed recovery transition regression.
- [ ] Canonical stale recovery rejection and legitimate atomic recovery.
- [ ] Full multi-item, inventory, equipment, and financial reconciliation tests.
- [ ] Active read-only verification and backup restore rehearsal.

**Schema readiness:** NO-GO for Stage 1 closure. **Backend integration:** GO only for the existing bounded synthetic single-item flow. **Active deployment:** NO-GO. **Hackathon:** GO for the verified bounded synthetic flow using the restricted runtime identity.

## Executed verification

- PostgreSQL 16.16. 32 backend tests and four frontend tests passed. The order-flow integration test also passed independently while connected as a dedicated non-owner, non-superuser, non-BYPASSRLS runtime login.
- Fresh legacy bootstrap plus Alembic upgraded to yf20_008_runtime_scope and produced 58 protected business tables. Upgrade of a seeded yf20_006_configuration copy preserved all original column values across 58 tables. The final export was generated from the disposable schema with the tightened runtime grants.
- Test fixtures use explicitly labelled synthetic approval thresholds and credentials. No operational policy was chosen for the active database.
- Deployment authentication was not supplied. No active migration or data write ran.

## Follow-up revisions

See [Stage 1 closure work through revision 012](YuktiFlow-2.0-Stage-1-Closure-Work.md) for the latest verification and remaining gates.
