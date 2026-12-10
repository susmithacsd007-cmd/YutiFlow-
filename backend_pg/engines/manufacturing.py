"""Deterministic B3 estimates. Expected yield is informational only."""

from decimal import Decimal, ROUND_CEILING

from backend_pg.engines.pricing import nonnegative

D = Decimal
CENT = D(".01")

# Base dimensions and exact powers of ten. Matching custom units are identity conversions.
UNITS = {
    "mg": ("mass", D(".001")), "g": ("mass", D(1)), "kg": ("mass", D(1000)),
    "ml": ("volume", D(1)), "l": ("volume", D(1000)),
    "mm": ("length", D(".001")), "cm": ("length", D(".01")), "m": ("length", D(1)),
}


def convert(quantity, source, target):
    nonnegative(quantity)
    if not source or not target:
        raise ValueError("Source and target units are required.")
    source, target = source.strip().casefold(), target.strip().casefold()
    if source == target and source:
        return quantity
    if source not in UNITS or target not in UNITS or UNITS[source][0] != UNITS[target][0]:
        raise ValueError("Measurement units are incompatible.")
    return quantity * UNITS[source][1] / UNITS[target][1]


def rate(value):
    nonnegative(value)
    if value > 1:
        raise ValueError("Fraction must be between zero and one.")
    return value


def ceil_count(value):
    return int(value.to_integral_value(rounding=ROUND_CEILING))


def expected_yield(first_pass, recovery):
    return rate(first_pass) + (1-first_pass)*rate(recovery)


def starts(output, planning_yield):
    if type(output) is not int or output < 1 or rate(planning_yield) == 0:
        raise ValueError("Positive whole output and conservative yield are required.")
    return ceil_count(D(output)/planning_yield)


def material_quantity(quantity, multiplier, waste_basis, wastage):
    net = nonnegative(quantity)*multiplier
    if quantity == 0 or multiplier <= 0:
        raise ValueError("BOM quantity and basis multiplier must be positive.")
    nonnegative(wastage)
    if waste_basis == "gross" and wastage < 1:
        return net/(1-wastage)
    if waste_basis == "net":
        return net*(1+wastage)
    raise ValueError("Declare gross loss below 1 or net addition.")


def fair_price(total, output, fee, method, target, offered):
    nonnegative(total)
    rate(fee)
    nonnegative(target)
    nonnegative(offered)
    if type(output) is not int or output <= 0 or fee >= 1:
        raise ValueError("Positive output and fees below one are required.")
    break_even = total/output
    if method == "margin" and rate(target)+fee < 1:
        target_price = break_even/(1-target-fee)
    elif method == "markup":
        target_price = break_even*(1+target)/(1-fee)
    else:
        raise ValueError("Invalid pricing method or margin plus fee.")
    floor = (break_even/(1-fee)).quantize(CENT, rounding=ROUND_CEILING)
    revenue = offered*output
    fees = revenue*fee
    profit = revenue-fees-total
    return {"break_even":break_even,"minimum_price":floor,
            "target_price":target_price.quantize(CENT,rounding=ROUND_CEILING),
            "offered_price":offered,"revenue":revenue,"fees":fees,"profit":profit,
            "margin":profit/revenue if revenue else None,"below_floor":offered<floor}


def stage_earnings(rate, basis, piece_basis, starts, output, hours, batches, days):
    multiplier = {"piece": starts if piece_basis == "starts" else output,
                  "hour": hours, "batch": batches, "task": 1, "daily": days}[basis]
    return nonnegative(rate) * multiplier


