from typing import Literal
from pydantic import BaseModel


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    database: Literal["postgresql"] = "postgresql"


class Readiness(BaseModel):
    status: Literal["ready"] = "ready"
    engine: Literal["postgresql"] = "postgresql"
    serverVersion: str
    hasShgRecords: bool
