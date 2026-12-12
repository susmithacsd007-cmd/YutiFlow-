"""Self-service accounts create independent groups and complete their own setup."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from backend_pg.api.prototype import fail, session_factory, tenant
from backend_pg.schemas.onboarding import Language
from stage07_auth import password_hash

router = APIRouter()
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class Registration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name
    email: Annotated[str, StringConstraints(strip_whitespace=True, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")]
    password: Annotated[str, StringConstraints(min_length=10, max_length=128)]
    language: Language = "en"


class GroupDetails(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: Annotated[int, Field(ge=1, strict=True)]
    name: Name
    organization_type: Name
    member_count: Annotated[int, Field(ge=1, le=100000, strict=True)]
    language: Language
    products: Annotated[list[Name], Field(max_length=50)]
    stock_location: Name = "Main stockroom"


@router.post("/auth/register", status_code=201)
def register(body: Registration, request: Request):
    sessions = session_factory(request)
    address = request.client.host if request.client else "unknown"
    email = body.email.lower()
    if not request.app.state.registration_limits.allow(address, email):
        fail(429, "registration_rate_limited", "Too many registration attempts. Try again later.")
    try:
        with sessions.begin() as db:
            db.execute(text("SELECT yf41_register(:name,:email,:password_hash,:language)"), {
                "name": body.name, "email": email, "password_hash": password_hash(body.password), "language": body.language,
            })
    except IntegrityError as error:
        if getattr(error.orig, "sqlstate", None) == "23505":
            fail(409, "account_unavailable", "This account could not be created. If you already registered, sign in.")
        raise
    return {"email": email}


@router.get("/workspace/profile")
def workspace_profile(data=Depends(tenant)):
    db, scope = data
    group = db.execute(text("SELECT name, preferred_language, settings, settings_revision FROM shgs WHERE id=:shg"),
                       scope).mappings().one()
    settings = group["settings"]
    products = settings.get("workspace_products")
    if products is None:
        products = db.execute(text("SELECT name FROM products WHERE shg_id=:shg AND archived_at IS NULL ORDER BY name"),
                              scope).scalars().all()
    return {"name": group["name"], "preferred_language": group["preferred_language"], "revision": group["settings_revision"],
            "pending": settings.get("workspace_setup_pending", False), "organization_type": settings.get("organization_type"),
            "member_count": settings.get("declared_member_count"), "products": products}


@router.put("/workspace/profile")
def save_group(body: GroupDetails, data=Depends(tenant)):
    db, _ = data
    try:
        db.execute(text("SELECT yf42_setup(:revision,:name,:organization_type,:member_count,:language,"
                        "CAST(:products AS text[]),:stock_location)"), body.model_dump())
        result = workspace_profile(data)
        db.commit()
        return result
    except DBAPIError as error:
        if getattr(error.orig, "sqlstate", None) == "P4101":
            fail(409, "settings_conflict", "Group details changed. Refresh before saving again.")
        raise
