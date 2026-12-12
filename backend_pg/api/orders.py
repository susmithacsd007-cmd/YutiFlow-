"""PostgreSQL drafts, price checks and single-item confirmation."""
from collections import defaultdict
from datetime import date, datetime, time
from decimal import Decimal, ROUND_CEILING
from types import SimpleNamespace
import json
from typing import Annotated, Literal
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from backend_pg.api.prototype import coordinator, fail, order_rows, tenant
from backend_pg.engines import feasibility, pricing
from backend_pg.services.operations import record, replay

router = APIRouter()
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=128)]
Identifier = Annotated[str, StringConstraints(pattern=r"^[1-9][0-9]{0,17}$")]
Money = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,7}(\.[0-9]{1,2})?$")]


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


def execute(db, sql, params):
    return db.execute(text(sql), params)


def draft_values(db, params, body):
    due = datetime.combine(body.deadline, time(17), tzinfo=ZoneInfo("Asia/Kolkata"))
    now = execute(db, "SELECT now()", {}).scalar_one()
    if due <= now or not body.customer.strip():
        fail(422, "invalid_draft", "Enter a customer and a future delivery deadline.")
    lines = [draft_line(db, params, item) for item in body.items]
    return {**params, **lines[0], "customer": body.customer.strip(), "due": due}, lines[1:]


def draft_line(db, params, item):
    version = execute(db, """SELECT v.id FROM product_versions v JOIN product_variants a
                          ON a.id=v.variant_id AND a.shg_id=v.shg_id
                          JOIN products p ON p.id=v.product_id AND p.shg_id=v.shg_id
                          WHERE v.shg_id=:shg AND v.id=:version AND a.id=:variant
                          AND v.finished_unit=:unit AND v.status='published' AND v.planning IS NULL AND a.is_active
                          AND v.archived_at IS NULL AND p.archived_at IS NULL""",
                      {**params, "version": int(item.versionId), "variant": int(item.variantId), "unit": item.unit}).scalar_one_or_none()
    if not version:
        fail(422, "invalid_product_version", "Choose a published version for this variant and unit.")
    return {"version": version, "quantity": item.quantity, "price": Decimal(item.offeredPrice)}


def insert_supplemental_lines(db, params, order_id, lines):
    for line in lines:
        execute(db, """INSERT INTO order_items(shg_id,order_id,product_version_id,quantity,offered_unit_price)
          VALUES(:shg,:order,:version,:quantity,:price)""", {**params, **line, "order":order_id})


@router.post("/orders", status_code=201)
def create_order(body: Draft, key: Key, actor=Depends(coordinator), data=Depends(tenant)):
    db, params = data
    existing, meta = replay(db, params, actor, "api_order_create", key, body.model_dump(mode="json"))
    if existing:
        return existing["response"]
    values, lines = draft_values(db, params, body)
    identifier = f"YF-{uuid4().int}"
    order_id = execute(db, """INSERT INTO orders(shg_id,product_version_id,order_no,customer_name,
                                quantity,offered_unit_price,due_at)
                              VALUES (:shg,:version,:identifier,:customer,:quantity,:price,:due) RETURNING id""",
                       {**values, "identifier": identifier}).scalar_one()
    insert_supplemental_lines(db, params, order_id, lines)
    response = order_rows(db, params, identifier)[0]
    record(db, meta, order_id, response)
    db.commit()
    return response


class EditDraft(Draft):
    revision: int = Field(strict=True, ge=1)


