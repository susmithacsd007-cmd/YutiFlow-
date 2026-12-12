"""Manual order intake and immutable B3 quotations."""

import json
from decimal import Decimal
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, Header
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from backend_pg.api.inventory import decimal_json, location
from backend_pg.api.manufacturing import calculated, stored_profile
from backend_pg.api.orders import Key, insert_supplemental_lines
from backend_pg.api.prototype import coordinator, fail, tenant
from backend_pg.services.operations import record, replay

router = APIRouter(prefix="/planned-orders")
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Price = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Line(Input):
    variant_id: int
    version_id: int
    quantity: Annotated[int, Field(strict=True, ge=1, le=100000)]
    offered_price: Price


class Draft(Input):
    buyer: Label
    contact: Label | None = None
    delivery_terms: Label
    delivery_location: Label
    deadline: AwareDatetime
    stock_location_id: int
    items: list[Line] = Field(min_length=1, max_length=20)


class Revision(Input):
    revision: Annotated[int, Field(strict=True, ge=1)]


class Edit(Draft, Revision):
    pass


def run(db, sql, params):
    return db.execute(text(sql), params)


def header(db, params, *, lock=False):
    row=run(db,"""SELECT * FROM orders WHERE shg_id=:shg AND id=:id
            AND planning_location_id IS NOT NULL"""+(" FOR UPDATE" if lock else ""),params).mappings().one_or_none()
    if row is None:
        fail(404,"planned_order_not_found","Planned order not found.")
    return dict(row)


def items(db, params):
    return [dict(row) for row in run(db,"""SELECT id,product_version_id,quantity,offered_unit_price
        FROM order_items WHERE order_id=:id AND shg_id=:shg ORDER BY is_legacy_line DESC,id""",params).mappings()]


def snapshot(db, params):
    row=header(db,params)
    fields=("id","order_no","customer_name","customer_contact","delivery_location","delivery_terms",
            "due_at","status","current_version","planning_location_id")
    return decimal_json({**{field:row[field] for field in fields},"items":items(db,params)})


def draft_values(db, scope, body):
    location(db,scope,body.stock_location_id)
    if body.deadline<=run(db,"SELECT now()",{}).scalar_one():
        fail(422,"invalid_deadline","Choose a future delivery deadline.")
    lines=[]
    for item in body.items:
        found=run(db,"""SELECT v.id FROM product_versions v JOIN product_variants a ON a.id=v.variant_id
            JOIN products p ON p.id=v.product_id
            WHERE v.shg_id=:shg AND v.id=:version AND a.id=:variant AND v.status='published'
            AND v.planning IS NOT NULL AND v.archived_at IS NULL AND p.archived_at IS NULL AND a.is_active""",
            {**scope,"version":item.version_id,"variant":item.variant_id}).scalar_one_or_none()
        if found is None:
            fail(422,"invalid_manufacturing_version","Choose an active published manufacturing version for the variant.")
        lines.append({"version":found,"quantity":item.quantity,"price":item.offered_price})
    return {**scope,**body.model_dump(exclude={"items","revision"}),**lines[0]},lines[1:]


@router.get("/{order_id}")
def get_order(order_id:int,data=Depends(tenant)):
    db,scope=data
    return snapshot(db,{**scope,"id":order_id})


@router.post("",status_code=201)
def create(body:Draft,key:Key,actor=Depends(coordinator),data=Depends(tenant)):
    db,scope=data
    prior,meta=replay(db,scope,actor,"b5.draft.create",key,body.model_dump(mode="json"))
    if prior:
        return prior["response"]
    values,remaining=draft_values(db,scope,body)
    order=run(db,"""INSERT INTO orders(shg_id,product_version_id,order_no,customer_name,customer_contact,
        delivery_terms,delivery_location,due_at,quantity,offered_unit_price,planning_location_id)
        VALUES(:shg,:version,:number,:buyer,:contact,:delivery_terms,:delivery_location,
        :deadline,:quantity,:price,:stock_location_id) RETURNING id""",
        {**values,"number":"YF-"+uuid4().hex}).scalar_one()
    insert_supplemental_lines(db,scope,order,remaining)
    result=snapshot(db,{**scope,"id":order})
    record(db,meta,order,result)
    db.commit()
    return result


