"""Scoped product setup and immutable, auditable manufacturing versions."""

from decimal import Decimal

from fastapi import APIRouter, Depends
from fastapi.encoders import jsonable_encoder
from pydantic import model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from backend_pg.api.orders import Key
from backend_pg.api.prototype import coordinator, fail, tenant
from backend_pg.engines.manufacturing import convert, estimate
from backend_pg.schemas.manufacturing import Category, Name, Product, Profile, Publish, QuoteRequest, State, UpdateProfile, Variant
from backend_pg.services.operations import record as record_operation, replay

router = APIRouter(prefix="/catalog")


def run(db, sql, params):
    return db.execute(text(sql),params)


def audited(db, params, action, entity, record_id):
    run(db, """INSERT INTO audit_events(shg_id,actor_id,action,entity_type,entity_id)
        VALUES(:shg,yf20_transaction_actor(),:action,:entity,:record_id)""",
        {**params,"action":action,"entity":entity,"record_id":record_id})


def product_row(db, params):
    row = run(db,"SELECT * FROM products WHERE id=:product AND shg_id=:shg",params).mappings().one_or_none()
    if row is None:
        fail(404,"product_not_found","Product not found.")
    return dict(row)


@router.get("/products")
def products(data=Depends(tenant)):
    db,scope=data
    return [dict(row) for row in run(db,"SELECT * FROM products WHERE shg_id=:shg ORDER BY name,id",scope).mappings()]


@router.get("/categories")
def categories(data=Depends(tenant)):
    db,scope=data
    return run(db,"SELECT DISTINCT category FROM products WHERE shg_id=:shg AND category IS NOT NULL ORDER BY category",
               scope).scalars().all()


@router.put("/categories/{category}")
def rename_category(category:str,body:Category,data=Depends(tenant)):
    db,scope=data
    ids=run(db,"""UPDATE products SET category=:name WHERE shg_id=:shg AND category=:category RETURNING id""",
            {**scope,"category":category,"name":body.name}).scalars().all()
    if not ids:
        fail(404,"category_not_found","Category not found.")
    for product_id in ids:
        audited(db,scope,"catalog.category_renamed","product",product_id)
    db.commit()
    return {"name":body.name,"updated_products":len(ids)}


@router.post("/products",status_code=201)
def create_product(body:Product,data=Depends(tenant)):
    db,scope=data
    record=run(db,"""INSERT INTO products(shg_id,name,category,description)
        VALUES(:shg,:name,:category,:description) RETURNING id""",{**scope,**body.model_dump()}).scalar_one()
    result=product_row(db,{**scope,"product":record})
    audited(db,scope,"catalog.product_created","product",record)
    db.commit()
    return result


@router.get("/products/{product_id}")
def product(product_id:int,data=Depends(tenant)):
    db,scope=data
    params={**scope,"product":product_id}
    result=product_row(db,params)
    result["variants"]=[dict(row) for row in run(db,"""SELECT * FROM product_variants
        WHERE product_id=:product AND shg_id=:shg ORDER BY id""",params).mappings()]
    return result


@router.put("/products/{product_id}")
def update_product(product_id:int,body:Product,data=Depends(tenant)):
    db,scope=data
    params={**scope,"product":product_id,**body.model_dump()}
    updated=run(db,"""UPDATE products SET name=:name,category=:category,description=:description
        WHERE id=:product AND shg_id=:shg RETURNING id""",params).scalar_one_or_none()
    if updated is None:
        fail(404,"product_not_found","Product not found.")
    result=product_row(db,params)
    audited(db,scope,"catalog.product_updated","product",product_id)
    db.commit()
    return result


@router.put("/products/{product_id}/status")
def product_status(product_id:int,body:State,data=Depends(tenant)):
    db,scope=data
    params={**scope,"product":product_id,"active":body.active}
    updated=run(db,"""UPDATE products SET archived_at=CASE WHEN :active THEN NULL ELSE coalesce(archived_at,now()) END
        WHERE id=:product AND shg_id=:shg RETURNING id""",params).scalar_one_or_none()
    if updated is None:
        fail(404,"product_not_found","Product not found.")
    result=product_row(db,params)
    audited(db,scope,"catalog.product_status","product",product_id)
    db.commit()
    return result