@router.post("/orders/{identifier}/edit")
def edit_order(identifier: str, body: EditDraft, key: Key, actor=Depends(coordinator), data=Depends(tenant)):
    db, params = data
    existing, meta = replay(db, params, actor, "api_order_edit", key, [identifier, body.model_dump(mode="json")])
    if existing:
        return existing["response"]
    row = execute(db, """SELECT id,status,current_version FROM orders
        WHERE shg_id=:shg AND order_no=:identifier AND planning_location_id IS NULL FOR UPDATE""", {**params, "identifier": identifier}).one_or_none()
    if row is None:
        fail(404, "order_not_found", "Order not found.")
    if row.status not in {"draft","checked"} or row.current_version != body.revision:
        fail(409, "stale_draft", "Reload the current draft before editing.")
    values, lines = draft_values(db, params, body)
    execute(db, """UPDATE orders SET product_version_id=:version,customer_name=:customer,
        quantity=:quantity,offered_unit_price=:price,due_at=:due,status='draft',
        current_version=current_version+1,cost_snapshot=NULL,price_override_reason=NULL
        WHERE shg_id=:shg AND id=:oid""", {**values, "oid": row.id})
    execute(db, """DELETE FROM order_items WHERE shg_id=:shg AND order_id=:order AND NOT is_legacy_line""",
            {**params, "order":row.id})
    insert_supplemental_lines(db, params, row.id, lines)
    response = order_rows(db, params, identifier)[0]
    record(db, meta, row.id, response)
    db.commit()
    return response


def compute(db, params, identifier, *, lock=False):
    sql = """SELECT o.*, v.planning, v.packaging_per_unit, v.overhead_per_unit, v.overhead_per_order,
                     v.target_margin, v.pricing_method, v.finished_unit, p.name, now() AS as_of
             FROM orders o JOIN product_versions v ON v.id=o.product_version_id AND v.shg_id=o.shg_id
             JOIN products p ON p.id=v.product_id AND p.shg_id=v.shg_id
             WHERE o.shg_id=:shg AND o.order_no=:identifier"""
    row = execute(db, sql + (" FOR UPDATE OF o" if lock else ""),
                  {**params, "identifier": identifier}).one_or_none()
    if not row:
        fail(404, "order_not_found", "Order not found.")
    if row.status not in {"draft", "checked"}:
        fail(409, "draft_required", "Only drafts may be evaluated or confirmed.")
    count = execute(db, "SELECT count(*) FROM order_items WHERE order_id=:order AND shg_id=:shg",
                    {**params, "order":row.id}).scalar_one()
    if count != 1:
        fail(422, "single_item_required", "Only single-item orders can be confirmed until atomic scheduling is available.")
    result, plan, demands = compute_line(db, params, row)
    return row, result, plan, demands


def compute_line(db, params, row, held=None, booked=()):
    if row.planning is not None:
        fail(422, "b3_profile_not_enabled", "This profile requires the new order pricing workflow.")
    order_params = {**params, "version": row.product_version_id, "due": row.due_at}
    bom = execute(db, """SELECT b.* FROM bom_items b WHERE shg_id=:shg AND product_version_id=:version""",
                  order_params).all()
    tasks = execute(db, "SELECT * FROM product_tasks WHERE product_version_id=:version", order_params).all()
    if (not bom or any(b.basis != "unit" for b in bom) or len(tasks) != 1
        or row.quantity != int(row.quantity)):
        fail(422, "unsupported_profile", "Use a single-task profile with a per-unit materials list.")
    task = tasks[0]
    if (task.duration_basis != "per_unit" or task.kind != "active" or task.setup_hours or task.min_lag_hours
        or not task.hours_per_unit or task.default_pay_method not in {"unit", "hour"}):
        fail(422, "unsupported_task", "Use a per-unit task with unit or hourly compensation.")
    work = pricing.Task(task.hours_per_unit, task.default_pay_rate, task.default_pay_method)
    result = pricing.quote(quantity=int(row.quantity), offered=row.offered_unit_price,
        materials=[pricing.Material(b.qty_per_basis,b.unit_cost,b.waste_factor) for b in bom],
        tasks=[work], packaging=row.packaging_per_unit, overhead_per_unit=row.overhead_per_unit,
        overhead_per_order=row.overhead_per_order, target=row.target_margin, method=row.pricing_method)
    demands = defaultdict(Decimal)
    for b in bom:
        demands[b.material_id] += b.qty_per_basis * (1 + b.waste_factor)
    stock = {}
    for mid in sorted(demands):
        balance = execute(db, """SELECT material_supply_at(:mid,now(),false),
            COALESCE((SELECT sum(remaining) FROM v_reservation_balance
                      WHERE material_id=:mid AND status='active'),0)""", {"mid": mid}).one()
        stock[str(mid)] = feasibility.Stock(max(Decimal(0), balance[0]), max(Decimal(0), balance[1]) + (held or {}).get(mid, 0))
    skill = task.required_skill or ""
    windows = execute(db, """SELECT a.*, ARRAY(SELECT skill_name FROM member_skills WHERE member_id=m.id) AS skills
        FROM member_availability a JOIN members m ON m.id=a.member_id
        WHERE m.shg_id=:shg AND m.archived_at IS NULL AND a.status='confirmed'
          AND a.end_at>now() AND a.start_at<:due""", order_params).all()
    jobs = execute(db, """SELECT w.* FROM work_allocations w WHERE w.shg_id=:shg AND w.status IN ('planned','active')
                         AND w.ends_at>now() AND w.starts_at<:due""", order_params).all()
    try:
        plan = feasibility.estimate(quantity=int(row.quantity), materials={str(k):v for k,v in demands.items()},
            stock=stock, skill=skill, task=work,
            windows=[feasibility.Window(w.member_id,w.start_at,w.end_at,w.hours,frozenset(w.skills + [""]),True) for w in windows],
            commitments=[feasibility.Commitment(w.member_id,w.starts_at,w.ends_at,w.assigned_hours) for w in jobs] + list(booked),
            now=row.as_of, deadline=row.due_at)
    except ValueError:
        fail(409, "invalid_capacity", "Confirmed work windows or existing allocations require review.")
    return result, plan, demands


