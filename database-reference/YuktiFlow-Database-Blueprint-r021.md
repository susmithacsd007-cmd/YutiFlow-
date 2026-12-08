# YuktiFlow PostgreSQL database blueprint

Development baseline: PostgreSQL 16.16, Alembic revision yf20_021_decision_boundary, 70 business tables. The provisional GO for backend development remains in effect. This editable reference describes the implemented database and the responsibilities of the future backend.

## How to read the map

Each table has one primary classification. MVP means essential to the hackathon data model. Integrity means a security, evidence or transaction safeguard. Legacy means historical or compatibility data. Deferred means the feature is outside the core hackathon integration. Read, Write and Via describe intended backend access. Via means use a verified database operation, scoped view or privileged transaction boundary. These are integration targets and do not grant the current runtime role additional permissions.

## 1. SHG identity, onboarding and settings
- shgs | MVP | Read/write | Tenant profile and operational settings.
- users | MVP | Via | Coordinator identity and optional member accounts. Use authorized identity operations.
- shg_settings_revisions | Integrity | Read/append | Versioned history of SHG settings.
- shg_role_assignments | Integrity | Via | Scoped role evidence for permission checks and approved administration.
- onboarding_sessions | Deferred | Later | Persist and resume adaptive setup.

## 2. Workers, skills and daily availability
- members | MVP | Read/write | SHG member directory, working mode and optional contact or account details.
- member_skills | MVP | Read/write | Skills used to match tasks to members.
- member_availability | MVP | Read/write | Capacity and time windows used during allocation.
- workers | Integrity | Via | Global worker identity across SHGs.
- worker_memberships | Integrity | Via | Link a global worker to a scoped member record.
- worker_daily_participation | Integrity | Via | Record the worker's daily SHG participation for cross-SHG Busy checks.

## 3. Buyers, suppliers and support organizations
- stakeholders | Deferred | Later | Typed organization and contact directory for buyer, supplier and support records. Core order intake uses customer fields on orders. Procurement consumes scoped supplier records when enabled.

## 4. Products, methods, resources and rates
- products | MVP | Read/write | SHG product catalogue.
- product_variants | MVP | Read/write | SKUs, variants and structured variant attributes.
- product_versions | MVP | Read/write | Manufacturing profile revisions used by orders, costing and production.
- bom_items | MVP | Read/write | Material quantities, basis, waste factors and costing inputs by version.
- product_tasks | MVP | Read/write | Manufacturing stages, effort and configured compensation inputs.
- quality_checks | MVP | Read/write | Versioned quality requirements used during inspection.
- product_attribute_sets | Deferred | Later | Reusable attribute definitions linked to variants.
- equipment | Deferred | Conditional read | Equipment registry for relevant recovery and capacity checks.
- equipment_reservations | Integrity | Via | Prevent conflicting bookings when equipment is used. Existing recovery fingerprints include these bookings.

## 5. Inventory, procurement and material custody
- materials | MVP | Read/write | Material catalogue and units.
- material_lots | MVP | Read/write | Expected and received lot quantities, dates and verification.
- stock_locations | MVP | Read/write | Storage and custody endpoints for stock.
- inventory_movements | MVP | Via | History of stock movements used to derive physical balances.
- material_reservations | MVP | Via | Item-level material demand commitments.
- material_lot_commitments | Integrity | Via | Bind commitments to eligible lots and actual quantities.
- material_lot_activity | MVP | Via | Lot-level issue, consumption, return and custody evidence.
- finished_stock_lots | MVP | Via | Saleable output linked to final accepted inspections.
- finished_stock_reservations | Integrity | Via | Reserve finished quantities and cap dispatch or release.
- supplier_material_quotes | Deferred | Later | Supplier price and sourcing evidence.
- procurement_orders | Deferred | Later | Supplier purchase order header.
- procurement_lines | Deferred | Later | Material, quantity and cost on each purchase line.
- procurement_receipts | Deferred | Later | Verified received quantity and lot for a purchase line.

## 6. Orders, quotations, commitments and deliveries
- orders | MVP | Read/write | Customer, deadline, status, order revision and legacy compatibility fields.
- order_items | MVP | Read/write | Manufacturing version, quantity, offered price and cost snapshot per item.
- order_quote_revisions | MVP | Read/append | Version-bound quotation and evaluation snapshot.
- order_commitment_proofs | Integrity | Via | Link actual allocations or reservations to the exact order item and quote revision.
- order_item_deliveries | MVP | Via | Item-level dispatch and acknowledgment against reserved finished stock.

## 7. Production, handover, inspection and rework
- production_batches | MVP | Read/write | Item-level production batches pinned to a manufacturing version.
- work_allocations | MVP | Via | Assigned member, task, capacity window and historical compensation agreement.
- production_reports | MVP | Via | Idempotent evidence of reported production before handover.
- production_collections | MVP | Via | Physical handover quantities.
- production_inspections | MVP | Via | Accepted, rejected and rework quantities, including reinspection history.
- production_events | Legacy | Read | Older production, correction and rework records still used by quantity checks and progress views.

## 8. Financial policies, cash and reconciliation
- financial_policies | MVP | Read/append | Versioned approvals and finance policy inputs.
- cash_commitments | MVP | Via | Amounts committed to authorized expenses.
- cash_entries | MVP | Via | Verified opening balances, receipts, advances, expense payments and reversals.
- financial_evidence_keys | Integrity | Via | Trigger-maintained per-SHG uniqueness across posting sources.

