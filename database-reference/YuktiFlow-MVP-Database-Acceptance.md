# YuktiFlow 2.0 database-only acceptance

**MVP schema freeze is still open.** This stage changed Alembic revisions and database tests only. The active database was not used. The current catalog adds five business tables to the revision 014 baseline.

[Verified SQL](postgresql-mvp-database-verified.sql) · [Implemented ER](YuktiFlow-MVP-Database-ERD.md) · [Data dictionary](YuktiFlow-MVP-Data-Dictionary.md) · [Future backend transaction contracts](YuktiFlow-Backend-Transaction-Requirements.md)

## Migration history

| Revision | Database content |
| --- | --- |
| Legacy baseline, 001 and 002 | Original catalog, variants, order items and tenant relationships. |
| 001–006 | Actor scope, inherited scope, workforce identity, stock and production evidence, finance foundations, equipment and settings. |
| 007–008 | Immutable compensation, report identity, legacy payout restriction, fail-closed legacy recovery, runtime RLS. |
| 009–012 | Lot claims/activity, draft lines, entitlement views, proposals and canonical recovery digest. |
| 013–014 | Restricted material activity, whole-lot custody and cancellation of unstarted orders. |
| yf20_015_cash_and_consent | Cash postings and commitments, exact reversals, and scoped immutable member consent evidence. This pending migration was present in the workspace at the start of this stage and was verified with the chain. |
| yf20_016_item_integrity | Required item/version/task foreign keys, original order item backfill, and locked delivery quantity and acknowledgment guard. Existing timestamps preserved. |
| yf20_017_cash_integrity | Explicit opening, available cash and approved obligations. A shared tenant lock coordinates expense commitments, postings and approved payouts after opening. |
| yf20_018_finished_stock | Final inspection provenance, unique finished lots, scoped stock claims, capped dispatch and release, and cancellation protection. |

## Module-wise database verification

A indicates remaining material database work. B indicates that the database can hold or constrain the records and the future service must execute the transaction contract.

| Module | Database evidence | Remaining |
| --- | --- | --- |
| 1. SHG, onboarding and Settings | Canonical SHG profile, optional onboarding draft and versioned settings history. | A: approved pre-tenant identity and answer ownership rules remain incomplete. B: drive branching, resume and authenticated settings edits. |
| 2. Workers and availability | Stable worker membership, nullable login, one global Join per worker/date and confirmed-window capacity. | A: obligation-aware release and daily effort linkage. B: verify identity/consent and coordinate updates. |
| 3. Stakeholders | Scoped buyer, supplier and support organization kinds, verified supplier-kind quotation and purchasing FKs. | A: buyer linkage on order and shared organization affiliations remain unimplemented where mandated. Contact retention and verification policy remain open. |
| 4. Manufacturing | Versioned variants, BOM, active/passive tasks and protected published definitions. New allocation task/version foreign keys use the actual order item. Equipment exclusion already exists. | A: approved generalized versioned compensation rules and stage-to-equipment requirements. B: publish new versions and schedule supported stages. |
| 5. Inventory and procurement | Lot receipt, verified eligibility, movement ledger, raw claims and custody. New finished lots require final accepted inspection, reserve against balance and cap dispatch. | A: split-lot lineage and corrective finished-stock returns. B: execute all required releases and movements under shared locks. |
| 6. Orders, feasibility and deliveries | Draft items, quote revisions, item-correct task links, raw and finished claims and dispatch protection. | A: proof of complete item commitments bound to active quote/version before dropping legacy multi-item guard. B: deterministic combined planning and atomic confirmation. |
| 7. Production and quality | Batches, reports, collection, reinspection ancestry and bounded outcomes. Final acceptance is a prerequisite for finished stock. | A: explicit corrected/voided staged evidence and mandatory quality-check result provenance. B: record evidence and project one accepted-output authority. |
| 8. Financial reconciliation | Precise numeric amounts, unique evidence within sources, receipt and expense postings, paid and owed amounts, exact reversals, explicit opening and serialized available-cash constraints. | A: cross-source external reference deduplication, verified treasury cutover and commitment cancellation/expiry. B: controlled evidence reconciliation and calculation. |
| 9. Earnings and adjustments | Verified earnings have accepted inspection evidence, immutable original terms, proposed correction and one linked active member consent. | A: adjustment posting with versioned approval authority, effective entitlement/payout cap integration and disputes. B: identity confirmation, policy-based posting and views. |
| 10. Collective payout | Versioned policy, scoped vote set, amount cap and partial payment/reversal; cash cap after opening. Legacy member posting remains blocked. | A: immutable pre-vote eligibility/fingerprint and external payment evidence cutover remain incomplete. B: approved evidence capture, privacy and reconciliation. |
| 11. Events, recovery and audit | Atomic event/outbox, immutable audit, typed disruption, canonical resource digest, and legacy recovery remains fail closed. | A: typed consent and execution evidence for replacement approval and consumer dedupe. B: calculate/revalidate recovery under a consistent lock boundary and apply it atomically. AI is outside this database stage. |

