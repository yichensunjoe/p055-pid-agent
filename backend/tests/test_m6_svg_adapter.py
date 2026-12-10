from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from agentcad.config import Settings
from agentcad.drafting_geometry import symbol_port_point
from agentcad.m6_candidate_models import SourceArtifactRef
from agentcad.m6_svg_adapter import (
    SvgImportError,
    derive_svg_candidates,
    import_svg_source,
    ingest_svg,
)
from agentcad.main import create_app
from agentcad.models import (
    ConnectorElement,
    ConnectorEndpoint,
    CreateDocumentRequest,
    Document,
    Point,
    SymbolDefinition,
    SymbolElement,
)
from agentcad.service import DocumentService
from agentcad.store import SQLiteDocumentStore
from agentcad.svg import render_svg
from agentcad.svg_vector import parse_svg_document
from agentcad.symbols import SymbolRegistry


def _artifact() -> SourceArtifactRef:
    return SourceArtifactRef(
        artifact_id="doc_source",
        source_document_id="doc_source",
        source_revision=0,
        content_hash="pinned-content",
    )


def _derive(payload: bytes, registry: SymbolRegistry | None = None):
    return derive_svg_candidates(
        parse_svg_document(payload),
        artifact=_artifact(),
        target_document_id="doc_target",
        registry=registry or SymbolRegistry(),
    )


def _classification_fixture() -> bytes:
    return b'''<svg viewBox="0 0 400 160">
      <g id="pump" data-symbol-key="centrifugal_pump"><circle id="pump-body" cx="40" cy="40" r="20" /></g>
      <g id="tank" data-symbol-key="buffer_tank"><rect id="tank-body" x="200" y="20" width="60" height="60" /></g>
      <g id="mystery" data-symbol-key="vendor_specific"><path id="mystery-body" d="M330 20 L350 20 L350 40 L330 40 Z" /></g>
      <text id="tag-p" x="30" y="70">P001</text>
      <text id="tag-t" x="210" y="90">T001</text>
      <text id="tag-x" x="130" y="40" font-size="20">X999</text>
    </svg>'''


def _service(tmp_path, name="svg-m6.db") -> DocumentService:
    return DocumentService(SQLiteDocumentStore(tmp_path / name), SymbolRegistry())


def test_clusters_classification_and_unique_text_binding_are_deterministic() -> None:
    candidates = _derive(_classification_fixture())

    by_type = {}
    for candidate in candidates:
        by_type.setdefault(candidate.candidate_type, []).append(candidate)
    assert len(by_type["symbol_class"]) == 2
    assert len(by_type["unresolved"]) == 2
    pump = next(c for c in by_type["symbol_class"] if c.proposed_semantics.symbol_class == "centrifugal_pump")
    tank = next(c for c in by_type["symbol_class"] if c.proposed_semantics.symbol_class == "buffer_tank")
    assert pump.proposed_semantics.equipment_tag == "P001"
    assert tank.proposed_semantics.equipment_tag == "T001"
    assert set(pump.region.element_refs) == {"pump-body", "tag-p"}
    assert set(tank.region.element_refs) == {"tank-body", "tag-t"}
    assert pump.region.text_spans[0].text == "P001"
    assert {c.proposed_semantics.unresolved_reason for c in by_type["unresolved"]} == {
        "out_of_catalog",
        "ambiguous",
    }
    assert [c.candidate_id for c in candidates] == [c.candidate_id for c in _derive(_classification_fixture())]
    assert all(c.review_status == "proposed" for c in candidates)


def test_generic_geometry_clusters_by_contact_and_containment_without_fuzzy_names() -> None:
    candidates = _derive(
        b'''<svg viewBox="0 0 300 120">
          <g id="buffer_tank">
            <rect id="body" x="10" y="10" width="50" height="60" />
            <circle id="floating-part" cx="35" cy="40" r="5" />
            <rect id="touching-part" x="60" y="20" width="5" height="20" />
          </g>
          <rect id="distant" x="200" y="20" width="20" height="20" />
        </svg>'''
    )

    tank = next(c for c in candidates if c.candidate_type == "symbol_class")
    assert tank.proposed_semantics.symbol_class == "buffer_tank"
    assert set(tank.region.element_refs) == {"body", "floating-part", "touching-part"}
    distant = next(c for c in candidates if c.candidate_type == "unresolved")
    assert distant.region.element_refs == ["distant"]
    assert distant.proposed_semantics.unresolved_reason == "insufficient_evidence"


