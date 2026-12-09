"""Deterministic lot selection shared by commitment preview and future locked writes."""

from collections import defaultdict
from decimal import Decimal, ROUND_CEILING


def commitment_plan(quote, state):
    """Allocate each line against a shared pool, without writing inventory."""
    raw = defaultdict(list)
    held = defaultdict(Decimal)
    finished = defaultdict(list)
    for entry in state["stock"]:
        for claim in entry["claims"]:
            if claim["status"] == "active":
                held[claim["lot_id"]] += Decimal(claim["remaining"])
        for lot in entry["lots"]:
            raw[entry["material"]].append(lot)
    for lot in state["finished"]:
        finished[lot["product_version_id"]].append(lot)
    raw_remaining = {}
    finished_remaining = {}
    result = []
    shortages = []
    now, due = state["as_of"], state["deadline"]

    def take(pool, balances, amount, available):
        claims = []
        for lot in pool:
            lot_id = lot["id"]
            remaining = balances.setdefault(lot_id, available(lot))
            total = min(max(remaining, Decimal(0)), amount)
            if total:
                balances[lot_id] -= total
                amount -= total
                claims.append({"lot_id": lot_id, "quantity": str(total)})
            if not amount:
                break
        return claims, amount

    for line in quote["lines"]:
        version = line["product_version_id"]
        finished_lots = finished[version]
        finished_lots.sort(key=lambda lot:(lot["expires_at"] is None,lot["expires_at"],lot["id"]))
        claims, missing = take(finished_lots, finished_remaining, Decimal(line["finished_stock_units"]),
                               lambda lot: Decimal(lot["free"]))
        if missing:
            shortages.append({"item":line["id"],"kind":"finished","missing":str(missing)})
        entry={"item":line["id"],"finished":claims,"materials":[]}
        estimate=line["production_estimate"] or {}
        for demand in estimate.get("material_requirements",[]):
            material=demand["material_id"]
            eligible=[lot for lot in raw[material] if lot["status"]=="verified"
                      and lot["quality_status"] in {None,"accepted"} and lot["available_at"]<=now
                      and (lot["expires_at"] is None or lot["expires_at"]>due)]
            eligible.sort(key=lambda lot:(lot["expires_at"] is None,lot["expires_at"],lot["id"]))
            quantity=Decimal(demand["quantity"]).quantize(Decimal(".0001"),rounding=ROUND_CEILING)
            lots,missing=take(eligible,raw_remaining,quantity,
                              lambda lot:Decimal(lot["balance"])-held[lot["id"]])
            if missing:
                shortages.append({"item":line["id"],"kind":"material","material_id":material,"missing":str(missing)})
            entry["materials"].append({"material_id":material,"unit":demand["unit"],"lots":lots})
        result.append(entry)
    return {"items":result,"shortages":shortages}
