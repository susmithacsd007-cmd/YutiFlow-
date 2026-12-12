"""Tenant-scoped inventory and purchasing. Each stock effect is recorded once."""

from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header
from sqlalchemy.exc import DBAPIError
from fastapi.encoders import jsonable_encoder
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import text

from backend_pg.api.manufacturing import calculated, stored_profile
from backend_pg.api.prototype import coordinator, fail, tenant
from backend_pg.engines.manufacturing import convert
from backend_pg.engines.inventory import LotBalance, availability, purchase_quantity, stock_quantity
from backend_pg.services.operations import record, replay

router = APIRouter(prefix="/inventory")
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
Quantity = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=4)]
Cost = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=4)]
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=128)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Material(Input):
    name: Name
    stock_unit: Name
    category: Name | None = None


class MaterialEdit(Input):
    name: Name
    category: Name | None = None
    active: bool


class Location(Input):
    name: Name
    kind: Literal["facility", "member_home", "other"]
    member_id: int | None = None
    purpose: Literal["production","storage","collection"] | None = None


class Supplier(Input):
    name: Name


class Purchase(Input):
    supplier_id: int
    material_id: int
    location_id: int
    reference: Name
    quantity: Quantity
    unit: Name
    unit_cost: Cost
    expected_at: AwareDatetime
    pack_quantity: Quantity | None = None
    minimum_quantity: Quantity | None = None
    whole_packs: bool = False


class Receipt(Input):
    receipt_reference: Name
    accepted: Quantity
    rejected: Quantity
    unit: Name
    evidence: Name
    expires_at: AwareDatetime | None = None


class Opening(Input):
    material_id: int
    location_id: int
    quantity: Quantity
    unit: Name
    unit_cost: Cost
    evidence: Name
    expires_at: AwareDatetime | None = None


class Adjustment(Input):
    quantity: Quantity
    unit: Name
    direction: Literal["increase", "decrease", "damage"]
    reason: Name


class Demand(Input):
    material_id: int
    location_id: int
    needed_at: AwareDatetime
    quantity: Quantity
    unit: Name


class ProfileDemand(Input):
    location_id: int
    needed_at: AwareDatetime
    output: Annotated[int, Field(strict=True, ge=1, le=1000000)]


class PackEstimate(Input):
    shortage: Quantity
    pack: Quantity
    minimum: Quantity
    whole_packs: bool


def run(db, sql, params):
    return db.execute(text(sql), params)


def require(db, sql, params):
    row = run(db, sql, params).mappings().one_or_none()
    if row is None:
        fail(404, "inventory_record_not_found", "Inventory record is unavailable.")
    return row


def material(db, scope, material_id, *, lock=False):
    return require(db, "SELECT * FROM materials WHERE id=:id AND shg_id=:shg"
                   + (" FOR UPDATE" if lock else ""), {**scope, "id": material_id})


def location(db, scope, location_id):
    return require(db, "SELECT * FROM stock_locations WHERE id=:id AND shg_id=:shg",
                   {**scope, "id": location_id})


def units(quantity, source, target):
    try:
        return stock_quantity(quantity, source, target)
    except ValueError as exc:
        fail(422, "inventory_units", str(exc))


def decimal_json(value):
    return jsonable_encoder(value, custom_encoder={Decimal: str})


@router.get("/materials")
def list_materials(data=Depends(tenant)):
    db, scope = data
    return [dict(row) for row in run(db,"SELECT * FROM materials WHERE shg_id=:shg ORDER BY id",scope).mappings()]


@router.post("/materials", status_code=201)
def create_material(body: Material,data=Depends(tenant)):
    db, scope = data
    result = run(db, """INSERT INTO materials(shg_id,name,stock_unit,category)
        VALUES(:shg,:name,:stock_unit,:category) RETURNING id""",{**scope,**body.model_dump()}).scalar_one()
    db.commit()
    return {"id":result}