def variant_row(db,params):
    row=run(db,"""SELECT a.*,p.archived_at FROM product_variants a JOIN products p ON p.id=a.product_id
        WHERE a.id=:variant AND a.product_id=:product AND a.shg_id=:shg""",params).mappings().one_or_none()
    if row is None:
        fail(404,"variant_not_found","Variant not found for this product.")
    return dict(row)


def insert_variant(db, scope, product_id, body):
    params={**scope,"product":product_id,"name":body.name,"sku":body.sku,"attributes":body.model_dump_json(include={"attributes"})}
    if product_row(db,params)["archived_at"] is not None:
        fail(409,"product_inactive","Activate this product first.")
    try:
        record=run(db,"""INSERT INTO product_variants(shg_id,product_id,variant_name,sku,attributes)
            VALUES(:shg,:product,:name,:sku,CAST(:attributes AS jsonb)->'attributes') RETURNING id""",params).scalar_one()
    except IntegrityError as exc:
        if exc.orig.sqlstate=="23505":
            fail(409,"variant_conflict","That SKU is already in use.")
        raise
    result=variant_row(db,{**params,"variant":record})
    audited(db,scope,"catalog.variant_created","product_variant",record)
    return result


@router.post("/products/{product_id}/variants",status_code=201)
def create_variant(product_id:int,body:Variant,data=Depends(tenant)):
    db,scope=data
    result=insert_variant(db,scope,product_id,body)
    db.commit()
    return result


@router.put("/products/{product_id}/variants/{variant_id}")
def update_variant(product_id:int,variant_id:int,body:Variant,data=Depends(tenant)):
    db,scope=data
    params={**scope,"product":product_id,"variant":variant_id,"name":body.name,"sku":body.sku,
            "attributes":body.model_dump_json(include={"attributes"})}
    try:
        updated=run(db,"""UPDATE product_variants SET variant_name=:name,sku=:sku,
            attributes=CAST(:attributes AS jsonb)->'attributes'
            WHERE id=:variant AND product_id=:product AND shg_id=:shg RETURNING id""",params).scalar_one_or_none()
    except IntegrityError as exc:
        if exc.orig.sqlstate=="23505":
            fail(409,"variant_conflict","That SKU is already in use.")
        raise
    if updated is None:
        fail(404,"variant_not_found","Variant not found for this product.")
    result=variant_row(db,params)
    audited(db,scope,"catalog.variant_updated","product_variant",variant_id)
    db.commit()
    return result


@router.put("/products/{product_id}/variants/{variant_id}/status")
def variant_status(product_id:int,variant_id:int,body:State,data=Depends(tenant)):
    db,scope=data
    params={**scope,"product":product_id,"variant":variant_id,"active":body.active}
    updated=run(db,"""UPDATE product_variants SET is_active=:active WHERE id=:variant
        AND product_id=:product AND shg_id=:shg RETURNING id""",params).scalar_one_or_none()
    if updated is None:
        fail(404,"variant_not_found","Variant not found for this product.")
    result=variant_row(db,params)
    audited(db,scope,"catalog.variant_status","product_variant",variant_id)
    db.commit()
    return result


def profile_params(body):
    return {**body.model_dump(exclude={"bom","stages","quality","planning"}),"planning":body.planning.model_dump_json()}


