"""Version-one onboarding validation and conditional question order."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Language = Literal["en", "hi", "te", "mr", "ta", "gu", "kn", "or", "bn"]
Revision = Annotated[int, Field(strict=True, ge=1, le=2147483647)]


class ProfileChanges(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Short = None
    preferred_language: Language = None
    registration_no: Short | None = None
    village: Short | None = None
    district: Short | None = None
    state: Short | None = None


class OperatingChanges(BaseModel):
    model_config = ConfigDict(extra="forbid")

    production_modes: Annotated[list[Literal["order", "seasonal", "stock"]], Field(min_length=1, max_length=3)] = None
    work_modes: Annotated[list[Literal["home", "facility", "hybrid"]], Field(min_length=1, max_length=3)] = None
    product_categories: Annotated[list[Short], Field(min_length=1, max_length=15)] = None
    facility_details: Note | None = None
    equipment_needed: Annotated[bool, Field(strict=True)] = None
    equipment_details: Note | None = None
    assisted_access: Annotated[bool, Field(strict=True)] = None
    accessibility_notes: Note | None = None


class Answers(ProfileChanges, OperatingChanges):
    pricing_preference: Literal["margin", "markup", "undecided"] | None = None
    finance_notes: Note | None = None


class SaveAnswers(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: Revision
    answers: Answers


class ConfirmOnboarding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: Revision
    coordinator_name: Short
    email: Annotated[str, StringConstraints(strip_whitespace=True, max_length=254,
                                            pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]
    password: Annotated[str, StringConstraints(min_length=12, max_length=128)] = Field(repr=False)
    reviewed: Literal[True]


class UpdateSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: Revision
    profile: ProfileChanges = Field(default_factory=ProfileChanges)
    operating: OperatingChanges = Field(default_factory=OperatingChanges)


QUESTIONS = (
    ("name", "What is the SHG name?", True),
    ("preferred_language", "Which language does the group prefer?", True),
    ("registration_no", "Does the group have a government registration number?", False),
    ("village", "Which village or locality does the group work in?", False),
    ("district", "Which district does the group work in?", False),
    ("state", "Which state does the group work in?", False),
    ("production_modes", "Does the group make goods to order, seasonally, or for stock?", True),
    ("work_modes", "Do members work from home, at a facility, or both?", True),
    ("product_categories", "Which types of products does the group make?", True),
    ("facility_details", "What shared facilities are required?", True),
    ("equipment_needed", "Does production need shared equipment?", True),
    ("equipment_details", "What shared equipment does the group need?", True),
    ("assisted_access", "Should coordinators help members who cannot sign in themselves?", True),
    ("accessibility_notes", "What language, phone or accessibility support would help members?", False),
    ("pricing_preference", "Does the group prefer margin or markup pricing, or is it undecided?", False),
    ("finance_notes", "Which financial preferences should be reviewed later?", False),
)


def questionnaire(answers):
    facility_work = bool({"facility", "hybrid"}.intersection(answers.get("work_modes", [])))
    questions = [
        {"field": key, "prompt": prompt, "required": required}
        for key, prompt, required in QUESTIONS
        if (key != "facility_details" or facility_work)
        and (key != "equipment_details" or answers.get("equipment_needed") is True)
    ]
    missing = [question["field"] for question in questions
               if question["required"] and answers.get(question["field"]) is None]
    next_question = next((q for q in questions if q["field"] in missing), None)
    if next_question is None:
        next_question = next((q for q in questions if q["field"] not in answers), None)
    return {"questions": questions, "missing": missing, "next_question": next_question}