def test_exact_group_name_and_ambiguous_catalogue_matches_have_distinct_outcomes() -> None:
    named = _derive(
        '<svg viewBox="0 0 100 100"><g id="named" label="离心泵"><circle id="body" cx="20" cy="20" r="10" /></g></svg>'.encode()
    )
    assert named[0].candidate_type == "symbol_class"
    assert named[0].proposed_semantics.symbol_class == "centrifugal_pump"

    registry = SymbolRegistry()
    duplicate = SymbolDefinition(
        key="another_pump",
        name="Another pump",
        category="test",
        width=1,
        height=1,
        metadata={"aliases": ["centrifugal_pump"]},
    )
    original_list = registry.list
    registry.list = lambda: [*original_list(), duplicate]
    ambiguous = _derive(
        b'<svg viewBox="0 0 100 100"><g id="pump" data-symbol-key="centrifugal_pump"><circle id="body" cx="20" cy="20" r="10" /></g></svg>',
        registry,
    )
    assert ambiguous[0].candidate_type == "unresolved"
    assert ambiguous[0].proposed_semantics.unresolved_reason == "ambiguous"


def test_unbound_and_equidistant_tags_are_unresolved_not_assigned() -> None:
    candidates = _derive(_classification_fixture())

    ambiguous = next(c for c in candidates if c.proposed_semantics.unresolved_reason == "ambiguous")
    assert "tag-x" in ambiguous.region.element_refs
    assert ambiguous.region.text_spans[0].text == "X999"
    assert ambiguous.confidence.value == 0.0


def test_unsupported_visible_feature_becomes_unresolved_evidence() -> None:
    candidates = _derive(
        b'''<svg viewBox="0 0 100 100">
          <g id="pump" data-symbol-key="centrifugal_pump"><circle id="body" cx="20" cy="20" r="10" /></g>
          <video id="unsupported-video" />
        </svg>'''
    )

    unresolved = next(c for c in candidates if c.candidate_type == "unresolved")
    assert unresolved.region.element_refs == ["unsupported-video"]
    assert unresolved.proposed_semantics.unresolved_reason == "insufficient_evidence"


def test_unknown_explicit_group_stays_one_unresolved_cluster() -> None:
    candidates = _derive(
        b'''<svg viewBox="0 0 200 100"><g id="vendor" data-symbol-key="vendor_specific">
          <circle id="outer" cx="30" cy="30" r="20" /><circle id="inner" cx="30" cy="30" r="5" />
        </g></svg>'''
    )

    assert len(candidates) == 1
    assert candidates[0].candidate_type == "unresolved"
    assert candidates[0].proposed_semantics.unresolved_reason == "out_of_catalog"
    assert set(candidates[0].region.element_refs) == {"outer", "inner"}


def test_ingestion_is_pinned_idempotent_and_never_writes_target(tmp_path) -> None:
    service = _service(tmp_path)
    payload = b'<svg viewBox="0 0 100 100"><g id="pump" data-symbol-key="centrifugal_pump"><circle id="body" cx="20" cy="20" r="10" /></g></svg>'
    source = import_svg_source(service, payload, name="Pinned SVG")
    target = service.create_document(CreateDocumentRequest(name="Engineering target"))

    first = ingest_svg(service, source, payload, target_document_id=target.id)
    second = ingest_svg(service, source, payload, target_document_id=target.id)

    assert first["engineering_write_performed"] is False
    assert first["counts"]["symbol_class"] == 1
    assert first["filed"] == first["candidate_ids"]
    assert second["filed"] == []
    assert second["already_present"] == first["candidate_ids"]
    assert second["extraction_digest"] == first["extraction_digest"]
    assert service.get_document(target.id).revision == 0
    assert service.get_document(target.id).elements == []
    stored = service.store.get_semantic_candidate(first["candidate_ids"][0])
    assert stored.review_status == "proposed"
    assert stored.region.region_id.startswith("m6reg_")


