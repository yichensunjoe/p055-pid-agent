"""The natural-language surface: one sentence in, one governed revision out.

The companion tests for the ``text-plan`` route, declared in ``surface_contract.py`` with the
tool ``draw_text_plan``. What is proved here is the surface behaviour, not the planner's (that
is ``test_m7_text_planner.py``) or the materializer's (that is
``test_m7_layout_materialization.py``): the route drives them in order, refuses a non-empty
target *before* anything is written, and stamps the audit with the identity chain plus the
contract version the surface ran against.
"""

from __future__ import annotations

from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from nl_approval_helpers import nl_apply, nl_commit, nl_prepare, nl_resolve

from agentcad import m7_layout_contract as contract
from agentcad.config import Settings
from agentcad.harness_models import AgentSessionCreateRequest, ToolApprovalCreateRequest
from agentcad.m7_synthesis_contract import CATALOG_GAP_REQUIRED_FIELDS
from agentcad.main import create_app
from agentcad.surface_contract import http_binding
from agentcad.typesafe import TypesafeClient

SENTENCE = "添加一个缓冲罐 V-101，添加一台燃料盐泵 P-101，把 V-101 接到 P-101"


class _JudgeStub:
    """Answers every question with the alphabetically-first candidate, confidently.

    The surface test does not judge judgment quality -- that is the planner's own suite -- it
    proves the route drives a real planner and a real chain end to end without a network.
    """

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
            database_path=tmp_path / "nl-surface.db",
            cors_origins=["http://localhost:5173"],
            frontend_dist=tmp_path / "missing-dist",
        )
    )
    with TestClient(app) as test_client:
        yield test_client


