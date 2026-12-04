"""SQLite reads and conservative single-line quote calculations."""
import json
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

from fastapi import HTTPException

ACTIVE = "('confirmed','in_production','ready')"


def fail(status, code, message):
    raise HTTPException(status, detail={"code": code, "message": message})


def dec(value):
    return Decimal(str(value))


def cents(value, rounding=ROUND_HALF_UP):
    return int((value * 100).quantize(Decimal(1), rounding=rounding))


def order_row(db, shg, identifier):
    row = db.execute("SELECT * FROM orders WHERE shg_id=? AND order_no=?", (shg, identifier)).fetchone()
    if row is None:
        fail(404, "order_not_found", "Order not found.")
    return row


def item_rows(db, order_id):
    return db.execute("""
        SELECT i.*,pv.finished_unit,pv.variant_id,v.name AS variant_name,pv.version_no,
               pv.target_margin,pv.pricing_method,pv.batch_size,pv.packaging_per_unit,
               pv.overhead_per_unit,pv.overhead_per_order
        FROM order_items i JOIN product_versions pv ON pv.id=i.product_version_id
        LEFT JOIN v_product_version_variant link ON link.product_version_id=pv.id
        LEFT JOIN product_variants v ON v.id=link.variant_id
        WHERE i.order_id=? ORDER BY i.is_legacy DESC,i.id
    """, (order_id,)).fetchall()


def order_json(db, row):
    accepted = db.execute("SELECT accepted_qty FROM v_order_accepted WHERE order_id=?", (row["id"],)).fetchone()
    items = [{
        "variantId": str(item["variant_id"] or db.execute(
            "SELECT variant_id FROM v_product_version_variant WHERE product_version_id=?", (item["product_version_id"],)
        ).fetchone()[0]),
        "versionId": str(item["product_version_id"]), "quantity": item["quantity"],
        "unit": item["finished_unit"], "offeredPrice": f'{dec(item["offered_unit_price"]):.2f}',
    } for item in item_rows(db, row["id"])]
    return {
        "id": row["order_no"], "customer": row["customer_name"], "deadline": row["due_at"][:10],
        "revision": row["current_version"], "status": row["status"], "accepted": accepted[0] if accepted else 0,
        "items": items, "priceOverride": row["price_override_reason"],
    }


def bom(db, version):
    return db.execute("SELECT * FROM bom_items WHERE product_version_id=? ORDER BY id", (version,)).fetchall()


def material_inventory(db, shg, cutoff):
    """Subtract firm reservations and conservatively cover legacy confirmed orders without them."""
    inventory = {}
    for row in db.execute("SELECT * FROM materials WHERE shg_id=? AND archived_at IS NULL ORDER BY id", (shg,)):
        physical = db.execute("""
            SELECT COALESCE(SUM(balance),0) FROM v_lot_balance
            WHERE material_id=? AND status='verified' AND unixepoch(available_at)<=unixepoch(?)
        """, (row["id"], cutoff)).fetchone()[0]
        incoming, eta = db.execute("""
            SELECT COALESCE(SUM(qty_expected),0),MIN(available_at) FROM material_lots
            WHERE material_id=? AND status='expected'
        """, (row["id"],)).fetchone()
        reserved = db.execute("""
            SELECT COALESCE(SUM(MAX(b.remaining,0)),0)
            FROM v_reservation_balance b JOIN material_reservations r ON r.id=b.id
            WHERE r.shg_id=? AND b.material_id=? AND b.status='active'
        """, (shg, row["id"])).fetchone()[0]
        inventory[row["id"]] = {
            "id": str(row["id"]), "name": row["name"], "unit": row["stock_unit"],
            "physical": dec(physical), "reserved": dec(reserved), "incoming": incoming, "eta": eta,
        }
    for order in db.execute(f"""
        SELECT o.id,o.product_version_id,o.quantity,COALESCE(p.accepted_qty,0) AS accepted
        FROM orders o LEFT JOIN v_order_accepted p ON p.order_id=o.id
        WHERE o.shg_id=? AND o.status IN {ACTIVE}
        AND NOT EXISTS (SELECT 1 FROM material_reservations r WHERE r.order_id=o.id)
    """, (shg,)):
        remaining = max(Decimal(0), dec(order["quantity"]) - dec(order["accepted"]))
        for line in bom(db, order["product_version_id"]):
            if line["material_id"] not in inventory:
                continue
            if line["basis"] != "unit":
                # No safe estimate for legacy batch commitments in the mentor scope.
                stock = inventory[line["material_id"]]
                stock["reserved"] += max(Decimal(0), stock["physical"] - stock["reserved"])
            else:
                inventory[line["material_id"]]["reserved"] += (
                    remaining * dec(line["qty_per_basis"]) * (1 + dec(line["waste_factor"]))
                )
    return inventory


