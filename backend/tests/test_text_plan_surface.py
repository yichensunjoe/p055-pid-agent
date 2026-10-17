"""The natural-language surface: one sentence in, one governed revision out.

The companion tests for the ``text-plan`` route, declared in ``surface_contract.py`` with the
tool ``draw_text_plan``. What is proved here is the surface behaviour, not the planner's (that
is ``test_m7_text_planner.py``) or the materializer's (that is
``test_m7_layout_materialization.py``): the route drives them in order, refuses a non-empty
target *before* anything is written, and stamps the audit with the identity chain plus the
contract version the surface ran against.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from agentcad import m7_layout_contract as contract
from agentcad.config import Settings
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


def _draw(client: TestClient, document_id: str, sentence: str, **overrides):
    body = {"sentence": sentence, "api_key": "test-key"}
    body.update(overrides)
    return client.post(f"/api/v2/documents/{document_id}/agent/text-plan", json=body)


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

    service = client.app.state.service
    document = service.get_document(document_id)
    assert document.revision == 1
    assert document.elements, "the drawing exists"
    # The words on the drawing are the tags the sentence wrote.
    drawn_words = {getattr(element, "text", "") for element in document.elements}
    assert {"V-101", "P-101"} <= drawn_words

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
    assert client.app.state.service.get_document(document_id).revision == 0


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

    service = client.app.state.service
    assert service.get_document(document_id).revision == 0
    assert not service.get_document(document_id).elements
    assert not [
        record
        for record in _audit_records(client, document_id)
        if record.event_type == "revision.created"
    ]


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
    # pre-unhide catalogue shape by hiding temperature_transmitter for this request only.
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
