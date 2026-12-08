"""Tenant-scoped PostgreSQL reads for the existing frontend contract."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import text

from backend_pg.core.security import Coordinator, SessionCapacityReached
from backend_pg.services.auth import Account, InvalidCredentials, LoginRateLimited

router = APIRouter()
bearer = HTTPBearer(auto_error=False)


def fail(status, code, message):
    raise HTTPException(status, detail={"code": code, "message": message})


def session_factory(request):
    if request.app.state.sessions is None:
        fail(503, "database_unconfigured", "Configure the PostgreSQL connection.")
    return request.app.state.sessions


def lookup(sessions, email):
    with sessions() as db:
        row = db.execute(text("""
            SELECT id, shg_id, full_name, password_hash, role, archived_at
            FROM public.yf23_auth_account(:email)
        """), {"email": email}).one_or_none()
    if row:
        return Account(Coordinator(row.id, row.shg_id, row.full_name, row.role),
                       row.password_hash, row.role, row.archived_at is None)


def authenticated(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    auth = request.app.state.auth
    actor = auth.current_user(credentials.credentials) if credentials and auth else None
    if actor is None:
        fail(401, "authentication_required", "Sign in as a coordinator.")
    return actor


def coordinator(actor: Coordinator = Depends(authenticated)):
    if actor.role != "coordinator":
        fail(403, "coordinator_required", "This operation requires a coordinator.")
    return actor


def profile(db, actor):
    db.execute(text("SELECT set_config('yuktiflow.shg_id', :shg, true)"), {"shg": str(actor.shg_id)})
    db.execute(text("SELECT set_config('yuktiflow.actor_id', :actor, true)"), {"actor": str(actor.user_id)})
    row = db.execute(text("""
        SELECT u.full_name, s.name FROM users u JOIN shgs s ON s.id = u.shg_id
        WHERE u.id = :user AND u.shg_id = :shg AND u.role = :role AND u.archived_at IS NULL
    """), {"user": actor.user_id, "shg": actor.shg_id, "role": actor.role}).one_or_none()
    if row is None:
        fail(401, "authentication_required", "This coordinator is no longer active.")
    return {"name": row.full_name, "group": row.name}


def tenant(request: Request, actor: Coordinator = Depends(coordinator)):
    with session_factory(request)() as db:
        try:
            profile(db, actor)
            yield db, {"shg": actor.shg_id}
        finally:
            db.rollback()


class Login(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=256)


@router.post("/auth/login")
def login(payload: Login, request: Request):
    sessions = session_factory(request)
    auth = request.app.state.auth
    try:
        token = auth.login(payload.email, payload.password,
                           address=request.client.host if request.client else "unknown")
    except InvalidCredentials:
        fail(401, "invalid_credentials", "Incorrect coordinator email or password.")
    except LoginRateLimited:
        fail(429, "rate_limited", "Too many sign-in attempts. Try again later.")
    except SessionCapacityReached:
        fail(503, "session_capacity", "Sign-in capacity is temporarily unavailable.")
    try:
        with sessions() as db:
            return {"token": token, "coordinator": profile(db, auth.current_user(token))}
    except Exception:
        auth.logout(token)
        raise


@router.get("/auth/me")
def me(request: Request, actor: Coordinator = Depends(authenticated)):
    with session_factory(request)() as db:
        return profile(db, actor)


@router.post("/auth/logout")
def logout(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if credentials and request.app.state.auth:
        request.app.state.auth.logout(credentials.credentials)
    return {"ok": True}


def material_rows(db, params):
    return db.execute(text("""
        SELECT m.id, m.name, m.stock_unit,
          COALESCE((SELECT sum(l.balance) FROM v_lot_balance l
                    WHERE l.material_id=m.id AND l.status='verified' AND l.available_at <= now()),0) AS physical,
          COALESCE((SELECT sum(r.remaining) FROM v_reservation_balance r
                    WHERE r.material_id=m.id AND r.status='active'),0) AS reserved,
          COALESCE((SELECT sum(l.qty_expected) FROM material_lots l
                    WHERE l.material_id=m.id AND l.status='expected'),0) AS incoming,
          (SELECT min(l.available_at) FROM material_lots l
           WHERE l.material_id=m.id AND l.status='expected') AS eta
        FROM materials m WHERE m.shg_id=:shg AND m.archived_at IS NULL ORDER BY m.id
    """), params)


def materials(db, params):
    return [{"id": str(r.id), "name": r.name, "unit": r.stock_unit, "physical": r.physical,
             "reserved": r.reserved, "incoming": r.incoming, "eta": r.eta}
            for r in material_rows(db, params)]


def order_rows(db, params, identifier=None):
    rows = db.execute(text("""
        SELECT o.order_no, o.customer_name, o.due_at, o.status, o.current_version,
               o.price_override_reason, COALESCE(a.accepted_qty, 0) AS accepted,
               i.quantity, i.offered_unit_price, v.id AS version_id, v.variant_id, v.finished_unit
        FROM orders o JOIN order_items i ON i.order_id=o.id AND i.shg_id=o.shg_id
        JOIN product_versions v ON v.id=i.product_version_id AND v.shg_id=i.shg_id
        LEFT JOIN v_order_accepted a ON a.order_id=o.id
        WHERE o.shg_id=:shg AND (CAST(:identifier AS text) IS NULL OR o.order_no=:identifier)
        ORDER BY o.id DESC, i.id
    """), {**params, "identifier": identifier})
    result = {}
    for r in rows:
        order = result.setdefault(r.order_no, {"id": r.order_no, "customer": r.customer_name,
            "deadline": r.due_at, "status": r.status, "revision": r.current_version,
            "accepted": r.accepted, "priceOverride": r.price_override_reason, "items": []})
        order["items"].append({"variantId": str(r.variant_id), "versionId": str(r.version_id),
                               "quantity": r.quantity, "unit": r.finished_unit,
                               "offeredPrice": str(r.offered_unit_price)})
    return list(result.values())


@router.get("/orders")
def orders(data=Depends(tenant)):
    return order_rows(*data)


@router.get("/orders/{identifier}")
def order(identifier: str, data=Depends(tenant)):
    rows = order_rows(*data, identifier=identifier)
    if not rows:
        fail(404, "order_not_found", "Order not found.")
    return rows[0]


@router.get("/product-profiles")
def catalog(data=Depends(tenant)):
    db, params = data
    rows = db.execute(text("""
        SELECT p.name, a.id AS variant_id, a.variant_name, v.id AS version_id, v.version_no, v.finished_unit
        FROM products p JOIN product_variants a ON a.product_id=p.id AND a.shg_id=p.shg_id
        JOIN product_versions v ON v.variant_id=a.id AND v.shg_id=a.shg_id
        WHERE p.shg_id=:shg AND p.archived_at IS NULL AND a.is_active AND v.status='published' AND v.planning IS NULL
        ORDER BY p.id, a.id, v.version_no
    """), params)
    result = {}
    for r in rows:
        entry = result.setdefault(r.variant_id, {"id": str(r.variant_id),
            "label": f"{r.name} · {r.variant_name}", "versions": []})
        entry["versions"].append({"id": str(r.version_id), "label": f"Version {r.version_no}",
                                  "unit": r.finished_unit})
    return list(result.values())


@router.get("/dashboard")
def dashboard(data=Depends(tenant)):
    db, params = data
    counts = db.execute(text("""
        SELECT count(*) AS registered, count(*) FILTER (WHERE EXISTS (
          SELECT 1 FROM member_availability a WHERE a.member_id=m.id
             AND a.status='confirmed' AND a.end_at > now())) AS confirmed
        FROM members m WHERE m.shg_id=:shg AND m.archived_at IS NULL
    """), params).one()
    return {"activeOrders": [o for o in order_rows(db, params)
                             if o["status"] in {"confirmed", "in_production", "ready"}],
            "registeredMembers": counts.registered, "confirmedMembers": counts.confirmed,
            "pendingHandovers": None, "materials": materials(db, params), "alerts": []}

@router.get("/setup")
def setup(data=Depends(tenant)):
    db, params = data
    def read(sql):
        return db.execute(text(sql), params).mappings().all()

    members = read("""SELECT id, name, phone, work_mode, archived_at FROM members
                      WHERE shg_id=:shg ORDER BY id""")
    skills = read("""SELECT s.member_id, s.skill_name FROM member_skills s
                     JOIN members m ON m.id=s.member_id WHERE m.shg_id=:shg ORDER BY s.skill_name""")
    windows = read("""SELECT a.id, a.member_id, a.start_at, a.end_at, a.hours, a.status
                      FROM member_availability a JOIN members m ON m.id=a.member_id WHERE m.shg_id=:shg""")
    products = read("SELECT id, name, category FROM products WHERE shg_id=:shg ORDER BY id")
    variants = read("""SELECT id, product_id, variant_name, sku, attributes FROM product_variants
                       WHERE shg_id=:shg ORDER BY id""")
    versions = read("""SELECT id, variant_id, product_id, version_no, finished_unit, status
                       FROM product_versions WHERE shg_id=:shg ORDER BY id""")
    tasks = read("""SELECT t.product_version_id, t.name, t.hours_per_unit, t.default_pay_method, t.default_pay_rate
                    FROM product_tasks t JOIN product_versions v ON v.id=t.product_version_id
                    WHERE v.shg_id=:shg ORDER BY t.seq""")
    bom = read("""SELECT b.product_version_id, m.name, m.stock_unit, b.qty_per_basis, b.basis, b.unit_cost
                  FROM bom_items b JOIN materials m ON m.id=b.material_id AND m.shg_id=b.shg_id
                  WHERE b.shg_id=:shg ORDER BY b.id""")
    return {
        "members": [{"id": m.id, "name": m.name, "phone": m.phone, "workMode": m.work_mode,
                     "active": m.archived_at is None, "schedule": None,
                     "skills": [s.skill_name for s in skills if s.member_id == m.id],
                     "windows": [{"id": w.id, "startsAt": w.start_at, "endsAt": w.end_at,
                                  "hours": w.hours, "status": w.status, "source": None}
                                 for w in windows if w.member_id == m.id]} for m in members],
        "products": [{"id": p.id, "name": p.name, "category": p.category or ""} for p in products],
        "variants": [{"id": v.id, "productId": v.product_id, "name": v.variant_name, "sku": v.sku,
                      "attributes": v.attributes} for v in variants],
        "versions": [{"id": v.id, "variantId": v.variant_id, "productId": v.product_id,
                      "versionNo": v.version_no, "unit": v.finished_unit, "status": v.status,
                      "tasks": [{"name": t.name, "hoursPerUnit": t.hours_per_unit,
                                 "payMethod": t.default_pay_method, "payRate": t.default_pay_rate}
                                for t in tasks if t.product_version_id == v.id],
                      "bom": [{"name": b.name, "unit": b.stock_unit, "quantity": b.qty_per_basis,
                               "basis": b.basis, "unitCost": b.unit_cost}
                              for b in bom if b.product_version_id == v.id]} for v in versions],
        "attributeSets": [],
        "materials": materials(db, params),
    }
