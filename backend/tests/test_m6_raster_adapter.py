from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from agentcad.config import Settings
from agentcad.engineering_ir import document_content_hash
from agentcad.m6_candidate_core import filing_decision
from agentcad.m6_candidate_models import (
    CandidateEvidence,
    SourceArtifactRef,
    candidate_comparison_payload,
)
from agentcad.m6_raster_adapter import (
    RasterImportError,
    derive_raster_candidates,
    import_raster_source,
    ingest_raster,
)
from agentcad.m6_region import region_id_is_current
from agentcad.m6_replay import replay_patch
from agentcad.m6_source_adapter import (
    CandidateIdentityConflict,
    M6SourceAdapter,
    SourceVerificationError,
    TargetDocumentError,
)
from agentcad.main import create_app
from agentcad.models import CreateDocumentRequest, Document, Point, TextElement
from agentcad.pid_detector_dataset import load_detection_class_map
from agentcad.raster_models import (
    RASTER_PACKET_SCHEMA,
    RASTER_PROCEDURE_VERSION,
    PixelBox,
    RasterConnectionObservation,
    RasterDetection,
    RasterExtractionPackage,
    RasterIssue,
    RasterRoute,
    RasterTextObservation,
)
from agentcad.service import DocumentService
from agentcad.store import SQLiteDocumentStore, StoredDocument
from agentcad.symbols import SymbolRegistry

CLASS_MAP_PATH = (
    Path(__file__).parents[1] / "agentcad" / "data" / "symbol_detection_class_map.json"
)
WIDTH = 640
HEIGHT = 240


@pytest.fixture(autouse=True)
def _isolate_symbol_registry_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PID_AGENT_SYMBOL_PATHS", raising=False)
    monkeypatch.delenv("AGENTCAD_SYMBOL_PATHS", raising=False)


def _class_map():
    return load_detection_class_map(CLASS_MAP_PATH)


def _image_bytes(*, color: str = "white") -> bytes:
    output = BytesIO()
    Image.new("RGB", (WIDTH, HEIGHT), color).save(output, format="PNG")
    return output.getvalue()


def _box(x: float, y: float, width: float, height: float) -> PixelBox:
    return PixelBox(x=x, y=y, width=width, height=height)


def _text(text: str, box: PixelBox) -> RasterTextObservation:
    return RasterTextObservation(box=box, text=text, score=0.9)


def _two_host_observations():
    pump = RasterDetection(
        box=_box(40, 60, 60, 60), class_key="centrifugal_pump", score=0.875
    )
    tank = RasterDetection(box=_box(400, 60, 80, 80), class_key="buffer_tank", score=0.75)
    pump_tag = _text("P-101", _box(40, 140, 50, 20))
    tank_tag = _text("V-101", _box(400, 160, 50, 20))
    route = RasterRoute(points=((100.0, 90.0), (240.0, 90.0), (240.0, 110.0), (400.0, 110.0)))
    return pump, tank, pump_tag, tank_tag, route


def _packet(
    *,
    detections=(),
    texts=(),
    routes=(),
    connections=(),
    issues=(),
    image_bytes: bytes | None = None,
    source_bytes: bytes | None = None,
) -> tuple[RasterExtractionPackage, bytes]:
    image_bytes = image_bytes or _image_bytes()
    actual_source = image_bytes if source_bytes is None else source_bytes
    registry = SymbolRegistry()
    packet = RasterExtractionPackage(
        schema=RASTER_PACKET_SCHEMA,
        source_sha256=hashlib.sha256(actual_source).hexdigest(),
        image_sha256=hashlib.sha256(image_bytes).hexdigest(),
        page=2,
        width=WIDTH,
        height=HEIGHT,
        extractor_version="fake-detector/1",
        procedure_version=RASTER_PROCEDURE_VERSION,
        checkpoint_sha256=hashlib.sha256(b"fake checkpoint").hexdigest(),
        checkpoint_model="fake-detector/1",
        ocr_engine="fake-ocr",
        ocr_version="fake-ocr/1",
        registry_fingerprint=registry.fingerprint(),
        class_map_sha256=hashlib.sha256(CLASS_MAP_PATH.read_bytes()).hexdigest(),
        detections=tuple(detections),
        texts=tuple(texts),
        routes=tuple(routes),
        connections=tuple(connections),
        issues=tuple(issues),
    )
    return packet, image_bytes


def _two_host_packet(*, direction: str | None = "forward", source_bytes: bytes | None = None):
    pump, tank, pump_tag, tank_tag, route = _two_host_observations()
    issues = []
    if direction is not None:
        issues.append(
            RasterIssue(
                code="flow_direction",
                message=direction,
                severity="info",
                observation_ids=(route.observation_id,),
            )
        )
    return _packet(
        detections=(tank, pump),
        texts=(tank_tag, pump_tag),
        routes=(route,),
        issues=issues,
        source_bytes=source_bytes,
    )


