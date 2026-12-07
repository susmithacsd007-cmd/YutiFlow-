# YuktiFlow 2.0 implemented PostgreSQL ERD

Generated from a migrated PostgreSQL 16 catalog. Includes existing and new foreign keys. Parent optionality is derived from column nullability. The detailed SQL remains authoritative for child-side uniqueness and additional scope rules.

58 business tables, 4 views and 165 foreign keys. Alembic metadata is excluded.

```mermaid
erDiagram
    orders o|--o{ ai_tool_calls : "ai_tool_calls_order_id_shg_id_fkey"
    orders o|--o{ audit_events : "audit_events_order_id_shg_id_fkey"
    shgs ||--o{ audit_events : "audit_events_shg_id_fkey"
    users o|--o{ audit_events : "audit_events_actor_id_fkey"
    users o|--o{ audit_events : "fk_audit_actor_tenant"
    materials ||--o{ bom_items : "bom_items_material_id_shg_id_fkey"
    product_versions ||--o{ bom_items : "bom_items_product_version_id_shg_id_fkey"
    business_events ||--o{ business_event_outbox : "business_event_outbox_event_id_shg_id_fkey"
    orders o|--o{ business_events : "business_events_order_id_shg_id_fkey"
    shgs ||--o{ business_events : "business_events_shg_id_fkey"
    users o|--o{ business_events : "business_events_actor_id_shg_id_fkey"
    material_lots o|--o{ disruption_events : "disruption_events_affected_lot_id_fkey"
    material_lots o|--o{ disruption_events : "fk_disruption_lot_material"
    material_lots o|--o{ disruption_events : "fk_disruption_lot_tenant"
    materials o|--o{ disruption_events : "disruption_events_affected_material_id_fkey"
    materials o|--o{ disruption_events : "fk_disruption_material_tenant"
    members o|--o{ disruption_events : "disruption_events_affected_member_id_fkey"
    members o|--o{ disruption_events : "fk_disruption_member_tenant"
    orders ||--o{ disruption_events : "disruption_events_order_id_fkey"
    orders ||--o{ disruption_events : "fk_disruption_order_tenant"
    users o|--o{ disruption_events : "disruption_events_confirmed_by_fkey"
    users o|--o{ disruption_events : "disruption_events_entered_by_fkey"
    users o|--o{ disruption_events : "fk_disruption_confirmed_by_tenant"
    users o|--o{ disruption_events : "fk_disruption_entered_by_tenant"
    shgs ||--o{ equipment : "equipment_shg_id_fkey"
    stock_locations ||--o{ equipment : "equipment_location_id_shg_id_fkey"
    equipment ||--o{ equipment_reservations : "equipment_reservations_equipment_id_shg_id_fkey"
    production_batches ||--o{ equipment_reservations : "equipment_reservations_batch_id_order_item_id_product_vers_fkey"
    shgs ||--o{ financial_policies : "financial_policies_shg_id_fkey"
    users ||--o{ financial_policies : "financial_policies_created_by_shg_id_fkey"
    inventory_movements o|--o{ inventory_movements : "fk20_inventory_movements_reverses_id"
    inventory_movements o|--o{ inventory_movements : "inventory_movements_reverses_id_fkey"
    material_lots ||--o{ inventory_movements : "fk20_inventory_movements_parent"
    material_lots ||--o{ inventory_movements : "inventory_movements_lot_id_fkey"
    material_reservations o|--o{ inventory_movements : "fk20_inventory_movements_reservation_id"
    material_reservations o|--o{ inventory_movements : "inventory_movements_reservation_id_fkey"
    production_events o|--o{ inventory_movements : "fk20_inventory_movements_production_event_id"
    production_events o|--o{ inventory_movements : "inventory_movements_production_event_id_fkey"
    users o|--o{ inventory_movements : "fk20_inventory_movements_created_by"
    users o|--o{ inventory_movements : "inventory_movements_created_by_fkey"
    material_lots ||--o{ material_lot_commitments : "material_lot_commitments_lot_id_material_id_shg_id_fkey"
    material_reservations ||--o{ material_lot_commitments : "material_lot_commitments_reservation_id_material_id_shg_id_fkey"
    materials ||--o{ material_lots : "fk_lot_material_tenant"
    materials ||--o{ material_lots : "material_lots_material_id_fkey"
    stock_locations o|--o{ material_lots : "fk20_lot_location"
    users o|--o{ material_lots : "fk_lot_verifier_tenant"
    users o|--o{ material_lots : "material_lots_verified_by_fkey"
    material_lots o|--o{ material_reservations : "material_reservations_lot_id_material_id_fkey"
    materials ||--o{ material_reservations : "material_reservations_material_id_shg_id_fkey"
    order_items ||--o{ material_reservations : "fk_reservation_order_item"
    orders ||--o{ material_reservations : "material_reservations_order_id_shg_id_fkey"
    users o|--o{ material_reservations : "fk_reservation_creator_tenant"
    users o|--o{ material_reservations : "material_reservations_created_by_fkey"
    shgs ||--o{ materials : "materials_shg_id_fkey"
    members ||--o{ member_availability : "fk20_member_availability_parent"
    members ||--o{ member_availability : "member_availability_member_id_fkey"
    users o|--o{ member_availability : "fk20_member_availability_confirmed_by"
    users o|--o{ member_availability : "member_availability_confirmed_by_fkey"
    members ||--o{ member_skills : "member_skills_member_id_fkey"
    shgs ||--o{ members : "members_shg_id_fkey"
    users o|--o{ members : "fk_member_user_tenant"
    shgs o|--o{ onboarding_sessions : "onboarding_sessions_shg_id_fkey"
    users o|--o{ onboarding_sessions : "onboarding_sessions_confirmed_by_shg_id_fkey"
    users ||--o{ operation_requests : "operation_requests_actor_id_shg_id_fkey"
    order_items ||--o{ order_item_deliveries : "order_item_deliveries_order_item_id_order_id_shg_id_fkey"
    users ||--o{ order_item_deliveries : "order_item_deliveries_dispatched_by_shg_id_fkey"
    orders ||--o{ order_items : "order_items_order_id_shg_id_fkey"
    product_versions ||--o{ order_items : "order_items_product_version_id_shg_id_fkey"
    orders ||--o{ order_quote_revisions : "order_quote_revisions_order_id_shg_id_fkey"
    users ||--o{ order_quote_revisions : "order_quote_revisions_created_by_shg_id_fkey"
    product_versions ||--o{ orders : "orders_product_version_id_shg_id_fkey"
    shgs ||--o{ orders : "orders_shg_id_fkey"
    users o|--o{ orders : "fk_order_confirmer_tenant"
    users o|--o{ orders : "fk_order_settler_tenant"
    users o|--o{ orders : "orders_confirmed_by_fkey"
    users o|--o{ orders : "orders_settled_by_fkey"
    members o|--o{ payments : "payments_member_id_shg_id_fkey"
    orders ||--o{ payments : "payments_order_id_shg_id_fkey"
    users o|--o{ payments : "fk_payment_recorder_tenant"
    users o|--o{ payments : "fk_payment_voider_tenant"
    users o|--o{ payments : "payments_recorded_by_fkey"
    users o|--o{ payments : "payments_voided_by_fkey"
    members ||--o{ payout_eligible_members : "payout_eligible_members_member_id_shg_id_fkey"
    payout_proposals ||--o{ payout_eligible_members : "payout_eligible_members_proposal_id_shg_id_fkey"
    members ||--o{ payout_items : "payout_items_member_id_shg_id_fkey"
    payout_proposals ||--o{ payout_items : "payout_items_proposal_id_shg_id_fkey"
    verified_member_earnings o|--o{ payout_items : "payout_items_earning_id_shg_id_member_id_fkey"
    financial_policies ||--o{ payout_proposals : "payout_proposals_shg_id_policy_version_fkey"
    users ||--o{ payout_proposals : "payout_proposals_proposed_by_shg_id_fkey"
    payout_items ||--o{ payout_transactions : "payout_transactions_payout_item_id_shg_id_fkey"
    payout_transactions o|--o{ payout_transactions : "payout_transactions_reverses_id_payout_item_id_shg_id_fkey"
    users ||--o{ payout_transactions : "payout_transactions_recorded_by_shg_id_fkey"
    payout_eligible_members ||--o{ payout_votes : "payout_votes_proposal_id_member_id_shg_id_fkey"
    users ||--o{ payout_votes : "payout_votes_recorded_by_shg_id_fkey"
    materials ||--o{ procurement_lines : "procurement_lines_material_id_shg_id_fkey"
    procurement_orders ||--o{ procurement_lines : "procurement_lines_purchase_id_shg_id_fkey"
    stakeholders o|--o{ procurement_orders : "fk20_purchase_supplier_kind"
    stakeholders ||--o{ procurement_orders : "procurement_orders_supplier_id_shg_id_fkey"
    material_lots ||--o{ procurement_receipts : "procurement_receipts_lot_id_material_id_shg_id_fkey"
    procurement_lines ||--o{ procurement_receipts : "procurement_receipts_purchase_line_id_material_id_shg_id_fkey"
    users ||--o{ procurement_receipts : "procurement_receipts_verified_by_shg_id_fkey"
    shgs ||--o{ product_attribute_sets : "product_attribute_sets_shg_id_fkey"
    product_tasks o|--o{ product_tasks : "product_tasks_predecessor_id_product_version_id_fkey"
    product_versions ||--o{ product_tasks : "product_tasks_product_version_id_fkey"
    product_attribute_sets o|--o{ product_variants : "product_variants_attribute_set_id_shg_id_fkey"
    products ||--o{ product_variants : "product_variants_product_id_shg_id_fkey"
    product_variants ||--o{ product_versions : "fk_pv_variant"
    products ||--o{ product_versions : "product_versions_product_id_shg_id_fkey"
    users o|--o{ product_versions : "fk_version_publisher_tenant"
    users o|--o{ product_versions : "product_versions_published_by_fkey"
    order_items ||--o{ production_batches : "production_batches_order_item_id_product_version_id_shg_id_fkey"
    production_reports ||--o{ production_collections : "production_collections_report_id_batch_id_shg_id_fkey"
    users ||--o{ production_collections : "production_collections_collected_by_shg_id_fkey"
    production_events o|--o{ production_events : "fk20_production_events_rework_of_id"
    production_events o|--o{ production_events : "production_events_rework_of_id_fkey"
    users o|--o{ production_events : "fk20_production_events_recorded_by"
    users o|--o{ production_events : "fk20_production_events_voided_by"
    users o|--o{ production_events : "production_events_recorded_by_fkey"
    users o|--o{ production_events : "production_events_voided_by_fkey"
    work_allocations ||--o{ production_events : "fk20_production_events_parent"
    work_allocations ||--o{ production_events : "production_events_allocation_id_fkey"
    production_collections ||--o{ production_inspections : "production_inspections_collection_id_batch_id_shg_id_fkey"
    production_inspections o|--o{ production_inspections : "production_inspections_reinspection_of_id_batch_id_shg_id_fkey"
    users ||--o{ production_inspections : "production_inspections_inspected_by_shg_id_fkey"
    production_batches ||--o{ production_reports : "production_reports_batch_id_order_item_id_product_version__fkey"
    users ||--o{ production_reports : "production_reports_reported_by_shg_id_fkey"
    work_allocations ||--o{ production_reports : "production_reports_allocation_id_order_item_id_shg_id_fkey"
    shgs ||--o{ products : "products_shg_id_fkey"
    product_tasks o|--o{ quality_checks : "quality_checks_rework_task_id_product_version_id_fkey"
    product_versions ||--o{ quality_checks : "quality_checks_product_version_id_fkey"
    recovery_plans ||--o{ recovery_candidates : "fk20_recovery_candidates_parent"
    recovery_plans ||--o{ recovery_candidates : "recovery_candidates_plan_id_fkey"
    disruption_events o|--o{ recovery_plans : "fk20_recovery_plans_disruption_id"
    disruption_events o|--o{ recovery_plans : "recovery_plans_disruption_id_order_id_fkey"
    orders ||--o{ recovery_plans : "fk20_recovery_plans_parent"
    orders ||--o{ recovery_plans : "recovery_plans_order_id_fkey"
    users o|--o{ recovery_plans : "fk20_recovery_plans_approved_by"
    users o|--o{ recovery_plans : "fk20_recovery_plans_created_by"
    users o|--o{ recovery_plans : "recovery_plans_approved_by_fkey"
    users o|--o{ recovery_plans : "recovery_plans_created_by_fkey"
    recovery_plans ||--o{ recovery_resource_snapshots : "recovery_resource_snapshots_plan_id_shg_id_fkey"
    users ||--o{ shg_role_assignments : "shg_role_assignments_user_id_shg_id_fkey"
    shgs ||--o{ shg_settings_revisions : "shg_settings_revisions_shg_id_fkey"
    users o|--o{ shg_settings_revisions : "shg_settings_revisions_actor_id_shg_id_fkey"
    shgs ||--o{ stakeholders : "stakeholders_shg_id_fkey"
    members o|--o{ stock_locations : "stock_locations_member_id_shg_id_fkey"
    shgs ||--o{ stock_locations : "stock_locations_shg_id_fkey"
    materials ||--o{ supplier_material_quotes : "supplier_material_quotes_material_id_shg_id_fkey"
    stakeholders o|--o{ supplier_material_quotes : "fk20_quote_supplier_kind"
    stakeholders ||--o{ supplier_material_quotes : "supplier_material_quotes_supplier_id_shg_id_fkey"
    shgs ||--o{ users : "users_shg_id_fkey"
    members ||--o{ verified_member_earnings : "verified_member_earnings_member_id_shg_id_fkey"
    production_inspections ||--o{ verified_member_earnings : "verified_member_earnings_evidence_inspection_id_shg_id_fkey"
    users ||--o{ verified_member_earnings : "verified_member_earnings_verified_by_shg_id_fkey"
    work_allocations ||--o{ verified_member_earnings : "verified_member_earnings_allocation_id_member_id_shg_id_fkey"
    member_availability ||--o{ work_allocations : "work_allocations_availability_id_member_id_fkey"
    members ||--o{ work_allocations : "work_allocations_member_id_shg_id_fkey"
    order_items ||--o{ work_allocations : "fk_allocation_order_item"
    orders ||--o{ work_allocations : "work_allocations_order_id_shg_id_fkey"
    product_tasks ||--o{ work_allocations : "work_allocations_task_id_fkey"
    users ||--o{ worker_daily_participation : "worker_daily_participation_recorded_by_shg_id_fkey"
    worker_memberships ||--o{ worker_daily_participation : "worker_daily_participation_worker_id_shg_id_member_id_fkey"
    members ||--o{ worker_memberships : "worker_memberships_member_id_shg_id_fkey"
    users ||--o{ worker_memberships : "worker_memberships_verified_by_shg_id_fkey"
    workers ||--o{ worker_memberships : "worker_memberships_worker_id_fkey"
```

