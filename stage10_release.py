"""Scoped inventory custody, stock receipt and single-line fulfilment operations."""
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import Depends, Header
from pydantic import BaseModel, Field, StringConstraints

from stage05_orders import dec, fail, material_inventory, order_row

Key = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=128)]
Quantity = Annotated[Decimal, Field(gt=0, le=1000000, max_digits=10, decimal_places=3)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class Receipt(BaseModel):
    quantity: Quantity


class Unexpected(Receipt):
    materialId: int = Field(strict=True, gt=0)
    supplier: Note
    unitCost: Decimal = Field(ge=0, le=1000000, max_digits=10, decimal_places=3)


class Custody(Receipt):
    action: Literal["issue", "return", "consume"]
    reservationId: int = Field(strict=True, gt=0)
    lotId: int = Field(strict=True, gt=0)


class Correction(BaseModel):
    delta: Decimal = Field(ge=-1000000, le=1000000, max_digits=10, decimal_places=3)
    reason: Note


class Dispatch(BaseModel):
    revision: int = Field(strict=True, ge=1)
    quantity: int = Field(strict=True, gt=0, le=100000)
    dispatchedOn: date
    reference: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class Close(BaseModel):
    revision: int = Field(strict=True, ge=1)
    confirmed: bool = Field(strict=True)
    evidence: Note


def enabled(db):
    return db.execute("PRAGMA user_version").fetchone()[0] >= 5


def audit(db, actor, action, kind, identifier, reason=None, order=None):
    db.execute("""INSERT INTO audit_events(shg_id,order_id,actor_id,action,entity_type,entity_id,reason)
                  VALUES(?,?,?,?,?,?,?)""", (actor["shg_id"], order, actor["id"], action, kind, identifier, reason))


def held(db, column, identifier, allocation=None, lot=None):
    # Column is supplied only by the service, never by a request.
    rows = db.execute(f"""
        SELECT action,quantity FROM allocation_material_events WHERE {column}=?
        AND (? IS NULL OR allocation_id=?) AND (? IS NULL OR lot_id=?)
    """, (identifier, allocation, allocation, lot, lot))
    return sum((dec(row["quantity"]) if row["action"] == "issue" else -dec(row["quantity"]) for row in rows), Decimal(0))


def verified_lot(db, shg, lot):
    result = db.execute("""
        SELECT l.material_id,b.balance FROM material_lots l JOIN materials m ON m.id=l.material_id
        JOIN v_lot_balance b ON b.id=l.id
        WHERE l.id=? AND m.shg_id=? AND m.archived_at IS NULL AND l.status='verified'
          AND unixepoch(l.available_at)<=unixepoch('now')
    """, (lot, shg)).fetchone()
    if not result:
        fail(404, "verified_lot_not_found", "Available verified lot not found.")
    return result


def receive_verified(db, actor, material, supplier, quantity, cost, note=None):
    return db.execute("""
        INSERT INTO material_lots(material_id,supplier_name,qty_expected,qty_received,unit_cost,status,
            available_at,received_at,verified_at,verified_by,notes)
        VALUES(?,?,?,?,?,'verified',strftime('%Y-%m-%dT%H:%M:%fZ','now'),
           strftime('%Y-%m-%dT%H:%M:%fZ','now'),strftime('%Y-%m-%dT%H:%M:%fZ','now'),?,?)
    """, (material, supplier, str(quantity), str(quantity), str(cost), actor["id"], note)).lastrowid


def dispatched_qty(db, order):
    return db.execute("SELECT COALESCE(SUM(quantity),0) FROM order_dispatches WHERE order_id=?", (order,)).fetchone()[0]


def accepted_qty(db, order):
    row = db.execute("SELECT accepted_qty FROM v_order_accepted WHERE order_id=?", (order,)).fetchone()
    return row[0] if row else 0


def single_line(db, order):
    if db.execute("SELECT COUNT(*) FROM order_items WHERE order_id=?", (order["id"],)).fetchone()[0] != 1:
        fail(409, "single_line_required", "Fulfilment is available for single-item orders only.")


def attach_release(app, connection, current_user, once):
    def require(db):
        if not enabled(db):
            fail(503, "release_migration_required", "Open a Stage 10 synthetic database copy.")

    @app.get("/api/v1/readiness")
    def readiness(db=Depends(connection)):
        if not enabled(db) or not db.execute("PRAGMA foreign_keys").fetchone()[0] or not db.execute(
            "SELECT 1 FROM shgs WHERE registration_no='SYNTHETIC-V2-DEMO'"
        ).fetchone():
            fail(503, "release_not_ready", "Stage 10 synthetic SQLite database is required.")
        return {"ready": True, "schemaVersion": 5, "synthetic": True}

    @app.get("/api/v1/inventory")
    def inventory(actor=Depends(current_user), db=Depends(connection)):
        require(db)
        shg = actor["shg_id"]
        lots = [dict(row) for row in db.execute("""
            SELECT l.id,l.material_id AS materialId,m.name,m.stock_unit AS unit,b.balance
            FROM material_lots l JOIN materials m ON m.id=l.material_id JOIN v_lot_balance b ON b.id=l.id
            WHERE m.shg_id=? AND m.archived_at IS NULL AND l.status='verified'
              AND unixepoch(l.available_at)<=unixepoch('now') ORDER BY l.id
        """, (shg,))]
        for lot in lots:
            lot["held"] = held(db, "lot_id", lot["id"])
        reservations = [dict(row) for row in db.execute("""
            SELECT r.id,o.order_no AS orderId,r.material_id AS materialId,b.remaining
            FROM material_reservations r JOIN orders o ON o.id=r.order_id JOIN v_reservation_balance b ON b.id=r.id
            WHERE r.shg_id=? AND r.status='active' AND r.is_conditional=0 ORDER BY r.id
        """, (shg,))]
        return {"lots": lots, "reservations": reservations}

    @app.post("/api/v1/inventory/expected/{lot}/receive", status_code=201)
    def receive(lot: int, body: Receipt, key: Key, actor=Depends(current_user), db=Depends(connection)):
        require(db)
        def write():
            row = db.execute("""
                SELECT l.* FROM material_lots l JOIN materials m ON m.id=l.material_id
                WHERE l.id=? AND l.status='expected' AND m.shg_id=? AND m.archived_at IS NULL
            """, (lot, actor["shg_id"])).fetchone()
            if not row or body.quantity > dec(row["qty_expected"]):
                fail(409, "receipt_quantity_conflict", "Receipt exceeds the remaining quantity on an expected lot.")
            remaining = dec(row["qty_expected"])-body.quantity
            db.execute("UPDATE material_lots SET qty_expected=?,status=? WHERE id=?",
                       (str(remaining), "expected" if remaining else "cancelled", lot))
            new = receive_verified(db, actor, row["material_id"], row["supplier_name"], body.quantity,
                                   dec(row["unit_cost"]), f"Physical receipt from expected lot #{lot}")
            audit(db, actor, "inventory.received", "material_lot", new, f"Source lot #{lot}; {body.quantity} received")
            return {"id": new, "remaining": str(remaining)}
        return once(db, actor, "release_expected_receipt", key, [lot, body.model_dump(mode="json")], write)

    @app.post("/api/v1/inventory/unexpected", status_code=201)
    def unexpected(body: Unexpected, key: Key, actor=Depends(current_user), db=Depends(connection)):
        require(db)
        def write():
            if not db.execute("SELECT 1 FROM materials WHERE id=? AND shg_id=? AND archived_at IS NULL",
                              (body.materialId, actor["shg_id"])).fetchone():
                fail(404, "material_not_found", "Material not found.")
            new = receive_verified(db, actor, body.materialId, body.supplier, body.quantity, body.unitCost, "Unexpected verified receipt")
            audit(db, actor, "inventory.unexpected_receipt", "material_lot", new)
            return {"id": new}
        return once(db, actor, "release_unexpected_receipt", key, body.model_dump(mode="json"), write)

    @app.post("/api/v1/inventory/allocations/{allocation}", status_code=201)
    def custody(allocation: int, body: Custody, key: Key, actor=Depends(current_user), db=Depends(connection)):
        require(db)
        def write():
            shg = actor["shg_id"]
            lot = verified_lot(db, shg, body.lotId)
            row = db.execute("""
                SELECT w.order_id,w.status,o.status AS order_status,r.status AS reservation_status,r.lot_id,b.remaining
                FROM work_allocations w JOIN orders o ON o.id=w.order_id JOIN material_reservations r ON r.order_id=w.order_id
                JOIN v_reservation_balance b ON b.id=r.id
                WHERE w.id=? AND w.shg_id=? AND r.shg_id=? AND r.id=? AND r.material_id=? AND r.is_conditional=0
            """, (allocation, shg, shg, body.reservationId, lot["material_id"])).fetchone()
            if not row or row["lot_id"] not in (None, body.lotId):
                fail(404, "allocation_reservation_not_found", "Allocation, reservation and lot must belong to this order and material.")
            q = body.quantity
            movement = None
            if body.action == "issue":
                # General reservations must leave room for any other commitments tied to this lot.
                locked_elsewhere = sum((
                    max(Decimal(0), dec(other["remaining"]) -
                        held(db, "reservation_id", other["id"], lot=body.lotId))
                    for other in db.execute("""
                        SELECT r.id,b.remaining FROM material_reservations r
                        JOIN v_reservation_balance b ON b.id=r.id
                        WHERE r.lot_id=? AND r.id<>? AND r.shg_id=? AND r.status='active'
                    """, (body.lotId, body.reservationId, shg))
                ), Decimal(0))
                if (row["status"] not in ("planned", "active") or row["order_status"] not in ("confirmed", "in_production", "ready")
                        or row["reservation_status"] != "active"
                        or held(db, "reservation_id", body.reservationId)+q > dec(row["remaining"])
                        or held(db, "lot_id", body.lotId)+q+locked_elsewhere > dec(lot["balance"])):
                    fail(409, "issue_exceeds_available", "Issue exceeds the active reservation or on-site stock.")
            else:
                if q > held(db, "reservation_id", body.reservationId, allocation, body.lotId):
                    fail(409, "custody_exceeded", "Quantity exceeds stock held by this allocation from the selected lot.")
                if body.action == "consume":
                    if q > dec(lot["balance"]) or q > dec(row["remaining"]) or row["reservation_status"] != "active":
                        fail(409, "consumption_exceeds_stock", "Consumption exceeds the lot balance or active reservation.")
                    movement = db.execute("""
                        INSERT INTO inventory_movements(lot_id,reservation_id,type,qty_delta,reason,created_by)
                        VALUES(?,?,'consume',?,'Allocation custody consumption',?)
                    """, (body.lotId, body.reservationId, str(-q), actor["id"])).lastrowid
            event = db.execute("""
                INSERT INTO allocation_material_events(shg_id,allocation_id,reservation_id,lot_id,action,quantity,inventory_movement_id,actor_id)
                VALUES(?,?,?,?,?,?,?,?)
            """, (shg, allocation, body.reservationId, body.lotId, body.action, str(q), movement, actor["id"])).lastrowid
            audit(db, actor, "inventory." + body.action, "allocation_material_event", event, order=row["order_id"])
            return {"id": event}
        return once(db, actor, "release_custody", key, [allocation, body.model_dump(mode="json")], write)

    @app.post("/api/v1/inventory/lots/{lot}/correct", status_code=201)
    def correct(lot: int, body: Correction, key: Key, actor=Depends(current_user), db=Depends(connection)):
        require(db)
        def write():
            shg = actor["shg_id"]
            row = verified_lot(db, shg, lot)
            delta = body.delta
            if not delta:
                fail(422, "correction_quantity_required", "Enter a nonzero correction.")
            stock = material_inventory(db, shg, "now")[row["material_id"]]
            if delta < 0 and (dec(row["balance"])+delta < held(db, "lot_id", lot)
                              or stock["physical"]+delta < stock["reserved"]
                              or db.execute("""SELECT 1 FROM material_reservations r JOIN v_reservation_balance b ON b.id=r.id
                                  WHERE r.lot_id=? AND r.status='active' AND b.remaining>0""", (lot,)).fetchone()):
                fail(409, "correction_breaks_commitments", "Correction would reduce committed or issued material.")
            movement = db.execute("""
                INSERT INTO inventory_movements(lot_id,type,qty_delta,reason,created_by)
                VALUES(?,'adjust',?,?,?)
            """, (lot, str(delta), body.reason, actor["id"])).lastrowid
            audit(db, actor, "inventory.corrected", "inventory_movement", movement, body.reason)
            return {"id": movement}
        return once(db, actor, "release_correction", key, [lot, body.model_dump(mode="json")], write)

    @app.get("/api/v1/orders/{identifier}/fulfilment")
    def fulfilment(identifier: str, actor=Depends(current_user), db=Depends(connection)):
        if not enabled(db):
            return {"available": False}
        order = order_row(db, actor["shg_id"], identifier)
        if db.execute("SELECT COUNT(*) FROM order_items WHERE order_id=?", (order["id"],)).fetchone()[0] != 1:
            return {"available": False}
        return {"available": True, "accepted": accepted_qty(db, order["id"]), "dispatched": dispatched_qty(db, order["id"]),
                "ordered": order["quantity"], "status": order["status"], "revision": order["current_version"],
                "dispatches": [dict(row) for row in db.execute("""
                    SELECT id,quantity,reference,dispatched_on AS dispatchedOn FROM order_dispatches
                    WHERE order_id=? AND shg_id=? ORDER BY id
                """, (order["id"], actor["shg_id"]))]}

    @app.post("/api/v1/orders/{identifier}/dispatch", status_code=201)
    def dispatch(identifier: str, body: Dispatch, key: Key, actor=Depends(current_user), db=Depends(connection)):
        require(db)
        def write():
            order = order_row(db, actor["shg_id"], identifier)
            single_line(db, order)
            if order["status"] not in ("confirmed","in_production","ready") or order["current_version"] != body.revision:
                fail(409, "stale_dispatch", "Reload the active order before recording dispatch.")
            available = min(order["quantity"], accepted_qty(db, order["id"])) - dispatched_qty(db, order["id"])
            if body.quantity > available or body.dispatchedOn.isoformat() > db.execute("SELECT date('now')").fetchone()[0]:
                fail(409, "dispatch_not_verified", "Dispatch cannot exceed accepted undispatched units or have a future date.")
            identifier_new = db.execute("""
                INSERT INTO order_dispatches(order_id,shg_id,quantity,dispatched_on,reference,actor_id)
                VALUES(?,?,?,?,?,?)
            """, (order["id"], actor["shg_id"], body.quantity, body.dispatchedOn.isoformat(), body.reference, actor["id"])).lastrowid
            db.execute("UPDATE orders SET current_version=current_version+1 WHERE id=?", (order["id"],))
            audit(db, actor, "order.dispatched", "dispatch", identifier_new, body.reference, order["id"])
            return {"id": identifier_new, "revision": body.revision+1}
        return once(db, actor, "order_dispatch", key, [identifier, body.model_dump(mode="json")], write)

    @app.post("/api/v1/orders/{identifier}/complete")
    def close(identifier: str, body: Close, key: Key, actor=Depends(current_user), db=Depends(connection)):
        require(db)
        def write():
            order = order_row(db, actor["shg_id"], identifier)
            single_line(db, order)
            if (not body.confirmed or order["current_version"] != body.revision or order["status"] not in ("confirmed","in_production","ready")
                    or dispatched_qty(db, order["id"]) != order["quantity"] or accepted_qty(db, order["id"]) < order["quantity"]):
                fail(409, "fulfilment_incomplete", "Confirm customer delivery after all ordered units are accepted and dispatched.")
            reservations = db.execute("""
                SELECT r.id,b.remaining FROM material_reservations r JOIN v_reservation_balance b ON b.id=r.id
                WHERE r.order_id=? AND r.status='active'
            """, (order["id"],)).fetchall()
            if any(held(db, "reservation_id", row["id"]) > 0 for row in reservations):
                fail(409, "materials_in_custody", "Record consumption or return for issued materials before completing the order.")
            for row in reservations:
                db.execute("UPDATE material_reservations SET status='released',qty_released=qty_released+? WHERE id=?",
                           (max(0,row["remaining"]),row["id"]))
            db.execute("UPDATE orders SET status='closed',current_version=current_version+1 WHERE id=?", (order["id"],))
            audit(db, actor, "order.delivery_confirmed", "order", order["id"], body.evidence, order["id"])
            return {"id": identifier, "status": "closed", "revision": body.revision+1}
        return once(db, actor, "order_complete", key, [identifier, body.model_dump()], write)