@router.put("/materials/{material_id}")
def edit_material(material_id:int,body:MaterialEdit,data=Depends(tenant)):
    db, scope = data
    material(db,scope,material_id,lock=True)
    run(db, """UPDATE materials SET name=:name,category=:category,
        archived_at=CASE WHEN :active THEN NULL ELSE coalesce(archived_at,now()) END
        WHERE id=:id AND shg_id=:shg""",{**scope,**body.model_dump(),"id":material_id})
    db.commit()
    return {"id":material_id,"active":body.active}


@router.get("/locations")
def list_locations(data=Depends(tenant)):
    db, scope = data
    return [dict(row) for row in run(db,"SELECT * FROM stock_locations WHERE shg_id=:shg ORDER BY id",scope).mappings()]


@router.post("/locations",status_code=201)
def create_location(body:Location,data=Depends(tenant)):
    db, scope = data
    if (body.kind=="member_home") != (body.member_id is not None):
        fail(422,"invalid_custody_location","A member home requires a member.")
    if body.member_id is not None:
        require(db,"SELECT id FROM members WHERE id=:id AND shg_id=:shg AND archived_at IS NULL",
                {**scope,"id":body.member_id})
    result=run(db,"""INSERT INTO stock_locations(shg_id,name,kind,member_id,purpose)
        VALUES(:shg,:name,:kind,:member_id,:purpose) RETURNING id""",{**scope,**body.model_dump()}).scalar_one()
    db.commit()
    return {"id":result}


@router.get("/suppliers")
def suppliers(data=Depends(tenant)):
    db,scope=data
    return [dict(row) for row in run(db,"SELECT id,name FROM stakeholders WHERE shg_id=:shg AND kind='supplier' AND archived_at IS NULL ORDER BY id",scope).mappings()]


@router.post("/suppliers",status_code=201)
def create_supplier(body:Supplier,data=Depends(tenant)):
    db,scope=data
    result=run(db,"""INSERT INTO stakeholders(shg_id,kind,name)
        VALUES(:shg,'supplier',:name) RETURNING id""",{**scope,"name":body.name}).scalar_one()
    db.commit()
    return {"id":result}


@router.post("/purchases",status_code=201)
def purchase(body:Purchase,key:Key,actor=Depends(coordinator),data=Depends(tenant)):
    db,scope=data
    prior,meta=replay(db,scope,actor,"inventory.purchase",key,body.model_dump(mode="json"))
    if prior:
        return prior["response"]
    mat=material(db,scope,body.material_id,lock=True)
    if mat["archived_at"] is not None:
        fail(409,"material_archived","Activate this material before purchasing.")
    location(db,scope,body.location_id)
    require(db,"SELECT id FROM stakeholders WHERE id=:id AND shg_id=:shg AND kind='supplier' AND archived_at IS NULL",
            {**scope,"id":body.supplier_id})
    stock_unit=mat["stock_unit"]
    quantity=units(body.quantity,body.unit,stock_unit)
    pack=units(body.pack_quantity,body.unit,stock_unit) if body.pack_quantity is not None else None
    minimum=units(body.minimum_quantity,body.unit,stock_unit) if body.minimum_quantity else None
    if (minimum is not None and quantity<minimum) or (body.whole_packs and (pack is None or quantity % pack)):
        fail(422,"supplier_quantity_rule","The purchase does not meet supplier pack or minimum rules.")
    factor=convert(Decimal(1),body.unit,stock_unit)
    price=body.unit_cost/factor
    if price>=Decimal("100000000") or price!=price.quantize(Decimal(".0001")):
        fail(422,"supplier_unit_price","The converted unit cost must fit four decimal places.")
    params={**scope,**body.model_dump(),"stock_quantity":quantity,"price":price,"minimum":minimum,"pack":pack}
    quote=run(db,"""INSERT INTO supplier_material_quotes(shg_id,supplier_id,material_id,unit_price,minimum_quantity,pack_quantity)
        VALUES(:shg,:supplier_id,:material_id,:price,:minimum,:pack) RETURNING id""",params).scalar_one()
    purchase_id=run(db,"""INSERT INTO procurement_orders(shg_id,supplier_id,reference)
        VALUES(:shg,:supplier_id,:reference) RETURNING id""",params).scalar_one()
    line=run(db,"""INSERT INTO procurement_lines(shg_id,purchase_id,material_id,quantity,unit_price,expected_at,location_id,quote_id)
        VALUES(:shg,:purchase,:material_id,:stock_quantity,:price,:expected_at,:location_id,:quote) RETURNING id""",
        {**params,"purchase":purchase_id,"quote":quote}).scalar_one()
    result={"purchase_id":purchase_id,"line_id":line,"quote_id":quote}
    record(db,meta,line,{**result,"unit":body.unit,"quantity":str(body.quantity),
                        "quoted_unit_cost":str(body.unit_cost),"whole_packs":body.whole_packs},entity="purchase_line")
    db.commit()
    return {**result,"unit":body.unit,"quantity":str(body.quantity),
            "quoted_unit_cost":str(body.unit_cost),"whole_packs":body.whole_packs}