def replace_components(db,params,body):
    for line in body.bom:
        unit=run(db,"SELECT stock_unit FROM materials WHERE id=:material_id AND shg_id=:shg AND archived_at IS NULL",
                 {**params,"material_id":line.material_id}).scalar_one_or_none()
        if unit is None:
            fail(422,"invalid_material","Choose an available material from your catalogue.")
        try:
            convert(line.quantity,line.unit,unit)
        except ValueError as exc:
            fail(422,"incompatible_units",str(exc))
        run(db,"""INSERT INTO bom_items(shg_id,product_version_id,material_id,qty_per_basis,basis,waste_factor,
            unit_cost,waste_basis,input_unit,cost_unit)
            VALUES(:shg,:version,:material_id,:quantity,:basis,:wastage,:unit_cost,:waste_basis,:unit,:cost_unit)""",
            {**params,**line.model_dump(),"cost_unit":unit})
    stages={}
    for seq,stage in enumerate(body.stages,1):
        stages[seq]=run(db,"""INSERT INTO product_tasks(product_version_id,name,seq,predecessor_id,kind,
            duration_basis,setup_hours,hours_per_unit,hours_per_batch,fixed_duration_hours,min_lag_hours,
            required_skill,is_final,proposed_pay,equipment_requirement)
            VALUES(:version,:name,:seq,:predecessor_id,:kind,:duration_basis,:setup_hours,
                :per_unit,:per_batch,:fixed,:min_lag_hours,:required_skill,:final,CAST(:pay AS jsonb),:equipment_requirement)
            RETURNING id""",{**params,**stage.model_dump(exclude={"pay"}),"seq":seq,
                "predecessor_id":stages.get(stage.predecessor),"final":seq==len(body.stages),
                "pay":stage.pay.model_dump_json() if stage.pay else None,
                **{basis:stage.hours if stage.duration_basis==basis else None for basis in ("per_unit","per_batch","fixed")}}).scalar_one()
    for check in body.quality:
        run(db,"""INSERT INTO quality_checks(product_version_id,name,rule_text,rework_task_id)
           VALUES(:version,:name,:rule,:rework)""",{**params,**check.model_dump(),"rework":stages.get(check.rework_stage)})


def stored_profile(db,params,*,lock=False):
    row=run(db,"SELECT * FROM product_versions WHERE id=:version AND shg_id=:shg"+(" FOR UPDATE" if lock else ""),
            params).mappings().one_or_none()
    if row is None:
        fail(404,"profile_not_found","Manufacturing profile not found.")
    result=dict(row)
    for key,query in (
        ("bom","SELECT * FROM bom_items WHERE product_version_id=:version ORDER BY id"),
        ("stages","SELECT * FROM product_tasks WHERE product_version_id=:version ORDER BY seq"),
        ("quality","SELECT * FROM quality_checks WHERE product_version_id=:version ORDER BY id"),
    ):
        result[key]=[dict(item) for item in run(db,query,params).mappings()]
    return result


@router.get("/products/{product_id}/variants/{variant_id}/profiles")
def profiles(product_id:int,variant_id:int,data=Depends(tenant)):
    db,scope=data
    params={**scope,"product":product_id,"variant":variant_id}
    variant_row(db,params)
    return [dict(row) for row in run(db,"""SELECT id,version_no,status,draft_revision,finished_unit,published_at
        FROM product_versions WHERE variant_id=:variant AND shg_id=:shg ORDER BY version_no""",params).mappings()]


def insert_profile(db,scope,product_id,variant_id,body):
    params={**scope,"product":product_id,"variant":variant_id,**profile_params(body)}
    variant=variant_row(db,params)
    if not variant["is_active"] or variant["archived_at"] is not None:
        fail(409,"variant_inactive","Activate the product and variant before creating a profile.")
    run(db,"SELECT id FROM product_variants WHERE id=:variant AND shg_id=:shg FOR UPDATE",params)
    record=run(db,"""INSERT INTO product_versions(shg_id,product_id,variant_id,version_no,finished_unit,batch_size,
        packaging_per_unit,overhead_per_unit,overhead_per_order,pricing_method,target_margin,planning,change_note)
        SELECT :shg,:product,:variant,coalesce(max(version_no),0)+1,:finished_unit,:batch_size,
            :packaging,:variable_overhead,:fixed_overhead,:pricing_method,:target,CAST(:planning AS jsonb),:change_note
        FROM product_versions WHERE variant_id=:variant AND shg_id=:shg RETURNING id""",params).scalar_one()
    params["version"]=record
    replace_components(db,params,body)
    result=stored_profile(db,params)
    audited(db,scope,"catalog.profile_created","product_version",record)
    return result


