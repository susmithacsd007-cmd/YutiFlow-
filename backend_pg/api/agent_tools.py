"""Run-scoped, read and simulation tools for an external agent."""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.openapi.utils import get_openapi
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from backend_pg.api import manufacturing, planned_orders, production
from backend_pg.api.prototype import coordinator, fail, profile, session_factory, tenant
from backend_pg.core.security import Coordinator, SessionCapacityReached
from backend_pg.services.order_evaluation import assess

tools = APIRouter()
access = APIRouter()
tool_bearer = HTTPBearer(auto_error=False, scheme_name="AgentRunToken")
Tool = Literal["catalogue", "fair_price", "feasibility", "progress", "recovery_preview"]
TOOL_TTL = 300
Identifier = Annotated[int, Field(gt=0, le=9223372036854775807)]
PathId = Annotated[int, Path(gt=0, le=9223372036854775807)]


@dataclass(frozen=True)
class ToolActor(Coordinator):
    allowed_tools: tuple[str, ...] = ()


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class ToolGrant(Contract):
    tools: Annotated[list[Tool], Field(min_length=1, max_length=5)]


class ToolCredential(Contract):
    access_token: str
    token_type: Literal["Bearer"]
    expires_in: int


@access.post("/agent-access/token", response_model=ToolCredential)
def issue_tool_token(body: ToolGrant, request: Request, response: Response, actor=Depends(coordinator), data=Depends(tenant)):
    token = grant_tools(request, actor, body.tools)
    response.headers["Cache-Control"]="no-store"
    return ToolCredential(access_token=token,token_type="Bearer",expires_in=TOOL_TTL)


def grant_tools(request, actor, allowed):
    grant = ToolActor(actor.user_id, actor.shg_id, actor.name, actor.role, tuple(sorted(set(allowed))))
    try:
        return request.app.state.tool_sessions.issue(grant)
    except SessionCapacityReached:
        fail(429,"tool_sessions_full","Too many active agent runs.")


@contextmanager
def tool_transaction(request, token, tool: Tool):
    actor = request.app.state.tool_sessions.get(token) if token else None
    if actor is None:
        fail(401,"tool_authentication_required","Obtain a current agent run token from the coordinator.")
    if tool not in actor.allowed_tools:
        fail(403,"tool_not_allowed","This run is not authorized for that tool.")
    with session_factory(request)() as db:
        try:
            if tool != "recovery_preview":
                db.execute(text("SET TRANSACTION READ ONLY"))
            profile(db,actor)
            yield db, {"shg":actor.shg_id}
        finally:
            db.rollback()


def tool_access(tool: Tool):
    def dependency(request: Request, credentials: HTTPAuthorizationCredentials | None=Depends(tool_bearer)):
        with tool_transaction(request, credentials.credentials if credentials else None, tool) as data:
            yield data
    return dependency


class CatalogueEntry(Contract):
    product_id: Identifier
    product: str
    variant_id: Identifier
    variant: str
    version_id: Identifier
    version: int
    unit: str


class StageSummary(Contract):
    name: str
    kind: Literal["active", "passive"]
    required_skill: str | None


@tools.get("/catalogue", response_model=list[CatalogueEntry])
def catalogue(after_version: Annotated[int, Query(ge=0,le=9223372036854775807)]=0,
              data=Depends(tool_access("catalogue"))):
    db,scope=data
    return [dict(row) for row in manufacturing.run(db,"""
        SELECT p.id AS product_id,p.name AS product,v.id AS variant_id,v.variant_name AS variant,
            m.id AS version_id,m.version_no AS version,m.finished_unit AS unit
        FROM product_versions m JOIN product_variants v ON v.id=m.variant_id AND v.shg_id=m.shg_id
        JOIN products p ON p.id=v.product_id AND p.shg_id=v.shg_id
        WHERE m.shg_id=:shg AND m.id>:after AND m.status='published' AND m.planning IS NOT NULL
            AND m.archived_at IS NULL AND p.archived_at IS NULL AND v.is_active
        ORDER BY m.id LIMIT 100
    """,{**scope,"after":after_version}).mappings()]


def published_profile(data, version_id):
    db,scope=data
    row=manufacturing.stored_profile(db,{**scope,"version":version_id})
    if row["status"]!="published" or row["archived_at"] is not None or row["planning"] is None:
        fail(404,"profile_not_found","Published manufacturing profile not found.")
    return row


class ManufacturingProfile(Contract):
    version_id: Identifier
    unit: str
    stages: list[StageSummary]


@tools.get("/catalogue/{version_id}", response_model=ManufacturingProfile)
def profile_summary(version_id: PathId,data=Depends(tool_access("catalogue"))):
    row=published_profile(data,version_id)
    return {"version_id":version_id,"unit":row["finished_unit"],"stages":[
        {key:stage[key] for key in ("name","kind","required_skill")} for stage in row["stages"]]}