@router.get("/purchases")
def purchases(data=Depends(tenant)):
    db,scope=data
    return decimal_json([dict(row) for row in run(db,"""SELECT l.*,p.supplier_id,p.reference,q.quoted_at,
        coalesce(r.accepted,0) AS accepted,coalesce(r.rejected,0) AS rejected
        FROM procurement_lines l JOIN procurement_orders p ON p.id=l.purchase_id
        LEFT JOIN supplier_material_quotes q ON q.id=l.quote_id
        LEFT JOIN LATERAL (SELECT sum(received_quantity) accepted,sum(rejected_quantity) rejected
            FROM procurement_receipts WHERE purchase_line_id=l.id) r ON true
        WHERE l.shg_id=:shg ORDER BY l.id""",scope).mappings()])


def create_lot(db, params):
    return run(db,"""INSERT INTO material_lots(shg_id,material_id,location_id,qty_expected,qty_received,
        unit_cost,status,quality_status,available_at,received_at,verified_at,verified_by,expires_at,notes)
        VALUES(:shg,:material_id,:location_id,:total,:accepted,:price,
        CASE WHEN :accepted>0 THEN 'verified' ELSE 'received' END,
        CASE WHEN :accepted>0 THEN 'accepted' ELSE 'rejected' END,
        now(),now(),CASE WHEN :accepted>0 THEN now() END,
        CASE WHEN :accepted>0 THEN :actor END,:expires_at,:evidence) RETURNING id""",params).scalar_one()


@router.post("/purchases/lines/{line_id}/receipts",status_code=201)
def receive(line_id:int,body:Receipt,key:Key,actor=Depends(coordinator),data=Depends(tenant)):
    db,scope=data
    prior,meta=replay(db,scope,actor,"inventory.receipt",key,[line_id,body.model_dump(mode="json")])
    if prior:
        return prior["response"]
    line=require(db,"SELECT * FROM procurement_lines WHERE id=:id AND shg_id=:shg",{**scope,"id":line_id})
    mat=material(db,scope,line["material_id"],lock=True)
    line=require(db,"SELECT * FROM procurement_lines WHERE id=:id AND shg_id=:shg FOR UPDATE",{**scope,"id":line_id})
    if run(db,"SELECT 1 FROM procurement_receipts WHERE purchase_line_id=:line AND receipt_reference=:reference",
           {"line":line_id,"reference":body.receipt_reference}).scalar_one_or_none():
        fail(409,"receipt_already_posted","This receipt reference is already recorded for the purchase line.")
    accepted=units(body.accepted,body.unit,mat["stock_unit"]) if body.accepted else Decimal(0)
    rejected=units(body.rejected,body.unit,mat["stock_unit"]) if body.rejected else Decimal(0)
    if accepted+rejected==0:
        fail(422,"empty_receipt","A receipt must include accepted or rejected units.")
    if line["location_id"] is None:
        fail(409,"purchase_location_required","This purchase lacks a receipt location.")
    posted=run(db,"""SELECT coalesce(sum(received_quantity+rejected_quantity),0)
        FROM procurement_receipts WHERE purchase_line_id=:line""",{"line":line_id}).scalar_one()
    if posted+accepted+rejected>line["quantity"]:
        fail(409,"receipt_exceeds_purchase","Received quantity exceeds the remaining purchase.")
    lot=create_lot(db,{**scope,**body.model_dump(),"material_id":line["material_id"],"location_id":line["location_id"],
                       "price":line["unit_price"],"total":accepted+rejected,"accepted":accepted,"actor":actor.user_id})
    receipt=run(db,"""INSERT INTO procurement_receipts(shg_id,purchase_line_id,material_id,lot_id,verified_by,
        received_quantity,rejected_quantity,receipt_reference)
        VALUES(:shg,:line,:material,:lot,:actor,:accepted,:rejected,:reference) RETURNING id""",
        {**scope,"line":line_id,"material":line["material_id"],"lot":lot,"actor":actor.user_id,
         "accepted":accepted,"rejected":rejected,"reference":body.receipt_reference}).scalar_one()
    result={"id":receipt,"lot_id":lot,"accepted":str(accepted),"rejected":str(rejected)}
    record(db,meta,receipt,result,entity="purchase_receipt")
    db.commit()
    return result