def _replay_packet():
    pump, tank, pump_tag, tank_tag, route = _two_host_observations()
    branch = RasterRoute(points=((240.0, 90.0), (240.0, 200.0)))
    first_junction = RasterConnectionObservation(
        kind="t_junction",
        point=(240.0, 90.0),
        route_ids=(route.observation_id, branch.observation_id),
    )
    second_junction = RasterConnectionObservation(
        kind="crossing",
        point=(240.0, 110.0),
        route_ids=(route.observation_id, branch.observation_id),
    )
    forward = RasterIssue(
        code="flow_direction",
        message="forward",
        observation_ids=(route.observation_id,),
    )
    reverse = RasterIssue(
        code="flow_direction",
        message="reverse",
        observation_ids=(route.observation_id, branch.observation_id),
    )
    gap = RasterIssue(
        code="collinear_route_gap",
        message="two route observations require review",
        observation_ids=(pump.observation_id, route.observation_id, branch.observation_id),
    )
    return _packet(
        detections=(pump, tank),
        texts=(pump_tag, tank_tag),
        routes=(route, branch),
        connections=(first_junction, second_junction),
        issues=(forward, reverse, gap),
    )


def _shuffle_all_packet_references(packet: RasterExtractionPackage) -> RasterExtractionPackage:
    return packet.model_copy(
        update={
            "detections": tuple(reversed(packet.detections)),
            "texts": tuple(reversed(packet.texts)),
            "routes": tuple(reversed(packet.routes)),
            "connections": tuple(
                connection.model_copy(
                    update={"route_ids": tuple(reversed(connection.route_ids))}
                )
                for connection in reversed(packet.connections)
            ),
            "issues": tuple(
                issue.model_copy(
                    update={"observation_ids": tuple(reversed(issue.observation_ids))}
                )
                for issue in reversed(packet.issues)
            ),
        }
    )


def _artifact() -> SourceArtifactRef:
    return SourceArtifactRef(
        artifact_id="doc_raster_source",
        source_document_id="doc_raster_source",
        source_revision=0,
        content_hash="pinned-content",
    )


def _derive(packet: RasterExtractionPackage):
    return derive_raster_candidates(
        packet,
        artifact=_artifact(),
        target_document_id="doc_target",
        registry=SymbolRegistry(),
        class_map=_class_map(),
    )


def _service(tmp_path: Path, name: str = "raster-m6.db") -> DocumentService:
    return DocumentService(SQLiteDocumentStore(tmp_path / name), SymbolRegistry())


def _target(service: DocumentService, **metadata):
    return service.create_document(
        CreateDocumentRequest(name="Raster target", width=WIDTH, height=HEIGHT, metadata=metadata)
    )


def test_full_region_identities_text_spans_and_candidate_birth_shape() -> None:
    pump, tank, pump_tag, tank_tag, route = _two_host_observations()
    pump_tag = _text("  P-101  ", pump_tag.box)
    packet, _ = _packet(
        detections=(pump, tank),
        texts=(pump_tag, tank_tag),
        routes=(route,),
        issues=(
            RasterIssue(
                code="flow_direction",
                message="forward",
                observation_ids=(route.observation_id,),
            ),
        ),
    )

    candidates = _derive(packet)

    assert [candidate.candidate_id for candidate in candidates] == sorted(
        candidate.candidate_id for candidate in candidates
    )
    assert len(candidates) == 3
    assert all(candidate.review_status == "proposed" for candidate in candidates)
    assert all(candidate.confidence.calibration_class == "not_measured" for candidate in candidates)
    assert all(candidate.producer.key in {"repair_llm_model", "deterministic_rule_engine"} for candidate in candidates)
    pump_candidate = next(
        candidate
        for candidate in candidates
        if candidate.proposed_semantics.equipment_tag == "P-101"
    )
    assert pump_candidate.candidate_type == "symbol_class"
    assert pump_candidate.producer.key == "repair_llm_model"
    assert pump_candidate.confidence.source == "model"
    assert pump_candidate.region.page == 2
    assert pump_candidate.region.coordinate_frame == "pixels"
    assert re.fullmatch(r"m6reg_[0-9a-f]{64}", pump_candidate.region.region_id)
    assert region_id_is_current(pump_candidate.region)
    assert pump_candidate.region.geometry_selector is not None
    assert pump_candidate.region.geometry_selector.model_dump() == {
        "x": 40.0,
        "y": 60.0,
        "width": 60.0,
        "height": 60.0,
    }
    assert [span.text for span in pump_candidate.region.text_spans] == ["  P-101  "]
    assert pump_candidate.region.text_spans[0].bounds is not None
    assert pump_candidate.region.element_refs == sorted(
        [pump.observation_id, pump_tag.observation_id]
    )


