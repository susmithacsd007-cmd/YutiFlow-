# YuktiFlow PostgreSQL migration plan

Stage 1 uses the v3.1 reference schema in Downloads. Compare the live schema with that baseline and test against a restored backup before deployment. This stage keeps the legacy order columns and write paths while introducing the item model. Run with psql's ON_ERROR_STOP enabled. On error the migration transaction rolls back. After commit, restore a verified pre-migration backup only through a recovery plan that accounts for writes since the backup. There is no data-dropping down migration.

~~~mermaid
erDiagram
    SHGS ||--o{ PRODUCTS : owns
    SHGS ||--o{ MEMBERS : registers
    USERS o|--o| MEMBERS : optional_account
    ORDERS ||--o{ DISRUPTION_EVENTS : experiences
    MEMBERS o|--o{ DISRUPTION_EVENTS : affects
    MATERIALS ||--o{ MATERIAL_LOTS : contains
    MATERIALS o|--o{ DISRUPTION_EVENTS : affects
    MATERIAL_LOTS o|--o{ DISRUPTION_EVENTS : affects
    SHGS ||--o{ PRODUCT_ATTRIBUTE_SETS : owns
    PRODUCTS ||--|{ PRODUCT_VARIANTS : offers
    PRODUCT_ATTRIBUTE_SETS o|--o{ PRODUCT_VARIANTS : configures
    PRODUCT_VARIANTS ||--o{ PRODUCT_VERSIONS : identifies
    PRODUCT_VERSIONS ||--o{ BOM_ITEMS : specifies
    PRODUCT_VERSIONS ||--o{ PRODUCT_TASKS : specifies
    PRODUCT_VERSIONS ||--o{ QUALITY_CHECKS : specifies
    SHGS ||--o{ ORDERS : owns
    ORDERS ||--|{ ORDER_ITEMS : contains
    PRODUCT_VERSIONS ||--o{ ORDER_ITEMS : manufactures
    ORDER_ITEMS ||--o{ WORK_ALLOCATIONS : schedules
    ORDER_ITEMS ||--o{ MATERIAL_RESERVATIONS : reserves
    WORK_ALLOCATIONS ||--o{ PRODUCTION_EVENTS : records
~~~

## Stage 1

- Backfills one default variant per product and one legacy line per order. Existing version, order, allocation, and reservation IDs stay stable. Historical manufacturing content and timestamps stay intact.
- Enforces tenant-consistent links, case-insensitive supplied SKUs per SHG, version numbering per variant, positive item quantities, and JSON container types. Existing published-version immutability, reservation procedures, and booking exclusions still apply.
- Stores additional items in drafts. The compatibility guards reject promoting a draft with additional items and reject allocating or reserving those lines. Item accepted output is based on non-voided events for the final task.

## Backend cutover

1. Implement versioned reusable attribute definitions and validation for text, numbers, quantities with units, dropdowns, Booleans, and allowed combinations. Decide how definitions and variant attributes are snapshotted for confirmed items. Verify manufacturing-affecting customisation against an explicitly approved published version.
2. Move order APIs and calculations onto order_items. Sum line quotes and item costs for the header. Replace the allocation guard's order-version check with an item-version check. Keep global booking and capacity rules. Extend reservation commands with item identity and idempotency while retaining material-level locking and time-aware stock checks.
3. Keep inventory movements and production events linked via reservations and allocations. Validate that consumption and rework correspond to the same item where applicable. Record partial deliveries and item cancellations as approved, audited actions. Guard delivered quantities against accepted output and lock settled items against edits.
4. Keep disruption events, recovery plans, payments, audit events, and AI tool calls at order scope unless an action needs a targeted item reference. Recompute recovery fingerprints over affected lines and shared stock and labour. Keep approval idempotent and settle from recorded item-level progress and agreed pay. Verify authorisation and collective payout rules against the actual backend.
5. Add a tenant-scoped intake record for source, external key, extracted requirements, verification status, and coordinator confirmation. Provide review and matching services using published manufacturing data. Add downstream shipment and API tests before removing the draft-only cutover guards or retiring legacy fields.

The attribute-set JSON fields provide storage. Attribute and combination validation, intake, partial delivery, item cancellation, item-aware financial calculations, and production cutover remain pending.
