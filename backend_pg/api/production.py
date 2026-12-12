"""Reporting, physical collection and quality decisions."""

from decimal import Decimal
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from backend_pg.api.member_work import member_transaction
from backend_pg.api.inventory import balance_for
from backend_pg.api.orders import Key
from backend_pg.api.prototype import fail, tenant

router = APIRouter()
Quantity = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=3)]
Evidence = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Report(Input):
    batch_id: int
    mode: Literal["incremental", "complete"]
    quantity: Quantity | None = None


class AssistedReport(Report):
    evidence: Evidence


class Collection(Input):
    quantity: Quantity


class Inspection(Input):
    accepted: Quantity
    rejected: Quantity
    rework: Quantity
    reinspection_of_id: int | None = None
    reason: Evidence | None = None
    location_id: int | None = None


def write(db, statement, params):
    try:
        result = db.execute(text(statement), params).scalar_one()
    except IntegrityError as exc:
        if getattr(exc.orig, "sqlstate", None) in {"23503", "23505", "23514"}:
            fail(409, "production_conflict", "The operation conflicts with current production evidence.")
        raise
    if result is None:
        fail(404, "production_not_found", "Production record not found.")
    return result


def report(db, allocation, member, body, key, evidence):
    return write(db, "SELECT yf33_report(:allocation,:batch,:member,:mode,:quantity,:key,:evidence)",
                 dict(allocation=allocation, batch=body.batch_id, member=member, mode=body.mode,
                      quantity=body.quantity, key=key, evidence=evidence))


@router.post("/me/work/{allocation}/production", status_code=201)
def direct(allocation: int, body: Report, key: Key, db=Depends(member_transaction)):
    result = report(db, allocation, None, body, key, None)
    db.commit()
    return result


@router.get("/me/production")
def history(allocation: int | None = None, db=Depends(member_transaction)):
    return list(db.execute(text("SELECT * FROM yf33_history(:allocation)"), {"allocation": allocation}).scalars())


@router.post("/members/{member}/work/{allocation}/production", status_code=201)
def assisted(member: int, allocation: int, body: AssistedReport, key: Key, data=Depends(tenant)):
    db, _ = data
    result = report(db, allocation, member, body, key, body.evidence)
    db.commit()
    return result


def quality(db, kind, parent, body, key):
    result = write(db, "SELECT yf33_quality(:kind,:parent,:key,CAST(:payload AS jsonb))",
                   dict(kind=kind, parent=parent, key=key, payload=body.model_dump_json()))
    db.commit()
    return result


@router.post("/production/reports/{report_id}/collections", status_code=201)
def collect(report_id: int, body: Collection, key: Key, data=Depends(tenant)):
    return quality(data[0], "collect", report_id, body, key)


@router.post("/production/collections/{collection_id}/inspections", status_code=201)
def inspect(collection_id: int, body: Inspection, key: Key, data=Depends(tenant)):
    return quality(data[0], "inspect", collection_id, body, key)


@router.get("/production/orders/{order_id}/progress")
def progress(order_id: int, data=Depends(tenant)):
    db, scope = data
    params = {**scope, "order": order_id}
    order = db.execute(text("""
        SELECT due_at, status, planning_location_id
        FROM orders WHERE id=:order AND shg_id=:shg
    """), params).mappings().one_or_none()
    if order is None:
        fail(404, "order_not_found", "Order not found.")
    items = [dict(row) for row in db.execute(text("SELECT * FROM yf34_item_progress(:order)"),params).mappings()]
    risks, missing = active_risks(db, params, order, items)
    return {"order_id":order_id,"items":items,"risks":risks,"missing_risk_evidence":missing,
            "source":"staged_final_task_evidence"}


def risk_clock():
    return datetime.now(timezone.utc)


