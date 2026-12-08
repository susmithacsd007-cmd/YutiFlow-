"""Daily workforce bounds independent of persistence or scheduling."""

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction


@dataclass(frozen=True)
class DailyWorker:
    member_id: int
    skills: frozenset[str]
    state: str
    confirmed_minutes: int | None
    committed_minutes: Decimal
    speed_factor: Decimal = Decimal(1)


def capacity(workers, required_skill, minutes_per_unit):
    if not required_skill or minutes_per_unit is None:
        return {"status":"INSUFFICIENT_DATA","missing":[
            field for field, value in (("skill",required_skill),("minutes_per_unit",minutes_per_unit))
            if value is None or value == ""
        ]}
    if not minutes_per_unit.is_finite() or minutes_per_unit <= 0:
        raise ValueError("Processing time must be positive and finite.")
    rows = []
    unknown = 0
    for worker in workers:
        if required_skill.casefold() not in {skill.casefold() for skill in worker.skills}:
            continue
        if not worker.speed_factor.is_finite() or worker.speed_factor <= 0:
            raise ValueError("Speed factor must be positive and finite.")
        if not worker.committed_minutes.is_finite() or worker.committed_minutes < 0:
            raise ValueError("Committed minutes must be finite and nonnegative.")
        if worker.state in {"not_join", "blocked"}:
            continue
        if worker.state != "join" or worker.confirmed_minutes is None:
            unknown += 1
            continue
        if not 1 <= worker.confirmed_minutes <= 1440:
            raise ValueError("Confirmed minutes must be from 1 to 1440.")
        remaining = max(Decimal(0), Decimal(worker.confirmed_minutes)-worker.committed_minutes)
        units = (Fraction(remaining)*Fraction(worker.speed_factor)) // Fraction(minutes_per_unit)
        rows.append({"member_id":worker.member_id,"remaining_minutes":remaining,"upper_bound_units":units})
    return {"status":"UPPER_BOUND" if rows or not unknown else "INSUFFICIENT_DATA",
            "confirmed_upper_bound_units":sum(row["upper_bound_units"] for row in rows),
            "conditional_workers":unknown,"workers":rows}
