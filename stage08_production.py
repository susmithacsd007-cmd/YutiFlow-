"""Staged production, physical receipts and on-demand operational signals."""
from typing import Annotated, Literal

from fastapi import Depends, Header
from pydantic import BaseModel, Field, StringConstraints

from stage05_orders import fail, material_inventory

Key = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=128)]
Count = Annotated[int, Field(strict=True, ge=0, le=100000)]


class Update(BaseModel):
    batch: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    stage: Literal["report", "receive", "inspect", "rework", "reinspect", "confirm", "combined", "reverse"]
    quantity: Count = 0
    accepted: Count = 0
    rejected: Count = 0
    rework: Count = 0
    reason: str = Field(default="", max_length=500)


def production_available(db):
    return db.execute("PRAGMA user_version").fetchone()[0] >= 3


def snapshot(db, allocation, batch=None):
    query = "SELECT * FROM v_live_batch_updates WHERE allocation_id=?"
    rows = db.execute(query + (" AND batch_ref=?" if batch is not None else ""), (allocation, batch) if batch is not None else (allocation,)).fetchall()
    reports = sum(row["quantity"] for row in rows if row["stage"] == "report")
    receipts = sum(row["quantity"] for row in rows if row["stage"] == "receive")
    used = sum(row["quantity"] for row in rows if row["stage"] == "inspect")
    redone = sum(row["quantity"] for row in rows if row["stage"] == "rework")
    reinspected = sum(row["quantity"] for row in rows if row["stage"] == "reinspect")
    return {"reported": reports, "received": receipts, "accepted": sum(row["accepted"] for row in rows),
            "rejected": sum(row["rejected"] for row in rows), "reworkPending": sum(row["rework"] for row in rows)-redone,
            "pendingInspection": receipts-used, "pendingReinspection": redone-reinspected,
            "lastConfirmed": max((row["at"] for row in rows), default=None)}


def record(db, actor, allocation, body):
    a = db.execute("""
        SELECT w.*,o.status AS order_status,o.settled_at FROM work_allocations w JOIN orders o ON o.id=w.order_id
        WHERE w.id=? AND w.shg_id=?
    """, (allocation, actor["shg_id"])).fetchone()
    if not a:
        fail(404, "allocation_not_found", "Allocation not found.")
    if a["status"] == "cancelled" or a["order_status"] not in ("confirmed", "in_production", "ready") or a["settled_at"]:
        fail(409, "production_closed", "Production updates require an active, unsettled order and allocation.")
    stats = snapshot(db, allocation, body.batch)
    stage, q = body.stage, body.quantity
    inspected = stage in ("inspect", "reinspect", "combined")
    outcomes = body.accepted + body.rejected + body.rework
    if inspected and (outcomes != q or ((body.rejected or body.rework) and not body.reason.strip())):
        fail(422, "invalid_outcomes", "Inspection outcomes must total the inspected quantity. Explain any rejection or rework.")
    if (not inspected and outcomes) or (stage in ("reverse","confirm") and q) or (stage not in ("reverse","confirm") and not q):
        fail(422, "invalid_quantity", "Enter a quantity appropriate to this update.")
    actor_id = actor["id"]

    def add(kind, amount, outcomes=False, reverses=None):
        return db.execute("""
            INSERT INTO production_batch_updates(allocation_id,batch_ref,stage,quantity,accepted,rejected,rework,reason,actor_id,reverses_id)
            VALUES(?,?,?,?,?,?,?,?,?,?)
        """, (allocation, body.batch, kind, amount, body.accepted if outcomes else 0, body.rejected if outcomes else 0,
              body.rework if outcomes else 0, body.reason.strip() or None, actor_id, reverses)).lastrowid

    if stage in ("report", "combined"):
        legacy = db.execute("""
            SELECT COALESCE(SUM(reported_qty),0) FROM production_events
            WHERE allocation_id=? AND rework_of_id IS NULL AND voided_at IS NULL
        """, (allocation,)).fetchone()[0]
        if stats["reported"] or snapshot(db, allocation)["reported"] + legacy + q > a["assigned_qty"]:
            fail(409, "reported_quantity_conflict", "Use a new batch reference and stay within the assigned quantity.")
        identifier = add("report", q)
        if stage == "combined":
            add("receive", q)
            identifier = add("inspect", q, outcomes=True)
    else:
        if not stats["reported"]:
            fail(404, "batch_not_found", "Report the batch before recording a later stage.")
        capacity = {"receive": stats["reported"]-stats["received"], "inspect": stats["pendingInspection"],
                    "rework": stats["reworkPending"], "reinspect": stats["pendingReinspection"]}
        if stage in capacity and q > capacity[stage]:
            fail(409, "batch_quantity_conflict", "Quantity exceeds the units available at this batch stage.")
        if stage == "reverse":
            latest = db.execute("""
                SELECT id FROM v_live_batch_updates WHERE allocation_id=? AND batch_ref=? AND stage<>'confirm'
                ORDER BY id DESC LIMIT 1
            """, (allocation, body.batch)).fetchone()
            if not latest or not body.reason.strip():
                fail(422, "correction_reason_required", "Enter a reason to reverse the latest quantity update.")
            if db.execute("PRAGMA user_version").fetchone()[0] >= 5:
                reversing = db.execute("""
                    SELECT p.accepted,t.is_final FROM production_batch_updates p
                    JOIN work_allocations w ON w.id=p.allocation_id JOIN product_tasks t ON t.id=w.task_id WHERE p.id=?
                """, (latest["id"],)).fetchone()
                if reversing["is_final"] and reversing["accepted"] and db.execute("""
                    SELECT COALESCE((SELECT accepted_qty FROM v_order_accepted WHERE order_id=?),0)-?
                    < COALESCE((SELECT SUM(quantity) FROM order_dispatches WHERE order_id=?),0)
                """, (a["order_id"], reversing["accepted"], a["order_id"])).fetchone()[0]:
                    fail(409, "production_already_dispatched", "Cannot reverse accepted units already included in a dispatch.")
            identifier = add(stage, 0, reverses=latest["id"])
        else:
            identifier = add(stage, q, outcomes=inspected)
    db.execute("UPDATE orders SET current_version=current_version+1 WHERE id=?", (a["order_id"],))
    db.execute("""
        INSERT INTO audit_events(shg_id,order_id,actor_id,action,entity_type,entity_id,reason)
        VALUES(?,?,?,?,'production_batch_update',?,?)
    """, (actor["shg_id"], a["order_id"], actor_id, "production." + stage, identifier, body.reason.strip() or None))
    return {"id": identifier, "batch": body.batch, **snapshot(db, allocation, body.batch)}