@router.post("/products/{product_id}/variants/{variant_id}/profiles",status_code=201)
def create_profile(product_id:int,variant_id:int,body:Profile,data=Depends(tenant)):
    db,scope=data
    result=insert_profile(db,scope,product_id,variant_id,body)
    db.commit()
    return result


@router.get("/profiles/{version_id}")
def get_profile(version_id:int,data=Depends(tenant)):
    db,scope=data
    return stored_profile(db,{**scope,"version":version_id})


def check_draft(row,revision):
    if row["status"]!="draft" or row["planning"] is None or row["draft_revision"]!=revision:
        fail(409,"profile_not_editable","Load the current B3 draft or create a new profile version.")


@router.put("/profiles/{version_id}")
def update_profile(version_id:int,body:UpdateProfile,data=Depends(tenant)):
    db,scope=data
    params={**scope,"version":version_id,**profile_params(body)}
    check_draft(stored_profile(db,params,lock=True),body.revision)
    run(db,"""UPDATE product_versions SET finished_unit=:finished_unit,batch_size=:batch_size,
        packaging_per_unit=:packaging,overhead_per_unit=:variable_overhead,overhead_per_order=:fixed_overhead,
        pricing_method=:pricing_method,target_margin=:target,planning=CAST(:planning AS jsonb),
        change_note=:change_note,draft_revision=draft_revision+1 WHERE id=:version AND shg_id=:shg""",params)
    run(db,"DELETE FROM quality_checks WHERE product_version_id=:version",params)
    run(db,"DELETE FROM product_tasks WHERE product_version_id=:version",params)
    run(db,"DELETE FROM bom_items WHERE product_version_id=:version",params)
    replace_components(db,params,body)
    result=stored_profile(db,params)
    audited(db,scope,"catalog.profile_updated","product_version",version_id)
    db.commit()
    return result


def calculated(row,output,offered):
    planning=row["planning"]
    if planning is None:
        return {"status":"INSUFFICIENT_DATA","missing":["B3 planning inputs"]}
    configuration={**planning,**{key:Decimal(planning[key]) for key in
        ("planning_yield","first_pass_yield","rework_recovery","rework_cost_per_failure","delivery","fee")},
        "batch_size":row["batch_size"],"packaging":row["packaging_per_unit"],"variable_overhead":row["overhead_per_unit"],
        "fixed_overhead":row["overhead_per_order"],"target":row["target_margin"],"pricing_method":row["pricing_method"]}
    bom=[{"material_id":line["material_id"],"quantity":line["qty_per_basis"],"basis":line["basis"],
        "wastage":line["waste_factor"],"waste_basis":line["waste_basis"],"unit":line["input_unit"],
        "cost_unit":line["cost_unit"],"unit_cost":line["unit_cost"]} for line in row["bom"]]
    stages=[]
    for task in row["stages"]:
        pay=task["proposed_pay"] or {}
        stages.append({"kind":task["kind"],"duration_basis":task["duration_basis"],"setup_hours":task["setup_hours"],
            "hours":task[{"per_unit":"hours_per_unit","per_batch":"hours_per_batch","fixed":"fixed_duration_hours"}[task["duration_basis"]]],
            "pay_basis":pay.get("basis"),"rate":Decimal(pay["rate"]) if pay else None,
            "paid_days":pay.get("paid_days"),"piece_basis":pay.get("piece_basis")})
    try:
        return estimate(configuration,bom,stages,output,offered)
    except ValueError as exc:
        fail(422,"invalid_manufacturing_inputs",str(exc))


