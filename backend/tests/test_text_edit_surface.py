"""The text-edit surface: the second sentence redraws the drawing through one transaction.

Companion to ``test_text_plan_surface.py``: the create path. What is proved here is the
edit path -- stale guards refuse, drift refuses before the write, a redraw is one
revision with the fresh identity chain and the lineage edges, and the new spec row
commits beside it. Every refusal is asserted to leave the document byte-identical.
"""

from __future__ import annotations

from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from nl_approval_helpers import nl_apply, nl_commit, nl_prepare, nl_resolve

from agentcad import m7_layout_contract as contract
from agentcad.config import Settings
from agentcad.m7_semantic_specs import spec_digest
from agentcad.main import create_app
from agentcad.surface_contract import http_binding
from agentcad.typesafe import TypesafeClient

SENTENCE = "添加一个缓冲罐 V-101，添加一台燃料盐泵 P-101，把 V-101 接到 P-101"
EDIT = "再添加一个缓冲罐 V-102，把 V-102 接到 V-101"


class _JudgeStub:
    def __call__(self, state: dict, questions: dict) -> dict:
        return {
            "model": "judge-stub",
            "latency_ms": 1.0,
            "answers": {
                question: {
                    "choice": sorted(definition["criteria"])[0],
                    "confidence": 0.9,
                }
                for question, definition in questions.items()
            },
        }


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(TypesafeClient, "judge", _JudgeStub())
    app = create_app(
        Settings(
            database_path=tmp_path / "nl-edit.db",
            cors_origins=["http://localhost:5173"],
            frontend_dist=tmp_path / "missing-dist",
        )
    )
    with TestClient(app) as test_client:
        yield test_client


