# YuktiFlow SQLite prototype and integration

## Verification

The original yuktiflow.db was a healthy, empty SQLite v1 file with 23 tables. Its SHA-256 stayed unchanged. yuktiflow-v1.backup.db is a verified SQLite backup. Migration 002 was applied to a separate copy, yuktiflow-prototype.db. The seeded yuktiflow-demo.db is another copy, with two synthetic SHGs, 12 members, four variants, three orders, competing orders and a draft multi-line order, incoming cloth and a deadline-extension recovery candidate. The fixture coordinator's password is unusable.

The v2 schema has 27 tables. Use yuktiflow.sqlite.sql as the v1 baseline and apply sqlite_migrations/002_prototype.sql in order to a copy. Check PRAGMA user_version before applying the migration. Use sqlite3 -bail so failed migrations stop and roll back. For an existing populated file, take an SQLite online backup first and compare row counts and foreign-key checks on the migrated copy.

~~~mermaid
erDiagram
    SHGS ||--o{ MEMBERS : registers
    MEMBERS ||--o{ MEMBER_AVAILABILITY : offers
    MEMBER_AVAILABILITY ||--o{ WORK_ALLOCATIONS : bounds
    SHGS ||--o{ PRODUCTS : owns
    PRODUCTS ||--o{ PRODUCT_VARIANTS : offers
    PRODUCT_ATTRIBUTE_SETS o|--o{ PRODUCT_VARIANTS : describes
    PRODUCT_VARIANTS o|--o{ PRODUCT_VERSIONS : identifies
    PRODUCT_VERSIONS ||--o{ BOM_ITEMS : specifies
    PRODUCT_VERSIONS ||--o{ PRODUCT_TASKS : specifies
    PRODUCT_VERSIONS ||--o{ QUALITY_CHECKS : specifies
    SHGS ||--o{ ORDERS : owns
    ORDERS ||--|{ ORDER_ITEMS : contains
    PRODUCT_VERSIONS ||--o{ ORDER_ITEMS : fulfils
    ORDERS ||--o{ WORK_ALLOCATIONS : schedules
    ORDERS ||--o{ MATERIAL_RESERVATIONS : requests
    MATERIALS ||--o{ MATERIAL_LOTS : tracks
    WORK_ALLOCATIONS ||--o{ PRODUCTION_EVENTS : records
    ORDERS ||--o{ DISRUPTION_EVENTS : experiences
    ORDERS ||--o{ RECOVERY_PLANS : revises
    RECOVERY_PLANS ||--o{ RECOVERY_CANDIDATES : proposes
    SHGS ||--o{ OPERATION_REQUESTS : receipts
~~~

Migration 002 adds product_attribute_sets, product_variants, order_items and operation_requests. It adds members.work_mode, work_allocations.handover_due_at and product_versions.variant_id. Default variants and primary items are backfilled. Published versions remain immutable. The version number is still scoped to a product. Work allocation, reservation and production still use the existing order-level paths. Additional items remain draft-only.

Executed seven Python SQLite tests covering the migration backfill and historical rate, variant linkage, draft lines and tenant-paired foreign keys, no-phone home worker, resource capacity with concurrent independent connections, recovery staleness and replay, coordinator tenant check, atomic failure rollback, and repeatable seeding. SQLite CLI integrity and foreign-key checks passed. Reviewed the 11 legacy PostgreSQL tests as references. This run does not reproduce their time-aware reservation race, rework/void guarantees, or settlement behavior.

## FastAPI and frontend contract

Install SQLAlchemy in the backend environment. Construct the engine with sqlite_database.create_database_engine(path), pass database_session(engine) to FastAPI Depends, and use reflected_models(engine) for the current schema. The connection hook enables foreign keys and a 5-second busy timeout on every connection. Keep the active writable SQLite file on a local disk and outside cross-machine synchronization. The tested database uses rollback journaling. WAL remains an optional local deployment choice. Keep write transactions short. Return HTTP 503 with a short Retry-After when a write lock times out; replay consequential requests only with the same key and payload.

Use /api/v1, JSON fields in snake_case, and ISO 8601 UTC timestamps. Encode money amounts as decimal strings in the API. Derive SHG and actor IDs from authenticated context. Apply SHG predicates before lookup or mutation. The contract below is an integration reference; endpoints and authorization middleware are pending.

| Flow | Request fields | Response and current support |
| --- | --- | --- |
| Members and product setup | name, optional phone, work_mode; product name/category, variant attributes, manufacturing version | IDs, status and version. Validate reusable definitions and units in the service. Publish only a draft with final task and valid BOM/task configuration. |
| Order draft | customer_name, due_at, items with product_version_id, quantity, offered_unit_price and customisation_details | order_id, item IDs, status, current_version. Preserve primary line compatibility. |
| Quote and confirmation | order_id, expected_version, request_key, below_floor acknowledgment and reason | cost_snapshot, feasibility, order status and version. Only single-line orders are in mentor scope. A complete price-floor and lifecycle service is pending. |
| Allocation | order_id, member_id, task_id, availability_id, starts_at, ends_at, assigned_hours, assigned_qty, pay terms and optional handover_due_at | allocation_id and status. Use explicit time slots for all workers today. Availability bounds, overlaps and summed hours are checked in SQLite. |
| Recovery approval | plan_id, candidate_id, expected_version, confirmed=true, idempotency key | plan_id, candidate_id, order_version. The implemented coordinator function recomputes a tenant-wide fingerprint and atomically extends the deadline, records the approval and audit, and persists the replay receipt. Other actions require implementation. |
| Production and earnings | future batch/step ID, confirmed_at, actor, quantities, reason, request key; settlement revision and meeting evidence | Future stage and revision results. Existing production rows represent inspected output; staged reporting, member review, settlement and payout endpoints must stay disabled. |

Return a stable detail object containing code and message. Use 422 for malformed inputs, 403 for unauthorized actions, tenant-safe 404 for invisible resources and 409 for stale versions, capacity conflicts or idempotency payload mismatches. Use coordinator-assisted access for statements. Restrict Lyzr to authenticated SHG-scoped read/validation and draft simulation tools. Redact tool traces and sensitive member fields. Keep human approval and manual fallback in the app.

## Release gates

**December 5 — CONDITIONAL GO** for a locally hosted synthetic demo. Demonstrate variants, a single confirmed line, fixed slot allocation for a no-phone member, and the supported deadline-extension scenario. Additional lines can be shown in draft. Pricing and inventory feasibility automation are still incomplete; use pre-reviewed synthetic values and describe the scope accurately.

**December 13 — NO-GO** until multi-item confirmation and item-level scheduling/costing, shared stock reservation and movement limits, separate production/handover/inspection with safe rework, order transitions and price-floor confirmation, collective settlement and payment bounds are implemented and tested. Also pending are authenticated API integration tests, complete tenant checks on legacy references, recurring and flexible schedules, typed attribute validation, broader write idempotency, and full synthetic production and payout examples.

SQLAlchemy 2.0.58 smoke test passed for reflected member and order-item models, FastAPI session dependency construction, foreign-key enforcement and busy timeout. SQLAlchemy emitted reflection warnings for four expression indexes. SQLite retains and enforces those indexes, so the SQL migration remains the source of truth.
