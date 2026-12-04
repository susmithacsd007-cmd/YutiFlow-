"""Stage 07 tenant-scoped setup routes, using the existing SQLite schema."""
from datetime import datetime, time
from typing import Annotated, Literal
import hmac
import json
import os
import re
import uuid

from fastapi import Depends, Header
from pydantic import BaseModel, Field, StringConstraints

from sqlite_database import immediate_write
from stage05_orders import fail, material_inventory
from stage07_auth import password_hash

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=128)]


class Registration(BaseModel):
    group: Name
    coordinator: Name
    email: Annotated[str, StringConstraints(strip_whitespace=True, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.invalid$")]
    password: str = Field(min_length=12, max_length=256)
    setupCode: str = Field(min_length=1, max_length=256)


class Member(BaseModel):
    name: Name
    workMode: Literal["home", "centre", "hybrid"]
    phone: Annotated[str, StringConstraints(strip_whitespace=True, max_length=32)] | None = None
    skills: list[Name] = Field(default_factory=list, max_length=20)


class Window(BaseModel):
    startsAt: datetime
    endsAt: datetime
    hours: float = Field(gt=0, le=24, allow_inf_nan=False)
    status: Literal["proposed", "confirmed"]
    source: Name


class Schedule(BaseModel):
    days: list[Annotated[int, Field(ge=0, le=6)]] = Field(min_length=1, max_length=7)
    startsAt: time
    endsAt: time


class NamedCategory(BaseModel):
    name: Name
    category: Name


class Material(NamedCategory):
    unit: Name


class Attributes(BaseModel):
    name: Name
    keys: list[Name] = Field(min_length=1, max_length=20)


class Variant(BaseModel):
    name: Name
    sku: Name | None = None
    attributeSetId: int | None = Field(default=None, gt=0)
    attributes: dict[Name, Name] = Field(default_factory=dict, max_length=20)


class BomLine(BaseModel):
    materialId: int = Field(gt=0)
    quantity: float = Field(gt=0, le=100000, allow_inf_nan=False)
    unitCost: float = Field(ge=0, le=1000000, allow_inf_nan=False)


class Version(BaseModel):
    unit: Name
    targetMargin: float = Field(ge=0, lt=100, allow_inf_nan=False)
    task: Name
    hoursPerUnit: float = Field(gt=0, le=1000, allow_inf_nan=False)
    payMethod: Literal["unit", "hour"]
    payRate: float = Field(ge=0, le=1000000, allow_inf_nan=False)
    bom: list[BomLine] = Field(min_length=1, max_length=20)


def scoped(db, table, shg, identifier):
    row = db.execute(f"SELECT * FROM {table} WHERE id=? AND shg_id=?", (identifier, shg)).fetchone()
    if row is None:
        fail(404, "setup_record_not_found", "Setup record not found.")
    return row


def save_member(db, shg, body, identifier=None):
    if identifier is None:
        identifier = db.execute("INSERT INTO members(shg_id,name,phone,work_mode,joined_on) VALUES(?,?,?,?,date('now'))",
                                (shg, body.name, body.phone or None, body.workMode)).lastrowid
    else:
        if scoped(db, "members", shg, identifier)["archived_at"]:
            fail(409, "member_inactive", "This member has been deactivated.")
        db.execute("""UPDATE members SET name=?,phone=?,work_mode=?,updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                      WHERE id=?""", (body.name, body.phone or None, body.workMode, identifier))
        db.execute("DELETE FROM member_skills WHERE member_id=?", (identifier,))
    skills = {name.lower(): name for name in body.skills}
    db.executemany("INSERT INTO member_skills(member_id,skill_name) VALUES(?,?)",
                   [(identifier, name) for name in skills.values()])
    return {"id": identifier}


def audit_setup(db, actor, action, kind, identifier):
    db.execute("INSERT INTO audit_events(shg_id,actor_id,action,entity_type,entity_id) VALUES(?,?,?,?,?)",
               (actor["shg_id"], actor["id"], action, kind, identifier))


def attach_setup(app, connection, current_user, once):
    @app.post("/api/v1/auth/register", status_code=201)
    def register(body: Registration, db=Depends(connection)):
        code = os.environ.get("YUKTIFLOW_SETUP_CODE")
        if not code or len(code) < 12:
            fail(503, "registration_disabled", "Ask the demo operator to enable synthetic SHG setup.")
        if not hmac.compare_digest(code.encode(), body.setupCode.encode()):
            fail(403, "invalid_setup_code", "Invalid setup code.")
        hashed = password_hash(body.password)
        with immediate_write(db):
            shg = db.execute("INSERT INTO shgs(name,registration_no) VALUES(?,?)",
                             (f"SYNTHETIC {body.group}", "SYNTHETIC-SETUP-" + uuid.uuid4().hex)).lastrowid
            uid = db.execute("INSERT INTO users(shg_id,full_name,email,password_hash) VALUES(?,?,?,?)",
                             (shg, body.coordinator, body.email.lower(), hashed)).lastrowid
            audit_setup(db, {"id": uid, "shg_id": shg}, "shg.registered", "shg", shg)
        return {"email": body.email.lower()}

    @app.get("/api/v1/setup")
    def setup(actor=Depends(current_user), db=Depends(connection)):
        shg = actor["shg_id"]
        settings = json.loads(db.execute("SELECT settings FROM shgs WHERE id=?", (shg,)).fetchone()[0])
        schedules = settings.get("memberSchedules", {})
        members = []
        for row in db.execute("SELECT * FROM members WHERE shg_id=? ORDER BY id", (shg,)):
            skills = [r[0] for r in db.execute("SELECT skill_name FROM member_skills WHERE member_id=? ORDER BY id", (row["id"],))]
            windows = [dict(r) for r in db.execute("""
                SELECT id,start_at AS startsAt,end_at AS endsAt,hours,status,note AS source
                FROM member_availability WHERE member_id=? ORDER BY start_at DESC
            """, (row["id"],))]
            members.append({"id": row["id"], "name": row["name"], "phone": row["phone"],
                            "workMode": row["work_mode"], "active": row["archived_at"] is None, "skills": skills, "windows": windows,
                            "schedule": schedules.get(str(row["id"]))})
        products = [dict(row) for row in db.execute("SELECT id,name,category FROM products WHERE shg_id=? ORDER BY id", (shg,))]
        variants = [{**dict(row), "attributes": json.loads(row["attributes"])} for row in db.execute(
            "SELECT id,product_id AS productId,name,sku,attributes FROM product_variants WHERE shg_id=? ORDER BY id", (shg,))]
        versions = [dict(row) for row in db.execute("""
            SELECT id,variant_id AS variantId,product_id AS productId,version_no AS versionNo,finished_unit AS unit,status
            FROM product_versions WHERE shg_id=? ORDER BY id
        """, (shg,))]
        for version in versions:
            version["tasks"] = [dict(r) for r in db.execute("""
                SELECT name,hours_per_unit AS hoursPerUnit,default_pay_method AS payMethod,
                       default_pay_rate AS payRate FROM product_tasks WHERE product_version_id=? ORDER BY seq
            """, (version["id"],))]
            version["bom"] = [dict(r) for r in db.execute("""
                SELECT m.name,m.stock_unit AS unit,b.qty_per_basis AS quantity,b.basis,b.unit_cost AS unitCost
                FROM bom_items b JOIN materials m ON m.id=b.material_id WHERE b.product_version_id=? ORDER BY b.id
            """, (version["id"],))]
        sets = [{"id": row["id"], "name": row["name"], "keys": list(json.loads(row["definitions"]))}
                for row in db.execute("SELECT * FROM product_attribute_sets WHERE shg_id=? ORDER BY id", (shg,))]
        return {"members": members, "products": products, "variants": variants, "versions": versions, "attributeSets": sets,
                "materials": list(material_inventory(db, shg, "now").values())}

    @app.post("/api/v1/setup/members", status_code=201)
    @app.post("/api/v1/setup/members/{member}")
    def member_save(body: Member, key: Key, member: int | None = None, actor=Depends(current_user), db=Depends(connection)):
        def write():
            result = save_member(db, actor["shg_id"], body, member)
            audit_setup(db, actor, "member.updated" if member is not None else "member.created", "member", result["id"])
            return result
        return once(db, actor, "setup_member", key, [member, body.model_dump()], write)

    @app.post("/api/v1/setup/members/{member}/deactivate")
    def deactivate(member: int, key: Key, actor=Depends(current_user), db=Depends(connection)):
        def write():
            record = scoped(db, "members", actor["shg_id"], member)
            if not record["archived_at"]:
                db.execute("UPDATE members SET archived_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?", (member,))
                audit_setup(db, actor, "member.deactivated", "member", member)
            return {"id": member}
        return once(db, actor, "setup_member_archive", key, member, write)

    @app.post("/api/v1/setup/members/{member}/default-schedule")
    def schedule(member: int, body: Schedule, key: Key, actor=Depends(current_user), db=Depends(connection)):
        def write():
            shg = actor["shg_id"]
            if scoped(db, "members", shg, member)["archived_at"]:
                fail(409, "member_inactive", "This member has been deactivated.")
            if body.startsAt.tzinfo or body.endsAt.tzinfo or body.endsAt <= body.startsAt:
                fail(422, "invalid_schedule", "Choose an increasing same-day local time range.")
            settings = json.loads(db.execute("SELECT settings FROM shgs WHERE id=?", (shg,)).fetchone()[0])
            settings.setdefault("memberSchedules", {})[str(member)] = body.model_dump(mode="json")
            db.execute("UPDATE shgs SET settings=? WHERE id=?", (json.dumps(settings), shg))
            audit_setup(db, actor, "member.schedule_updated", "member", member)
            return {"id": member}
        return once(db, actor, "setup_schedule", key, [member, body.model_dump(mode="json")], write)

    @app.post("/api/v1/setup/members/{member}/availability", status_code=201)
    def window(member: int, body: Window, key: Key, actor=Depends(current_user), db=Depends(connection)):
        def write():
            if scoped(db, "members", actor["shg_id"], member)["archived_at"]:
                fail(409, "member_inactive", "This member has been deactivated.")
            if body.startsAt.utcoffset() is None or body.endsAt.utcoffset() is None or body.endsAt <= body.startsAt:
                fail(422, "invalid_window", "Choose a valid start and end with timezone.")
            confirmed = body.status == "confirmed"
            aid = db.execute("""
                INSERT INTO member_availability(member_id,start_at,end_at,hours,status,note,confirmed_by,confirmed_at)
                VALUES(?,?,?,?,?,?,?,CASE WHEN ? THEN strftime('%Y-%m-%dT%H:%M:%fZ','now') END)
            """, (member, body.startsAt.isoformat(), body.endsAt.isoformat(), body.hours, body.status,
                  body.source, actor["id"] if confirmed else None, confirmed)).lastrowid
            audit_setup(db, actor, "availability.recorded", "member_availability", aid)
            return {"id": aid}
        return once(db, actor, "setup_window", key, [member, body.model_dump(mode="json")], write)

    @app.post("/api/v1/setup/members/{member}/availability/{window_id}/cancel")
    def cancel_window(member: int, window_id: int, key: Key, actor=Depends(current_user), db=Depends(connection)):
        def write():
            scoped(db, "members", actor["shg_id"], member)
            result = db.execute("UPDATE member_availability SET status='cancelled' WHERE id=? AND member_id=?",
                                (window_id, member))
            if not result.rowcount:
                fail(404, "availability_not_found", "Availability not found.")
            audit_setup(db, actor, "availability.cancelled", "member_availability", window_id)
            return {"id": window_id}
        return once(db, actor, "setup_window_cancel", key, [member, window_id], write)

    @app.post("/api/v1/setup/products", status_code=201)
    def product(body: NamedCategory, key: Key, actor=Depends(current_user), db=Depends(connection)):
        def write():
            pid = db.execute("INSERT INTO products(shg_id,name,category) VALUES(?,?,?)",
                             (actor["shg_id"], body.name, body.category)).lastrowid
            audit_setup(db, actor, "product.created", "product", pid)
            return {"id": pid}
        return once(db, actor, "setup_product", key, body.model_dump(), write)

    @app.post("/api/v1/setup/materials", status_code=201)
    def material(body: Material, key: Key, actor=Depends(current_user), db=Depends(connection)):
        def write():
            mid = db.execute("INSERT INTO materials(shg_id,name,category,stock_unit) VALUES(?,?,?,?)",
                             (actor["shg_id"], body.name, body.category, body.unit)).lastrowid
            audit_setup(db, actor, "material.created", "material", mid)
            return {"id": mid}
        return once(db, actor, "setup_material", key, body.model_dump(), write)

    @app.post("/api/v1/setup/attributes", status_code=201)
    def attributes(body: Attributes, key: Key, actor=Depends(current_user), db=Depends(connection)):
        def write():
            definitions = {name: {"type": "text"} for name in body.keys}
            aid = db.execute("INSERT INTO product_attribute_sets(shg_id,name,definitions) VALUES(?,?,?)",
                             (actor["shg_id"], body.name, json.dumps(definitions))).lastrowid
            return {"id": aid}
        return once(db, actor, "setup_attributes", key, body.model_dump(), write)

    @app.post("/api/v1/setup/products/{product_id}/variants", status_code=201)
    def variant(product_id: int, body: Variant, key: Key, actor=Depends(current_user), db=Depends(connection)):
        def write():
            shg = actor["shg_id"]
            scoped(db, "products", shg, product_id)
            if body.attributeSetId is not None:
                row = scoped(db, "product_attribute_sets", shg, body.attributeSetId)
                if set(body.attributes) - set(json.loads(row["definitions"])):
                    fail(422, "attribute_mismatch", "Use only the fields defined by the selected attribute set.")
            vid = db.execute("""INSERT INTO product_variants(shg_id,product_id,name,sku,attribute_set_id,attributes)
                                VALUES(?,?,?,?,?,?)""",
                             (shg, product_id, body.name, body.sku, body.attributeSetId, json.dumps(body.attributes))).lastrowid
            audit_setup(db, actor, "variant.created", "product_variant", vid)
            return {"id": vid}
        return once(db, actor, "setup_variant", key, [product_id, body.model_dump()], write)

    @app.post("/api/v1/setup/variants/{variant_id}/versions", status_code=201)
    def version(variant_id: int, body: Version, key: Key, actor=Depends(current_user), db=Depends(connection)):
        def write():
            shg = actor["shg_id"]
            variant = scoped(db, "product_variants", shg, variant_id)
            for line in body.bom:
                if scoped(db, "materials", shg, line.materialId)["archived_at"]:
                    fail(422, "material_archived", "Select active materials.")
            identifier = db.execute("""
                INSERT INTO product_versions(product_id,shg_id,variant_id,version_no,finished_unit,target_margin)
                SELECT ?,?,?,COALESCE(MAX(version_no),0)+1,?,? FROM product_versions WHERE product_id=?
            """, (variant["product_id"], shg, variant_id, body.unit, body.targetMargin / 100, variant["product_id"])).lastrowid
            db.executemany("""INSERT INTO bom_items(shg_id,product_version_id,material_id,qty_per_basis,unit_cost)
                              VALUES(?,?,?,?,?)""",
                           [(shg, identifier, line.materialId, line.quantity, line.unitCost) for line in body.bom])
            db.execute("""
                INSERT INTO product_tasks(product_version_id,name,seq,duration_basis,hours_per_unit,is_final,default_pay_method,default_pay_rate)
                VALUES(?,?,1,'per_unit',?,1,?,?)
            """, (identifier, body.task, body.hoursPerUnit, body.payMethod, body.payRate))
            audit_setup(db, actor, "product_version.drafted", "product_version", identifier)
            return {"id": identifier}
        return once(db, actor, "setup_version", key, [variant_id, body.model_dump()], write)

    @app.post("/api/v1/setup/versions/{version_id}/publish")
    def publish(version_id: int, key: Key, actor=Depends(current_user), db=Depends(connection)):
        def write():
            row = scoped(db, "product_versions", actor["shg_id"], version_id)
            if row["status"] != "draft" or not db.execute("SELECT 1 FROM bom_items WHERE product_version_id=?", (version_id,)).fetchone():
                fail(409, "version_not_publishable", "Only a draft with a material list can be published.")
            db.execute("""
                UPDATE product_versions SET status='published',published_at=strftime('%Y-%m-%dT%H:%M:%fZ','now'),published_by=?
                WHERE id=?
            """, (actor["id"], version_id))
            audit_setup(db, actor, "product_version.published", "product_version", version_id)
            return {"id": version_id}
        return once(db, actor, "setup_publish", key, version_id, write)
