"""Database plumbing and a narrowly scoped coordinator recovery operation."""
import hashlib
import json
from contextlib import contextmanager
from pathlib import Path

DATABASE_PATH = Path(__file__).with_name("yuktiflow-prototype.db")


def configure_connection(connection):
    cursor = connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
    finally:
        cursor.close()


def create_database_engine(path=DATABASE_PATH, **options):
    from sqlalchemy import URL, create_engine, event

    engine = create_engine(URL.create("sqlite+pysqlite", database=str(path)), **options)
    event.listen(engine, "connect", lambda connection, _: configure_connection(connection))
    return engine


def reflected_models(engine):
    """Map existing tables without independently declaring the migration schema."""
    from sqlalchemy.ext.automap import automap_base

    base = automap_base()
    base.prepare(autoload_with=engine)
    return base.classes


def database_session(engine):
    """Return a generator dependency suitable for FastAPI Depends."""
    from sqlalchemy.orm import Session

    def get_session():
        with Session(engine) as session:
            yield session

    return get_session


@contextmanager
def immediate_write(connection):
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield
        connection.commit()
    except BaseException:
        connection.rollback()
        raise


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def recovery_fingerprint(connection, shg_id):
    """Conservatively invalidate a draft when any tenant operational resource changes."""
    queries = (
        "SELECT * FROM orders WHERE shg_id=? ORDER BY id",
        "SELECT * FROM order_items WHERE shg_id=? ORDER BY id",
        "SELECT * FROM work_allocations WHERE shg_id=? ORDER BY id",
        "SELECT a.* FROM member_availability a JOIN members m ON m.id=a.member_id WHERE m.shg_id=? ORDER BY a.id",
        "SELECT l.* FROM material_lots l JOIN materials m ON m.id=l.material_id WHERE m.shg_id=? ORDER BY l.id",
        "SELECT x.* FROM inventory_movements x JOIN material_lots l ON l.id=x.lot_id JOIN materials m ON m.id=l.material_id WHERE m.shg_id=? ORDER BY x.id",
        "SELECT * FROM material_reservations WHERE shg_id=? ORDER BY id",
        "SELECT * FROM members WHERE shg_id=? ORDER BY id",
        "SELECT p.* FROM production_events p JOIN work_allocations w ON w.id=p.allocation_id WHERE w.shg_id=? ORDER BY p.id",
        "SELECT d.* FROM disruption_events d JOIN orders o ON o.id=d.order_id WHERE o.shg_id=? ORDER BY d.id",
    )
    state = [[tuple(row) for row in connection.execute(sql, (shg_id,))] for sql in queries]
    if connection.execute("PRAGMA user_version").fetchone()[0] >= 3:
        state.append([tuple(row) for row in connection.execute("""
            SELECT p.* FROM production_batch_updates p JOIN work_allocations w ON w.id=p.allocation_id
            WHERE w.shg_id=? ORDER BY p.id
        """, (shg_id,))])
    if connection.execute("PRAGMA user_version").fetchone()[0] >= 5:
        state.append([tuple(row) for row in connection.execute(
            "SELECT * FROM allocation_material_events WHERE shg_id=? ORDER BY id", (shg_id,)
        )])
    return _digest(state)


def approve_deadline_recovery(connection, *, shg_id, actor_id, plan_id, candidate_id, expected_version, key, confirmed, customer_agreement=None, require_stage06=False):
    """Approve only the prototype's deadline-extension action, under one write lock."""
    if confirmed is not True or not key.strip():
        raise ValueError("confirmation_and_key_required")
    payload_hash = _digest([actor_id, plan_id, candidate_id, expected_version, confirmed, customer_agreement, require_stage06])
    with immediate_write(connection):
        actor = connection.execute(
            "SELECT 1 FROM users WHERE id=? AND shg_id=? AND role='coordinator' AND archived_at IS NULL",
            (actor_id, shg_id),
        ).fetchone()
        if not actor:
            raise PermissionError("coordinator_required")
        replay = connection.execute(
            "SELECT payload_hash,response FROM operation_requests WHERE shg_id=? AND operation='approve_recovery' AND request_key=?",
            (shg_id, key),
        ).fetchone()
        if replay:
            if replay[0] != payload_hash:
                raise ValueError("idempotency_payload_mismatch")
            return json.loads(replay[1])
        plan = connection.execute(
            """SELECT o.id,o.current_version,o.due_at,p.source_order_version,p.input_fingerprint,
                      p.status,c.feasibility,c.scenario_inputs,o.status,o.settled_at
               FROM recovery_plans p JOIN orders o ON o.id=p.order_id
               JOIN recovery_candidates c ON c.plan_id=p.id
               WHERE o.shg_id=? AND p.id=? AND c.id=?""",
            (shg_id, plan_id, candidate_id),
        ).fetchone()
        if not plan:
            raise LookupError("recovery_not_found")
        order_id, version, old_due, source_version, fingerprint, status, feasibility, inputs, order_status, settled_at = plan
        if status != "open" or version != expected_version or version != source_version:
            raise ValueError("stale_recovery")
        if fingerprint != recovery_fingerprint(connection, shg_id):
            raise ValueError("stale_recovery")
        scenario = json.loads(inputs)
        stage06 = scenario.get("origin") == "stage06"
        if require_stage06 and not stage06:
            raise LookupError("recovery_not_found")
        if stage06 and not (isinstance(customer_agreement, str) and customer_agreement.strip()):
            raise ValueError("customer_agreement_required")
        allowed_status = "conditional" if stage06 else "feasible"
        due = scenario.get("due_at")
        if (feasibility != allowed_status or scenario.get("action") != "extend_deadline"
                or order_status not in ("confirmed", "in_production") or settled_at is not None
                or connection.execute("SELECT unixepoch(?) > unixepoch(?)", (due, old_due)).fetchone()[0] != 1
                or (stage06 and connection.execute("SELECT unixepoch(?) > unixepoch('now')", (due,)).fetchone()[0] != 1)):
            raise ValueError("unsupported_recovery_action")
        connection.execute("UPDATE orders SET due_at=?,current_version=current_version+1 WHERE id=?", (due, order_id))
        connection.execute("UPDATE recovery_candidates SET is_approved=1 WHERE id=?", (candidate_id,))
        connection.execute(
            """UPDATE recovery_plans SET status='approved',approved_by=?,approved_at=strftime('%Y-%m-%dT%H:%M:%fZ','now'),
               idempotency_key=? WHERE id=?""", (actor_id, f"{shg_id}:{key}", plan_id),
        )
        connection.execute(
            """INSERT INTO audit_events(shg_id,order_id,actor_id,action,entity_type,entity_id,resulting_order_version,new_values)
               VALUES(?,?,?,'recovery_plan.approved','recovery_plan',?,?,?)""", (shg_id, order_id, actor_id, plan_id, version + 1,
                   json.dumps({"candidate_id": candidate_id, "due_at": due, "customer_agreement": customer_agreement})),
        )
        response = {"plan_id": plan_id, "candidate_id": candidate_id, "order_version": version + 1}
        connection.execute(
            "INSERT INTO operation_requests VALUES(?,'approve_recovery',?,?,?)",
            (shg_id, key, payload_hash, json.dumps(response)),
        )
        return response
