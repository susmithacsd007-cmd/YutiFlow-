"""Pure order pricing with the existing SQLite quote's paise rounding rules."""
from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP

ZERO = Decimal(0)


def money_cents(value: Decimal, *, floor=False) -> int:
    return int((value * 100).quantize(Decimal(1), rounding=ROUND_CEILING if floor else ROUND_HALF_UP))


def nonnegative(value: Decimal) -> Decimal:
    if not isinstance(value, Decimal) or not value.is_finite() or value < 0:
        raise ValueError("Expected a finite nonnegative Decimal.")
    return value


@dataclass(frozen=True)
class Material:
    quantity_per_unit: Decimal
    unit_cost: Decimal
    waste_fraction: Decimal = ZERO


@dataclass(frozen=True)
class Task:
    hours_per_unit: Decimal
    pay_rate: Decimal
    pay_method: str

    def cost_per_unit(self):
        nonnegative(self.hours_per_unit)
        nonnegative(self.pay_rate)
        if self.pay_method == "unit":
            return self.pay_rate
        if self.pay_method == "hour":
            return self.pay_rate * self.hours_per_unit
        raise ValueError("Unsupported pay method.")


@dataclass(frozen=True)
class Quote:
    material_per_unit: Decimal
    labour_per_unit: Decimal
    overhead_per_unit: Decimal
    cost_per_unit: Decimal
    production_cost: Decimal
    price_floor_cents: int
    offered_cents: int
    expected_profit: Decimal
    margin_percent: Decimal | None
    below_floor: bool


def quote(*, quantity: int, offered: Decimal, materials: list[Material], tasks: list[Task],
          packaging: Decimal = ZERO, overhead_per_unit: Decimal = ZERO, overhead_per_order: Decimal = ZERO,
          target: Decimal = ZERO, method="margin") -> Quote:
    if type(quantity) is not int or quantity <= 0 or not materials or not tasks:
        raise ValueError("A positive whole quantity, materials and tasks are required.")
    nonnegative(offered)
    nonnegative(target)
    material = sum((nonnegative(line.quantity_per_unit) * (1 + nonnegative(line.waste_fraction))
                    * nonnegative(line.unit_cost) for line in materials), ZERO)
    labour = sum((task.cost_per_unit() for task in tasks), ZERO)
    unit_overhead = nonnegative(packaging) + nonnegative(overhead_per_unit)
    fixed = nonnegative(overhead_per_order)
    overhead = unit_overhead + fixed / quantity
    cost = material + labour + overhead
    total = (material + labour + unit_overhead) * quantity + fixed
    if method == "margin" and target < 1:
        floor = cost / (1 - target)
    elif method == "markup":
        floor = cost * (1 + target)
    else:
        raise ValueError("Invalid pricing method or target.")
    floor_cents, offered_cents = money_cents(floor, floor=True), money_cents(offered)
    profit = offered * quantity - total
    return Quote(material, labour, overhead, cost, total, floor_cents, offered_cents,
                 profit, (offered - cost) * 100 / offered if offered else None, offered_cents < floor_cents)


def validate_confirmation(result: Quote, *, expected_version: int, current_version: int,
                          acknowledged: bool, reason: str):
    """Validate the quote condition. The real API must also recheck it under lock."""
    if expected_version != current_version:
        raise ValueError("stale_order_version")
    if result.below_floor and (acknowledged is not True or not reason.strip()):
        raise ValueError("below_floor_acknowledgment_required")
