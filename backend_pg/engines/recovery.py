"""Compare two coordinator-selectable proposals without writing to a database."""
from dataclasses import dataclass
from datetime import datetime

from backend_pg.engines.feasibility import Estimate, estimate, utc


@dataclass(frozen=True)
class Proposal:
    action: str
    deadline: datetime
    result: Estimate
    required_agreement: str


def compare(*, deadline: datetime, proposed_deadline: datetime, unavailable_members: frozenset[int],
            **remaining_work) -> tuple[Proposal, Proposal]:
    if utc(proposed_deadline) <= utc(deadline):
        raise ValueError("The proposed deadline must be later.")
    options = dict(remaining_work, unavailable=unavailable_members)
    return (
        Proposal("redistribute", deadline, estimate(deadline=deadline, **options), "member"),
        Proposal("extend_deadline", proposed_deadline,
                 estimate(deadline=proposed_deadline, **options), "customer_and_member"),
    )