def test_reverse_class_map_retains_every_competitor_and_unknown_classes_fail_closed() -> None:
    reducer = RasterDetection(box=_box(20, 20, 40, 40), class_key="reducer", score=0.8)
    unknown = RasterDetection(box=_box(100, 20, 40, 40), class_key="vendor_specific", score=0.7)
    packet, _ = _packet(detections=(reducer, unknown))

    candidates = _derive(packet)

    assert len(candidates) == 2
    assert all(candidate.candidate_type == "unresolved" for candidate in candidates)
    ambiguous = next(
        candidate
        for candidate in candidates
        if candidate.proposed_semantics.unresolved_reason == "ambiguous"
    )
    competitors = {
        evidence.observed_value
        for evidence in ambiguous.evidence
        if evidence.kind == "catalogue"
    }
    assert competitors == {"concentric_reducer", "eccentric_reducer"}
    out_of_catalog = next(
        candidate
        for candidate in candidates
        if candidate.proposed_semantics.unresolved_reason == "out_of_catalog"
    )
    assert out_of_catalog.region.element_refs == [unknown.observation_id]


def test_equidistant_text_hosts_stay_unresolved_with_all_competitors() -> None:
    left = RasterDetection(box=_box(40, 40, 40, 40), class_key="centrifugal_pump", score=0.8)
    right = RasterDetection(box=_box(160, 40, 40, 40), class_key="buffer_tank", score=0.8)
    tag = _text("P-101", _box(110, 50, 20, 20))
    packet, _ = _packet(detections=(left, right), texts=(tag,))

    candidates = _derive(packet)

    ambiguous = next(
        candidate
        for candidate in candidates
        if candidate.candidate_type == "unresolved"
        and candidate.proposed_semantics.unresolved_reason == "ambiguous"
    )
    assert set(ambiguous.region.element_refs) == {
        left.observation_id,
        right.observation_id,
        tag.observation_id,
    }
    assert [span.text for span in ambiguous.region.text_spans] == ["P-101"]
    assert not any(candidate.proposed_semantics.equipment_tag for candidate in candidates)


def test_unique_host_with_distinct_bound_tags_is_ambiguous_not_a_standalone_tag() -> None:
    pump = RasterDetection(box=_box(40, 40, 40, 40), class_key="centrifugal_pump", score=0.8)
    first = _text("P-101", _box(40, 90, 40, 10))
    second = _text("P-102", _box(40, 105, 40, 10))
    packet, _ = _packet(detections=(pump,), texts=(first, second))

    candidates = _derive(packet)

    assert len(candidates) == 1
    assert candidates[0].candidate_type == "unresolved"
    assert candidates[0].proposed_semantics.unresolved_reason == "ambiguous"
    assert {span.text for span in candidates[0].region.text_spans} == {"P-101", "P-102"}
    assert not any(candidate.candidate_type == "equipment_tag" for candidate in candidates)


def test_six_decimal_host_reach_is_inclusive_and_beyond_reach_is_unresolved() -> None:
    pump = RasterDetection(box=_box(10, 10, 10, 10), class_key="centrifugal_pump", score=0.8)
    within = _text("P-101", _box(39, 10, 10, 10))
    packet, _ = _packet(detections=(pump,), texts=(within,))
    symbol = next(candidate for candidate in _derive(packet) if candidate.candidate_type == "symbol_class")
    assert symbol.proposed_semantics.equipment_tag == "P-101"

    beyond = _text("P-101", _box(39.000001, 10, 10, 10))
    packet, _ = _packet(detections=(pump,), texts=(beyond,))
    candidates = _derive(packet)
    unresolved = next(candidate for candidate in candidates if candidate.candidate_type == "unresolved")
    assert unresolved.proposed_semantics.unresolved_reason == "insufficient_evidence"
    assert unresolved.producer.key == "deterministic_rule_engine"
    assert all(not candidate.proposed_semantics.equipment_tag for candidate in candidates)


def test_direction_is_explicit_and_reverse_flow_swaps_relationship_roles() -> None:
    forward, _ = _two_host_packet(direction="forward")
    reverse, _ = _two_host_packet(direction="reverse")

    forward_relationship = next(
        candidate for candidate in _derive(forward) if candidate.candidate_type == "connection_relationship"
    )
    reverse_relationship = next(
        candidate for candidate in _derive(reverse) if candidate.candidate_type == "connection_relationship"
    )

    assert forward_relationship.proposed_semantics.relationship_source == "P-101"
    assert forward_relationship.proposed_semantics.relationship_target == "V-101"
    assert reverse_relationship.proposed_semantics.relationship_source == "V-101"
    assert reverse_relationship.proposed_semantics.relationship_target == "P-101"
    assert any(
        evidence.observed_value == "forward" for evidence in forward_relationship.evidence
    )