## 9. Member earnings, evidence and adjustments
- verified_member_earnings | MVP | Via | Verified earnings linked to inspection evidence and original compensation.
- allocation_compensation_proposals | Integrity | Via | Immutable correction proposals tied to the original allocation agreement.
- compensation_member_consents | Integrity | Via | Scoped consent from the member linked to the proposal.
- compensation_adjustment_authorizations | Integrity | Via | Bind a proposal's consent to the approved collective decision. Adjustment posting is a future service action.

## 10. Collective approvals, payouts and reversals
- payout_proposals | MVP | Via | Policy-bound collective proposal and approved resolution.
- payout_items | MVP | Via | Approved amounts for earnings, advances or profit allocations.
- payout_eligible_members | Integrity | Via | Eligible voters attached to a proposal.
- payout_votes | MVP | Via | Recorded votes used to verify collective approval.
- payout_transactions | MVP | Via | Actual payout and reversal records subject to approved and available cash limits.
- payments | Legacy | Read/reconcile | Older customer or member payment evidence retained for history, guards and deduplication.

## 11. Disruptions, recovery, events and audit
- disruption_events | MVP | Read/write | Capture operational problems and affected orders or resources.
- recovery_plans | MVP | Read/write | Review state, source order version and resource fingerprint.
- recovery_candidates | MVP | Read/write | Structured options, assumptions, feasibility and confirmation requirements.
- recovery_resource_snapshots | Integrity | Via | Preserve resource state evidence used in recovery review.
- recovery_candidate_consents | Integrity | Via | Bind consent to an exact candidate, actor and SHG.
- recovery_execution_evidence | Integrity | Via | Link approval, consent, fingerprint, idempotency key and the matching execution event.
- operation_requests | Integrity | Via | Track consequential requests and their idempotency evidence.
- business_events | Integrity | Via | Immutable record of consequential actions.
- business_event_outbox | Integrity | Via | Deliver committed business events to downstream consumers.
- audit_events | Integrity | Via | Scoped actor and change history.
- ai_tool_calls | Deferred | Later | AI tool-call history when the authorized integration is built.

## Twelve tables added after the 58-table baseline

The original verified 58-table catalog is recorded at revision 006. Revision 008 retained the same count after security hardening. The additions below account for the difference through revision 021. Alembic metadata and views are outside the business-table count.

- yf20_009_lot_activity | material_lot_activity | Track actual lot handling and consumption separately from reservations.
- yf20_011_entitlement_views | allocation_compensation_proposals | Record proposed compensation corrections without changing original rates.
- yf20_015_cash_and_consent | cash_commitments | Track approved expense obligations separately from payments.
- yf20_015_cash_and_consent | cash_entries | Record verified cash movements and reversals.
- yf20_015_cash_and_consent | compensation_member_consents | Record scoped member consent for a compensation proposal.
- yf20_018_finished_stock | finished_stock_lots | Represent usable finished output backed by an accepted inspection.
- yf20_018_finished_stock | finished_stock_reservations | Reserve finished stock for a particular item and cap dispatch.
- yf20_019_financial_evidence | financial_evidence_keys | Stop reuse of payment evidence across financial sources.
- yf20_020_workflow_evidence | order_commitment_proofs | Tie material and workforce commitments to a specific item and quote version.
- yf20_020_workflow_evidence | compensation_adjustment_authorizations | Record authorization of a consented compensation proposal. Revision 021 adds the collective approval link.
- yf20_020_workflow_evidence | recovery_execution_evidence | Record candidate-bound approval and execution evidence with an idempotency key. Revision 021 adds consent and event links.
- yf20_021_decision_boundary | recovery_candidate_consents | Record consent for an exact candidate and prevent changes to its consented content.

## Database and backend responsibilities

- Tenant security. Derive SHG scope from authenticated identity and set it transaction-locally. Use the restricted role and existing permission boundaries. Keep global worker records and private evidence tables behind approved access paths.
- Order confirmation. The backend calculates full material and workforce coverage under resource locks, validates the order version and quote, and records commitments atomically. PostgreSQL enforces relationship, quantity and uniqueness safeguards. Keep the current multi-item confirmation guard until this service is verified.
- Production and settlement. Record report, collection and inspection separately. Use accepted evidence and historical agreed rates for earnings. Require collective approval before payout and use the existing cash and payment caps.
- Compensation corrections. Keep original agreements intact. Future posting must evaluate policy and effective entitlement under financial locks using verified member consent and the approved collective decision for the specific proposal.
- Recovery. The future backend verifies all required consent, locks shared resource parents, checks the canonical fingerprint and deterministic feasibility, and commits application, audit and execution evidence together. Keep the legacy execution path disabled.
- Historical evidence. Revision 021 constraints ck21_authorization_collective and ck21_execution_links apply to new writes. Future services must reject historical compensation authorizations lacking a verified collective decision and recovery records lacking verified consent or a matching execution event.

## Reference files for corrections

- postgresql-r021-boundary-verified.sql, authoritative implemented revision 021 DDL.
- YuktiFlow-2.0-Catalog-Appendix.md, verified 58-table baseline.
- backend_pg/migrations/versions/, revision history for each table addition.
- YuktiFlow-MVP-Database-Acceptance.md, readiness and historical evidence limits.
- YuktiFlow-Backend-Transaction-Requirements.md, responsibility boundary and verification contracts.

When proposing a correction, record the module, exact table, current behavior, proposed change, and expected effect on historical records and safeguards.
