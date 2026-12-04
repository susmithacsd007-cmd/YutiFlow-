"""Minimal, synthetic-data-only FastAPI application for the mentor workflow."""
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StringConstraints

from sqlite_database import approve_deadline_recovery, create_database_engine, immediate_write
from stage06_agent import preview
from stage07_setup import attach_setup
from stage07_auth import verify_password
from stage09_earnings import attach_earnings
from stage10_release import attach_release
from stage08_production import attach_production, production_available, risks
from stage06_recovery import create_plan, validate_recovery_plan
from stage05_orders import ACTIVE, audit, fail, material_inventory, order_json, order_row, quote

DEMO_PATH = Path(__file__).with_name("yuktiflow-demo.db")
Identifier = Annotated[str, StringConstraints(pattern=r"^[1-9][0-9]{0,9}$")]
Money = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,7}(\.[0-9]{1,2})?$")]
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=128)]


class LoginInput(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=256)


class Item(BaseModel):
    variantId: Identifier
    versionId: Identifier
    quantity: int = Field(strict=True, ge=1, le=100000)
    unit: str = Field(min_length=1, max_length=40)
    offeredPrice: Money


class Draft(BaseModel):
    customer: str = Field(min_length=1, max_length=120)
    deadline: date
    items: list[Item] = Field(min_length=1, max_length=20)


class Confirm(BaseModel):
    revision: int = Field(strict=True, ge=1)
    acknowledged: bool = Field(strict=True)
    reason: str = Field(max_length=500)


class Disruption(BaseModel):
    orderId: str = Field(min_length=1, max_length=50)
    type: Literal["material_delay", "member_unavailable", "other"]
    details: str = Field(min_length=1, max_length=1000)
    affectedMemberId: int | None = Field(default=None, strict=True, gt=0)
    affectedMaterialId: int | None = Field(default=None, strict=True, gt=0)


class Preview(BaseModel):
    message: str = Field(min_length=1, max_length=1000)


class Simulation(BaseModel):
    disruptionId: int = Field(strict=True, gt=0)
    proposedDueAt: datetime


class Candidate(BaseModel):
    candidateId: int = Field(strict=True, gt=0)


class ApproveRecovery(Candidate):
    revision: int = Field(strict=True, ge=1)
    confirmed: bool = Field(strict=True)
    customerAgreement: str = Field(min_length=1, max_length=500)


class Allocation(BaseModel):
    orderId: str = Field(min_length=1, max_length=50)
    revision: int = Field(strict=True, ge=1)
    availabilityId: int = Field(strict=True, gt=0)
    taskId: int = Field(strict=True, gt=0)
    quantity: int = Field(strict=True, ge=1, le=100000)
    startsAt: datetime
    endsAt: datetime
    agreement: str = Field(min_length=1, max_length=500)
    handoverDueAt: datetime | None = None


def once(db, actor, operation, key, payload, write):
    signature = hashlib.sha256(json.dumps([actor["id"], payload], sort_keys=True).encode()).hexdigest()
    with immediate_write(db):
        previous = db.execute("""
            SELECT payload_hash,response FROM operation_requests
            WHERE shg_id=? AND operation=? AND request_key=?
        """, (actor["shg_id"], operation, key)).fetchone()
        if previous:
            if previous["payload_hash"] != signature:
                fail(409, "idempotency_payload_mismatch", "This request key was already used for different input.")
            return json.loads(previous["response"])
        result = write()
        db.execute("INSERT INTO operation_requests VALUES(?,?,?,?,?)",
                   (actor["shg_id"], operation, key, signature, json.dumps(result)))
        return result


