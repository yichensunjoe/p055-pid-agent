from __future__ import annotations

import asyncio
import hashlib
import json
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from dataclasses import replace as dataclass_replace
from time import perf_counter
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import Field, ValidationError

from .agent_drawing import (
    DRAWING_AUDIT_KEY,
    DRAWING_EXPORT_SCALE,
    DRAWING_GUIDE_VERSION,
    DRAWING_TOOL,
    LEGACY_DRAWING_GUIDE_VERSION,
    AgentDrawingRequest,
    check_drawing_intent,
    drawing_guide,
)
from .agent_drawing_sheet import build_agent_drawing_sheet
from .agent_plant_layout import (
    PLANT_LAYOUT_AUDIT_KEY,
    PLANT_LAYOUT_GUIDE_VERSION,
    PLANT_LAYOUT_TOOL,
    SIGNOFF_SLOTS,
    TITLE_BLOCK_SLOT_SET,
    AgentPlantLayoutRequest,
    merge_plant_layout_spec,
    plant_layout_guide,
    plant_layout_spec_digest,
    resolve_base_plant_layout_spec,
    serialize_plant_layout_validation,
)
from .agent_semantic import analyze_transaction
from .agent_semantic_models import (
    AgentOperationIssue,
    AgentTransactionAssessment,
    CompiledSemanticTransaction,
    SemanticAgentApplyRequest,
    SemanticAgentPlanResult,
)
from .api_harness import _raise_harness_error
from .audit_models import AuditContext
from .auto_layout_canvas import derive_semantic_canvas
from .auto_layout_geometry import (
    align_inline_flow_ports,
    annotate_semantic_layout,
    materialize_semantic_layout,
    route_semantic_layout,
)
from .auto_layout_identity import finalize_semantic_layout
from .auto_layout_semantic import (
    SemanticTopologyIngressError,
    place_semantic_layout,
    plan_semantic_layout,
)
from .diagnostics import DiagnosticLogger
from .drafting_engine import DraftingEngine
from .flow_topology import build_agent_harness_context
from .harness import (
    AgentHarnessService,
    HarnessError,
    ToolApprovalNotFoundError,
    ToolIntentMismatchError,
)
from .harness_models import AgentSessionCreateRequest, ToolApprovalCreateRequest
from .llm import PlannerError
from .m7_diagram_adapter import adapt
from .m7_diagram_spec import load_diagram_spec
from .m7_endpoint_binding import PortBindingError
from .m7_layout_contract import M7_LAYOUT_CONTRACT_VERSION
from .m7_layout_materialization import (
    MaterializationCanvasError,
    MaterializationError,
    MaterializationTargetNotEmptyError,
    PostCommitReconciliationError,
    apply_materialized_layout,
    materialization_matches_document,
    materialize_canonical_layout,
    materialized_transaction,
    provenance_version_values,
    require_document_canvas,
    require_empty_target,
    with_materialization_provenance,
)
from .m7_port_selectors import PORT_SELECTOR_CONTRACT_VERSION
from .m7_redraw import (
    RedrawTargetDriftError,
    apply_redraw,
    rebuild_expected_materialization,
    replace_transaction_operations,
    require_replaceable_target,
)
from .m7_requirement_ledger import (
    fallback_requirement_ledger,
    requirements_payload,
    with_port_ambiguities,
    with_port_bindings,
)
from .m7_semantic_specs import (
    SemanticSourceUnavailableError,
    SemanticSourceVersionError,
    build_spec_record,
    spec_digest,
)
from .m7_symbol_geometry import SymbolGeometryError, freeze_symbol_geometry
from .m7_synthesis_models import build_not_evaluated_evidence, build_proposal_evidence
from .m7_text_edit import TypesafeSpecEditor
from .m7_text_planner import TypesafeDiagramSpecPlanner
from .models import (
    AddElementOperation,
    AgentPlan,
    ConnectorElement,
    CreateDocumentRequest,
    Document,
    StrictModel,
    TransactionRequest,
    TransactionResult,
    new_id,
)
from .nl_execution import NLExecution
from .nl_surface_models import NlSourceResult, TextEditRequest, TextPlanRequest, TextPlanResult
from .permissive_semantic_compiler import (
    COMPILER_VERSION,
    PermissiveSemanticTransactionCompiler,
)
from .plant_layout_composer import (
    PlantLayoutSpec,
    compose_dttn_plant_layout_sheet,
    validate_plant_layout,
)
from .revision_diagnostics import emit_revision_diagnostics
from .semantic_diff import preview_transaction_evidence, semantic_diff_from_history_details
from .semantic_planner import SemanticAgentPlanner
from .service import (
    DocumentNotFoundError,
    DocumentService,
    InvalidOperationError,
    RevisionConflictError,
)
from .svg import render_svg
from .tool_registry import get_default_tool_registry
from .typesafe import (
    DEFAULT_CONFIDENCE_FLOOR,
    TypesafeClient,
    TypesafeError,
    resolve_typesafe_config,
    typesafe_status,
)
from .typesafe_planner import TypesafeSemanticPlanner
from .vision_request_models import (
    VisionAgentGenerateRequest,
    VisionSemanticAgentReplanRequest,
)

VisionPlanningRequest = VisionAgentGenerateRequest | VisionSemanticAgentReplanRequest


class TypesafePlanRequest(StrictModel):
    """A drawing request TypeSafe plans. The key may travel with the request or live in the server."""

    prompt: str = Field(min_length=1, max_length=100_000)
    context: str = Field(default="", max_length=200_000)
    expected_revision: int | None = Field(default=None, ge=0)
    require_visible_output: bool = True
    confidence_floor: float = Field(default=DEFAULT_CONFIDENCE_FLOOR, ge=0, le=1)
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = Field(default=None, repr=False)
    timeout_seconds: float | None = Field(default=None, gt=0)


class TypesafeVerifyRequest(StrictModel):
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = Field(default=None, repr=False)
    timeout_seconds: float | None = Field(default=None, gt=0)


_NL_INTENT_SCHEMA = "m7-nl-write-intent/1"


def _nl_receipt(planned) -> dict[str, Any]:
    return {
        "notes": list(planned.notes),
        "skipped": list(planned.skipped),
        "unknown_tags": list(planned.unknown_tags),
        "completeness": planned.completeness,
        "undelivered": list(planned.undelivered),
        "requirements": requirements_payload(planned.requirements),
        "catalog_gaps": [dict(gap) for gap in planned.catalog_gaps],
        "model": planned.model,
        "latency_ms": planned.latency_ms,
        "question_count": planned.question_count,
        "judgment_count": planned.judgment_count,
    }


def _nl_attach_receipt(harness: AgentHarnessService, session, planned):
    """Persist cosmetic receipt data only; engineering state is rebuilt from the intent."""

    updated = session.model_copy(
        update={"metadata": {**session.metadata, "nl_receipt": _nl_receipt(planned)}}
    )
    harness.store.update_agent_session(updated)
    return updated


def _nl_prepare_governance(session) -> dict[str, Any]:
    return {
        "session_id": session.id,
        "approval_id": "",
        "approval_required": False,
        "approval_intent": {},
    }


def _nl_fail_prepare_session(harness, service, document_id: str, session) -> None:
    if session is None:
        return
    stored = harness.store.get_agent_session(session.id)
    if (
        stored is None
        or stored.status != "active"
        or stored.metadata.get("terminal_on_refusal") is not True
    ):
        return
    current = service.get_document(stored.document_id)
    harness.transit_session(session.id, status="failed", end_revision=current.revision)


def _raise_nl_prepare_error(
    *,
    exc: Exception,
    harness: AgentHarnessService,
    service: DocumentService,
    document_id: str,
    session,
    dry_run: bool,
    source: str = "",
    status_code: int | None = None,
    detail: Any = None,
):
    _nl_fail_prepare_session(harness, service, document_id, session)
    if isinstance(exc, HTTPException):
        status_code = exc.status_code if status_code is None else status_code
        detail = exc.detail if detail is None else detail
    elif isinstance(exc, TypesafeError):
        status_code = exc.status_code if status_code is None else status_code
        detail = exc.detail() if detail is None else detail
    elif isinstance(exc, DocumentNotFoundError):
        status_code = 404 if status_code is None else status_code
        detail = f"document not found: {exc.args[0]}" if detail is None else detail
    elif isinstance(exc, (SemanticSourceVersionError, SemanticSourceUnavailableError)):
        status_code = 422 if status_code is None else status_code
        detail = {"code": exc.code, "message": str(exc)} if detail is None else detail
    elif isinstance(exc, MaterializationTargetNotEmptyError):
        status_code = 409 if status_code is None else status_code
        detail = str(exc) if detail is None else detail
    elif isinstance(exc, MaterializationCanvasError):
        status_code = 422 if status_code is None else status_code
        detail = str(exc) if detail is None else detail
    elif isinstance(exc, (RedrawTargetDriftError, MaterializationError, RevisionConflictError)):
        status_code = 409 if status_code is None else status_code
        detail = str(exc) if detail is None else detail
    elif isinstance(exc, HarnessError):
        status_code = 409 if status_code is None else status_code
        detail = (
            {"error": exc.code, "message": str(exc), "retryable": False}
            if detail is None
            else detail
        )
    else:
        status_code = 422 if status_code is None else status_code
        detail = str(exc) if detail is None else detail

    if session is not None and (dry_run or isinstance(detail, dict)):
        if not isinstance(detail, dict):
            detail = {"code": "nl_prepare_failed", "message": str(detail)}
        detail = {**detail, "session_id": session.id}
    if session is not None and source:
        stored = harness.store.get_agent_session(session.id)
        prior_receipt = (stored.metadata.get("nl_receipt") or {}) if stored is not None else {}
        requirements = detail.get("requirements") if isinstance(detail, dict) else None
        if requirements is None:
            requirements = prior_receipt.get("requirements")
        if requirements is None:
            reason_code = (
                str(detail.get("code") or detail.get("error") or type(exc).__name__)
                if isinstance(detail, dict)
                else type(exc).__name__
            )
            requirements = requirements_payload(
                fallback_requirement_ledger(source, status="rejected", reason_code=reason_code)
            )
        if isinstance(detail, dict) and "requirements" not in detail:
            detail = {**detail, "requirements": requirements}
        if stored is not None and prior_receipt.get("requirements") != requirements:
            harness.store.update_agent_session(
                stored.model_copy(
                    update={
                        "metadata": {
                            **stored.metadata,
                            "nl_receipt": {**prior_receipt, "requirements": requirements},
                        }
                    }
                )
            )
    raise HTTPException(status_code=status_code, detail=detail) from exc