@router.post("/profiles/{version_id}/quote")
def quote_profile(version_id:int,body:QuoteRequest,data=Depends(tenant)):
    db,scope=data
    result=calculated(stored_profile(db,{**scope,"version":version_id}),body.output,body.offered)
    return jsonable_encoder(result,custom_encoder={Decimal:str})


def missing_for_publication(row):
    evaluation=calculated(row,1,Decimal(0))
    missing=list(evaluation.get("missing",[]))
    if not row["quality"]:
        missing.append("quality")
    if not any(stage["kind"]=="active" for stage in row["stages"]):
        missing.append("active_stage")
    return missing


@router.get("/profiles/{version_id}/validation")
def validate_profile(version_id:int,data=Depends(tenant)):
    db,scope=data
    row=stored_profile(db,{**scope,"version":version_id})
    missing=missing_for_publication(row)
    return {"ready":not missing,"missing":missing,"revision":row["draft_revision"]}


def publish(db,scope,version_id,revision):
    params={**scope,"version":version_id}
    row=stored_profile(db,params,lock=True)
    check_draft(row,revision)
    variant=variant_row(db,{**scope,"product":row["product_id"],"variant":row["variant_id"]})
    if not variant["is_active"] or variant["archived_at"] is not None:
        fail(409,"variant_inactive","Activate the product and variant before publishing.")
    if missing_for_publication(row):
        fail(422,"profile_incomplete","Publishing requires complete inputs, an active stage and a quality check.")
    run(db,"""UPDATE product_versions SET status='published',published_at=now(),published_by=yf20_transaction_actor()
        WHERE id=:version AND shg_id=:shg""",params)
    result=stored_profile(db,params)
    audited(db,scope,"catalog.profile_published","product_version",version_id)
    return result


@router.post("/profiles/{version_id}/publish")
def publish_profile(version_id:int,body:Publish,data=Depends(tenant)):
    db,scope=data
    result=publish(db,scope,version_id,body.revision)
    db.commit()
    return result


class QuickRecipe(Profile):
    variant_name: Name

    @model_validator(mode="after")
    def check_supported_recipe(self):
        if len(self.stages) != 1 or self.stages[0].kind != "active":
            raise ValueError("This order workflow supports one active production stage.")
        pay = self.stages[0].pay
        if pay is None or pay.basis != "piece" or pay.piece_basis != "starts":
            raise ValueError("Enter a piece rate for each unit started.")
        return self


@router.post("/products/{product_id}/recipes",status_code=201)
def save_recipe(product_id: int, body: QuickRecipe, key: Key, actor=Depends(coordinator), data=Depends(tenant)):
    db, scope = data
    prior, metadata = replay(db, scope, actor, "catalog.recipe", key, [product_id, body.model_dump(mode="json")])
    if prior:
        return prior["response"]
    params = {**scope, "product": product_id, "name": body.variant_name}
    product = run(db, "SELECT archived_at FROM products WHERE id=:product AND shg_id=:shg FOR UPDATE", params).one_or_none()
    if product is None or product.archived_at is not None:
        fail(404,"product_inactive","Choose an active product from your group.")
    variants = list(run(db,"""SELECT id FROM product_variants WHERE product_id=:product AND shg_id=:shg
        AND lower(variant_name)=lower(:name) AND is_active ORDER BY id LIMIT 2""",params).scalars())
    if len(variants) > 1:
        fail(409,"recipe_variant_ambiguous","Choose a distinct name for this product size.")
    variant_id = variants[0] if variants else insert_variant(db, scope, product_id, Variant(name=body.variant_name))["id"]
    profile = Profile.model_validate(body.model_dump(exclude={"variant_name"}))
    draft = insert_profile(db, scope, product_id, variant_id, profile)
    published = publish(db, scope, draft["id"], draft["draft_revision"])
    result = {"version_id": published["id"]}
    record_operation(db,metadata,published["id"],result,entity="product_version")
    db.commit()
    return result