## Acceptance checklist

- [x] Inspected and replayed the original PostgreSQL schema and migration chain on isolated PostgreSQL 16.
- [x] Verified legacy values on upgrade from revision 014 and generated the current SQL, ER and dictionary from the migrated database.
- [x] Verified tenant context resets, restricted financial visibility, concurrent cash commitments and checked financial/stock records.
- [x] Preserved existing history and required forward recovery after new business records exist.
- [ ] Close database-level item confirmation, adjustment posting, receipt/obligation policies and recovery execution evidence as described above.
- [ ] Authenticate the active catalog and establish approved backup, restore and runtime credentials.

## Remaining policy decisions

Verified global identity and assisted consent, electorate closure/quorum and adjusted compensation authorization, obligation release, expense funding and allocation, receipts reconciliation and reference normalization, tax treatment and profit distribution. Existing synthetic fixture choices do not set these policies.

## Active deployment instructions

1. Keep the active PostgreSQL database unchanged until its authorized operator can verify version, database identity, extensions, role ownership, RLS and Alembic head through a read-only session.
2. Make a private custom-format backup with pg_dump using the local protected credential mechanism. Verify the archive with pg_restore --list and restore it under a **different name** on PostgreSQL 16. Keep backup data and credentials outside Git.
3. On the restored copy, compare legacy tables and financial obligations, rehearse the ordered Alembic upgrade and check preservation by counts and original field values. Re-run direct SQL tests under separate owner and restricted non-owner logins.
4. Check the runtime role has no owner, superuser or BYPASSRLS privileges. Do not grant anonymous onboarding, worker identity, cash or member consent table access to the coordinator role.
5. Only after explicit approval, confirmed prerequisites and tested recovery should a migration operator run Alembic on the active database. Use forward recovery after new operational or financial records exist. Never restore an older backup over new payments without a verified reconciliation.

## Readiness decisions

- **Database structure readiness — NO-GO for freeze.** Mandatory data relationships still need the A changes in the matrix.
- **Database integrity readiness — NO-GO for sign-off.** The delivered constraints are verified. The multi-item confirmation proof, adjustment authorization and recovery execution integrity gates remain open in the database design.
- **Active database deployment readiness — NO-GO.** Active authentication, privileges, backup and restore remain unverified. Unfinished backend, formula engines or Lyzr are not used as reasons for these verdicts.

## Executed database integrity tests

PostgreSQL 16.16 on the disposable instance. The direct SQL suite ran six tests and all passed. The tenant test switched to the non-owner runtime role on a reused connection and checked the tenant reset after commit. It did not exercise an application connection pool or independently authenticated runtime login.