def test_missing_direction_and_equidistant_endpoints_never_infer_from_position() -> None:
    missing, _ = _two_host_packet(direction=None)
    candidates = _derive(missing)
    assert not any(candidate.candidate_type == "connection_relationship" for candidate in candidates)
    unresolved = next(candidate for candidate in candidates if candidate.candidate_type == "unresolved")
    assert unresolved.proposed_semantics.unresolved_reason == "insufficient_evidence"
    assert any("240.0" in evidence.detail for evidence in unresolved.evidence)

    pump, tank, pump_tag, tank_tag, _route = _two_host_observations()
    tied_pump = pump.model_copy(update={"box": _box(40, 60, 60, 60)})
    tied_tank = tank.model_copy(update={"box": _box(100, 140, 80, 80)})
    tied_route = RasterRoute(points=((100.0, 130.0), (240.0, 130.0), (400.0, 130.0)))
    issue = RasterIssue(
        code="flow_direction",
        message="forward",
        observation_ids=(tied_route.observation_id,),
    )
    packet, _ = _packet(
        detections=(tied_pump, tied_tank),
        texts=(pump_tag, tank_tag),
        routes=(tied_route,),
        issues=(issue,),
    )
    tied_candidates = _derive(packet)
    assert not any(candidate.candidate_type == "connection_relationship" for candidate in tied_candidates)
    assert any(
        candidate.candidate_type == "unresolved"
        and candidate.proposed_semantics.unresolved_reason == "ambiguous"
        and tied_route.observation_id in candidate.region.element_refs
        for candidate in tied_candidates
    )


def _duplicate_tag_packet():
    pump, tank, pump_tag, _tank_tag, route = _two_host_observations()
    duplicate_tag = _text("P-101", _box(400, 160, 50, 20))
    tagless = RasterDetection(box=_box(520, 20, 30, 30), class_key="gate_valve", score=0.8)
    direction = RasterIssue(
        code="flow_direction",
        message="forward",
        observation_ids=(route.observation_id,),
    )
    return _packet(
        detections=(pump, tank, tagless),
        texts=(pump_tag, duplicate_tag),
        routes=(route,),
        issues=(direction,),
    )


def test_duplicate_tags_on_distinct_hosts_suppress_relationships() -> None:
    pump, tank, pump_tag, _tank_tag, _route = _two_host_observations()
    duplicate_tag = _text("P-101", _box(400, 160, 50, 20))
    packet, _ = _duplicate_tag_packet()

    candidates = _derive(packet)

    assert not any(candidate.candidate_type == "connection_relationship" for candidate in candidates)
    assert not any(candidate.proposed_semantics.equipment_tag for candidate in candidates)
    tagless_symbols = [
        candidate for candidate in candidates if candidate.candidate_type == "symbol_class"
    ]
    assert len(tagless_symbols) == 1
    assert tagless_symbols[0].proposed_semantics.symbol_class == "gate_valve"
    competing_refs = {
        pump.observation_id,
        tank.observation_id,
        pump_tag.observation_id,
        duplicate_tag.observation_id,
    }
    duplicate_candidates = [
        candidate
        for candidate in candidates
        if candidate.candidate_type == "unresolved"
        and _route.observation_id not in candidate.region.element_refs
        and any(span.text == "P-101" for span in candidate.region.text_spans)
    ]
    assert len(duplicate_candidates) == 2
    for candidate in duplicate_candidates:
        assert candidate.proposed_semantics.unresolved_reason == "ambiguous"
        assert competing_refs <= set(candidate.region.element_refs)
        assert {span.text for span in candidate.region.text_spans} == {"P-101"}
    route_candidate = next(
        candidate
        for candidate in candidates
        if candidate.candidate_type == "unresolved"
        and _route.observation_id in candidate.region.element_refs
    )
    assert route_candidate.proposed_semantics.unresolved_reason == "ambiguous"


def test_duplicate_tag_candidates_cannot_be_confirmed_or_applied(tmp_path: Path) -> None:
    settings = Settings(
        database_path=tmp_path / "raster-duplicate-tags.db",
        frontend_dist=tmp_path,
        cors_origins=[],
    )
    with TestClient(create_app(settings)) as client:
        service = client.app.state.service
        packet, image_bytes = _duplicate_tag_packet()
        source = import_raster_source(service, packet, image_bytes)
        target = _target(service)
        summary = ingest_raster(
            service, source, image_bytes, packet, target_document_id=target.id
        )
        candidates = [service.store.get_semantic_candidate(item) for item in summary.candidate_ids]
        duplicates = [
            candidate
            for candidate in candidates
            if candidate.candidate_type == "unresolved"
            and packet.routes[0].observation_id not in candidate.region.element_refs
            and any(span.text == "P-101" for span in candidate.region.text_spans)
        ]
        assert len(duplicates) == 2
        assert all(candidate.candidate_type == "unresolved" for candidate in duplicates)

        for candidate in duplicates:
            response = client.post(
                f"/api/v2/documents/{source.id}/m6/candidates/{candidate.candidate_id}/decisions",
                json={
                    "action": "confirm",
                    "reviewer_identity": "human-reviewer",
                    "reviewer_action": "试图确认全局重复位号",
                },
            )
            assert response.status_code == 409
            assert response.json()["detail"]["code"] == "unresolved_has_no_finding"
        assert service.store.list_structured_patches() == []
        assert service.store.list_apply_records() == []
        assert service.get_document(target.id).revision == 0


def test_route_only_observation_uses_deterministic_producer() -> None:
    route = RasterRoute(points=((10.0, 10.0), (100.0, 10.0)))
    packet, _ = _packet(routes=(route,))

    candidates = _derive(packet)

    assert len(candidates) == 1
    assert candidates[0].candidate_type == "unresolved"
    assert candidates[0].producer.key == "deterministic_rule_engine"
    assert candidates[0].confidence.source == "deterministic_rule"