@router.post("/lots/opening",status_code=201)
def opening(body:Opening,key:Key,actor=Depends(coordinator),data=Depends(tenant)):
    db,scope=data
    prior,meta=replay(db,scope,actor,"inventory.opening",key,body.model_dump(mode="json"))
    if prior:
        return prior["response"]
    mat=material(db,scope,body.material_id,lock=True)
    location(db,scope,body.location_id)
    if mat["archived_at"] is not None:
        fail(409,"material_archived","Activate the material before recording opening stock.")
    quantity=units(body.quantity,body.unit,mat["stock_unit"])
    price=body.unit_cost/convert(Decimal(1),body.unit,mat["stock_unit"])
    if price>=Decimal("100000000") or price!=price.quantize(Decimal(".0001")):
        fail(422,"inventory_unit_cost","The converted unit cost must fit four decimal places.")
    lot=create_lot(db,{**scope,**body.model_dump(),"price":price,"total":quantity,"accepted":quantity,
                      "actor":actor.user_id})
    result={"lot_id":lot}
    record(db,meta,lot,result,entity="material_lot")
    db.commit()
    return result


@router.get("/lots")
def lots(data=Depends(tenant)):
    db,scope=data
    return decimal_json([dict(row) for row in run(db,"""SELECT l.*,b.balance FROM material_lots l
        JOIN v_lot_balance b ON b.id=l.id WHERE l.shg_id=:shg ORDER BY l.id""",scope).mappings()])


@router.get("/lots/{lot_id}/movements")
def movements(lot_id:int,data=Depends(tenant)):
    db,scope=data
    require(db,"SELECT id FROM material_lots WHERE id=:lot AND shg_id=:shg",{**scope,"lot":lot_id})
    return decimal_json([dict(row) for row in run(db,"""SELECT * FROM inventory_movements
        WHERE lot_id=:lot AND shg_id=:shg ORDER BY id""",{**scope,"lot":lot_id}).mappings()])