def risks(db, shg):
    result = []
    def alert(category, title, order, detail, confirmed=None):
        result.append({"category": category, "title": title, "orderId": order, "detail": detail, "lastConfirmed": confirmed})
    for row in db.execute("""
        SELECT w.id,o.order_no,w.assigned_qty,a.status AS window_status,w.handover_due_at,
               unixepoch(w.handover_due_at)-unixepoch('now') AS until_handover,
               unixepoch(w.ends_at)<unixepoch('now') AS past_window,m.archived_at,m.name AS member_name
        FROM work_allocations w JOIN orders o ON o.id=w.order_id
        JOIN members m ON m.id=w.member_id JOIN member_availability a ON a.id=w.availability_id
        WHERE w.shg_id=? AND w.status IN ('planned','active') AND o.status IN ('confirmed','in_production','ready')
        ORDER BY w.id
    """, (shg,)):
        totals = snapshot(db, row["id"])
        legacy = db.execute("""SELECT COALESCE(SUM(reported_qty),0), MAX(recorded_at) FROM production_events
                              WHERE allocation_id=? AND rework_of_id IS NULL AND voided_at IS NULL""", (row["id"],)).fetchone()
        last = max(filter(None, (totals["lastConfirmed"], legacy[1])), default=None)
        remaining = max(0, row["assigned_qty"]-totals["reported"]-legacy[0])
        pending = totals["reported"] > totals["received"] or remaining > 0
        stale = not last or db.execute("SELECT unixepoch(?)<unixepoch('now','-1 day')", (last,)).fetchone()[0]
        order, record = row["order_no"], row["member_name"]
        if row["window_status"] != "confirmed" or row["archived_at"]:
            alert("Confirmed operational risk", "Allocation availability changed", order, f"{record}: review the member or capacity window.", last)
        if row["until_handover"] is not None and row["until_handover"] <= 86400 and pending:
            alert("Potential risk", "Handover deadline needs review", order, f'{record}: handover due {row["handover_due_at"][:10]}. Verify what has physically arrived.', last)
        if (remaining or totals["reported"] > totals["received"]) and (stale or row["past_window"]):
            alert("Information needs confirmation", "Production status needs confirmation", order,
                  f"{record}: ask the member for an update. Missing reports do not establish missed work.", last)
        if totals["rejected"] or totals["reworkPending"] or totals["pendingReinspection"]:
            alert("Confirmed operational risk", "Quality outcome needs follow-up", order, f"{record}: review rejected or rework units.", last)
    stock = material_inventory(db, shg, "now")
    for row in db.execute("""
        SELECT DISTINCT o.order_no,m.id,m.name FROM orders o JOIN bom_items b ON b.product_version_id=o.product_version_id
        JOIN materials m ON m.id=b.material_id WHERE o.shg_id=? AND o.status IN ('confirmed','in_production','ready')
    """, (shg,)):
        item = stock.get(row["id"])
        if item and item["reserved"] > item["physical"]:
            alert("Potential risk", "Verified materials may be insufficient", row["order_no"],
                  f'{row["name"]}: check confirmed supply against existing commitments.')
        if item and item["eta"] and db.execute("SELECT unixepoch(?)<unixepoch('now')", (item["eta"],)).fetchone()[0]:
            alert("Information needs confirmation", "Expected receipt ETA has passed", row["order_no"],
                  f'{row["name"]}: confirm the supplier ETA or record the physical receipt.')
    return result


