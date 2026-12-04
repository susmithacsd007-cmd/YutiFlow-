"""Conservative one-task estimates over tenant-scoped stock and work inputs."""
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, ROUND_CEILING

from backend_pg.engines.pricing import Task, ZERO, nonnegative


@dataclass(frozen=True)
class Stock:
    verified: Decimal
    reserved: Decimal


@dataclass(frozen=True)
class Window:
    member_id: int
    start: datetime
    end: datetime
    hours: Decimal
    skills: frozenset[str]
    confirmed: bool


@dataclass(frozen=True)
class Commitment:
    member_id: int
    start: datetime
    end: datetime
    hours: Decimal


@dataclass(frozen=True)
class Suggestion:
    member_id: int
    start: datetime
    end: datetime
    quantity: int
    estimated_earnings: Decimal


@dataclass(frozen=True)
class Estimate:
    feasible_quantity: int
    limiting_resources: tuple[str, ...]
    suggestions: tuple[Suggestion, ...]


def utc(value):
    if value.utcoffset() is None:
        raise ValueError("Timezone-aware timestamps are required.")
    return value.astimezone(UTC)


def duration_hours(start, end):
    span = end - start
    return (Decimal(span.days * 86400 + span.seconds) + Decimal(span.microseconds) / 1000000) / 3600


def intervals(start, end, busy):
    for left, right, _ in busy:
        if left >= end:
            break
        if start < left < end:
            yield start, left
        start = max(start, right)
        if start >= end:
            return
    if start < end:
        yield start, end


def estimate(*, quantity: int, materials: dict[str, Decimal], stock: dict[str, Stock], skill: str,
             task: Task, windows: list[Window], commitments: list[Commitment], now: datetime,
             deadline: datetime, handover: datetime | None = None,
             unavailable: frozenset[int] = frozenset()) -> Estimate:
    """Suggest a feasible subset; final reservations and bookings require database locks."""
    if type(quantity) is not int or quantity <= 0 or nonnegative(task.hours_per_unit) <= 0:
        raise ValueError("Positive whole quantity and positive work duration required.")
    rate = task.cost_per_unit()
    # Work must fit both cutoffs. Round duration up to the next microsecond.
    micros_per_unit = int((task.hours_per_unit * 3600000000).to_integral_value(rounding=ROUND_CEILING))
    hours_per_unit = Decimal(micros_per_unit) / 3600000000
    start_cutoff, due = utc(now), utc(deadline)
    if handover is not None:
        due = min(due, utc(handover))
    capacity = quantity
    limits = []
    for material, per_unit in sorted(materials.items()):
        if nonnegative(per_unit) <= 0:
            raise ValueError("Material quantity per unit must be positive.")
        item = stock.get(material, Stock(ZERO, ZERO))
        free = max(ZERO, nonnegative(item.verified) - nonnegative(item.reserved))
        possible = int(free / per_unit)
        if possible < quantity:
            limits.append(material)
        capacity = min(capacity, possible)

    booked = {}
    for job in commitments:
        left, right = utc(job.start), utc(job.end)
        if left >= right or nonnegative(job.hours) > duration_hours(left, right):
            raise ValueError("Invalid commitment window.")
        booked.setdefault(job.member_id, []).append((left, right, job.hours))
    for jobs in booked.values():
        jobs.sort()

    suggestions = []
    previous_ends = {}
    open_units = capacity
    for window in sorted(windows, key=lambda value: (utc(value.start), value.member_id)):
        if not window.confirmed or window.member_id in unavailable or skill not in window.skills:
            continue
        left, right = utc(window.start), utc(window.end)
        if left >= right or nonnegative(window.hours) > duration_hours(left, right):
            raise ValueError("Invalid confirmed window.")
        if window.member_id in previous_ends and previous_ends[window.member_id] > left:
            raise ValueError("Confirmed windows for a member overlap.")
        previous_ends[window.member_id] = right
        busy = [job for job in booked.get(window.member_id, []) if job[0] < right and job[1] > left]
        hours = max(ZERO, window.hours - sum((job[2] for job in busy), ZERO))
        for start, end in intervals(max(left, start_cutoff), min(right, due), busy):
            slots = min(open_units, int(min(hours, duration_hours(start, end)) / hours_per_unit))
            if not slots:
                continue
            finish = start + timedelta(microseconds=slots * micros_per_unit)
            if finish > end:
                raise ValueError("Work duration is outside the proposed slot.")
            suggestions.append(Suggestion(window.member_id, start, finish, slots, rate * slots))
            hours -= hours_per_unit * slots
            open_units -= slots
    if open_units:
        limits.append("confirmed_skill_capacity")
    return Estimate(capacity - open_units, tuple(limits), tuple(suggestions))
