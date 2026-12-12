"""Scoped proposals and member votes for reusable initial work rates."""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from backend_pg.api.member_work import member_transaction
from backend_pg.api.prototype import fail, tenant

router = APIRouter()
StrictBool = Annotated[bool, Field(strict=True)]


class Propose(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_id: Annotated[int, Field(strict=True, gt=0)]
    policy_version: Annotated[int, Field(strict=True, gt=0)]


class Vote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approves: StrictBool


class AssistedVote(Vote):
    member_id: Annotated[int, Field(strict=True, gt=0)]
    evidence: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


def execute(db, sql, params):
    try:
        return db.execute(text(sql), params)
    except DBAPIError as exc:
        code = exc.orig.sqlstate
        if code == "P3101":
            fail(404, "pay_decision_unavailable", "The pay decision or eligible member is unavailable.")
        if code == "P3102":
            fail(409, "voting_policy_required", "Configure a verified electorate and voting policy first.")
        if code == "P3103":
            fail(409, "pay_vote_conflict", "A recorded vote or approved decision cannot be changed.")
        raise


def decisions(db):
    return [dict(row) for row in execute(db,"SELECT * FROM yf31_list_pay()",{}).mappings()]


@router.get("/initial-pay/approvals")
def list_leader(data=Depends(tenant)):
    return decisions(data[0])


@router.get("/me/initial-pay/approvals")
def list_member(db=Depends(member_transaction)):
    return decisions(db)


@router.post("/initial-pay/approvals",status_code=201)
def propose(body:Propose,data=Depends(tenant)):
    db,_=data
    result=execute(db,"SELECT yf31_propose_pay(:task_id,:policy_version)",body.model_dump()).scalar_one()
    db.commit()
    return {"id":result}


def vote(db, approval_id, approves, member_id=None, evidence=None):
    approved=execute(db,"SELECT yf31_vote_pay(:id,:approves,:member,:evidence)",
                     {"id":approval_id,"approves":approves,"member":member_id,"evidence":evidence}).scalar_one()
    return {"approved":approved}


@router.post("/me/initial-pay/approvals/{approval_id}/vote")
def direct(approval_id:int,body:Vote,db=Depends(member_transaction)):
    result=vote(db,approval_id,body.approves)
    db.commit()
    return result


@router.post("/initial-pay/approvals/{approval_id}/assisted-vote")
def assisted(approval_id:int,body:AssistedVote,data=Depends(tenant)):
    db,_=data
    result=vote(db,approval_id,body.approves,body.member_id,body.evidence)
    db.commit()
    return result
