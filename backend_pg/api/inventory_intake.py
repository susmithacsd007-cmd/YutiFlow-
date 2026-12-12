"""Review and atomically record a coordinator's confirmed stock additions."""

from decimal import Decimal
from hashlib import sha256
import json
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import Field, StringConstraints

from backend_pg.api import inventory
from backend_pg.api.prototype import coordinator, fail, tenant
from backend_pg.schemas.onboarding import Language
from backend_pg.engines.manufacturing import convert
from backend_pg.services.inventory_assistant import suggest
from backend_pg.services.operations import record, replay

router = APIRouter(prefix="/inventory")
Unit = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30)]
PositiveQuantity = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=4)]
LocationId = Annotated[int, Field(gt=0, strict=True)]


class Source(inventory.Input):
    transcript: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=3000)]
    language: Language = "en"


class StockLine(inventory.Input):
    name: inventory.Name
    quantity: PositiveQuantity
    unit: Unit
    unit_cost: inventory.Cost | None = None


class StockAddition(inventory.Input):
    location_id: LocationId | None = None
    items: list[StockLine] = Field(min_length=1, max_length=25)


class Confirmation(StockAddition):
    fingerprint: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


def fingerprint(review):
    items = [{key: value for key, value in item.items() if key != "lot_id"} for item in review["items"]]
    return sha256(json.dumps({"location": review["location"], "items": items}, sort_keys=True).encode()).hexdigest()


@router.post("/intake/suggest")
def suggestions(body: Source, request: Request, actor=Depends(coordinator), _data=Depends(tenant)):
    address = request.client.host if request.client else "unknown"
    if not request.app.state.inventory_preview_limits.allow(address, str(actor.user_id)):
        fail(429, "inventory_preview_limit", "Too many inventory requests. Try again shortly.")
    return suggest(body.transcript, body.language)


def intake_location(db, scope, location_id, *, create=False):
    if location_id is not None:
        return inventory.location(db, scope, location_id)

    # Reuse the original shared stock location to keep intake with existing stock.
    location = inventory.run(db, """SELECT id,name FROM stock_locations
        WHERE shg_id=:shg AND kind <> 'member_home' ORDER BY id LIMIT 1""", scope).mappings().one_or_none()
    if location is not None:
        return location

    names = set(inventory.run(db, "SELECT name FROM stock_locations WHERE shg_id=:shg", scope).scalars())
    name = "Main stockroom"
    number = 2
    while name in names:
        name = f"Main stockroom {number}"
        number += 1
    if not create:
        return {"id": None, "name": name}

    location = inventory.run(db, """INSERT INTO stock_locations(shg_id,name,kind,purpose)
        VALUES(:shg,:name,'facility','storage') ON CONFLICT (shg_id,name) DO NOTHING
        RETURNING id,name""", {**scope, "name": name}).mappings().one_or_none()
    if location is None:
        fail(409, "stock_review_changed", "Stock details changed. Edit and review the items again.")
    return location


def prepare(db, scope, body, actor=None):
    location = intake_location(db, scope, body.location_id, create=actor is not None)
    prepared = []
    materials = {}
    for item in body.items:
        unit = item.unit.casefold()
        material_key = item.name.lower()
        if material_key not in materials:
            params = {**scope, "name": item.name, "unit": unit}
            if actor:
                inventory.run(db, """INSERT INTO materials(shg_id,name,stock_unit) VALUES(:shg,:name,:unit)
                    ON CONFLICT (shg_id,lower(name)) DO NOTHING""", params)
            material = inventory.run(db, """SELECT id,name,stock_unit,archived_at FROM materials
                WHERE shg_id=:shg AND lower(name)=lower(:name)""" + (" FOR UPDATE" if actor else ""), params).mappings().one_or_none()
            if material and material["archived_at"] is not None:
                fail(409, "material_archived", "An item is archived. Use an active material name.")
            materials[material_key] = material or {"name": item.name, "stock_unit": unit}
        material = materials[material_key]
        stock_unit = material["stock_unit"]
        quantity = inventory.units(item.quantity, unit, stock_unit)
        cost = item.unit_cost
        if cost is not None:
            cost /= convert(Decimal(1), unit, stock_unit)
            if cost >= Decimal("100000000") or cost != cost.quantize(Decimal(".0001")):
                fail(422, "inventory_unit_cost", "The converted unit cost must fit four decimal places.")
        line = {"name": material["name"], "quantity": quantity, "unit": stock_unit,
                "unit_cost": cost, "total_cost": cost * quantity if cost is not None else None}
        if actor:
            line["lot_id"] = inventory.create_lot(db, {**scope, "material_id": material["id"], "location_id": location["id"],
                "price": cost, "total": quantity, "accepted": quantity, "actor": actor.user_id, "expires_at": None,
                "evidence": "Stock addition reviewed and confirmed by the coordinator"})
        prepared.append(line)
    return inventory.decimal_json({"location": location["name"], "items": prepared})


@router.post("/intake/review")
def review(body: StockAddition, data=Depends(tenant)):
    result = prepare(*data, body)
    return {**result, "fingerprint": fingerprint(result)}


@router.post("/intake/confirm", status_code=201)
def confirm(body: Confirmation, key: inventory.Key, actor=Depends(coordinator), data=Depends(tenant)):
    db, scope = data
    prior, metadata = replay(db, scope, actor, "inventory.intake", key, body.model_dump(mode="json"))
    if prior:
        return prior["response"]
    inventory.run(db, "SELECT pg_advisory_xact_lock(hashtextextended('yf41:intake:'||CAST(:shg AS text),0))", scope)
    result = prepare(db, scope, body, actor)
    if fingerprint(result) != body.fingerprint:
        fail(409, "stock_review_changed", "Stock details changed. Edit and review the items again.")
    record(db, metadata, result["items"][0]["lot_id"], result, entity="material_lot")
    db.commit()
    return result
