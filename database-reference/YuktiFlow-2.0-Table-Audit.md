# YuktiFlow 2.0 complete table-wise audit

All 58 business tables below were observed on the disposable PostgreSQL clone. The [catalog appendix](YuktiFlow-2.0-Catalog-Appendix.md) gives all column types, nullability, defaults, primary and foreign keys, checks, unique constraints, indexes, trigger definitions and RLS flags for each table. This assessment covers ownership, purpose, authority, history and transition requirements. All tenant-scoped entities still require the permission boundary described in P0-1. Unless the row notes a specific transition or deletion guard, no complete lifecycle, archive workflow or approved deletion behavior has been demonstrated. Referenced FKs are usually NO ACTION; they are not an archival strategy.

**Legacy** means one of the 26 original tables. **New** means one of the 32 additions. “Candidate” means a valid place to store records after cutover, with no current production API authority.

| Table | Origin and ownership | Authority, lifecycle, concurrency and compatibility |
| --- | --- | --- |
| ai_tool_calls | Legacy; SHG and optional order | Existing tool trace only. Retention, author identity and run context incomplete. Avoid double logs or storing sensitive payloads. |
| audit_events | Legacy; SHG, optional scoped actor/order | Authoritative append-only existing audit and order replay JSON. Keep separate from queued events. Audit JSON replay competes with operation_requests; move deliberately. |
| bom_items | Legacy; SHG and version | Authoritative recipe inputs for single-unit pricing. Published child guard freezes history. Explicit yield and waste basis remain unverified. |
| business_event_outbox | New; one-to-one with business_events in SHG | Authoritative pending dispatch marker for newly inserted events. Atomic insert proven; mutable publishing fields, no leased consumer. Direct outbox deletion can lose dispatch. |
| business_events | New; SHG, optional scoped order and actor | Candidate immutable event source, unique SHG/deduplication key. Existing commands do not emit here; audit_events is history, not its replacement. |
| disruption_events | Legacy; inherited/scoped order, optional resources and actors | Current reporting authority. 002 prevents invalid links. No multi-disruption impact mapping or orchestrated transition. |
| equipment | New; SHG/location | Candidate individual asset registry. No capacity pool or stage requirement map. Referenced bookings constrain deletion. |
| equipment_reservations | New; scoped equipment and batch | Candidate exclusive time slots with GiST overlap guard. Cancel marker mutable and no consent/actor history. Scheduler does not consult it. |
| financial_policies | New; SHG + version, scoped creator | Immutable policy versions for new payouts. No activation/expiry or account policy. Existing pricing uses product_versions. |
| inventory_movements | Legacy; tenant derived from lot with scoped optional links | Authoritative append-only raw stock delta ledger. Lot-row mutex/negative stock checks. Missing transfer, custody/release parity and stricter replay linkage. |
| material_lot_commitments | New; scoped reservation and lot | Candidate lot-level split. Locks and caps proven in narrow tests. Immutable rows with no per-claim consumed/released history; cannot replace reservation authority alone. |
| material_lots | Legacy; material + SHG | Authoritative received/raw lot source. New location, expiry and QC may be null for legacy data. Verification/quantity edits need reconciliation with commitments. |
| material_reservations | Legacy; scoped order item/material and optional lot | Authoritative current claims. Remaining derived from release and movement. reserve_material serializes writes but direct legacy inserts can bypass it. New commitments need one owner. |
| materials | Legacy; SHG | Authoritative stock-unit catalog. Name scoped/case-insensitive; unit guard. Price is derived from lots or quotes, not catalog. |
| member_availability | Legacy; member-derived SHG | Authoritative confirmed window for current allocation and exclusion. 002 scopes actor and preserves timestamps. Daily Join is parallel. |
| member_skills | Legacy; member parent | Authoritative existing text skill tags. Parent-key scope, no independent role or predefined skill taxonomy; normalize names where needed. |
| members | Legacy; SHG, optional scoped user | Authoritative local membership and nullable contact. Archive retains IDs. No profile merge by phone; new worker link is optional. |
| onboarding_sessions | New; pre-tenant until scoped confirmed group/user | Candidate expiring draft and hashed resume token. Unique confirmed SHG. Answers/revision mutable outside a state service; confirmation ownership lacking pre-tenant actor binding. |
| operation_requests | New; SHG, actor, operation, key | Candidate composite replay store with payload hash and result. SQL alone does not recheck reused request payload; current writes use audit_events. |
| order_item_deliveries | New; scoped order/item and dispatcher | Candidate dispatch evidence. Missing sum and finished-lot caps and immutability. No PostgreSQL reader/writer adopted it. |
| order_items | Legacy; composite order/version SHG | Synchronized primary line plus extra draft lines. Candidate future line authority; cannot currently confirm multi-line orders. Avoid two independently editable primary quantities. |
| order_quote_revisions | New; scoped order/revision/creator | Candidate immutable quote snapshots. No quote status/candidate fingerprint or buyer approval. Existing evaluation response stored separately. |
| orders | Legacy; SHG/version plus scoped approval actors | Authoritative live header, primary line, revision and state. Source of current accepted/UI links. Multiple lifecycle concerns in one header; cancellation release not proven. |
| payments | Legacy; SHG/order and optional scoped member | Historical payment source with writable legacy behavior. Direct unapproved member advance allowed. Quarantine new member writes before payout cutover. |
| payout_eligible_members | New; scoped proposal/member | Candidate allowed voters. Unique member and frozen after approval; can grow during voting and record has no proof of eligibility. |
| payout_items | New; scoped proposal/member and optional earning | Candidate approved entitlement cap. Unique earning, same member; immutable rows, no member or payout policy interface. Advance/profit funding source absent. |
| payout_proposals | New; SHG/policy/version | Candidate collective decision master. Votes and configured minimums gate approval; approval freezes history. Fingerprint, expiry, supersession, and staged external execution absent. |
| payout_transactions | New; scoped item, recorder and self reversal | Candidate append-only manual recordings. Item lock caps aggregate, exact one reversal and UPI reference uniqueness. No initiated/unknown/failed states or treasury reconciliation. |
| payout_votes | New; scoped frozen-eligible membership key | Candidate immutable one vote per member. Assisted source free text; no attestation validation or vote revision and admin service. |
| procurement_lines | New; scoped purchase and material | Candidate ordered quantity/price source. Receipt locks parent; line remains mutable and not an approved version. No price-history ownership. |
| procurement_orders | New; scoped supplier kind | Candidate order header, scoped reference and valid supplier type. No approval/transition/revision actor and no connected API. |
| procurement_receipts | New; same-SHG line/material/lot/verifier | Candidate immutable verified partial receipts, quantity snapshot and cap. Raw lot remains balance source; do not add receipt quantity to stock again. |
| product_attribute_sets | Legacy; SHG | Existing reusable configuration. Generic JSON and optional variant relationship; no enforced allowed options/required values. |
| product_tasks | Legacy; parent version and predecessor | Authoritative current stage plan. Published guard. Single-task engine cannot schedule full graph, passive times or equipment. |
| product_variants | Legacy; scoped product/options | Authoritative variants, SKU/default uniqueness. JSON combinations not normalized and active/archive checks rely on services. |
| product_versions | Legacy; scoped product and variant | Authoritative immutable published process and configured pricing. No historical global rate schedule. 001 links same-SHG publisher. |
| production_batches | New; scoped order item/version | Candidate work trace root. Requires item, no planned target/status fields or stock-only batch; no API bridge. |
| production_collections | New; scoped report/batch | Candidate immutable physical handover. Report lock and cumulative collection cap tested. Batch movement/void and unique evidence replay incomplete. |
| production_events | Legacy; allocation-derived SHG | Authoritative current inspected outcomes/rework and higher-level accepted views. Immediate outcome balance differs from staged reports; do not sum both. Scoped actor backfill. |
| production_inspections | New; scoped collection/batch and self parent | Candidate immutable disposition and reinspection evidence. Quantity budgets tested. No verification that every accepted item passed all final quality criteria or legacy mirror. |
| production_reports | New; scoped batch, allocation, item, version and actor | Candidate immutable reported work. Unique key protects original request ID only. Fresh-key duplicate work accepted; no allocation total cap. |
| products | Legacy; SHG | Authoritative catalog, default-variant creation, archive field. Category and unit assumptions must align with version/item. |
| quality_checks | Legacy; version and optional task references | Authoritative configured inspection rules. Published child guards; new inspections don't record individual quality check outcomes. |
| recovery_candidates | Legacy; plan-derived SHG | Existing alternative records and approval flags. Not bound to verified resource snapshots or applied actions. Treat simulations as informational. |
| recovery_plans | Legacy; order-derived SHG, optional scoped disruption | Existing decision header/status. Row locking and input equality but caller-controlled fingerprint; stale-resource approval reproduced. |
| recovery_resource_snapshots | New; scoped plan/resource key | Candidate append-only fingerprint components. No validated entity typing per key or reader in approval. |
| shg_role_assignments | New; scoped user and textual role | Candidate assignment map backfilled at migration. Auth still reads users.role, concurrent update/revocation semantics absent. |
| shg_settings_revisions | New; SHG/revision nullable actor | Immutable settings history. Trigger appends canonical snapshot. Legacy edits lack actor and policy context. |
| shgs | Legacy; tenant root | Canonical profile/settings and revision. Broad profile snapshots raise retention considerations. No deleted/closed lifecycle migrated. |
| stakeholders | New; SHG/kind | Candidate buyer, supplier and support directory. No contact privacy model or historical mapping to orders beyond supplier use. |
| stock_locations | New; SHG, optional scoped home member | Candidate stock custody location. Member-only home rule, no facility schedule or verified transfer ledger. |
| supplier_material_quotes | New; scoped supplier/material | Candidate price observations. No immutability, expiry/effective policy or purchase-linked verified price history. |
| users | Legacy; SHG | Authoritative credentials and coordinator role used by login. Role assignments not consulted. Do not expose through global worker reads. |
| verified_member_earnings | New; scoped allocation/member and inspection | Candidate immutable accepted-inspection entitlement entry with unique evidence. Amount not independently recomputed; payment adjustment and time evidence absent. |
| work_allocations | Legacy; scoped item/member, version task, member window | Authoritative current capacity booking and rates. Time exclusion/locked capacity check. Pay terms mutable and daily Join/equipment are not considered by API. |
| worker_daily_participation | New; scoped verified membership, global worker/date | Authoritative new daily exclusive Join primitive. Unique partial index tested on concurrent SHGs. No obligation-aware release, audit trail for changes or ATP capacity integration. |
| worker_memberships | New; unique member and worker/SHG, scoped verifier | Candidate worker-to-group links. Manual verified_by proof alone insufficient for consent; no exposed cross-group identity read. |
| workers | New; global opaque ID | Candidate global linkage root, no public attributes. No independent identity evidence or access policy. Never reveal other SHG membership through Busy results. |

## Decision on overlap

Freeze the legacy paths before adopting new canonical authority. Keep original IDs and histories and add compatibility bridges only where consumers require them. No third copy is needed for roles, production totals, payouts, idempotency or commitments. Self-references on movements, production rework and payout reversals express intentional history. They do not require a bulk delete strategy. Validate genealogies and state changes through controlled writes and retain reference evidence.

Use the catalog appendix for index presence. No production-size query plan was measured. Before deployment, validate measured access paths for scoped foreign-key checks, daily worker lookups, ledger aggregation and queue claims. Index proposals are workload contingent.