def test_conflicting_direction_evidence_is_ambiguous() -> None:
    _pump, _tank, _pump_tag, _tank_tag, route = _two_host_observations()
    packet, _ = _packet(
        detections=(_pump, _tank),
        texts=(_pump_tag, _tank_tag),
        routes=(route,),
        issues=(
            RasterIssue(
                code="flow_direction",
                message="forward",
                observation_ids=(route.observation_id,),
            ),
            RasterIssue(
                code="flow_direction",
                message="reverse",
                observation_ids=(route.observation_id,),
            ),
        ),
    )

    candidates = _derive(packet)

    assert not any(candidate.candidate_type == "connection_relationship" for candidate in candidates)
    route_candidate = next(
        candidate
        for candidate in candidates
        if candidate.candidate_type == "unresolved"
        and route.observation_id in candidate.region.element_refs
    )
    assert route_candidate.proposed_semantics.unresolved_reason == "ambiguous"


def test_traced_junctions_and_waypoints_remain_observations() -> None:
    pump, tank, pump_tag, tank_tag, route = _two_host_observations()
    branch = RasterRoute(points=((240.0, 90.0), (240.0, 200.0)))
    junction = RasterConnectionObservation(
        kind="t_junction",
        point=(240.0, 90.0),
        route_ids=(route.observation_id, branch.observation_id),
    )
    direction = RasterIssue(
        code="flow_direction",
        message="forward",
        observation_ids=(route.observation_id,),
    )
    packet, _ = _packet(
        detections=(pump, tank),
        texts=(pump_tag, tank_tag),
        routes=(route, branch),
        connections=(junction,),
        issues=(direction,),
    )

    candidates = _derive(packet)

    assert not any(candidate.candidate_type == "connection_relationship" for candidate in candidates)
    junction_candidate = next(
        candidate for candidate in candidates if junction.observation_id in candidate.region.element_refs
    )
    assert junction_candidate.candidate_type == "unresolved"
    assert junction_candidate.proposed_semantics.unresolved_reason == "insufficient_evidence"
    assert any(
        evidence.observed_value == "t_junction" for evidence in junction_candidate.evidence
    )
    route_candidate = next(
        candidate
        for candidate in candidates
        if candidate.candidate_type == "unresolved"
        and any(
            evidence.observed_value == route.observation_id
            for evidence in candidate.evidence
        )
    )
    assert any("240.0" in evidence.detail for evidence in route_candidate.evidence)


def test_derivation_rejects_class_map_b_with_packet_a_identity(tmp_path: Path) -> None:
    packet, _ = _two_host_packet()
    payload = json.loads(CLASS_MAP_PATH.read_text(encoding="utf-8"))
    for mapping in payload["symbol_mappings"]:
        if mapping["symbol_key"] == "centrifugal_pump":
            mapping["class_key"] = "booster_pump"
            mapping["relation"] = "specialization"
            break
    map_b_path = tmp_path / "class-map-b.json"
    map_b_path.write_text(json.dumps(payload), encoding="utf-8")
    registry = SymbolRegistry()
    map_b = load_detection_class_map(map_b_path, registry=registry)
    assert map_b.registry_fingerprint == _class_map().registry_fingerprint

    with pytest.raises(ValueError, match="class.map.*SHA-256"):
        derive_raster_candidates(
            packet,
            artifact=_artifact(),
            target_document_id="doc_target",
            registry=registry,
            class_map=map_b,
        )
    assert "source_sha256" not in map_b.model_dump(mode="json", by_alias=True)


def test_ingest_hashes_and_loads_the_same_class_map_bytes_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _service(tmp_path)
    packet, image_bytes = _two_host_packet()
    source = import_raster_source(service, packet, image_bytes)
    target = _target(service)
    original_bytes = Path.read_bytes
    original_text = Path.read_text
    reads = []

    def counted_bytes(path, *args, **kwargs):
        if path == CLASS_MAP_PATH:
            reads.append("bytes")
        return original_bytes(path, *args, **kwargs)

    def counted_text(path, *args, **kwargs):
        if path == CLASS_MAP_PATH:
            reads.append("text")
        return original_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_bytes", counted_bytes)
    monkeypatch.setattr(Path, "read_text", counted_text)
    summary = ingest_raster(
        service, source, image_bytes, packet, target_document_id=target.id
    )

    assert summary.filed_count == 3
    assert reads == ["bytes"]


def test_derivation_replay_is_stable_across_observation_order_and_time() -> None:
    packet, _ = _replay_packet()
    shuffled = _shuffle_all_packet_references(packet)
    assert len(shuffled.connections) == 2
    assert len(shuffled.issues) == 3

    first = _derive(packet)
    second = derive_raster_candidates(
        shuffled,
        artifact=_artifact(),
        target_document_id="doc_target",
        registry=SymbolRegistry(),
        class_map=_class_map(),
    )

    assert [candidate.candidate_id for candidate in first] == [
        candidate.candidate_id for candidate in second
    ]
    assert [candidate_comparison_payload(candidate) for candidate in first] == [
        candidate_comparison_payload(candidate) for candidate in second
    ]


