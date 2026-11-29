from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from .models import StrictModel

RequirementStatus = Literal["fulfilled", "undelivered", "needs_confirmation", "rejected"]


class RequirementLedgerEntry(StrictModel):
    requirement_id: str = Field(pattern=r"^req_[0-9a-f]{20}$")
    source_requirement: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    status: RequirementStatus
    reason_code: str = ""
    object_ids: list[str] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)


__all__ = ["RequirementLedgerEntry", "RequirementStatus"]
