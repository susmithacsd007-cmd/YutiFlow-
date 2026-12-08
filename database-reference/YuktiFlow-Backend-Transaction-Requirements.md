# Backend transaction requirements for a separate development stage

These contracts govern future implementation. They are release gates, not claims that the current application supports these workflows. Preserve tenant context through transaction-local settings derived from authenticated identity.

| Workflow | Transaction boundary and lock order | Acceptance test |
| --- | --- | --- |
| Multi-item confirmation | Lock the order/version and selected quote. In a consistent order, lock stock, workers/time windows and equipment; validate and attach every item claim; promote once. SQL exclusion and item/task version FKs are backstops. Never bypass the legacy guard until the authoritative commit invariant exists. | Successful two-line confirmation includes reservations per line. Inject failure in the final line and prove that order status, all commitments and audit/outbox stay unchanged. Race two orders for the last stock and slot. |
| Raw and finished inventory | Order lock first where applicable. Lock lots and reservations in deterministic ID order, record conserved split-and-transfer events and exact custody. Consume and release with stable evidence. For cancellation reconcile payouts and work obligations first. | Split quantity, trace lineage, dispatch exactly reserved finished quantity only, and prove an invalid lot/claim or final status update rolls back all writes. |
| Cash | Resolve evidence identity before posting. Open from verified cutover, serialize by SHG cash advisory lock, distinguish commitments and actual postings and retain exact reversals. Reconcile or import legacy sources once. | Two simultaneous payments or expense commitments cannot spend the same available cash. Retry an uncertain external result via verified evidence and never charge twice. |
| Consent and earnings | Authenticate the actual member or use an approved assisted-consent protocol. Lock the allocation and entitlement; verify the exact proposal, the applicable collective policy and evidence; append an adjustment and audit atomically. | Unrelated actor, stale or wrong-member consent and duplicate adjustment fail. Accepted adjustment changes entitlement without rewriting the original rate. |
| Recovery | Lock the order and use a serializable transaction or a shared write boundary covering relevant new/removed resources. Recompute fingerprint and feasibility under that boundary. Check member, buyer and collective approval evidence bound to candidate and revision before applying once. | Change or add stock, workers, equipment or funds during approval and receive a stale conflict with no operational writes. Race two approvals and prove only one applies. |
| Outbox | Record committed events in the same transaction. Lease claims and record consumer identity plus event key before or atomically with effects. | Re-deliver a committed event after a worker restart and observe one effect only. |

No database passwords or synthetic authorization defaults belong in deployment configuration. The current coordinator role is intentionally denied access to future finance, consent and finished-stock storage.

## Revision 020 evidence contracts

- Confirmation must lock the order and stable shared resource parents before confirming. Compare the expected order version and active quote. Derive required material and capacity from the selected published versions, verify complete coverage including all order lines, create evidence for actual reservations and allocations, and commit the status and evidence together. A missing requirement, stale quote or concurrent resource change must cause the entire transaction to roll back. Leave the current confirmation guard in force until coverage is enforced.
- Compensation must lock the affected earning and payout commitments, verify linked-member consent and the applicable collective approval, preserve the original agreement, and post a uniquely identified adjustment that checks already approved and paid balances. An authorization reference at revision 020 records evidence but does not grant entitlement or change balances.
- Recovery must lock the order and shared parents that govern resource additions and removals, compare canonical state under lock, verify all required parties' consent, then apply and record approval, audit and execution in one transaction. Reject stale inputs, partial outcomes and replays. Keep the legacy approval path disabled.
- Financial intake must preserve the same trimmed business reference across posting sources. A retry must resolve the original posting, while a different posting using its evidence must fail. Corrections append a reversal with its own reference and its original transaction link.

## Revision 021 service cutover

Confirmation must lock the order and shared resource parents in a stable order, verify the expected revision and live quote, calculate every line's material and capacity requirements, and commit status, resource commitments and audit as one transaction. A stale quote or one missing line must roll everything back.

Compensation posting must validate policy, immutable agreement, linked member consent and the approved collective decision for that exact proposal. Lock the relevant entitlement and payout resources before determining the effective payable balance. Post at most once per authorization while preserving original terms and using the existing payout and cash caps. A revision 020 authorization with no collective link cannot authorize posting.

Recovery must lock the plan, order and shared resource parents before validating the complete consent set, current resource digest and deterministic feasibility. Write the recovery business event, evidence and operational changes within the same transaction. An event row or consent row alone cannot authorize execution. A revision 020 execution record with no consent or event link cannot establish execution. Keep the existing confirmation and recovery prohibitions until each cutover contract passes positive, stale-input, concurrent and rollback tests.

## Independent review follow-up for revision 021

Initial backend foundation can use the restricted role for coordinator lookup via yf20_auth_account and tenant-scoped dashboard, members, catalogue, order and inventory reads. The service must verify the password, derive tenant and actor from authenticated identity, and set both transaction-locally. Database clients that can connect as the shared runtime role can set the scope themselves. Keep that credential server-side and never use a request-supplied tenant ID as authorization.

Permission backlog by module:

- Identity and settings: test actual API pool reuse across tenants after commit and rollback, login error handling and each authorized settings write.
- Workers, stakeholders and catalogue: verify scoped writes, global worker privacy and role checks for profile publishing and management.
- Orders and inventory: test foreign IDs in privileged helper calls, stale versions, idempotency and concurrent contention. Lot claim balance is not granted to the runtime role. Decide on a narrow authorized read path when the feature needs it.
- Production and quality: verify report, collection, inspection, correction and dispatch grants and denial across tenants and stages.
- Finance, earnings and collective payout: test scoped service operations, protection of private tables, member statement identity and approval separation.
- Recovery, business events and audit: verify candidate and consent scope, stale execution rejection and actor and history visibility. Keep the current execution guard.

Inventory write contract:

1. Begin a transaction, derive scope and actor, and lock the order and shared resources consistently. Validate version, item, unit and quantity. Record the demand in material_reservations and assign specific stock through material_lot_commitments. Attach order_commitment_proofs only as relationships to the applicable quote and resource. Proof rows contain no stock quantity.
2. Record consumption or damage once through yf20_order_lot_activity, with a stable payload-bound event key. Its trigger creates one linked negative inventory_movements row. The unique movement activity link prevents a duplicate posting. Use the existing cancellation path for eligible unstarted orders. Release activity increases qty_released without moving physical stock. Use the existing custody function for supported whole-lot transfers.
3. Physical lot balance is received quantity plus inventory movement deltas. Reservation remaining is reserved minus released minus net consumption. Lot claim remaining is the commitment minus its recorded activity. Read each balance at its own level. Do not sum evidence, reservations or movements together as independent stock deductions. Verify all expected effects and commit or roll back together. Leave unsupported returns and custody transitions gated until their service path is verified.

Evidence: the existing direct RLS test passed. An independently connected restricted login also passed no-context, scoped foundation reads, cross-SHG item read and order update denial, password-column denial and rollback scope clearing. The older connection-reuse test stopped at its fixture assertion because the disposable database contained five SHGs instead of two. The current RLS test and direct login probe covered the requested scope checks. No database or migration change was needed.