def test_real_reingestion_with_all_nested_references_shuffled_is_idempotent(
    tmp_path: Path,
) -> None:
    service = _service(tmp_path)
    packet, image_bytes = _replay_packet()
    source = import_raster_source(service, packet, image_bytes)
    target = _target(service)
    first = ingest_raster(
        service, source, image_bytes, packet, target_document_id=target.id
    )

    second = ingest_raster(
        service,
        source,
        image_bytes,
        _shuffle_all_packet_references(packet),
        target_document_id=target.id,
    )

    assert second.candidate_ids == first.candidate_ids
    assert second.extraction_digest == first.extraction_digest
    assert second.filed == []
    assert second.already_present == first.candidate_ids
    assert second.already_present_count == first.filed_count
    assert service.get_document(source.id).revision == 0
    assert service.get_document(target.id).revision == 0


def test_ingestion_is_idempotent_and_preserves_zero_engineering_revisions(tmp_path: Path) -> None:
    service = _service(tmp_path)
    packet, image_bytes = _two_host_packet()
    source = import_raster_source(service, packet, image_bytes, name="Raster page 2")
    target = _target(service)

    first = ingest_raster(service, source, image_bytes, packet, target_document_id=target.id)
    second = ingest_raster(service, source, image_bytes, packet, target_document_id=target.id)

    assert source.canvas.width == WIDTH and source.canvas.height == HEIGHT
    assert source.metadata["raster_page"] == 2
    assert source.metadata["raster_origin"] == [0, 0]
    assert first.engineering_write_performed is False
    assert first.candidate_ids == sorted(first.candidate_ids)
    assert first.filed == first.candidate_ids
    assert first.filed_count == 3
    assert first.already_present_count == 0
    assert first.counts == {
        "candidates": 3,
        "symbol_class": 2,
        "connection_relationship": 1,
        "unresolved": 0,
    }
    assert second.filed == []
    assert second.already_present == first.candidate_ids
    assert second.already_present_count == 3
    assert second.extraction_digest == first.extraction_digest
    assert service.get_document(source.id).revision == 0
    assert service.get_document(target.id).revision == 0
    assert service.get_document(target.id).elements == []
    assert all(
        candidate.review_status == "proposed"
        for candidate in service.store.list_semantic_candidates()
    )


def test_distinct_original_source_identity_survives_import_and_ingest(tmp_path: Path) -> None:
    service = _service(tmp_path)
    original = b"original single-page PDF bytes"
    packet, image_bytes = _two_host_packet(source_bytes=original)
    source = import_raster_source(service, packet, image_bytes, source_bytes=original)
    target = _target(service)

    summary = ingest_raster(service, source, image_bytes, packet, target_document_id=target.id)

    assert summary.filed_count == 3
    assert source.metadata["raster_source_sha256"] == hashlib.sha256(original).hexdigest()
    assert source.metadata["raster_image_sha256"] != source.metadata["raster_source_sha256"]
    assert service.get_document(target.id).revision == 0


def test_same_candidate_id_with_different_content_conflicts_and_rolls_back(tmp_path: Path) -> None:
    service = _service(tmp_path)
    packet, image_bytes = _two_host_packet()
    source = import_raster_source(service, packet, image_bytes)
    target = _target(service)
    adapter = M6SourceAdapter(service.store, service.symbols)
    artifact = adapter.pin_source(source.id)
    candidates = derive_raster_candidates(
        packet,
        artifact=artifact,
        target_document_id=target.id,
        registry=service.symbols,
        class_map=_class_map(),
    )
    tampered = candidates[1].model_copy(
        update={
            "evidence": [
                CandidateEvidence(kind="rule", detail="same identity, contradictory content")
            ]
        }
    )
    service.store.file_semantic_candidates(
        [(tampered, filing_decision(tampered))],
        source_document_id=source.id,
        expected_source_revision=artifact.source_revision,
        expected_source_content_hash=artifact.content_hash,
    )

    with pytest.raises(CandidateIdentityConflict) as raised:
        ingest_raster(service, source, image_bytes, packet, target_document_id=target.id)

    assert raised.value.code == "candidate_identity_conflict"
    assert [candidate.candidate_id for candidate in service.store.list_semantic_candidates()] == [
        tampered.candidate_id
    ]
    assert service.get_document(source.id).revision == 0
    assert service.get_document(target.id).revision == 0