def _new_document(client: TestClient, name: str = "NL 出图") -> str:
    response = client.post("/api/v2/documents", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _draw_body(sentence: str, **overrides):
    body = {"sentence": sentence, "api_key": "test-key"}
    body.update(overrides)
    return body


def _prepare_draw(client: TestClient, document_id: str, sentence: str, **overrides):
    return nl_prepare(client, document_id, "text-plan", _draw_body(sentence, **overrides))


def _apply_draw(
    client: TestClient,
    document_id: str,
    sentence: str,
    pending,
    *,
    approval_intent=None,
    **overrides,
):
    return nl_apply(
        client,
        document_id,
        "text-plan",
        _draw_body(sentence, **overrides),
        pending,
        approval_intent=approval_intent,
    )


def _draw(client: TestClient, document_id: str, sentence: str, **overrides):
    return nl_commit(client, document_id, "text-plan", _draw_body(sentence, **overrides))


def _audit_records(client: TestClient, document_id: str):
    service = client.app.state.service
    return service.audit.audit_trail(document_id=document_id, limit=50)


def test_a_sentence_becomes_a_committed_drawing_with_identity(client: TestClient) -> None:
    document_id = _new_document(client)
    response = _draw(client, document_id, SENTENCE)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["committed"] is True
    assert result["revision"] == 1
    assert result["canonical_layout_digest"]
    assert result["materialization_digest"]
    assert {entity["tag"] for entity in result["spec"]["entities"]} == {"V-101", "P-101"}
    assert len(result["spec"]["connections"]) == 1
    assert result["requirements"]
    assert all(row["status"] == "fulfilled" for row in result["requirements"])
    serialized_requirements = repr(result["requirements"])
    assert "api_key" not in serialized_requirements
    assert "test-key" not in serialized_requirements
    spec_object_ids = {entity["engineering_id"] for entity in result["spec"]["entities"]} | {
        connection["engineering_id"] for connection in result["spec"]["connections"]
    }
    assert {object_id for row in result["requirements"] for object_id in row["object_ids"]} <= spec_object_ids

    service = client.app.state.service
    session = service.store.get_agent_session(result["session_id"])
    assert session.metadata["nl_receipt"]["requirements"] == result["requirements"]
    document = service.get_document(document_id)
    assert document.revision == 1
    assert document.elements, "the drawing exists"
    # The words on the drawing are the full device names and requested tags.
    drawn_words = {getattr(element, "text", "") for element in document.elements}
    assert {"缓冲罐\nV-101", "燃料盐泵\nP-101"} <= drawn_words

    # The audit carries the M7 identity chain under the reserved namespace, plus the contract
    # version the surface read -- the provenance is asserted against the *declared* key set,
    # not against what the same code path would return for itself. The namespace is written
    # *with* the revision, so it cannot contain a resulting_revision: that half of the record
    # is closed from what the writer committed, after the write.
    record = service.audit.revision_evidence(document_id, 1).audit_record
    recorded = record.evidence["metadata"][contract.M7_PROVENANCE_METADATA_KEY]
    required = set(contract.M7_PROVENANCE_REQUIRED_IDENTITIES) | set(
        contract.MATERIALIZATION_PROVENANCE_VERSION_FIELDS
    )
    assert required <= set(recorded), sorted(required - set(recorded))
    assert "resulting_revision" not in recorded
    assert record.evidence["metadata"]["layout_contract_version"] == (
        contract.M7_LAYOUT_CONTRACT_VERSION
    )

    # The semantic source is committed as the same transaction's companion: the row is
    # there, stamped with the committed revision, and digest-matched to the spec that
    # was drawn -- not to a re-serialization that could drift from what the model read.
    from agentcad.m7_semantic_specs import spec_digest

    source = service.store.semantic_spec(document_id, 1)
    assert source is not None, "the first drawing commits its semantic source atomically"
    assert source.spec_digest == spec_digest(source.spec)
    assert {entity.tag for entity in source.spec.entities} == {"V-101", "P-101"}


def test_nl_prepare_and_commit_carry_an_engineering_readable_semantic_diff(client: TestClient) -> None:
    document_id = _new_document(client)

    preview = _draw(client, document_id, SENTENCE, dry_run=True)
    assert preview.status_code == 200, preview.text
    preview_diff = preview.json()["semantic_diff"]
    assert preview_diff["schema"] == "pid-agent.semantic-diff"
    assert preview_diff["base_revision"] == 0
    assert preview_diff["result_revision"] == 1

    pending_response = _prepare_draw(client, document_id, SENTENCE)
    assert pending_response.status_code == 202, pending_response.text
    pending = pending_response.json()
    diff = pending["semantic_diff"]
    by_name = {change["display_name"]: change for change in diff["changes"]}
    assert by_name["V-101"]["action"] == "added"
    assert by_name["V-101"]["entity_kind"] == "equipment"
    assert by_name["P-101"]["action"] == "added"
    assert any(change["entity_kind"] == "pipeline" for change in diff["changes"])
    assert service_revision(client, document_id) == 0

    nl_resolve(client, pending)
    committed_response = _apply_draw(client, document_id, SENTENCE, pending)
    assert committed_response.status_code == 200, committed_response.text
    committed = committed_response.json()["semantic_diff"]
    assert committed["base_revision"] == 0
    assert committed["result_revision"] == 1
    assert {change["display_name"] for change in committed["changes"]} >= {"V-101", "P-101"}


def service_revision(client: TestClient, document_id: str) -> int:
    return client.app.state.service.get_document(document_id).revision


def test_dry_run_plans_and_finalizes_without_touching_the_document(client: TestClient) -> None:
    document_id = _new_document(client)
    response = _draw(client, document_id, SENTENCE, dry_run=True)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["committed"] is False
    assert result["revision"] is None
    assert result["canonical_layout_digest"]
    assert result["materialization_digest"]

    service = client.app.state.service
    assert result["requirements"]
    session = service.store.get_agent_session(result["session_id"])
    assert session.metadata["nl_receipt"]["requirements"] == result["requirements"]
    assert service.get_document(document_id).revision == 0
    assert not service.get_document(document_id).elements
    assert not [
        record
        for record in _audit_records(client, document_id)
        if record.event_type == "revision.created"
    ]


def test_a_nonempty_target_is_refused_without_side_effects(client: TestClient) -> None:
    """The companion negative test for the surface declaration: a refused draw is a no-op."""

    document_id = _new_document(client)
    first = _draw(client, document_id, SENTENCE)
    assert first.status_code == 200, first.text
    service = client.app.state.service
    elements_before = len(service.get_document(document_id).elements)

    second = _draw(client, document_id, "添加一个缓冲罐 V-201，添加一台燃料盐泵 P-201，把 P-201 接到 V-201")
    assert second.status_code == 409, second.text
    assert "empty" in second.json()["detail"].lower()

    after = service.get_document(document_id)
    assert after.revision == 1, "a refused draw must not advance the revision"
    assert len(after.elements) == elements_before, "a refused draw must not add elements"
    assert len(
        [
            record
            for record in _audit_records(client, document_id)
            if record.event_type == "revision.created"
        ]
    ) == 1, "exactly the one committed revision may exist"


def test_an_unknown_document_is_a_404_not_a_session(client: TestClient) -> None:
    response = _draw(client, "doc-ghost", SENTENCE)
    assert response.status_code == 404


def test_a_sentence_without_devices_is_422_and_names_the_sentence(client: TestClient) -> None:
    document_id = _new_document(client)
    response = _draw(client, document_id, "把所有的东西都连起来")
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "typesafe_spec_no_device"
    assert "把所有的东西都连起来" in detail["message"]
    assert [(row["source_requirement"], row["status"], row["reason_code"]) for row in detail["requirements"]] == [
        ("把所有的东西都连起来", "rejected", "typesafe_spec_no_device")
    ]
    service = client.app.state.service
    session = service.store.get_agent_session(detail["session_id"])
    assert session.metadata["nl_receipt"]["requirements"] == detail["requirements"]
    assert service.get_document(document_id).revision == 0


def test_every_device_skipped_is_422_not_an_empty_revision(client: TestClient) -> None:
    """All clauses uncertain -> nothing to draw; committing an empty drawing would be a
    revision claiming it drew something."""

    document_id = _new_document(client)

    class _UncertainStub:
        def __call__(self, state: dict, questions: dict) -> dict:
            return {
                "model": "judge-stub",
                "answers": {
                    question: {"choice": sorted(d["criteria"])[0], "confidence": 0.05}
                    for question, d in questions.items()
                },
            }

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(TypesafeClient, "judge", _UncertainStub())
    try:
        response = _draw(client, document_id, SENTENCE)
    finally:
        monkeypatch.undo()
    assert response.status_code == 422
    assert client.app.state.service.get_document(document_id).revision == 0


def test_a_partial_plan_cannot_be_committed_and_changes_nothing(client: TestClient) -> None:
    """One device judged, one skipped: the spec is drawable but not the whole sentence, so
    the commit is refused with a structured receipt and the document is byte-identical."""

    document_id = _new_document(client)

    class _SplitStub:
        def __call__(self, state: dict, questions: dict) -> dict:
            return {
                "model": "judge-stub",
                "answers": {
                    question: {
                        "choice": sorted(definition["criteria"])[0],
                        "confidence": 0.9 if question == "el_V_101" else 0.12,
                    }
                    for question, definition in questions.items()
                },
            }

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(TypesafeClient, "judge", _SplitStub())
    try:
        response = _draw(client, document_id, SENTENCE)
    finally:
        monkeypatch.undo()
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "typesafe_spec_partial"
    assert detail["completeness"] == "partial"
    assert detail["undelivered"], "the receipt must name what the sentence did not get"
    assert detail["catalog_gaps"] == [], "no catalogue gap in this scenario"
    assert detail["requirements"]
    by_source = {row["source_requirement"]: row for row in detail["requirements"]}
    assert by_source["添加一个缓冲罐 V-101"]["status"] == "fulfilled"
    assert by_source["添加一台燃料盐泵 P-101"]["status"] == "needs_confirmation"
    assert by_source["把 V-101 接到 P-101"]["status"] == "undelivered"

    service = client.app.state.service
    session = service.store.get_agent_session(detail["session_id"])
    assert session.metadata["nl_receipt"]["requirements"] == detail["requirements"]
    assert service.get_document(document_id).revision == 0
    assert not service.get_document(document_id).elements
    assert not [
        record
        for record in _audit_records(client, document_id)
        if record.event_type == "revision.created"
    ]


@pytest.mark.parametrize("dry_run", [False, True])
def test_port_ambiguity_has_a_confirmation_ledger_matching_receipt_and_session(
    client: TestClient, dry_run: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    def choose_two_port_vessel(_self, _state, questions):
        return {
            "model": "judge-stub",
            "answers": {
                question: {
                    "choice": (
                        "horizontal_vessel"
                        if "horizontal_vessel" in definition["criteria"]
                        else sorted(definition["criteria"])[0]
                    ),
                    "confidence": 0.9,
                }
                for question, definition in questions.items()
            },
        }

    monkeypatch.setattr(TypesafeClient, "judge", choose_two_port_vessel)
    document_id = _new_document(client)
    response = _draw(
        client,
        document_id,
        "添加一台燃料盐泵 P-101，添加一个罐 V-101，把 P-101 接到 V-101",
        dry_run=dry_run,
    )
    assert response.status_code == (200 if dry_run else 422), response.text
    payload = response.json() if dry_run else response.json()["detail"]
    (receipt,) = payload["port_ambiguities"]
    row = next(row for row in payload["requirements"] if row["reason_code"] == "port_ambiguity")
    assert row["status"] == "needs_confirmation"
    assert row["source_requirement"] == "把 P-101 接到 V-101"
    assert row["evidence"]["role"] == "target"
    assert row["evidence"]["candidates"] == [item["port_id"] for item in receipt["candidates"]]
    assert row["evidence"]["candidates"]
    session = client.app.state.service.store.get_agent_session(payload["session_id"])
    assert session.metadata["nl_receipt"]["requirements"] == payload["requirements"]
    assert client.app.state.service.get_document(document_id).revision == 0


def test_dry_run_may_be_partial_and_names_what_is_missing(client: TestClient) -> None:
    document_id = _new_document(client)
    response = _draw(client, document_id, SENTENCE + "，顺便说明一下布局", dry_run=True)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["committed"] is False
    assert result["completeness"] == "partial"
    assert any("说明一下布局" in item for item in result["undelivered"])
    service = client.app.state.service
    assert service.get_document(document_id).revision == 0


def test_dry_run_returns_the_machine_visible_catalogue_gap(client: TestClient) -> None:
    """A catalogue gap rides the API as the contract's frozen record, not only as prose: a
    downstream replan can read requested_type/tag/source_requirement and what exists."""

    # The gap contract stays frozen even though the current built-in catalogue plus the
    # built-in phrase vocabulary happens to leave no natural gap trigger: an external
    # catalogue override or a future visibility change can produce one again. Pin the
    # pre-unhide catalogue shape by filtering temperature_transmitter and the four generic
    # GB instrument frames (5 keys total) for this request only.
    from test_m7_text_planner import _RegistryWithoutTT

    service = client.app.state.service
    real_symbols = service.symbols
    service.symbols = _RegistryWithoutTT(real_symbols)
    try:
        document_id = _new_document(client)
        response = _draw(
            client,
            document_id,
            "添加一个缓冲罐 V-101，添加一台燃料盐泵 P-101，添加一个仪表 FV-101，把 V-101 接到 P-101",
            dry_run=True,
        )
    finally:
        service.symbols = real_symbols
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["completeness"] == "partial"
    assert [entity["tag"] for entity in result["spec"]["entities"]] == ["V-101", "P-101"]
    assert len(result["spec"]["connections"]) == 1
    assert len(result["catalog_gaps"]) == 1
    (gap,) = result["catalog_gaps"]
    assert tuple(gap) == CATALOG_GAP_REQUIRED_FIELDS
    assert gap["requested_tag"] == "FV-101"
    assert gap["source_requirement"] == "添加一个仪表 FV-101"
    assert gap["available_alternatives"]
    service = client.app.state.service
    assert service.get_document(document_id).revision == 0


def test_the_contract_declaration_and_the_live_route_agree(client: TestClient) -> None:
    """The phase-4 declaration in the layout contract names this exact live route, and the
    surface module reads the contract it is declared against -- both directions, so a rename
    on one side turns a test red instead of leaving a dead declaration."""

    binding = http_binding("POST", contract.PHASE_4_NL_SURFACE_ROUTE)
    assert binding is not None, "surface_contract must declare the phase-4 route"
    assert binding.tool == "draw_text_plan"
    assert binding.audited is True

    import pathlib

    import agentcad.api_semantic_agent as surface_module

    source = pathlib.Path(surface_module.__file__).read_text(encoding="utf-8")
    assert "m7_layout_contract" in source, "the declared surface module must read the contract"
    assert contract.PHASE_4_NL_SURFACE_MODULE == "api_semantic_agent.py"


def test_nl_source_reports_the_stored_source_coordinates(client: TestClient) -> None:
    """DI-1-D4: the read-only nl-source endpoint restores the edit loop after a reload."""

    document_id = _new_document(client)
    before = client.get(f"/api/v2/documents/{document_id}/nl-source")
    assert before.status_code == 200
    assert before.json() == {
        "document_id": document_id,
        "available": False,
        "revision": None,
        "spec_digest": "",
    }

    drawn = _draw(client, document_id, SENTENCE)
    assert drawn.status_code == 200, drawn.text
    result = drawn.json()
    after = client.get(f"/api/v2/documents/{document_id}/nl-source")
    assert after.status_code == 200
    payload = after.json()
    assert payload["available"] is True
    assert payload["revision"] == result["revision"]
    assert payload["spec_digest"] == result["spec_digest"]

    # Read-only discipline: the GET wrote no audit record of its own (the draw's write
    # audit is the only record on this document).
    audits = _audit_records(client, document_id)
    assert {record.event_type for record in audits} <= {"document.created", "revision.created"}


def test_nl_source_unknown_document_is_404(client: TestClient) -> None:
    response = client.get("/api/v2/documents/doc_ghost/nl-source")
    assert response.status_code == 404


def test_a_committed_drawing_carries_the_quality_gate_in_its_receipt(client: TestClient) -> None:
    """DI-1-D4: score + gate verdict + blocker codes ride the generation receipt (F2's
    objective anchor); a dry run draws nothing and scores nothing."""

    document_id = _new_document(client)
    response = _draw(client, document_id, SENTENCE)
    assert response.status_code == 200, response.text
    quality = response.json()["quality"]
    assert isinstance(quality["score"], (int, float))
    assert 0 <= quality["score"] <= 100
    assert isinstance(quality["passed"], bool)
    assert isinstance(quality["blocker_count"], int)
    assert isinstance(quality["issue_codes"], list)
    assert quality["engine_version"] >= 1

    dry = _draw(client, _new_document(client), SENTENCE, dry_run=True)
    assert dry.status_code == 200, dry.text
    assert dry.json()["quality"] == {}


def test_create_remove_connection_is_422_and_never_commits_a_duplicate(
    client: TestClient,
) -> None:
    document_id = _new_document(client)
    response = _draw(
        client, document_id, SENTENCE + "，删除 V-101 和 P-101 的连接"
    )

    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "typesafe_spec_partial"
    assert any("删除 V-101 和 P-101 的连接" in item for item in detail["undelivered"])
    service = client.app.state.service
    document = service.get_document(document_id)
    assert document.revision == 0
    assert document.elements == []
    assert service.store.latest_semantic_spec(document_id) is None
    assert not [
        record
        for record in _audit_records(client, document_id)
        if record.event_type == "revision.created"
    ]


def test_create_three_named_endpoints_is_422_instead_of_first_two_truncation(
    client: TestClient,
) -> None:
    document_id = _new_document(client)
    sentence = (
        "添加一个缓冲罐 V-101，添加一台燃料盐泵 P-101，添加一个缓冲罐 V-102，"
        "把 P-101 接到 V-101 和 V-102"
    )
    response = _draw(client, document_id, sentence)

    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "typesafe_spec_partial"
    assert detail["unknown_tags"] == []
    assert any("把 P-101 接到 V-101 和 V-102" in item for item in detail["undelivered"])
    service = client.app.state.service
    document = service.get_document(document_id)
    assert document.revision == 0
    assert document.elements == []
    assert service.store.latest_semantic_spec(document_id) is None
    assert not [
        record
        for record in _audit_records(client, document_id)
        if record.event_type == "revision.created"
    ]


def test_draw_prepare_human_apply_and_replay_close_governance_exactly_once(
    client: TestClient, monkeypatch
) -> None:
    document_id = _new_document(client)
    prepared = _prepare_draw(client, document_id, SENTENCE)
    assert prepared.status_code == 202, prepared.text
    pending = prepared.json()
    assert pending["committed"] is False
    assert pending["revision"] is None
    assert pending["approval_required"] is True
    assert pending["session_id"] and pending["approval_id"]
    intent = pending["approval_intent"]
    assert intent["schema"] == "m7-nl-write-intent/1"
    assert intent["workflow"] == "nl-text-plan"
    assert intent["expected_revision"] == 0
    assert intent["transaction"]["expected_revision"] == 0
    assert intent["spec"] == pending["spec"]
    assert intent["spec_digest"] == pending["spec_digest"]
    assert intent["canonical_layout_digest"] == pending["canonical_layout_digest"]
    assert intent["materialization_digest"] == pending["materialization_digest"]
    assert intent["requirements"] == pending["requirements"]
    assert pending["requirements"]
    assert "sentence" not in intent and "api_key" not in intent

    service = client.app.state.service
    store = service.store
    assert service.get_document(document_id).revision == 0
    assert store.latest_semantic_spec(document_id) is None
    session = store.get_agent_session(pending["session_id"])
    assert session.status == "active"
    assert session.metadata["nl_receipt"]["requirements"] == pending["requirements"]
    approval = store.get_tool_approval(pending["approval_id"])
    assert approval.status == "pending"
    assert approval.evidence["workflow"] == "nl-text-plan"
    assert approval.evidence["expected_revision"] == 0
    assert approval.evidence["spec_digest"] == pending["spec_digest"]
    assert approval.evidence["canonical_layout_digest"] == pending["canonical_layout_digest"]
    assert approval.evidence["materialization_digest"] == pending["materialization_digest"]
    assert store.list_tool_calls(session.id) == []

    nl_resolve(client, pending)

    def forbidden_model_call(*_args, **_kwargs):
        raise AssertionError("apply must rebuild the exact intent without TypeSafe")

    monkeypatch.setattr(TypesafeClient, "judge", forbidden_model_call)
    applied = _apply_draw(client, document_id, SENTENCE, pending)
    assert applied.status_code == 200, applied.text
    result = applied.json()
    assert result["committed"] is True and result["revision"] == 1
    assert result["approval_required"] is False
    assert result["session_id"] == pending["session_id"]
    assert result["approval_id"] == pending["approval_id"]
    assert result["approval_intent"] == intent
    assert result["spec"] == pending["spec"]
    assert result["requirements"] == pending["requirements"]
    source = store.latest_semantic_spec(document_id)
    assert source is not None and source.revision == 1
    assert source.spec_digest == result["spec_digest"]

    calls = store.list_tool_calls(session.id)
    assert len(calls) == 1
    assert calls[0].status == "completed" and calls[0].result_revision == 1
    assert store.get_tool_approval(approval.id).status == "consumed"
    closed = store.get_agent_session(session.id)
    assert closed.status == "completed" and closed.end_revision == 1
    completion_audits = [
        item
        for item in store.all_audit_records()
        if item.event_type == "revision.created" and item.tool_call_id == calls[0].id
    ]
    assert len(completion_audits) == 1 and completion_audits[0].status == "applied"

    replay = _apply_draw(client, document_id, SENTENCE, pending)
    assert replay.status_code == 409, replay.text
    assert service.get_document(document_id).revision == 1
    assert store.latest_semantic_spec(document_id) == source
    assert len(store.list_tool_calls(session.id)) == 1
    assert len(
        [
            item
            for item in store.all_audit_records()
            if item.event_type == "revision.created" and item.tool_call_id == calls[0].id
        ]
    ) == 1


def test_draw_human_rejection_closes_one_shot_session_without_write(client: TestClient) -> None:
    document_id = _new_document(client)
    prepared = _prepare_draw(client, document_id, SENTENCE)
    assert prepared.status_code == 202, prepared.text
    pending = prepared.json()

    response = client.post(
        f"/api/v2/agent/approvals/{pending['approval_id']}/resolve",
        json={"approved": False, "actor": "王工", "note": "复核后拒绝本次出图"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "rejected"

    service = client.app.state.service
    store = service.store
    assert store.get_tool_approval(pending["approval_id"]).status == "rejected"
    session = store.get_agent_session(pending["session_id"])
    assert session.status == "cancelled" and session.end_revision == 0
    assert service.get_document(document_id).revision == 0
    assert store.latest_semantic_spec(document_id) is None
    assert store.list_tool_calls(session.id) == []


@pytest.mark.parametrize("tampered_field", ["spec", "spec_digest", "transaction", "requirements"])
def test_draw_apply_rejects_tampered_exact_intent_without_a_write(
    client: TestClient, tampered_field: str
) -> None:
    document_id = _new_document(client)
    prepared = _prepare_draw(client, document_id, SENTENCE)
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

    response = _apply_draw(
        client, document_id, SENTENCE, pending, approval_intent=tampered
    )
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail.get("error", detail.get("code")) == "tool_intent_mismatch"
    service = client.app.state.service
    assert service.get_document(document_id).revision == 0
    assert service.store.latest_semantic_spec(document_id) is None
    assert not [
        item for item in service.store.all_audit_records() if item.event_type == "revision.created"
    ]
    session = service.store.get_agent_session(pending["session_id"])
    assert session.status == "failed" and session.end_revision == 0
    calls = service.store.list_tool_calls(session.id)
    assert len(calls) == 1 and calls[0].status == "rejected"
    assert calls[0].error_code == "tool_intent_mismatch"
    audits = [
        item
        for item in service.store.all_audit_records()
        if item.event_type == "permission.rejected" and item.tool_call_id == calls[0].id
    ]
    assert len(audits) == 1


def test_draw_dry_run_closes_without_approval_and_cannot_authorize_commit(
    client: TestClient,
) -> None:
    document_id = _new_document(client)
    response = _draw(client, document_id, SENTENCE, dry_run=True)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["session_id"]
    assert result["approval_id"] == ""
    assert result["approval_required"] is False
    assert result["approval_intent"] == {}
    store = client.app.state.service.store
    session = store.get_agent_session(result["session_id"])
    assert session.status == "completed" and session.end_revision == 0
    assert store.list_tool_approvals(session.id) == []
    assert store.list_tool_calls(session.id) == []

    refused = client.post(
        f"/api/v2/agent/sessions/{session.id}/approvals",
        json={
            "tool_name": "draw_text_plan",
            "document_id": document_id,
            "intent": {"schema": "m7-nl-write-intent/1"},
        },
    )
    assert refused.status_code == 409
    assert client.app.state.service.get_document(document_id).revision == 0


def test_draw_dry_run_failure_is_terminal_and_returns_its_session(client: TestClient) -> None:
    document_id = _new_document(client)
    response = _draw(client, document_id, "把所有的东西都连起来", dry_run=True)
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "typesafe_spec_no_device"
    assert detail["session_id"]
    store = client.app.state.service.store
    session = store.get_agent_session(detail["session_id"])
    assert session.status == "failed" and session.end_revision == 0
    assert store.list_tool_approvals(session.id) == []
    assert store.list_tool_calls(session.id) == []
    assert client.app.state.service.get_document(document_id).revision == 0


def _assert_draw_failed_closeout(client: TestClient, document_id: str, pending, response) -> None:
    assert response.status_code == 409, response.text
    service = client.app.state.service
    store = service.store
    assert service.get_document(document_id).revision == 0
    assert [entry.action for entry in service.get_history(document_id)] == ["create"]
    assert store.latest_semantic_spec(document_id) is None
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


def test_draw_precommit_failure_has_one_failed_closeout_and_no_revision(
    client: TestClient, monkeypatch
) -> None:
    from agentcad import m7_layout_materialization as materialization

    document_id = _new_document(client)
    prepared = _prepare_draw(client, document_id, SENTENCE)
    assert prepared.status_code == 202, prepared.text
    pending = prepared.json()
    nl_resolve(client, pending)
    monkeypatch.setattr(
        materialization,
        "materialization_matches_document",
        lambda _layout, _document: ["injected precommit failure"],
    )
    response = _apply_draw(client, document_id, SENTENCE, pending)
    _assert_draw_failed_closeout(client, document_id, pending, response)


def test_draw_mid_commit_failure_has_one_failed_closeout_and_no_revision(
    client: TestClient, monkeypatch
) -> None:
    from agentcad.store import StoreRevisionConflictError

    document_id = _new_document(client)
    prepared = _prepare_draw(client, document_id, SENTENCE)
    assert prepared.status_code == 202, prepared.text
    pending = prepared.json()
    nl_resolve(client, pending)
    store = client.app.state.service.store
    real_write = store._write_tool_call  # noqa: SLF001 - fault-injection seam
    writes = {"count": 0}

    def failing_write(connection, tool_call):
        writes["count"] += 1
        if writes["count"] == 1:
            raise StoreRevisionConflictError("injected HTTP mid-commit failure")
        return real_write(connection, tool_call)

    monkeypatch.setattr(store, "_write_tool_call", failing_write)
    response = _apply_draw(client, document_id, SENTENCE, pending)
    _assert_draw_failed_closeout(client, document_id, pending, response)


def test_draw_apply_does_not_close_an_ordinary_session(client: TestClient) -> None:
    document_id = _new_document(client)
    harness = client.app.state.harness
    session = harness.create_session(
        AgentSessionCreateRequest(
            document_id=document_id,
            metadata={"workflow": "semantic-agent"},
        )
    )
    approval = harness.request_approval(
        session.id,
        ToolApprovalCreateRequest(
            tool_name="draw_text_plan",
            document_id=document_id,
            intent={"schema": "ordinary-session-intent"},
        ),
    )

    response = client.post(
        f"/api/v2/documents/{document_id}/agent/text-plan",
        json={
            "sentence": SENTENCE,
            "approval_id": approval.id,
            "approval_intent": {},
        },
    )
    assert response.status_code == 409, response.text
    assert harness.get_session(session.id).status == "active"
    assert harness.get_session(session.id).end_revision is None


def test_rejected_session_closeout_is_repaired_on_retry(client: TestClient, monkeypatch) -> None:
    document_id = _new_document(client)
    prepared = _prepare_draw(client, document_id, SENTENCE)
    assert prepared.status_code == 202, prepared.text
    pending = prepared.json()
    harness = client.app.state.harness
    real_transition = harness._runtime.transit_session
    calls = {"count": 0}

    def fail_once(*args, **kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError("injected terminal transition failure")
        return real_transition(*args, **kwargs)

    monkeypatch.setattr(harness._runtime, "transit_session", fail_once)
    with pytest.raises(RuntimeError, match="injected terminal transition failure"):
        client.post(
            f"/api/v2/agent/approvals/{pending['approval_id']}/resolve",
            json={"approved": False, "actor": "王工", "note": "第一次拒绝"},
        )
    assert harness.store.get_tool_approval(pending["approval_id"]).status == "rejected"
    assert harness.get_session(pending["session_id"]).status == "active"

    monkeypatch.setattr(harness._runtime, "transit_session", real_transition)
    response = client.post(
        f"/api/v2/agent/approvals/{pending['approval_id']}/resolve",
        json={"approved": False, "actor": "王工", "note": "补偿关闭"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "rejected"
    session = harness.get_session(pending["session_id"])
    assert session.status == "cancelled" and session.end_revision == 0


def test_draw_apply_with_missing_approval_returns_stable_error(client: TestClient) -> None:
    document_id = _new_document(client)
    response = client.post(
        f"/api/v2/documents/{document_id}/agent/text-plan",
        json={
            "sentence": SENTENCE,
            "approval_id": "ap_missing",
            "approval_intent": {},
        },
    )
    assert response.status_code == 404, response.text
    detail = response.json()["detail"]
    assert detail.get("error", detail.get("code")) == "tool_approval_not_found"
    assert client.app.state.service.get_document(document_id).revision == 0


def test_draw_postcommit_reconciliation_returns_the_committed_fact(
    client: TestClient, monkeypatch
) -> None:
    from agentcad import m7_layout_materialization as materialization

    document_id = _new_document(client)
    prepared = _prepare_draw(client, document_id, SENTENCE)
    assert prepared.status_code == 202, prepared.text
    pending = prepared.json()
    nl_resolve(client, pending)
    real_reconciliation = materialization.materialization_matches_document
    calls = {"count": 0}

    def fail_only_after_commit(layout, document):
        calls["count"] += 1
        if calls["count"] == 1:
            return real_reconciliation(layout, document)
        return ["injected HTTP postcommit reconciliation failure"]

    monkeypatch.setattr(
        materialization,
        "materialization_matches_document",
        fail_only_after_commit,
    )
    response = _apply_draw(client, document_id, SENTENCE, pending)
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "postcommit_reconciliation_failed"
    assert detail["committed"] is True
    assert detail["document_id"] == document_id
    assert detail["revision"] == 1
    assert detail["session_id"] == pending["session_id"]
    assert detail["approval_id"] == pending["approval_id"]
    assert detail["approval_required"] is False
    assert detail["spec_digest"] == pending["spec_digest"]
    assert detail["canonical_layout_digest"] == pending["canonical_layout_digest"]
    assert detail["materialization_digest"] == pending["materialization_digest"]
    assert detail["reconciliation_problems"] == [
        "injected HTTP postcommit reconciliation failure"
    ]
    assert detail["retryable"] is False

    store = client.app.state.service.store
    assert store.get_agent_session(pending["session_id"]).status == "completed"
    assert store.get_agent_session(pending["session_id"]).end_revision == 1
    assert store.get_tool_approval(pending["approval_id"]).status == "consumed"
    assert client.app.state.service.get_document(document_id).revision == 1


@pytest.mark.parametrize("partial", ["approval_id", "approval_intent"])
def test_draw_approval_id_and_intent_must_be_supplied_together(
    client: TestClient, partial: str
) -> None:
    document_id = _new_document(client)
    overrides = {partial: "approval-only" if partial == "approval_id" else {}}
    response = _prepare_draw(client, document_id, SENTENCE, **overrides)
    assert response.status_code == 422, response.text
    assert client.app.state.service.get_document(document_id).revision == 0


def test_selected_port_binding_is_reflected_in_requirement_and_session_receipts(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def choose_two_port_vessel(_self, _state, questions):
        return {
            "model": "judge-stub",
            "answers": {
                question: {
                    "choice": (
                        "horizontal_vessel"
                        if "horizontal_vessel" in definition["criteria"]
                        else sorted(definition["criteria"])[0]
                    ),
                    "confidence": 0.9,
                }
                for question, definition in questions.items()
            },
        }

    monkeypatch.setattr(TypesafeClient, "judge", choose_two_port_vessel)
    document_id = _new_document(client)
    response = _draw(
        client,
        document_id,
        "添加一台燃料盐泵 P-101，添加一个罐 V-101，把 P-101 接到 V-101 的入口",
    )
    assert response.status_code == 200, response.text
    result = response.json()
    connection = next(row for row in result["requirements"] if row["kind"] == "connect")
    assert connection["status"] == "fulfilled"
    assert connection["object_ids"] == ["cn_1"]
    assert connection["evidence"]["source_port_id"] == "out"
    assert connection["evidence"]["target_port_id"] == "in"
    assert connection["evidence"]["source_port_resolution"] == "inferred_unique"
    assert connection["evidence"]["target_port_resolution"] == "selected"
    session = client.app.state.service.store.get_agent_session(result["session_id"])
    assert session.metadata["nl_receipt"]["requirements"] == result["requirements"]
    assert result["approval_intent"]["requirements"] == result["requirements"]


def test_prepare_quality_is_computed_from_the_exact_preview_not_the_stored_empty_document(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agentcad.drafting_engine import DraftingEngine

    document_id = _new_document(client)
    captured = []
    real_report = DraftingEngine.report_document

    def capture_report(self, document):
        captured.append(document)
        return real_report(self, document)

    monkeypatch.setattr(DraftingEngine, "report_document", capture_report)
    response = _prepare_draw(client, document_id, SENTENCE)
    assert response.status_code == 202, response.text
    quality = response.json()["quality"]
    assert quality["revision"] == 1
    assert isinstance(quality["score"], (int, float))
    assert isinstance(quality["passed"], bool)
    assert isinstance(quality["blocker_count"], int)
    assert isinstance(quality["issue_codes"], list)
    assert quality["engine_version"] >= 1
    assert captured, "pending quality must evaluate the in-memory result, not no document"
    preview = captured[-1]
    assert preview.revision == 1
    assert {getattr(element, "text", "") for element in preview.elements} >= {
        "缓冲罐\nV-101", "燃料盐泵\nP-101"
    }
    assert client.app.state.service.get_document(document_id).revision == 0