| Direct test | Result |
|---|---|
| RLS on all 65 business tables, cross-SHG write prevention and private-table grants | Passed |
| Cash opening, receipts, partial expenses and reversals | Passed |
| Concurrent competing cash commitments, one accepted against shared funds | Passed |
| Linked worker consent and duplicate rejection | Passed |
| Dispatch without a claim rejected and composite allocation foreign keys present | Passed |
| Accepted production to finished stock, reservation, partial dispatch, release and acknowledgment | Passed |

The baseline plus legacy SQL and Alembic chain reached revision 018 on a fresh disposable database. A separate upgrade comparison matched every original column value in every row across the 60 business tables at revision 014. The active database was not used.

## Targeted follow-up through revision 020

The four targeted changes add evidence relationships and protect financial references. The baseline SQL, ER diagram and dictionary linked above describe revision 018. The [verified revision 020 SQL](postgresql-r020-targeted-verified.sql) is the current catalog export.

| Revision | Change |
| --- | --- |
| 019 | Private, unique per-SHG registry across cash entries, payout transactions and legacy payments. References are trimmed and compared case-insensitively. Existing collisions abort the upgrade. Voiding a record retains its reference. |
| 020 | Scoped item, quote and resource commitment proof. Compensation authorization references the member's recorded consent. Recovery evidence binds plan, candidate, author, fingerprint and idempotency key. Evidence remains private and append-only. |

| Classification | Remaining issues |
| --- | --- |
| Mandatory MVP database blockers | Multi-item confirmation still has a fail-closed guard. Current proof rows attest to individual commitments but do not prove all items are fully covered by current material and capacity commitments. Compensation authorization has a scoped consent and unique author record but lacks authoritative collective approval binding and an effective entitlement/payout-cap adjustment. Recovery evidence rejects a mismatched fingerprint and duplicate evidence but does not enforce the complete consent set or bind to an atomic application record. |
| Future backend implementation | Under shared resource locks, recalculate coverage and recovery feasibility, verify the human decision and record the actual changes, evidence and audit atomically. Resolve customer/expense/payout evidence at intake. Supply idempotency and forbid direct database approval via the ordinary runtime role. |
| Deployment blockers | Active credentials, existing reference collisions, runtime privileges, backup and restore rehearsal. The historical reference load deliberately fails on collision. Reconcile confirmed collisions before any active deployment; do not delete evidence to force the migration through. Verify deployment authentication independently of the disposable cluster. |
| Deferred production-grade improvements | Pre-tenant onboarding ownership, workforce release and daily effort refinements, buyer and shared organization enhancements, richer rate and equipment planning, split-lot and return lineage, staged evidence corrections, treasury cutover and obligation lifecycle, dispute lifecycle, pre-vote eligibility hardening and consumer deduplication remain previously listed enhancements. They were not re-audited, implemented, or counted as new freeze requirements in this targeted follow-up. |

**MVP schema-freeze verdict: NO-GO.** The mandatory enforcement gaps above remain. This verdict excludes future backend or AI work and production-grade enhancements.

PostgreSQL 16.16 results: 9 direct tests passed on a clean revision-018 clone upgraded to 020. Concurrent duplicate references across cash and legacy payments yielded one committed posting. The positive and negative tests covered quote-version linkage and recovery fingerprint or duplicate evidence, and verified linked consent and duplicate compensation authorization. A separate login inherited the restricted runtime group. Its session identity was independently verified, it had no superuser or RLS bypass privileges, it saw zero tenants without context, and it had no direct access to the evidence registry or proof inserts. Existing RLS context reuse tests also passed. All rows and values across the 65 original business tables matched on a separate upgrade clone. Current catalog: 69 business tables. The active database was untouched.

## Revision 021 responsibility boundary and provisional freeze

Revision 021 supersedes the revision 020 freeze verdict for the three workflows in scope. Current catalog: 70 business tables. The [verified revision 021 SQL](postgresql-r021-boundary-verified.sql) is the current export.