def evaluation(row, quote, plan):
    cents = pricing.money_cents
    return {"revision": row.current_version, "feasible": plan.feasible_quantity >= row.quantity,
            "assumptions": ["Confirmed work windows and verified stock only. Suggestions do not book time."],
            "limitingResources": list(plan.limiting_resources),
            "suggestions": list(plan.suggestions),
            "items": [{"label": row.name, "unit": row.finished_unit, "materialCents": cents(quote.material_per_unit),
                        "labourCents": cents(quote.labour_per_unit), "overheadCents": cents(quote.overhead_per_unit),
                        "costCents": cents(quote.cost_per_unit), "floorCents": quote.price_floor_cents,
                        "offeredCents": quote.offered_cents, "marginPercent": quote.margin_percent,
                        "feasibleQuantity": plan.feasible_quantity, "belowFloor": quote.below_floor}]}


@router.post("/orders/{identifier}/evaluate")
def evaluate_order(identifier: str, data=Depends(tenant)):
    db, params = data
    rows = execute(db, """SELECT o.current_version,o.due_at,o.status,now() AS as_of,v.planning,
               i.product_version_id,i.quantity,i.offered_unit_price,v.packaging_per_unit,v.overhead_per_unit,
               v.overhead_per_order,v.target_margin,v.pricing_method,v.finished_unit,p.name
        FROM orders o JOIN order_items i ON i.order_id=o.id AND i.shg_id=o.shg_id
        JOIN product_versions v ON v.id=i.product_version_id AND v.shg_id=o.shg_id
        JOIN products p ON p.id=v.product_id AND p.shg_id=o.shg_id
        WHERE o.shg_id=:shg AND o.order_no=:identifier ORDER BY i.is_legacy_line DESC,i.id""",
        {**params, "identifier": identifier}).mappings().all()
    if not rows:
        fail(404, "order_not_found", "Order not found.")
    if rows[0]["status"] not in {"draft", "checked"}:
        fail(409, "draft_required", "Only drafts may be evaluated.")
    held = defaultdict(Decimal)
    booked = []
    results = []
    for record in rows:
        row = SimpleNamespace(**record)
        quote, plan, demands = compute_line(db, params, row, held, booked)
        results.append(evaluation(row, quote, plan))
        for material, demand in demands.items():
            held[material] += demand * row.quantity
        booked.extend(feasibility.Commitment(slot.member_id, slot.start, slot.end,
                                             feasibility.duration_hours(slot.start,slot.end))
                      for slot in plan.suggestions)
    if len(results) == 1:
        return results[0]
    feasible = all(entry["feasible"] for entry in results)
    return {"revision": rows[0]["current_version"], "feasible": feasible,
            "assessment": "candidate_schedule" if feasible else "no_schedule_found",
            "assumptions": ["A draft estimates verified stock and confirmed work without booking resources.",
                            "A failed scheduling attempt does not prove infeasibility."],
            "limitingResources": list(dict.fromkeys(limit for entry in results for limit in entry["limitingResources"])),
            "suggestions": [], "items": [entry["items"][0] for entry in results]}


