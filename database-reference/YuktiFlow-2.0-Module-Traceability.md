# YuktiFlow 2.0 requirement traceability

The consolidated design sections 4–14 supply the requirements. Multiple closely related requirements share rows when they have the same implementation and evidence. The [audit](YuktiFlow-2.0-Stage-1-Final-Audit.md) records observed failures and acceptance gates. “Verified” applies to the named scope only. API routes refer to PostgreSQL unless labelled SQLite.

| Code | Classification |
| --- | --- |
| V | FULLY IMPLEMENTED AND VERIFIED |
| S | SCHEMA IMPLEMENTED ONLY |
| P | PARTIALLY IMPLEMENTED |
| M | MISSING |
| I | INCORRECTLY IMPLEMENTED |
| B | BLOCKED BY BUSINESS POLICY |
| D | INTENTIONALLY DEFERRED |

| Module and requirement | Status | Database / evidence | Backend and frontend boundary |
| --- | --- | --- | --- |
| 1 • SHG profile, canonical editable settings | P | shgs and settings JSON are canonical. 006 versions edits and writes immutable shg_settings_revisions. Settings revision DB test passed. | SQLite setup is separate; PostgreSQL lacks authorized settings-write route and per-edit attributed actor. |
| 1 • Adaptive questions, branching and validation | M | 002 stores questionnaire version and JSON answers. No branch or answer validation contract. | No onboarding service or wizard wired to these sessions. |
| 1 • Resume, expiry and explicit confirmation | S | onboarding_sessions unique hashed token, expiry, confirmation pair and same-SHG actor check. | No tested resume or create-SHG transaction in PostgreSQL. |
| 1 • Multiple roles and role revocation | P | shg_role_assignments seeded by 002; current users.role is separate. | PostgreSQL auth still uses users.role. No role-assignment enforcement or revocation integration. |
| 1 • Separate account and worker, regional/assisted access | P | members.user_id optional; workers/memberships added. | No authenticated worker-level onboarding, consent or member privacy. Frontend locale switching does not establish entitlement. |
| 2 • Global identity and verified membership | S | workers and worker_memberships, unique member link and worker/SHG pair. No join by phone/name. | Proof and consent are undocumented operationally; no Busy lookup API. |
| 2 • Join, Not Join, Pending, positive daily minutes | V | worker_daily_participation keys and state/minute CHECK; same verified worker/day concurrent Join test had one winner. | Verified for schema; existing availability API still window-based and exposes no daily endpoint. |
| 2 • Member directory, custom/predefined skills, work mode | P | members.work_mode, member_skills names, optional phone. | Existing coordinator catalog reads. No normalized skill-admin contract or PostgreSQL member editing. |
| 2 • Shared capacity, time windows, phone-free work | P | member_availability and work_allocations check confirmed slots, hours and no overlap; single-item integration test covers phone-free worker. | Daily member minutes and exclusive Join not enforced by existing allocation service. |
| 2 • Task acceptance, future release, historical private earnings | B | Allocation has pay agreement fields; no task consent evidence or linked daily lifecycle. | Assisted evidence and release rules unresolved. Private earnings pages require an authorized backend. |
| 3 • Buyer/supplier/support records and contact privacy | S | stakeholders.kind and shg_id, plus archived_at; 006 enforces supplier kind. No contact fields. | No PostgreSQL stakeholder routes. Buyer orders still store customer_name. |
| 3 • Supplier quotations, MOQ, pack and lead time | S | supplier_material_quotes stores historical time, pack/minimum and lead minutes. | No query for current quote, procurement rules, or edit authorization. |
| 3 • Support affiliations, shared organizations and external access | D | Support kind is tenant-local. No shared affiliation graph. | Fields provisional in design; no stakeholder marketplace or connectors planned for demo. |
| 4 • Configurable category and product metadata | P | products.category text supports free-form categories; no category entity or normalization. | PostgreSQL read-only catalog and setup here. |
| 4 • Attributes, options, variants, scoped SKU and default | P | product_variants JSON, SKU and default indexes, reusable attribute sets. | No enforced allowed option combination or required keys before publishing. |
| 4 • Versioned process, BOM, units and immutable published rules | P | product_versions, bom_items, task/quality guards. Legacy test scripts verify history and one production version path. | Supported price evaluation is per-unit BOM and one active task. Standard batch/yield and gross/net policy pending. |
| 4 • Stages, predecessors, skill, passive time and compensation modes | P | product_tasks version/sequence/predecessor, active/passive fields and default pay basis. | Existing service limits single per-unit task; no batch/daily pay or versioned rate rules. |
| 4 • Facilities and equipment bookings | S | stock_locations, equipment, equipment_reservations exclusion. | Stage/equipment association, unit pools, downtime and scheduler integration absent. |
| 5 • Verified stock, expiry and quality, expected excluded | P | material_lots and v_lot_balance; 005 lot commitments reject expected and expired lots in tests. | Existing dashboard and quote still use legacy availability functions. |
| 5 • Immutable stock movements and negative-stock protection | V | inventory_movements legacy append-only and lot balance guard. Existing single-item stock integration and reservation race. | Scope is current movements, not a transfer/custody service. |
| 5 • Lot/location reservations, consumption, release and home custody | P | material_lot_commitments and reservation relationship, stock_locations and scoped member. | No integrated per-claim consumption/release/transfer; no atomic multi-lot scheduling. |
| 5 • Purchase orders, partial receipts and verified cost history | P | procurement headers, lines, receipts. 006 enforces verified quantity and partial cap. | No authenticated purchase service or immutable actual price cutover. |
| 5 • Finished goods lots, movement and reservations | M | No finished-goods catalog or stock reservation ledger. | Legacy features cannot promise stock-based fulfilment. |
| 6 • Drafts, multiple items, quotes and order revisions | P | order_items supports extra drafts via SQL and order_quote_revisions exists. SQL legacy primary line sync remains. | API accepts only one item. No signed buyer terms, revision history contract or new quote persistence. |
| 6 • Price evaluation, below-floor exception and idempotency | V | Single-item order regression verifies Decimal price floor, price acknowledgment, stale user edit and conflicting key. | Scope is the supported synthetic single-item API. |
| 6 • Atomic all-item confirmation and resource commitments | M | Legacy trigger intentionally rejects confirming a multi-line draft. | No rollback proof at the final line; no multi-line API. |
| 6 • Partial dispatch, acknowledgment, returns and cancellation | P | order_item_deliveries has quantity and timestamps only. | No caps, saleable provenance, item balance, or cancel-release orchestration on PostgreSQL. |
| 6 • Independent state, stock fulfilment and derived risk | P | Legacy orders status and alert sources. No independent payment/delivery workflow. | Frontend indicators do not establish database operational risk detection. |
| 7 • Batch/stage execution, skill-based allocations | P | production_batches ties a version to an order item; work_allocations scoped to member/task/window. | No stock-only batches, daily capacity integration or equipment-aware production scheduling. |
| 7 • Member acceptance, frozen pay and Trace Work | I | Existing allocation pay mutation accepted. New snapshots created later. | No accepted-rate lifecycle or end-to-end provenance screen. |
| 7 • Report before physical collection and inspection | V | 003 separate append-only records. Test stores report first and rejects collecting above reported quantity. | Schema only for new evidence; existing PostgreSQL API has no stage endpoints. |
| 7 • Accepted/rejected/rework; reinspection genealogy | V | Inspection outcome sums, collection bound, same collection rework parent and reinspection cap verified in test. | No production cutover or corrected event void/reversal lifecycle. |
| 7 • Duplicate work, verified final-QC stock release | I | Fresh-key duplicate report passed; no finished-lot release. | No service proving same real work cannot be counted twice. |
| 8 • Material/labour/packaging/overhead pricing, margin versus markup | P | pricing.py uses Decimal, ceiling floors, margin and markup. Existing tests cover basic formula. | No full yield, procurement, policy-backed thresholds and financially verified actuals. |
| 8 • Yield/rework accounting, gross/net wastage and MOQ rounding | M | No complete operational path or verified engine for these corrected reference formulas. | Stage 2 mathematical work pending. |
| 8 • Intraday working capital, funding and commitments | M | No cash/ledger/account/reserve implementation or temporal funds state. | No finance service or charts sourced from it. |
| 8 • Verified transactions, actuals, revenue and profit distribution | M | Legacy payments and new payout_transactions are not one ledger. | Revenue, cash flow, member payouts and profit cannot be verified together. |
| 8 • Profit targets, price exceptions, tax and distribution eligibility | B | financial_policies has immutable version, method/rate fields. | Required policies unresolved; no operational authorization. |
| 9 • Expected earnings and historical compensation snapshots | P | Work rates exist; verified_member_earnings stores immutable JSON snapshot but legacy accepted rates can change. | No expected earnings contract for acceptance or reconciliation with pay variance. |
| 9 • Verified payable earnings and prevention of duplicate source use | P | 004 requires positive accepted inspection, matching allocation/member and unique evidence per allocation. | No deterministic computed entitlement validation; same physical work can still enter as fresh evidence. |
| 9 • Hourly, batch, fixed, daily and verified time | M | No verified-time ledger or comprehensive payable evidence for alternate bases. | Price engine rate support does not imply verified payout calculations. |
| 9 • Earnings history, outstanding amounts, adjustments and disputes | M | No supported PostgreSQL earnings statement/dispute lifecycle or payout allocation across entitlements. | SQLite path is not PostgreSQL integration. |
| 9 • Private, regional, direct and assisted access | M | No member finance read policies or worker-specific authorization. | Existing coordinator-only login and locale picker are insufficient. |
| 10 • Versioned voting policy, eligibility, one vote and evidence | P | financial_policies, payout_eligible_members and payout_votes; post-approval frozen. | Pre-vote snapshot freeze and evidence/policy authorization missing. |
| 10 • No payout before approval, partial payments, caps and reversal | V | New payout_transactions trigger and existing tests deny preapproval, cap payments, handle reversal and race same approved item. | Verified only on new DB write path. |
| 10 • Universal payout safeguards and legacy bypass | I | Legacy member cash advance accepted without collective vote. | No supported PostgreSQL payout route today; role grants and cutover required. |
| 10 • Payment verification, acknowledgment, disputes, external recovery and entitlement allocation | M | No pending/failed transfer model or bound funds/evidence/refund lifecycle. One earning can link one payout item. | No bank/UPI gateway and no reconciliation workflow tested. |
| 10 • Cash/UPI gateway execution | D | Manual record methods only. | Do not send money from prototype or AI. |
| 11 • Transactional outbox and deduplicated insertion | V | business_events creates outbox in same transaction; duplicate key and rollback tested. | Scope is event insertion, not dispatch or consumers. |
| 11 • Risk detection, retry and exactly-once consumer effects | M | No consumer claim/retry lease or durable application dedupe. | PostgreSQL operational routes do not emit/consume new rows. |
| 11 • Disruption and deterministic recovery comparisons | P | disruption_events, candidates and plans; existing feasibility/recovery Python tests use narrow synthetic cases. | PostgreSQL disruption intake exists. Combined disruptions, strategy and comparison need cutover. |
| 11 • Resource fingerprints and human atomic application | I | Recovery approved after new resources if caller reuses saved hash. 005 snapshots not used. | Legacy approval toggles status only. No current resource-wide approval service. |
| 11 • AI conversations, run governance and authorized tools | M | ai_tool_calls present, no run/conversation lifecycle or database privilege proof. | Keep Lyzr outside direct database access. No PostgreSQL AI workflow demonstrated. |
| 11 • Append-only audit and actor provenance | P | audit_events append-only and actor scope; shg settings/outbox/receipt activity not uniformly linked to actor audit. | Existing order operation replay lives in audit JSON; new operation_requests unused. |