def active_risks(db, params, order, items):
    if order["status"] not in {"confirmed","in_production"}:
        return [], []
    now = risk_clock()
    risks = {}
    missing = []
    unfinished = [item for item in items if item["accepted"] < item["planned"]]

    def add(cause, entity, severity, reason, evidence):
        risks[(cause,entity)] = {"id":f"{params['order']}:{cause}:{entity}", "order_id":params["order"],
                                "cause":cause,"severity":severity,"reason":reason,"evidence":evidence}

    for work in db.execute(text("SELECT * FROM yf36_unfinished_work(:order)"),params).mappings():
        if work["withdrawn"]:
            add("member_unavailable",work["allocation_id"],"warning","Member withdrew with assigned work unreported.",dict(work))
        if work["ends_at"] < now:
            add("work_overdue",work["allocation_id"],"critical","Assigned work passed its deadline with units unreported.",dict(work))
    if unfinished and order["due_at"] < now:
        add("delivery_overdue","order","critical","The delivery deadline passed before all items reached accepted quantity.",
            {"due_at":order["due_at"],"items":unfinished})
    for item in items:
        if item["rework_pending"] or (item["rejected"] and item in unfinished):
            add("quality_failure",item["order_item_id"],"critical" if item["rejected"] else "warning",
                "Inspection left unresolved rework or rejected units needed to fill the order.",item)

    if unfinished:
        location = order["planning_location_id"]
        demands = list(db.execute(text("""
            SELECT r.material_id,sum(greatest(r.qty_reserved-b.qty_consumed,0)) AS needed,
                coalesce(sum((SELECT sum(c.remaining) FROM v_lot_claim_balance c JOIN material_lots l
                    ON l.id=c.lot_id AND l.shg_id=c.shg_id WHERE c.reservation_id=r.id
                    AND r.status='active' AND l.status='verified' AND l.location_id=:location
                    AND coalesce(l.quality_status,'accepted')='accepted' AND l.available_at<=:now
                    AND (l.expires_at IS NULL OR l.expires_at>:now))),0) AS eligible_claims
            FROM material_reservations r JOIN v_reservation_balance b ON b.id=r.id
            WHERE r.shg_id=:shg AND r.order_id=:order AND r.order_item_id=ANY(:items)
            GROUP BY r.material_id ORDER BY r.material_id
        """),{**params,"location":location,"now":now,
               "items":[item["order_item_id"] for item in unfinished]}).mappings())
        if location is None or not demands:
            missing.append("material_demand_or_location")
        else:
            for demand in demands:
                if demand["needed"] <= demand["eligible_claims"]:
                    continue
                material = demand["material_id"]
                stock = balance_for(db,params,material,location,now,None)
                free = stock.get("free")
                if free is None or (stock["status"]!="OK" and free+demand["eligible_claims"]>=demand["needed"]):
                    missing.append(f"material_stock:{material}")
                elif free+demand["eligible_claims"] < demand["needed"]:
                    add("material_shortage",material,"critical","Verified usable stock cannot cover remaining material demand.",
                        {**demand,"free":free,"location_id":location})

    for disruption in db.execute(text("""
        SELECT id,type,affected_member_id,affected_material_id,effective_from,effective_to
        FROM disruption_events WHERE shg_id=:shg AND order_id=:order AND status='confirmed'
            AND type IN ('member_unavailable','material_shortage','material_delay','quality_failure','production_delay','other')
            AND (effective_from IS NULL OR effective_from<=:now) AND (effective_to IS NULL OR effective_to>=:now)
        ORDER BY id
    """),{**params,"now":now}).mappings():
        cause = disruption["type"]
        entity = disruption["affected_member_id"] or disruption["affected_material_id"] or "order"
        matching = [key for key, risk in risks.items() if key[0]==cause and (entity=="order" or
                    (risk["evidence"].get("member_id") == entity if cause == "member_unavailable" else key[1] == entity))]
        if not matching:
            add(cause,entity,"warning","A coordinator confirmed an active disruption.",{})
            matching = [(cause,entity)]
        for key in matching:
            risks[key]["evidence"].setdefault("disruption_ids",[]).append(disruption["id"])
    return list(risks.values()), missing


@router.get("/production/orders/{order_id}/verified-work")
def verified_work(order_id: int, data=Depends(tenant)):
    db, scope = data
    return [dict(row) for row in db.execute(text("SELECT * FROM yf34_verified_work(:order)"),{**scope,"order":order_id}).mappings()]
