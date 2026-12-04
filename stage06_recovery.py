"""Tenant-scoped recovery investigation and the Stage 06 deadline proposal."""
from datetime import datetime
import json

from stage05_orders import ACTIVE, fail, material_inventory, order_row
from sqlite_database import recovery_fingerprint


def get_order_state(db, shg, identifier):
    order = order_row(db, shg, identifier)
    accepted = db.execute("SELECT accepted_qty FROM v_order_accepted WHERE order_id=?", (order["id"],)).fetchone()
    return {"orderId": identifier, "revision": order["current_version"], "dueAt": order["due_at"],
            "quantity": order["quantity"], "accepted": accepted[0] if accepted else 0}


def get_affected_orders(db, shg, identifier, disruption_id=None):
    order = order_row(db, shg, identifier)
    candidates = {identifier}
    if disruption_id is not None:
        event = db.execute("SELECT * FROM disruption_events WHERE id=? AND order_id=?",
                           (disruption_id, order["id"])).fetchone()
        if not event:
            fail(404, "disruption_not_found", "Disruption not found for this order.")
        for row in db.execute(f"""
            SELECT DISTINCT o.order_no FROM orders o WHERE o.shg_id=? AND o.status IN {ACTIVE}
            AND (EXISTS(SELECT 1 FROM bom_items b WHERE b.product_version_id=o.product_version_id AND b.material_id=?)
              OR EXISTS(SELECT 1 FROM work_allocations w WHERE w.order_id=o.id AND w.member_id=? AND w.status<>'cancelled')
              OR EXISTS(SELECT 1 FROM material_reservations r
                        WHERE r.order_id=o.id AND r.material_id=? AND r.status='active'))
        """, (shg, event["affected_material_id"], event["affected_member_id"], event["affected_material_id"])):
            candidates.add(row[0])
    return sorted(candidates)


def get_resource_state(db, shg, identifier):
    order = order_row(db, shg, identifier)
    materials = material_inventory(db, shg, "now")
    material_ids = {row[0] for row in db.execute("SELECT material_id FROM bom_items WHERE product_version_id=?",
                                                (order["product_version_id"],))}
    slots = db.execute("""
        SELECT a.id,a.start_at,a.end_at,MAX(a.hours-COALESCE((SELECT SUM(w.assigned_hours)
          FROM work_allocations w WHERE w.availability_id=a.id AND w.status<>'cancelled'),0),0) AS free_hours
        FROM member_availability a JOIN members m ON m.id=a.member_id
        WHERE m.shg_id=? AND m.archived_at IS NULL AND a.status='confirmed'
          AND unixepoch(a.start_at)>=unixepoch('now') AND unixepoch(a.end_at)<=unixepoch(?)
        ORDER BY a.start_at,a.id
    """, (shg, order["due_at"])).fetchall()
    return {
        "materials": [{"materialId": key, "unit": row["unit"], "verifiedFree": float(max(0,row["physical"]-row["reserved"])),
                       "incoming": row["incoming"], "eta": row["eta"]}
                      for key,row in materials.items() if key in material_ids],
        "confirmedUnassignedHours": sum(row["free_hours"] for row in slots),
        "confirmedWindows": len(slots),
    }


def simulate_recovery(db, shg, identifier, disruption_id=None, proposed_due=None):
    state = get_order_state(db, shg, identifier)
    resources = get_resource_state(db, shg, identifier)
    affected = get_affected_orders(db, shg, identifier, disruption_id)
    limits = []
    if not resources["confirmedUnassignedHours"]:
        limits.append("No unassigned confirmed hours before the current deadline")
    if any(not item["verifiedFree"] for item in resources["materials"]):
        limits.append("At least one required material has no unreserved verified stock")
    if disruption_id is not None:
        event = db.execute("SELECT affected_member_id,affected_material_id FROM disruption_events WHERE id=?",
                           (disruption_id,)).fetchone()
        if not any(event):
            limits.append("Affected member or material has not been linked; shared impacts may be incomplete")
    return {
        "order": state, "resources": resources, "affectedOrders": affected, "limitingResources": limits,
        "remainingQuantity": max(0, state["quantity"] - state["accepted"]),
        "onTimeQuantity": None, "expectedCompletion": None, "additionalCost": None, "estimatedMemberEarnings": None,
        "proposedDueAt": proposed_due,
        "options": [
            {"action": "extend_deadline", "status": "conditional", "requiredAgreements": ["customer"],
             "explanation": "Changes the deadline only. Check materials and agreed work separately before promising completion."},
            {"action": "reassign_or_reschedule", "status": "unknown", "requiredAgreements": ["member"],
             "explanation": "Requires a task-specific schedule, eligibility and member agreement. No allocation changes are applied."},
            {"action": "adjust_quantity", "status": "unknown", "requiredAgreements": ["customer"],
             "explanation": "Accepted and remaining quantities are shown; a revised deliverable quantity is not verified."},
        ],
    }


def create_plan(db, actor, identifier, disruption_id, proposed_due):
    shg = actor["shg_id"]
    order = order_row(db, shg, identifier)
    due = proposed_due.isoformat()
    if (proposed_due.utcoffset() is None or order["status"] not in ("confirmed", "in_production")
            or order["settled_at"] is not None or not db.execute(
                "SELECT unixepoch(?)>MAX(unixepoch(?),unixepoch('now'))", (due, order["due_at"])
            ).fetchone()[0]):
        fail(422, "invalid_recovery_deadline", "Choose a future deadline later than the order deadline, with a timezone.")
    result = simulate_recovery(db, shg, identifier, disruption_id, due)
    plan = db.execute("""
        INSERT INTO recovery_plans(order_id,disruption_id,label,source_order_version,input_fingerprint,created_by)
        VALUES(?,?,'Coordinator deadline proposal',?,?,?)
    """, (order["id"], disruption_id, order["current_version"], recovery_fingerprint(db, shg), actor["id"])).lastrowid
    candidate = db.execute("""
        INSERT INTO recovery_candidates(plan_id,label,scenario_inputs,required_confirmations,feasibility)
        VALUES(?,'Extend deadline',?,'["customer"]','conditional')
    """, (plan, json.dumps({"schema_version": 1, "action": "extend_deadline", "due_at": due,
                            "origin": "stage06", "customer_agreement_required": True}))).lastrowid
    return {**result, "planId": plan, "candidateId": candidate}


def validate_recovery_plan(db, shg, plan, candidate):
    row = db.execute("""
        SELECT p.status,p.input_fingerprint,p.source_order_version,o.current_version,o.status AS order_status,
               o.settled_at,c.scenario_inputs
        FROM recovery_plans p JOIN orders o ON o.id=p.order_id JOIN recovery_candidates c ON c.plan_id=p.id
        WHERE p.id=? AND c.id=? AND o.shg_id=?
    """, (plan, candidate, shg)).fetchone()
    if not row or json.loads(row["scenario_inputs"]).get("origin") != "stage06":
        fail(404, "recovery_not_found", "Recovery candidate not found.")
    current = (row["status"] == "open" and row["source_order_version"] == row["current_version"]
               and row["order_status"] in ("confirmed", "in_production") and row["settled_at"] is None
               and row["input_fingerprint"] == recovery_fingerprint(db, shg))
    return {"current": current, "revision": row["current_version"], "requiredAgreements": ["customer"]}
