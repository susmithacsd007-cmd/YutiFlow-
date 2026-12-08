# YuktiFlow 2.0 Stage 1 closure ER overlay

The prior physical diagram describes the original 58 business tables. Revisions 009–012 add two scoped business tables and two invoker views.

```mermaid
erDiagram
   MATERIAL_RESERVATIONS ||--o{ MATERIAL_LOT_COMMITMENTS : assigns
   MATERIAL_LOTS ||--o{ MATERIAL_LOT_COMMITMENTS : holds
   MATERIAL_LOT_COMMITMENTS ||--o{ MATERIAL_LOT_ACTIVITY : consumes_or_releases
   MATERIAL_LOT_ACTIVITY o|--o| INVENTORY_MOVEMENTS : posts
   USERS ||--o{ MATERIAL_LOT_ACTIVITY : records
   WORK_ALLOCATIONS ||--o{ ALLOCATION_COMPENSATION_PROPOSALS : retains_original_terms
   MEMBERS ||--o{ ALLOCATION_COMPENSATION_PROPOSALS : concerns
   USERS ||--o{ ALLOCATION_COMPENSATION_PROPOSALS : proposes
   VERIFIED_MEMBER_EARNINGS o|--o| PAYOUT_ITEMS : authorizes
   PAYOUT_ITEMS ||--o{ PAYOUT_TRANSACTIONS : reconciles
```

Lot activity retains a same-SHG composite relationship to reservation and lot. A release posts zero physical movements. A consume or damage event posts one matching negative ledger entry. A compensation proposal references the same allocation/member/SHG and stays inert. The verified entitlement view joins only approved payout transactions to matching earning and member and deducts exact reversals.

[Observed PostgreSQL DDL](postgresql-stage1-closure-verified.sql)

## Revisions 013–014

No entities or foreign keys changed. The [transaction ER and acceptance notes](YuktiFlow-2.0-Outstanding-Transactions.md) describe custody auditing and the atomic relationship between cancellation and closing reservations.
