# Prioritized improvements

## Necessary usability corrections

| # | Page | Current problem | User impact | Recommended correction | Priority | Complexity | Evidence | Screenshot |
|---:|---|---|---|---|---|---|---|---|
| 1 | Registration / Home | Required setup code is hidden and first-time setup is spread across routes. | New coordinators can stall before saving useful records. | Explain code upfront and show a linked setup checklist for incomplete groups. | Critical | Medium | Observed | [Registration](screenshots/1440-registration.png) |
| 2 | Work | Production stages appear as counts and actions without a clear next-stage handoff. | Reported, received and accepted units can be confused. | Show batch stage, outstanding quantity and the next valid action together. | Critical | Medium | Observed | [Work](screenshots/360-work.png) |
| 3 | Materials | Catalog, stock, lots and operational actions compete on one page. | Incoming stock or a wrong lot may be selected during a rushed update. | Lead with verified available stock, then a material-scoped action with unit, lot and exact balance. | Critical | Medium | Observed | [Materials](screenshots/1440-materials.png) |
| 4 | Orders | Multi-item drafts can look like fully confirmable work. | Coordinators spend time on a path blocked at confirmation. | Put the one-item release limit beside Add item, and keep multi-item draft support explicit. | Important | Low | Observed | [New order](screenshots/1440-new-order.png) |
| 5 | Allocation | Users supply order, task, slot, quantity, and dates separately. | Incorrect member or time selection takes more effort to detect and correct. | Carry context from order detail; prefill one valid interval and explain shortages beside the input. | Important | Medium | Observed | [Work](screenshots/1440-work.png) |
| 6 | Yukti AI | Local interpretation and live-provider invocation appear at different levels. | Users may attribute the built-in check to AI, or miss the manual fallback when the provider fails. | Name the local check explicitly, show provider status near it, and keep diagnostics collapsed. | Important | Low | Observed | [AI error](screenshots/interaction-ai-unavailable.png) |
| 7 | Recovery | Saving a disruption, proposing a deadline and committing a change are distinct but spread out. | The coordinator may expect approval to reschedule work. | Show a plain before/after deadline and a one-line list of effects immediately above approval. | Important | Low | Observed | [Recovery comparison](screenshots/interaction-recovery-compare.png) |
| 8 | Earnings / payments | Private statement and payment recording depend on the selected member and revision. | A shared screen or a selection mistake could reveal or record the wrong person's information. | Make the selected person and remaining balance prominent, use explicit close/clear and require a final review of a recorded payment. | Critical | Medium | Observed interface; user risk requires field validation | [Earnings](screenshots/1440-earnings.png) |
| 9 | Mobile and keyboard | Fixed bottom navigation and dense forms use much of the visible area. | Focused controls and compact targets may be harder to reach. | Verify focus scrolling, skip navigation and return focus. Enlarge compact weekday and inline targets using their label hit areas. | Important | Medium | Observed layout; keyboard behavior requires additional validation | [Mobile Home](screenshots/360-home.png) |
| 10 | Language support | Recovery offers Hindi and English, and many other screens are English-first. | Telugu-speaking coordinators may need assisted translation. | Validate a Telugu glossary with coordinators and offer tested text before promising device speech. | Important | High | Observed language options; terminology requires field validation | [AI mobile](screenshots/360-yukti-ai.png) |

## Optional enhancements

- Compare grouped versus expanded Home alerts with coordinators before changing overall layout.
- Add reusable common confirmation wording only where staff repeatedly enter the same source or note.
- Consider draft recovery across reloads or session expiry after testing connectivity and shared-device privacy expectations.