def create_app(path=DEMO_PATH):
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(path)
    from sqlalchemy.pool import NullPool

    engine = create_database_engine(path, poolclass=NullPool)
    app = FastAPI(title="YuktiFlow synthetic mentor API")
    app.add_middleware(
        CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["GET", "POST"], allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
    )
    sessions = {}

    def connection():
        handle = engine.raw_connection()
        db = handle.driver_connection
        db.row_factory = sqlite3.Row
        try:
            yield db
        finally:
            handle.close()

    def current_user(request: Request, db=Depends(connection)):
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        entry = sessions.get(token) if scheme.lower() == "bearer" else None
        if not entry or entry[1] <= time.monotonic():
            if entry:
                sessions.pop(token, None)
            fail(401, "session_required", "Sign in to continue.")
        actor = db.execute("""
            SELECT u.id,u.shg_id,u.full_name,u.email,s.name AS group_name
            FROM users u JOIN shgs s ON s.id=u.shg_id
            WHERE u.id=? AND u.role='coordinator' AND u.archived_at IS NULL
              AND (s.registration_no='SYNTHETIC-V2-DEMO' OR s.registration_no LIKE 'SYNTHETIC-SETUP-%')
        """, (entry[0],)).fetchone()
        if not actor:
            fail(401, "session_invalid", "Sign in again.")
        return actor

    def identity(actor):
        return {"name": actor["full_name"], "group": actor["group_name"]}

    @app.exception_handler(RequestValidationError)
    def invalid_request(_request, error):
        return JSONResponse(status_code=422, content={"detail": [
            {"loc": item["loc"], "msg": item["msg"], "type": item["type"]} for item in error.errors()
        ]})

    @app.exception_handler(sqlite3.IntegrityError)
    def integrity_error(_request, _error):
        return JSONResponse(status_code=409, content={
            "detail": {"code": "constraint_conflict", "message": "The request conflicts with existing records or capacity."}
        })

    @app.exception_handler(sqlite3.OperationalError)
    def operational_error(_request, error):
        if getattr(error, "sqlite_errorcode", 0) & 255 in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return JSONResponse(status_code=503, headers={"Retry-After": "1"}, content={
                "detail": {"code": "database_busy", "message": "The database is busy. Retry with the same request key."}
            })
        return JSONResponse(status_code=500, content={"detail": {"code": "database_error", "message": "Database request failed."}})

    @app.get("/api/v1/health")
    def health(db=Depends(connection)):
        foreign_keys = db.execute("PRAGMA foreign_keys").fetchone()[0]
        schema = db.execute("PRAGMA user_version").fetchone()[0]
        synthetic = db.execute("SELECT 1 FROM shgs WHERE registration_no='SYNTHETIC-V2-DEMO'").fetchone()
        if not foreign_keys or schema not in (2, 3, 4, 5) or not synthetic:
            fail(503, "invalid_demo_db", "Expected the migrated synthetic SQLite database with foreign keys enabled.")
        return {"database": "sqlite", "schemaVersion": schema, "foreignKeys": bool(foreign_keys), "synthetic": True}

    @app.post("/api/v1/auth/login")
    def login(body: LoginInput, db=Depends(connection)):
        actor = db.execute("""
            SELECT u.id,u.full_name,u.password_hash,s.name AS group_name,s.registration_no
            FROM users u JOIN shgs s ON s.id=u.shg_id
            WHERE lower(u.email)=? AND u.role='coordinator' AND u.archived_at IS NULL
              AND (s.registration_no='SYNTHETIC-V2-DEMO' OR s.registration_no LIKE 'SYNTHETIC-SETUP-%')
        """, (body.email.strip().lower(),)).fetchone()
        matched = False
        if actor and actor["registration_no"] == "SYNTHETIC-V2-DEMO" and body.email.strip().lower() == "demo@synthetic.invalid":
            wanted = os.environ.get("YUKTIFLOW_DEMO_PASSWORD")
            if not wanted or len(wanted) < 12:
                fail(503, "demo_login_unconfigured", "Set the server-side demo password before signing in.")
            matched = hmac.compare_digest(body.password.encode(), wanted.encode())
        elif actor:
            matched = verify_password(body.password, actor["password_hash"])
        if not actor or not matched:
            fail(401, "invalid_credentials", "Incorrect coordinator email or password.")
        token = secrets.token_urlsafe(32)
        now = time.monotonic()
        for key, (_, expires) in list(sessions.items()):
            if expires <= now:
                sessions.pop(key, None)
        sessions[token] = (actor["id"], now + 3600)
        return {"token": token, "coordinator": identity(actor)}

    @app.get("/api/v1/auth/me")
    def me(actor=Depends(current_user)):
        return identity(actor)

    @app.post("/api/v1/auth/logout")
    def logout(request: Request, _actor=Depends(current_user)):
        sessions.pop(request.headers["authorization"].partition(" ")[2], None)
        return {"signedOut": True}

    @app.get("/api/v1/members")
    def members(actor=Depends(current_user), db=Depends(connection)):
        return [dict(row) for row in db.execute("""
            SELECT id,name,work_mode AS workMode,phone IS NOT NULL AS hasPhone
            FROM members WHERE shg_id=? AND archived_at IS NULL ORDER BY id
        """, (actor["shg_id"],))]

    @app.get("/api/v1/availability")
    def availability(actor=Depends(current_user), db=Depends(connection)):
        return [dict(row) for row in db.execute("""
            SELECT a.id,a.member_id AS memberId,m.name AS memberName,a.start_at AS startsAt,a.end_at AS endsAt,
                   a.status,a.hours,MAX(a.hours-COALESCE((SELECT SUM(w.assigned_hours)
                     FROM work_allocations w WHERE w.availability_id=a.id AND w.status<>'cancelled'),0),0) AS freeHours
            FROM member_availability a JOIN members m ON m.id=a.member_id
            WHERE m.shg_id=? AND m.archived_at IS NULL ORDER BY a.start_at,a.id
        """, (actor["shg_id"],))]

    @app.get("/api/v1/product-profiles")
    def profiles(actor=Depends(current_user), db=Depends(connection)):
        result = {}
        for row in db.execute("""
            SELECT pv.id,pv.version_no,pv.finished_unit,v.id AS variant_id,v.name AS variant_name,p.name AS product_name
            FROM product_versions pv JOIN v_product_version_variant link ON link.product_version_id=pv.id
            JOIN product_variants v ON v.id=link.variant_id JOIN products p ON p.id=pv.product_id
            WHERE pv.shg_id=? AND pv.status='published' AND pv.archived_at IS NULL AND p.archived_at IS NULL
            ORDER BY p.id,v.id,pv.version_no DESC
        """, (actor["shg_id"],)):
            group = result.setdefault(row["variant_id"], {"id": str(row["variant_id"]),
                "label": f'{row["product_name"]} · {row["variant_name"]}', "versions": []})
            group["versions"].append({"id": str(row["id"]), "label": f'Version {row["version_no"]}', "unit": row["finished_unit"]})
        return list(result.values())

    @app.get("/api/v1/orders")
    def orders(actor=Depends(current_user), db=Depends(connection)):
        return [order_json(db, row) for row in db.execute("SELECT * FROM orders WHERE shg_id=? ORDER BY id", (actor["shg_id"],))]

    @app.get("/api/v1/dashboard")
    def dashboard(actor=Depends(current_user), db=Depends(connection)):
        shg = actor["shg_id"]
        counts = db.execute("""
            SELECT COUNT(*),COALESCE(SUM(EXISTS(SELECT 1 FROM member_availability a
              WHERE a.member_id=m.id AND a.status='confirmed' AND unixepoch(a.end_at)>=unixepoch('now'))),0)
            FROM members m WHERE m.shg_id=? AND m.archived_at IS NULL
        """, (shg,)).fetchone()
        active = [order_json(db, row) for row in db.execute(
            f"SELECT * FROM orders WHERE shg_id=? AND status IN {ACTIVE} ORDER BY due_at", (shg,))]
        alerts = [{"title": row["type"].replace("_"," ").capitalize(), "detail": row["raw_message"] or "Review this disruption.",
                   "lastConfirmed": row["confirmed_at"],"orderId": row["order_no"],
                   "category": "Confirmed operational risk" if row["status"] == "confirmed" else "Information needs confirmation"} for row in db.execute("""
            SELECT d.*,o.order_no FROM disruption_events d JOIN orders o ON o.id=d.order_id
            WHERE o.shg_id=? AND d.status IN ('pending','confirmed') ORDER BY d.id DESC LIMIT 5
        """, (shg,))]
        pending = None
        if production_available(db):
            alerts.extend(risks(db, shg))
            pending = db.execute("""
                SELECT COUNT(*) FROM (
                    SELECT p.allocation_id,p.batch_ref FROM v_live_batch_updates p
                    JOIN work_allocations w ON w.id=p.allocation_id
                    JOIN orders o ON o.id=w.order_id
                    WHERE w.shg_id=? AND w.status<>'cancelled' AND o.status IN ('confirmed','in_production','ready')
                    GROUP BY p.allocation_id,p.batch_ref
                    HAVING SUM(CASE p.stage WHEN 'report' THEN p.quantity WHEN 'receive' THEN -p.quantity ELSE 0 END)>0
                )
            """, (shg,)).fetchone()[0]
        return {"activeOrders": active, "registeredMembers": counts[0], "confirmedMembers": counts[1],
                "pendingHandovers": pending, "materials": list(material_inventory(db, shg, "now").values()), "alerts": alerts}

    @app.get("/api/v1/orders/{identifier}")
    def get_order(identifier: str, actor=Depends(current_user), db=Depends(connection)):
        return order_json(db, order_row(db, actor["shg_id"], identifier))

    @app.post("/api/v1/orders", status_code=201)
    def create_order(body: Draft, key: Key, actor=Depends(current_user), db=Depends(connection)):
        shg = actor["shg_id"]

        def write():
            if not body.customer.strip():
                fail(422, "customer_required", "Enter a customer name.")
            if not db.execute("SELECT unixepoch(?)>unixepoch('now')", (f"{body.deadline}T23:59:59Z",)).fetchone()[0]:
                fail(422, "invalid_deadline", "Choose a delivery date that has not passed.")
            for item in body.items:
                if not db.execute("""
                    SELECT 1 FROM product_versions pv JOIN v_product_version_variant v ON v.product_version_id=pv.id
                    WHERE pv.id=? AND v.variant_id=? AND pv.shg_id=? AND pv.finished_unit=? AND pv.status='published'
                      AND pv.archived_at IS NULL
                """, (int(item.versionId), int(item.variantId), shg, item.unit)).fetchone():
                    fail(422, "invalid_profile", "Choose a published variant, version and matching unit.")
            identifier = "YF-" + str(db.execute("SELECT COALESCE(MAX(id),0)+101 FROM orders").fetchone()[0])
            first = body.items[0]
            oid = db.execute("""
                INSERT INTO orders(shg_id,product_version_id,order_no,customer_name,quantity,offered_unit_price,due_at)
                VALUES(?,?,?,?,?,?,?)
            """, (shg, first.versionId, identifier, body.customer.strip(), first.quantity, first.offeredPrice,
                  f"{body.deadline}T23:59:59Z")).lastrowid
            for item in body.items[1:]:
                db.execute("""INSERT INTO order_items(shg_id,order_id,product_version_id,quantity,offered_unit_price)
                           VALUES(?,?,?,?,?)""", (shg, oid, item.versionId, item.quantity, item.offeredPrice))
            audit(db, shg, oid, actor["id"], "order.draft_created")
            return order_json(db, order_row(db, shg, identifier))

        return once(db, actor, "order_create", key, body.model_dump(mode="json"), write)

    @app.post("/api/v1/orders/{identifier}/evaluate")
    def evaluate(identifier: str, actor=Depends(current_user), db=Depends(connection)):
        with immediate_write(db):
            order = order_row(db, actor["shg_id"], identifier)
            if order["status"] != "draft":
                fail(409, "draft_required", "Only draft orders can be evaluated.")
            return quote(db, order)[0]

    @app.post("/api/v1/orders/{identifier}/confirm")
    def confirm(identifier: str, body: Confirm, key: Key, actor=Depends(current_user), db=Depends(connection)):
        shg = actor["shg_id"]

        def write():
            order = order_row(db, shg, identifier)
            if order["status"] != "draft" or order["current_version"] != body.revision:
                fail(409, "stale_order", "Order changed. Reload and evaluate it again.")
            if db.execute("SELECT COUNT(*) FROM order_items WHERE order_id=?", (order["id"],)).fetchone()[0] != 1:
                fail(409, "multi_item_unavailable", "Confirmation is available for single-item orders only.")
            result, demands = quote(db, order)
            if not result["feasible"]:
                fail(409, "resources_insufficient", "Confirmed capacity or verified material is insufficient.")
            below = result["items"][0]["belowFloor"]
            if below and not (body.acknowledged and body.reason.strip()):
                fail(422, "price_acknowledgment_required", "Acknowledge the below-floor price and record a reason.")
            for material, amount in demands.items():
                db.execute("""
                    INSERT INTO material_reservations(shg_id,order_id,material_id,qty_reserved,needed_from,created_by)
                    VALUES(?,?,?,?,strftime('%Y-%m-%dT%H:%M:%fZ','now'),?)
                """, (shg, order["id"], material, str(amount), actor["id"]))
            db.execute("""
                UPDATE orders SET status='confirmed',confirmed_at=strftime('%Y-%m-%dT%H:%M:%fZ','now'),
                confirmed_by=?,price_override_reason=?,cost_snapshot=?,current_version=current_version+1 WHERE id=?
            """, (actor["id"], body.reason.strip() if below else None,
                  json.dumps({"schema_version": 1, **result}), order["id"]))
            audit(db, shg, order["id"], actor["id"], "order.confirmed", {"below_floor": below})
            return order_json(db, order_row(db, shg, identifier))

        return once(db, actor, "order_confirm", key, [identifier, body.model_dump()], write)

    @app.post("/api/v1/events/confirm", status_code=201)
    @app.post("/api/v1/disruptions", status_code=201)
    def report(body: Disruption, key: Key, actor=Depends(current_user), db=Depends(connection)):
        def write():
            order = order_row(db, actor["shg_id"], body.orderId)
            if order["status"] not in ("confirmed", "in_production", "ready") or not body.details.strip():
                fail(422, "disruption_context", "Choose an active order and add disruption details.")
            for subject, table in ((body.affectedMemberId, "members"), (body.affectedMaterialId, "materials")):
                if subject is not None and not db.execute(
                    f"SELECT 1 FROM {table} WHERE id=? AND shg_id=?", (subject, actor["shg_id"])
                ).fetchone():
                    fail(404, "resource_not_found", "Affected resource not found.")
            identifier = db.execute("""
                INSERT INTO disruption_events(order_id,type,source,raw_message,entered_by,affected_member_id,affected_material_id)
                VALUES(?,?,'form',?,?,?,?)
            """, (order["id"], body.type, body.details.strip(), actor["id"], body.affectedMemberId, body.affectedMaterialId)).lastrowid
            audit(db, actor["shg_id"], order["id"], actor["id"], "disruption.reported", {"disruption_id": identifier})
            return {"id": str(identifier)}

        return once(db, actor, "disruption_report", key, body.model_dump(), write)

    @app.get("/api/v1/orders/{identifier}/tasks")
    def tasks(identifier: str, actor=Depends(current_user), db=Depends(connection)):
        order = order_row(db, actor["shg_id"], identifier)
        return [dict(row) for row in db.execute("""
            SELECT id,name,hours_per_unit AS hoursPerUnit,setup_hours AS setupHours,
                   min_lag_hours AS minLagHours,predecessor_id AS predecessorId,
                   default_pay_method AS payMethod,default_pay_rate AS payRate
            FROM product_tasks WHERE product_version_id=? AND kind='active' AND duration_basis='per_unit'
              AND default_pay_method IN ('unit','hour') AND default_pay_rate IS NOT NULL
            ORDER BY seq
        """, (order["product_version_id"],))]

    @app.get("/api/v1/work")
    def work(actor=Depends(current_user), db=Depends(connection)):
        return [dict(row) for row in db.execute("""
            SELECT w.id,o.order_no AS orderId,m.name AS memberName,t.name AS task,w.starts_at AS startsAt,
                   w.ends_at AS endsAt,w.assigned_qty AS quantity,w.assigned_hours AS hours,
                   w.status,w.pay_method AS payMethod,w.pay_rate AS payRate
            FROM work_allocations w JOIN orders o ON o.id=w.order_id JOIN members m ON m.id=w.member_id
            JOIN product_tasks t ON t.id=w.task_id WHERE w.shg_id=? ORDER BY w.starts_at,w.id
        """, (actor["shg_id"],))]

    @app.post("/api/v1/work/allocations", status_code=201)
    def allocate(body: Allocation, key: Key, actor=Depends(current_user), db=Depends(connection)):
        from decimal import ROUND_CEILING
        from stage05_orders import dec

        shg = actor["shg_id"]

        def write():
            order = order_row(db, shg, body.orderId)
            if order["status"] not in ("confirmed", "in_production") or order["current_version"] != body.revision:
                fail(409, "stale_order", "Refresh the confirmed order before assigning work.")
            slot = db.execute("""
                SELECT a.member_id FROM member_availability a JOIN members m ON m.id=a.member_id
                WHERE a.id=? AND m.shg_id=? AND a.status='confirmed' AND m.archived_at IS NULL
            """, (body.availabilityId, shg)).fetchone()
            task = db.execute("""
                SELECT * FROM product_tasks WHERE id=? AND product_version_id=? AND kind='active'
                  AND duration_basis='per_unit' AND default_pay_method IN ('unit','hour')
                  AND default_pay_rate IS NOT NULL AND predecessor_id IS NULL AND min_lag_hours=0
            """, (body.taskId, order["product_version_id"])).fetchone()
            if not slot or not task or not body.agreement.strip():
                fail(422, "allocation_context", "Select an eligible task and confirmed window and record member agreement.")
            if body.startsAt.utcoffset() is None or body.endsAt.utcoffset() is None:
                fail(422, "timezone_required", "Send timezone-aware start and end times.")
            dates = (body.startsAt.isoformat(), body.endsAt.isoformat())
            if not db.execute("""
                SELECT unixepoch(?)>=unixepoch('now') AND unixepoch(?)<=unixepoch(?)
            """, (*dates, order["due_at"])).fetchone()[0]:
                fail(422, "allocation_deadline", "Choose a future slot ending by the order deadline.")
            handover = body.handoverDueAt
            if handover is not None and (handover.utcoffset() is None or handover < body.endsAt or not db.execute(
                "SELECT unixepoch(?) <= unixepoch(?)", (handover.isoformat(), order["due_at"])
            ).fetchone()[0]):
                fail(422, "handover_deadline", "Set a timezone-aware handover deadline between slot end and order deadline.")
            used = db.execute("""
                SELECT COALESCE(SUM(assigned_qty),0) FROM work_allocations
                WHERE order_id=? AND task_id=? AND status<>'cancelled'
            """, (order["id"], body.taskId)).fetchone()[0]
            if dec(used) + body.quantity > dec(order["quantity"]):
                fail(409, "quantity_overallocation", "The assigned quantity would exceed the order quantity for this task.")
            hours = (dec(task["setup_hours"]) + dec(task["hours_per_unit"]) * body.quantity).quantize(dec("0.01"), rounding=ROUND_CEILING)
            if hours <= 0 or body.endsAt <= body.startsAt:
                fail(422, "invalid_allocation_time", "Enter a valid work window with positive effort.")
            aid = db.execute("""
                INSERT INTO work_allocations(shg_id,order_id,member_id,task_id,availability_id,starts_at,ends_at,
                  assigned_qty,assigned_hours,pay_method,pay_rate,pay_agreed_note,handover_due_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (shg, order["id"], slot["member_id"], body.taskId, body.availabilityId, *dates,
                  body.quantity, str(hours), task["default_pay_method"], task["default_pay_rate"], body.agreement.strip(), handover.isoformat() if handover else None)).lastrowid
            db.execute("UPDATE orders SET current_version=current_version+1 WHERE id=?", (order["id"],))
            audit(db, shg, order["id"], actor["id"], "work.allocated", {"allocation_id": aid})
            return {"id": aid, "orderVersion": order["current_version"] + 1}

        return once(db, actor, "work_allocate", key, body.model_dump(mode="json"), write)

    @app.post("/api/v1/ai/chat")
    @app.post("/api/v1/events/preview")
    def event_preview(body: Preview, actor=Depends(current_user), db=Depends(connection)):
        if not body.message.strip():
            fail(422, "message_required", "Enter a synthetic disruption message.")
        return preview(db, actor["shg_id"], body.message.strip())

    @app.post("/api/v1/orders/{identifier}/simulate")
    def simulate(identifier: str, body: Simulation, key: Key, actor=Depends(current_user), db=Depends(connection)):
        return once(db, actor, "recovery_simulate", key, [identifier, body.model_dump(mode="json")],
                    lambda: create_plan(db, actor, identifier, body.disruptionId, body.proposedDueAt))

    @app.post("/api/v1/recovery-plans/{plan}/validate")
    def validate(plan: int, body: Candidate, actor=Depends(current_user), db=Depends(connection)):
        with immediate_write(db):
            return validate_recovery_plan(db, actor["shg_id"], plan, body.candidateId)

    @app.post("/api/v1/recovery-plans/{plan}/approve")
    def approve(plan: int, body: ApproveRecovery, key: Key, actor=Depends(current_user), db=Depends(connection)):
        if not body.confirmed or not body.customerAgreement.strip():
            fail(422, "customer_agreement_required", "Confirm the change and record customer agreement.")
        try:
            return approve_deadline_recovery(db, shg_id=actor["shg_id"], actor_id=actor["id"], plan_id=plan,
                candidate_id=body.candidateId, expected_version=body.revision, key=key, confirmed=body.confirmed,
                customer_agreement=body.customerAgreement.strip(), require_stage06=True)
        except LookupError:
            fail(404, "recovery_not_found", "Recovery candidate not found.")
        except ValueError as error:
            if str(error) == "stale_recovery":
                fail(409, "stale_recovery", "The order or resources changed. Recalculate the recovery options.")
            fail(409, str(error), "Recovery could not be applied. Review or recalculate the proposal.")

    attach_setup(app, connection, current_user, once)
    attach_production(app, connection, current_user, once)
    attach_earnings(app, connection, current_user, once)
    attach_release(app, connection, current_user, once)
    return app


app = create_app(os.environ.get("YUKTIFLOW_DB_PATH", DEMO_PATH))