class PriceInput(Contract):
    version_id: Identifier
    quantity: Annotated[int,Field(strict=True,ge=1,le=100000)]
    offered: Annotated[Decimal,Field(ge=0,max_digits=12,decimal_places=2)]


class FairPrice(Contract):
    status: Literal["ESTIMATE"]
    total_cost: Decimal
    minimum_price: Decimal
    target_price: Decimal
    below_floor: bool


@tools.post("/fair-price", response_model=FairPrice)
def price(body: PriceInput,data=Depends(tool_access("fair_price"))):
    row=published_profile(data,body.version_id)
    estimate=manufacturing.calculated(row,body.quantity,body.offered)
    if estimate["status"]!="ESTIMATE":
        fail(409,"pricing_unavailable","The published profile lacks verified pricing inputs.")
    return FairPrice(**{key:estimate[key] for key in FairPrice.model_fields})


class FeasibilityInput(Contract):
    quote_revision: Identifier


class Feasibility(Contract):
    verdict: Literal["PROVEN_FEASIBLE","PROVEN_INFEASIBLE","CONDITIONALLY_FEASIBLE","INSUFFICIENT_DATA","UNKNOWN"]
    estimated_completion: datetime | None
    estimated_cash_required: Decimal
    binding: list[str]
    missing: list[str]


@tools.post("/orders/{order_id}/feasibility", response_model=Feasibility)
def feasibility(order_id: PathId, body: FeasibilityInput,data=Depends(tool_access("feasibility"))):
    _, result = evaluate_quote(order_id, body.quote_revision, data)
    return {key:result[key] for key in Feasibility.model_fields}


def evaluate_quote(order_id, revision, data):
    db,scope=data
    params={**scope,"id":order_id,"revision":revision}
    order=planned_orders.header(db,params)
    quoted=planned_orders.run(db,"""SELECT order_version,snapshot FROM order_quote_revisions
        WHERE order_id=:id AND shg_id=:shg AND revision=:revision AND snapshot->>'status'='QUOTE_ONLY'""",
        params).mappings().one_or_none()
    if quoted is None or quoted["order_version"]!=order["current_version"] or order["status"]!="draft":
        fail(409,"stale_quote","Quote the current draft before simulation.")
    return quoted["snapshot"], assess(db,scope,order,quoted["snapshot"],revision)


class ItemProgress(Contract):
    order_item_id: Identifier
    planned: Decimal
    reported: Decimal
    collected: Decimal
    accepted: Decimal
    rejected: Decimal
    rework_pending: Decimal


class RiskSummary(Contract):
    cause: str
    severity: Literal["critical","warning"]
    reason: str
    allocation_id: Identifier | None=None


class Progress(Contract):
    order_id: Identifier
    items: list[ItemProgress]
    risks: list[RiskSummary]
    missing_risk_evidence: list[str]


@tools.get("/orders/{order_id}/progress", response_model=Progress)
def progress(order_id: PathId,data=Depends(tool_access("progress"))):
    result=production.progress(order_id,data)
    risks=[{**{key:risk[key] for key in ("cause","severity","reason")},
            "allocation_id":risk["evidence"].get("allocation_id")} for risk in result["risks"]]
    return {key:result[key] for key in ("order_id","items","missing_risk_evidence")} | {"risks":risks}


class RecoveryInput(Contract):
    allocation_id: Identifier


class RecoveryOption(Contract):
    option: int
    feasibility: Literal["feasible","conditional","infeasible"]
    completion: datetime
    quantity: Decimal
    additional_cost: Decimal
    deadline_impact_seconds: Decimal
    reason: str | None


class RecoveryPreview(Contract):
    preview_only: Literal[True]
    remaining: Decimal
    alternatives: list[RecoveryOption]
    reason: str | None


@tools.post("/orders/{order_id}/recovery-preview", response_model=RecoveryPreview)
def recovery_preview(order_id: PathId, body: RecoveryInput,data=Depends(tool_access("recovery_preview"))):
    db,_=data
    # B8 generates planning rows in this transaction. The gateway always rolls them back.
    result=production.write(db,"SELECT yf38_simulate(:order,:allocation)",
                            {"order":order_id,"allocation":body.allocation_id})
    alternatives=[{"option":index,**{key:option[key] for key in RecoveryOption.model_fields if key!="option"}}
                  for index,option in enumerate(result["alternatives"],1)]
    return {"preview_only":True,"remaining":result["remaining"],"alternatives":alternatives,"reason":result["reason"]}


@access.get("/agent-tools/openapi.json", include_in_schema=False)
def tool_openapi():
    schema=get_openapi(title="YuktiFlow agent tools",version="1.0.0",routes=tools.routes)
    schema["servers"]=[{"url":"/api/v1/agent-tools"}]
    return schema