## Table-wise comparison

| Table | Change | New columns | Added foreign keys |
| --- | --- | --- | --- |
| ai_tool_calls | KEEP | — | — |
| audit_events | MODIFY | — | fk_audit_actor_tenant |
| bom_items | KEEP | — | — |
| business_event_outbox | ADD | event_id, shg_id, published_at, attempts | business_event_outbox_event_id_shg_id_fkey |
| business_events | ADD | id, shg_id, event_type, occurred_at, order_id, actor_id, deduplication_key, payload | business_events_order_id_shg_id_fkey, business_events_shg_id_fkey, business_events_actor_id_shg_id_fkey |
| disruption_events | KEEP | — | — |
| equipment | ADD | id, shg_id, location_id, name | equipment_shg_id_fkey, equipment_location_id_shg_id_fkey |
| equipment_reservations | ADD | id, shg_id, equipment_id, batch_id, order_item_id, product_version_id, starts_at, ends_at, cancelled_at | equipment_reservations_equipment_id_shg_id_fkey, equipment_reservations_batch_id_order_item_id_product_vers_fkey |
| financial_policies | ADD | shg_id, version, pricing_method, profit_target, minimum_voters, minimum_yes_fraction, created_by, created_at | financial_policies_shg_id_fkey, financial_policies_created_by_shg_id_fkey |
| inventory_movements | MODIFY | shg_id | fk20_inventory_movements_reverses_id, fk20_inventory_movements_parent, fk20_inventory_movements_reservation_id, fk20_inventory_movements_production_event_id, fk20_inventory_movements_created_by |
| material_lot_commitments | ADD | shg_id, reservation_id, material_id, lot_id, quantity, recorded_at | material_lot_commitments_lot_id_material_id_shg_id_fkey, material_lot_commitments_reservation_id_material_id_shg_id_fkey |
| material_lots | MODIFY | location_id, expires_at, quality_status | fk20_lot_location, fk_lot_verifier_tenant |
| material_reservations | MODIFY | — | fk_reservation_creator_tenant |
| materials | KEEP | — | — |
| member_availability | MODIFY | shg_id | fk20_member_availability_parent, fk20_member_availability_confirmed_by |
| member_skills | KEEP | — | — |
| members | KEEP | — | — |
| onboarding_sessions | ADD | id, resume_token_hash, questionnaire_version, answers, revision, language, expires_at, created_at, confirmed_at, shg_id, confirmed_by | onboarding_sessions_shg_id_fkey, onboarding_sessions_confirmed_by_shg_id_fkey |
| operation_requests | ADD | shg_id, actor_id, operation, request_key, payload_hash, response, created_at | operation_requests_actor_id_shg_id_fkey |
| order_item_deliveries | ADD | id, shg_id, order_id, order_item_id, quantity, dispatched_at, acknowledged_at, dispatched_by | order_item_deliveries_order_item_id_order_id_shg_id_fkey, order_item_deliveries_dispatched_by_shg_id_fkey |
| order_items | KEEP | — | — |
| order_quote_revisions | ADD | shg_id, order_id, revision, order_version, snapshot, created_by, created_at | order_quote_revisions_order_id_shg_id_fkey, order_quote_revisions_created_by_shg_id_fkey |
| orders | MODIFY | — | fk_order_confirmer_tenant, fk_order_settler_tenant |
| payments | MODIFY | — | fk_payment_recorder_tenant, fk_payment_voider_tenant |
| payout_eligible_members | ADD | proposal_id, shg_id, member_id | payout_eligible_members_member_id_shg_id_fkey, payout_eligible_members_proposal_id_shg_id_fkey |
| payout_items | ADD | id, shg_id, proposal_id, member_id, earning_id, kind, amount | payout_items_member_id_shg_id_fkey, payout_items_proposal_id_shg_id_fkey, payout_items_earning_id_shg_id_member_id_fkey |
| payout_proposals | ADD | id, shg_id, policy_version, proposed_by, proposed_at, approved_at, resolution_reference | payout_proposals_shg_id_policy_version_fkey, payout_proposals_proposed_by_shg_id_fkey |
| payout_transactions | ADD | id, shg_id, payout_item_id, amount, method, external_reference, recorded_by, occurred_at, idempotency_key, payload_hash, reverses_id | payout_transactions_payout_item_id_shg_id_fkey, payout_transactions_reverses_id_payout_item_id_shg_id_fkey, payout_transactions_recorded_by_shg_id_fkey |
| payout_votes | ADD | proposal_id, shg_id, member_id, approves, recorded_by, recorded_at, source | payout_votes_proposal_id_member_id_shg_id_fkey, payout_votes_recorded_by_shg_id_fkey |
| procurement_lines | ADD | id, shg_id, purchase_id, material_id, quantity, unit_price, expected_at | procurement_lines_material_id_shg_id_fkey, procurement_lines_purchase_id_shg_id_fkey |
| procurement_orders | ADD | id, shg_id, supplier_id, reference, created_at, supplier_kind | fk20_purchase_supplier_kind, procurement_orders_supplier_id_shg_id_fkey |
| procurement_receipts | ADD | id, shg_id, purchase_line_id, material_id, lot_id, verified_by, verified_at, received_quantity | procurement_receipts_lot_id_material_id_shg_id_fkey, procurement_receipts_purchase_line_id_material_id_shg_id_fkey, procurement_receipts_verified_by_shg_id_fkey |
| product_attribute_sets | KEEP | — | — |
| product_tasks | KEEP | — | — |
| product_variants | KEEP | — | — |
| product_versions | MODIFY | — | fk_version_publisher_tenant |
| production_batches | ADD | id, shg_id, order_item_id, product_version_id, reference, created_at | production_batches_order_item_id_product_version_id_shg_id_fkey |
| production_collections | ADD | id, shg_id, report_id, batch_id, quantity, collected_by, collected_at | production_collections_report_id_batch_id_shg_id_fkey, production_collections_collected_by_shg_id_fkey |
| production_events | MODIFY | shg_id | fk20_production_events_rework_of_id, fk20_production_events_recorded_by, fk20_production_events_voided_by, fk20_production_events_parent |
| production_inspections | ADD | id, shg_id, collection_id, batch_id, reinspection_of_id, accepted, rejected, rework, inspected_by, inspected_at, reason | production_inspections_collection_id_batch_id_shg_id_fkey, production_inspections_reinspection_of_id_batch_id_shg_id_fkey, production_inspections_inspected_by_shg_id_fkey |
| production_reports | ADD | id, shg_id, batch_id, order_item_id, product_version_id, allocation_id, reported_by, reported_at, quantity, idempotency_key, payload_hash | production_reports_batch_id_order_item_id_product_version__fkey, production_reports_reported_by_shg_id_fkey, production_reports_allocation_id_order_item_id_shg_id_fkey |
| products | KEEP | — | — |
| quality_checks | KEEP | — | — |
| recovery_candidates | MODIFY | shg_id | fk20_recovery_candidates_parent |
| recovery_plans | MODIFY | shg_id | fk20_recovery_plans_disruption_id, fk20_recovery_plans_parent, fk20_recovery_plans_approved_by, fk20_recovery_plans_created_by |
| recovery_resource_snapshots | ADD | plan_id, shg_id, resource_type, resource_key, state_hash | recovery_resource_snapshots_plan_id_shg_id_fkey |
| shg_role_assignments | ADD | shg_id, user_id, role, granted_at | shg_role_assignments_user_id_shg_id_fkey |
| shg_settings_revisions | ADD | shg_id, revision, snapshot, actor_id, recorded_at | shg_settings_revisions_shg_id_fkey, shg_settings_revisions_actor_id_shg_id_fkey |
| shgs | MODIFY | settings_revision | — |
| stakeholders | ADD | id, shg_id, kind, name, archived_at | stakeholders_shg_id_fkey |
| stock_locations | ADD | id, shg_id, name, kind, member_id | stock_locations_member_id_shg_id_fkey, stock_locations_shg_id_fkey |
| supplier_material_quotes | ADD | id, shg_id, supplier_id, material_id, quoted_at, lead_minutes, unit_price, minimum_quantity, pack_quantity, supplier_kind | supplier_material_quotes_material_id_shg_id_fkey, fk20_quote_supplier_kind, supplier_material_quotes_supplier_id_shg_id_fkey |
| users | KEEP | — | — |
| verified_member_earnings | ADD | id, shg_id, member_id, allocation_id, evidence_inspection_id, compensation_snapshot, amount, verified_at, verified_by, idempotency_key | verified_member_earnings_member_id_shg_id_fkey, verified_member_earnings_evidence_inspection_id_shg_id_fkey, verified_member_earnings_verified_by_shg_id_fkey, verified_member_earnings_allocation_id_member_id_shg_id_fkey |
| work_allocations | KEEP | — | — |
| worker_daily_participation | ADD | worker_id, shg_id, member_id, work_date, state, confirmed_minutes, recorded_by, recorded_at | worker_daily_participation_recorded_by_shg_id_fkey, worker_daily_participation_worker_id_shg_id_member_id_fkey |
| worker_memberships | ADD | worker_id, shg_id, member_id, verified_by, verified_at | worker_memberships_member_id_shg_id_fkey, worker_memberships_verified_by_shg_id_fkey, worker_memberships_worker_id_fkey |
| workers | ADD | id, created_at | — |

