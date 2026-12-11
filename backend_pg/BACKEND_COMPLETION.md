# YuktiFlow PostgreSQL backend readiness

**GO to freeze the backend for frontend integration of the supported MVP.** The authenticated order-to-payout test passed independently and in full discovery on disposable PostgreSQL 16. A withdrawal moved only two unreported units to the replacement. Both members earned and received ₹24 for two accepted units each. The batch and material-claim balances were preserved. Two distinct orders competed for the same resources. One confirmed and the other remained a draft.

Migration `yf20_039_reconcile_funding` transfers the funded portion of an approved piece payout from its existing order hold into payout obligations. Recording payment reduces recorded cash and the approved obligation once each. Unrelated expense commitments remain intact. The completed recovery order paid ₹48 without another reduction in free cash. Unspent order funding remains held under existing rules.

## Verification

- `python -m unittest backend_pg.tests.test_manufacturing_postgresql -v` passed the complete authenticated journey.
- `python -m unittest discover -s backend_pg/tests -v` passed all 78 tests on fresh disposable PostgreSQL 16.16 with zero failures, errors or skips. API integration tests used restricted runtime credentials. Owner access was used for fixture setup and database assertions. All seven previously non-passing cases were resolved through test-only corrections.
- The active database was untouched. The Alembic head is `yf20_039_reconcile_funding`.

| Previously non-passing test | Classification | Fixture correction |
| --- | --- | --- |
| `test_procurement_stock_and_idempotency` | Shared fixture | Create the foreign material in the seeded isolation SHG. |
| `test_parent_backfill_and_actor_scope` | Shared fixture | Verify the exact backfilled role of each seeded account. Retain cross-SHG recorder rejection. |
| `test_payout_requires_votes_limits_partial_payments_and_audits_reversals` | Shared fixture | Use a dedicated funded SHG inside the rolled-back test. |
| `test_entitlement_view_reconciles_partial_payment_and_reversal` | Shared fixture | Create an unused allocation and an explicit cash receipt inside the rolled-back test. |
| `test_create_quote_confirm_and_allocate` | Test environment | Start the API using the restricted runtime URL. |
| `test_simultaneous_cross_group_join_has_one_winner` | Shared fixture | Use one known actor from each seeded SHG. |
| `test_scope_clears_when_connection_is_reused` | Shared fixture | Reuse one connection across the two known seeded tenants. |

## Supported MVP

| Area | Supported workflow | Integration boundary |
| --- | --- | --- |
| Access and setup | Coordinator sessions, linked member sessions, onboarding, Settings, private My Work | Account linking, initial voter roster and opening cash need a synthetic operator fixture |
| Catalogue and orders | Published manufacturing profiles, deterministic pricing, draft quotes, feasibility, single-item confirmation | Multi-item drafts and evaluations remain available. Confirmation supports one active final stage and approved per-start piece rates |
| Production | Member reports, coordinator collection and inspection, early partial inspections, reinspection, progress and four on-demand risks | No general stage orchestration or automatic alert jobs |
| Earnings | Positive inspection evidence, group ballots, approval, cash/UPI recording, private statements and payment responses | No transfers, advances, profit distribution, or dispute resolution |
| Recovery | Withdrawal, replacement simulation, consent from both members, atomic reassignment at the existing rate | Same deadline, same batch, available reserved materials and no setup time |
| Agent | Scoped catalogue, pricing, feasibility, progress and recovery preview | External agent configuration and deployment are separate. One backend worker |

## Frontend API inventory

Paths below are relative to `/api/v1`. GET `/openapi.json` on the backend origin for methods, payload schemas and the full API inventory.

| Surface | Routes |
| --- | --- |
| Session and setup | `/auth/login`, `/auth/me`, `/auth/logout`, `/onboarding/*`, `/shg`, `/settings` |
| Workforce and stock | `/members/*`, `/workforce/*`, `/inventory/*` |
| Manufacturing | `/catalog/products/*`, `/catalog/profiles/*`, `/initial-pay/approvals/*`, `/me/initial-pay/approvals/*` |
| Orders and work | `/planned-orders`, `/planned-orders/{id}/quotes`, `/planned-orders/{id}/evaluations`, `/planned-orders/{id}/confirm`, `/me/work-offers`, `/me/work-offers/{id}/accept`, `/me/work` |
| Production | `/me/work/{id}/production`, `/me/production`, `/production/reports/{id}/collections`, `/production/collections/{id}/inspections`, `/production/orders/{id}/progress` |
| Recovery | `/production/orders/{id}/recovery/simulations`, `/me/recovery/candidates/{id}/consent`, `/recovery/candidates/{id}/members/{member}/consent`, `/recovery/candidates/{id}/execute` |
| Settlement | `/earnings/inspections/{id}/verify`, `/payouts/proposals`, `/me/payouts/proposals/{id}/vote`, `/payouts/proposals/{id}/approve`, `/payouts/items/{id}/payments`, `/me/earnings`, `/me/payments/{id}/response` |
| Agent | `/agent-access/token`, `/agent-tools/openapi.json`, [agent handoff](LYZR_INTEGRATION.md) |

The legacy `/dashboard` and `/orders` contracts remain available. Use `/planned-orders` for the verified workflow. Keep the bearer session in the frontend auth layer, preserve idempotency keys across retries, and show HTTP 409 as a request to refresh the relevant quote, evaluation, payout or candidate.

## Start the backend

From the repository root, use Python 3.12 and a PostgreSQL 16 database at the verified Alembic head. Migrate using the database owner before launching the application. Run the API with a separate login that inherits `yukti_runtime`. Supply its credentials outside the repository as shown in `.env.example`.

```powershell
python -m pip install -r backend_pg/requirements.txt
# Set DATABASE_URL to the restricted runtime login before starting FastAPI.
python -m uvicorn backend_pg.main:app --host 127.0.0.1 --port 8001
```

Check `http://127.0.0.1:8001/ready`, then open `/docs` on the same origin. The gateway uses one process for run-token storage.

## Prepare disposable synthetic data

1. Create an empty disposable PostgreSQL 16 database named `yuktiflow_demo`.
2. Using its owner, run `postgres-v3.1-baseline.sql`, `001-product-variants-order-items.sql`, `002-disruption-tenancy-member-links.sql`, then `seed-postgres-demo.sql` with `psql -v ON_ERROR_STOP=1`. For date-sensitive legacy tests, replace the historical allocation day and order deadlines with future dates in a disposable copy of the seed. Keep verified opening stock available before testing.
3. Enable the synthetic coordinator using a locally generated `stage07_auth.password_hash("yukti-demo")` for `coordinator@synthetic.invalid` within the seeded SHG. The seed deliberately leaves this account disabled in `yuktiflow_demo`. Do this only in the disposable database.
4. Set `DATABASE_URL` to the disposable owner's SQLAlchemy URL and run `python -m alembic upgrade head`. Create a separate PostgreSQL login with `IN ROLE yukti_runtime` and no owner or bypass privileges.
5. For the API acceptance test, keep the owner URL in `DATABASE_URL`, set `YUKTI_RUNTIME_TEST_URL` to the separate login for that same database, set `YUKTI_DISPOSABLE_TEST=1`, and run `python -m unittest backend_pg.tests.test_manufacturing_postgresql -v`. The test creates its own labelled product, stock, confirmed availability, linked members, voting roster and cash opening. Workflow transitions run through authenticated APIs. It changes disposable data, so use a fresh seed to replay a clean demo.