@router.post("/orders/{identifier}/confirm")
def confirm_order(identifier: str, body: Confirm, key: Key, actor=Depends(coordinator), data=Depends(tenant)):
    db, params = data
    existing, meta = replay(db, params, actor, "api_order_confirm", key, [identifier, body.model_dump(mode="json")])
    if existing:
        return existing["response"]
    row, quote, plan, demands = compute(db, params, identifier, lock=True)
    try:
        pricing.validate_confirmation(quote, expected_version=body.revision, current_version=row.current_version,
                                      acknowledged=body.acknowledged, reason=body.reason)
    except ValueError as exc:
        fail(409, str(exc), "Refresh the order or acknowledge the below-floor price with a reason.")
    if plan.feasible_quantity < row.quantity or row.due_at <= row.as_of:
        fail(409, "order_not_feasible", "Verified stock, confirmed capacity or the deadline cannot support this order.")
    try:
        for mid in sorted(demands):
            amount = (demands[mid] * row.quantity).quantize(Decimal(".0001"), rounding=ROUND_CEILING)
            execute(db, "SELECT reserve_material(:oid,:mid,:amount,now(),NULL,false,:actor)",
                    {"oid": row.id, "mid": mid, "amount": amount, "actor": actor.user_id})
        snap = evaluation(row, quote, plan)["items"][0]
        execute(db, """UPDATE orders SET status='confirmed',confirmed_at=now(),confirmed_by=:actor,
             current_version=current_version+1,price_override_reason=:reason,cost_snapshot=CAST(:snapshot AS jsonb)
             WHERE id=:id AND shg_id=:shg""",
             {**meta, "id": row.id, "reason": body.reason.strip() if quote.below_floor else None,
              "snapshot": json.dumps({"schema_version":1, **snap}, default=str)})
        response = order_rows(db, params, identifier)[0]
        record(db, meta, row.id, response)
        db.commit()
    except DBAPIError as exc:
        db.rollback()
        if getattr(exc.orig, "sqlstate", None) in {"P0001","23514","40001","40P01"}:
            fail(409, "reservation_conflict", "Inventory changed during confirmation. Re-evaluate the order.")
        raise
    return response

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


def rows(data, sql, **extra):
    db, params = data
    return [dict(row) for row in execute(db, sql, {**params, **extra}).mappings()]


@router.get("/members")
def members(data=Depends(tenant)):
    return rows(data, """SELECT id,name,work_mode AS "workMode",phone IS NOT NULL AS "hasPhone",
                         preferred_language AS "preferredLanguage"
                         FROM members WHERE shg_id=:shg AND archived_at IS NULL ORDER BY id""")


@router.get("/availability")
def availability(data=Depends(tenant)):
    return rows(data, """SELECT a.id,a.member_id AS "memberId",m.name AS "memberName",
         a.start_at AS "startsAt",a.end_at AS "endsAt",a.status,a.hours,
         GREATEST(a.hours-COALESCE((SELECT sum(w.assigned_hours) FROM work_allocations w
            WHERE w.availability_id=a.id AND w.status<>'cancelled'),0),0) AS "freeHours"
         FROM member_availability a JOIN members m ON m.id=a.member_id
         WHERE m.shg_id=:shg AND m.archived_at IS NULL ORDER BY a.start_at,a.id""")


