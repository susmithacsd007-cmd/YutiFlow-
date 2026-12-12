"""Collective authorization and recording of external piece-work payments."""

from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from backend_pg.api.member_work import member_transaction
from backend_pg.api.orders import Key
from backend_pg.api.prototype import fail, tenant

router = APIRouter()
Evidence = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Proposal(Input):
    earning_id: int
    policy_version: int


class Vote(Input):
    approves: bool


class AssistedVote(Vote):
    evidence: Evidence


class Approval(Input):
    resolution: Evidence


class Payment(Input):
    amount: Annotated[Decimal, Field(gt=0, max_digits=16, decimal_places=2)]
    method: Literal["cash", "upi"]
    reference: Evidence


class PaymentResponse(Input):
    decision: Literal["acknowledged", "disputed"]
    evidence: Evidence | None = None


def operation(db, sql, params=None, *, commit=False):
    try:
        value = db.execute(text(sql), params or {}).scalar_one()
        if value is None:
            fail(404,"payout_evidence_not_found","Eligible earnings or payment evidence was not found.")
        if commit:
            db.commit()
        return value
    except DBAPIError as exc:
        if getattr(exc.orig,"sqlstate",None) in {"23505","23514","40001","40P01"}:
            fail(409,"payout_conflict","Check approval, evidence, cash and the outstanding balance.")
        raise


@router.post("/earnings/inspections/{inspection}/verify")
def verify(inspection: int, data=Depends(tenant)):
    earning = operation(data[0],"SELECT yf37_post_earning(:inspection)",{"inspection":inspection},commit=True)
    return {"earning_id":earning}


@router.post("/payouts/proposals")
def propose(body: Proposal, data=Depends(tenant)):
    return operation(data[0],"SELECT yf37_propose(:earning_id,:policy_version)",body.model_dump(),commit=True)


@router.post("/me/payouts/proposals/{proposal}/vote")
def vote(proposal: int, body: Vote, db=Depends(member_transaction)):
    return operation(db,"SELECT yf37_vote(:proposal,:yes,NULL,NULL)",{"proposal":proposal,"yes":body.approves},commit=True)


@router.post("/payouts/proposals/{proposal}/members/{member}/vote")
def assisted_vote(proposal: int, member: int, body: AssistedVote, data=Depends(tenant)):
    return operation(data[0],"SELECT yf37_vote(:proposal,:yes,:member,:evidence)",
        {"proposal":proposal,"yes":body.approves,"member":member,"evidence":body.evidence},commit=True)


@router.post("/payouts/proposals/{proposal}/approve")
def approve(proposal: int, body: Approval, data=Depends(tenant)):
    return operation(data[0],"SELECT yf37_approve(:proposal,:resolution)",
        {"proposal":proposal,"resolution":body.resolution},commit=True)


@router.post("/payouts/items/{item}/payments")
def payment(item: int, body: Payment, key: Key, data=Depends(tenant)):
    value = operation(data[0],"SELECT yf37_pay(:item,:amount,:method,:reference,:key)",
        {**body.model_dump(),"item":item,"key":key},commit=True)
    return {"payment_id":value}


@router.get("/me/earnings")
def private_earnings(db=Depends(member_transaction)):
    return operation(db,"SELECT yf37_private()")


@router.post("/me/payments/{payment_id}/response")
def payment_response(payment_id: int, body: PaymentResponse, db=Depends(member_transaction)):
    return operation(db,"SELECT yf37_payment_response(:id,:decision,:evidence)",{"id":payment_id,**body.model_dump()},commit=True)
