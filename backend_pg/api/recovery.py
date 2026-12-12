"""Coordinator and member operations for piece-work withdrawal recovery."""

from fastapi import APIRouter, Depends
from sqlalchemy import text

from backend_pg.api.member_work import member_transaction
from backend_pg.api.orders import Key
from backend_pg.api.planned_orders import header
from backend_pg.api.payouts import Evidence, Input
from backend_pg.api.production import write
from backend_pg.api.prototype import tenant

router = APIRouter()


class RecoveryApproval(Input):
    reference: Evidence


@router.get("/production/orders/{order}/recovery")
def order_recovery(order: int, data=Depends(tenant)):
    db, scope = data
    header(db, {**scope, "id": order})
    reports = db.execute(text("""
        SELECT d.id,d.type,d.raw_message,d.confirmed_at,m.name AS member,stock.name AS material
        FROM disruption_events d
        LEFT JOIN members m ON m.id=d.affected_member_id AND m.shg_id=d.shg_id
        LEFT JOIN materials stock ON stock.id=d.affected_material_id AND stock.shg_id=d.shg_id
        WHERE d.order_id=:order AND d.shg_id=:shg AND d.status='confirmed'
        ORDER BY d.id DESC LIMIT 20
    """), {**scope,"order":order}).mappings()
    return {"reports": [dict(row) for row in reports],
            "reviews": list(db.execute(text("SELECT * FROM yf45_order_recovery(:order)"), {"order":order}).scalars())}


@router.post("/production/orders/{order}/recovery/simulations")
def simulate(order: int, allocation_id: int, data=Depends(tenant)):
    db, scope = data
    result = write(db,"SELECT yf38_simulate(:order,:allocation)",{"order":order,"allocation":allocation_id})
    member_ids = [option["member"] for option in result["alternatives"]]
    names = dict(db.execute(text("SELECT id,name FROM members WHERE shg_id=:shg AND id=ANY(:members)"),
                            {**scope, "members":member_ids}).tuples().all())
    for option in result["alternatives"]:
        option["member_name"] = names.get(option["member"])
    db.commit()
    return result


@router.post("/recovery/candidates/{candidate}/share")
def share(candidate: int, data=Depends(tenant)):
    db, _ = data
    value = write(db,"SELECT yf45_share_recovery(:candidate)", {"candidate":candidate})
    db.commit()
    return {"candidate_id":value}


@router.get("/me/recovery")
def my_reviews(db=Depends(member_transaction)):
    return list(db.execute(text("SELECT * FROM yf45_my_recovery()")).scalars())


@router.post("/me/work/{allocation}/unavailable")
def unavailable(allocation: int, body: RecoveryApproval, db=Depends(member_transaction)):
    result = write(db,"SELECT yf45_unavailable(:allocation,:reference)",
                   {"allocation":allocation,"reference":body.reference})
    db.commit()
    return {"status":result}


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
