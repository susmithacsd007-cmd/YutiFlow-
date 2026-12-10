"""Coordinator and member operations for piece-work withdrawal recovery."""

from fastapi import APIRouter, Depends

from backend_pg.api.member_work import member_transaction
from backend_pg.api.orders import Key
from backend_pg.api.payouts import Evidence, Input
from backend_pg.api.production import write
from backend_pg.api.prototype import tenant

router = APIRouter()


class RecoveryApproval(Input):
    reference: Evidence


@router.post("/production/orders/{order}/recovery/simulations")
def simulate(order: int, allocation_id: int, data=Depends(tenant)):
    db, _ = data
    result = write(db,"SELECT yf38_simulate(:order,:allocation)",{"order":order,"allocation":allocation_id})
    db.commit()
    return result


@router.get("/me/recovery/candidates/{candidate}")
def candidate_details(candidate: int, db=Depends(member_transaction)):
    return write(db,"SELECT yf38_candidate(:candidate)",{"candidate":candidate})


@router.post("/me/recovery/candidates/{candidate}/consent")
def consent(candidate: int, body: RecoveryApproval, db=Depends(member_transaction)):
    result = write(db,"SELECT yf38_consent(:candidate,NULL,:reference)",
                   {"candidate":candidate,"reference":body.reference})
    return {"consent_id":result}


@router.post("/recovery/candidates/{candidate}/members/{member}/consent")
def assisted(candidate: int, member: int, body: RecoveryApproval, data=Depends(tenant)):
    db, _ = data
    result = write(db,"SELECT yf38_consent(:candidate,:member,:reference)",
                   {"candidate":candidate,"member":member,"reference":body.reference})
    db.commit()
    return {"consent_id":result}


@router.post("/recovery/candidates/{candidate}/execute")
def execute(candidate: int, body: RecoveryApproval, key: Key, data=Depends(tenant)):
    db, _ = data
    result = write(db,"SELECT yf38_execute(:candidate,:key,:reference)",
                   {"candidate":candidate,"key":key,"reference":body.reference})
    db.commit()
    return result