def test_packet_image_and_source_content_drift_are_rejected_without_new_filing(tmp_path: Path) -> None:
    service = _service(tmp_path)
    packet, image_bytes = _two_host_packet()
    source = import_raster_source(service, packet, image_bytes)
    target = _target(service)

    with pytest.raises(RasterImportError) as raised:
        ingest_raster(
            service,
            source,
            _image_bytes(color="black"),
            packet,
            target_document_id=target.id,
        )
    assert raised.value.code == "source_payload_mismatch"

    drifted_packet = packet.model_copy(update={"extractor_version": "drifted-extractor/2"})
    with pytest.raises(RasterImportError) as raised:
        ingest_raster(
            service,
            source,
            image_bytes,
            drifted_packet,
            target_document_id=target.id,
        )
    assert raised.value.code == "source_payload_mismatch"

    stored = service.store.get(source.id)
    assert stored is not None
    drifted_source = stored.document.model_copy(
        update={
            "elements": [
                TextElement(id="source-drift", position=Point(x=1, y=1), text="drift")
            ]
        }
    )
    service.store.save(
        StoredDocument(document=drifted_source, undo_stack=[], redo_stack=[])
    )
    with pytest.raises(SourceVerificationError) as raised:
        ingest_raster(service, source, image_bytes, packet, target_document_id=target.id)
    assert raised.value.code == "source_content_drift"
    assert service.store.list_semantic_candidates() == []
    assert service.get_document(target.id).revision == 0


def test_target_must_exist_be_distinct_and_match_pixel_canvas(tmp_path: Path) -> None:
    service = _service(tmp_path)
    packet, image_bytes = _two_host_packet()
    source = import_raster_source(service, packet, image_bytes)

    for target_id in ("", source.id, "doc_missing"):
        with pytest.raises(TargetDocumentError) as raised:
            ingest_raster(service, source, image_bytes, packet, target_document_id=target_id)
        assert raised.value.code == "target_document_invalid"

    wrong_size = service.create_document(CreateDocumentRequest(name="wrong", width=20, height=20))
    wrong_origin = _target(service, raster_origin=[1, 0])
    for target in (wrong_size, wrong_origin):
        with pytest.raises(TargetDocumentError) as raised:
            ingest_raster(service, source, image_bytes, packet, target_document_id=target.id)
        assert raised.value.code == "target_canvas_mismatch"
    assert service.store.list_semantic_candidates() == []


def test_ingest_passes_target_guard_identity_to_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _service(tmp_path)
    packet, image_bytes = _two_host_packet()
    source = import_raster_source(service, packet, image_bytes)
    target = _target(service)
    original = service.store.file_semantic_candidates
    observed = {}

    def checked(entries, **kwargs):
        observed.update(kwargs)
        return original(entries, **kwargs)

    monkeypatch.setattr(service.store, "file_semantic_candidates", checked)
    summary = ingest_raster(
        service, source, image_bytes, packet, target_document_id=target.id
    )

    assert summary.filed_count == 3
    assert observed["expected_target_document_id"] == target.id
    assert observed["expected_target_revision"] == target.revision
    assert observed["expected_target_content_hash"] == document_content_hash(target)
    assert observed["expected_target_canvas"] == (WIDTH, HEIGHT)
    assert observed["expected_target_origin"] == (0.0, 0.0)


@pytest.mark.parametrize(
    ("drift_kind", "expected_code"),
    [
        ("revision", "target_revision_drift"),
        ("content", "target_content_drift"),
        ("canvas", "target_canvas_drift"),
        ("origin", "target_canvas_drift"),
    ],
)
def test_target_drift_inside_filing_transaction_rolls_back_everything(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    drift_kind: str,
    expected_code: str,
) -> None:
    service = _service(tmp_path, f"target-drift-{drift_kind}.db")
    packet, image_bytes = _two_host_packet()
    source = import_raster_source(service, packet, image_bytes)
    target = _target(service)
    original = service.store._verify_m6_source_on_write_connection

    def drift_after_source_verification(connection, **kwargs):
        original(connection, **kwargs)
        row = connection.execute(
            "SELECT data_json FROM documents WHERE id = ?", (target.id,)
        ).fetchone()
        current = Document.model_validate_json(row["data_json"])
        if drift_kind == "revision":
            drifted = current.model_copy(update={"revision": current.revision + 1})
        elif drift_kind == "content":
            drifted = current.model_copy(
                update={
                    "elements": [
                        TextElement(id="target-drift", position=Point(x=1, y=1), text="drift")
                    ]
                }
            )
        elif drift_kind == "canvas":
            drifted = current.model_copy(
                update={"canvas": current.canvas.model_copy(update={"width": WIDTH + 1})}
            )
        else:
            drifted = current.model_copy(
                update={"metadata": {**current.metadata, "raster_origin": [1, 0]}}
            )
        connection.execute(
            "UPDATE documents SET data_json = ? WHERE id = ?",
            (drifted.model_dump_json(), target.id),
        )

    monkeypatch.setattr(
        service.store,
        "_verify_m6_source_on_write_connection",
        drift_after_source_verification,
    )

    with pytest.raises(TargetDocumentError) as raised:
        ingest_raster(service, source, image_bytes, packet, target_document_id=target.id)

    assert raised.value.code == expected_code
    assert service.store.list_semantic_candidates() == []
    restored = service.get_document(target.id)
    assert restored.revision == 0
    assert restored.elements == []
    assert restored.canvas.width == WIDTH
    assert restored.metadata.get("raster_origin", [0, 0]) == [0, 0]