def attach_production(app, connection, current_user, once):
    def enabled(db):
        if not production_available(db):
            fail(503, "production_migration_required", "Apply the Stage 08 migration to the synthetic database.")

    @app.get("/api/v1/production")
    def production(actor=Depends(current_user), db=Depends(connection)):
        enabled(db)
        result = []
        for a in db.execute("""
            SELECT w.id,w.assigned_qty AS assigned,o.order_no AS orderId,m.name AS member,w.handover_due_at AS handoverDue,
                   t.name AS task,p.name AS product
            FROM work_allocations w JOIN orders o ON o.id=w.order_id JOIN members m ON m.id=w.member_id
            JOIN product_tasks t ON t.id=w.task_id JOIN product_versions v ON v.id=t.product_version_id
            JOIN products p ON p.id=v.product_id
            WHERE w.shg_id=? AND w.status<>'cancelled' AND o.status IN ('confirmed','in_production','ready')
            ORDER BY w.id
        """, (actor["shg_id"],)):
            batches = [row[0] for row in db.execute("SELECT DISTINCT batch_ref FROM v_live_batch_updates WHERE allocation_id=? ORDER BY batch_ref", (a["id"],))]
            history = [dict(row) for row in db.execute("""
                SELECT p.id,p.batch_ref AS batch,p.stage,p.quantity,p.accepted,p.rejected,p.rework,p.reason,p.at,
                       u.full_name AS recordedBy,p.reverses_id AS reversesId
                FROM production_batch_updates p JOIN users u ON u.id=p.actor_id
                WHERE p.allocation_id=? ORDER BY p.id DESC
            """, (a["id"],))]
            legacy = db.execute("""
                SELECT COALESCE(SUM(CASE WHEN rework_of_id IS NULL THEN reported_qty ELSE 0 END),0),
                       COALESCE(SUM(accepted_qty),0) FROM production_events WHERE allocation_id=? AND voided_at IS NULL
            """, (a["id"],)).fetchone()
            totals = snapshot(db, a["id"])
            remaining = max(0, a["assigned"]-totals["reported"]-legacy[0])
            result.append({**dict(a), "legacyReported": legacy[0], "legacyAccepted": legacy[1], "remaining": remaining,
                           **totals, "batches": batches, "history": history})
        return result

    @app.post("/api/v1/production/{allocation}", status_code=201)
    def update(allocation: int, body: Update, key: Key, actor=Depends(current_user), db=Depends(connection)):
        enabled(db)
        return once(db, actor, "production_update", key, [allocation, body.model_dump()], lambda: record(db, actor, allocation, body))

    @app.get("/api/v1/risks")
    def risk_read(actor=Depends(current_user), db=Depends(connection)):
        enabled(db)
        return risks(db, actor["shg_id"])

    @app.get("/api/v1/materials/expected")
    def expected(actor=Depends(current_user), db=Depends(connection)):
        enabled(db)
        return [dict(row) for row in db.execute("""
            SELECT l.id,m.name,m.stock_unit AS unit,l.qty_expected AS quantity,l.available_at AS eta
            FROM material_lots l JOIN materials m ON m.id=l.material_id
            WHERE m.shg_id=? AND m.archived_at IS NULL AND l.status='expected' ORDER BY l.available_at
        """, (actor["shg_id"],))]

    @app.post("/api/v1/materials/expected/{lot}/receive", status_code=201)
    def receipt(lot: int, key: Key, actor=Depends(current_user), db=Depends(connection)):
        enabled(db)
        def write():
            result = db.execute("""
                UPDATE material_lots SET qty_received=qty_expected,status='verified',
                    received_at=strftime('%Y-%m-%dT%H:%M:%fZ','now'),verified_at=strftime('%Y-%m-%dT%H:%M:%fZ','now'),
                    available_at=strftime('%Y-%m-%dT%H:%M:%fZ','now'),verified_by=?
                WHERE id=? AND qty_expected>0 AND status='expected'
                  AND material_id IN (SELECT id FROM materials WHERE shg_id=? AND archived_at IS NULL)
            """, (actor["id"], lot, actor["shg_id"]))
            if not result.rowcount:
                fail(409, "receipt_unavailable", "This expected receipt cannot be recorded.")
            db.execute("""
                INSERT INTO audit_events(shg_id,actor_id,action,entity_type,entity_id)
                VALUES(?,?,'material.received','material_lot',?)
            """, (actor["shg_id"], actor["id"], lot))
            return {"id": lot}
        return once(db, actor, "physical_receipt", key, lot, write)