def test_invalid_svg_source_and_payload_mismatch_fail_before_any_write(tmp_path) -> None:
    service = _service(tmp_path)
    with pytest.raises(SvgImportError) as raised:
        import_svg_source(service, b"<html>Wikimedia Error</html>")
    assert raised.value.code == "svg_schema_invalid"
    assert service.list_documents() == []

    source = import_svg_source(service, b"<svg viewBox=\"0 0 10 10\" />")
    target = service.create_document(CreateDocumentRequest(name="target"))
    with pytest.raises(SvgImportError) as raised:
        ingest_svg(service, source, b'<svg viewBox="0 0 20 20" />', target_document_id=target.id)
    assert raised.value.code == "source_payload_mismatch"
    assert service.store.list_semantic_candidates() == []
    assert service.get_document(target.id).revision == 0


def test_ingestion_requires_a_real_distinct_target(tmp_path) -> None:
    service = _service(tmp_path)
    payload = b'<svg viewBox="0 0 10 10" />'
    source = import_svg_source(service, payload)

    for target_id in ("", source.id, "doc_missing"):
        with pytest.raises(SvgImportError) as raised:
            ingest_svg(service, source, payload, target_document_id=target_id)
        assert raised.value.code == "target_document_invalid"
    assert service.store.list_semantic_candidates() == []


def test_candidate_batch_rolls_back_on_sqlite_failure(tmp_path) -> None:
    database = tmp_path / "atomic.db"
    service = _service(tmp_path, database.name)
    source = import_svg_source(service, _classification_fixture())
    target = service.create_document(CreateDocumentRequest(name="target"))
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TRIGGER reject_svg_candidate BEFORE INSERT ON semantic_candidates BEGIN SELECT RAISE(FAIL, 'injected candidate failure'); END"
        )
    try:
        with pytest.raises(sqlite3.IntegrityError, match="injected candidate failure"):
            ingest_svg(service, source, _classification_fixture(), target_document_id=target.id)
    finally:
        with sqlite3.connect(database) as connection:
            connection.execute("DROP TRIGGER reject_svg_candidate")

    assert service.store.list_semantic_candidates() == []
    assert service.get_document(target.id).revision == 0
    assert service.get_document(target.id).elements == []


def _native_svg(flow_direction: str = "forward") -> bytes:
    registry = SymbolRegistry()
    pump_definition = registry.get("centrifugal_pump")
    tank_definition = registry.get("buffer_tank")
    pump = SymbolElement(
        id="pump",
        symbol_key="centrifugal_pump",
        position=Point(x=100, y=200),
        width=pump_definition.width,
        height=pump_definition.height,
        label="P-101",
    )
    tank = SymbolElement(
        id="tank",
        symbol_key="buffer_tank",
        position=Point(x=500, y=200),
        width=tank_definition.width,
        height=tank_definition.height,
        label="V-101",
    )
    discharge = next(port for port in pump_definition.ports if port.id == "discharge")
    inlet = next(port for port in tank_definition.ports if port.id == "in")
    source_point = symbol_port_point(pump, discharge, pump_definition)
    target_point = symbol_port_point(tank, inlet, tank_definition)
    connector = ConnectorElement(
        id="cn_1",
        points=[source_point, target_point],
        source=ConnectorEndpoint(element_id="pump", port_id="discharge", point=source_point),
        target=ConnectorEndpoint(element_id="tank", port_id="in", point=target_point),
        routing="direct",
        flow_direction=flow_direction,
    )
    document = Document(id="doc_native", revision=1, elements=[pump, tank, connector])
    return render_svg(document, registry).encode("utf-8")


