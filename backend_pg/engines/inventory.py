"""Location- and time-specific stock estimates, without database dependencies."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, ROUND_CEILING

from backend_pg.engines.manufacturing import convert
from backend_pg.engines.pricing import nonnegative


@dataclass(frozen=True)
class LotBalance:
    location: int
    status: str
    available_at: datetime
    expires_at: datetime | None
    balance: Decimal
    reserved: Decimal


def availability(lots, *, location, needed_at, required=None):
    physical = reserved = conditional = Decimal(0)
    for lot in lots:
        if (lot.location != location or lot.available_at > needed_at
                or (lot.expires_at is not None and lot.expires_at <= needed_at)):
            continue
        nonnegative(lot.reserved)
        if lot.balance < 0 or (lot.status == "verified" and lot.reserved > lot.balance):
            return {"status": "INCONSISTENT_STOCK"}
        if lot.status == "verified":
            physical += lot.balance
            reserved += lot.reserved
        elif lot.status == "expected":
            conditional += lot.balance
    free = physical - reserved
    result = {"status": "OK", "physical": physical, "reserved": reserved,
              "free": free, "conditional": conditional}
    if required is not None:
        result["shortage"] = max(Decimal(0), nonnegative(required) - free)
    return result


def purchase_quantity(shortage, pack, moq, *, whole_packs):
    nonnegative(shortage)
    nonnegative(moq)
    if nonnegative(pack) == 0:
        raise ValueError("Pack size must be positive.")
    if shortage == 0:
        return Decimal(0)
    need = max(shortage, moq)
    return pack * (need / pack).to_integral_value(rounding=ROUND_CEILING) if whole_packs else need


def stock_quantity(quantity, source, stock_unit):
    result = convert(quantity, source, stock_unit)
    if result <= 0 or result >= Decimal("10000000000") or result != result.quantize(Decimal(".0001")):
        raise ValueError("Stock quantity must be positive and fit four decimal places.")
    return result
