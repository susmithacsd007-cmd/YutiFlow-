"""Invite-owned onboarding and coordinator-scoped SHG settings."""

from hashlib import sha256
import json

from fastapi import APIRouter, Depends, Request
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from backend_pg.api.prototype import bearer, fail, session_factory, tenant
from backend_pg.schemas.onboarding import ConfirmOnboarding, SaveAnswers, UpdateSettings, questionnaire
from stage07_auth import password_hash

router = APIRouter()


def invite_digest(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if credentials is None or len(credentials.credentials) != 43:
        fail(401, "onboarding_invite_required", "Provide a valid onboarding invite.")
    return sha256(credentials.credentials.encode()).digest()


def access(db, digest, *, start=False):
    row = db.execute(text("SELECT * FROM yf22_onboarding_access(:digest,:start)"),
                     {"digest": digest, "start": start}).mappings().one_or_none()
    if row is None:
        fail(404, "onboarding_unavailable", "This onboarding session is unavailable or expired.")
    if row["questionnaire_version"] != 1:
        fail(409, "questionnaire_version", "This questionnaire version is not supported.")
    return dict(row)


def session_result(row):
    return {**row, **questionnaire(row["answers"])}


@router.post("/onboarding/sessions")
def start(request: Request, digest=Depends(invite_digest)):
    with session_factory(request).begin() as db:
        return session_result(access(db, digest, start=True))


@router.get("/onboarding/session")
def resume(request: Request, digest=Depends(invite_digest)):
    with session_factory(request).begin() as db:
        return session_result(access(db, digest))


@router.put("/onboarding/session/answers")
def save(body: SaveAnswers, request: Request, digest=Depends(invite_digest)):
    with session_factory(request).begin() as db:
        row = access(db, digest)
        merged = {**row["answers"], **body.answers.model_dump(exclude_unset=True)}
        relevant = {question["field"] for question in questionnaire(merged)["questions"]}
        answers = {key: value for key, value in merged.items() if key in relevant}
        saved = db.execute(text("SELECT yf22_onboarding_save(:digest,:revision,CAST(:answers AS jsonb))"),
                           {"digest": digest,"revision":body.revision,"answers":json.dumps(answers)}).scalar_one()
        if not saved:
            fail(409, "onboarding_conflict", "Reload the session before saving.")
        return session_result(access(db, digest))


@router.get("/onboarding/session/review")
def review(request: Request, digest=Depends(invite_digest)):
    with session_factory(request).begin() as db:
        row = access(db, digest)
        status = questionnaire(row["answers"])
        return {"revision":row["revision"],"draft":row["answers"],"missing":status["missing"],
                "ready":not status["missing"],"shg_id":row["shg_id"]}


@router.post("/onboarding/session/confirm")
def confirm(body: ConfirmOnboarding, request: Request, digest=Depends(invite_digest)):
    with session_factory(request).begin() as db:
        row = access(db, digest)
        if questionnaire(row["answers"])["missing"]:
            fail(422, "onboarding_incomplete", "Complete the required questions before confirming.")
        try:
            group = db.execute(text("SELECT yf22_onboarding_confirm(:digest,:revision,:email,:name,:password)"),
                {"digest":digest,"revision":body.revision,"email":body.email.lower(),
                 "name":body.coordinator_name,"password":password_hash(body.password)}).scalar_one()
        except DBAPIError as exc:
            if exc.orig.sqlstate == "23505":
                fail(409, "coordinator_conflict", "This coordinator could not be registered with that email.")
            if exc.orig.sqlstate == "P2201":
                fail(409, "onboarding_conflict", "Reload the session before confirming.")
            raise
        return {"shg_id":group,"confirmed":True}


PROFILE_SQL = """
    SELECT id,name,registration_no,village,district,state,preferred_language,timezone,currency
    FROM shgs WHERE id=:shg
"""
SETTINGS_SQL = "SELECT settings_revision AS revision,settings FROM shgs WHERE id=:shg"


@router.get("/shg")
def get_profile(data=Depends(tenant)):
    db, params = data
    return dict(db.execute(text(PROFILE_SQL), params).mappings().one())


@router.get("/settings")
def get_settings(data=Depends(tenant)):
    db, params = data
    result = dict(db.execute(text(SETTINGS_SQL), params).mappings().one())
    result["facility_management_path"] = "/api/v1/inventory/locations"
    return result


@router.put("/settings")
def update_settings(body: UpdateSettings, data=Depends(tenant)):
    db, params = data
    try:
        db.execute(text("SELECT yf22_settings_update(:revision,CAST(:profile AS jsonb),CAST(:operating AS jsonb))"),
                   {"revision":body.revision,"profile":body.profile.model_dump_json(exclude_unset=True),
                    "operating":body.operating.model_dump_json(exclude_unset=True)})
    except DBAPIError as exc:
        if exc.orig.sqlstate == "P2201":
            fail(409, "settings_conflict", "Reload Settings before saving.")
        raise
    result = {**get_settings((db, params)), "profile":get_profile((db, params))}
    db.commit()
    return result
