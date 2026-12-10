# YuktiFlow agent tool handoff

The agent runs outside YuktiFlow. Import `LYZR_TOOLS.openapi.json` or fetch `GET /api/v1/agent-tools/openapi.json`. Set its server URL to the HTTPS backend origin plus `/api/v1/agent-tools`. Use a single FastAPI worker for this prototype because credentials are held in memory.

## Run credentials

An authenticated coordinator calls `POST /api/v1/agent-access/token` outside the agent. Send the normal coordinator bearer token to that endpoint and supply only the tools needed for this run.

```json
{"tools":["progress","recovery_preview"]}
```

```json
{"access_token":"<run-token>","token_type":"Bearer","expires_in":300}
```

Set `Authorization: Bearer <run-token>` on agent requests. Pass the token through the agent runner's secret configuration. Mint a fresh token per run. The token expires after five minutes or a backend restart. Coordinator deactivation or loss of coordinator access blocks subsequent requests. Do not send a coordinator session token or database credentials to the agent.

## Allowlist

| Scope | Method and path relative to the agent server | Request |
|---|---|---|
| `catalogue` | `GET /catalogue` | Optional `after_version` cursor. Up to 100 published entries. |
| `catalogue` | `GET /catalogue/{version_id}` | Published manufacturing version ID. |
| `fair_price` | `POST /fair-price` | `{"version_id":42,"quantity":3,"offered":"100.00"}` |
| `feasibility` | `POST /orders/{order_id}/feasibility` | `{"quote_revision":1}` for a current draft quote. |
| `progress` | `GET /orders/{order_id}/progress` | Order ID from the coordinator. |
| `recovery_preview` | `POST /orders/{order_id}/recovery-preview` | `{"allocation_id":83}` from a withdrawal risk. |

Illustrative progress response

```json
{"order_id":101,"items":[{"order_item_id":205,"planned":"3","reported":"1","collected":"1","accepted":"1","rejected":"0","rework_pending":"0"}],"risks":[{"cause":"member_unavailable","severity":"warning","reason":"Member withdrew with assigned work unreported.","allocation_id":83}],"missing_risk_evidence":[]}
```

Illustrative recovery preview response

```json
{"preview_only":true,"remaining":"3","alternatives":[{"option":1,"feasibility":"feasible","completion":"2026-12-11T11:15:00+05:30","quantity":"3","additional_cost":"0","deadline_impact_seconds":"0","reason":null}],"reason":null}
```

Show the feasibility label and missing inputs to the coordinator. Decimal amounts are serialized as strings. Recovery options omit member identifiers and execution IDs. The recovery preview reuses the coordinator simulator in a transaction that always rolls back, so previews create no durable plan, audit event or operational commitment. PostgreSQL sequence gaps are possible. Any action requires a fresh simulation in the coordinator workflow.

HTTP `401` means a missing or expired run token. `403` means a tool was outside the run allowlist. `404` covers inaccessible records. `409` means the evidence is stale or the scenario is unsupported. `422` means the request is malformed. Report the returned message and request ID.