def test_candidate_batch_rolls_back_on_sqlite_failure(tmp_path: Path) -> None:
    database = tmp_path / "atomic-raster.db"
    service = _service(tmp_path, database.name)
    packet, image_bytes = _two_host_packet()
    source = import_raster_source(service, packet, image_bytes)
    target = _target(service)
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TRIGGER reject_raster_candidate BEFORE INSERT ON semantic_candidates "
            "BEGIN SELECT RAISE(FAIL, 'injected raster candidate failure'); END"
        )
    try:
        with pytest.raises(sqlite3.IntegrityError, match="injected raster candidate failure"):
            ingest_raster(service, source, image_bytes, packet, target_document_id=target.id)
    finally:
        with sqlite3.connect(database) as connection:
            connection.execute("DROP TRIGGER reject_raster_candidate")

    assert service.store.list_semantic_candidates() == []
    assert service.get_document(source.id).revision == 0
    assert service.get_document(target.id).revision == 0


def _confirm_compile_apply(
    client: TestClient, source_id: str, target_id: str, candidate_id: str
) -> tuple[dict, dict]:
    confirmed = client.post(
        f"/api/v2/documents/{source_id}/m6/candidates/{candidate_id}/decisions",
        json={
            "action": "confirm",
            "reviewer_identity": "human-reviewer",
            "reviewer_action": "核对光栅符号、位号、端点与显式方向证据",
        },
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
    return patch.json(), applied.json()


def test_real_m6_routes_confirm_apply_revert_replay_and_audit(tmp_path: Path) -> None:
    settings = Settings(
        database_path=tmp_path / "raster-governed.db", frontend_dist=tmp_path, cors_origins=[]
    )
    with TestClient(create_app(settings)) as client:
        service = client.app.state.service
        packet, image_bytes = _two_host_packet()
        source = import_raster_source(service, packet, image_bytes, name="Raster evidence")
        target = _target(service)
        summary = ingest_raster(
            service, source, image_bytes, packet, target_document_id=target.id
        )
        candidates = [service.store.get_semantic_candidate(item) for item in summary.candidate_ids]
        symbols = sorted(
            (candidate for candidate in candidates if candidate.candidate_type == "symbol_class"),
            key=lambda candidate: candidate.proposed_semantics.equipment_tag,
        )
        relationships = [
            candidate
            for candidate in candidates
            if candidate.candidate_type == "connection_relationship"
        ]
        assert len(symbols) == 2 and len(relationships) == 1
        assert service.get_document(source.id).revision == 0
        assert service.get_document(target.id).revision == 0

        applied = [
            _confirm_compile_apply(client, source.id, target.id, candidate.candidate_id)
            for candidate in [*symbols, *relationships]
        ]
        committed = service.get_document(target.id)
        assert committed.revision == 3
        assert {element.label for element in committed.elements if element.type == "symbol"} == {
            "P-101",
            "V-101",
        }
        connector = next(element for element in committed.elements if element.type == "connector")
        assert connector.source.port_id == "discharge"
        assert connector.target.port_id == "in"
        created_ids = {element.id for element in committed.elements}
        assert service.get_document(source.id).revision == 0

        for _patch, record in reversed(applied):
            reverted = client.post(
                f"/api/v2/documents/{target.id}/m6/apply-records/{record['apply_id']}/revert",
                json={},
            )
            assert reverted.status_code == 200, reverted.text
        assert not created_ids & {element.id for element in service.get_document(target.id).elements}

        for patch, record in applied:
            replay = replay_patch(
                service.store,
                service,
                service.symbols,
                patch["patch_id"],
                apply_id=record["apply_id"],
            )
            assert replay.ok is True
            assert replay.canonical_patch_match is True
            assert replay.semantic_poststate_match is True
        assert service.audit.verify_chain().ok is True


def test_unresolved_raster_candidate_cannot_be_confirmed_compiled_or_applied(tmp_path: Path) -> None:
    settings = Settings(
        database_path=tmp_path / "raster-unresolved.db", frontend_dist=tmp_path, cors_origins=[]
    )
    with TestClient(create_app(settings)) as client:
        service = client.app.state.service
        packet, image_bytes = _two_host_packet(direction=None)
        source = import_raster_source(service, packet, image_bytes)
        target = _target(service)
        summary = ingest_raster(
            service, source, image_bytes, packet, target_document_id=target.id
        )
        unresolved_id = next(
            candidate_id
            for candidate_id in summary.candidate_ids
            if service.store.get_semantic_candidate(candidate_id).candidate_type == "unresolved"
        )

        response = client.post(
            f"/api/v2/documents/{source.id}/m6/candidates/{unresolved_id}/decisions",
            json={
                "action": "confirm",
                "reviewer_identity": "human-reviewer",
                "reviewer_action": "试图确认没有方向证据的管线",
            },
        )

        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "unresolved_has_no_finding"
        assert service.store.list_structured_patches() == []
        assert service.store.list_apply_records() == []
        assert service.get_document(target.id).revision == 0
        assert service.get_document(target.id).elements == []