@router.post("/lots/{lot_id}/adjustments",status_code=201)
def adjust(lot_id:int,body:Adjustment,key:Key,actor=Depends(coordinator),data=Depends(tenant)):
    db,scope=data
    prior,meta=replay(db,scope,actor,"inventory.adjustment",key,[lot_id,body.model_dump(mode="json")])
    if prior:
        return prior["response"]
    params={**scope,"lot":lot_id}
    lot=require(db,"SELECT * FROM material_lots WHERE id=:lot AND shg_id=:shg",params)
    mat=material(db,scope,lot["material_id"],lock=True)
    lot=require(db,"SELECT * FROM material_lots WHERE id=:lot AND shg_id=:shg FOR UPDATE",params)
    if lot["status"]!="verified":
        fail(409,"lot_unverified","Only verified lots can be corrected.")
    delta=units(body.quantity,body.unit,mat["stock_unit"])
    if body.direction!="increase":
        delta=-delta
    free=run(db,"""SELECT balance-coalesce((SELECT sum(c.remaining) FROM v_lot_claim_balance c
        JOIN material_reservations r ON r.id=c.reservation_id WHERE c.lot_id=:lot AND r.status='active'),0)
        FROM v_lot_balance WHERE id=:lot""",params).scalar_one()
    if delta<0 and free+delta<0:
        fail(409,"stock_committed","The correction would remove stock needed by existing claims.")
    move=run(db,"""INSERT INTO inventory_movements(shg_id,lot_id,type,qty_delta,reason,created_by)
        VALUES(:shg,:lot,:kind,:delta,:reason,:actor) RETURNING id""",
        {**params,"kind":"waste" if body.direction=="damage" else "adjust","delta":delta,
         "reason":body.reason,"actor":actor.user_id}).scalar_one()
    result={"id":move}
    record(db,meta,move,result,entity="inventory_movement")
    db.commit()
    return result


def balance_for(db,scope,material_id,location_id,needed_at,required):
    params={**scope,"material":material_id,"location":location_id}
    rows=run(db,"""SELECT l.location_id AS location,
        CASE WHEN l.status='verified' AND l.quality_status IN ('pending','rejected') THEN 'received' ELSE l.status END AS status,
        l.available_at,l.expires_at,CASE WHEN l.status='expected' THEN l.qty_expected ELSE b.balance END AS balance,
        coalesce((SELECT sum(c.remaining) FROM v_lot_claim_balance c JOIN material_reservations r
            ON r.id=c.reservation_id WHERE c.lot_id=l.id AND r.status='active'),0) AS reserved
        FROM material_lots l JOIN v_lot_balance b ON b.id=l.id
        WHERE l.material_id=:material AND l.location_id=:location AND l.shg_id=:shg
        UNION ALL
        SELECT p.location_id,'expected',p.expected_at,NULL,
        p.quantity-coalesce((SELECT sum(received_quantity+rejected_quantity)
            FROM procurement_receipts r WHERE r.purchase_line_id=p.id),0),0
        FROM procurement_lines p WHERE p.material_id=:material AND p.location_id=:location
            AND p.shg_id=:shg AND p.expected_at IS NOT NULL""",params).mappings()
    result=availability([LotBalance(**row) for row in rows],location=location_id,
                        needed_at=needed_at,required=required)
    unlocated=run(db,"""SELECT coalesce(sum(greatest(r.remaining-coalesce((SELECT sum(remaining)
        FROM v_lot_claim_balance WHERE reservation_id=r.id),0),0)),0)
        FROM v_reservation_balance r WHERE material_id=:material AND status='active' AND needed_from<=:need""",
        {**params,"need":needed_at}).scalar_one()
    if unlocated and result["status"]=="OK":
        result["status"]="UNPLACED_RESERVATIONS"
    return {**result,"unplaced_reservations":unlocated}


@router.post("/availability")
def check_availability(body:Demand,data=Depends(tenant)):
    db,scope=data
    mat=material(db,scope,body.material_id)
    location(db,scope,body.location_id)
    try:
        required=convert(body.quantity,body.unit,mat["stock_unit"])
    except ValueError as exc:
        fail(422,"inventory_units",str(exc))
    result=balance_for(db,scope,body.material_id,body.location_id,body.needed_at,required)
    return decimal_json({**result,"unit":mat["stock_unit"]})


@router.post("/availability/profile/{version_id}")
def profile_availability(version_id:int,body:ProfileDemand,data=Depends(tenant)):
    db,scope=data
    location(db,scope,body.location_id)
    profile=stored_profile(db,{**scope,"version":version_id})
    if profile["status"]!="published":
        fail(409,"profile_not_published","Publish the manufacturing profile first.")
    quote=calculated(profile,body.output,Decimal(0))
    if quote["status"]=="INSUFFICIENT_DATA":
        return quote
    results=[]
    for requirement in quote["material_requirements"]:
        material_id=requirement["material_id"]
        mat=material(db,scope,material_id)
        try:
            required=convert(requirement["quantity"],requirement["unit"],mat["stock_unit"])
        except ValueError as exc:
            fail(422,"inventory_units",str(exc))
        results.append({"material_id":material_id,"quantity":required,"unit":mat["stock_unit"],
                        **balance_for(db,scope,material_id,body.location_id,body.needed_at,required)})
    return decimal_json({"planned_starts":quote["planned_starts"],"materials":results})


