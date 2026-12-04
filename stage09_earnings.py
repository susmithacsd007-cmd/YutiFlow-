"""Coordinator-assisted, revision-bound earnings and payment recording."""
import hashlib
import json
from datetime import date
from typing import Annotated, Literal

from fastapi import Depends, Header
from pydantic import BaseModel, Field, StringConstraints

from stage05_orders import cents, dec, fail, order_row

Key = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=128)]
Evidence = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class Review(BaseModel):
    memberId: int = Field(strict=True, gt=0)
    status: Literal["reviewed", "agreed", "objected", "resolved"]
    source: Literal["verbal", "written"]
    note: Evidence


class Approval(BaseModel):
    meetingDate: date
    attendance: int = Field(strict=True, gt=0, le=10000)
    resolution: Evidence
    evidence: Evidence
    confirmed: bool = Field(strict=True)


class Payment(BaseModel):
    memberId: int = Field(strict=True, gt=0)
    kind: Literal["advance", "payment"]
    amountCents: int = Field(strict=True, gt=0, le=100000000)
    reference: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    method: Literal["cash", "bank", "upi", "other"]


class Reversal(BaseModel):
    reason: Evidence


def financials(db, order):
    rows = db.execute("""
        SELECT w.id,w.member_id,m.name,w.pay_method,w.pay_rate,
          COALESCE((SELECT SUM(accepted_qty) FROM production_events
                    WHERE allocation_id=w.id AND voided_at IS NULL),0) +
          COALESCE((SELECT SUM(accepted) FROM v_live_batch_updates
                    WHERE allocation_id=w.id AND stage IN ('inspect','reinspect')),0) AS accepted
        FROM work_allocations w JOIN members m ON m.id=w.member_id AND m.shg_id=w.shg_id
        WHERE w.order_id=? AND w.shg_id=? ORDER BY w.id
    """, (order["id"], order["shg_id"])).fetchall()
    statements = {}
    unsupported = []
    for row in rows:
        if not row["accepted"]:
            continue
        if row["pay_method"] != "unit" or row["pay_rate"] is None:
            unsupported.append({"allocationId": row["id"], "method": row["pay_method"]})
            continue
        member = statements.setdefault(row["member_id"], {"memberId": row["member_id"], "name": row["name"],
                                       "eligibleCents": 0, "lines": []})
        amount = cents(dec(row["accepted"]) * dec(row["pay_rate"]))
        member["eligibleCents"] += amount
        member["lines"].append({"allocationId": row["id"], "accepted": row["accepted"],
                                "rate": str(dec(row["pay_rate"])), "eligibleCents": amount})
    return list(statements.values()), unsupported


def payment_history(db, order):
    return [{
        "id": p["id"], "memberId": p["member_id"], "settlementId": p["settlement_id"],
        "kind": p["kind"], "amountCents": cents(dec(p["amount"])), "paidAt": p["paid_at"],
        "reference": p["reference"], "method": p["method"], "voidedAt": p["voided_at"],
        "voidReason": p["void_reason"], "recordedBy": p["recorded_by"], "voidedBy": p["voided_by"],
    } for p in db.execute("""
        SELECT * FROM payments WHERE order_id=? AND shg_id=? AND party='member' ORDER BY id
    """, (order["id"], order["shg_id"]))]


def balances(statements, payments):
    for row in statements:
        mine = [p for p in payments if p["memberId"] == row["memberId"] and not p["voidedAt"]]
        row["advanceCents"] = sum(p["amountCents"] for p in mine if p["kind"] == "advance")
        row["paidCents"] = sum(p["amountCents"] for p in mine if p["kind"] == "payment")
        row["pendingCents"] = row["eligibleCents"] - row["advanceCents"] - row["paidCents"]
    return statements


def policy(db, shg):
    settings = json.loads(db.execute("SELECT settings FROM shgs WHERE id=?", (shg,)).fetchone()[0])
    # The demo policy requires assisted agreement by every included member and explicit meeting evidence.
    threshold = settings.get("settlementMinimumAttendance", 2)
    if type(threshold) is not int or not 1 <= threshold <= 10000:
        fail(409, "invalid_approval_policy", "The configured minimum attendance is invalid.")
    return {"minimumAttendance": threshold, "requiresAllMemberAgreements": True}


def fingerprint(order, statements, unsupported, rules):
    encoded = json.dumps([order["current_version"], statements, unsupported, rules], sort_keys=True)
    return hashlib.sha256(encoded.encode()).hexdigest()


def latest(db, order):
    return db.execute("SELECT * FROM settlement_revisions WHERE order_id=? AND shg_id=? ORDER BY revision DESC LIMIT 1",
                      (order["id"], order["shg_id"])).fetchone()


def scoped_revision(db, shg, identifier):
    rev = db.execute("""
        SELECT s.*,o.order_no FROM settlement_revisions s JOIN orders o ON o.id=s.order_id
        WHERE s.id=? AND s.shg_id=?
    """, (identifier, shg)).fetchone()
    if not rev:
        fail(404, "settlement_not_found", "Settlement revision not found.")
    return rev, order_row(db, shg, rev["order_no"])


