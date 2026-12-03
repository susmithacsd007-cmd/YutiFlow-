# Coordinator journey and measurements

## Counting method

Counts cover the task itself, starting on the indicated screen. A fill, selection, click, checkbox, or explicit disclosure counts as one interaction. Browser automation navigation used to reset between tasks is excluded. These are observed scripted path counts or form estimates, labelled below; they are not completion times or participant metrics. A “screen” is a distinct route, so a disclosure or inline result stays on the same screen. Mandatory counts include required upstream choices but exclude optional fields. Some workflows were evaluated as separate slices rather than one uninterrupted new-tenant journey.

| Task | Screens | Actions | Mandatory inputs | Result and friction |
|---|---:|---:|---:|---|
| Standard sign-in | 1 | 3 | 2 | Passed. Email, password, submit. Local preview normally starts automatically; this audit uncovered the actual sign-in form. |
| SHG registration | 1 | 7 | 5 | Passed. Includes opening Administrative setup, typing the code, and submitting. Login is a separate step. |
| First-time Home to member setup | 2 | 1 link plus form | 2 | New-group Home and phone-free member registration passed as a slice. Name and work mode are needed, mode can be preselected. Test also entered a skill. |
| Member editing and availability | 1 | 7–8 estimated for a new capacity window | 5 | Editor and capacity sections inspected. Start, end, hours, capacity status and source create the window. Default schedule does not remove these dated-entry decisions. |
| Catalog, variant and pay setup | 1 setup route | Approximately 20–25 for a product with one material and a new attribute set | At least 2 product + 2 attribute set + 1 variant + 9 version/BOM | Form inspection estimate. Selection dependencies drive the count. Add a material in the adjacent setup section if one is not present. |
| Partial physical receipt | 1 | 3 from lot list | 1 | Expand the lot’s partial receipt, enter verified quantity and save. Required evidence is the expected lot context, already selected by the user. |
| Draft order and price evaluation | 2 | 7 | 5 | Passed. Enter customer, deadline, product, quantity and offered price, save, evaluate. Unit and production method are carried forward in the tested path. |
| Below-floor confirmation | 1 | 3 | 2 conditional | Passed. Button was disabled until acknowledgment and reason were supplied. The warning itself did not change order state. |
| Work allocation | 1 | 7–8 estimated | 7 incl. order | Choose order, task, confirmed window, quantity, start, end and agreement, then save. A default start reduces text entry. |
| Batch report → handover → inspection | 1 | Approximately 15–18 incl. opening work and changing stages | 3 per non-inspection stage, 6 inspection fields including outcomes; rejection reason conditional | Batch reference and quantity are repeatedly selected. Corrected happy/error run is recorded below. |
| Manual disruption and deadline approval | 1 | 10 | 3 report + 1 proposal date + 2 approval | Passed using text, selected order and issue, then Save; enter deadline and compare; enter agreement, tick confirmation and approve. No live Lyzr was needed. |
| Partial dispatch | 1 order detail | 4 estimate | 3 | Quantity, date, reference, save. Prerequisite is accepted undispatched stock. |
| Delivery closure | 1 order detail | 3 estimate | 2 | Full accepted dispatch must already exist. Evidence and acknowledgment required. Separate from financial approval. |
| Private statement and dispute cycle | 1 | Approximately 15 for order selection, revision, member selection and three review saves | 3 per review, including source | Verbal objection, resolution and renewed agreement are separate entries. No member login is required. |
| Collective approval | 1 | 6 | 5 | Meeting date, attendance, resolution, evidence and explicit checkbox. Requires all included member agreements first. |
| Payment recording | 1 | 3–5 | 4 incl. preselected method and kind | Amount and reference, then record. Actual payment is performed outside the application. |

## Guardrails and friction to verify next

- Repeat a full browser run with one newly registered tenant from empty inventory to payment. Do not count API-level release tests as browser user completion.
- Compare use by experienced and first-time coordinators. Track whether they can tell confirmed availability from estimated time and whether they read the quantity and unit before confirming.
- Use a real narrow device and a keyboard-only session to test scroll-to-focus, short targets, focus return and statement privacy.
- Simulate an intervening resource change while the recovery plan is open. Test whether the stale response helps the coordinator find Compare again. Exercise double submission and duplicate-reference recovery in the UI rather than relying on backend coverage.
- Test Telugu copy and supported device voices with speakers; English and Hindi availability is not evidence of Telugu usability.

## Recorded browser outcomes

The tested draft went through below-floor confirmation and a separate Work allocation. The production and earnings slices used an existing synthetic order. Report, handover and inspection passed. Attempting inspection before physical handover produced a quantity error; the process could then be completed in the correct stage order. Partial dispatch passed. The earnings slice then recorded a verbal objection, resolution and agreement, collective approval and payment. In print media, navigation was hidden and the selected statement was visible. Physical printing was outside the browser check.

A separate completion slice used combined entry, then recorded rework completion and reinspection. It dispatched the full accepted quantity, entered customer delivery evidence and closed the order. This confirms the individual browser path from accepted work to closure. [Rework](screenshots/interaction-rework.png) · [Closure](screenshots/interaction-closed-order.png)
Partial receipt also passed on a fresh copy. The three-action path returned HTTP 201. The manufacturing editor was inspected with a selected variant and saved versions; a new product and version were not submitted in the browser audit.