@router.get("/work")
def work_list(data=Depends(tenant)):
    return rows(data, """SELECT w.id,o.order_no AS "orderId",m.name AS "memberName",t.name AS task,
        w.starts_at AS "startsAt",w.ends_at AS "endsAt",w.assigned_qty AS quantity,w.assigned_hours AS hours,
        w.status,w.pay_method AS "payMethod",w.pay_rate AS "payRate"
        FROM work_allocations w JOIN orders o ON o.id=w.order_id
        JOIN members m ON m.id=w.member_id JOIN product_tasks t ON t.id=w.task_id
        WHERE w.shg_id=:shg ORDER BY w.starts_at,w.id""")


@router.get("/orders/{identifier}/tasks")
def order_tasks(identifier: str, data=Depends(tenant)):
    return rows(data, """SELECT t.id,t.name,t.hours_per_unit AS "hoursPerUnit",t.setup_hours AS "setupHours",
         t.default_pay_method AS "payMethod",t.default_pay_rate AS "payRate"
         FROM orders o JOIN product_tasks t ON t.product_version_id=o.product_version_id
         WHERE o.shg_id=:shg AND o.order_no=:identifier AND t.kind='active'
         AND t.duration_basis='per_unit' AND t.default_pay_method IN ('hour','unit')
         AND t.predecessor_id IS NULL AND t.min_lag_hours=0 ORDER BY t.seq""", identifier=identifier)


@router.post("/work/allocations", status_code=201)
def allocate(body: Allocation, key: Key, actor=Depends(coordinator), data=Depends(tenant)):
    db, params = data
    existing, meta = replay(db, params, actor, "api_work_allocate", key, body.model_dump(mode="json"))
    if existing:
        return existing["response"]
    order = execute(db, """SELECT *,now() AS as_of FROM orders WHERE shg_id=:shg AND order_no=:identifier
                           FOR UPDATE""", {**params, "identifier": body.orderId}).one_or_none()
    if order is None:
        fail(404, "order_not_found", "Order not found.")
    if order.status not in {"confirmed","in_production"} or body.revision != order.current_version:
        fail(409, "stale_order", "Reload the confirmed order before allocating work.")
    dates = [body.startsAt, body.endsAt] + ([body.handoverDueAt] if body.handoverDueAt else [])
    if any(value.utcoffset() is None for value in dates):
        fail(422, "timezone_required", "The work and handover times require a time zone.")
    if not order.as_of <= body.startsAt < body.endsAt <= (body.handoverDueAt or order.due_at) <= order.due_at:
        fail(422, "allocation_deadline", "Choose future work and handover times before delivery.")
    task = execute(db, """SELECT * FROM product_tasks WHERE id=:task AND product_version_id=:version
        AND kind='active' AND duration_basis='per_unit' AND default_pay_method IN ('unit','hour')
        AND predecessor_id IS NULL AND min_lag_hours=0""",
        {"task": body.taskId, "version": order.product_version_id}).one_or_none()
    if task is None or not body.agreement.strip():
        fail(422, "allocation_context", "Select a supported task and record the member agreement.")
    member = execute(db, """SELECT m.id FROM member_availability a JOIN members m ON m.id=a.member_id
        WHERE a.id=:slot AND m.shg_id=:shg AND m.archived_at IS NULL AND a.status='confirmed'
        AND (CAST(:skill AS text) IS NULL OR EXISTS (SELECT 1 FROM member_skills s WHERE s.member_id=m.id AND s.skill_name=:skill))
        FOR UPDATE OF a""", {**params, "slot": body.availabilityId, "skill": task.required_skill}).scalar_one_or_none()
    if member is None:
        fail(422, "allocation_member", "Choose a confirmed window for an eligible member.")
    assigned = execute(db, """SELECT COALESCE(sum(assigned_qty),0) FROM work_allocations
         WHERE order_id=:oid AND task_id=:task AND status<>'cancelled'""",
         {"oid": order.id, "task": body.taskId}).scalar_one()
    if assigned + body.quantity > order.quantity:
        fail(409, "quantity_overallocation", "Assigned units would exceed the order quantity.")
    hours = (task.setup_hours + task.hours_per_unit * body.quantity).quantize(Decimal(".01"), rounding=ROUND_CEILING)
    if hours <= 0 or hours > min(Decimal("999.99"), feasibility.duration_hours(body.startsAt, body.endsAt)):
        fail(422, "allocation_effort", "The selected work interval cannot fit the required effort.")
    receipt = body.agreement.strip()
    if body.handoverDueAt:
        receipt += " | Handover due " + body.handoverDueAt.isoformat()
    try:
        allocation_id = execute(db, """INSERT INTO work_allocations(shg_id,order_id,member_id,task_id,
               availability_id,starts_at,ends_at,assigned_qty,assigned_hours,pay_method,pay_rate,pay_agreed_note)
               VALUES (:shg,:oid,:member,:task,:slot,:start,:end,:qty,:hours,:method,:rate,:agreement) RETURNING id""",
               {**params, "oid": order.id, "member": member, "task": body.taskId, "slot": body.availabilityId,
                "start": body.startsAt, "end": body.endsAt, "qty": body.quantity, "hours": hours,
                "method": task.default_pay_method, "rate": task.default_pay_rate, "agreement": receipt}).scalar_one()
        updated_version = execute(db, """UPDATE orders SET current_version=current_version+1
            WHERE id=:oid AND shg_id=:shg RETURNING current_version""", {**params, "oid": order.id}).scalar_one()
        response = {"id": allocation_id, "orderVersion": updated_version}
        record(db, meta, order.id, response)
        db.commit()
    except DBAPIError as exc:
        db.rollback()
        if getattr(exc.orig, "sqlstate", None) in {"23P01","23514","P0001","40001","40P01"}:
            fail(409, "allocation_conflict", "The window or member capacity changed. Reload before retrying.")
        raise
    return response