@router.get("/consumption-cost/{order_id}")
def consumption_cost(order_id:int,data=Depends(tenant)):
    db,scope=data
    require(db,"SELECT id FROM orders WHERE id=:order AND shg_id=:shg",{**scope,"order":order_id})
    rows=run(db,"""SELECT l.material_id,m.stock_unit,-sum(v.qty_delta) AS quantity,
        CASE WHEN bool_and(l.unit_cost IS NOT NULL) THEN -sum(v.qty_delta*l.unit_cost) END AS cost
        FROM inventory_movements v
        JOIN material_reservations r ON r.id=v.reservation_id AND r.shg_id=v.shg_id
        JOIN material_lots l ON l.id=v.lot_id AND l.shg_id=v.shg_id
        JOIN materials m ON m.id=l.material_id AND m.shg_id=l.shg_id
        WHERE r.order_id=:order AND v.shg_id=:shg AND v.type IN ('consume','waste','reversal')
        GROUP BY l.material_id,m.stock_unit ORDER BY l.material_id""",{**scope,"order":order_id}).mappings()
    return decimal_json([dict(row) for row in rows])


@router.post("/procurement-estimate")
def estimate(body:PackEstimate,_data=Depends(tenant)):
    try:
        quantity=purchase_quantity(body.shortage,body.pack,body.minimum,whole_packs=body.whole_packs)
    except ValueError as exc:
        fail(422,"invalid_pack_rule",str(exc))
    return {"quantity":str(quantity)}


@router.get("/finished-goods")
def finished_goods(location_id:int,needed_at:AwareDatetime,data=Depends(tenant)):
    db,scope=data
    location(db,scope,location_id)
    rows=run(db,"SELECT * FROM yf25_finished_available(:location,:needed)",
             {"location":location_id,"needed":needed_at}).mappings()
    return decimal_json([dict(row) for row in rows])

class Release(Input):
    reservation_id: int
    quantity: Quantity
    unit: Name
    reason: Name


@router.post("/lots/{lot_id}/release",status_code=201)
def release(lot_id:int,body:Release,key:Key,actor=Depends(coordinator),data=Depends(tenant)):
    db,scope=data
    prior,meta=replay(db,scope,actor,"inventory.claim_release",key,[lot_id,body.model_dump(mode="json")])
    if prior:
        return prior["response"]
    lot=require(db,"SELECT material_id FROM material_lots WHERE id=:lot AND shg_id=:shg",{**scope,"lot":lot_id})
    mat=material(db,scope,lot["material_id"])
    claim=require(db,"""SELECT remaining FROM v_lot_claim_balance WHERE reservation_id=:reservation
        AND lot_id=:lot AND shg_id=:shg""",{**scope,"reservation":body.reservation_id,"lot":lot_id})
    quantity=units(body.quantity,body.unit,mat["stock_unit"])
    if quantity>claim["remaining"]:
        fail(409,"release_exceeds_claim","The release exceeds the remaining claim.")
    try:
        activity=run(db,"SELECT yf25_release_claim(:reservation,:lot,:qty,:key,:reason)",
                     {"reservation":body.reservation_id,"lot":lot_id,"qty":quantity,
                      "key":f"release:{actor.user_id}:{key}","reason":body.reason}).scalar_one()
    except DBAPIError as exc:
        if exc.orig.sqlstate in {"23514","23503","P2501"}:
            fail(409,"claim_changed","The lot claim is no longer available for release.")
        raise
    result={"id":activity}
    record(db,meta,activity,result,entity="material_lot_activity")
    db.commit()
    return result
