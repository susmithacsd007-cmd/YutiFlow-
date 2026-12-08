# YuktiFlow outstanding transaction work

Stage 1 remains open. Revisions yf20_013_inventory_transactions and yf20_014_lot_custody add operational writes to the existing lot, reservation, movement and audit records. No new business tables or columns. The active database was untouched.

| Requested workflow | Result |
| --- | --- |
| 1. Atomic multi-item confirmation | **Open.** The previous multi-item draft evaluation remains available. The PostgreSQL confirmation guard still rejects multiple lines. A consent-bearing, equipment-aware set of item-level workforce and stock commitments and a last-item rollback test remain required. |
| 2. Inventory transactions | **Verified for the supported cases.** An authorized coordinator can claim an eligible verified lot, record partial consumption/damage, transfer an entire free lot, hand over an entire committed lot to its assigned member and return it. Cancelling an unstarted eligible order releases all its existing lot and parent reservation balances atomically. Split-lot custody, finished-goods handling, and cancellation after recognized work, payments or dispatch remain open. |
| 3. Secure recovery execution | **Open.** The existing fingerprint and fail-closed approval guard remain. A locked simulation/approval protocol, consent evidence, and atomic effects remain required. No execution endpoint was enabled. |
| 4. Cash-ledger reconciliation | **Open.** The existing entitlement view remains usable. Verified customer/expense postings, authoritative cash and reserved funds, and reconciliation of legacy payments are still absent. |
| 5. Compensation correction | **Open.** The existing audited proposal remains collectable without rewriting original terms. Verified member consent, applicable collective approval and irreversible entitlement posting are still required. |

## Restricted API and safeguards

- POST /api/v1/orders/{identifier}/lot-claims creates a quantity claim against an existing same-SHG reservation and verified lot.
- POST /api/v1/orders/{identifier}/lot-activity consumes or records damage against a claim. A stable event key prevents a second stock movement when the HTTP key changes.
- POST /api/v1/inventory/lots/{lot_id}/custody moves the whole physical balance between locations without changing lot identity, unit cost or received quantity. It records immutable before/after custody in audit history. Handover requires a current allocation to the destination member and committed stock for that order. Return does not imply reversal of past consumption.
- POST /api/v1/orders/{identifier}/cancel validates expected version and reason and releases available lot and parent reservation balances in one transaction. It returns the number of released reservations, since adding quantities across different stock units would be misleading. Orders with work, production evidence, dispatch or non-void financial records need reconciliation before cancellation.
- Each API write uses existing idempotency and audit machinery. The new database functions revalidate a scoped active coordinator. Their execution is restricted to the private backend role; the authenticated actor ID and SHG scope use transaction-local settings. No active or historical financial data was modified.

## Evidence

- Under the restricted API login a synthetic 20 m lot was transferred, claimed, handed to its assigned member, consumed by 2 m and returned. The verified balance was 18 m and the parent reservation had 4 m remaining. Changing the HTTP idempotency key with the same activity event did not create a second ledger movement.
- In a separate fixture, a stale cancellation returned 409 and preserved its 6 m reservation. An injected failure at the final order status update rolled back the preceding release ledger and reservation changes. Two concurrent cancellation requests then produced one success and one conflict; repeating the winning key returned the original result. Final reservation balance was zero and physical stock remained 20 m.
- The tests use disposable PostgreSQL 16 synthetic databases. No external payment, active deployment or unconfigured policy was exercised.

## ER and acceptance

No new physical entities were introduced. Lot → location remains the canonical current custody FK. Lot → scoped claim → immutable activity → movement still tracks physical consumption. Secured custody posting records before/after locations in immutable audit history. Order cancellation closes scoped reservations; it does not delete historical movements or order records.

- [x] Authenticated whole-lot custody path for transfer, handover, consume and return.
- [x] Unstarted order-wide reservation release and transactional cancellation.
- [ ] Broader inventory acceptance including split-lot handling and cancellation with verified operational and financial effects.
- [ ] Atomic multi-item successful final commitment and rollback.
- [ ] Secure successful recovery execution and stale candidate rejection.
- [ ] Authoritative cash and expense reconciliation.
- [ ] Approved and consented compensation adjustment.
- [ ] Active database authentication, least-privilege role validation and verified backup recovery.

Schema and backend closure remain **NO-GO**. Active deployment remains **NO-GO**. The existing synthetic single-item hackathon workflow remains the verified prototype scope. See [observed PostgreSQL schema](postgresql-stage1-transactions-verified.sql).

## Regression totals

The final disposable run passed 39 backend tests and four frontend tests at revision yf20_014_lot_custody. Both transaction tests made authenticated requests using the restricted non-owner database login.