def _new_document(client: TestClient, name: str = "NL 改图") -> str:
    response = client.post("/api/v2/documents", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _draw(client: TestClient, document_id: str, sentence: str, **overrides):
    body = {"sentence": sentence, "api_key": "test-key", **overrides}
    return nl_commit(client, document_id, "text-plan", body)


def _edit_body(sentence: str, revision: int, digest: str, **overrides):
    return {
        "sentence": sentence,
        "expected_revision": revision,
        "base_spec_digest": digest,
        "api_key": "test-key",
        **overrides,
    }


def _prepare_edit(
    client: TestClient,
    document_id: str,
    sentence: str,
    revision: int,
    digest: str,
    **overrides,
):
    return nl_prepare(
        client,
        document_id,
        "text-edit",
        _edit_body(sentence, revision, digest, **overrides),
    )


def _apply_edit(
    client: TestClient,
    document_id: str,
    sentence: str,
    revision: int,
    digest: str,
    pending,
    *,
    approval_intent=None,
    **overrides,
):
    return nl_apply(
        client,
        document_id,
        "text-edit",
        _edit_body(sentence, revision, digest, **overrides),
        pending,
        approval_intent=approval_intent,
    )


def _edit(client: TestClient, document_id: str, sentence: str, revision: int, digest: str, **overrides):
    return nl_commit(
        client,
        document_id,
        "text-edit",
        _edit_body(sentence, revision, digest, **overrides),
    )


def _source(client: TestClient, document_id: str):
    return client.app.state.service.store.latest_semantic_spec(document_id)


def test_an_edit_commits_one_redraw_with_the_new_source_and_lineage(client: TestClient) -> None:
    document_id = _new_document(client)
    drawn = _draw(client, document_id, SENTENCE)
    assert drawn.status_code == 200, drawn.text

    base = _source(client, document_id)
    assert base is not None and base.revision == 1
    edited = _edit(client, document_id, EDIT, revision=1, digest=base.spec_digest)
    assert edited.status_code == 200, edited.text
    result = edited.json()
    assert result["committed"] is True
    assert result["revision"] == 2
    assert result["completeness"] == "complete"
    assert {entity["tag"] for entity in result["spec"]["entities"]} == {
        "V-101",
        "P-101",
        "V-102",
    }
    assert len(result["spec"]["connections"]) == 2
    assert result["edited_from_revision"] == 1
    assert result["edited_from_spec_digest"] == base.spec_digest
    assert result["replaced_from_materialization_digest"]
    assert result["requirements"]
    spec_object_ids = {entity["engineering_id"] for entity in result["spec"]["entities"]} | {
        connection["engineering_id"] for connection in result["spec"]["connections"]
    }
    assert {object_id for row in result["requirements"] for object_id in row["object_ids"]} <= spec_object_ids

    service = client.app.state.service
    session = service.store.get_agent_session(result["session_id"])
    assert session.metadata["nl_receipt"]["requirements"] == result["requirements"]
    document = service.get_document(document_id)
    assert document.revision == 2
    assert len(document.elements), "the redrawn drawing exists"
    drawn_words = {getattr(element, "text", "") for element in document.elements}
    assert {"缓冲罐\nV-101", "燃料盐泵\nP-101", "缓冲罐\nV-102"} <= drawn_words

    # The new source row is beside the new revision, and the audit carries the fresh
    # identity chain plus the lineage edges.
    new_source = _source(client, document_id)
    assert new_source is not None and new_source.revision == 2
    assert new_source.spec_digest == spec_digest(new_source.spec)
    record = service.audit.revision_evidence(document_id, 2).audit_record
    metadata = record.evidence["metadata"]
    recorded = metadata[contract.M7_PROVENANCE_METADATA_KEY]
    required = set(contract.M7_PROVENANCE_REQUIRED_IDENTITIES) | set(
        contract.MATERIALIZATION_PROVENANCE_VERSION_FIELDS
    )
    assert required <= set(recorded), sorted(required - set(recorded))
    assert metadata["edited_from_revision"] == "1"
    assert metadata["edited_from_spec_digest"] == base.spec_digest
    assert metadata["replaced_from_materialization_digest"] == (
        result["replaced_from_materialization_digest"]
    )
    # The old revision is evidence: it is not rewritten.
    assert service.store.semantic_spec(document_id, 1).spec_digest == base.spec_digest


def test_edit_semantic_diff_does_not_rebrand_unchanged_objects_as_added(client: TestClient) -> None:
    document_id = _new_document(client)
    assert _draw(client, document_id, SENTENCE).status_code == 200
    base = _source(client, document_id)
    assert base is not None

    response = _prepare_edit(client, document_id, EDIT, revision=1, digest=base.spec_digest)
    assert response.status_code == 202, response.text
    pending = response.json()
    diff = pending["semantic_diff"]
    assert diff["base_revision"] == 1
    assert diff["result_revision"] == 2
    assert any(
        change["action"] == "added" and change["display_name"] == "V-102"
        for change in diff["changes"]
    )
    assert not any(
        change["action"] == "added" and change["display_name"] in {"V-101", "P-101"}
        for change in diff["changes"]
    )

    nl_resolve(client, pending)
    applied = _apply_edit(client, document_id, EDIT, 1, base.spec_digest, pending)
    assert applied.status_code == 200, applied.text
    committed = applied.json()["semantic_diff"]
    assert any(change["display_name"] == "V-102" for change in committed["changes"])
    assert not any(
        change["action"] == "added" and change["display_name"] in {"V-101", "P-101"}
        for change in committed["changes"]
    )


def test_dev6_selector_remap_replay_commits_the_legal_edit(client: TestClient) -> None:
    document_id = _new_document(client)
    drawn = _draw(
        client,
        document_id,
        "添加一台进料泵 P-101，添加一个精馏塔 T-101，把 P-101 接到 T-101 的原料进料口",
    )
    assert drawn.status_code == 200, drawn.text
    base = _source(client, document_id)
    assert base is not None and base.revision == 1
    assert [connection.engineering_id for connection in base.spec.connections] == ["cn_1"]
    assert base.spec.connections[0].target_port_id == "feed"

    edited = _edit(
        client,
        document_id,
        "添加一个冷凝器 E-101，把 T-101 的塔顶气相出口接到 E-101 的工艺入口",
        revision=1,
        digest=base.spec_digest,
    )
    assert edited.status_code == 200, edited.text
    result = edited.json()
    assert result["committed"] is True
    assert result["revision"] == 2
    assert result["completeness"] == "complete"
    assert result["port_ambiguities"] == []
    connection = next(
        row for row in result["requirements"] if row["object_ids"] == ["cn_2"]
    )
    assert connection["evidence"]["source_port_id"] == "overhead"
    assert connection["evidence"]["target_port_id"] == "process_in"
    assert connection["evidence"]["source_port_resolution"] == "selected"
    assert connection["evidence"]["target_port_resolution"] == "selected"

    source = _source(client, document_id)
    assert source is not None and source.revision == 2
    assert [connection.engineering_id for connection in source.spec.connections] == [
        "cn_1",
        "cn_2",
    ]
    by_endpoints = {
        (connection.source_engineering_id, connection.target_engineering_id): connection
        for connection in source.spec.connections
    }
    base_connection = by_endpoints[("el_P_101", "el_T_101")]
    assert base_connection.engineering_id == "cn_1"
    assert base_connection.target_port_id == "feed"
    overhead = by_endpoints[("el_T_101", "el_E_101")]
    assert (overhead.engineering_id, overhead.source_port_id, overhead.target_port_id) == (
        "cn_2",
        "overhead",
        "process_in",
    )
    assert client.app.state.service.get_document(document_id).revision == 2


def test_redraw_reconciliation_failure_leaves_no_success_trace(
    client: TestClient, monkeypatch
) -> None:
    document_id = _new_document(client)
    assert _draw(client, document_id, SENTENCE).status_code == 200
    base = _source(client, document_id)
    assert base is not None and base.revision == 1

    service = client.app.state.service
    before = service.get_document(document_id)
    before_bytes = before.model_dump_json().encode("utf-8")
    stored_before = service.store.get(document_id)
    assert stored_before is not None
    history_before = [
        entry.model_dump(mode="json") for entry in service.get_history(document_id)
    ]
    revision_audits_before = [
        record.record_id
        for record in service.store.list_audit_records(
            document_id=document_id, event_type="revision.created"
        )
    ]

    from agentcad import m7_redraw

    reconciliation_results = iter(([], ["injected mismatch"]))
    monkeypatch.setattr(
        m7_redraw,
        "materialization_matches_document",
        lambda _layout, _document: next(reconciliation_results),
    )

    edited = _edit(client, document_id, EDIT, revision=1, digest=base.spec_digest)
    assert edited.status_code == 409, edited.text
    assert "injected mismatch" in str(edited.json()["detail"])

    after = service.get_document(document_id)
    stored_after = service.store.get(document_id)
    assert stored_after is not None
    latest = _source(client, document_id)
    assert latest is not None
    assert (after.revision, latest.revision) == (1, base.revision)
    assert after.model_dump_json().encode("utf-8") == before_bytes
    assert [
        entry.model_dump(mode="json") for entry in service.get_history(document_id)
    ] == history_before
    assert latest == base
    assert stored_after.undo_stack == stored_before.undo_stack
    assert stored_after.redo_stack == stored_before.redo_stack
    revision_audits_after = service.store.list_audit_records(
        document_id=document_id, event_type="revision.created"
    )
    assert [
        record.record_id for record in revision_audits_after if record.status == "applied"
    ] == revision_audits_before
    failures = [
        record
        for record in revision_audits_after
        if record.status == "rejected" and record.record_id not in revision_audits_before
    ]
    assert len(failures) == 1, "the governed refusal has exactly one failure closeout"
    failed_call = service.store.get_tool_call(failures[0].tool_call_id)
    assert failed_call.status == "failed"
    assert service.store.get_agent_session(failed_call.session_id).status == "failed"
    assert service.store.get_tool_approval(failed_call.approval_id).status == "approved"


def test_dry_run_edits_nothing_and_reports_the_projected_spec(client: TestClient) -> None:
    document_id = _new_document(client)
    assert _draw(client, document_id, SENTENCE).status_code == 200
    base = _source(client, document_id)

    edited = _edit(
        client, document_id, EDIT, revision=1, digest=base.spec_digest, dry_run=True
    )
    assert edited.status_code == 200, edited.text
    result = edited.json()
    assert result["committed"] is False
    assert result["revision"] is None
    assert {entity["tag"] for entity in result["spec"]["entities"]} == {
        "V-101",
        "P-101",
        "V-102",
    }
    service = client.app.state.service
    assert service.get_document(document_id).revision == 1
    assert _source(client, document_id).spec_digest == base.spec_digest


def test_a_stale_expected_revision_is_refused_without_side_effects(client: TestClient) -> None:
    document_id = _new_document(client)
    assert _draw(client, document_id, SENTENCE).status_code == 200
    base = _source(client, document_id)

    edited = _edit(client, document_id, EDIT, revision=0, digest=base.spec_digest)
    assert edited.status_code == 409
    assert edited.json()["detail"]["code"] == "semantic_source_stale"
    service = client.app.state.service
    assert service.get_document(document_id).revision == 1
    assert _source(client, document_id).spec_digest == base.spec_digest


def test_a_stale_base_digest_is_refused_without_side_effects(client: TestClient) -> None:
    document_id = _new_document(client)
    assert _draw(client, document_id, SENTENCE).status_code == 200
    base = _source(client, document_id)

    edited = _edit(client, document_id, EDIT, revision=1, digest="f" * 64)
    assert edited.status_code == 409
    assert edited.json()["detail"]["code"] == "semantic_source_stale"
    service = client.app.state.service
    assert service.get_document(document_id).revision == 1
    assert _source(client, document_id).spec_digest == base.spec_digest


def test_a_drawing_without_a_stored_source_is_not_reverse_engineered(client: TestClient) -> None:
    document_id = _new_document(client)
    base = _source(client, document_id)
    assert base is None

    edited = _edit(client, document_id, EDIT, revision=0, digest="f" * 64)
    assert edited.status_code == 422
    assert edited.json()["detail"]["code"] == "semantic_source_unavailable"
    assert client.app.state.service.get_document(document_id).revision == 0


def test_foreign_or_human_drift_refuses_the_redraw_before_any_write(client: TestClient) -> None:
    document_id = _new_document(client)
    assert _draw(client, document_id, SENTENCE).status_code == 200
    base = _source(client, document_id)
    assert base is not None

    service = client.app.state.service
    current = service.get_document(document_id)
    from agentcad.models import TransactionRequest

    service.apply_transaction(
        document_id,
        TransactionRequest(
            operations=[
                {
                    "op": "add_element",
                    "element": {
                        "id": "foreign_note",
                        "type": "rectangle",
                        "x": 40.0,
                        "y": 40.0,
                        "width": 120.0,
                        "height": 40.0,
                        "layer_id": "layer_default",
                        "system_id": "system_default",
                        "style": {
                            "stroke": "#111827",
                            "fill": "none",
                            "stroke_width": 1.5,
                            "opacity": 1,
                            "dash": [],
                        },
                    },
                }
            ],
            expected_revision=current.revision,
            label="human addition",
        ),
    )

    from agentcad.m7_redraw import (
        RedrawTargetDriftError,
        rebuild_expected_materialization,
        require_replaceable_target,
    )

    after = service.get_document(document_id)
    prior = rebuild_expected_materialization(base)
    with pytest.raises(RedrawTargetDriftError) as raised:
        require_replaceable_target(after, prior, source_revision=after.revision)
    assert "not exactly the prior materialization" in str(raised.value)
    assert "foreign_note" in str(raised.value)
    assert after.revision == 2, "the refused redraw must not advance the revision"
    assert any(element.id == "foreign_note" for element in after.elements)


def test_a_partial_edit_cannot_be_committed(client: TestClient) -> None:
    document_id = _new_document(client)
    assert _draw(client, document_id, SENTENCE).status_code == 200
    base = _source(client, document_id)

    edited = _edit(
        client,
        document_id,
        EDIT + "，顺便说明一下布局",
        revision=1,
        digest=base.spec_digest,
    )
    assert edited.status_code == 422
    detail = edited.json()["detail"]
    assert detail["code"] == "typesafe_spec_partial"
    assert detail["undelivered"]
    by_source = {row["source_requirement"]: row for row in detail["requirements"]}
    assert by_source["再添加一个缓冲罐 V-102"]["status"] == "fulfilled"
    assert by_source["把 V-102 接到 V-101"]["status"] == "fulfilled"
    assert by_source["顺便说明一下布局"]["status"] == "undelivered"
    service = client.app.state.service
    session = service.store.get_agent_session(detail["session_id"])
    assert session.metadata["nl_receipt"]["requirements"] == detail["requirements"]
    assert service.get_document(document_id).revision == 1


def test_the_contract_declaration_and_the_live_route_agree(client: TestClient) -> None:
    binding = http_binding("POST", "/api/v2/documents/{document_id}/agent/text-edit")
    assert binding is not None
    assert binding.tool == "edit_text_plan"
    assert binding.audited is True


def test_a_document_that_moved_after_the_callers_read_is_stale_not_a_new_baseline(
    client: TestClient, monkeypatch
) -> None:
    """TOCTOU: the caller read r1/S1, then another governed write advanced the document.
    The edit must refuse -- the caller's expected_revision binds the edit end to end and
    is never swapped for a freshly-read 'current'."""

    document_id = _new_document(client)
    assert _draw(client, document_id, SENTENCE).status_code == 200
    base = _source(client, document_id)

    from agentcad import api_semantic_agent

    real_apply_redraw = api_semantic_agent.apply_redraw

    def rename_after_source_read(*args, **kwargs):
        renamed = client.put(
            f"/api/v2/documents/{document_id}/name",
            json={"name": "renamed", "expected_revision": 1},
        )
        assert renamed.status_code == 200, renamed.text
        return real_apply_redraw(*args, **kwargs)

    monkeypatch.setattr(api_semantic_agent, "apply_redraw", rename_after_source_read)

    edited = _edit(client, document_id, EDIT, revision=1, digest=base.spec_digest)
    assert edited.status_code == 409
    detail = edited.json()["detail"]
    assert (
        (isinstance(detail, dict) and detail.get("code") == "semantic_source_stale")
        or "revision 2" in str(detail)
    ), "a document that moved after the caller's read is refused, however it drifted"

    service = client.app.state.service
    assert service.get_document(document_id).revision == 2
    assert service.store.semantic_spec(document_id, 1) == base
    assert service.store.semantic_spec(document_id, 2) is None, "no spec row for a refused edit"
    record = service.audit.revision_evidence(document_id, 2).audit_record
    assert "edited_from_revision" not in record.evidence["metadata"]


def test_a_same_id_human_style_edit_refuses_the_redraw_and_keeps_the_change(
    client: TestClient,
) -> None:
    """The destructive guard is wider than canonical identity: a human restyle of an M7
    element -- same id, same position, same tag, invisible to row reconciliation -- must
    refuse the redraw and survive it."""

    document_id = _new_document(client)
    assert _draw(client, document_id, SENTENCE).status_code == 200
    base = _source(client, document_id)
    assert base is not None

    service = client.app.state.service
    current = service.get_document(document_id)
    symbol_element = next(e for e in current.elements if e.type == "symbol")
    from agentcad.models import TransactionRequest

    service.apply_transaction(
        document_id,
        TransactionRequest(
            operations=[
                {
                    "op": "update_element",
                    "element_id": symbol_element.id,
                    "patch": {"style": {**symbol_element.style.model_dump(), "stroke": "#ff0000"}},
                }
            ],
            expected_revision=current.revision,
            label="human restyle",
        ),
    )

    from agentcad.m7_redraw import (
        RedrawTargetDriftError,
        rebuild_expected_materialization,
        require_replaceable_target,
    )

    after = service.get_document(document_id)
    prior = rebuild_expected_materialization(base)
    with pytest.raises(RedrawTargetDriftError, match="modified since the prior materialization"):
        require_replaceable_target(after, prior, source_revision=after.revision)

    assert after.revision == 2, "the refused redraw must not advance the revision"
    restyled = next(e for e in after.elements if e.id == symbol_element.id)
    assert restyled.style.stroke == "#ff0000", "the human change survives the refusal"
    assert service.store.semantic_spec(document_id, 1) == base


def test_a_same_id_human_metadata_edit_also_refuses_the_redraw(client: TestClient) -> None:
    document_id = _new_document(client)
    assert _draw(client, document_id, SENTENCE).status_code == 200
    base = _source(client, document_id)
    assert base is not None

    service = client.app.state.service
    current = service.get_document(document_id)
    symbol_element = next(e for e in current.elements if e.type == "symbol")
    from agentcad.models import TransactionRequest

    service.apply_transaction(
        document_id,
        TransactionRequest(
            operations=[
                {
                    "op": "update_element",
                    "element_id": symbol_element.id,
                    "patch": {"metadata": {**symbol_element.metadata, "human_note": "touched"}},
                }
            ],
            expected_revision=current.revision,
            label="human metadata note",
        ),
    )

    from agentcad.m7_redraw import (
        RedrawTargetDriftError,
        rebuild_expected_materialization,
        require_replaceable_target,
    )

    after = service.get_document(document_id)
    prior = rebuild_expected_materialization(base)
    with pytest.raises(RedrawTargetDriftError, match="modified since the prior materialization"):
        require_replaceable_target(after, prior, source_revision=after.revision)
    assert after.revision == 2
    noted = next(element for element in after.elements if element.id == symbol_element.id)
    assert noted.metadata["human_note"] == "touched"
    assert service.store.semantic_spec(document_id, 1) == base


def test_a_redraw_whose_derived_canvas_no_longer_fits_is_refused(client: TestClient) -> None:
    document_id = _new_document(client)
    assert _draw(client, document_id, SENTENCE).status_code == 200
    base = _source(client, document_id)

    additions = "，".join(f"再添加一个缓冲罐 V-{index}" for index in range(102, 114))
    edited = _edit(client, document_id, additions, revision=1, digest=base.spec_digest)
    assert edited.status_code == 422, edited.text
    detail = edited.json()["detail"]
    assert "canvas" in str(detail).lower()

    service = client.app.state.service
    assert service.get_document(document_id).revision == 1
    assert _source(client, document_id).spec_digest == base.spec_digest
    created = [
        record
        for record in service.audit.audit_trail(document_id=document_id, limit=10)
        if record.event_type == "revision.created"
    ]
    assert len(created) == 1, "exactly the first drawing's revision may exist"


def _assert_refused_edit_preserved_everything(
    client: TestClient,
    document_id: str,
    base,
    before_document: str,
    before_history: list[dict],
) -> None:
    service = client.app.state.service
    assert service.get_document(document_id).model_dump_json() == before_document
    assert [
        entry.model_dump(mode="json") for entry in service.get_history(document_id)
    ] == before_history
    assert _source(client, document_id) == base
    assert service.store.semantic_spec(document_id, base.revision + 1) is None


def test_remove_connection_edit_is_422_without_duplicate_or_reverse_engineered_writes(
    client: TestClient,
) -> None:
    document_id = _new_document(client)
    assert _draw(client, document_id, SENTENCE).status_code == 200
    base = _source(client, document_id)
    service = client.app.state.service
    before_document = service.get_document(document_id).model_dump_json()
    before_history = [
        entry.model_dump(mode="json") for entry in service.get_history(document_id)
    ]

    edited = _edit(
        client,
        document_id,
        "删除 V-101 和 P-101 的连接",
        revision=1,
        digest=base.spec_digest,
    )

    assert edited.status_code == 422, edited.text
    detail = edited.json()["detail"]
    assert detail["code"] == "typesafe_spec_partial"
    assert detail["spec_digest"] == base.spec_digest
    assert any("删除 V-101 和 P-101 的连接" in item for item in detail["undelivered"])
    _assert_refused_edit_preserved_everything(
        client, document_id, base, before_document, before_history
    )


def test_three_named_endpoint_edit_is_422_without_first_two_truncation(
    client: TestClient,
) -> None:
    document_id = _new_document(client)
    sentence = (
        "添加一个缓冲罐 V-101，添加一台燃料盐泵 P-101，添加一个缓冲罐 V-102，"
        "把 V-101 接到 P-101"
    )
    assert _draw(client, document_id, sentence).status_code == 200
    base = _source(client, document_id)
    service = client.app.state.service
    before_document = service.get_document(document_id).model_dump_json()
    before_history = [
        entry.model_dump(mode="json") for entry in service.get_history(document_id)
    ]

    edited = _edit(
        client,
        document_id,
        "把 P-101 接到 V-101 和 V-102",
        revision=1,
        digest=base.spec_digest,
    )

    assert edited.status_code == 422, edited.text
    detail = edited.json()["detail"]
    assert isinstance(detail, dict) and detail.get("code") == "typesafe_spec_partial"
    assert detail["unknown_tags"] == []
    assert detail["spec_digest"] == base.spec_digest
    assert any("把 P-101 接到 V-101 和 V-102" in item for item in detail["undelivered"])
    _assert_refused_edit_preserved_everything(
        client, document_id, base, before_document, before_history
    )


def test_system_declaration_edit_is_422_without_phantom_equipment_or_source_writes(
    client: TestClient,
) -> None:
    document_id = _new_document(client)
    assert _draw(client, document_id, SENTENCE).status_code == 200
    base = _source(client, document_id)
    service = client.app.state.service
    before_document = service.get_document(document_id).model_dump_json()
    before_history = [
        entry.model_dump(mode="json") for entry in service.get_history(document_id)
    ]

    edited = _edit(
        client,
        document_id,
        "添加一个氮气系统",
        revision=1,
        digest=base.spec_digest,
    )

    assert edited.status_code == 422, edited.text
    detail = edited.json()["detail"]
    assert detail["code"] == "typesafe_spec_partial"
    assert detail["spec_digest"] == base.spec_digest
    assert any(
        "氮气系统" in item and "系统声明暂不支持" in item for item in detail["skipped"]
    )
    _assert_refused_edit_preserved_everything(
        client, document_id, base, before_document, before_history
    )


def test_undo_restores_matching_source_at_new_revision_and_allows_next_edit(
    client: TestClient,
) -> None:
    document_id = _new_document(client)
    assert _draw(client, document_id, SENTENCE).status_code == 200
    first = _source(client, document_id)
    assert first is not None and first.revision == 1
    edited = _edit(client, document_id, EDIT, revision=1, digest=first.spec_digest)
    assert edited.status_code == 200, edited.text
    second = _source(client, document_id)
    assert second is not None and second.revision == 2
    assert second.spec_digest != first.spec_digest

    undone = client.post(
        f"/api/v2/documents/{document_id}/undo", params={"expected_revision": 2}
    )
    assert undone.status_code == 200, undone.text
    assert undone.json()["revision"] == 3

    restored = _source(client, document_id)
    assert restored is not None
    assert restored.revision == 3
    assert restored.spec == first.spec
    assert restored.spec_digest == first.spec_digest
    assert restored.chain_versions == first.chain_versions

    service = client.app.state.service
    assert service.store.semantic_spec(document_id, 1) == first
    assert service.store.semantic_spec(document_id, 2) == second

    followup = _edit(client, document_id, EDIT, revision=3, digest=first.spec_digest)
    assert followup.status_code == 200, followup.text
    assert followup.json()["revision"] == 4


def test_redo_restores_the_redone_source_not_the_latest_previous_source(
    client: TestClient,
) -> None:
    document_id = _new_document(client)
    assert _draw(client, document_id, SENTENCE).status_code == 200
    first = _source(client, document_id)
    assert first is not None and first.revision == 1
    edited = _edit(client, document_id, EDIT, revision=1, digest=first.spec_digest)
    assert edited.status_code == 200, edited.text
    second = _source(client, document_id)
    assert second is not None and second.revision == 2

    undone = client.post(
        f"/api/v2/documents/{document_id}/undo", params={"expected_revision": 2}
    )
    assert undone.status_code == 200, undone.text
    redone = client.post(
        f"/api/v2/documents/{document_id}/redo", params={"expected_revision": 3}
    )
    assert redone.status_code == 200, redone.text
    assert redone.json()["revision"] == 4

    restored = _source(client, document_id)
    assert restored is not None
    assert restored.revision == 4
    assert restored.spec == second.spec
    assert restored.spec_digest == second.spec_digest
    assert restored.spec_digest != first.spec_digest


def test_undo_to_sourceless_snapshot_returns_none_and_redo_recovers_source(
    client: TestClient,
) -> None:
    document_id = _new_document(client)
    assert _draw(client, document_id, SENTENCE).status_code == 200
    first = _source(client, document_id)
    assert first is not None and first.revision == 1

    undone = client.post(
        f"/api/v2/documents/{document_id}/undo", params={"expected_revision": 1}
    )
    assert undone.status_code == 200, undone.text
    assert undone.json()["revision"] == 2
    assert undone.json()["elements"] == []
    assert _source(client, document_id) is None

    unavailable = _edit(client, document_id, EDIT, revision=2, digest=first.spec_digest)
    assert unavailable.status_code == 422, unavailable.text
    assert unavailable.json()["detail"]["code"] == "semantic_source_unavailable"
    assert client.app.state.service.get_document(document_id).revision == 2

    redone = client.post(
        f"/api/v2/documents/{document_id}/redo", params={"expected_revision": 2}
    )
    assert redone.status_code == 200, redone.text
    assert redone.json()["revision"] == 3
    recovered = _source(client, document_id)
    assert recovered is not None
    assert recovered.revision == 3
    assert recovered.spec == first.spec
    assert recovered.spec_digest == first.spec_digest


def test_edit_prepare_human_apply_and_replay_close_governance_exactly_once(
    client: TestClient, monkeypatch
) -> None:
    document_id = _new_document(client)
    assert _draw(client, document_id, SENTENCE).status_code == 200
    base = _source(client, document_id)
    assert base is not None and base.revision == 1

    prepared = _prepare_edit(client, document_id, EDIT, 1, base.spec_digest)
    assert prepared.status_code == 202, prepared.text
    pending = prepared.json()
    assert pending["committed"] is False and pending["revision"] is None
    assert pending["approval_required"] is True
    intent = pending["approval_intent"]
    assert intent["schema"] == "m7-nl-write-intent/1"
    assert intent["workflow"] == "nl-text-edit"
    assert intent["expected_revision"] == 1
    assert intent["transaction"]["expected_revision"] == 1
    assert intent["spec"] == pending["spec"]
    assert intent["spec_digest"] == pending["spec_digest"]
    assert intent["edited_from_revision"] == 1
    assert intent["edited_from_spec_digest"] == base.spec_digest
    assert intent["replaced_from_materialization_digest"]
    assert intent["requirements"] == pending["requirements"]
    assert pending["requirements"]
    assert "sentence" not in intent and "api_key" not in intent

    service = client.app.state.service
    store = service.store
    prepared_session = store.get_agent_session(pending["session_id"])
    assert prepared_session.metadata["nl_receipt"]["requirements"] == pending["requirements"]
    assert service.get_document(document_id).revision == 1
    assert _source(client, document_id) == base
    session = store.get_agent_session(pending["session_id"])
    assert session.status == "active"
    approval = store.get_tool_approval(pending["approval_id"])
    assert approval.status == "pending"
    assert approval.evidence["workflow"] == "nl-text-edit"
    assert approval.evidence["expected_revision"] == 1
    assert approval.evidence["spec_digest"] == pending["spec_digest"]
    assert approval.evidence["edited_from_revision"] == 1
    assert approval.evidence["edited_from_spec_digest"] == base.spec_digest
    assert approval.evidence["replaced_from_materialization_digest"] == (
        intent["replaced_from_materialization_digest"]
    )
    assert store.list_tool_calls(session.id) == []

    nl_resolve(client, pending)

    def forbidden_model_call(*_args, **_kwargs):
        raise AssertionError("edit apply must not invoke TypeSafe")

    monkeypatch.setattr(TypesafeClient, "judge", forbidden_model_call)
    applied = _apply_edit(client, document_id, EDIT, 1, base.spec_digest, pending)
    assert applied.status_code == 200, applied.text
    result = applied.json()
    assert result["committed"] is True and result["revision"] == 2
    assert result["approval_required"] is False
    assert result["approval_intent"] == intent
    assert result["spec"] == pending["spec"]
    assert result["requirements"] == pending["requirements"]
    source = _source(client, document_id)
    assert source is not None and source.revision == 2
    assert source.spec_digest == result["spec_digest"]
    assert store.semantic_spec(document_id, 1) == base

    calls = store.list_tool_calls(session.id)
    assert len(calls) == 1 and calls[0].status == "completed"
    assert calls[0].result_revision == 2
    assert store.get_tool_approval(approval.id).status == "consumed"
    closed = store.get_agent_session(session.id)
    assert closed.status == "completed" and closed.end_revision == 2
    assert closed.metadata["nl_receipt"]["requirements"] == result["requirements"]
    audits = [
        item
        for item in store.all_audit_records()
        if item.event_type == "revision.created" and item.tool_call_id == calls[0].id
    ]
    assert len(audits) == 1 and audits[0].status == "applied"

    replay = _apply_edit(client, document_id, EDIT, 1, base.spec_digest, pending)
    assert replay.status_code == 409, replay.text
    assert service.get_document(document_id).revision == 2
    assert _source(client, document_id) == source
    assert len(store.list_tool_calls(session.id)) == 1


@pytest.mark.parametrize("tampered_field", ["spec", "spec_digest", "transaction", "requirements"])
def test_edit_apply_rejects_tampered_exact_intent_without_a_write(
    client: TestClient, tampered_field: str
) -> None:
    document_id = _new_document(client)
    assert _draw(client, document_id, SENTENCE).status_code == 200
    base = _source(client, document_id)
    prepared = _prepare_edit(client, document_id, EDIT, 1, base.spec_digest)
    assert prepared.status_code == 202, prepared.text
    pending = prepared.json()
    nl_resolve(client, pending)
    tampered = deepcopy(pending["approval_intent"])
    if tampered_field == "spec":
        tampered["spec"]["entities"][0]["tag"] = "X-999"
    elif tampered_field == "spec_digest":
        tampered["spec_digest"] = "0" * 64
    elif tampered_field == "transaction":
        tampered["transaction"]["expected_revision"] = 99
    else:
        tampered["requirements"] = []

    response = _apply_edit(
        client,
        document_id,
        EDIT,
        1,
        base.spec_digest,
        pending,
        approval_intent=tampered,
    )
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail.get("error", detail.get("code")) == "tool_intent_mismatch"
    service = client.app.state.service
    assert service.get_document(document_id).revision == 1
    assert _source(client, document_id) == base
    assert len(
        [
            item
            for item in service.store.all_audit_records()
            if item.event_type == "revision.created" and item.status == "applied"
        ]
    ) == 1
    stored_session = service.store.get_agent_session(pending["session_id"])
    assert stored_session.status == "failed" and stored_session.end_revision == 1
    calls = service.store.list_tool_calls(stored_session.id)
    assert len(calls) == 1 and calls[0].status == "rejected"
    assert calls[0].error_code == "tool_intent_mismatch"
    audits = [
        item
        for item in service.store.all_audit_records()
        if item.event_type == "permission.rejected" and item.tool_call_id == calls[0].id
    ]
    assert len(audits) == 1


def test_edit_dry_run_closes_without_approval_and_cannot_authorize_commit(
    client: TestClient,
) -> None:
    document_id = _new_document(client)
    assert _draw(client, document_id, SENTENCE).status_code == 200
    base = _source(client, document_id)
    response = _edit(client, document_id, EDIT, 1, base.spec_digest, dry_run=True)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["session_id"]
    assert result["approval_id"] == ""
    assert result["approval_required"] is False
    assert result["approval_intent"] == {}
    store = client.app.state.service.store
    session = store.get_agent_session(result["session_id"])
    assert session.status == "completed" and session.end_revision == 1
    assert result["requirements"]
    assert session.metadata["nl_receipt"]["requirements"] == result["requirements"]
    assert store.list_tool_approvals(session.id) == []
    assert store.list_tool_calls(session.id) == []
    assert client.app.state.service.get_document(document_id).revision == 1
    assert _source(client, document_id) == base

    refused = client.post(
        f"/api/v2/agent/sessions/{session.id}/approvals",
        json={
            "tool_name": "edit_text_plan",
            "document_id": document_id,
            "intent": {"schema": "m7-nl-write-intent/1"},
        },
    )
    assert refused.status_code == 409


def test_edit_dry_run_failure_is_terminal_and_returns_its_session(client: TestClient) -> None:
    document_id = _new_document(client)
    assert _draw(client, document_id, SENTENCE).status_code == 200
    base = _source(client, document_id)
    response = _edit(client, document_id, EDIT, 0, base.spec_digest, dry_run=True)
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "semantic_source_stale"
    assert detail["session_id"]
    store = client.app.state.service.store
    session = store.get_agent_session(detail["session_id"])
    assert session.status == "failed" and session.end_revision == 1
    assert [(row["source_requirement"], row["status"], row["reason_code"]) for row in detail["requirements"]] == [
        ("再添加一个缓冲罐 V-102", "rejected", "semantic_source_stale"),
        ("把 V-102 接到 V-101", "rejected", "semantic_source_stale"),
    ]
    assert session.metadata["nl_receipt"]["requirements"] == detail["requirements"]
    assert store.list_tool_approvals(session.id) == []
    assert store.list_tool_calls(session.id) == []
    assert client.app.state.service.get_document(document_id).revision == 1
    assert _source(client, document_id) == base


def _assert_edit_failed_closeout(client: TestClient, document_id: str, base, pending, response) -> None:
    assert response.status_code == 409, response.text
    service = client.app.state.service
    store = service.store
    assert service.get_document(document_id).revision == 1
    assert _source(client, document_id) == base
    assert store.semantic_spec(document_id, 2) is None
    calls = store.list_tool_calls(pending["session_id"])
    assert len(calls) == 1 and calls[0].status == "failed"
    assert store.get_tool_approval(pending["approval_id"]).status == "approved"
    assert store.get_agent_session(pending["session_id"]).status == "failed"
    audits = [
        item
        for item in store.all_audit_records()
        if item.event_type == "revision.created" and item.tool_call_id == calls[0].id
    ]
    assert len(audits) == 1 and audits[0].status == "rejected"


def test_edit_precommit_failure_has_one_failed_closeout_and_no_revision(
    client: TestClient, monkeypatch
) -> None:
    from agentcad import m7_redraw

    document_id = _new_document(client)
    assert _draw(client, document_id, SENTENCE).status_code == 200
    base = _source(client, document_id)
    prepared = _prepare_edit(client, document_id, EDIT, 1, base.spec_digest)
    assert prepared.status_code == 202, prepared.text
    pending = prepared.json()
    nl_resolve(client, pending)
    reconciliation_results = iter(([], ["injected edit precommit failure"]))
    monkeypatch.setattr(
        m7_redraw,
        "materialization_matches_document",
        lambda _layout, _document: next(reconciliation_results),
    )
    response = _apply_edit(client, document_id, EDIT, 1, base.spec_digest, pending)
    _assert_edit_failed_closeout(client, document_id, base, pending, response)


def test_edit_mid_commit_failure_has_one_failed_closeout_and_no_revision(
    client: TestClient, monkeypatch
) -> None:
    from agentcad.store import StoreRevisionConflictError

    document_id = _new_document(client)
    assert _draw(client, document_id, SENTENCE).status_code == 200
    base = _source(client, document_id)
    prepared = _prepare_edit(client, document_id, EDIT, 1, base.spec_digest)
    assert prepared.status_code == 202, prepared.text
    pending = prepared.json()
    nl_resolve(client, pending)
    store = client.app.state.service.store
    real_write = store._write_tool_call  # noqa: SLF001 - fault-injection seam
    writes = {"count": 0}

    def failing_write(connection, tool_call):
        writes["count"] += 1
        if writes["count"] == 1:
            raise StoreRevisionConflictError("injected edit HTTP mid-commit failure")
        return real_write(connection, tool_call)

    monkeypatch.setattr(store, "_write_tool_call", failing_write)
    response = _apply_edit(client, document_id, EDIT, 1, base.spec_digest, pending)
    _assert_edit_failed_closeout(client, document_id, base, pending, response)


@pytest.mark.parametrize("partial", ["approval_id", "approval_intent"])
def test_edit_approval_id_and_intent_must_be_supplied_together(
    client: TestClient, partial: str
) -> None:
    document_id = _new_document(client)
    assert _draw(client, document_id, SENTENCE).status_code == 200
    base = _source(client, document_id)
    overrides = {partial: "approval-only" if partial == "approval_id" else {}}
    response = _prepare_edit(client, document_id, EDIT, 1, base.spec_digest, **overrides)
    assert response.status_code == 422, response.text
    assert client.app.state.service.get_document(document_id).revision == 1
    assert _source(client, document_id) == base


def test_identical_replacement_is_not_a_committed_complete_revision(client: TestClient) -> None:
    document_id = _new_document(client)
    drawn = _draw(client, document_id, SENTENCE)
    assert drawn.status_code == 200, drawn.text
    base = _source(client, document_id)
    assert base is not None
    service = client.app.state.service
    before_history = [entry.model_dump(mode="json") for entry in service.get_history(document_id)]

    response = _edit(
        client,
        document_id,
        "把 V-101 换成缓冲罐",
        revision=1,
        digest=base.spec_digest,
    )
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "typesafe_spec_partial"
    (replacement,) = [row for row in detail["requirements"] if row["kind"] == "replace"]
    assert replacement["status"] == "rejected"
    assert replacement["reason_code"] == "replacement_not_applied"
    assert service.get_document(document_id).revision == 1
    assert _source(client, document_id) == base
    assert [entry.model_dump(mode="json") for entry in service.get_history(document_id)] == before_history


def test_committed_result_rejects_malformed_duplicate_or_unfulfilled_requirements(
    client: TestClient,
) -> None:
    from agentcad.api_semantic_agent import TextPlanResult

    document_id = _new_document(client)
    drawn = _draw(client, document_id, SENTENCE)
    assert drawn.status_code == 200, drawn.text
    payload = drawn.json()
    assert TextPlanResult.model_validate(payload).committed is True
    valid = payload["requirements"][0]
    rejected = {**valid, "status": "rejected", "reason_code": "duplicate_tag"}
    for requirements in ([{}], [valid, valid], [rejected]):
        with pytest.raises(ValueError):
            TextPlanResult.model_validate({**payload, "requirements": requirements})
