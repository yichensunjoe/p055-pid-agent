"""Governed NL execution: exact intent, atomic close-out, and ordinary-path parity."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import fields, replace
from pathlib import Path
from typing import Any

import pytest
from test_m8_q1r_route_parity import dev2_spec
from test_m10_p2_seam import GOLDEN_TRANSACTION, _approved_call

from agentcad.api_semantic_agent import _finalize_spec_layout, _selected_selector_version
from agentcad.audit_models import AuditContext, ProvenanceState
from agentcad.harness import AgentHarnessService, ToolIntentMismatchError
from agentcad.harness_models import ToolApprovalCreateRequest, ToolApprovalResolveRequest
from agentcad.m7_layout_contract import M7_LAYOUT_CONTRACT_VERSION
from agentcad.m7_layout_materialization import (
    apply_materialized_layout,
    materialize_canonical_layout,
    materialized_transaction,
    provenance_version_values,
)
from agentcad.m7_redraw import apply_redraw
from agentcad.m7_semantic_specs import build_spec_record, spec_digest
from agentcad.models import CreateDocumentRequest, TransactionRequest
from agentcad.pid_domain_adapter import PidDomainAdapter
from agentcad.service import DocumentService, RevisionConflictError
from agentcad.store import SQLiteDocumentStore, StoreRevisionConflictError
from agentcad.symbols import SymbolRegistry
from agentcad.tool_registry import ToolRegistry, get_default_tool_registry


def _service(tmp_path: Path) -> DocumentService:
    return DocumentService(SQLiteDocumentStore(tmp_path / "nl-execution.db"), SymbolRegistry())


def _draw_parts(service: DocumentService):
    spec = dev2_spec()
    finalized = _finalize_spec_layout(spec)
    layout = materialize_canonical_layout(finalized, document_id="doc_nl_pending")
    document = service.create_document(
        CreateDocumentRequest(
            name="Governed NL",
            width=layout.canvas_width,
            height=layout.canvas_height,
        )
    )
    return document.id, spec, finalized, replace(layout, document_id=document.id)


def _draw_execution(
    service: DocumentService,
    document_id: str,
    spec: Any,
    finalized: Any,
    layout: Any,
    *,
    observed: dict[str, Any] | None = None,
):
    from agentcad.nl_execution import NLExecution

    transaction = materialized_transaction(layout, expected_revision=0, label="NL governed draw")
    record = build_spec_record(
        spec,
        document_id=document_id,
        revision=0,
        chain_versions=provenance_version_values(),
    )
    approval_intent = {
        "schema": "m7-nl-write-intent/1",
        "workflow": "nl-text-plan",
        "expected_revision": 0,
        "transaction": transaction.model_dump(mode="json"),
        "spec": spec.model_dump(mode="json"),
        "spec_digest": spec_digest(spec),
        "canonical_layout_digest": finalized.canonical_layout_digest,
        "materialization_digest": layout.materialization_digest,
        "layout_contract_version": M7_LAYOUT_CONTRACT_VERSION,
        "port_selector_contract_version": _selected_selector_version(finalized),
    }

    def write(context, state):
        if observed is not None:
            observed["context"] = context
            observed["state"] = state
        return apply_materialized_layout(
            service,
            layout,
            expected_revision=0,
            audit=context,
            label=transaction.label,
            semantic_spec=record,
            state=state,
        )

    return (
        NLExecution(
            approval_intent=approval_intent,
            transaction=transaction,
            write=write,
        ),
        record,
    )


def _nl_harness(service: DocumentService, tool_name: str = "draw_text_plan"):
    definition = get_default_tool_registry().require(tool_name).model_copy(
        update={"permission": "ask"}
    )
    return AgentHarnessService(service, service.store, registry=ToolRegistry([definition]))


def _authorized_nl_call(harness, document_id: str, execution, *, tool_name="draw_text_plan"):
    session = harness.ensure_session(document_id, actor="engineer")
    approval = harness.request_approval(
        session.id,
        ToolApprovalCreateRequest(
            tool_name=tool_name,
            document_id=document_id,
            intent=execution.approval_intent,
            requested_by="engineer",
        ),
    )
    harness.resolve_approval(
        approval.id,
        ToolApprovalResolveRequest(approved=True, actor="operator"),
    )
    authorized = harness.authorize(
        session_id=session.id,
        tool_name=tool_name,
        document_id=document_id,
        intent=execution.approval_intent,
        approval_id=approval.id,
        base_revision=execution.transaction.expected_revision,
    )
    return session, approval, authorized


def test_closure_uses_the_envelopes_exact_transaction(tmp_path: Path, monkeypatch) -> None:
    service = _service(tmp_path)
    document_id, spec, finalized, layout = _draw_parts(service)
    execution, _record = _draw_execution(service, document_id, spec, finalized, layout)
    harness = _nl_harness(service)
    _session, _approval, authorized = _authorized_nl_call(harness, document_id, execution)

    assert type(execution).__dataclass_params__.frozen
    assert [field.name for field in fields(execution)] == [
        "approval_intent",
        "transaction",
        "write",
    ]
    assert execution.approval_intent["schema"] == "m7-nl-write-intent/1"
    assert "api_key" not in execution.approval_intent
    assert "sentence" not in execution.approval_intent

    def forbid_revalidation(*_args, **_kwargs):
        raise AssertionError("NLExecution.transaction must not be reconstructed")

    monkeypatch.setattr(TransactionRequest, "model_validate", forbid_revalidation)
    closure = PidDomainAdapter(service).closure_request(authorized=authorized, intent=execution)
    assert closure.metadata == {
        "applied_operations": len(execution.transaction.operations),
        "transaction_label": "NL governed draw",
    }


def test_nl_success_closes_revision_audit_call_approval_and_session(tmp_path: Path) -> None:
    service = _service(tmp_path)
    document_id, spec, finalized, layout = _draw_parts(service)
    observed: dict[str, Any] = {}
    execution, record = _draw_execution(
        service, document_id, spec, finalized, layout, observed=observed
    )
    harness = _nl_harness(service)
    session, approval, authorized = _authorized_nl_call(harness, document_id, execution)

    result = harness.apply_authorized(authorized, document_id, execution)

    assert result.document.revision == 1
    assert result.applied_operations == len(execution.transaction.operations)
    assert observed["context"].intent_hash == authorized.record.intent_hash
    assert observed["state"].tool_call_id == authorized.record.id
    assert observed["state"].consume_approval is True
    assert observed["state"].close_session is True

    store = service.store
    call = store.get_tool_call(authorized.record.id)
    assert call.status == "completed" and call.result_revision == 1
    assert store.get_tool_approval(approval.id).status == "consumed"
    stored_session = store.get_agent_session(session.id)
    assert stored_session.status == "completed" and stored_session.end_revision == 1
    audits = [
        item
        for item in store.all_audit_records()
        if item.event_type == "revision.created" and item.tool_call_id == call.id
    ]
    assert len(audits) == 1 and audits[0].status == "applied"
    source = store.latest_semantic_spec(document_id)
    assert source is not None
    assert source.revision == 1 and source.spec_digest == record.spec_digest


def test_apply_time_intent_tampering_refuses_before_the_writer(tmp_path: Path) -> None:
    service = _service(tmp_path)
    document_id, spec, finalized, layout = _draw_parts(service)
    observed: dict[str, Any] = {}
    execution, _record = _draw_execution(
        service, document_id, spec, finalized, layout, observed=observed
    )
    harness = _nl_harness(service)
    _session, _approval, authorized = _authorized_nl_call(harness, document_id, execution)
    before = service.get_document(document_id)
    history_before = service.get_history(document_id)
    tampered_intent = deepcopy(execution.approval_intent)
    tampered_intent["spec_digest"] = "0" * 64
    tampered = replace(execution, approval_intent=tampered_intent)

    with pytest.raises(ToolIntentMismatchError) as raised:
        harness.apply_authorized(authorized, document_id, tampered)

    assert raised.value.code == "tool_intent_mismatch"
    assert observed == {}
    assert service.get_document(document_id) == before
    assert service.get_history(document_id) == history_before
    assert service.store.latest_semantic_spec(document_id) is None


def test_nl_mid_commit_failure_has_exactly_one_failed_closeout(
    tmp_path: Path, monkeypatch
) -> None:
    service = _service(tmp_path)
    document_id, spec, finalized, layout = _draw_parts(service)
    execution, _record = _draw_execution(service, document_id, spec, finalized, layout)
    harness = _nl_harness(service)
    session, approval, authorized = _authorized_nl_call(harness, document_id, execution)
    store = service.store
    audits_before = len(store.all_audit_records())
    history_before = service.get_history(document_id)
    real_write = store._write_tool_call  # noqa: SLF001 - test-only mid-commit injection
    writes = {"count": 0}

    def failing_write(connection, tool_call):
        writes["count"] += 1
        if writes["count"] == 1:
            raise StoreRevisionConflictError("injected NL mid-commit failure")
        return real_write(connection, tool_call)

    monkeypatch.setattr(store, "_write_tool_call", failing_write)
    with pytest.raises(RevisionConflictError):
        harness.apply_authorized(authorized, document_id, execution)

    document = service.get_document(document_id)
    assert document.revision == 0 and document.elements == []
    assert service.get_history(document_id) == history_before
    assert store.latest_semantic_spec(document_id) is None
    call = store.get_tool_call(authorized.record.id)
    assert call.status == "failed" and call.error_code == "RevisionConflictError"
    assert store.get_tool_approval(approval.id).status == "approved"
    assert store.get_agent_session(session.id).status == "failed"
    failures = [
        item
        for item in store.all_audit_records()
        if item.event_type == "revision.created" and item.tool_call_id == call.id
    ]
    assert len(failures) == 1
    assert failures[0].status == "rejected"
    assert failures[0].error_code == "RevisionConflictError"
    assert len(store.all_audit_records()) == audits_before + 1


def test_postcommit_reconciliation_preserves_the_completed_closure(
    tmp_path: Path, monkeypatch
) -> None:
    from agentcad import m7_layout_materialization as materialization_module
    from agentcad.m7_layout_materialization import MaterializationDocumentError

    service = _service(tmp_path)
    document_id, spec, finalized, layout = _draw_parts(service)
    execution, record = _draw_execution(service, document_id, spec, finalized, layout)
    harness = _nl_harness(service)
    session, approval, authorized = _authorized_nl_call(harness, document_id, execution)
    real_reconciliation = materialization_module.materialization_matches_document
    calls = {"count": 0}

    def fail_only_after_commit(layout_arg, document_arg):
        calls["count"] += 1
        if calls["count"] == 1:
            return real_reconciliation(layout_arg, document_arg)
        return ["injected post-commit reconciliation failure"]

    monkeypatch.setattr(
        materialization_module,
        "materialization_matches_document",
        fail_only_after_commit,
    )
    with pytest.raises(MaterializationDocumentError) as raised:
        harness.apply_authorized(authorized, document_id, execution)

    assert "injected post-commit reconciliation failure" in str(raised.value)
    assert calls["count"] == 2
    store = service.store
    call = store.get_tool_call(authorized.record.id)
    stored_approval = store.get_tool_approval(approval.id)
    stored_session = store.get_agent_session(session.id)
    audits = [
        item
        for item in store.all_audit_records()
        if item.tool_call_id == call.id
        and item.event_type in {"revision.created", "validation.completed"}
    ]
    projection = {
        "revision": service.get_document(document_id).revision,
        "call": (call.status, call.result_revision, call.error_code),
        "approval": stored_approval.status,
        "session": (stored_session.status, stored_session.end_revision),
        "audits": [
            (item.event_type, item.status, item.result_revision)
            for item in audits
        ],
    }
    assert projection == {
        "revision": 1,
        "call": ("completed", 1, ""),
        "approval": "consumed",
        "session": ("completed", 1),
        "audits": [
            ("revision.created", "applied", 1),
            ("validation.completed", "failed", 1),
        ],
    }
    assert not [item for item in store.all_audit_records() if item.status == "rejected"]
    diagnostic = next(item for item in audits if item.event_type == "validation.completed")
    assert diagnostic.validation_status == "invalid"
    assert diagnostic.error_code
    assert diagnostic.evidence["postcommit_reconciliation"] is True
    assert diagnostic.evidence["reconciliation_problems"] == [
        "injected post-commit reconciliation failure"
    ]
    source = store.latest_semantic_spec(document_id)
    assert source is not None
    assert source.revision == 1 and source.spec_digest == record.spec_digest


def test_redraw_forwards_state_and_retains_precommit_validation(
    tmp_path: Path, monkeypatch
) -> None:
    service = _service(tmp_path)
    document_id, spec, finalized, layout = _draw_parts(service)
    execution, record = _draw_execution(service, document_id, spec, finalized, layout)
    execution.write(
        AuditContext(actor="test", surface="internal", tool_name="draw_text_plan"),
        ProvenanceState(),
    )
    base_record = service.store.latest_semantic_spec(document_id)
    assert base_record is not None and base_record.revision == 1

    new_spec = spec.model_copy(update={"label": "Governed NL edit"})
    new_finalized = _finalize_spec_layout(new_spec)
    new_layout = materialize_canonical_layout(new_finalized, document_id=document_id)
    state = ProvenanceState()
    observed: dict[str, Any] = {}
    real_apply = service.apply_transaction

    def capturing_apply(*args, **kwargs):
        observed.update(kwargs)
        return real_apply(*args, **kwargs)

    monkeypatch.setattr(service, "apply_transaction", capturing_apply)
    result = apply_redraw(
        service,
        document_id=document_id,
        expected_revision=1,
        prior=layout,
        new=new_layout,
        new_spec=new_spec,
        base_record=base_record,
        state=state,
    )

    assert result.document.revision == 2
    assert observed["state"] is state
    assert observed["precommit_validator"] is not None
    source = service.store.latest_semantic_spec(document_id)
    assert source is not None
    assert source.revision == 2 and source.spec_digest == spec_digest(new_spec)


def test_ordinary_transaction_request_execution_parity_is_unchanged(tmp_path: Path) -> None:
    service = _service(tmp_path)
    document_id = service.create_document(
        CreateDocumentRequest(name="Ordinary parity", width=100, height=100)
    ).id
    harness = AgentHarnessService(service, service.store)
    session, approval, authorized = _approved_call(harness, service, document_id)

    result = harness.apply_authorized(authorized, document_id, GOLDEN_TRANSACTION)

    assert result.document.revision == 1 and result.applied_operations == 1
    assert service.store.get_tool_call(authorized.record.id).status == "completed"
    assert service.store.get_tool_approval(approval.id).status == "consumed"
    assert service.store.get_agent_session(session.id).status == "completed"
    audits = [
        item
        for item in service.store.all_audit_records()
        if item.event_type == "revision.created" and item.tool_call_id == authorized.record.id
    ]
    assert len(audits) == 1 and audits[0].status == "applied"
