"""Read a scoped feasibility snapshot and evaluate the explicitly supported model."""

from collections import defaultdict
from dataclasses import asdict
from datetime import timedelta
from decimal import Decimal, ROUND_CEILING
from hashlib import sha256
import json

from sqlalchemy import text

from backend_pg.api.inventory import balance_for, decimal_json
from backend_pg.api.manufacturing import stored_profile
from backend_pg.api.prototype import fail
from backend_pg.engines.commitment_plan import commitment_plan
from backend_pg.engines.feasibility import intervals
from backend_pg.engines.manufacturing import ceil_count, stage_earnings
from backend_pg.engines.schedule import Stage, Window, cash_trough, construct


def read(db, sql, params):
    return [dict(row) for row in db.execute(text(sql),params).mappings()]


def duration(hours):
    micros=int((hours*Decimal(3600000000)).to_integral_value(rounding=ROUND_CEILING))
    return timedelta(microseconds=micros)


def minutes(value):
    return Decimal(value // timedelta(microseconds=1)) / Decimal(60_000_000)


def assess(db,scope,order,quote,quote_revision):
    from backend_pg.engines.schedule import verify

    location=order["planning_location_id"]
    deadline=order["due_at"]
    params={**scope,"location":location,"needed":deadline}
    now=db.execute(text("SELECT now()")).scalar_one()
    finished=decimal_json(read(db,"SELECT * FROM yf25_finished_available(:location,:needed)",params))
    if finished!=quote["finished_stock_evidence"]:
        fail(409,"stale_finished_stock","Finished stock changed. Request a new quotation.")
    required=defaultdict(Decimal)
    stages=[]
    profiles=[]
    missing=[]
    binding=[]
    cash_need=Decimal(0)
    stage_modes={}
    stage_details={}
    for line in quote["lines"]:
        profile=stored_profile(db,{**scope,"version":line["product_version_id"]})
        profiles.append(profile)
        plan=line["production_estimate"]
        quantity=line["new_production_units"]
        if not quantity:
            continue
        if not plan or plan["status"]!="ESTIMATE":
            missing.append(f"line.{line['id']}.pricing")
            continue
        cash_need+=Decimal(plan["total_cost"])
        for demand in plan["material_requirements"]:
            required[demand["material_id"]]+=Decimal(demand["quantity"])
        count=plan["planned_starts"]
        last=None
        for task in profile["stages"]:
            if task["equipment_requirement"]:
                missing.append(f"stage.{task['id']}.equipment_capacity")
            basis=task["duration_basis"]
            hours=task["setup_hours"]
            if basis=="per_batch":
                hours+=ceil_count(Decimal(count)/profile["batch_size"])*task["hours_per_batch"]
            elif basis=="per_unit":
                hours+=count*task["hours_per_unit"]
            else:
                hours+=task["fixed_duration_hours"]
            task_key=f"{line['id']}:{task['id']}"
            stages.append(Stage(task_key,last,duration(hours),duration(task["min_lag_hours"]),
                                task["kind"]=="active",task["required_skill"]))
            stage_modes[task_key]=profile["planning"]["work_mode"]
            if task["kind"]=="active":
                pay=task["proposed_pay"]
                stage_details[task_key]={
                    "required_skill":task["required_skill"],
                    "assigned_quantity":count,
                    "estimated_earnings":stage_earnings(Decimal(pay["rate"]),pay["basis"],
                        pay.get("piece_basis"),count,quantity,hours,ceil_count(Decimal(count)/profile["batch_size"]),
                        pay.get("paid_days")),
                }
            last=task_key
    # Require raw stock to be eligible both now and through the planning horizon.
    materials=[]
    stock_evidence=[]
    for mid,qty in sorted(required.items()):
        stock_params={**params,"material":mid}
        stock=read(db,"""SELECT l.id,l.location_id,l.status,l.quality_status,l.available_at,l.expires_at,b.balance
            FROM material_lots l JOIN v_lot_balance b ON b.id=l.id
            WHERE l.shg_id=:shg AND l.material_id=:material AND l.location_id=:location ORDER BY l.id""",stock_params)
        claims=read(db,"""SELECT c.reservation_id,c.lot_id,c.remaining,r.status,r.needed_from
            FROM v_lot_claim_balance c JOIN material_reservations r ON r.id=c.reservation_id
            WHERE c.shg_id=:shg AND c.material_id=:material ORDER BY c.reservation_id,c.lot_id""",stock_params)
        stock_evidence.append({"material":mid,"lots":stock,"claims":claims})
        at_deadline=balance_for(db,scope,mid,location,deadline,qty)
        current=balance_for(db,scope,mid,location,now,qty)
        held=defaultdict(Decimal)
        for claim in claims:
            if claim["status"]=="active":
                held[claim["lot_id"]]+=claim["remaining"]
        usable_now_and_later=sum((lot["balance"]-held[lot["id"]] for lot in stock
            if lot["status"]=="verified" and lot["quality_status"] in {None,"accepted"}
            and lot["available_at"]<=now and (lot["expires_at"] is None or lot["expires_at"]>deadline)),Decimal(0))
        if at_deadline["status"]!="OK" or current["status"]!="OK":
            missing.append(f"material.{mid}.reconciled_balance")
        elif usable_now_and_later<qty:
            binding.append(f"material.{mid}.coverage")
        materials.append({"material_id":mid,"required":qty,"now":current,"by_deadline":at_deadline,
                          "verified_through_deadline":usable_now_and_later})
    windows=read(db,"""SELECT a.member_id,a.start_at,a.end_at,a.hours,m.work_mode,p.work_date,p.confirmed_minutes,
            ARRAY(SELECT skill_name FROM member_skills WHERE member_id=m.id ORDER BY skill_name) AS skills
        FROM member_availability a JOIN members m ON m.id=a.member_id
        JOIN shgs s ON s.id=m.shg_id JOIN worker_daily_participation p ON p.member_id=m.id
            AND p.work_date=(a.start_at AT TIME ZONE s.timezone)::date
        WHERE m.shg_id=:shg AND m.archived_at IS NULL AND a.status='confirmed'
        AND p.state='join' AND NOT p.blocks_new_work AND a.end_at> :as_of AND a.start_at<:needed
        AND a.end_at<=((p.work_date+1)::timestamp AT TIME ZONE s.timezone)
        AND yf23_worker_busy(m.id,p.work_date) IS FALSE ORDER BY m.id,a.start_at,a.id""",
        {**params,"as_of":now}) if stages else []
    commitments=read(db,"""SELECT w.id,w.member_id,w.starts_at,w.ends_at,w.assigned_hours
        FROM work_allocations w WHERE w.shg_id=:shg AND w.status IN ('planned','active','completed')
        AND w.ends_at>:day_start AND w.starts_at<:needed ORDER BY w.id""",
        {**params,"day_start":now-timedelta(days=1)}) if stages else []
    # Restrict windows by stage mode without treating estimates as confirmed capacity.
    modes=set(stage_modes.values())
    if len(modes)>1:
        missing.append("mixed_work_mode_scheduling")
    allowed={"home":{"home","hybrid"},"centre":{"centre","hybrid"},"hybrid":{"home","centre","hybrid"}}
    mode=next(iter(sorted(modes)), "hybrid")
    occupied=defaultdict(list)
    for entry in commitments:
        occupied[entry["member_id"]].append((entry["starts_at"],entry["ends_at"]))
    zone=db.execute(text("SELECT timezone FROM shgs WHERE id=:shg"),scope).scalar_one()
    from zoneinfo import ZoneInfo
    tz=ZoneInfo(zone)
    usable=[]
    committed_minutes={}
    for w in windows:
        if w["work_mode"] not in allowed[mode]:
            continue
        committed=sum((c["assigned_hours"] for c in commitments if c["member_id"]==w["member_id"]
                       and c["starts_at"].astimezone(tz).date()<=w["work_date"]<=c["ends_at"].astimezone(tz).date()),
                      Decimal(0))
        committed_minutes[(w["member_id"],str(w["work_date"]))]=committed*60
        usable.append(Window(w["member_id"],str(w["work_date"]),w["start_at"],min(w["end_at"],w["start_at"]+duration(w["hours"])),
            max(timedelta(),timedelta(minutes=w["confirmed_minutes"])-duration(committed)),frozenset(w["skills"])))
    funds=read(db,"SELECT * FROM yf27_cash_input()",{})[0] if stages else {}
    trough=cash_trough(funds.get("available_cash"),[(now,-cash_need)]) if stages else None
    if stages and trough is None:
        missing.append("verified_opening_cash")
    if trough is not None and trough<0:
        binding.append("cash_before_unverified_receipts")
    lower_bound=max((stage.duration+stage.lag for stage in stages),default=timedelta())
    slots=None
    schedule_gap = None
    if deadline<=now or now+lower_bound>deadline:
        verdict="PROVEN_INFEASIBLE"
        binding.append("minimum_stage_elapsed_time")
    elif missing:
        verdict="INSUFFICIENT_DATA"
    else:
        slots=construct(stages,usable,occupied,now,deadline)
        if slots is None or not verify(stages,usable,occupied,now,deadline,slots):
            verdict="UNKNOWN"
            binding.append("no_verified_whole_stage_schedule")
            if len(stages) == 1 and stages[0].active:
                stage = stages[0]
                longest = max((
                    min(end - start, window.daily_budget)
                    for window in usable
                    if stage.skill is None or stage.skill in window.skills
                    for start, end in intervals(
                        max(now + stage.lag, window.starts), min(deadline, window.ends),
                        [(start, end, None) for start, end in sorted(occupied[window.member])],
                    )
                ), default=timedelta())
                schedule_gap = {
                    "required_minutes": minutes(stage.duration),
                    "available_minutes": minutes(longest),
                }
        else:
            verdict="CONDITIONALLY_FEASIBLE" if binding else "PROVEN_FEASIBLE"
    state=decimal_json({"order_revision":order["current_version"],"deadline":deadline,"location":location,
        "quote_revision":quote_revision,"profiles":profiles,"finished":finished,"stock":stock_evidence,
        "material_coverage":materials,"workers":windows,"commitments":commitments,"funds":funds,
        "equipment_requirements":[name for name in missing if name.endswith(".equipment_capacity")]})
    # Use native timestamps for lot eligibility, avoiding offset-sensitive string comparisons.
    commitments_preview=commitment_plan(quote,{"stock":stock_evidence,"finished":finished,"as_of":now,"deadline":deadline})
    if verdict=="PROVEN_FEASIBLE" and commitments_preview["shortages"]:
        verdict="CONDITIONALLY_FEASIBLE"
        binding.append("lot_quantity_precision_or_coverage")
    state["commitment_preview"]=commitments_preview
    fingerprint=sha256(json.dumps(state,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    reasons={}
    scheduled=defaultdict(timedelta)
    for slot in slots or []:
        if slot.member is None:
            continue
        window=next(w for w in usable if w.member==slot.member and w.day==slot.day
                    and w.starts<=slot.starts and w.ends>=slot.ends)
        key=(slot.member,slot.day)
        elapsed=slot.ends-slot.starts
        scheduled[key]+=elapsed
        reasons[slot.stage]={**stage_details[slot.stage],"confirmed_window_start":window.starts,
            "confirmed_window_end":window.ends,"existing_work_minutes":committed_minutes[key],
            "remaining_daily_minutes":minutes(window.daily_budget-scheduled[key]),
            "assigned_minutes":minutes(elapsed),"earnings_status":"ESTIMATE_FROM_PROPOSED_RATE"}
    return decimal_json({"schema_version":1,"status":"EVALUATION","verdict":verdict,"quote_revision":quote_revision,
        "fingerprint":fingerprint,"resource_snapshot":state,"as_of":now,"binding":binding,"missing":missing,
        "material_requirements":materials,"estimated_cash_required":cash_need,"cash_trough":trough,
        "schedule":[asdict(slot) for slot in slots or []],"allocation_reasons":reasons,"schedule_gap":schedule_gap,
        "estimated_completion":max((slot.ends for slot in slots),default=now) if slots is not None else None,
        "assumptions":["Whole stages only; sequence follows published stage order",
            "Requires materials at the start and eligible through the deadline",
            "Budgets production costs at the start; excludes unverified future receipts",
            "Equipment requirements and mixed work modes require additional scheduling evidence"]})