def _nl_intent_require(condition: bool, message: str) -> None:
    if not condition:
        raise ToolIntentMismatchError(message)


def _nl_rebuild_layout(document_id: str, intent: dict[str, Any], workflow: str):
    try:
        _nl_intent_require(intent.get("schema") == _NL_INTENT_SCHEMA, "NL intent schema mismatch")
        _nl_intent_require(intent.get("workflow") == workflow, "NL intent workflow mismatch")
        spec = load_diagram_spec(intent.get("spec"))
        _nl_intent_require(
            intent.get("spec") == spec.model_dump(mode="json"),
            "NL intent spec is not canonical",
        )
        _nl_intent_require(
            intent.get("spec_digest") == spec_digest(spec),
            "NL intent spec digest does not match its spec",
        )
        finalized = _finalize_spec_layout(spec)
        _nl_intent_require(
            intent.get("canonical_layout_digest") == finalized.canonical_layout_digest,
            "NL intent canonical layout digest mismatch",
        )
        _nl_intent_require(
            intent.get("layout_contract_version") == M7_LAYOUT_CONTRACT_VERSION,
            "NL intent layout contract mismatch",
        )
        selector_version = intent.get("port_selector_contract_version", "")
        _nl_intent_require(
            selector_version in {"", PORT_SELECTOR_CONTRACT_VERSION},
            "NL intent selector provenance mismatch",
        )
        rebuilt_selector_version = _selected_selector_version(finalized)
        _nl_intent_require(
            not rebuilt_selector_version or selector_version == rebuilt_selector_version,
            "NL intent selector provenance mismatch",
        )
        layout = materialize_canonical_layout(finalized, document_id=document_id)
        _nl_intent_require(
            intent.get("materialization_digest") == layout.materialization_digest,
            "NL intent materialization digest mismatch",
        )
        return spec, finalized, layout
    except ToolIntentMismatchError:
        raise
    except Exception as exc:
        raise ToolIntentMismatchError("NL intent cannot be rebuilt exactly") from exc


def _nl_transaction(intent: dict[str, Any]) -> TransactionRequest:
    try:
        transaction = TransactionRequest.model_validate(intent.get("transaction"))
        expected_revision = intent.get("expected_revision")
        _nl_intent_require(
            isinstance(expected_revision, int) and not isinstance(expected_revision, bool),
            "NL intent revision is invalid",
        )
        _nl_intent_require(
            transaction.expected_revision == expected_revision,
            "NL intent transaction revision mismatch",
        )
        _nl_intent_require(
            intent.get("transaction") == transaction.model_dump(mode="json"),
            "NL intent transaction is not canonical",
        )
        return transaction
    except ToolIntentMismatchError:
        raise
    except Exception as exc:
        raise ToolIntentMismatchError("NL intent transaction is invalid") from exc


def _nl_rebuild_draw_execution(document_id: str, intent: dict[str, Any]):
    spec, finalized, layout = _nl_rebuild_layout(document_id, intent, "nl-text-plan")
    transaction = _nl_transaction(intent)
    expected = materialized_transaction(
        layout,
        expected_revision=transaction.expected_revision,
        label=transaction.label,
    )
    _nl_intent_require(transaction == expected, "NL draw transaction does not match its layout")
    return spec, finalized, layout, transaction


def _nl_rebuild_edit_execution(
    service: DocumentService,
    document_id: str,
    intent: dict[str, Any],
    request: TextEditRequest,
):
    spec, finalized, layout = _nl_rebuild_layout(document_id, intent, "nl-text-edit")
    transaction = _nl_transaction(intent)
    expected_revision = transaction.expected_revision
    _nl_intent_require(
        request.expected_revision == expected_revision
        and intent.get("edited_from_revision") == expected_revision,
        "NL edit revision lineage mismatch",
    )
    _nl_intent_require(
        request.base_spec_digest == intent.get("edited_from_spec_digest"),
        "NL edit source digest lineage mismatch",
    )
    base_record = service.store.semantic_spec(document_id, expected_revision)
    _nl_intent_require(base_record is not None, "NL edit source is unavailable")
    _nl_intent_require(
        base_record.revision == expected_revision
        and base_record.spec_digest == intent.get("edited_from_spec_digest"),
        "NL edit source does not match the approved lineage",
    )
    prior = rebuild_expected_materialization(base_record)
    _nl_intent_require(
        intent.get("replaced_from_materialization_digest") == prior.materialization_digest,
        "NL edit replaced-materialization lineage mismatch",
    )
    expected = TransactionRequest(
        operations=replace_transaction_operations(prior, layout),
        expected_revision=expected_revision,
        label=transaction.label,
        source="system",
    )
    _nl_intent_require(transaction == expected, "NL edit transaction does not match its layout")
    return spec, finalized, layout, transaction, prior