@router.put("/{order_id}")
def edit(order_id:int,body:Edit,key:Key,actor=Depends(coordinator),data=Depends(tenant)):
    db,scope=data
    params={**scope,"id":order_id}
    prior,meta=replay(db,scope,actor,"b5.draft.edit",key,[order_id,body.model_dump(mode="json")])
    if prior:
        return prior["response"]
    row=header(db,params,lock=True)
    if row["status"]!="draft" or row["current_version"]!=body.revision:
        fail(409,"stale_draft","Reload the draft before editing.")
    values,remaining=draft_values(db,scope,body)
    run(db,"""UPDATE orders SET product_version_id=:version,customer_name=:buyer,customer_contact=:contact,
        delivery_terms=:delivery_terms,delivery_location=:delivery_location,due_at=:deadline,
        quantity=:quantity,offered_unit_price=:price,planning_location_id=:stock_location_id,
        current_version=current_version+1 WHERE shg_id=:shg AND id=:id""",{**values,"id":order_id})
    run(db,"DELETE FROM order_items WHERE order_id=:id AND shg_id=:shg AND NOT is_legacy_line",params)
    insert_supplemental_lines(db,scope,order_id,remaining)
    result=snapshot(db,params)
    record(db,meta,order_id,result)
    db.commit()
    return result


@router.get("/{order_id}/quotes")
def quotes(order_id:int,data=Depends(tenant)):
    db,scope=data
    params={**scope,"id":order_id}
    header(db,params)
    return [dict(row) for row in run(db,"""SELECT revision,order_version,snapshot FROM order_quote_revisions
        WHERE order_id=:id AND shg_id=:shg AND snapshot->>'status'='QUOTE_ONLY' ORDER BY revision""",params).mappings()]


def estimate_lines(db, scope, stock_location, deadline, order_items):
    available={}
    finished=run(db,"SELECT * FROM yf25_finished_available(:location,:needed)",
                 {"location":stock_location,"needed":deadline}).mappings()
    finished=[dict(lot) for lot in finished]
    for lot in finished:
        version=lot["product_version_id"]
        available[version]=available.get(version,Decimal(0))+lot["free"]
    lines=[]
    for item in order_items:
        version=item["product_version_id"]
        free=max(0,int(available.get(version,0)))
        stock=min(int(item["quantity"]),free)
        available[version]=Decimal(free-stock)
        quantity=int(item["quantity"])-stock
        profile=stored_profile(db,{**scope,"version":version})
        pricing=calculated(profile,quantity,item["offered_unit_price"]) if quantity else None
        lines.append({**item,"finished_stock_units":stock,"new_production_units":quantity,
                      "production_estimate":pricing,"finished_goods_cost_known":stock==0})
    agreed_value=sum((line["quantity"]*line["offered_unit_price"] for line in lines),Decimal(0))
    return decimal_json({"lines":lines,"agreed_value":agreed_value,"finished_stock_evidence":finished})


@router.post("/{order_id}/quotes",status_code=201)
def quote(order_id:int,body:Revision,key:Key,actor=Depends(coordinator),data=Depends(tenant)):
    db,scope=data
    params={**scope,"id":order_id}
    prior,meta=replay(db,scope,actor,"b5.quote",key,[order_id,body.revision])
    if prior:
        return prior["response"]
    row=header(db,params,lock=True)
    if row["status"]!="draft" or row["current_version"]!=body.revision:
        fail(409,"stale_draft","Reload the draft before requesting a quote.")
    estimate=estimate_lines(db,scope,row["planning_location_id"],row["due_at"],items(db,params))
    stored={"schema_version":1,"order":snapshot(db,params),**estimate,
        "pricing_exception_approved":False,"finished_stock_cost_treatment":"Historical finished stock cost is not estimated.",
        "status":"QUOTE_ONLY"}
    revision=run(db,"""INSERT INTO order_quote_revisions(shg_id,order_id,revision,order_version,snapshot,created_by)
        SELECT :shg,:id,coalesce(max(revision),0)+1,:version,CAST(:body AS jsonb),:actor
        FROM order_quote_revisions WHERE order_id=:id AND shg_id=:shg RETURNING revision""",
        {**params,"version":body.revision,"body":json.dumps(stored),"actor":actor.user_id}).scalar_one()
    result={"revision":revision,"order_version":body.revision,"snapshot":stored}
    record(db,meta,order_id,result)
    db.commit()
    return result

class Evaluate(Input):
    quote_revision: Annotated[int, Field(strict=True, ge=1)]


@router.post("/{order_id}/evaluations",status_code=201)
def evaluate(order_id:int,body:Evaluate,key:Key,actor=Depends(coordinator),data=Depends(tenant)):
    from backend_pg.services.order_evaluation import assess

    db,scope=data
    params={**scope,"id":order_id}
    prior,meta=replay(db,scope,actor,"b5.evaluate",key,[order_id,body.quote_revision])
    if prior:
        return prior["response"]
    order=header(db,params,lock=True)
    quoted=run(db,"""SELECT order_version,snapshot FROM order_quote_revisions
        WHERE order_id=:id AND shg_id=:shg AND revision=:revision AND snapshot->>'status'='QUOTE_ONLY'""",
        {**params,"revision":body.quote_revision}).mappings().one_or_none()
    if quoted is None or quoted["order_version"]!=order["current_version"] or order["status"]!="draft":
        fail(409,"stale_quote","Quote the current draft before evaluation.")
    result=assess(db,scope,order,quoted["snapshot"],body.quote_revision)
    revision=run(db,"""INSERT INTO order_quote_revisions(shg_id,order_id,revision,order_version,snapshot,created_by)
        SELECT :shg,:id,coalesce(max(revision),0)+1,:version,CAST(:body AS jsonb),:actor
        FROM order_quote_revisions WHERE order_id=:id AND shg_id=:shg RETURNING revision""",
        {**params,"version":order["current_version"],"body":json.dumps(result),"actor":actor.user_id}).scalar_one()
    response={"revision":revision,"snapshot":result}
    record(db,meta,order_id,response)
    db.commit()
    return response


