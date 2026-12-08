# YuktiFlow 2.0 corrected ER and authority map

Use the [physical ER derived from PostgreSQL](YuktiFlow-2.0-Implemented-ERD.md) with the [independently queried catalog](YuktiFlow-2.0-Catalog-Appendix.md). The diagrams below show verified relationships in smaller domain groups. Zero-or-one relationships include nullable FKs; uniqueness can reduce cardinality where documented in the catalog. Links labelled draft or candidate have database foundations without service cutover.

## Identity and commitments

- SHG → users, members, settings revisions and role assignments. A role assignment also references its same-SHG user. The current login reads users.role.
- Onboarding session → optional unique confirmed SHG and scoped confirming user. The pre-tenant draft is accessed by resume token once a service exists.
- Worker → many SHG memberships; local member → zero or one worker membership. Membership → daily participation. A unique partial worker/date constraint permits one Join globally; current allocations still reference member availability, not daily participation.
- Member → availability and skills; availability/member → allocations. Play out cross-order and cross-group concurrency separately.

## Orders, manufacturing and inventory

- SHG → products → variants → versions → BOM/tasks/checks. An order retains one legacy primary version and item; order items carry their own product version. Additional items are draft-only.
- SHG → materials → lots. A lot can have one location; a home location can reference one member. Movements reference the lot and optionally a scoped reservation, event and reversal source.
- Order item → material reservations → lot commitments; each commitment additionally references one lot of that same material and SHG. Raw stock remains a live calculation over lot plus legacy movements.
- Supplier → purchase orders/quotes; purchase → lines → verified receipts → unique received lot. Receipt quantity is evidence about a lot, not an additional stock movement.
- Order → versioned quote snapshots. Order item → delivery rows. Delivery does not currently reference verified finished stock.

## Evidence and earnings

- Order item/version → batch → report → physical collection → inspection. Reinspection references a prior inspection in the same batch and collection. Equipment bookings reference the batch and scoped equipment. Report references a scoped allocation.
- Legacy production_events remain independently attached to work allocations. The staged path has no database mirror to the legacy accepted-output views. Choose one path for each cutover cohort.
- Verified earnings reference member/allocation and one accepted inspection; a payout item optionally references one earning for the same member. Do not assume inspection quantity is independently converted into a validated monetary entitlement.

## Approval, recovery and outbox

- Financial policy version → payout proposal → payout items and eligible member set. One vote per eligible member. Approved item → many capped transactions; reversal → one original transaction. Legacy payments are a separate existing relation and can currently bypass proposal authorization.
- Order → disruption and recovery plan → candidates/resource snapshots. One disruption can optionally be referenced by a plan for the same order. There is no request-to-multiple-disruption or candidate-to-applied-action relationship.
- Business event → one outbox row. Audit history and tool trace remain separate. Event delivery replay is not guarded by a consumer inbox.

## Missing links that affect readiness

Operational confirmation ↔ locked quote/workforce/lot/equipment commitments; delivery ↔ saleable stock; daily Join ↔ actual allocated effort; approved payment ↔ authoritative ledger and eligible funds; recovery approval ↔ independently recomputed resource state. Resolve these links at the actual write boundaries.
```mermaid
erDiagram
    SHGS ||--o{ MEMBERS : owns
    MEMBERS ||--o| WORKER_MEMBERSHIPS : links
    WORKERS ||--o{ WORKER_MEMBERSHIPS : joins
    WORKER_MEMBERSHIPS ||--o{ WORKER_DAILY_PARTICIPATION : confirms
    MEMBERS ||--o{ MEMBER_AVAILABILITY : offers
    MEMBER_AVAILABILITY ||--o{ WORK_ALLOCATIONS : schedules
    ORDERS ||--o{ ORDER_ITEMS : contains
    ORDER_ITEMS ||--o{ WORK_ALLOCATIONS : allocates
    ORDER_ITEMS ||--o{ PRODUCTION_BATCHES : starts
    PRODUCTION_BATCHES ||--o{ PRODUCTION_REPORTS : reports
    PRODUCTION_REPORTS ||--o{ PRODUCTION_COLLECTIONS : receives
    PRODUCTION_COLLECTIONS ||--o{ PRODUCTION_INSPECTIONS : inspects
    PRODUCTION_INSPECTIONS ||--o{ VERIFIED_MEMBER_EARNINGS : supports
    ORDER_ITEMS ||--o{ MATERIAL_RESERVATIONS : reserves
    MATERIAL_RESERVATIONS ||--o{ MATERIAL_LOT_COMMITMENTS : splits
    MATERIAL_LOTS ||--o{ MATERIAL_LOT_COMMITMENTS : holds
    ORDERS ||--o{ PAYMENTS : legacy
    FINANCIAL_POLICIES ||--o{ PAYOUT_PROPOSALS : governs
    PAYOUT_PROPOSALS ||--o{ PAYOUT_ITEMS : approves
    VERIFIED_MEMBER_EARNINGS o|--o| PAYOUT_ITEMS : claimed_by
    PAYOUT_ITEMS ||--o{ PAYOUT_TRANSACTIONS : records
    ORDERS ||--o{ RECOVERY_PLANS : considers
    RECOVERY_PLANS ||--o{ RECOVERY_CANDIDATES : compares
    RECOVERY_PLANS ||--o{ RECOVERY_RESOURCE_SNAPSHOTS : captures
    BUSINESS_EVENTS ||--|| BUSINESS_EVENT_OUTBOX : enqueues
```