def test_native_svg_yields_two_symbols_and_one_directed_connection() -> None:
    candidates = _derive(_native_svg())

    assert len(candidates) == 3
    symbols = [c for c in candidates if c.candidate_type == "symbol_class"]
    assert {(c.proposed_semantics.symbol_class, c.proposed_semantics.equipment_tag) for c in symbols} == {
        ("centrifugal_pump", "P-101"),
        ("buffer_tank", "V-101"),
    }
    relationship = next(c for c in candidates if c.candidate_type == "connection_relationship")
    assert relationship.proposed_semantics.relationship_source == "P-101"
    assert relationship.proposed_semantics.relationship_target == "V-101"
    assert "cn_1" in relationship.region.element_refs


def test_reverse_flow_swaps_relationship_roles() -> None:
    candidates = _derive(_native_svg("reverse"))

    relationship = next(c for c in candidates if c.candidate_type == "connection_relationship")
    assert relationship.proposed_semantics.relationship_source == "V-101"
    assert relationship.proposed_semantics.relationship_target == "P-101"


def test_missing_direction_and_mismatched_declared_endpoint_are_unresolved() -> None:
    undirected = _derive(_native_svg("none"))
    assert not any(c.candidate_type == "connection_relationship" for c in undirected)
    unresolved = next(c for c in undirected if c.candidate_type == "unresolved" and "cn_1" in c.region.element_refs)
    assert unresolved.proposed_semantics.unresolved_reason == "insufficient_evidence"

    mismatched = _derive(
        _native_svg().replace(b'data-source-element-id="pump"', b'data-source-element-id="missing"', 1)
    )
    assert not any(c.candidate_type == "connection_relationship" for c in mismatched)
    unresolved = next(c for c in mismatched if c.candidate_type == "unresolved" and "cn_1" in c.region.element_refs)
    assert unresolved.proposed_semantics.unresolved_reason == "ambiguous"


def test_equidistant_endpoint_and_multi_subpath_never_create_a_connection() -> None:
    candidates = _derive(
        b'''<svg viewBox="0 0 100 100">
          <g id="p1" data-symbol-key="centrifugal_pump"><rect id="b1" x="0" y="0" width="20" height="20" /><text id="t1" x="5" y="5">P001</text></g>
          <g id="p2" data-symbol-key="buffer_tank"><rect id="b2" x="24" y="0" width="20" height="20" /><text id="t2" x="30" y="5">V001</text></g>
          <line id="ambiguous-line" x1="22" y1="10" x2="22" y2="40" data-flow-direction="forward" />
          <path id="multi" d="M0 0 L5 0 M10 10 L15 10" data-flow-direction="forward" />
        </svg>'''
    )

    assert not any(c.candidate_type == "connection_relationship" for c in candidates)
    unresolved = next(c for c in candidates if c.candidate_type == "unresolved" and "ambiguous-line" in c.region.element_refs)
    assert unresolved.proposed_semantics.unresolved_reason == "ambiguous"


def _confirm_and_apply(client: TestClient, source_id: str, target_id: str, candidate_id: str) -> dict:
    confirmed = client.post(
        f"/api/v2/documents/{source_id}/m6/candidates/{candidate_id}/decisions",
        json={"action": "confirm", "reviewer_identity": "human-reviewer", "reviewer_action": "核对 SVG 语义证据"},
    )
    assert confirmed.status_code == 200, confirmed.text
    patch = client.post(
        f"/api/v2/documents/{target_id}/m6/patches",
        json={"finding_id": confirmed.json()["finding_id"]},
    )
    assert patch.status_code == 200, patch.text
    applied = client.post(
        f"/api/v2/documents/{target_id}/m6/patches/{patch.json()['patch_id']}/apply",
        json={},
    )
    assert applied.status_code == 200, applied.text
    return applied.json()


