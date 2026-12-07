# YuktiFlow 2.0 Stage 1 integrity audit

Sources reviewed include the consolidated design review, the December 4 PostgreSQL schema and legacy migrations 001 and 002, the Stage 10 SQLite schema, and the supplied mathematical reference and tests. PostgreSQL 16.16 was verified on a disposable instance restored from the export. The active database was not authenticated or changed. The PostgreSQL API currently supports single-item order confirmation and allocation. SQLite is a separate demonstration with later production and settlement tables.

## Table classification

| Existing PostgreSQL tables | Decision | Impact |
| --- | --- | --- |
| shgs, users | MODIFY | Preserve IDs. Review roles and onboarding before replacing the current coordinator role and process-local sessions. |
| members, member_skills, member_availability | MODIFY | Preserve phone-free access and existing capacity checks. Cross-SHG commitments require verified worker identity. |
| products, product_attribute_sets, product_variants | KEEP | Reuse existing options, variants, SKU and tenant relationships. |
| product_versions | MODIFY | Added same-SHG publisher protection. Preserve published profiles and accepted compensation. |
| bom_items, product_tasks, quality_checks | KEEP | Reuse definitions and guards. Add equipment and scheduling rules after validating requirements. |
| materials | KEEP | Reuse material identity and stock units. |
| material_lots, material_reservations | MODIFY | Added same-SHG verifier and creator keys. Expiry, purchasing and lot-scoped commitments remain open. |
| inventory_movements | MODIFY | Keep the append-only ledger. Review tenant scope across related records and actors. |
| orders, order_items | MODIFY | Added same-SHG confirmer and settler keys. Legacy primary line and additional draft-only items remain. |
| work_allocations, production_events | MODIFY | Keep capacity and rate records. Separate reports, collection and inspection remain open in PostgreSQL. |
| payments | MODIFY | Added same-SHG recorder and reversal actor keys. Collective approval is a separate gate. |
| disruption_events | KEEP | Legacy migration 002 already scopes references and actors. |
| recovery_plans, recovery_candidates | MODIFY | Preserve history. Approval needs complete resource fingerprints and revalidation. |
| audit_events | MODIFY | Added same-SHG actor constraint with existing append-only history. |
| ai_tool_calls | KEEP | Retain existing tool audit while specifying authorization and retention. |

**ADD after relationship review:** verified worker links, daily commitments, staged production evidence and one reviewed payout model. **DEFER:** unapproved stakeholder design, equipment, procurement and finished goods, intraday ledger and AI event processing. **DEPRECATE:** no tables in this revision.

## Revision yf20_001_actor_tenant

This first Alembic revision requires a verified legacy schema through migration 002. It adds eight validated composite foreign keys pairing existing actor columns with the record’s SHG. Nullable actors retain their semantics. Existing keys remain. There are no business-table additions, column changes, backfills, API changes or frontend changes.

## Implemented ER changes

| Record | Relationship to Users |
| --- | --- |
| Audit event | Optional actor in the same SHG |
| Material lot | Optional verifier in the same SHG |
| Material reservation | Optional creator in the same SHG |
| Order | Optional confirmer and settler, independently scoped to the same SHG |
| Payment | Optional recorder and reversal actor, independently scoped to the same SHG |
| Product version | Optional publisher in the same SHG |

Each relation is many records to zero or one user. Each uses a foreign key from the existing actor column and shg_id to users(id, shg_id). Parent-derived SHG relationships on availability, inventory movements, production events and recovery plans need further design.

## Migration and recovery

1. Obtain a fresh private custom-format backup of the PostgreSQL 16 target. Restore to an isolated database and check legacy migration 002 and current Alembic state.
2. Point DATABASE_URL at the restored copy using the existing masked terminal procedure. Run python -m alembic upgrade head. The migration validates history and aborts atomically on a violation or lock timeout. Reconcile any historic cross-SHG actors against authoritative evidence before retrying.
3. Run the isolated tests and check row preservation before considering shared deployment.
4. The tested downgrade to base removes the eight added constraints and preserves original tables and constraints. Prefer a corrective migration once later changes depend on those constraints.

## Open gates

Stage 1 remains partial. Before completing it, verify the live catalog and resolve tenant integrity for parent-derived links, the canonical membership identity, item-level commitments, production evidence and the payout approval relationship. The review leaves quorum, phone policy, availability release, rework compensation, pricing exceptions, tax and distribution eligibility open. The new actor constraints do not authorize payouts, AI writes or cross-SHG access.

## Executed verification