def _apply_nl_request(
    *,
    service: DocumentService,
    harness: AgentHarnessService,
    diagnostics: DiagnosticLogger | None,
    document_id: str,
    request: TextPlanRequest | TextEditRequest,
    workflow: str,
    started: float,
):
    if request.dry_run:
        raise HTTPException(
            status_code=422,
            detail={"code": "approval_with_dry_run", "message": "dry-run cannot apply approval"},
        )
    intent = request.approval_intent
    session = None
    authorization_started = False
    tool_name = "draw_text_plan" if workflow == "nl-text-plan" else "edit_text_plan"
    try:
        approval = harness.store.get_tool_approval(request.approval_id or "")
        if approval is None:
            raise ToolApprovalNotFoundError(f"tool approval not found: {request.approval_id}")
        session = harness.get_session(approval.session_id)
        if workflow == "nl-text-plan":
            spec, finalized, layout, transaction = _nl_rebuild_draw_execution(
                document_id, intent or {}
            )
            write = _nl_draw_write(service, layout, transaction, spec)
            prior = None
        else:
            assert isinstance(request, TextEditRequest)
            spec, finalized, layout, transaction, prior = _nl_rebuild_edit_execution(
                service, document_id, intent or {}, request
            )
            write = _nl_edit_write(service, document_id, transaction, spec, prior, layout)
        execution = NLExecution(
            approval_intent=intent or {},
            transaction=transaction,
            write=write,
        )
        authorization_started = True
        authorized = harness.authorize(
            session_id=session.id,
            tool_name=tool_name,
            document_id=document_id,
            intent=intent or {},
            approval_id=approval.id,
            base_revision=transaction.expected_revision,
        )
        metadata = {
            "workflow": workflow,
            "layout_contract_version": M7_LAYOUT_CONTRACT_VERSION,
        }
        selector_version = (intent or {}).get("port_selector_contract_version", "")
        if selector_version:
            metadata["port_selector_contract_version"] = selector_version
        result = harness.apply_authorized(
            authorized,
            document_id,
            execution,
            metadata=metadata,
        )
    except HarnessError as exc:
        if not authorization_started and session is not None:
            raw_revision = (intent or {}).get("expected_revision")
            harness.reject(
                session_id=session.id,
                tool_name=tool_name,
                document_id=document_id,
                intent=intent or {},
                approval_id=approval.id,
                base_revision=(
                    raw_revision
                    if isinstance(raw_revision, int) and not isinstance(raw_revision, bool)
                    else None
                ),
                error_code=getattr(exc, "code", type(exc).__name__),
                metadata={
                    "workflow": workflow,
                    "layout_contract_version": M7_LAYOUT_CONTRACT_VERSION,
                },
            )
        _nl_fail_prepare_session(harness, service, document_id, session)
        return _raise_harness_error(exc)
    except DocumentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"document not found: {exc.args[0]}") from exc
    except MaterializationTargetNotEmptyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except MaterializationCanvasError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except PostCommitReconciliationError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "postcommit_reconciliation_failed",
                "message": str(exc),
                "committed": True,
                "document_id": document_id,
                "revision": exc.result.document.revision,
                "session_id": session.id,
                "approval_id": approval.id,
                "approval_required": False,
                "spec_digest": spec_digest(spec),
                "canonical_layout_digest": finalized.canonical_layout_digest,
                "materialization_digest": layout.materialization_digest,
                "reconciliation_problems": list(exc.problems),
                "retryable": False,
            },
        ) from exc
    except (RedrawTargetDriftError, MaterializationError, RevisionConflictError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except InvalidOperationError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    receipt = dict(session.metadata.get("nl_receipt") or {})
    history_entry = service.store.get_history_revision_detailed(document_id, result.document.revision)
    committed_diff = (
        semantic_diff_from_history_details(
            document_id,
            history_entry.get("details", {}),
            service.symbols,
        )
        if history_entry is not None
        else None
    )
    payload: dict[str, Any] = {
        "document_id": document_id,
        "committed": True,
        "revision": result.document.revision,
        "session_id": session.id,
        "approval_id": approval.id,
        "approval_required": False,
        "approval_intent": intent or {},
        "spec": spec.model_dump(mode="json"),
        "spec_digest": spec_digest(spec),
        "canonical_layout_digest": finalized.canonical_layout_digest,
        "materialization_digest": layout.materialization_digest,
        "quality": _quality_receipt(service, document_id),
        "semantic_diff": committed_diff,
        "notes": [],
        "skipped": [],
        "unknown_tags": [],
        "model": session.model,
        "latency_ms": round((perf_counter() - started) * 1000, 2),
        "question_count": 0,
        "judgment_count": 0,
        **receipt,
    }
    if workflow == "nl-text-edit":
        payload.update(
            {
                "edited_from_revision": intent.get("edited_from_revision") if intent else None,
                "edited_from_spec_digest": intent.get("edited_from_spec_digest", "") if intent else "",
                "replaced_from_materialization_digest": (
                    prior.materialization_digest if prior is not None else ""
                ),
            }
        )
    if diagnostics is not None:
        diagnostics.emit(
            "nl.text_plan.completed" if workflow == "nl-text-plan" else "nl.text_edit.completed",
            document_id=document_id,
            session_id=session.id,
            duration_ms=round((perf_counter() - started) * 1000, 2),
            committed=True,
            revision=result.document.revision,
            entity_count=len(spec.entities),
            connection_count=len(spec.connections),
            canonical_layout_digest=finalized.canonical_layout_digest,
            materialization_digest=layout.materialization_digest,
        )
    return TextPlanResult(**payload)


def _nl_draw_write(service, layout, transaction, spec):
    record = build_spec_record(
        spec,
        document_id=layout.document_id,
        revision=transaction.expected_revision,
        chain_versions=provenance_version_values(),
    )

    def write(context, state):
        return apply_materialized_layout(
            service,
            layout,
            expected_revision=transaction.expected_revision,
            audit=context,
            label=transaction.label,
            semantic_spec=record,
            state=state,
        )

    return write


def _nl_edit_write(service, document_id, transaction, spec, prior, layout):
    base_record = service.store.semantic_spec(document_id, transaction.expected_revision)
    _nl_intent_require(base_record is not None, "NL edit source is unavailable")

    def write(context, state):
        return apply_redraw(
            service,
            document_id=document_id,
            expected_revision=transaction.expected_revision,
            prior=prior,
            new=layout,
            new_spec=spec,
            base_record=base_record,
            audit=context,
            label=transaction.label,
            state=state,
        )

    return write


def _port_selectors_map(planned) -> dict[tuple[str, str], str]:
    """{(connection_id, role): raw selector phrase} from the planning result. The map
    travels beside the spec into the binding step; nothing here enters any digest."""

    selectors: dict[tuple[str, str], str] = {}
    for connection in planned.connections:
        if connection.chosen is None:
            continue
        if connection.source_port_selector:
            selectors[(connection.engineering_id, "source")] = connection.source_port_selector
        if connection.target_port_selector:
            selectors[(connection.engineering_id, "target")] = connection.target_port_selector
    return selectors


def _port_receipt(exc: PortBindingError, planned) -> dict:
    """The record the binder froze, completed with the planner's facts: the clause that
    asked, the tag it asked about. Binder-side it is built from frozen geometry only.

    The chain's connection id comes from the specification, whose edit-time ids may
    differ from the planner's clause ids, so the planner row is matched by endpoints.
    """

    model = exc.record.model()
    spec_connection = next(
        (c for c in planned.spec.connections if c.engineering_id == exc.connection_id),
        None,
    )
    endpoints = (
        (spec_connection.source_engineering_id, spec_connection.target_engineering_id)
        if spec_connection is not None
        else None
    )
    connection = next(
        (
            c
            for c in planned.connections
            if c.chosen is not None and c.chosen == endpoints
        ),
        None,
    ) or next(
        (c for c in planned.connections if c.engineering_id == exc.connection_id), None
    )
    if connection is not None:
        model["source_requirement"] = connection.phrase
        if connection.chosen and exc.role in ("source", "target"):
            end = connection.chosen[0] if exc.role == "source" else connection.chosen[1]
            model["element_tag"] = {
                e.engineering_id: e.tag for e in planned.spec.entities
            }.get(end, "")
    return model


def _resolved_spec_with_ports(spec, finalized):
    """The specification with every resolved port written back into its connection.

    A port a selector resolved is engineering identity, not conversation context: the
    stored source must rebind it explicitly, or a later redraw could not rebuild the
    drawing it claims to replace. Returns the untouched spec when nothing was inferred.
    """

    # Selected-only, frozen by the Q2 gate: an explicit port already lives in the spec;
    # an inferred_unique port stays a deterministic derivation and is NOT persisted --
    # one connection's selector must not rewrite how the rest of the drawing speaks.
    resolved_ids = {
        (binding.connection_id, binding.role): binding.port_id
        for binding in finalized.endpoint_bindings
        if binding.resolution == "selected"
    }

    def with_port(connection):
        source_port = connection.source_port_id or resolved_ids.get(
            (connection.engineering_id, "source"), ""
        )
        target_port = connection.target_port_id or resolved_ids.get(
            (connection.engineering_id, "target"), ""
        )
        if source_port == connection.source_port_id and target_port == connection.target_port_id:
            return connection
        return connection.model_copy(
            update={"source_port_id": source_port, "target_port_id": target_port}
        )

    updated = [with_port(connection) for connection in spec.connections]
    if all(updated[i] is spec.connections[i] for i in range(len(updated))):
        return spec
    return spec.model_copy(update={"connections": updated})


def _selected_selector_version(finalized) -> str:
    """Provenance stamp: a selected binding proves a selector was resolved this write."""

    if any(getattr(b, "resolution", "") == "selected" for b in finalized.endpoint_bindings):
        return PORT_SELECTOR_CONTRACT_VERSION
    return ""


def _finalize_spec_layout(
    spec,
    *,
    port_selectors: dict[tuple[str, str], str] | None = None,
    align_inline_flow: bool = False,
) -> Any:
    """The frozen deterministic chain, as the phase-2B/3 proofs run it: no coordinates in.

    Kept as one helper so the route reads as the pipeline it is; every stage is the proved
    module, and the caller never sees an intermediate layout it could mistake for the result.
    ``port_selectors`` travels beside the spec, never inside it: the selector is an input
    to resolution, the resolved port is the identity, and no digest may see the phrase.
    """

    from .m7_layout_materialization import engineering_label_text

    topology = adapt(load_diagram_spec(spec.model_dump(mode="json")))
    snapshot = freeze_symbol_geometry(entity.symbol_key for entity in spec.entities)
    staged = plan_semantic_layout(topology)
    placed = place_semantic_layout(staged)
    materialized = materialize_semantic_layout(placed, snapshot, port_selectors=port_selectors)
    if align_inline_flow:
        materialized = align_inline_flow_ports(materialized, snapshot)
    routed = route_semantic_layout(materialized, snapshot)
    annotated = annotate_semantic_layout(
        routed,
        {
            entity.engineering_id: engineering_label_text(
                name=entity.name, tag=entity.tag, symbol_key=entity.symbol_key
            )
            for entity in spec.entities
        },
    )
    canvassed = derive_semantic_canvas(annotated)
    return finalize_semantic_layout(canvassed, topology)


@dataclass(frozen=True)
class _TypesafePlanInput:
    """What the planner reads, so its ``plan`` signature stays the one the model planner has."""

    prompt: str
    typesafe_config: Any
    expected_revision: int | None = None


def _provider_fields(request: VisionPlanningRequest) -> dict[str, Any]:
    provider = request.provider
    return {
        "base_url": provider.base_url if provider else None,
        "model": provider.model if provider else None,
        "timeout_seconds": provider.timeout_seconds if provider else None,
        "api_key_present": bool(provider and provider.api_key),
        "reference_image_count": len(request.images),
        "require_visible_output": request.require_visible_output,
    }


def _enforce_visible_output_requirement(
    service: DocumentService,
    document_id: str,
    required: bool,
    compiled: CompiledSemanticTransaction,
) -> CompiledSemanticTransaction:
    """Apply the web-agent-only empty-canvas contract after permissive compilation.

    Generic semantic compilation remains valid for MCP and programmatic layer/system
    management. Callers must opt in when their user interaction explicitly requires
    a visible drawing result.
    """
    if not required or not compiled.assessment.valid:
        return compiled
    current = service.get_document(document_id)
    if current.elements or (compiled.assessment.resulting_element_count or 0) > 0:
        return compiled
    issue = AgentOperationIssue(
        operation_index=None,
        operation="transaction",
        code="empty_full_diagram",
        message=(
            "当前网页 Agent 请求要求生成可见图形，但编译结果只包含图层或系统等结构操作。"
            "请在同一事务中添加设备、管线或仪表。"
        ),
        field_path="transaction.operations",
        suggestions=[
            "添加至少一个真实设备、阀门、管线或仪表元素。",
            "如果用户只要求管理图层或系统，请将 require_visible_output 设为 false。",
        ],
    )
    assessment = compiled.assessment.model_copy(
        update={"valid": False, "issues": [*compiled.assessment.issues, issue]},
        deep=True,
    )
    return compiled.model_copy(
        update={"transaction": None, "assessment": assessment},
        deep=True,
    )


def _operation_types(plan, compiled) -> dict[str, Any]:
    return {
        "semantic_operation_types": [item.op for item in plan.transaction.operations],
        "compiled_operation_types": (
            [item.op for item in compiled.transaction.operations]
            if compiled.transaction is not None
            else []
        ),
        "annotation_metrics": (
            compiled.annotation_metrics.model_dump(mode="json")
            if compiled.annotation_metrics is not None
            else None
        ),
        "diagram_quality": (
            compiled.diagram_quality.model_dump(mode="json", by_alias=True)
            if compiled.diagram_quality is not None
            else None
        ),
    }


def _result(
    session_id: str,
    plan,
    compiled,
    *,
    attempt: int,
    parent_plan_id: str | None = None,
) -> SemanticAgentPlanResult:
    compiled_plan = (
        AgentPlan(explanation=plan.explanation, transaction=compiled.transaction)
        if compiled.transaction is not None
        else None
    )
    return SemanticAgentPlanResult(
        session_id=session_id,
        plan=plan,
        compiled_plan=compiled_plan,
        assessment=compiled.assessment,
        attempt=attempt,
        parent_plan_id=parent_plan_id,
        annotation_metrics=compiled.annotation_metrics,
        diagram_quality=compiled.diagram_quality,
    )


def _raise_service_error(exc: Exception):
    if isinstance(exc, DocumentNotFoundError):
        raise HTTPException(status_code=404, detail=f"document not found: {exc.args[0]}") from exc
    if isinstance(exc, RevisionConflictError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    raise HTTPException(status_code=422, detail=str(exc)) from exc


def _validate_title_block_dict(
    service: DocumentService, title_block: Mapping[str, str]
) -> str | None:
    unknown = sorted(set(title_block) - TITLE_BLOCK_SLOT_SET)
    if unknown:
        raise ValueError(f"标题栏包含未登记字段：{unknown}")
    signatures = [str(title_block.get(key, "")).strip() for key in SIGNOFF_SLOTS]
    record_id = str(title_block.get("approval_record_id", "")).strip()
    if not any(signatures) and not record_id:
        return None
    if not record_id:
        raise ValueError("签审内容必须绑定真实人工审批记录。")
    approval = service.store.get_tool_approval(record_id)
    if approval is None or approval.status not in {"approved", "consumed"} or not approval.resolved_by:
        raise ValueError("签审批记录不存在或尚未由人工批准。")
    if any(signatures) and str(title_block.get("approved_by", "")).strip() != approval.resolved_by:
        raise ValueError("标题栏批准人与真实审批记录中的批准人不一致。")
    return approval.resolved_by


def _validate_title_block(service: DocumentService, request: AgentDrawingRequest) -> None:
    _validate_title_block_dict(service, request.title_block)


def _agent_drawing_quality(service: DocumentService, document: Document) -> dict[str, Any]:
    report = DraftingEngine(service).report_document(document)
    issues = [*report.gate.blockers, *report.gate.drawing_issues]
    return {
        "passed": report.gate.passed,
        "score": report.score,
        "issues": [
            {"code": item.code, "message": item.message, "elements": item.element_ids}
            for item in issues[:15]
        ],
    }


def _quality_receipt_for_document(service: DocumentService, document) -> dict[str, Any]:
    from .drafting_engine import DraftingEngine

    report = DraftingEngine(service).report_document(document)
    return {
        "score": report.score,
        "passed": report.gate.passed,
        "target_score": report.gate.target_score,
        "blocker_count": len(report.gate.blockers),
        "issue_codes": sorted({finding.code for finding in report.gate.blockers}),
        "engine_version": report.engine_version,
        "revision": document.revision,
    }


def _quality_receipt(service: DocumentService, document_id: str) -> dict[str, Any]:
    """DI-1-D4: read the committed drawing's quality without another engineering write."""

    return _quality_receipt_for_document(service, service.get_document(document_id))


PLANNER_IDENTITY = "semantic-agent/plan-v2"


def _record_proposal_evidence(
    harness: AgentHarnessService,
    *,
    session_id: str,
    document_id: str,
    plan,
    compiled,
    request: VisionPlanningRequest,
) -> None:
    """Persist what was proposed, before anyone can replan on top of it.

    Recorded whenever the compiler performed per-operation accounting, which is exactly the
    case that used to leave no trace. The row keeps the *submitted* operations, not the
    accepted ones, because the difference between them is the finding.
    """

    assessment = compiled.assessment
    previous = harness.latest_synthesis_proposal_evidence(session_id)
    attempt = previous.proposal_attempt_index + 1 if previous is not None else 0
    provider = request.provider
    common = {
        "session_id": session_id,
        "document_id": document_id,
        "proposal_attempt_index": attempt,
        "raw_proposed_operations": [
            operation.model_dump(mode="json") for operation in plan.transaction.operations
        ],
        "provider_class": "llm" if provider is not None and provider.base_url else "unknown",
        "model": (provider.model if provider is not None and provider.model else ""),
        "planner_identity": PLANNER_IDENTITY,
        "compiler_version": COMPILER_VERSION,
        "assessment": assessment.model_dump(mode="json"),
    }
    if assessment.operation_accounting == "evaluated":
        evidence = build_proposal_evidence(
            **common,
            accepted_operation_count=assessment.accepted_operation_count,
            compiled_operation_count=assessment.compiled_operation_count,
            rejected_operations=list(assessment.rejected_operations),
            validity="valid" if assessment.valid else "invalid",
        )
    else:
        # The proposal still reached a terminal state, so the raw submission is durable
        # evidence in its own right. No count is invented for a plan the compiler never
        # examined operation by operation; the reason it stopped is recorded instead. The
        # compiler already put that reason on the assessment, so the record and the client
        # read the same sentence rather than two renderings of it.
        first_issue = assessment.issues[0] if assessment.issues else None
        reason = assessment.global_failure_reason or (
            first_issue.code if first_issue is not None else "not_evaluated"
        )
        evidence = build_not_evaluated_evidence(
            **common,
            global_failure_reason=reason,
        )
    harness.record_synthesis_proposal_evidence(evidence)


def _with_harness_context(
    service: DocumentService,
    document_id: str,
    request: VisionPlanningRequest,
):
    document = service.get_document(document_id)
    harness = build_agent_harness_context(document, service.symbols)
    context = "\n\n".join(
        part
        for part in (
            request.context.strip(),
            "Automatic P&ID-Agent Harness Context:\n"
            + json.dumps(harness, ensure_ascii=False, separators=(",", ":")),
        )
        if part
    )
    return request.model_copy(update={"context": context})


def create_semantic_agent_router(
    service: DocumentService,
    planner: SemanticAgentPlanner,
    diagnostics: DiagnosticLogger | None = None,
    harness: AgentHarnessService | None = None,
    *,
    nl_actor: str = "web-user",
    nl_surface: str = "rest",
) -> APIRouter:
    router = APIRouter(prefix="/api/v2", tags=["P&ID-Agent semantic planning"])
    compiler = PermissiveSemanticTransactionCompiler(service)
    harness = harness or AgentHarnessService(
        service=service,
        store=service.store,
        registry=get_default_tool_registry(),
        diagnostics=diagnostics,
    )

    def start_session(document_id: str, request: VisionPlanningRequest):
        provider = request.provider
        return harness.create_session(
            AgentSessionCreateRequest(
                document_id=document_id,
                actor="web-user",
                provider=provider.base_url if provider and provider.base_url else "",
                model=provider.model if provider and provider.model else "",
                metadata={"surface": "rest", "workflow": "semantic-agent"},
            )
        )

    @router.get("/agent/semantic-tool-schema")
    def semantic_tool_schema():
        definition = get_default_tool_registry().require("plan_pid_agent_semantic_transaction")
        return definition.llm_tool_schema()

    @router.get("/agent/drawing-guide")
    def external_drawing_guide():
        return drawing_guide()

    @router.get("/agent/plant-layout-guide")
    def external_plant_layout_guide():
        return plant_layout_guide()

    @router.post("/agent/draw-plant-layout", status_code=201)
    def draw_plant_layout(request: AgentPlantLayoutRequest):
        document_id = new_id("doc")
        try:
            if not request.name.strip():
                raise ValueError("请输入图纸名称。")
            base_spec = resolve_base_plant_layout_spec(request)
            merged_title_block = {**base_spec.title_block, **request.title_block}
            approved_by = _validate_title_block_dict(service, merged_title_block)
            resolved_spec = merge_plant_layout_spec(
                base_spec,
                request,
                merged_title_block=merged_title_block,
                approved_by=approved_by,
                document_id=document_id,
            )
            composed = compose_dttn_plant_layout_sheet(resolved_spec, validate=False)
            create = CreateDocumentRequest(
                name=composed.name,
                width=composed.canvas.width,
                height=composed.canvas.height,
                metadata=dict(composed.metadata),
            )
            operations = [AddElementOperation(element=el) for el in composed.elements]
            staged = service.preview_document_creation(
                create, operations, document_id=document_id
            )
        except (ValidationError, ValueError, InvalidOperationError) as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "invalid_plant_layout_spec", "message": str(exc)},
            ) from exc

        report = validate_plant_layout(resolved_spec, staged)
        validation = serialize_plant_layout_validation(report)
        digest = plant_layout_spec_digest(resolved_spec)
        receipt = {
            "spec_digest": digest,
            "canvas": {"width": staged.canvas.width, "height": staged.canvas.height},
            "element_count": len(staged.elements),
            "validation": validation,
        }
        if request.dry_run:
            return JSONResponse({"committed": False, **receipt})
        if not report.passed:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "plant_layout_validation_failed",
                    "message": "1:100 厂房平面布置图几何校验未通过，请按检查意见调整后重试。",
                    "validation": validation,
                },
            )
        audit = AuditContext(
            actor="external-agent",
            surface="rest",
            tool_name=PLANT_LAYOUT_TOOL,
            metadata={
                PLANT_LAYOUT_AUDIT_KEY: {
                    "task_id": request.task_id,
                    "guide_version": PLANT_LAYOUT_GUIDE_VERSION,
                    "preset": request.preset,
                    "paper_size": resolved_spec.paper_size,
                    "spec_digest": digest,
                    "spec": resolved_spec.model_dump(mode="json", exclude={"document_id"}),
                }
            },
        )
        try:
            result = service.create_document_with_operations(
                create,
                document_id=document_id,
                operations=operations,
                label="Agent 1:100 厂房平面布置图",
                source="system",
                audit=audit,
            )
        except InvalidOperationError as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "invalid_plant_layout_document", "message": str(exc)},
            ) from exc
        return {
            "committed": True,
            "document_id": document_id,
            "revision": result.document.revision,
            **receipt,
        }

    @router.post("/agent/draw-spec", status_code=201)
    def draw_diagram_spec(request: AgentDrawingRequest):
        document_id = new_id("doc")
        try:
            if not request.name.strip():
                raise ValueError("请输入图纸名称。")
            _validate_title_block(service, request)
            spec = check_drawing_intent(request)
            finalized = _finalize_spec_layout(spec, align_inline_flow=True)
            resolved = _resolved_spec_with_ports(spec, finalized)
            if resolved is not spec:
                finalized = _finalize_spec_layout(resolved, align_inline_flow=True)
            layout = materialize_canonical_layout(finalized, document_id=document_id)
            sheet = build_agent_drawing_sheet(layout, resolved, request)
            create = CreateDocumentRequest(
                name=request.name.strip(),
                width=sheet.width,
                height=sheet.height,
                metadata=dict(sheet.metadata),
            )
            staged = service.preview_document_creation(
                create, sheet.operations, document_id=document_id
            )
        except (ValueError, MaterializationError, InvalidOperationError) as exc:
            raise HTTPException(
                status_code=422, detail={"code": "invalid_drawing_spec", "message": str(exc)}
            ) from exc

        quality = _agent_drawing_quality(service, staged)
        receipt = {
            "spec_digest": spec_digest(resolved),
            "canvas": {"width": sheet.width, "height": sheet.height},
            "connection_count": len(resolved.connections),
            "interface_count": len(request.interfaces),
            "quality": quality,
        }
        if request.dry_run:
            return JSONResponse({"committed": False, **receipt})
        if not quality["passed"]:
            raise HTTPException(
                status_code=422,
                detail={"code": "drawing_quality_failed",
                        "message": "图面预检未通过，请按检查意见调整或分幅。", **quality},
            )
        source = build_spec_record(
            resolved, document_id=document_id, revision=0, chain_versions=provenance_version_values()
        )
        audit = with_materialization_provenance(
            layout,
            AuditContext(
                actor="external-agent",
                surface="rest",
                tool_name=DRAWING_TOOL,
                metadata={
                    DRAWING_AUDIT_KEY: {
                        "task_id": request.task_id,
                        "guide_version": DRAWING_GUIDE_VERSION,
                        "interfaces": [item.model_dump(mode="json") for item in request.interfaces],
                        "pipe_notes": request.pipe_notes,
                        "paper_size": request.paper_size,
                        "title_block": request.title_block,
                        "general_notes": request.general_notes,
                        "revisions": request.revisions,
                        "skid_groups": request.skid_groups,
                    }
                },
            ),
        )
        try:
            result = service.create_document_with_operations(
                create,
                document_id=document_id,
                operations=sheet.operations,
                label="Agent 结构化制图",
                source="system",
                audit=audit,
                semantic_spec=source,
            )
        except InvalidOperationError as exc:
            raise HTTPException(
                status_code=422, detail={"code": "invalid_drawing_layout", "message": str(exc)}
            ) from exc
        return {
            "committed": True,
            "document_id": document_id,
            "revision": result.document.revision,
            **receipt,
        }

    def _export_verified_plant_layout(
        document: Document, revision: int, evidence: dict[str, Any]
    ) -> Response:
        guide_version = str(evidence.get("guide_version", ""))
        task_id = str(evidence.get("task_id", "")).strip()
        raw_spec = evidence.get("spec")
        if (
            guide_version != PLANT_LAYOUT_GUIDE_VERSION
            or not task_id
            or not isinstance(raw_spec, dict)
        ):
            raise HTTPException(
                status_code=422, detail="本版平面布置图制图记录不完整，请重新编制。"
            )
        try:
            stored_spec = PlantLayoutSpec.model_validate(raw_spec).model_copy(
                update={"document_id": document.id}
            )
            approved_by = _validate_title_block_dict(service, stored_spec.title_block)
            for row in stored_spec.revisions:
                rev_approver = str(row.get("approved_by", "")).strip()
                if rev_approver and rev_approver != (approved_by or ""):
                    raise ValueError("版次批准人与真实人工审批记录不一致。")
            computed_digest = plant_layout_spec_digest(stored_spec)
            recorded_digest = str(evidence.get("spec_digest", "")).strip()
            if recorded_digest and computed_digest != recorded_digest:
                raise ValueError("平面布置图规格摘要与已登记审计记录不一致。")
            composed = compose_dttn_plant_layout_sheet(stored_spec, validate=False)
            expected_document = service.preview_document_creation(
                CreateDocumentRequest(
                    name=composed.name,
                    width=composed.canvas.width,
                    height=composed.canvas.height,
                    metadata=dict(composed.metadata),
                ),
                [AddElementOperation(element=el) for el in composed.elements],
                document_id=document.id,
            )
        except (ValidationError, ValueError, InvalidOperationError) as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "plant_layout_source_mismatch", "message": str(exc)},
            ) from exc

        if (
            expected_document.elements != document.elements
            or expected_document.canvas != document.canvas
            or expected_document.layers != document.layers
            or expected_document.systems != document.systems
        ):
            raise HTTPException(
                status_code=422, detail="本版平面布置图与已登记的厂房布置规格不符。"
            )
        report = validate_plant_layout(stored_spec, document)
        if not report.passed:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "plant_layout_validation_failed",
                    "message": "1:100 厂房平面布置图几何校验未通过。",
                    "validation": serialize_plant_layout_validation(report),
                },
            )
        content = render_svg(document, service.symbols).encode("utf-8")
        return Response(
            content,
            media_type="image/svg+xml",
            headers={
                "X-PID-Drawing-Task": task_id,
                "X-PID-Drawing-Revision": str(revision),
                "X-PID-Drawing-Guide": guide_version,
                "X-PID-Drawing-Spec-SHA256": computed_digest,
                "X-PID-Drawing-SHA256": hashlib.sha256(content).hexdigest(),
                "X-PID-Drawing-Score": "100",
                "X-PID-Drawing-Connections": "0",
            },
        )

    @router.get("/documents/{document_id}/agent/verified.svg")
    def export_verified_agent_drawing(document_id: str, revision: int = Query(ge=0)):
        try:
            document = service.get_document(document_id)
        except DocumentNotFoundError as exc:
            raise HTTPException(status_code=404, detail="找不到该图纸。") from exc
        if document.revision != revision:
            raise HTTPException(status_code=409, detail="图纸版次已变更，请核对当前版。")
        audit = service.store.get_audit_record_for_revision(document_id, revision)
        if audit is not None and audit.tool_name == PLANT_LAYOUT_TOOL:
            evidence = audit.evidence.get("metadata", {}).get(PLANT_LAYOUT_AUDIT_KEY, {})
            return _export_verified_plant_layout(document, revision, evidence)
        source = service.store.semantic_spec(document_id, revision)
        if source is None or audit is None or audit.tool_name != DRAWING_TOOL:
            raise HTTPException(status_code=422, detail="本版缺少结构化制图记录，请重新编制。")
        evidence = audit.evidence.get("metadata", {}).get(DRAWING_AUDIT_KEY, {})
        guide_version = evidence.get("guide_version", LEGACY_DRAWING_GUIDE_VERSION)
        if guide_version not in {DRAWING_GUIDE_VERSION, LEGACY_DRAWING_GUIDE_VERSION}:
            raise HTTPException(status_code=422, detail="本版制图规则无法确认，请重新编制。")
        full_sheet = guide_version == DRAWING_GUIDE_VERSION
        try:
            request = AgentDrawingRequest(
                name=document.name,
                task_id=evidence.get("task_id", ""),
                interfaces=evidence.get("interfaces"),
                pipe_notes=evidence.get("pipe_notes", {}),
                paper_size=evidence.get("paper_size"),
                title_block=evidence.get("title_block") or {},
                general_notes=evidence.get("general_notes") or [],
                revisions=evidence.get("revisions") or [],
                skid_groups=evidence.get("skid_groups") or [],
                spec=source.spec.model_dump(mode="json"),
            )
            spec = check_drawing_intent(request, full_sheet=full_sheet)
            layout = materialize_canonical_layout(
                _finalize_spec_layout(spec, align_inline_flow=True), document_id=document_id
            )
            if full_sheet:
                sheet = build_agent_drawing_sheet(layout, spec, request)
                expected_document = service.preview_document_creation(
                    CreateDocumentRequest(
                        name=document.name,
                        width=sheet.width,
                        height=sheet.height,
                        metadata=dict(sheet.metadata),
                    ),
                    sheet.operations, document_id=document_id,
                )
                mismatch = (
                    expected_document.elements != document.elements
                    or expected_document.canvas != document.canvas
                    or expected_document.layers != document.layers
                    or expected_document.systems != document.systems
                )
                expected_elements = expected_document.elements
            else:
                mismatch = bool(materialization_matches_document(layout, document))
                expected_elements = [getattr(op, "element", None) for op in layout.operations]
        except (ValueError, MaterializationError, InvalidOperationError) as exc:
            raise HTTPException(
                status_code=422, detail={"code": "drawing_source_mismatch", "message": str(exc)}
            ) from exc
        expected = {
            item.id: (item.source, item.target)
            for item in expected_elements
            if isinstance(item, ConnectorElement)
        }
        actual = {
            item.id: (item.source, item.target)
            for item in document.elements
            if isinstance(item, ConnectorElement)
        }
        if expected != actual or mismatch:
            raise HTTPException(status_code=422, detail="本版图纸与已登记的符号、连接或标注不符。")
        quality = _agent_drawing_quality(service, document)
        if not quality["passed"]:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "drawing_quality_failed",
                    "message": "图面检查未通过，请按位置处理意见。",
                    **quality,
                },
            )
        # The layout unit is 12 px for annotations. Export at 18 CSS px
        # while retaining the established symbol proportions and clearances.
        content = render_svg(document, service.symbols, viewport_scale=DRAWING_EXPORT_SCALE).encode(
            "utf-8"
        )
        return Response(
            content,
            media_type="image/svg+xml",
            headers={
                "X-PID-Drawing-Task": evidence["task_id"],
                "X-PID-Drawing-Revision": str(revision),
                "X-PID-Drawing-Guide": guide_version,
                "X-PID-Drawing-Spec-SHA256": source.spec_digest,
                "X-PID-Drawing-SHA256": hashlib.sha256(content).hexdigest(),
                "X-PID-Drawing-Score": str(quality["score"]),
                "X-PID-Drawing-Connections": str(len(actual)),
            },
        )

    @router.get("/documents/{document_id}/agent/harness-context")
    def agent_harness_context(document_id: str):
        try:
            return build_agent_harness_context(service.get_document(document_id), service.symbols)
        except DocumentNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"document not found: {exc.args[0]}") from exc

    @router.post(
        "/documents/{document_id}/transactions/analyze",
        response_model=AgentTransactionAssessment,
    )
    def analyze_low_level_transaction(document_id: str, request: TransactionRequest):
        try:
            return analyze_transaction(service, document_id, request)
        except DocumentNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"document not found: {exc.args[0]}") from exc

    @router.post(
        "/documents/{document_id}/agent/plan-v2",
        response_model=SemanticAgentPlanResult,
    )
    def plan_semantic_transaction(document_id: str, request: VisionAgentGenerateRequest):
        started = perf_counter()
        try:
            session = start_session(document_id, request)
        except Exception as exc:
            return _raise_harness_error(exc)
        if diagnostics is not None:
            diagnostics.emit(
                "llm.semantic_plan.started",
                document_id=document_id,
                expected_revision=request.expected_revision,
                prompt_chars=len(request.prompt),
                context_chars=len(request.context),
                **_provider_fields(request),
            )
        try:
            prepared_request = _with_harness_context(service, document_id, request)
            plan = planner.plan(document_id, prepared_request)
            compiled = compiler.compile(document_id, plan.transaction)
            compiled = _enforce_visible_output_requirement(
                service, document_id, request.require_visible_output, compiled
            )
            _record_proposal_evidence(
                harness,
                session_id=session.id,
                document_id=document_id,
                plan=plan,
                compiled=compiled,
                request=request,
            )
        except PlannerError as exc:
            if diagnostics is not None:
                diagnostics.emit(
                    "llm.semantic_plan.failed",
                    document_id=document_id,
                    duration_ms=round((perf_counter() - started) * 1000, 2),
                    error_code=exc.code,
                    provider_status=exc.provider_status,
                    error=exc,
                )
            raise HTTPException(status_code=exc.status_code, detail=exc.detail()) from exc
        except DocumentNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"document not found: {exc.args[0]}") from exc

        if diagnostics is not None:
            diagnostics.emit(
                "llm.semantic_plan.completed",
                document_id=document_id,
                plan_id=plan.plan_id,
                duration_ms=round((perf_counter() - started) * 1000, 2),
                valid=compiled.assessment.valid,
                stage=compiled.assessment.stage,
                semantic_operation_count=len(plan.transaction.operations),
                compiled_operation_count=compiled.assessment.compiled_operation_count,
                issue_codes=[item.code for item in compiled.assessment.issues],
                affected_element_ids=compiled.assessment.affected_element_ids,
                **_operation_types(plan, compiled),
            )
        return _result(session.id, plan, compiled, attempt=0)

    # -- TypeSafe: configure the key, prove it works, then draw with judgments ------------------ #

    @router.get("/provider/typesafe/status")
    def typesafe_provider_status(api_key: str | None = None, base_url: str | None = None,
                                 model: str | None = None):
        """Whether a call would be possible -- reported without making one and without the key."""

        return typesafe_status(api_key=api_key, base_url=base_url, model=model)

    @router.post("/provider/typesafe/verify")
    def verify_typesafe_provider(request: TypesafeVerifyRequest):
        """Ask TypeSafe one real judgment, because "a key is configured" is not "the key works"."""

        try:
            config = resolve_typesafe_config(
                api_key=request.api_key,
                base_url=request.base_url,
                model=request.model,
                timeout_seconds=request.timeout_seconds,
            )
            return {"ok": True, **config.describe(), **TypesafeClient(config).verify()}
        except TypesafeError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail()) from exc

    @router.post(
        "/documents/{document_id}/agent/typesafe-plan",
        response_model=SemanticAgentPlanResult,
    )
    def plan_with_typesafe(document_id: str, request: TypesafePlanRequest):
        """Draw by judgment: the same plan envelope, chosen by System One instead of generated."""

        started = perf_counter()
        try:
            typesafe_config = resolve_typesafe_config(
                api_key=request.api_key,
                base_url=request.base_url,
                model=request.model,
                timeout_seconds=request.timeout_seconds,
            )
            session = harness.create_session(
                AgentSessionCreateRequest(
                    document_id=document_id,
                    actor="web-user",
                    provider=typesafe_config.base_url,
                    model=typesafe_config.model,
                    metadata={"surface": "rest", "workflow": "typesafe-drawing"},
                )
            )
            planner = TypesafeSemanticPlanner(
                service, service.symbols, confidence_floor=request.confidence_floor
            )
            plan = planner.plan(
                document_id,
                _TypesafePlanInput(
                    prompt=request.prompt,
                    typesafe_config=typesafe_config,
                    expected_revision=request.expected_revision,
                ),
            )
            compiled = compiler.compile(document_id, plan.transaction)
            compiled = _enforce_visible_output_requirement(
                service, document_id, request.require_visible_output, compiled
            )
        except TypesafeError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail()) from exc
        except PlannerError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail()) from exc
        except DocumentNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"document not found: {exc.args[0]}") from exc
        if diagnostics is not None:
            diagnostics.emit(
                "llm.semantic_plan.completed",
                document_id=document_id,
                plan_id=plan.plan_id,
                backend="typesafe",
                duration_ms=round((perf_counter() - started) * 1000, 2),
                valid=compiled.assessment.valid,
                stage=compiled.assessment.stage,
                semantic_operation_count=len(plan.transaction.operations),
                compiled_operation_count=compiled.assessment.compiled_operation_count,
                issue_codes=[item.code for item in compiled.assessment.issues],
                **_operation_types(plan, compiled),
            )
        return _result(session.id, plan, compiled, attempt=0)

    # -- Natural-language surface: one sentence in, one governed revision out ------------------- #

    @router.get("/documents/{document_id}/nl-source", response_model=NlSourceResult)
    def get_nl_source(document_id: str):
        """DI-1-D4: whether the current revision carries an editable NL semantic source.

        GET-only, zero audit write, zero engineering mutation. A current revision without
        its companion source answers available=false (the edit surface's 422
        semantic_source_unavailable twin, minus the error); historical rows never fill in.
        """

        try:
            service.get_document(document_id)  # 404 for a ghost, same as the write paths
        except DocumentNotFoundError as exc:
            raise HTTPException(
                status_code=404, detail=f"document not found: {exc.args[0]}"
            ) from exc
        record = service.store.latest_semantic_spec(document_id)
        if record is None:
            return NlSourceResult(document_id=document_id, available=False)
        return NlSourceResult(
            document_id=document_id,
            available=True,
            revision=record.revision,
            spec_digest=record.spec_digest,
        )
    @router.post(
        "/documents/{document_id}/agent/text-plan",
        response_model=TextPlanResult,
    )
    def plan_text_drawing(document_id: str, request: TextPlanRequest, http_response: Response):
        """Prepare an exact NL draw intent, or apply it after a human resolves approval."""

        started = perf_counter()
        if request.approval_id is not None:
            return _apply_nl_request(
                service=service,
                harness=harness,
                diagnostics=diagnostics,
                document_id=document_id,
                request=request,
                workflow="nl-text-plan",
                started=started,
            )

        session = None
        try:
            typesafe_config = resolve_typesafe_config(
                api_key=request.api_key,
                base_url=request.base_url,
                model=request.model,
                timeout_seconds=request.timeout_seconds,
            )
            service.get_document(document_id)
            session = harness.create_session(
                AgentSessionCreateRequest(
                    document_id=document_id,
                    actor=nl_actor,
                    provider=typesafe_config.base_url,
                    model=typesafe_config.model,
                    metadata={
                        "surface": nl_surface,
                        "workflow": "nl-text-plan",
                        "terminal_on_refusal": True,
                        "dry_run": request.dry_run,
                    },
                )
            )
            planner = TypesafeDiagramSpecPlanner(
                service.symbols, confidence_floor=request.confidence_floor
            )
            planned = planner.plan(request.sentence, typesafe_config=typesafe_config)
            if not request.dry_run and planned.completeness != "complete":
                raise HTTPException(
                    status_code=422,
                    detail={
                        "code": (
                            "typesafe_spec_partial"
                            if planned.completeness == "partial"
                            else "typesafe_spec_no_device"
                        ),
                        "completeness": planned.completeness,
                        "sentence": request.sentence.strip(),
                        "skipped": list(planned.skipped),
                        "unknown_tags": list(planned.unknown_tags),
                        "undelivered": list(planned.undelivered),
                        "catalog_gaps": [dict(gap) for gap in planned.catalog_gaps],
                        "requirements": requirements_payload(planned.requirements),
                        "spec_digest": spec_digest(planned.spec),
                    },
                )
            selectors = _port_selectors_map(planned)
            finalized = _finalize_spec_layout(planned.spec, port_selectors=selectors)
            planned = with_port_bindings(planned, finalized)
            selector_version = _selected_selector_version(finalized)
            if selectors:
                planned = dataclass_replace(
                    planned, spec=_resolved_spec_with_ports(planned.spec, finalized)
                )
                finalized = _finalize_spec_layout(planned.spec)
            layout = materialize_canonical_layout(finalized, document_id=document_id)
            payload: dict[str, Any] = {
                "document_id": document_id,
                "committed": False,
                "revision": None,
                "spec": planned.spec.model_dump(mode="json"),
                "canonical_layout_digest": finalized.canonical_layout_digest,
                "materialization_digest": layout.materialization_digest,
                "spec_digest": spec_digest(planned.spec),
                **_nl_receipt(planned),
            }
            current = service.get_document(document_id)
            require_empty_target(current)
            require_document_canvas(current, layout)
            transaction = materialized_transaction(
                layout,
                expected_revision=current.revision,
                label=f"NL 出图：{request.sentence.strip()[:40]}",
            )
            preview_diff, preview_document = preview_transaction_evidence(
                service, document_id, transaction
            )
            payload["semantic_diff"] = preview_diff
            if not request.dry_run:
                payload["quality"] = _quality_receipt_for_document(service, preview_document)
            if request.dry_run:
                session = _nl_attach_receipt(harness, session, planned)
                harness.complete_session(session.id, end_revision=current.revision)
                return TextPlanResult(**payload, **_nl_prepare_governance(session))

            intent = {
                "schema": _NL_INTENT_SCHEMA,
                "workflow": "nl-text-plan",
                "expected_revision": current.revision,
                "transaction": transaction.model_dump(mode="json"),
                "spec": planned.spec.model_dump(mode="json"),
                "spec_digest": spec_digest(planned.spec),
                "requirements": requirements_payload(planned.requirements),
                "canonical_layout_digest": finalized.canonical_layout_digest,
                "materialization_digest": layout.materialization_digest,
                "layout_contract_version": M7_LAYOUT_CONTRACT_VERSION,
                "port_selector_contract_version": selector_version,
            }
            session = _nl_attach_receipt(harness, session, planned)
            approval = harness.request_approval(
                session.id,
                ToolApprovalCreateRequest(
                    tool_name="draw_text_plan",
                    document_id=document_id,
                    intent=intent,
                    requested_by=nl_actor,
                    reason="Review the exact NL draw transaction and layout digests before commit.",
                ),
            )
        except PortBindingError as exc:
            receipt = _port_receipt(exc, planned) if exc.record is not None else None
            if receipt is not None:
                planned = dataclass_replace(
                    planned,
                    requirements=with_port_ambiguities(planned.requirements, [receipt]),
                )
            if request.dry_run and receipt is not None:
                current = service.get_document(document_id)
                session = _nl_attach_receipt(harness, session, planned)
                harness.complete_session(session.id, end_revision=current.revision)
                return TextPlanResult(
                    document_id=document_id,
                    committed=False,
                    revision=None,
                    spec=planned.spec.model_dump(mode="json"),
                    canonical_layout_digest="",
                    materialization_digest="",
                    spec_digest=spec_digest(planned.spec),
                    port_ambiguities=[receipt],
                    **{**_nl_receipt(planned), "completeness": "partial"},
                    **_nl_prepare_governance(session),
                )
            detail: Any = f"这句话规划出的图纸引擎目前画不了：{exc}"
            if receipt is not None:
                detail = {
                    "code": "port_ambiguity",
                    "completeness": "partial",
                    "sentence": request.sentence.strip(),
                    "skipped": list(planned.skipped),
                    "unknown_tags": list(planned.unknown_tags),
                    "undelivered": list(planned.undelivered),
                    "catalog_gaps": [dict(gap) for gap in planned.catalog_gaps],
                    "requirements": requirements_payload(planned.requirements),
                    "port_ambiguities": [receipt],
                }
            _raise_nl_prepare_error(
                exc=exc,
                harness=harness,
                service=service,
                document_id=document_id,
                session=session,
                dry_run=request.dry_run,
                source=request.sentence,
                status_code=422,
                detail=detail,
            )
        except (SemanticTopologyIngressError, SymbolGeometryError) as exc:
            _raise_nl_prepare_error(
                exc=exc,
                harness=harness,
                service=service,
                document_id=document_id,
                session=session,
                dry_run=request.dry_run,
                source=request.sentence,
                status_code=422,
                detail=f"这句话规划出的图纸引擎目前画不了：{exc}",
            )
        except (
            HTTPException,
            TypesafeError,
            DocumentNotFoundError,
            MaterializationError,
            RevisionConflictError,
            HarnessError,
        ) as exc:
            _raise_nl_prepare_error(
                exc=exc,
                harness=harness,
                service=service,
                document_id=document_id,
                session=session,
                dry_run=request.dry_run,
                source=request.sentence,
            )

        http_response.status_code = 202
        return TextPlanResult(
            **payload,
            session_id=session.id,
            approval_id=approval.id,
            approval_required=True,
            approval_intent=intent,
        )

    # -- Natural-language edit: the second sentence edits the stored spec, the drawing is
    #    replaced whole, in one governed transaction. ------------------------------------------------ #

    @router.post(
        "/documents/{document_id}/agent/text-edit",
        response_model=TextPlanResult,
    )
    def edit_text_drawing(document_id: str, request: TextEditRequest, http_response: Response):
        """Prepare an exact semantic-source redraw, or apply its approved intent."""

        started = perf_counter()
        if request.approval_id is not None:
            return _apply_nl_request(
                service=service,
                harness=harness,
                diagnostics=diagnostics,
                document_id=document_id,
                request=request,
                workflow="nl-text-edit",
                started=started,
            )

        session = None
        try:
            typesafe_config = resolve_typesafe_config(
                api_key=request.api_key,
                base_url=request.base_url,
                model=request.model,
                timeout_seconds=request.timeout_seconds,
            )
            service.get_document(document_id)
            session = harness.create_session(
                AgentSessionCreateRequest(
                    document_id=document_id,
                    actor=nl_actor,
                    provider=typesafe_config.base_url,
                    model=typesafe_config.model,
                    metadata={
                        "surface": nl_surface,
                        "workflow": "nl-text-edit",
                        "terminal_on_refusal": True,
                        "dry_run": request.dry_run,
                    },
                )
            )
            record = service.store.latest_semantic_spec(document_id)
            if record is None:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "code": "semantic_source_unavailable",
                        "message": (
                            "这张图纸没有可编辑的语义源：它可能早于语义源存储，或不是由"
                            "自然语言出图创建。v1 不从图元反推语义源。"
                        ),
                    },
                )
            if record.revision != request.expected_revision:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "semantic_source_stale",
                        "message": (
                            f"语义源停在 r{record.revision}，请求基于 r{request.expected_revision}。"
                            "请基于当前 revision 重新读图后再编辑。"
                        ),
                        "current_revision": record.revision,
                    },
                )
            if record.spec_digest != request.base_spec_digest:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "semantic_source_stale",
                        "message": "base_spec_digest 与当前语义源不符，请求读的源已过期。",
                        "current_spec_digest": record.spec_digest,
                    },
                )
            prior_layout = rebuild_expected_materialization(record)
            editor = TypesafeSpecEditor(
                service.symbols, confidence_floor=request.confidence_floor
            )
            planned = editor.plan_edit(
                request.sentence, base_spec=record.spec, typesafe_config=typesafe_config
            )
            if not request.dry_run and planned.completeness != "complete":
                raise HTTPException(
                    status_code=422,
                    detail={
                        "code": (
                            "typesafe_spec_partial"
                            if planned.completeness == "partial"
                            else "typesafe_spec_no_device"
                        ),
                        "completeness": planned.completeness,
                        "sentence": request.sentence.strip(),
                        "skipped": list(planned.skipped),
                        "unknown_tags": list(planned.unknown_tags),
                        "undelivered": list(planned.undelivered),
                        "catalog_gaps": [dict(gap) for gap in planned.catalog_gaps],
                        "requirements": requirements_payload(planned.requirements),
                        "spec_digest": spec_digest(planned.spec),
                    },
                )
            selectors = _port_selectors_map(planned)
            finalized = _finalize_spec_layout(planned.spec, port_selectors=selectors)
            planned = with_port_bindings(planned, finalized)
            selector_version = _selected_selector_version(finalized)
            if selectors:
                planned = dataclass_replace(
                    planned, spec=_resolved_spec_with_ports(planned.spec, finalized)
                )
                finalized = _finalize_spec_layout(planned.spec)
            new_layout = materialize_canonical_layout(finalized, document_id=document_id)
            payload: dict[str, Any] = {
                "document_id": document_id,
                "committed": False,
                "revision": None,
                "spec": planned.spec.model_dump(mode="json"),
                "canonical_layout_digest": finalized.canonical_layout_digest,
                "materialization_digest": new_layout.materialization_digest,
                "spec_digest": spec_digest(planned.spec),
                "edited_from_revision": record.revision,
                "edited_from_spec_digest": record.spec_digest,
                "replaced_from_materialization_digest": prior_layout.materialization_digest,
                **_nl_receipt(planned),
            }
            current = service.get_document(document_id)
            require_replaceable_target(current, prior_layout, source_revision=record.revision)
            require_document_canvas(current, new_layout)
            transaction = TransactionRequest(
                operations=replace_transaction_operations(prior_layout, new_layout),
                expected_revision=request.expected_revision,
                label=f"NL 改图：{request.sentence.strip()[:40]}",
                source="system",
            )
            preview_diff, preview_document = preview_transaction_evidence(
                service, document_id, transaction
            )
            payload["semantic_diff"] = preview_diff
            if not request.dry_run:
                payload["quality"] = _quality_receipt_for_document(service, preview_document)
            if request.dry_run:
                session = _nl_attach_receipt(harness, session, planned)
                harness.complete_session(session.id, end_revision=current.revision)
                return TextPlanResult(**payload, **_nl_prepare_governance(session))

            intent = {
                "schema": _NL_INTENT_SCHEMA,
                "workflow": "nl-text-edit",
                "expected_revision": request.expected_revision,
                "transaction": transaction.model_dump(mode="json"),
                "spec": planned.spec.model_dump(mode="json"),
                "spec_digest": spec_digest(planned.spec),
                "requirements": requirements_payload(planned.requirements),
                "canonical_layout_digest": finalized.canonical_layout_digest,
                "materialization_digest": new_layout.materialization_digest,
                "layout_contract_version": M7_LAYOUT_CONTRACT_VERSION,
                "port_selector_contract_version": selector_version,
                "edited_from_revision": record.revision,
                "edited_from_spec_digest": record.spec_digest,
                "replaced_from_materialization_digest": prior_layout.materialization_digest,
            }
            session = _nl_attach_receipt(harness, session, planned)
            approval = harness.request_approval(
                session.id,
                ToolApprovalCreateRequest(
                    tool_name="edit_text_plan",
                    document_id=document_id,
                    intent=intent,
                    requested_by=nl_actor,
                    reason="Review the exact NL redraw, source lineage and layout digests before commit.",
                ),
            )
        except PortBindingError as exc:
            receipt = _port_receipt(exc, planned) if exc.record is not None else None
            if receipt is not None:
                planned = dataclass_replace(
                    planned,
                    requirements=with_port_ambiguities(planned.requirements, [receipt]),
                )
            if request.dry_run and receipt is not None:
                current = service.get_document(document_id)
                session = _nl_attach_receipt(harness, session, planned)
                harness.complete_session(session.id, end_revision=current.revision)
                return TextPlanResult(
                    document_id=document_id,
                    committed=False,
                    revision=None,
                    spec=planned.spec.model_dump(mode="json"),
                    canonical_layout_digest="",
                    materialization_digest="",
                    spec_digest=spec_digest(planned.spec),
                    port_ambiguities=[receipt],
                    edited_from_revision=record.revision,
                    edited_from_spec_digest=record.spec_digest,
                    **{**_nl_receipt(planned), "completeness": "partial"},
                    **_nl_prepare_governance(session),
                )
            detail: Any = f"这句话规划出的图纸引擎目前画不了：{exc}"
            if receipt is not None:
                detail = {
                    "code": "port_ambiguity",
                    "completeness": "partial",
                    "sentence": request.sentence.strip(),
                    "skipped": list(planned.skipped),
                    "unknown_tags": list(planned.unknown_tags),
                    "undelivered": list(planned.undelivered),
                    "catalog_gaps": [dict(gap) for gap in planned.catalog_gaps],
                    "requirements": requirements_payload(planned.requirements),
                    "port_ambiguities": [receipt],
                }
            _raise_nl_prepare_error(
                exc=exc,
                harness=harness,
                service=service,
                document_id=document_id,
                session=session,
                dry_run=request.dry_run,
                source=request.sentence,
                status_code=422,
                detail=detail,
            )
        except (SemanticTopologyIngressError, SymbolGeometryError) as exc:
            _raise_nl_prepare_error(
                exc=exc,
                harness=harness,
                service=service,
                document_id=document_id,
                session=session,
                dry_run=request.dry_run,
                source=request.sentence,
                status_code=422,
                detail=f"这句话规划出的图纸引擎目前画不了：{exc}",
            )
        except (
            HTTPException,
            SemanticSourceVersionError,
            SemanticSourceUnavailableError,
            TypesafeError,
            DocumentNotFoundError,
            RedrawTargetDriftError,
            MaterializationError,
            RevisionConflictError,
            HarnessError,
        ) as exc:
            _raise_nl_prepare_error(
                exc=exc,
                harness=harness,
                service=service,
                document_id=document_id,
                session=session,
                dry_run=request.dry_run,
                source=request.sentence,
            )

        http_response.status_code = 202
        return TextPlanResult(
            **payload,
            session_id=session.id,
            approval_id=approval.id,
            approval_required=True,
            approval_intent=intent,
        )

    @router.post("/documents/{document_id}/agent/plan-v2-stream")
    async def plan_semantic_transaction_stream(
        document_id: str,
        request: VisionAgentGenerateRequest,
    ):
        try:
            session = start_session(document_id, request)
            prepared_request = _with_harness_context(service, document_id, request)
        except DocumentNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"document not found: {exc.args[0]}") from exc

        async def event_generator():
            loop = asyncio.get_running_loop()
            queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()

            def worker():
                try:
                    for event_type, chunk in planner.stream_plan_events(document_id, prepared_request):
                        loop.call_soon_threadsafe(queue.put_nowait, (event_type, chunk))
                    loop.call_soon_threadsafe(queue.put_nowait, ("EOF", None))
                except Exception as exc:
                    loop.call_soon_threadsafe(queue.put_nowait, ("error", str(exc)))
                    loop.call_soon_threadsafe(queue.put_nowait, ("EOF", None))

            thread = threading.Thread(target=worker, daemon=True)
            thread.start()

            plan = None
            while True:
                event_type, chunk = await queue.get()
                if event_type == "EOF":
                    break
                if event_type == "error":
                    yield f"event: error\ndata: {json.dumps({'message': chunk}, ensure_ascii=False)}\n\n"
                    return
                if event_type in ("thinking", "content"):
                    yield f"event: {event_type}\ndata: {json.dumps({'delta': chunk}, ensure_ascii=False)}\n\n"
                elif event_type == "plan":
                    plan = chunk

            if plan is not None:
                compiled = compiler.compile(document_id, plan.transaction)
                compiled = _enforce_visible_output_requirement(
                    service, document_id, request.require_visible_output, compiled
                )
                _record_proposal_evidence(
                    harness,
                    session_id=session.id,
                    document_id=document_id,
                    plan=plan,
                    compiled=compiled,
                    request=request,
                )
                res = _result(session.id, plan, compiled, attempt=0)
                yield f"event: complete\ndata: {json.dumps(res.model_dump(mode='json'), ensure_ascii=False)}\n\n"
            else:
                try:
                    plan = planner.plan(document_id, prepared_request)
                    compiled = compiler.compile(document_id, plan.transaction)
                    compiled = _enforce_visible_output_requirement(
                        service, document_id, request.require_visible_output, compiled
                    )
                    _record_proposal_evidence(
                        harness,
                        session_id=session.id,
                        document_id=document_id,
                        plan=plan,
                        compiled=compiled,
                        request=request,
                    )
                    res = _result(session.id, plan, compiled, attempt=0)
                    yield f"event: complete\ndata: {json.dumps(res.model_dump(mode='json'), ensure_ascii=False)}\n\n"
                except Exception as exc:
                    yield f"event: error\ndata: {json.dumps({'message': str(exc)}, ensure_ascii=False)}\n\n"

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @router.post(
        "/documents/{document_id}/agent/replan",
        response_model=SemanticAgentPlanResult,
    )
    def replan_semantic_transaction(
        document_id: str,
        request: VisionSemanticAgentReplanRequest,
    ):
        started = perf_counter()
        try:
            provider = request.provider
            session = harness.ensure_session(
                document_id,
                session_id=request.session_id,
                actor="web-user",
                provider=provider.base_url if provider and provider.base_url else "",
                model=provider.model if provider and provider.model else "",
            )
            failed = compiler.compile(document_id, request.failed_plan.transaction)
            failed = _enforce_visible_output_requirement(
                service, document_id, request.require_visible_output, failed
            )
            if diagnostics is not None:
                diagnostics.emit(
                    "llm.semantic_replan.started",
                    document_id=document_id,
                    parent_plan_id=request.failed_plan.plan_id,
                    attempt=request.attempt,
                    expected_revision=request.expected_revision,
                    failure_stage=failed.assessment.stage,
                    failure_issue_codes=[item.code for item in failed.assessment.issues],
                    failed_semantic_operation_types=[
                        item.op for item in request.failed_plan.transaction.operations
                    ],
                    prompt_chars=len(request.prompt),
                    context_chars=len(request.context),
                    **_provider_fields(request),
                )
            prepared_request = _with_harness_context(service, document_id, request)
            plan = planner.replan(document_id, prepared_request, failed.assessment)
            compiled = compiler.compile(document_id, plan.transaction)
            compiled = _enforce_visible_output_requirement(
                service, document_id, request.require_visible_output, compiled
            )
            _record_proposal_evidence(
                harness,
                session_id=session.id,
                document_id=document_id,
                plan=plan,
                compiled=compiled,
                request=request,
            )
        except PlannerError as exc:
            if diagnostics is not None:
                diagnostics.emit(
                    "llm.semantic_replan.failed",
                    document_id=document_id,
                    parent_plan_id=request.failed_plan.plan_id,
                    attempt=request.attempt,
                    duration_ms=round((perf_counter() - started) * 1000, 2),
                    error_code=exc.code,
                    provider_status=exc.provider_status,
                    error=exc,
                )
            raise HTTPException(status_code=exc.status_code, detail=exc.detail()) from exc
        except DocumentNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"document not found: {exc.args[0]}") from exc

        if diagnostics is not None:
            diagnostics.emit(
                "llm.semantic_replan.completed",
                document_id=document_id,
                plan_id=plan.plan_id,
                parent_plan_id=request.failed_plan.plan_id,
                attempt=request.attempt,
                duration_ms=round((perf_counter() - started) * 1000, 2),
                valid=compiled.assessment.valid,
                stage=compiled.assessment.stage,
                semantic_operation_count=len(plan.transaction.operations),
                compiled_operation_count=compiled.assessment.compiled_operation_count,
                issue_codes=[item.code for item in compiled.assessment.issues],
                affected_element_ids=compiled.assessment.affected_element_ids,
                **_operation_types(plan, compiled),
            )
        return _result(
            session.id,
            plan,
            compiled,
            attempt=request.attempt,
            parent_plan_id=request.failed_plan.plan_id,
        )

    @router.post(
        "/documents/{document_id}/agent/apply-v2",
        response_model=TransactionResult,
    )
    def apply_semantic_plan(document_id: str, request: SemanticAgentApplyRequest):
        started = perf_counter()
        intent = {"transaction": request.transaction.model_dump(mode="json")}
        try:
            authorized = harness.authorize(
                session_id=request.session_id,
                tool_name="apply_compiled_agent_transaction",
                document_id=document_id,
                intent=intent,
                approval_id=request.approval_id,
                base_revision=request.transaction.expected_revision,
                metadata={
                    "surface": "rest",
                    "plan_id": request.plan_id,
                    "parent_plan_id": request.parent_plan_id,
                    "attempt": request.attempt,
                },
            )
        except Exception as exc:
            return _raise_harness_error(exc)

        if diagnostics is not None:
            diagnostics.emit(
                "llm.semantic_apply.started",
                session_id=request.session_id,
                approval_id=request.approval_id,
                document_id=document_id,
                plan_id=request.plan_id,
                parent_plan_id=request.parent_plan_id,
                attempt=request.attempt,
                expected_revision=request.transaction.expected_revision,
                transaction_label=request.transaction.label,
                compiled_operation_types=[item.op for item in request.transaction.operations],
            )
        try:
            result = harness.apply_authorized(
                authorized,
                document_id,
                request.transaction,
                metadata={
                    "surface": "rest",
                    "endpoint": "agent/apply-v2",
                    "plan_id": request.plan_id,
                    "parent_plan_id": request.parent_plan_id,
                    "attempt": request.attempt,
                },
                validation_evidence={
                    "tool": "apply_compiled_agent_transaction",
                    "operation_count": len(request.transaction.operations),
                    "plan_id": request.plan_id,
                },
            )
        except (DocumentNotFoundError, InvalidOperationError, RevisionConflictError) as exc:
            if diagnostics is not None:
                diagnostics.emit(
                    "llm.semantic_apply.rejected",
                    session_id=request.session_id,
                    approval_id=request.approval_id,
                    document_id=document_id,
                    plan_id=request.plan_id,
                    parent_plan_id=request.parent_plan_id,
                    attempt=request.attempt,
                    duration_ms=round((perf_counter() - started) * 1000, 2),
                    error=exc,
                )
            return _raise_service_error(exc)
        emit_revision_diagnostics(
            service,
            result.document,
            action="transaction",
            source="llm",
            diagnostics=diagnostics,
            label=request.transaction.label,
            operation_count=len(request.transaction.operations),
            extra={
                "session_id": request.session_id,
                "approval_id": request.approval_id,
            },
        )
        if diagnostics is not None:
            diagnostics.emit(
                "llm.semantic_apply.completed",
                session_id=request.session_id,
                approval_id=request.approval_id,
                document_id=document_id,
                plan_id=request.plan_id,
                parent_plan_id=request.parent_plan_id,
                attempt=request.attempt,
                revision=result.document.revision,
                duration_ms=round((perf_counter() - started) * 1000, 2),
                transaction_label=request.transaction.label,
                applied_operation_count=result.applied_operations,
            )
        return result

    return router