class Disruption(BaseModel):
    orderId: str = Field(min_length=1, max_length=50)
    type: Literal["material_delay", "material_shortage", "member_unavailable", "quality_failure", "production_delay", "other"]
    details: str = Field(min_length=1, max_length=1000)
    affectedMemberId: int | None = Field(default=None, strict=True, gt=0)
    affectedMaterialId: int | None = Field(default=None, strict=True, gt=0)


@router.post("/disruptions", status_code=201)
def report_disruption(body: Disruption, key: Key, actor=Depends(coordinator), data=Depends(tenant)):
    db, params = data
    existing, meta = replay(db, params, actor, "api_disruption_report", key, body.model_dump(mode="json"))
    if existing:
        return existing["response"]
    order = execute(db, """SELECT id,status,planning_location_id FROM orders WHERE shg_id=:shg AND order_no=:identifier FOR UPDATE""",
                    {**params, "identifier": body.orderId}).one_or_none()
    if order is None:
        fail(404, "order_not_found", "Order not found.")
    if order.status not in {"confirmed","in_production","ready"}:
        fail(409, "active_order_required", "Select an active confirmed order.")
    if not body.details.strip():
        fail(422, "details_required", "Describe the disruption.")
    for target, query in (
        (body.affectedMemberId, "SELECT id FROM members WHERE id=:target AND shg_id=:shg"),
        (body.affectedMaterialId, "SELECT id FROM materials WHERE id=:target AND shg_id=:shg"),
    ):
        if target is not None and execute(db, query, {**params, "target": target}).scalar_one_or_none() is None:
            fail(422, "invalid_disruption_reference", "Choose a member or material from this SHG.")
    disruption_id = execute(db, """INSERT INTO disruption_events(order_id,type,raw_message,entered_by,
         affected_member_id,affected_material_id,status,confirmed_by,confirmed_at)
         VALUES (:oid,:kind,:details,:actor,:member,:material,'confirmed',:actor,now()) RETURNING id""",
         {**meta, "oid": order.id, "kind": body.type, "details": body.details.strip(),
          "member": body.affectedMemberId, "material": body.affectedMaterialId}).scalar_one()
    # A planned order's recovery fingerprint already includes confirmed disruptions.
    if order.planning_location_id is None:
        execute(db, """UPDATE orders SET current_version=current_version+1 WHERE id=:oid AND shg_id=:shg""",
                {**params,"oid":order.id})
    response = {"id": str(disruption_id)}
    record(db, meta, order.id, response)
    db.commit()
    return response