def confirmed_hours(db, shg, deadline):
    hours = db.execute("""
        SELECT COALESCE(SUM(MAX(a.hours-COALESCE((
            SELECT SUM(w.assigned_hours) FROM work_allocations w
            WHERE w.availability_id=a.id AND w.status<>'cancelled'
        ),0),0)),0)
        FROM member_availability a JOIN members m ON m.id=a.member_id
        WHERE m.shg_id=? AND m.archived_at IS NULL AND a.status='confirmed'
          AND unixepoch(a.end_at)<=unixepoch(?) AND unixepoch(a.start_at)>=unixepoch('now')
    """, (shg, deadline)).fetchone()[0]
    return dec(hours)


def quote(db, order):
    items = item_rows(db, order["id"])
    shg = order["shg_id"]
    # Only current verified stock can be reserved. Expected receipts are excluded.
    inventory = material_inventory(db, shg, "now")
    free = {key: max(Decimal(0), row["physical"] - row["reserved"]) for key, row in inventory.items()}
    hours = confirmed_hours(db, shg, order["due_at"])
    limits = set()
    result = []
    demand = {}
    for item in items:
        quantity = int(item["quantity"])
        version = item["product_version_id"]
        lines = bom(db, version)
        tasks = db.execute("""
            SELECT * FROM product_tasks WHERE product_version_id=? AND kind='active'
        """, (version,)).fetchall()
        if not lines or not tasks or any(
            b["basis"] != "unit" or b["material_id"] not in free for b in lines
        ) or any(
            t["duration_basis"] != "per_unit" or t["hours_per_unit"] is None or t["setup_hours"] != 0
            or t["default_pay_method"] not in ("unit", "hour") or t["default_pay_rate"] is None
            for t in tasks
        ):
            fail(422, "profile_not_priced", "This profile needs a priced per-unit BOM and agreed unit or hourly pay rules.")
        per_material = {
            b["material_id"]: dec(b["qty_per_basis"]) * (1 + dec(b["waste_factor"])) for b in lines
        }
        material = sum(per_material[b["material_id"]] * dec(b["unit_cost"]) for b in lines)
        effort = sum(dec(t["hours_per_unit"]) for t in tasks)
        labour = sum(dec(t["default_pay_rate"]) * (dec(t["hours_per_unit"]) if t["default_pay_method"] == "hour" else 1)
                     for t in tasks)
        overhead = dec(item["packaging_per_unit"]) + dec(item["overhead_per_unit"]) + dec(item["overhead_per_order"]) / quantity
        total = material + labour + overhead
        target = dec(item["target_margin"])
        floor = total / (1 - target) if item["pricing_method"] == "margin" else total * (1 + target)
        offered = dec(item["offered_unit_price"])
        capacity = quantity
        for material_id, per_unit in per_material.items():
            possible = int(free[material_id] / per_unit)
            if possible < quantity:
                limits.add(inventory[material_id]["name"])
            capacity = min(capacity, possible)
        if effort:
            possible = int(hours / effort)
            if possible < quantity:
                limits.add("Confirmed work hours")
            capacity = min(capacity, possible)
        hours -= capacity * effort
        for material_id, per_unit in per_material.items():
            free[material_id] -= capacity * per_unit
            demand[material_id] = demand.get(material_id, Decimal(0)) + quantity * per_unit
        result.append({
            "label": f'{item["variant_name"]} · Version {item["version_no"]}', "unit": item["finished_unit"],
            "materialCents": cents(material), "labourCents": cents(labour), "overheadCents": cents(overhead),
            "costCents": cents(total), "floorCents": cents(floor, ROUND_CEILING), "offeredCents": cents(offered),
            "marginPercent": float((offered - total) * 100 / offered) if offered else None,
            "feasibleQuantity": capacity, "belowFloor": cents(offered) < cents(floor, ROUND_CEILING),
        })
    return {
        "revision": order["current_version"], "items": result,
        "feasible": bool(result) and all(line["feasibleQuantity"] == item["quantity"] for line, item in zip(result, items)),
        "limitingResources": sorted(limits),
        "assumptions": [
            "Costs come from the published manufacturing version. Multi-line overhead is evaluated per profile.",
            "Only currently available verified stock is counted. Pending receipts are excluded.",
            "Labour is an aggregate check of confirmed windows ending by the deadline. Confirmation reserves materials only. Assign specific work slots separately.",
        ],
    }, demand


def audit(db, shg, order, actor, action, details=None):
    db.execute("""
        INSERT INTO audit_events(shg_id,order_id,actor_id,action,entity_type,entity_id,new_values)
        VALUES(?,?,?,?,'order',?,?)
    """, (shg, order, actor, action, order, json.dumps(details) if details else None))
