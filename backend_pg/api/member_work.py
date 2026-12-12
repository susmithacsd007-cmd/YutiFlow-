"""Self-service work and member decisions using the existing bearer session."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from backend_pg.api.prototype import authenticated, fail, profile, session_factory, tenant
from backend_pg.engines.pricing import nonnegative

router = APIRouter()


class Response(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["accept","reject"]


class AssistedResponse(Response):
    evidence: Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=500)]


def member_transaction(request:Request,actor=Depends(authenticated)):
    # Write endpoints commit before returning. Dependency teardown may run after
    # the HTTP response, when the browser can already be requesting fresh state.
    if actor.role!="viewer":
        fail(403,"member_required","Sign in with your linked member account.")
    with session_factory(request).begin() as db:
        profile(db,actor)
        yield db


def with_estimate(row):
    rate = row["pay_rate"]
    if row["pay_basis"]=="unit":
        expected=nonnegative(Decimal(row["assigned_quantity"]))*nonnegative(Decimal(rate))
    elif row["pay_basis"]=="hour":
        expected=nonnegative(Decimal(row["assigned_hours"]))*nonnegative(Decimal(rate))
    else:
        expected=nonnegative(Decimal(row["fixed_amount"]))
    return {**row,"expected_earnings":str(expected)}


@router.get("/me/work")
def my_work(period:Literal["today","upcoming","obligations","history"]="today",db=Depends(member_transaction)):
    periods={
        "today":"WHERE task->>'work_date' <= task->>'today' AND task->>'local_end_date' >= task->>'today' AND task->>'status' IN ('planned','active')",
        "upcoming":"WHERE task->>'work_date' > task->>'today' AND task->>'status' IN ('planned','active')",
        "obligations":"WHERE task->>'status' IN ('planned','active')",
        "history":"",
    }
    sql="SELECT task FROM yf29_member_work(NULL) AS work(task) "+periods[period]
    sql+=" ORDER BY task->>'starts_at' "+("DESC" if period=="history" else "ASC")+" LIMIT 200"
    return [with_estimate(row) for row in db.execute(text(sql)).scalars()]


@router.get("/me/work/{allocation_id}")
def detail(allocation_id:int,db=Depends(member_transaction)):
    row=db.execute(text("SELECT * FROM yf29_member_work(:id)"),{"id":allocation_id}).scalar_one_or_none()
    if row is None:
        fail(404,"task_not_found","Assigned task not found.")
    return with_estimate(row)


@router.get("/me/participation")
def participation(work_date:date|None=None,db=Depends(member_transaction)):
    rows=db.execute(text("SELECT * FROM yf29_my_participation(:day)"),{"day":work_date}).mappings()
    return [dict(row) for row in rows]


def save_response(db,allocation_id,member_id,decision,evidence):
    status=db.execute(text("SELECT yf29_work_response(:id,:member,:decision,:evidence)"),
                      {"id":allocation_id,"member":member_id,"decision":decision,"evidence":evidence}).scalar_one()
    if status=="unavailable":
        fail(404,"task_not_found","Assigned task not found.")
    if status=="conflict":
        fail(409,"task_response_conflict","This assignment no longer accepts this response.")
    return {"decision":decision,"status":status,"allocation_changed":False}


@router.post("/me/work/{allocation_id}/response")
def respond(allocation_id:int,body:Response,db=Depends(member_transaction)):
    result=save_response(db,allocation_id,None,body.decision,None)
    db.commit()
    return result


@router.post("/members/{member_id}/work/{allocation_id}/response")
def assisted(member_id:int,allocation_id:int,body:AssistedResponse,data=Depends(tenant)):
    db,_=data
    result=save_response(db,allocation_id,member_id,body.decision,body.evidence)
    db.commit()
    return result


class OfferEvidence(BaseModel):
    evidence: Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=500)]


def accept_piece_offer(db,offer,member=None,evidence=None):
    try:
        result=db.execute(text("SELECT yf35_accept(:offer,:member,:evidence)"),
            {"offer":offer,"member":member,"evidence":evidence}).scalar_one()
    except DBAPIError as exc:
        if getattr(exc.orig,"sqlstate",None) in {"P0001","23514","40001","40P01"}:
            fail(409,"offer_conflict","The offered capacity is no longer available.")
        raise
    if result is None:
        fail(404,"offer_not_found","Work offer not found.")
    return result


@router.post("/me/work-offers/{offer}/accept")
def direct_offer(offer:int,db=Depends(member_transaction)):
    result=accept_piece_offer(db,offer)
    db.commit()
    return result


@router.get("/me/work-offers")
def my_offers(db=Depends(member_transaction)):
    return list(db.execute(text("SELECT * FROM yf35_my_offers()")).scalars())


@router.post("/members/{member}/work-offers/{offer}/accept")
def assisted_offer(member:int,offer:int,body:OfferEvidence,data=Depends(tenant)):
    db,_=data
    result=accept_piece_offer(db,offer,member,body.evidence)
    db.commit()
    return result