## Foreign key definitions

- `ai_tool_calls.ai_tool_calls_order_id_shg_id_fkey` — `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)`
- `audit_events.audit_events_order_id_shg_id_fkey` — `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)`
- `audit_events.audit_events_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `audit_events.audit_events_actor_id_fkey` — `FOREIGN KEY (actor_id) REFERENCES users(id)`
- `audit_events.fk_audit_actor_tenant` — `FOREIGN KEY (actor_id, shg_id) REFERENCES users(id, shg_id)`
- `bom_items.bom_items_material_id_shg_id_fkey` — `FOREIGN KEY (material_id, shg_id) REFERENCES materials(id, shg_id)`
- `bom_items.bom_items_product_version_id_shg_id_fkey` — `FOREIGN KEY (product_version_id, shg_id) REFERENCES product_versions(id, shg_id)`
- `business_event_outbox.business_event_outbox_event_id_shg_id_fkey` — `FOREIGN KEY (event_id, shg_id) REFERENCES business_events(id, shg_id)`
- `business_events.business_events_order_id_shg_id_fkey` — `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)`
- `business_events.business_events_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `business_events.business_events_actor_id_shg_id_fkey` — `FOREIGN KEY (actor_id, shg_id) REFERENCES users(id, shg_id)`
- `disruption_events.disruption_events_affected_lot_id_fkey` — `FOREIGN KEY (affected_lot_id) REFERENCES material_lots(id)`
- `disruption_events.fk_disruption_lot_material` — `FOREIGN KEY (affected_lot_id, affected_material_id) REFERENCES material_lots(id, material_id)`
- `disruption_events.fk_disruption_lot_tenant` — `FOREIGN KEY (affected_lot_id, shg_id) REFERENCES material_lots(id, shg_id)`
- `disruption_events.disruption_events_affected_material_id_fkey` — `FOREIGN KEY (affected_material_id) REFERENCES materials(id)`
- `disruption_events.fk_disruption_material_tenant` — `FOREIGN KEY (affected_material_id, shg_id) REFERENCES materials(id, shg_id)`
- `disruption_events.disruption_events_affected_member_id_fkey` — `FOREIGN KEY (affected_member_id) REFERENCES members(id)`
- `disruption_events.fk_disruption_member_tenant` — `FOREIGN KEY (affected_member_id, shg_id) REFERENCES members(id, shg_id)`
- `disruption_events.disruption_events_order_id_fkey` — `FOREIGN KEY (order_id) REFERENCES orders(id)`
- `disruption_events.fk_disruption_order_tenant` — `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)`
- `disruption_events.disruption_events_confirmed_by_fkey` — `FOREIGN KEY (confirmed_by) REFERENCES users(id)`
- `disruption_events.disruption_events_entered_by_fkey` — `FOREIGN KEY (entered_by) REFERENCES users(id)`
- `disruption_events.fk_disruption_confirmed_by_tenant` — `FOREIGN KEY (confirmed_by, shg_id) REFERENCES users(id, shg_id)`
- `disruption_events.fk_disruption_entered_by_tenant` — `FOREIGN KEY (entered_by, shg_id) REFERENCES users(id, shg_id)`
- `equipment.equipment_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `equipment.equipment_location_id_shg_id_fkey` — `FOREIGN KEY (location_id, shg_id) REFERENCES stock_locations(id, shg_id)`
- `equipment_reservations.equipment_reservations_equipment_id_shg_id_fkey` — `FOREIGN KEY (equipment_id, shg_id) REFERENCES equipment(id, shg_id)`
- `equipment_reservations.equipment_reservations_batch_id_order_item_id_product_vers_fkey` — `FOREIGN KEY (batch_id, order_item_id, product_version_id, shg_id) REFERENCES production_batches(id, order_item_id, product_version_id, shg_id)`
- `financial_policies.financial_policies_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `financial_policies.financial_policies_created_by_shg_id_fkey` — `FOREIGN KEY (created_by, shg_id) REFERENCES users(id, shg_id)`
- `inventory_movements.fk20_inventory_movements_reverses_id` — `FOREIGN KEY (reverses_id, shg_id) REFERENCES inventory_movements(id, shg_id)`
- `inventory_movements.inventory_movements_reverses_id_fkey` — `FOREIGN KEY (reverses_id) REFERENCES inventory_movements(id)`
- `inventory_movements.fk20_inventory_movements_parent` — `FOREIGN KEY (lot_id, shg_id) REFERENCES material_lots(id, shg_id)`
- `inventory_movements.inventory_movements_lot_id_fkey` — `FOREIGN KEY (lot_id) REFERENCES material_lots(id)`
- `inventory_movements.fk20_inventory_movements_reservation_id` — `FOREIGN KEY (reservation_id, shg_id) REFERENCES material_reservations(id, shg_id)`
- `inventory_movements.inventory_movements_reservation_id_fkey` — `FOREIGN KEY (reservation_id) REFERENCES material_reservations(id)`
- `inventory_movements.fk20_inventory_movements_production_event_id` — `FOREIGN KEY (production_event_id, shg_id) REFERENCES production_events(id, shg_id)`
- `inventory_movements.inventory_movements_production_event_id_fkey` — `FOREIGN KEY (production_event_id) REFERENCES production_events(id)`
- `inventory_movements.fk20_inventory_movements_created_by` — `FOREIGN KEY (created_by, shg_id) REFERENCES users(id, shg_id)`
- `inventory_movements.inventory_movements_created_by_fkey` — `FOREIGN KEY (created_by) REFERENCES users(id)`
- `material_lot_commitments.material_lot_commitments_lot_id_material_id_shg_id_fkey` — `FOREIGN KEY (lot_id, material_id, shg_id) REFERENCES material_lots(id, material_id, shg_id)`
- `material_lot_commitments.material_lot_commitments_reservation_id_material_id_shg_id_fkey` — `FOREIGN KEY (reservation_id, material_id, shg_id) REFERENCES material_reservations(id, material_id, shg_id)`
- `material_lots.fk_lot_material_tenant` — `FOREIGN KEY (material_id, shg_id) REFERENCES materials(id, shg_id)`
- `material_lots.material_lots_material_id_fkey` — `FOREIGN KEY (material_id) REFERENCES materials(id)`
- `material_lots.fk20_lot_location` — `FOREIGN KEY (location_id, shg_id) REFERENCES stock_locations(id, shg_id)`
- `material_lots.fk_lot_verifier_tenant` — `FOREIGN KEY (verified_by, shg_id) REFERENCES users(id, shg_id)`
- `material_lots.material_lots_verified_by_fkey` — `FOREIGN KEY (verified_by) REFERENCES users(id)`
- `material_reservations.material_reservations_lot_id_material_id_fkey` — `FOREIGN KEY (lot_id, material_id) REFERENCES material_lots(id, material_id)`
- `material_reservations.material_reservations_material_id_shg_id_fkey` — `FOREIGN KEY (material_id, shg_id) REFERENCES materials(id, shg_id)`
- `material_reservations.fk_reservation_order_item` — `FOREIGN KEY (order_item_id, order_id, shg_id) REFERENCES order_items(id, order_id, shg_id)`
- `material_reservations.material_reservations_order_id_shg_id_fkey` — `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)`
- `material_reservations.fk_reservation_creator_tenant` — `FOREIGN KEY (created_by, shg_id) REFERENCES users(id, shg_id)`
- `material_reservations.material_reservations_created_by_fkey` — `FOREIGN KEY (created_by) REFERENCES users(id)`
- `materials.materials_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `member_availability.fk20_member_availability_parent` — `FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id)`
- `member_availability.member_availability_member_id_fkey` — `FOREIGN KEY (member_id) REFERENCES members(id)`
- `member_availability.fk20_member_availability_confirmed_by` — `FOREIGN KEY (confirmed_by, shg_id) REFERENCES users(id, shg_id)`
- `member_availability.member_availability_confirmed_by_fkey` — `FOREIGN KEY (confirmed_by) REFERENCES users(id)`
- `member_skills.member_skills_member_id_fkey` — `FOREIGN KEY (member_id) REFERENCES members(id)`
- `members.members_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `members.fk_member_user_tenant` — `FOREIGN KEY (user_id, shg_id) REFERENCES users(id, shg_id)`
- `onboarding_sessions.onboarding_sessions_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `onboarding_sessions.onboarding_sessions_confirmed_by_shg_id_fkey` — `FOREIGN KEY (confirmed_by, shg_id) REFERENCES users(id, shg_id)`
- `operation_requests.operation_requests_actor_id_shg_id_fkey` — `FOREIGN KEY (actor_id, shg_id) REFERENCES users(id, shg_id)`
- `order_item_deliveries.order_item_deliveries_order_item_id_order_id_shg_id_fkey` — `FOREIGN KEY (order_item_id, order_id, shg_id) REFERENCES order_items(id, order_id, shg_id)`
- `order_item_deliveries.order_item_deliveries_dispatched_by_shg_id_fkey` — `FOREIGN KEY (dispatched_by, shg_id) REFERENCES users(id, shg_id)`
- `order_items.order_items_order_id_shg_id_fkey` — `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)`
- `order_items.order_items_product_version_id_shg_id_fkey` — `FOREIGN KEY (product_version_id, shg_id) REFERENCES product_versions(id, shg_id)`
- `order_quote_revisions.order_quote_revisions_order_id_shg_id_fkey` — `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)`
- `order_quote_revisions.order_quote_revisions_created_by_shg_id_fkey` — `FOREIGN KEY (created_by, shg_id) REFERENCES users(id, shg_id)`
- `orders.orders_product_version_id_shg_id_fkey` — `FOREIGN KEY (product_version_id, shg_id) REFERENCES product_versions(id, shg_id)`
- `orders.orders_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `orders.fk_order_confirmer_tenant` — `FOREIGN KEY (confirmed_by, shg_id) REFERENCES users(id, shg_id)`
- `orders.fk_order_settler_tenant` — `FOREIGN KEY (settled_by, shg_id) REFERENCES users(id, shg_id)`
- `orders.orders_confirmed_by_fkey` — `FOREIGN KEY (confirmed_by) REFERENCES users(id)`
- `orders.orders_settled_by_fkey` — `FOREIGN KEY (settled_by) REFERENCES users(id)`
- `payments.payments_member_id_shg_id_fkey` — `FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id)`
- `payments.payments_order_id_shg_id_fkey` — `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)`
- `payments.fk_payment_recorder_tenant` — `FOREIGN KEY (recorded_by, shg_id) REFERENCES users(id, shg_id)`
- `payments.fk_payment_voider_tenant` — `FOREIGN KEY (voided_by, shg_id) REFERENCES users(id, shg_id)`
- `payments.payments_recorded_by_fkey` — `FOREIGN KEY (recorded_by) REFERENCES users(id)`
- `payments.payments_voided_by_fkey` — `FOREIGN KEY (voided_by) REFERENCES users(id)`
- `payout_eligible_members.payout_eligible_members_member_id_shg_id_fkey` — `FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id)`
- `payout_eligible_members.payout_eligible_members_proposal_id_shg_id_fkey` — `FOREIGN KEY (proposal_id, shg_id) REFERENCES payout_proposals(id, shg_id)`
- `payout_items.payout_items_member_id_shg_id_fkey` — `FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id)`
- `payout_items.payout_items_proposal_id_shg_id_fkey` — `FOREIGN KEY (proposal_id, shg_id) REFERENCES payout_proposals(id, shg_id)`
- `payout_items.payout_items_earning_id_shg_id_member_id_fkey` — `FOREIGN KEY (earning_id, shg_id, member_id) REFERENCES verified_member_earnings(id, shg_id, member_id)`
- `payout_proposals.payout_proposals_shg_id_policy_version_fkey` — `FOREIGN KEY (shg_id, policy_version) REFERENCES financial_policies(shg_id, version)`
- `payout_proposals.payout_proposals_proposed_by_shg_id_fkey` — `FOREIGN KEY (proposed_by, shg_id) REFERENCES users(id, shg_id)`
- `payout_transactions.payout_transactions_payout_item_id_shg_id_fkey` — `FOREIGN KEY (payout_item_id, shg_id) REFERENCES payout_items(id, shg_id)`
- `payout_transactions.payout_transactions_reverses_id_payout_item_id_shg_id_fkey` — `FOREIGN KEY (reverses_id, payout_item_id, shg_id) REFERENCES payout_transactions(id, payout_item_id, shg_id)`
- `payout_transactions.payout_transactions_recorded_by_shg_id_fkey` — `FOREIGN KEY (recorded_by, shg_id) REFERENCES users(id, shg_id)`
- `payout_votes.payout_votes_proposal_id_member_id_shg_id_fkey` — `FOREIGN KEY (proposal_id, member_id, shg_id) REFERENCES payout_eligible_members(proposal_id, member_id, shg_id)`
- `payout_votes.payout_votes_recorded_by_shg_id_fkey` — `FOREIGN KEY (recorded_by, shg_id) REFERENCES users(id, shg_id)`
- `procurement_lines.procurement_lines_material_id_shg_id_fkey` — `FOREIGN KEY (material_id, shg_id) REFERENCES materials(id, shg_id)`
- `procurement_lines.procurement_lines_purchase_id_shg_id_fkey` — `FOREIGN KEY (purchase_id, shg_id) REFERENCES procurement_orders(id, shg_id)`
- `procurement_orders.fk20_purchase_supplier_kind` — `FOREIGN KEY (supplier_id, shg_id, supplier_kind) REFERENCES stakeholders(id, shg_id, kind)`
- `procurement_orders.procurement_orders_supplier_id_shg_id_fkey` — `FOREIGN KEY (supplier_id, shg_id) REFERENCES stakeholders(id, shg_id)`
- `procurement_receipts.procurement_receipts_lot_id_material_id_shg_id_fkey` — `FOREIGN KEY (lot_id, material_id, shg_id) REFERENCES material_lots(id, material_id, shg_id)`
- `procurement_receipts.procurement_receipts_purchase_line_id_material_id_shg_id_fkey` — `FOREIGN KEY (purchase_line_id, material_id, shg_id) REFERENCES procurement_lines(id, material_id, shg_id)`
- `procurement_receipts.procurement_receipts_verified_by_shg_id_fkey` — `FOREIGN KEY (verified_by, shg_id) REFERENCES users(id, shg_id)`
- `product_attribute_sets.product_attribute_sets_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `product_tasks.product_tasks_predecessor_id_product_version_id_fkey` — `FOREIGN KEY (predecessor_id, product_version_id) REFERENCES product_tasks(id, product_version_id)`
- `product_tasks.product_tasks_product_version_id_fkey` — `FOREIGN KEY (product_version_id) REFERENCES product_versions(id)`
- `product_variants.product_variants_attribute_set_id_shg_id_fkey` — `FOREIGN KEY (attribute_set_id, shg_id) REFERENCES product_attribute_sets(id, shg_id)`
- `product_variants.product_variants_product_id_shg_id_fkey` — `FOREIGN KEY (product_id, shg_id) REFERENCES products(id, shg_id)`
- `product_versions.fk_pv_variant` — `FOREIGN KEY (variant_id, product_id, shg_id) REFERENCES product_variants(id, product_id, shg_id)`
- `product_versions.product_versions_product_id_shg_id_fkey` — `FOREIGN KEY (product_id, shg_id) REFERENCES products(id, shg_id)`
- `product_versions.fk_version_publisher_tenant` — `FOREIGN KEY (published_by, shg_id) REFERENCES users(id, shg_id)`
- `product_versions.product_versions_published_by_fkey` — `FOREIGN KEY (published_by) REFERENCES users(id)`
- `production_batches.production_batches_order_item_id_product_version_id_shg_id_fkey` — `FOREIGN KEY (order_item_id, product_version_id, shg_id) REFERENCES order_items(id, product_version_id, shg_id)`
- `production_collections.production_collections_report_id_batch_id_shg_id_fkey` — `FOREIGN KEY (report_id, batch_id, shg_id) REFERENCES production_reports(id, batch_id, shg_id)`
- `production_collections.production_collections_collected_by_shg_id_fkey` — `FOREIGN KEY (collected_by, shg_id) REFERENCES users(id, shg_id)`
- `production_events.fk20_production_events_rework_of_id` — `FOREIGN KEY (rework_of_id, shg_id) REFERENCES production_events(id, shg_id)`
- `production_events.production_events_rework_of_id_fkey` — `FOREIGN KEY (rework_of_id) REFERENCES production_events(id)`
- `production_events.fk20_production_events_recorded_by` — `FOREIGN KEY (recorded_by, shg_id) REFERENCES users(id, shg_id)`
- `production_events.fk20_production_events_voided_by` — `FOREIGN KEY (voided_by, shg_id) REFERENCES users(id, shg_id)`
- `production_events.production_events_recorded_by_fkey` — `FOREIGN KEY (recorded_by) REFERENCES users(id)`
- `production_events.production_events_voided_by_fkey` — `FOREIGN KEY (voided_by) REFERENCES users(id)`
- `production_events.fk20_production_events_parent` — `FOREIGN KEY (allocation_id, shg_id) REFERENCES work_allocations(id, shg_id)`
- `production_events.production_events_allocation_id_fkey` — `FOREIGN KEY (allocation_id) REFERENCES work_allocations(id)`
- `production_inspections.production_inspections_collection_id_batch_id_shg_id_fkey` — `FOREIGN KEY (collection_id, batch_id, shg_id) REFERENCES production_collections(id, batch_id, shg_id)`
- `production_inspections.production_inspections_reinspection_of_id_batch_id_shg_id_fkey` — `FOREIGN KEY (reinspection_of_id, batch_id, shg_id) REFERENCES production_inspections(id, batch_id, shg_id)`
- `production_inspections.production_inspections_inspected_by_shg_id_fkey` — `FOREIGN KEY (inspected_by, shg_id) REFERENCES users(id, shg_id)`
- `production_reports.production_reports_batch_id_order_item_id_product_version__fkey` — `FOREIGN KEY (batch_id, order_item_id, product_version_id, shg_id) REFERENCES production_batches(id, order_item_id, product_version_id, shg_id)`
- `production_reports.production_reports_reported_by_shg_id_fkey` — `FOREIGN KEY (reported_by, shg_id) REFERENCES users(id, shg_id)`
- `production_reports.production_reports_allocation_id_order_item_id_shg_id_fkey` — `FOREIGN KEY (allocation_id, order_item_id, shg_id) REFERENCES work_allocations(id, order_item_id, shg_id)`
- `products.products_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `quality_checks.quality_checks_rework_task_id_product_version_id_fkey` — `FOREIGN KEY (rework_task_id, product_version_id) REFERENCES product_tasks(id, product_version_id)`
- `quality_checks.quality_checks_product_version_id_fkey` — `FOREIGN KEY (product_version_id) REFERENCES product_versions(id)`
- `recovery_candidates.fk20_recovery_candidates_parent` — `FOREIGN KEY (plan_id, shg_id) REFERENCES recovery_plans(id, shg_id)`
- `recovery_candidates.recovery_candidates_plan_id_fkey` — `FOREIGN KEY (plan_id) REFERENCES recovery_plans(id)`
- `recovery_plans.fk20_recovery_plans_disruption_id` — `FOREIGN KEY (disruption_id, shg_id) REFERENCES disruption_events(id, shg_id)`
- `recovery_plans.recovery_plans_disruption_id_order_id_fkey` — `FOREIGN KEY (disruption_id, order_id) REFERENCES disruption_events(id, order_id)`
- `recovery_plans.fk20_recovery_plans_parent` — `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)`
- `recovery_plans.recovery_plans_order_id_fkey` — `FOREIGN KEY (order_id) REFERENCES orders(id)`
- `recovery_plans.fk20_recovery_plans_approved_by` — `FOREIGN KEY (approved_by, shg_id) REFERENCES users(id, shg_id)`
- `recovery_plans.fk20_recovery_plans_created_by` — `FOREIGN KEY (created_by, shg_id) REFERENCES users(id, shg_id)`
- `recovery_plans.recovery_plans_approved_by_fkey` — `FOREIGN KEY (approved_by) REFERENCES users(id)`
- `recovery_plans.recovery_plans_created_by_fkey` — `FOREIGN KEY (created_by) REFERENCES users(id)`
- `recovery_resource_snapshots.recovery_resource_snapshots_plan_id_shg_id_fkey` — `FOREIGN KEY (plan_id, shg_id) REFERENCES recovery_plans(id, shg_id)`
- `shg_role_assignments.shg_role_assignments_user_id_shg_id_fkey` — `FOREIGN KEY (user_id, shg_id) REFERENCES users(id, shg_id)`
- `shg_settings_revisions.shg_settings_revisions_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `shg_settings_revisions.shg_settings_revisions_actor_id_shg_id_fkey` — `FOREIGN KEY (actor_id, shg_id) REFERENCES users(id, shg_id)`
- `stakeholders.stakeholders_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `stock_locations.stock_locations_member_id_shg_id_fkey` — `FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id)`
- `stock_locations.stock_locations_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `supplier_material_quotes.supplier_material_quotes_material_id_shg_id_fkey` — `FOREIGN KEY (material_id, shg_id) REFERENCES materials(id, shg_id)`
- `supplier_material_quotes.fk20_quote_supplier_kind` — `FOREIGN KEY (supplier_id, shg_id, supplier_kind) REFERENCES stakeholders(id, shg_id, kind)`
- `supplier_material_quotes.supplier_material_quotes_supplier_id_shg_id_fkey` — `FOREIGN KEY (supplier_id, shg_id) REFERENCES stakeholders(id, shg_id)`
- `users.users_shg_id_fkey` — `FOREIGN KEY (shg_id) REFERENCES shgs(id)`
- `verified_member_earnings.verified_member_earnings_member_id_shg_id_fkey` — `FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id)`
- `verified_member_earnings.verified_member_earnings_evidence_inspection_id_shg_id_fkey` — `FOREIGN KEY (evidence_inspection_id, shg_id) REFERENCES production_inspections(id, shg_id)`
- `verified_member_earnings.verified_member_earnings_verified_by_shg_id_fkey` — `FOREIGN KEY (verified_by, shg_id) REFERENCES users(id, shg_id)`
- `verified_member_earnings.verified_member_earnings_allocation_id_member_id_shg_id_fkey` — `FOREIGN KEY (allocation_id, member_id, shg_id) REFERENCES work_allocations(id, member_id, shg_id)`
- `work_allocations.work_allocations_availability_id_member_id_fkey` — `FOREIGN KEY (availability_id, member_id) REFERENCES member_availability(id, member_id)`
- `work_allocations.work_allocations_member_id_shg_id_fkey` — `FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id)`
- `work_allocations.fk_allocation_order_item` — `FOREIGN KEY (order_item_id, order_id, shg_id) REFERENCES order_items(id, order_id, shg_id)`
- `work_allocations.work_allocations_order_id_shg_id_fkey` — `FOREIGN KEY (order_id, shg_id) REFERENCES orders(id, shg_id)`
- `work_allocations.work_allocations_task_id_fkey` — `FOREIGN KEY (task_id) REFERENCES product_tasks(id)`
- `worker_daily_participation.worker_daily_participation_recorded_by_shg_id_fkey` — `FOREIGN KEY (recorded_by, shg_id) REFERENCES users(id, shg_id)`
- `worker_daily_participation.worker_daily_participation_worker_id_shg_id_member_id_fkey` — `FOREIGN KEY (worker_id, shg_id, member_id) REFERENCES worker_memberships(worker_id, shg_id, member_id)`
- `worker_memberships.worker_memberships_member_id_shg_id_fkey` — `FOREIGN KEY (member_id, shg_id) REFERENCES members(id, shg_id)`
- `worker_memberships.worker_memberships_verified_by_shg_id_fkey` — `FOREIGN KEY (verified_by, shg_id) REFERENCES users(id, shg_id)`
- `worker_memberships.worker_memberships_worker_id_fkey` — `FOREIGN KEY (worker_id) REFERENCES workers(id)`
