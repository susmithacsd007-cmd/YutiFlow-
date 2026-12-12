"""Coordinator-recorded profits and losses for completed orders."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import Field

from backend_pg.api.inventory import decimal_json
from backend_pg.api.orders import Key
from backend_pg.api.planned_orders import Input, header, run
from backend_pg.api.prototype import coordinator, fail, tenant
from backend_pg.services.operations import record, replay


router = APIRouter()
Money = Annotated[Decimal, Field(ge=0, max_digits=16, decimal_places=2)]


class Actuals(Input):
    revision: Annotated[int, Field(strict=True, ge=0)]
    completed_on: date
    revenue: Money
    costs: Money
    reviewed: Literal[True]


def latest(db, params):
    row = run(db, """SELECT revision,completed_on,revenue,costs,revenue-costs AS profit
        FROM order_actuals WHERE shg_id=:shg AND order_id=:id ORDER BY revision DESC LIMIT 1""",
              params).mappings().one_or_none()
    return decimal_json(dict(row)) if row else None


def eligible(db, order):
    if order["status"] in {"closed", "delivered"}:
        return True
    if order["status"] not in {"confirmed", "in_production", "ready"}:
        return False
    return run(db, "SELECT coalesce(bool_and(accepted >= planned),false) FROM yf34_item_progress(:id)",
               {"id": order["id"]}).scalar_one()


@router.get("/planned-orders/{order_id}/actuals")
def actuals(order_id: int, data=Depends(tenant)):
    db, scope = data
    params = {**scope, "id": order_id}
    order = header(db, params)
    return {"record": latest(db, params), "eligible": eligible(db, order)}


@router.put("/planned-orders/{order_id}/actuals")
def save_actuals(order_id: int, body: Actuals, key: Key, actor=Depends(coordinator), data=Depends(tenant)):
    db, scope = data
    params = {**scope, "id": order_id}
    prior, metadata = replay(db, scope, actor, "order.actuals", key, [order_id, body.model_dump(mode="json")])
    if prior:
        return prior["response"]
    order = header(db, params, lock=True)
    if not eligible(db, order):
        fail(409, "order_not_complete", "Finish and inspect the order before recording final amounts.")
    previous = latest(db, params)
    if body.revision != (previous["revision"] if previous else 0):
        fail(409, "order_actuals_changed", "Reload the final amounts before making a correction.")
    dates = run(db, """SELECT (CAST(:confirmed AS timestamptz) AT TIME ZONE timezone)::date AS confirmed,
        (now() AT TIME ZONE timezone)::date AS today FROM shgs WHERE id=:shg""",
                {**params, "confirmed": order["confirmed_at"]}).mappings().one()
    if not dates["confirmed"] <= body.completed_on <= dates["today"]:
        fail(422, "invalid_completion_date", "Choose a completion date from order confirmation through today.")
    run(db, """INSERT INTO order_actuals(shg_id,order_id,revision,completed_on,revenue,costs,recorded_by)
        VALUES(:shg,:id,:revision,:completed_on,:revenue,:costs,:actor)""",
        {**params, **body.model_dump(exclude={"reviewed"}), "revision": body.revision+1, "actor": actor.user_id})
    result = {"record": latest(db, params), "eligible": True}
    record(db, metadata, order_id, result)
    db.commit()
    return result


@router.get("/workflow/order-profit")
def monthly_profit(month: Annotated[str | None, Query(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")] = None,
                   data=Depends(tenant)):
    db, scope = data
    if month:
        try:
            start = date.fromisoformat(month + "-01")
        except ValueError:
            fail(422, "invalid_report_month", "Choose a valid report month.")
    else:
        start = run(db, "SELECT date_trunc('month',now() AT TIME ZONE timezone)::date FROM shgs WHERE id=:shg",
                    scope).scalar_one()
    totals = run(db, """SELECT count(*) AS orders,coalesce(sum(revenue),0) AS revenue,
        coalesce(sum(costs),0) AS costs,coalesce(sum(revenue-costs),0) AS profit
        FROM (SELECT DISTINCT ON (order_id) order_id,completed_on,revenue,costs
              FROM order_actuals WHERE shg_id=:shg ORDER BY order_id, revision DESC) current_actuals
        WHERE completed_on>=:start AND completed_on<CAST(:start AS date)+interval '1 month'""",
                 {**scope, "start": start}).mappings().one()
    return decimal_json({"month": start.isoformat()[:7], **totals})
