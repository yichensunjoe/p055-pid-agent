from __future__ import annotations

from typing import Any

from pydantic import Field, model_validator

from .m7_requirement_ledger import RequirementLedgerEntry
from .models import StrictModel
from .semantic_diff_models import SemanticDiffReport
from .typesafe import DEFAULT_CONFIDENCE_FLOOR


class _NLApprovalRequest(StrictModel):
    approval_id: str | None = None
    approval_intent: dict[str, Any] | None = None

    @model_validator(mode="after")
    def validate_approval_pair(self):
        if (self.approval_id is None) != (self.approval_intent is None):
            raise ValueError("approval_id and approval_intent must be provided together")
        return self


class TextPlanRequest(_NLApprovalRequest):
    """One sentence the natural-language surface draws.

    ``dry_run`` plans and finalizes the layout but never touches the document: preview is a
    request flag on the write path, not a second endpoint that could drift away from it.
    """

    sentence: str = Field(min_length=1, max_length=10_000)
    dry_run: bool = False
    confidence_floor: float = Field(default=DEFAULT_CONFIDENCE_FLOOR, ge=0, le=1)
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = Field(default=None, repr=False)
    timeout_seconds: float | None = Field(default=None, gt=0)


class TextEditRequest(_NLApprovalRequest):
    """One sentence that edits the stored semantic source of an existing drawing.

    Both stale guards travel with the request: ``expected_revision`` is the revision the
    caller saw, ``base_spec_digest`` is the digest of the source it read. Either one has
    moved since, the edit is refused -- a sentence must never land on a source the caller
    did not read.
    """

    sentence: str = Field(min_length=1, max_length=10_000)
    expected_revision: int = Field(ge=0)
    base_spec_digest: str = Field(min_length=16, max_length=128)
    dry_run: bool = False
    confidence_floor: float = Field(default=DEFAULT_CONFIDENCE_FLOOR, ge=0, le=1)
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = Field(default=None, repr=False)
    timeout_seconds: float | None = Field(default=None, gt=0)


class NlSourceResult(StrictModel):
    """The current editable NL source coordinates, without exposing historical substitution."""

    document_id: str
    available: bool
    revision: int | None = None
    spec_digest: str = ""


class TextPlanResult(StrictModel):
    """What the sentence became: the specification, the layout identities, and the write fact."""

    document_id: str
    committed: bool
    session_id: str
    approval_id: str
    approval_required: bool
    approval_intent: dict[str, Any]
    #: The revision the governed writer committed; ``None`` on a dry run or pending prepare,
    #: so a caller can distinguish "previewed" and "awaiting approval" from "drawn" without
    #: trusting a status string.
    revision: int | None = None
    spec: dict[str, Any]
    #: "complete" | "partial" | "empty": whether the specification is the whole sentence. A
    #: commit response is always "complete"; a preview may be partial and says what is missing
    #: through ``undelivered``.
    completeness: str = "complete"
    undelivered: list[str] = Field(default_factory=list)
    requirements: list[RequirementLedgerEntry] = Field(default_factory=list)
    #: Machine-visible catalogue-gap records (schema = CATALOG_GAP_REQUIRED_FIELDS). The
    #: alternatives are reporting only; they never become judgment candidates.
    catalog_gaps: list[dict] = Field(default_factory=list)
    #: Redraw lineage edges, present on edit responses: what the edit started from and, on
    #: a committed redraw, which materialization was replaced. Lineage, not identity axes.
    #: The digest of the specification this response carries: the edit endpoint binds the
    #: next edit to exactly this value, so a stale source is a refused request, not a
    #: drawing edited from something the caller never read.
    spec_digest: str = ""
    #: M7-Q2: structured port-ambiguity receipts. Populated on a partial response whose
    #: connection clause needs a fuller sentence to name exactly one port -- previewable
    #: on dry_run, never committable.
    port_ambiguities: list[dict] = Field(default_factory=list)
    edited_from_revision: int | None = None
    edited_from_spec_digest: str = ""
    replaced_from_materialization_digest: str = ""
    canonical_layout_digest: str
    materialization_digest: str
    notes: list[str]
    skipped: list[str]
    unknown_tags: list[str]
    model: str
    latency_ms: float
    question_count: int
    judgment_count: int
    #: DI-1-D4: the drawing-quality gate on the committed drawing (F2's objective anchor):
    #: score/passed/blocker_count/issue_codes/engine_version. Empty on dry-run and on
    #: refusals -- nothing was drawn, so there is nothing to score.
    quality: dict[str, Any] = Field(default_factory=dict)
    #: Review evidence derived from the same transaction, never another model judgment.
    semantic_diff: SemanticDiffReport | None = None

    @model_validator(mode="after")
    def validate_requirement_ledger(self):
        requirement_ids = [row.requirement_id for row in self.requirements]
        if len(requirement_ids) != len(set(requirement_ids)):
            raise ValueError("requirement IDs must be unique")
        if self.committed and (
            self.completeness != "complete"
            or any(row.status != "fulfilled" for row in self.requirements)
        ):
            raise ValueError("a committed NL result must have only fulfilled requirements")
        return self