def test_native_svg_confirm_apply_revert_uses_real_m6_routes(tmp_path) -> None:
    settings = Settings(database_path=tmp_path / "svg-native-m6.db", frontend_dist=tmp_path, cors_origins=[])
    with TestClient(create_app(settings)) as client:
        service = client.app.state.service
        source = import_svg_source(service, _native_svg(), name="Native SVG evidence")
        target = service.create_document(CreateDocumentRequest(name="SVG engineering target"))
        summary = ingest_svg(service, source, _native_svg(), target_document_id=target.id)
        candidates = [service.store.get_semantic_candidate(item) for item in summary["candidate_ids"]]
        ordered = [
            *[c for c in candidates if c.candidate_type == "symbol_class"],
            *[c for c in candidates if c.candidate_type == "connection_relationship"],
        ]
        assert len(ordered) == 3
        assert service.get_document(target.id).revision == 0

        applied = [_confirm_and_apply(client, source.id, target.id, candidate.candidate_id) for candidate in ordered]
        committed = service.get_document(target.id)
        assert committed.revision == 3
        assert {element.label for element in committed.elements if element.type == "symbol"} == {"P-101", "V-101"}
        connector = next(element for element in committed.elements if element.type == "connector")
        assert connector.source.port_id == "discharge"
        assert connector.target.port_id == "in"
        assert service.get_document(source.id).revision == 0
        created_ids = {element.id for element in committed.elements}

        for record in reversed(applied):
            reverted = client.post(
                f"/api/v2/documents/{target.id}/m6/apply-records/{record['apply_id']}/revert",
                json={},
            )
            assert reverted.status_code == 200, reverted.text
        assert not created_ids & {element.id for element in service.get_document(target.id).elements}
        assert service.audit.verify_chain().ok is True


def test_unresolved_svg_connection_cannot_be_confirmed(tmp_path) -> None:
    settings = Settings(database_path=tmp_path / "svg-unresolved.db", frontend_dist=tmp_path, cors_origins=[])
    with TestClient(create_app(settings)) as client:
        service = client.app.state.service
        source = import_svg_source(service, _native_svg("none"))
        target = service.create_document(CreateDocumentRequest(name="target"))
        summary = ingest_svg(service, source, _native_svg("none"), target_document_id=target.id)
        unresolved_id = next(
            item for item in summary["candidate_ids"] if service.store.get_semantic_candidate(item).candidate_type == "unresolved"
        )

        response = client.post(
            f"/api/v2/documents/{source.id}/m6/candidates/{unresolved_id}/decisions",
            json={"action": "confirm", "reviewer_identity": "human-reviewer", "reviewer_action": "试图确认无方向连接"},
        )
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "unresolved_has_no_finding"
        assert service.get_document(target.id).revision == 0


def test_catalogue_looking_geometry_id_does_not_create_a_symbol_fact() -> None:
    candidates = _derive(
        b'<svg viewBox="0 0 100 100"><path id="buffer_tank" d="M0 0H10 M20 0H30" /></svg>'
    )

    assert len(candidates) == 1
    assert candidates[0].candidate_type == "unresolved"
    assert candidates[0].proposed_semantics.unresolved_reason == "insufficient_evidence"


def test_nested_conflicting_semantic_groups_are_ambiguous_not_two_facts() -> None:
    candidates = _derive(
        b'''<svg viewBox="0 0 100 100">
          <g id="outer" data-symbol-key="centrifugal_pump">
            <g id="inner" data-symbol-key="buffer_tank"><circle id="shared" cx="20" cy="20" r="10" /></g>
          </g>
        </svg>'''
    )

    assert len(candidates) == 2
    assert not any(candidate.candidate_type == "symbol_class" for candidate in candidates)
    assert {candidate.proposed_semantics.unresolved_reason for candidate in candidates} == {"ambiguous"}
    assert all(candidate.region.element_refs == ["shared"] for candidate in candidates)


def test_unsupported_css_suppresses_confirmable_facts_and_files_evidence() -> None:
    candidates = _derive(
        b'''<svg viewBox="0 0 100 100"><style>.x { display:none }</style>
          <g id="pump" class="x" data-symbol-key="centrifugal_pump"><circle id="body" cx="20" cy="20" r="10" /></g>
        </svg>'''
    )

    assert not any(candidate.candidate_type == "symbol_class" for candidate in candidates)
    assert any(
        candidate.candidate_type == "unresolved"
        and candidate.region.element_refs == ["/svg/style[0]"]
        for candidate in candidates
    )
    assert any(
        candidate.candidate_type == "unresolved" and "body" in candidate.region.element_refs
        for candidate in candidates
    )