def check_current(db, rev, order):
    statements, unsupported = financials(db, order)
    if (latest(db, order)["id"] != rev["id"]
            or rev["fingerprint"] != fingerprint(order, statements, unsupported, policy(db, order["shg_id"]))):
        fail(409, "stale_settlement", "The order or earnings changed. Create and review a new settlement revision.")
    return statements


def members_of(rev):
    return {row["memberId"] for row in json.loads(rev["statements"])}


def review_rows(db, rev):
    return [dict(row) for row in db.execute("""
        SELECT member_id AS memberId,status,source,note,recorded_by AS recordedBy,recorded_at AS recordedAt
        FROM settlement_reviews WHERE settlement_id=? AND shg_id=? ORDER BY id
    """, (rev["id"], rev["shg_id"]))]


def audit(db, actor, order, action, kind, identifier, reason=None):
    db.execute("""
        INSERT INTO audit_events(shg_id,order_id,actor_id,action,entity_type,entity_id,reason)
        VALUES(?,?,?,?,?,?,?)
    """, (actor["shg_id"], order["id"], actor["id"], action, kind, identifier, reason))


def attach_earnings(app, connection, current_user, once):
    def enabled(db):
        if db.execute("PRAGMA user_version").fetchone()[0] < 4:
            fail(503, "settlement_migration_required", "Open a Stage 09 synthetic database copy.")

    @app.get("/api/v1/orders/{identifier}/earnings")
    def get_earnings(identifier: str, actor=Depends(current_user), db=Depends(connection)):
        enabled(db)
        order = order_row(db, actor["shg_id"], identifier)
        statements, unsupported = financials(db, order)
        rules = policy(db, actor["shg_id"])
        digest = fingerprint(order, statements, unsupported, rules)
        payments = payment_history(db, order)
        revisions = [{
            "id": row["id"], "revision": row["revision"], "current": index == 0 and row["fingerprint"] == digest,
            "createdAt": row["created_at"], "createdBy": row["created_by"],
            "approvedAt": row["approved_at"], "approvedBy": row["approved_by"],
            "approval": json.loads(row["approval"]) if row["approval"] else None,
            "statements": json.loads(row["statements"]), "reviews": review_rows(db, row),
        } for index, row in enumerate(db.execute("""
            SELECT * FROM settlement_revisions WHERE order_id=? AND shg_id=? ORDER BY revision DESC
        """, (order["id"], actor["shg_id"])))]
        return {"orderId": identifier, "statements": balances(statements, payments), "unsupported": unsupported,
                "revisions": revisions, "payments": payments, "policy": rules}

    @app.post("/api/v1/orders/{identifier}/settlements", status_code=201)
    def create(identifier: str, key: Key, actor=Depends(current_user), db=Depends(connection)):
        enabled(db)

        def write():
            order = order_row(db, actor["shg_id"], identifier)
            if order["status"] not in ("confirmed", "in_production", "ready", "delivered", "closed"):
                fail(409, "order_not_eligible", "Choose a confirmed or production order.")
            statements, unsupported = financials(db, order)
            if not statements or unsupported:
                fail(409, "earnings_not_verifiable", "Record accepted unit work and resolve any unsupported pay methods.")
            if any(row["pendingCents"] < 0 for row in balances(json.loads(json.dumps(statements)), payment_history(db, order))):
                fail(409, "existing_overpayment", "Existing recorded payments exceed eligible earnings. Review payment corrections first.")
            digest = fingerprint(order, statements, unsupported, policy(db, actor["shg_id"]))
            prior = latest(db, order)
            if prior and prior["fingerprint"] == digest:
                return {"id": prior["id"], "revision": prior["revision"]}
            revision = prior["revision"] + 1 if prior else 1
            identifier_new = db.execute("""
                INSERT INTO settlement_revisions(order_id,shg_id,revision,source_version,fingerprint,statements,created_by)
                VALUES(?,?,?,?,?,?,?)
            """, (order["id"], actor["shg_id"], revision, order["current_version"], digest,
                  json.dumps(statements), actor["id"])).lastrowid
            audit(db, actor, order, "settlement.drafted", "settlement_revision", identifier_new)
            return {"id": identifier_new, "revision": revision}

        return once(db, actor, "settlement_create", key, identifier, write)

    @app.post("/api/v1/settlements/{revision}/reviews", status_code=201)
    def review(revision: int, body: Review, key: Key, actor=Depends(current_user), db=Depends(connection)):
        enabled(db)

        def write():
            rev, order = scoped_revision(db, actor["shg_id"], revision)
            check_current(db, rev, order)
            if rev["approved_at"] or body.memberId not in members_of(rev):
                fail(409, "review_unavailable", "Choose a member included in an unapproved revision.")
            previous = [r for r in review_rows(db, rev) if r["memberId"] == body.memberId]
            last = previous[-1]["status"] if previous else None
            if (last == "objected" and body.status not in ("objected", "resolved")) or (body.status == "resolved" and last != "objected"):
                fail(409, "dispute_resolution_required", "Resolve the recorded objection explicitly before recording agreement.")
            rid = db.execute("""
                INSERT INTO settlement_reviews(settlement_id,member_id,shg_id,status,source,note,recorded_by)
                VALUES(?,?,?,?,?,?,?)
            """, (revision, body.memberId, actor["shg_id"], body.status, body.source, body.note, actor["id"])).lastrowid
            return {"id": rid}

        return once(db, actor, "settlement_review", key, [revision, body.model_dump()], write)

    @app.post("/api/v1/settlements/{revision}/approve")
    def approve(revision: int, body: Approval, key: Key, actor=Depends(current_user), db=Depends(connection)):
        enabled(db)

        def write():
            rev, order = scoped_revision(db, actor["shg_id"], revision)
            check_current(db, rev, order)
            rules = policy(db, actor["shg_id"])
            if (rev["approved_at"] or not body.confirmed or body.attendance < rules["minimumAttendance"]
                    or body.meetingDate.isoformat() > db.execute("SELECT date('now')").fetchone()[0]):
                fail(422, "approval_requirements", "Record a completed meeting, minimum attendance and explicit approval evidence.")
            current_reviews = {row["memberId"]: row["status"] for row in review_rows(db, rev)}
            if any(current_reviews.get(member) != "agreed" for member in members_of(rev)):
                fail(409, "member_reviews_incomplete", "Record assisted agreement for every member and resolve all objections.")
            payload = {**body.model_dump(mode="json"), "policy": rules}
            db.execute("""
                UPDATE settlement_revisions SET approved_by=?,approved_at=strftime('%Y-%m-%dT%H:%M:%fZ','now'),approval=?
                WHERE id=?
            """, (actor["id"], json.dumps(payload), revision))
            audit(db, actor, order, "settlement.approved", "settlement_revision", revision, body.resolution)
            return {"id": revision}

        return once(db, actor, "settlement_approve", key, [revision, body.model_dump(mode="json")], write)

    @app.post("/api/v1/settlements/{revision}/payments", status_code=201)
    def pay(revision: int, body: Payment, key: Key, actor=Depends(current_user), db=Depends(connection)):
        enabled(db)

        def write():
            rev, order = scoped_revision(db, actor["shg_id"], revision)
            check_current(db, rev, order)
            if not rev["approved_at"]:
                fail(409, "approval_required", "Approve the current settlement before recording a payment.")
            member = next((row for row in balances(json.loads(rev["statements"]), payment_history(db, order))
                           if row["memberId"] == body.memberId), None)
            if not member:
                fail(404, "settlement_member_not_found", "This member is not included in the settlement.")
            if body.amountCents > member["pendingCents"]:
                fail(409, "overpayment", "The amount exceeds this member’s approved pending earnings.")
            if db.execute("SELECT 1 FROM payments WHERE shg_id=? AND lower(trim(reference))=lower(?)",
                          (actor["shg_id"], body.reference)).fetchone():
                fail(409, "duplicate_payment_reference", "This external payment reference is already recorded.")
            identifier = db.execute("""
                INSERT INTO payments(shg_id,order_id,party,member_id,kind,amount,method,reference,paid_at,recorded_by,settlement_id)
                VALUES(?,?,'member',?,?,?,?,?,strftime('%Y-%m-%dT%H:%M:%fZ','now'),?,?)
            """, (actor["shg_id"], order["id"], body.memberId, body.kind, str(dec(body.amountCents)/100),
                  body.method, body.reference, actor["id"], revision)).lastrowid
            audit(db, actor, order, "payment.recorded", "payment", identifier, body.reference)
            return {"id": identifier}

        return once(db, actor, "settlement_payment", key, [revision, body.model_dump()], write)

    @app.post("/api/v1/payments/{identifier}/reverse")
    def reverse(identifier: int, body: Reversal, key: Key, actor=Depends(current_user), db=Depends(connection)):
        enabled(db)

        def write():
            payment = db.execute("""
                SELECT p.*,o.order_no FROM payments p JOIN orders o ON o.id=p.order_id
                WHERE p.id=? AND p.shg_id=? AND p.party='member'
            """, (identifier, actor["shg_id"])).fetchone()
            if not payment:
                fail(404, "payment_not_found", "Payment not found.")
            if payment["voided_at"]:
                fail(409, "payment_reversed", "This payment was already reversed.")
            db.execute("""
                UPDATE payments SET voided_at=strftime('%Y-%m-%dT%H:%M:%fZ','now'),voided_by=?,void_reason=?
                WHERE id=?
            """, (actor["id"], body.reason, identifier))
            order = order_row(db, actor["shg_id"], payment["order_no"])
            audit(db, actor, order, "payment.reversed", "payment", identifier, body.reason)
            return {"id": identifier}

        return once(db, actor, "settlement_payment_reverse", key, [identifier, body.model_dump()], write)