- PostgreSQL 16.16 baseline single-item order flow passed before the revision. The checked-in seed’s fixed-date work window and disabled demo login prevented the original run. The isolated test replay enabled only the synthetic coordinator and shifted future commitments while leaving verified stock on hand.
- PostgreSQL backend suite passed 19 of 19 after migration, including three new integrity tests. Legacy SQL regressions 001 and 002 also passed on fresh isolated fixtures. The historical 11-case schema suite was unavailable in this checkout.
- Upgrade, downgrade and re-upgrade preserved identical row counts and row-content hashes across all 26 business tables. An intentionally cross-SHG historical payment blocked validation and rolled back the entire migration.
- The four existing frontend regression tests passed. No frontend source changed.
- The verified post-revision schema is in [postgresql-stage1-verified.sql](postgresql-stage1-verified.sql). The new Alembic metadata table records migration state. The business table count stays at 26.

## Follow-up implementation through revision yf20_006_configuration

The catalog now contains 58 business tables. The 26 legacy business tables retain their identifiers and original values. This follow-up adds 32 tables and extends existing tenant, settings, stock, production and financial structures. The [catalog-generated ER diagram and table comparison](YuktiFlow-2.0-Implemented-ERD.md) and [verified schema export](postgresql-stage1-batches-verified.sql) supersede the earlier ER summary for these revisions.

| Revision | Database changes | Integration boundary |
| --- | --- | --- |
| 002 identity | Tenant columns and validated composite foreign keys on availability, production events, inventory movements, plans and candidates. Legacy inserts derive SHG from the parent. Role and settings-history backfills. Hashed onboarding resume tokens, verified cross-group worker links and exclusive daily Join. | Existing roles remain in use. Onboarding question selection, verified cross-group identity proof, Busy read API and daily allocation cutover are pending. No automatic worker merge. |
| 003 operations | Stakeholders, supplier quotes, stock locations, expiry and QC fields, purchase lines and receipts, lot commitments, order quote revisions, production batches, reports, collection and inspection with rework ancestry. | Order confirmation is still single-item. New evidence is separate from the legacy inspected-event workflow. |
| 004 governance | Financial policy versions, accepted-inspection earnings provenance, collective payout proposals, eligibility, vote snapshots, capped cash/UPI transactions and exact reversal records. Atomic business-event outbox. | Existing finance APIs are not switched over. No default approval policy, payment gateway or AI service access was enabled. Threshold fraction uses recorded votes; minimum voters is explicit. Confirm the desired eligible-member quorum and assisted vote evidence policy before deployment. |
| 005 resources | Verified, unexpired lot checks and capped claims, protection against consuming reserved stock, equipment booking exclusion, item delivery rows, operation keys and recovery resource snapshots. | Lot claims do not yet implement per-claim consumption/release. Delivery acknowledgment caps, atomic multi-item orchestration, idempotency payload comparison and full stale fingerprints are pending. |
| 006 configuration | Canonical SHG changes automatically append an immutable versioned snapshot. Buyer/support records cannot be used as suppliers. Partial receipts copy quantity from a verified lot and enforce the purchase limit. | Authorized settings write API, actual actor linkage for legacy settings updates and verified price-history service are pending. |

### Verified checks

- PostgreSQL 16, disposable synthetic fixtures. The migration chain upgraded, downgraded and re-upgraded on a schema-only development clone containing preserved legacy synthetic records and no new business records. The test compared original column values for every legacy row across all 26 tables.
- The full backend suite includes the existing authenticated single-item order flow and tests for scoped actors, simultaneous Join, staged evidence, rework, stock eligibility, committed quantity bounds, partial receipts, policy-gated payouts, reversals and outbox rollback. The legacy 002 SQL regression also passed on the identity revision.
- Later revisions add business tables. Downgrade is safe only on an untouched disposable copy. Once new business records exist, take a backup and use a reviewed forward-recovery migration to preserve them.

### Remaining acceptance gates

Stage 1 remains open. Complete database read isolation requires least-privilege roles and a verified row-level access design for pooled connections. Keep the current single-item guard until every order line and its required workforce, inventory and equipment can commit in one transaction. Scope open work includes finished-good reservations, partial delivery caps and buyer acknowledgment, daily capacity integration, verified hourly/batch/daily earnings and disputes, blocking all legacy payout paths before any payout cutover, and resource-wide recovery revalidation. The financial ledger, available-cash policies and adjustment approvals still need a reviewed contract.

Explicitly unresolved policies include verified worker identity and release of future availability, quorum and attestation, rework compensation, pricing exceptions, tax, eligibility and cash limits for profit sharing. No new endpoint or frontend operation was enabled. The active database was not used for these revisions.

Final verification passed 26 backend tests together, four frontend tests, and an additional two-connection payout test. In the payout race only one of two attempts to pay 60 against an approved balance of 100 succeeded.
