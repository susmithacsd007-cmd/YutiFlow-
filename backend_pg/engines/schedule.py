"""Bounded deterministic schedule construction and independent checks."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal


@dataclass(frozen=True)
class Stage:
    key: str
    predecessor: str | None
    duration: timedelta
    lag: timedelta
    active: bool
    skill: str | None


@dataclass(frozen=True)
class Window:
    member: int
    day: str
    starts: datetime
    ends: datetime
    daily_budget: timedelta
    skills: frozenset[str]


@dataclass(frozen=True)
class Slot:
    stage: str
    starts: datetime
    ends: datetime
    member: int | None
    day: str | None


def verify(stages, windows, occupied, earliest, deadline, slots):
    by_key = {slot.stage: slot for slot in slots}
    if len(by_key) != len(stages) or len(slots) != len(stages):
        return False
    hours = {}
    by_member = {}
    for stage in stages:
        slot = by_key.get(stage.key)
        if slot is None or slot.ends-slot.starts != stage.duration or slot.ends > deadline:
            return False
        prior = by_key.get(stage.predecessor)
        if stage.predecessor is not None and prior is None:
            return False
        ready = prior.ends if prior else earliest
        if slot.starts < ready + stage.lag:
            return False
        if not stage.active:
            if slot.member is not None or slot.day is not None:
                return False
            continue
        covering = [window for window in windows if window.member == slot.member
                    and window.day == slot.day and slot.starts >= window.starts and slot.ends <= window.ends
                    and (stage.skill is None or stage.skill in window.skills)]
        if not covering:
            return False
        key = (slot.member, slot.day)
        hours[key] = hours.get(key, timedelta()) + stage.duration
        if hours[key] > min(window.daily_budget for window in covering):
            return False
        timeline = by_member.setdefault(slot.member, list(occupied.get(slot.member, ())))
        if any(slot.starts < stop and slot.ends > start for start, stop in timeline):
            return False
        timeline.append((slot.starts, slot.ends))
    return True


def construct(stages, windows, occupied, earliest, deadline):
    """Schedule whole stages conservatively. A failed heuristic proves nothing."""
    slots = {}
    booked = {member:list(intervals) for member,intervals in occupied.items()}
    used = {}
    for stage in stages:
        ready = (slots[stage.predecessor].ends if stage.predecessor else earliest) + stage.lag
        if not stage.active:
            slot = Slot(stage.key, ready, ready+stage.duration, None, None)
        else:
            choices = []
            for window in windows:
                if stage.skill and stage.skill not in window.skills:
                    continue
                key = (window.member,window.day)
                if used.get(key,timedelta()) + stage.duration > window.daily_budget:
                    continue
                start = max(ready,window.starts)
                for begin,end in sorted(booked.get(window.member,())):
                    if start + stage.duration <= begin:
                        break
                    start = max(start,end)
                end = start + stage.duration
                if end <= min(window.ends,deadline):
                    choices.append(Slot(stage.key,start,end,window.member,window.day))
            if not choices:
                return None
            slot = min(choices,key=lambda candidate:(candidate.ends,
                sum((end-start for start,end in booked.get(candidate.member, ())),timedelta()),
                candidate.member,candidate.day))
            key=(slot.member,slot.day)
            used[key]=used.get(key,timedelta())+stage.duration
            booked.setdefault(slot.member,[]).append((slot.starts,slot.ends))
        slots[stage.key]=slot
    result=list(slots.values())
    return result if verify(stages,windows,occupied,earliest,deadline,result) else None


def cash_trough(opening, flows):
    """At equal timestamps, debit before credit, with no assumed intraday netting."""
    if opening is None:
        return None
    current = minimum = Decimal(opening)
    for _, amount in sorted(flows, key=lambda flow:(flow[0],flow[1]>=0)):
        current += amount
        minimum = min(minimum,current)
    return minimum