class CompensationProposal(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    payMethod: Literal["unit", "hour", "task", "agreed"]
    rate: Annotated[str, StringConstraints(pattern=r"^[0-9]{1,8}(\.[0-9]{1,4})?$")]


@router.post("/work/allocations/{allocation_id}/compensation-proposals", status_code=201)
def propose_compensation(allocation_id: int, body: CompensationProposal, key: Key,
                         actor=Depends(coordinator), data=Depends(tenant)):
    db, params = data
    if not body.reason.strip():
        fail(422, "reason_required", "Give a reason for the proposed compensation correction.")
    existing, meta = replay(db, params, actor, "api_compensation_proposal", key, [allocation_id, body.model_dump()])
    if existing:
        return existing["response"]
    allocation = execute(db, """SELECT id,order_id,member_id FROM work_allocations
        WHERE shg_id=:shg AND id=:allocation""", {**params, "allocation":allocation_id}).one_or_none()
    if allocation is None:
        fail(404, "allocation_not_found", "Work allocation not found.")
    proposal = execute(db, """
        INSERT INTO allocation_compensation_proposals(shg_id,allocation_id,member_id,proposed_by,
                                                      reason,proposed_method,proposed_rate)
        VALUES(:shg,:allocation,:member,:actor,:reason,:method,:rate) RETURNING id
    """, {**meta, "allocation":allocation_id, "member":allocation.member_id,
           "reason":body.reason.strip(), "method":body.payMethod, "rate":Decimal(body.rate)}).scalar_one()
    response = {"id":proposal, "status":"pending_member_consent"}
    record(db, meta, allocation.order_id, response)
    db.commit()
    return response

class CancelOrder(BaseModel):
    revision: int = Field(strict=True, ge=1)
    reason: str = Field(min_length=1,max_length=500)


class OrderLotActivity(BaseModel):
    reservationId: int = Field(strict=True,gt=0)
    lotId: int = Field(strict=True,gt=0)
    kind: Literal["consume","damage"]
    quantity: Annotated[str, StringConstraints(pattern=r"^[0-9]{1,10}(\.[0-9]{1,4})?$")]
    eventKey: str = Field(min_length=8,max_length=128)
    reason: str = Field(min_length=1,max_length=500)


@router.post("/orders/{identifier}/cancel")
def cancel_order(identifier: str, body: CancelOrder, key: Key, actor=Depends(coordinator), data=Depends(tenant)):
    db,params=data
    existing,meta=replay(db,params,actor,"api_order_cancel",key,[identifier,body.model_dump()])
    if existing:
        return existing["response"]
    order_id=execute(db,"SELECT id FROM orders WHERE shg_id=:shg AND order_no=:identifier",
                     {**params,"identifier":identifier}).scalar_one_or_none()
    if order_id is None:
        fail(404,"order_not_found","Order not found.")
    try:
        released=execute(db,"SELECT public.yf20_cancel_unstarted_order(:id,:revision,:reason)",
                         {"id":order_id,"revision":body.revision,"reason":body.reason.strip()}).scalar_one()
        response={"status":"cancelled","orderVersion":body.revision+1,"releasedReservationCount":released}
        record(db,meta,order_id,response)
        db.commit()
    except DBAPIError as exc:
        db.rollback()
        if getattr(exc.orig,"sqlstate",None) in {"23514","P0001","40001","40P01"}:
            fail(409,"cancellation_conflict","This order changed or has commitments that must be reconciled first.")
        raise
    return response


@router.post("/orders/{identifier}/lot-activity",status_code=201)
def record_lot_activity(identifier: str, body: OrderLotActivity, key: Key, actor=Depends(coordinator), data=Depends(tenant)):
    db,params=data
    existing,meta=replay(db,params,actor,"api_lot_activity",key,[identifier,body.model_dump()])
    if existing:
        return existing["response"]
    order_id=execute(db,"SELECT id FROM orders WHERE shg_id=:shg AND order_no=:identifier",
                     {**params,"identifier":identifier}).scalar_one_or_none()
    if order_id is None:
        fail(404,"order_not_found","Order not found.")
    try:
        event_id=execute(db,"SELECT public.yf20_order_lot_activity(:id,:reserve,:lot,:kind,:qty,:event,:reason)",
                         {"id":order_id,"reserve":body.reservationId,"lot":body.lotId,"kind":body.kind,
                          "qty":Decimal(body.quantity),"event":"api:"+body.eventKey,"reason":body.reason.strip()}).scalar_one()
        response={"id":event_id}
        record(db,meta,order_id,response)
        db.commit()
    except DBAPIError as exc:
        db.rollback()
        if getattr(exc.orig,"sqlstate",None) in {"23503","23505","23514","P0001","40001","40P01"}:
            fail(409,"lot_activity_conflict","Verify this order's lot claim, quantity and event key.")
        raise
    return response

class OrderLotClaim(BaseModel):
    reservationId: int = Field(strict=True,gt=0)
    lotId: int = Field(strict=True,gt=0)
    quantity: Annotated[str, StringConstraints(pattern=r"^[0-9]{1,10}(\.[0-9]{1,4})?$")]


@router.post("/orders/{identifier}/lot-claims",status_code=201)
def claim_order_lot(identifier: str, body: OrderLotClaim, key: Key, actor=Depends(coordinator), data=Depends(tenant)):
    db,params=data
    existing,meta=replay(db,params,actor,"api_order_lot_claim",key,[identifier,body.model_dump()])
    if existing:
        return existing["response"]
    order_id=execute(db,"SELECT id FROM orders WHERE shg_id=:shg AND order_no=:identifier",
                     {**params,"identifier":identifier}).scalar_one_or_none()
    if order_id is None:
        fail(404,"order_not_found","Order not found.")
    try:
        execute(db,"SELECT public.yf20_claim_order_lot(:id,:reserve,:lot,:qty)",
                {"id":order_id,"reserve":body.reservationId,"lot":body.lotId,"qty":Decimal(body.quantity)})
        response={"reservationId":body.reservationId,"lotId":body.lotId,"quantity":body.quantity}
        record(db,meta,order_id,response)
        db.commit()
    except DBAPIError as exc:
        db.rollback()
        if getattr(exc.orig,"sqlstate",None) in {"23503","23505","23514","P0001","40001","40P01"}:
            fail(409,"lot_claim_conflict","Verify available lot stock and this order's reservation.")
        raise
    return response

class LotCustody(BaseModel):
    sourceLocationId: int = Field(strict=True,gt=0)
    destinationLocationId: int = Field(strict=True,gt=0)
    action: Literal["transfer","handover","return"]
    orderNo: str | None = Field(default=None,min_length=1,max_length=50)
    reason: str = Field(min_length=1,max_length=500)


@router.post("/inventory/lots/{lot_id}/custody")
def move_lot(lot_id: int, body: LotCustody, key: Key, actor=Depends(coordinator), data=Depends(tenant)):
    db,params=data
    existing,meta=replay(db,params,actor,"api_lot_custody",key,[lot_id,body.model_dump()])
    if existing:
        return existing["response"]
    order_id=None
    if body.orderNo is not None:
        order_id=execute(db,"SELECT id FROM orders WHERE shg_id=:shg AND order_no=:identifier",
                         {**params,"identifier":body.orderNo}).scalar_one_or_none()
        if order_id is None:
            fail(404,"order_not_found","Order not found.")
    try:
        quantity=execute(db,"SELECT public.yf20_move_lot(:lot,:source,:destination,:action,:order,:reason)",
                    {"lot":lot_id,"source":body.sourceLocationId,"destination":body.destinationLocationId,
                     "action":body.action,"order":order_id,"reason":body.reason.strip()}).scalar_one()
        response={"lotId":lot_id,"locationId":body.destinationLocationId,"quantity":str(quantity)}
        record(db,meta,order_id,response)
        db.commit()
    except DBAPIError as exc:
        db.rollback()
        if getattr(exc.orig,"sqlstate",None) in {"23503","23514","P0001","40001","40P01"}:
            fail(409,"lot_custody_conflict","Verify custody, available stock and the order allocation.")
        raise
    return response
