"""Coordinator member management and authorized daily participation."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from backend_pg.api.prototype import authenticated, fail, profile, session_factory, tenant
from backend_pg.engines.workforce import DailyWorker, capacity

router = APIRouter()
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class MemberChanges(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Short = None
    phone: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)] | None = None
    work_mode: Literal["home","centre","hybrid"] = None
    preferred_language: Annotated[str, StringConstraints(pattern=r"^[a-z]{2,3}$")] | None = None
    accessibility_notes: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None


class CreateMember(MemberChanges):
    name: Short
    work_mode: Literal["home","centre","hybrid"]


class Skill(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Short
    proficiency: Literal["basic","skilled","expert"] | None = None


class MembershipStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    active: Annotated[bool, Field(strict=True)]


class Participation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    work_date: date
    state: Literal["join","not_join","pending"]
    confirmed_minutes: Annotated[int, Field(strict=True, ge=1, le=1440)] | None = None
    source: Literal["direct","assisted"]
    evidence: Annotated[str, StringConstraints(strip_whitespace=True,min_length=1,max_length=500)]

    @model_validator(mode="after")
    def minutes_match_state(self):
        if (self.state=="join") != (self.confirmed_minutes is not None):
            raise ValueError("Only JOIN requires confirmed working minutes.")
        return self


MEMBER_COLUMNS = "id,name,phone,work_mode,preferred_language,accessibility_notes,archived_at"


def member_row(db, params, *, lock=False):
    row=db.execute(text("SELECT "+MEMBER_COLUMNS+" FROM members WHERE id=:member AND shg_id=:shg"
                        + (" FOR UPDATE" if lock else "")),params).mappings().one_or_none()
    if row is None:
        fail(404,"member_not_found","Member not found.")
    return dict(row)


def audit_member(db, params, action):
    db.execute(text("""INSERT INTO audit_events(shg_id,actor_id,entity_type,entity_id,action)
        VALUES(:shg,nullif(current_setting('yuktiflow.actor_id',true),'')::bigint,'member',:member,:action)"""),
        {**params,"action":action})


@router.post("/members",status_code=201)
def create_member(body:CreateMember,data=Depends(tenant)):
    db,scope=data
    row=db.execute(text("""INSERT INTO members(shg_id,name,phone,work_mode,preferred_language,accessibility_notes)
        VALUES(:shg,:name,:phone,:work_mode,:preferred_language,:accessibility_notes) RETURNING """+MEMBER_COLUMNS),
        {**scope,**body.model_dump()}).mappings().one()
    audit_member(db,{**scope,"member":row["id"]},"member.created")
    db.commit()
    return dict(row)


@router.get("/members/{member_id}")
def get_member(member_id:int,data=Depends(tenant)):
    db,scope=data
    params={**scope,"member":member_id}
    row=member_row(db,params)
    row["skills"]=[dict(skill) for skill in db.execute(text("""
        SELECT id,skill_name,proficiency FROM member_skills WHERE member_id=:member ORDER BY skill_name
    """),params).mappings()]
    return row


@router.put("/members/{member_id}")
def update_member(member_id:int,body:MemberChanges,data=Depends(tenant)):
    db,scope=data
    params={**scope,"member":member_id}
    old=member_row(db,params,lock=True)
    changes=body.model_dump(exclude_unset=True)
    values={key:changes.get(key,old[key]) for key in MemberChanges.model_fields}
    if any(values[key]!=old[key] for key in values):
        db.execute(text("""UPDATE members SET name=:name,phone=:phone,work_mode=:work_mode,
            preferred_language=:preferred_language,accessibility_notes=:accessibility_notes
            WHERE id=:member AND shg_id=:shg"""),{**params,**values})
        audit_member(db,params,"member.updated")
    updated=member_row(db,params)
    db.commit()
    return updated


@router.put("/members/{member_id}/status")
def set_status(member_id:int,body:MembershipStatus,data=Depends(tenant)):
    db,scope=data
    try:
        found=db.execute(text("SELECT yf23_member_status(:member,:active)"),
                         {"member":member_id,"active":body.active}).scalar_one()
    except DBAPIError as exc:
        if exc.orig.sqlstate=="P2301":
            fail(409,"work_obligations","Resolve existing work commitments first.")
        raise
    if not found:
        fail(404,"member_not_found","Member not found.")
    row=member_row(db,{**scope,"member":member_id})
    db.commit()
    return row


@router.post("/members/{member_id}/skills",status_code=201)
def assign_skill(member_id:int,body:Skill,data=Depends(tenant)):
    db,scope=data
    params={**scope,"member":member_id,**body.model_dump()}
    if member_row(db,params,lock=True)["archived_at"] is not None:
        fail(409,"member_inactive","Activate this membership before assigning a skill.")
    row=db.execute(text("""SELECT id,skill_name,proficiency FROM member_skills
                WHERE member_id=:member AND lower(skill_name)=lower(:name) ORDER BY id LIMIT 1"""),
                params).mappings().one_or_none()
    if row is None:
        row=db.execute(text("""INSERT INTO member_skills(member_id,skill_name,proficiency)
            VALUES(:member,:name,:proficiency) RETURNING id,skill_name,proficiency"""),params).mappings().one()
        audit_member(db,params,"member.skill_assigned")
    db.commit()
    return dict(row)


@router.put("/members/{member_id}/participation")
def record_participation(member_id:int,body:Participation,request:Request,actor=Depends(authenticated)):
    with session_factory(request).begin() as db:
        profile(db,actor)
        try:
            status=db.execute(text("""SELECT yf23_record_participation(
                :member,:work_date,:state,:confirmed_minutes,:source,:evidence)"""),
                {"member":member_id,**body.model_dump()}).scalar_one()
        except DBAPIError as exc:
            if exc.orig.sqlstate=="42501":
                fail(403,"participation_forbidden","This response requires the linked member or a coordinator.")
            if exc.orig.sqlstate=="23514":
                fail(422,"participation_invalid","Check date, minutes and evidence.")
            raise
        if status=="unavailable":
            fail(404,"membership_unavailable","Verified active membership is unavailable.")
        if status=="busy":
            fail(409,"worker_busy","The worker is busy on this date.")
        return {"status":status}


@router.get("/members/{member_id}/busy")
def busy(member_id:int,work_date:date,data=Depends(tenant)):
    db,_=data
    state=db.execute(text("SELECT yf23_worker_busy(:member,:date)"),{"member":member_id,"date":work_date}).scalar_one()
    if state is None:
        fail(404,"membership_unavailable","Verified active membership is unavailable.")
    return {"busy":state}


def daily_rows(db,scope,work_date):
    return [dict(row) for row in db.execute(text("""
        SELECT m.id AS member_id,m.name,coalesce(p.state,'pending') AS state,p.confirmed_minutes,
            coalesce(p.blocks_new_work,false) AS blocks_new_work,
            array(SELECT skill_name FROM member_skills ms WHERE ms.member_id=m.id) AS skills,
            coalesce((SELECT sum(w.assigned_hours*60) FROM work_allocations w
              WHERE w.member_id=m.id AND w.status IN ('planned','active','completed')
              AND w.starts_at < ((CAST(:day AS date)+1)::timestamp AT TIME ZONE s.timezone)
              AND w.ends_at > (CAST(:day AS date)::timestamp AT TIME ZONE s.timezone)),0) AS committed_minutes
        FROM members m JOIN shgs s ON s.id=m.shg_id
        LEFT JOIN worker_daily_participation p ON p.member_id=m.id AND p.work_date=:day
        WHERE m.shg_id=:shg AND m.archived_at IS NULL ORDER BY m.id
    """),{**scope,"day":work_date}).mappings()]


@router.get("/workforce/availability")
def daily_availability(work_date:date,data=Depends(tenant)):
    db,scope=data
    return daily_rows(db,scope,work_date)


@router.get("/workforce/capacity")
def workforce_capacity(work_date:date,skill:str|None=None,minutes_per_unit:Decimal|None=None,data=Depends(tenant)):
    db,scope=data
    workers=[DailyWorker(row["member_id"],frozenset(row["skills"]),
            "blocked" if row["blocks_new_work"] else row["state"],row["confirmed_minutes"],row["committed_minutes"])
             for row in daily_rows(db,scope,work_date)]
    try:
        return capacity(workers,skill,minutes_per_unit)
    except ValueError as exc:
        fail(422,"capacity_input",str(exc))