@router.get("/{order_id}/evaluations")
def evaluations(order_id:int,data=Depends(tenant)):
    db,scope=data
    params={**scope,"id":order_id}
    header(db,params)
    return [dict(row) for row in run(db,"""SELECT revision,order_version,snapshot FROM order_quote_revisions
        WHERE order_id=:id AND shg_id=:shg AND snapshot->>'status'='EVALUATION' ORDER BY revision""",params).mappings()]

class Confirmation(Input):
    evaluation_revision: Annotated[int, Field(strict=True, ge=1)]
    fingerprint: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


@router.post("/{order_id}/confirm")
def confirm(order_id:int,body:Confirmation,actor=Depends(coordinator),data=Depends(tenant),
            key:Annotated[str|None,Header(alias="Idempotency-Key",min_length=8,max_length=128)]=None):
    from backend_pg.services.order_evaluation import assess

    db,scope=data
    params={**scope,"id":order_id}
    prior,meta=replay(db,scope,actor,"b5.confirm",key or body.fingerprint,[order_id,body.model_dump()])
    if prior:
        return prior["response"]
    order=header(db,params,lock=True)
    evaluated=run(db,"""SELECT order_version,snapshot FROM order_quote_revisions
        WHERE order_id=:id AND shg_id=:shg AND revision=:revision AND snapshot->>'status'='EVALUATION'""",
        {**params,"revision":body.evaluation_revision}).mappings().one_or_none()
    if (evaluated is None or evaluated["order_version"]!=order["current_version"]
        or evaluated["snapshot"]["fingerprint"]!=body.fingerprint or order["status"]!="draft"):
        fail(409,"stale_evaluation","Evaluate the current order again.")
    quote_revision=evaluated["snapshot"]["quote_revision"]
    quote=run(db,"""SELECT snapshot FROM order_quote_revisions WHERE order_id=:id
        AND shg_id=:shg AND revision=:revision AND snapshot->>'status'='QUOTE_ONLY'""",
        {**params,"revision":quote_revision}).scalar_one()
    current=assess(db,scope,order,quote,quote_revision)
    if current["fingerprint"]!=body.fingerprint or current["verdict"]!=evaluated["snapshot"]["verdict"]:
        fail(409,"stale_evaluation","Resources changed. Evaluate the order again.")
    if current["verdict"]!="PROVEN_FEASIBLE":
        fail(409,"order_not_proven_feasible","Resolve the evaluation limits before confirming.")
    lines=quote["lines"]
    if any(line["finished_stock_units"] and not line["finished_goods_cost_known"] for line in lines):
        fail(409,"finished_cost_policy_required","Approved finished-stock cost evidence is required to check the minimum selling price.")
    if any((line["production_estimate"] or {}).get("below_floor") for line in lines):
        fail(409,"pricing_exception_policy_required","Below-floor confirmations are disabled.")
    scheduled_tasks = {int(slot["stage"].split(":")[1]) for slot in current["schedule"]
                       if slot["member"] is not None}
    approved_tasks = set(run(db, "SELECT task_id FROM yf31_list_pay() WHERE approved_at IS NOT NULL", {}).scalars())
    if scheduled_tasks - approved_tasks:
        fail(409,"initial_compensation_approval_required",
             "Every assigned production task needs collectively approved compensation terms.")
    try:
        offer=run(db,"SELECT yf35_confirm(:id,:revision,:fingerprint)",
                  {**params,"revision":body.evaluation_revision,"fingerprint":body.fingerprint}).scalar_one()
        if offer is None:
            fail(409,"atomic_commitment_not_enabled","Only a single-item, single-stage piece-work order is supported.")
        response={"id":order_id,"status":"confirmed","offer_id":offer}
        record(db,meta,order_id,response)
        db.commit()
        return response
    except DBAPIError as exc:
        db.rollback()
        if getattr(exc.orig,"sqlstate",None) in {"P3001","P0001","23505","23514","40001","40P01"}:
            fail(409,"commitment_conflict","Resources changed. Evaluate the order again.")
        raise