- Multi-item commitment proof uses the scoped quote, item, reservation and allocation relationships in revision 020. Source records retain their quantity bounds. A row proves the linked resource exists. Coverage of all items is a deterministic service decision made under locks before confirmation. The legacy confirmation guard remains active.
- Compensation authorization refers to immutable linked consent and, through its proposal, the original allocation agreement. The collective proposal names the adjustment before voting. The authorization guard checks approval, matching subject, chronology and the resolution reference. The existing per-item payout cap, row locks and available-cash rules remain in force. No entitlement has been posted by this migration.
- Recovery consent references the exact candidate, plan and SHG. Candidate contents are frozen after consent. An execution evidence row requires matching consent and an immutable business event with the correct actor, order, plan, candidate and fingerprint. Existing single-execution keys and the legacy recovery prohibition remain in force. Evidence is distinct from applying operational changes.

| Verdict | Decision |
| --- | --- |
| Structural readiness for backend development | GO. Provisional MVP schema freeze for development across the three targeted workflows. |
| Database integrity readiness | GO for new evidence writes with existing gates in place. The existing rows remain preserved. |
| Operational workflow readiness | BLOCKED. Keep multi-item confirmation and recovery execution disabled. Leave compensation posting unavailable until a tested service evaluates policy, records the adjustment and verifies the effective payout balance. |
| Active deployment readiness | NO-GO. Active privileges, backup and restore, historical reference collisions and evidence backfill must be checked before deployment. |

Existing revision 020 draft authorizations or execution evidence may lack the new links. The constraints compensation_adjustment_authorizations.ck21_authorization_collective and recovery_execution_evidence.ck21_execution_links are enforced on new writes and marked NOT VALID to preserve old rows. A pre-existing row could otherwise be mistaken for executable authorization. A future reader must require verified, populated links. Exercise this preflight on the active backup before deployment.

On PostgreSQL 16.16 all nine direct database tests passed on a fresh disposable clone. The separately isolated concurrent payout-cap regression passed: two payouts against a shared approved cap yielded one accepted and one blocked. Running that test after the cash race reused a tenant with an opening balance and failed during fixture setup; running it separately resolved the fixture conflict. Every original row value across the 69 revision 020 business tables matched after the upgrade. No active database changes were made.

## Final minimal cleanup review

The development baseline remains revision 021 with 70 business tables and provisional GO for backend development. No tables, columns, constraints, indexes, views, functions, triggers or migrations were removed. No active database changes were made.

| Class | Reviewed structures and reason |
| --- | --- |
| KEEP | Legacy payments and production events. Payments participates in evidence deduplication, cancellation and recovery fingerprints. Production events still feeds quantity and progress checks, supports rework, and has inventory movement references. The disposable copy contained one historical production event. |
| KEEP | Order header and line fields, inventory movements and material-lot activity, and the finance and approval evidence tables. Preserve the single-item compatibility path, the distinction between material activity and commitments, and the links used by verified security and accounting guards. |
| KEEP | Equipment and equipment reservations. Current recovery fingerprints include them and the existing resource-locking contract covers equipment. Product attribute sets also remain because variants reference them. |
| DEFER, retain | AI tool-call history and expanded onboarding and supplier quotation workflows. The disposable tables were empty, which does not establish active-database emptiness or safe removal. Keep their existing schema and migration history. |
| REMOVE | None. The reviewed overlap did not establish a safe, reversible removal without compatibility or historical risk. |

The disposable PostgreSQL 16.16 clone reached yf20_021_decision_boundary, had 70 business tables and passed all nine direct database tests. These cover restricted-role scope, stock and dispatch, financial concurrency and evidence uniqueness, order commitment links, compensation consent and recovery evidence. No cleanup migration was needed.

Historical evidence rule: compensation_adjustment_authorizations.ck21_authorization_collective and recovery_execution_evidence.ck21_execution_links are NOT VALID for old rows and enforce the new requirements on new writes. Future backend services must reject historical authorizations lacking a verified collective decision and execution records lacking verified consent or a matching execution event. Missing links must never authorize posting or justify treating recovery as executed.
