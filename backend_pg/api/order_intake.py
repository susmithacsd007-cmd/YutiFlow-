"""Coordinator-only order extraction and read-only planning preview."""

from decimal import Decimal, ROUND_CEILING
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import AwareDatetime, Field, StringConstraints
from sqlalchemy import text

from backend_pg.api import planned_orders, workflow
from backend_pg.api.inventory import decimal_json
from backend_pg.api.prototype import coordinator, fail, tenant
from backend_pg.schemas.onboarding import Language
from backend_pg.services.order_evaluation import assess
from backend_pg.services.order_intake import suggest


router = APIRouter(prefix="/order-intake")


class Source(planned_orders.Input):
    transcript: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=3000)]
    language: Language = "en"


class Preview(planned_orders.Input):
    deadline: AwareDatetime
    stock_location_id: int
    items: list[planned_orders.Line] = Field(min_length=1, max_length=1)


@router.post("/suggest")
def suggestions(body: Source, request: Request, actor=Depends(coordinator), data=Depends(tenant)):
    address = request.client.host if request.client else "unknown"
    if not request.app.state.order_intake_limits.allow(address, str(actor.user_id)):
        fail(429, "order_intake_limit", "Too many order requests. Try again shortly.")
    catalogue = [{key: row[key] for key in ("product", "variant", "version_id", "finished_unit")}
                 for row in workflow.options(data)["catalogue"]]
    result = suggest(body.transcript, body.language, catalogue)
    if result is None:
        fail(503, "order_assistant_unavailable", "Could not prepare the order with Yukti AI. Try again or fill in the order below.")
    return result


@router.post("/preview")
def preview(body: Preview, data=Depends(tenant)):
    db, scope = data
    first, _ = planned_orders.draft_values(db, scope, body)
    lines = [{"id": 1, "product_version_id": first["version"], "quantity": first["quantity"],
              "offered_unit_price": first["price"]}]
    quote = planned_orders.estimate_lines(db, scope, body.stock_location_id, body.deadline, lines)
    evaluation = assess(db, scope, {"planning_location_id": body.stock_location_id,
                                   "due_at": body.deadline, "current_version": 0}, quote, 0)
    names = {row.id: (row.name, row.stock_unit) for row in db.execute(text(
        "SELECT id,name,stock_unit FROM materials WHERE shg_id=:shg AND id=ANY(:materials)"),
        {**scope, "materials": [item["material_id"] for item in evaluation["material_requirements"]]})}
    stock = []
    for entry in evaluation["material_requirements"]:
        name, unit = names[entry["material_id"]]
        valid = entry["now"]["status"] == "OK" and entry["by_deadline"]["status"] == "OK"
        available = Decimal(entry["verified_through_deadline"]) if valid else None
        required = Decimal(entry["required"]).quantize(Decimal(".0001"), rounding=ROUND_CEILING)
        stock.append({"name": name, "unit": unit, "required": required, "available": available,
                      "remaining": max(Decimal(0), available - required) if valid else None,
                      "shortage": max(Decimal(0), required - available) if valid else None})
    estimates = [line["production_estimate"] for line in quote["lines"]]
    if any(line["shortage"] for line in stock):
        stock_status = "Stock shortage"
    elif any(line["available"] is None for line in stock) or any(issue.endswith(".pricing") for issue in evaluation["missing"]):
        stock_status = "Stock availability needs verification"
    else:
        stock_status = "Enough verified stock"
    complete_cost = all(plan and plan["status"] == "ESTIMATE" and line["finished_goods_cost_known"]
                        for plan, line in zip(estimates, quote["lines"]))
    return decimal_json({"revenue": quote["agreed_value"],
                         "cost": sum(Decimal(plan["total_cost"]) + Decimal(plan["fees"]) for plan in estimates) if complete_cost else None,
                         "profit": sum(Decimal(plan["profit"]) for plan in estimates) if complete_cost else None,
                         "verdict": evaluation["verdict"], "missing": evaluation["missing"],
                         "binding": evaluation["binding"], "stock_status": stock_status, "stock": stock})