def estimate(profile, bom, tasks, output, offered):
    required = ("planning_yield","first_pass_yield","rework_recovery","rework_cost_per_failure",
                "fixed_overhead","variable_overhead","packaging","delivery","fee","pricing_method","target")
    missing = [key for key in required if profile.get(key) is None]
    if not bom:
        missing.append("bom")
    if not tasks:
        missing.append("tasks")
    if offered is None:
        missing.append("offered_price")
    if output is None:
        missing.append("saleable_output")
    if any(x.get("basis")=="batch" for x in bom) or any(
        x.get("duration_basis")=="per_batch" or x.get("pay_basis")=="batch" for x in tasks
    ):
        if profile.get("batch_size") is None:
            missing.append("batch_size")
    for i,line in enumerate(bom,1):
        missing.extend(f"bom.{i}.{key}" for key in ("quantity","basis","waste_basis","wastage","unit","cost_unit","unit_cost")
                       if line.get(key) is None)
    for i,task in enumerate(tasks,1):
        missing.extend(f"tasks.{i}.{key}" for key in ("kind","duration_basis","hours") if task.get(key) is None)
        if task.get("kind")=="active":
            missing.extend(f"tasks.{i}.{key}" for key in ("pay_basis","rate","setup_hours") if task.get(key) is None)
            relevant = {"piece":"piece_basis","daily":"paid_days"}.get(task.get("pay_basis"))
            if relevant and task.get(relevant) is None:
                missing.append(f"tasks.{i}.{relevant}")
    if missing:
        return {"status":"INSUFFICIENT_DATA","missing":missing}
    expected = expected_yield(profile["first_pass_yield"],profile["rework_recovery"])
    if profile["planning_yield"] > expected:
        raise ValueError("Conservative planning yield must not exceed expected yield.")
    count = starts(output,profile["planning_yield"])
    batch_size = profile.get("batch_size")
    if batch_size is not None and nonnegative(batch_size) == 0:
        raise ValueError("Batch size must be positive.")
    batches = ceil_count(D(count)/batch_size) if batch_size else None
    material = []
    for line in bom:
        if line["basis"] not in {"unit","batch"}:
            raise ValueError("BOM basis must be unit or batch.")
        multiplier = batches if line["basis"]=="batch" else count
        quantity = material_quantity(line["quantity"],multiplier,line["waste_basis"],line["wastage"])
        stock = convert(quantity,line["unit"],line["cost_unit"])
        material.append({"material_id":line["material_id"],"quantity":stock,"unit":line["cost_unit"],
                         "cost":stock*nonnegative(line["unit_cost"])})
    labour = D(0)
    for task in tasks:
        if task["kind"] not in {"active","passive"} or task["duration_basis"] not in {"per_unit","per_batch","fixed"}:
            raise ValueError("Unknown stage kind or duration basis.")
        if task["kind"]=="passive":
            continue
        basis = task["pay_basis"]
        if basis not in {"piece","hour","batch","task","daily"}:
            raise ValueError("Unknown proposed compensation basis.")
        if basis=="piece" and task["piece_basis"] not in {"starts","saleable"}:
            raise ValueError("Piece cost requires an explicit quantity basis.")
        if basis=="daily" and (type(task["paid_days"]) is not int or task["paid_days"]<=0):
            raise ValueError("Daily cost requires positive whole paid days.")
        duration_count = {"per_unit":count,"per_batch":batches,"fixed":1}[task["duration_basis"]]
        hours = nonnegative(task["hours"])*duration_count+nonnegative(task["setup_hours"])
        labour += stage_earnings(task["rate"],basis,task.get("piece_basis"),count,output,
                                hours,batches,task.get("paid_days"))
    material_cost = sum((line["cost"] for line in material),D(0))
    rework = count*(1-profile["first_pass_yield"])*nonnegative(profile["rework_cost_per_failure"])
    overhead = nonnegative(profile["fixed_overhead"])+count*nonnegative(profile["variable_overhead"])
    packaging = output*nonnegative(profile["packaging"])
    delivery = nonnegative(profile["delivery"])
    total = material_cost+labour+rework+overhead+packaging+delivery
    return {"status":"ESTIMATE","planned_starts":count,"expected_yield":expected,
            "expected_starts_information_only":starts(output,expected),"expected_saleable":count*expected,
            "material_requirements":material,"materials":material_cost,"labour":labour,"rework":rework,
            "overhead":overhead,"packaging":packaging,"delivery":delivery,"total_cost":total,
            "estimated_inputs":profile.get("estimated_inputs",[]),
            "assumptions":["BOM uses planned input starts","Packaging uses saleable output",
                           "Rework cost is budgeted per expected first-pass failure",
                           "Labour rates are proposed estimates, without collective approval"],
            **fair_price(total,output,profile["fee"],profile["pricing_method"],profile["target"],offered)}
