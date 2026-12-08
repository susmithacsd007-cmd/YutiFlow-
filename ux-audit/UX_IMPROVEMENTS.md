# YuktiFlow usability review

## Baseline

The review used Edge at 360 px and 1440 px and a disposable copy of the Stage 10 synthetic database. The original file was not written. All 34 backend tests passed before frontend changes.

Verified baseline findings:

- Home placed the actionable alerts underneath a large welcome area, metrics, orders and inventory. It repeated the Orders navigation.
- The order list showed an item count without saying what was ordered, and every row repeated the same button.
- Opening allocation from an order still required selecting that same order. Earnings and Work had independent empty selections.
- Product selection still required manually selecting a production version even where the latest version was already available.
- Work presented an internal allocation identifier as the batch-entry trigger. The full batch history competed with the entry flow.
- Yukti AI presented two editable descriptions and grouped local extraction and Lyzr preview as competing actions. The default Other could be saved without the operator selecting a classification.
- At the tested widths, the inspected routes had no horizontal overflow before the changes. No conclusion about usability in a real SHG follows from that result.

## Changes

- Home now starts with alerts. It groups matching alerts without dropping distinct reasons, preserves source labels, and links to the relevant order, Work, member availability, or investigation screen. Accepted output, due dates, remaining days and member availability remain distinct.
- Order cards use real product labels, quantities, customer references and deadlines. The new-order form selects the latest available production method by default, with historical choices under Advanced. Price and delivery checks have separate headings. Below-price confirmation retains the explicit acknowledgement and reason.
- Work, Earnings and Yukti AI reuse an order reference in the URL when following contextual links. Work and Earnings validate against the authenticated list, and the reference is not saved to browser storage. A sign-out replaces the route with sign-in.
- Work exposes a named Update work button and preserves distinct reporting, handover, inspection and rework operations. Production names and alert member names are included from existing database records. Batch history opens separately, and the correction explains its effect on totals.
- Yukti AI uses one editable description, one main local-check action, explicit issue selection when ambiguous and one confirmation. Email paste and voice remain optional. The Lyzr preview is under technical details. Verified recovery keeps the suggested deadline change, agreement and unknown metrics visible, with detailed resources expandable.
- Setup uses familiar product and stock terms and separates the administrative registration code. Product publishing explains the effect on future orders. Default schedules remain reference data; exceptions and dated capacity use the same validated flows.
- Earnings accepts order context, has a helpful empty state, displays a group approval progress indicator and explicitly labels payment recording as a payment already made. Printing design remains restricted to the selected statement.
- Home, Orders, Work and Production share English date and unit formatting helpers. Other date fields and localization remain as implemented; browser datetime input semantics and stored timestamps are preserved.

## Files

Backend read-only display changes are in stage08_production.py. Frontend changes are in App.tsx, styles.css, api/orderContext.ts, components/Layout.tsx, orderDisplay.tsx, ProductionPanel.tsx, RecoveryPanel.tsx, and pages/Home.tsx, Orders.tsx, NewOrder.tsx, OrderDetail.tsx, Work.tsx, YuktiAI.tsx, Setup.tsx, Register.tsx and Earnings.tsx.

Screenshots and measured DOM counts are stored under [before](ux-review/before) and [after](ux-review/after). DOM counts include controls inside closed disclosures. They are not counts of fields a coordinator must touch.

## Interaction counts for the checked paths

| Workflow | Before | After |
| --- | --- | --- |
| Open Work for a known order and select it | Open Work, then select order: 2 actions | Record work from the order: 1 action; refresh preserves context |
| Choose a product with a default production method | Choose product and version: 2 selections | Choose product: 1 selection; Advanced remains available |
| Describe a problem in Yukti AI | 2 editable descriptions | 1 editable description reused for review |
| View a dashboard alert reason | Open alert detail: 1 action | Reason is visible: 0 actions |

## Limits and unchanged behavior

Real coordinators were not interviewed or observed, so improvements to comprehension, comfort and speed remain hypotheses until field testing. The existing synthetic data and mock/live distinction remain. This pass preserves database migrations, current business validations, request idempotency, production and inventory accounting, cross-SHG scope, historical pricing, payment safeguards, and the Lyzr architecture. Unsupported multi-item confirmation and additional recovery strategies are still unavailable. Telugu audio, physical printing, screen-reader testing across devices and live Lyzr verification were outside this pass. The member setup still uses an expandable editor rather than a multi-step wizard. Default schedule auto-fill, an aggregate earnings inbox, and app-wide date and language standardization remain follow-up work.

## Verification results

- 34 backend tests passed before changes and 34 passed after changes. The suites include synthetic end-to-end registration through payment, no-phone members, immutable product versions, inventory protection, production/rework, stale recovery, dispatch, payments, cross-SHG access, and transactional failures.
- Edge Playwright captured 14 routes or workflow states before and after at 360 px and 1440 px, for 56 PNGs. Captures include login, registration, Home, all three setup sections, orders, draft creation, price/delivery, Work, dispatch, Yukti AI, recovery, and earnings. The after run also checked keyboard activation of Record work, refresh of order context, the default production method, one recovery description, and the approval gate. These were screen and targeted interaction checks, not complete browser replay of every backend write.
- No horizontal overflow or unhandled page errors in the captured flows. TypeScript and the production bundle passed in the isolated official Rollup WebAssembly checkout. The workspace's native Rollup restriction is unchanged. There is no configured lint or repository frontend test script.
