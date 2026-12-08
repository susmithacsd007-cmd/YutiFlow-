"""Input contracts for the B3 catalogue and versioned manufacturing profiles."""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Unit = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30)]
Cost = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=4)]
Money = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]
Fraction = Annotated[Decimal, Field(ge=0, le=1, max_digits=7, decimal_places=6)]
Rate = Annotated[Decimal, Field(ge=0, max_digits=6, decimal_places=4)]
Quantity = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=4)]
PositiveInt = Annotated[int, Field(strict=True, ge=1, le=1000000)]
Hours = Annotated[Decimal, Field(ge=0, max_digits=8, decimal_places=2)]
Time = Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=4)]


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Product(Payload):
    name: Name
    category: Name | None = None
    description: Note | None = None


class Category(Payload):
    name: Name


class State(Payload):
    active: Annotated[bool, Field(strict=True)]


class Variant(Payload):
    name: Name
    sku: Name | None = None
    attributes: dict[Name, Name | int | bool] = Field(default_factory=dict, max_length=25)


class Planning(Payload):
    planning_yield: Fraction
    first_pass_yield: Fraction
    rework_recovery: Fraction
    rework_cost_per_failure: Cost
    delivery: Money
    fee: Fraction
    work_mode: Literal["home", "centre", "hybrid"]
    estimated_inputs: list[Name] = Field(default_factory=list, max_length=30)


class BOM(Payload):
    material_id: int = Field(gt=0)
    quantity: Quantity
    unit: Unit
    basis: Literal["unit","batch"]
    waste_basis: Literal["gross","net"]
    wastage: Rate
    unit_cost: Cost

    @model_validator(mode="after")
    def gross_loss_bound(self):
        if self.waste_basis=="gross" and self.wastage>=1:
            raise ValueError("Gross loss must be below one.")
        return self


class ProposedPay(Payload):
    basis: Literal["piece","hour","batch","task","daily"]
    rate: Cost
    piece_basis: Literal["starts","saleable"] | None = None
    paid_days: PositiveInt | None = None

    @model_validator(mode="after")
    def evidence_basis(self):
        if (self.basis=="piece") != (self.piece_basis is not None):
            raise ValueError("Piece rates require an explicit estimated quantity basis.")
        if (self.basis=="daily") != (self.paid_days is not None):
            raise ValueError("Daily rates require explicit estimated paid days.")
        return self


class Stage(Payload):
    name: Name
    kind: Literal["active","passive"]
    duration_basis: Literal["per_unit","per_batch","fixed"]
    hours: Time
    setup_hours: Hours = Decimal(0)
    min_lag_hours: Hours = Decimal(0)
    required_skill: Name | None = None
    equipment_requirement: Note | None = None
    predecessor: PositiveInt | None = None
    pay: ProposedPay | None = None

    @model_validator(mode="after")
    def validate_stage(self):
        if self.kind=="passive" and (self.duration_basis!="fixed" or self.pay or self.required_skill or self.setup_hours):
            raise ValueError("A passive stage requires fixed time without labour or setup.")
        if self.kind=="active" and self.pay is None:
            raise ValueError("An active stage requires an explicit proposed compensation rate.")
        if self.duration_basis=="fixed" and (self.hours>Decimal("999999.99") or self.hours.quantize(Decimal(".01"))!=self.hours):
            raise ValueError("Fixed hours support at most two decimal places.")
        return self


class Quality(Payload):
    name: Name
    rule: Note
    rework_stage: PositiveInt | None = None


class Profile(Payload):
    finished_unit: Unit
    batch_size: Annotated[Decimal, Field(gt=0,max_digits=14,decimal_places=3)] | None = None
    packaging: Cost
    variable_overhead: Cost
    fixed_overhead: Money
    pricing_method: Literal["margin","markup"]
    target: Rate
    change_note: Note | None = None
    planning: Planning
    bom: list[BOM] = Field(default_factory=list,max_length=80)
    stages: list[Stage] = Field(default_factory=list,max_length=80)
    quality: list[Quality] = Field(default_factory=list,max_length=80)

    @model_validator(mode="after")
    def validate_references(self):
        if len({line.material_id for line in self.bom}) != len(self.bom):
            raise ValueError("Each material may appear once per profile.")
        if any(stage.predecessor is not None and stage.predecessor>=i for i,stage in enumerate(self.stages,1)):
            raise ValueError("A predecessor must reference an earlier stage.")
        if any(rule.rework_stage is not None and rule.rework_stage>len(self.stages) for rule in self.quality):
            raise ValueError("Quality rework stage does not exist in this version.")
        return self


class UpdateProfile(Profile):
    revision: PositiveInt


class Publish(Payload):
    revision: PositiveInt


class QuoteRequest(Payload):
    output: PositiveInt | None = None
    offered: Money | None = None
