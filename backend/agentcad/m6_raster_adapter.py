"""Raster extraction packets into the existing human-governed M6 review queue."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .engineering_ir import document_content_hash
from .m6_candidate_core import canonical_digest, filing_decision
from .m6_candidate_models import (
    CandidateEvidence,
    Confidence,
    FactKind,
    ProducerRef,
    ProposedSemantics,
    ProvenanceRef,
    SemanticCandidate,
    SourceArtifactRef,
    SourceRegion,
    TextSpan,
    strip_volatile_keys,
)
from .m6_region import bbox_geometry, build_source_region
from .m6_source_adapter import (
    TAG_TEXT_PATTERN,
    CandidateIdentityConflict,
    M6SourceAdapter,
    SourceVerificationError,
    TargetDocumentError,
)
from .models import CreateDocumentRequest, Document, StrictModel
from .pid_detector_dataset import DetectionClassMap, load_detection_class_map_bytes
from .raster_geometry import quantized_point_rect_distance
from .raster_models import (
    PixelBox,
    RasterDetection,
    RasterExtractionPackage,
    RasterRoute,
    RasterTextObservation,
    validate_raster_packet,
)
from .service import DocumentNotFoundError, DocumentService
from .store import M6FilingError
from .symbols import SymbolRegistry

M6_RASTER_ADAPTER_VERSION = "0.1.0"
M6_RASTER_RULES = "m6-raster-rules/1"
RASTER_BINDING_MIN_REACH = 24.0
RASTER_BINDING_SIZE_MULTIPLE = 2.0
RASTER_FLOW_DIRECTION_ISSUE = "flow_direction"
_CLASS_MAP_PATH = Path(__file__).parent / "data" / "symbol_detection_class_map.json"


class RasterImportError(ValueError):
    def __init__(self, message: str, *, code: str):
        super().__init__(message)
        self.code = code


class RasterIngestionSummary(StrictModel):
    artifact: SourceArtifactRef
    source_document_id: str
    target_document_id: str
    candidate_ids: list[str]
    filed: list[str]
    already_present: list[str]
    filed_count: int
    already_present_count: int
    counts: dict[str, int]
    unresolved_ids: list[str]
    extraction_digest: str
    engineering_write_performed: Literal[False] = False


@dataclass(frozen=True)
class _Binding:
    status: str
    detection_ids: tuple[str, ...] = ()
    distance: float | None = None


@dataclass(frozen=True)
class _HostState:
    symbol_key: str = ""
    tag: str = ""
    unresolved_reason: str = ""

    @property
    def resolved(self) -> bool:
        return bool(self.symbol_key and self.tag and not self.unresolved_reason)


@dataclass(frozen=True)
class _Direction:
    status: str = "missing"
    value: str = ""
    issue_ids: tuple[str, ...] = ()


def _canonical_packet(packet: RasterExtractionPackage) -> RasterExtractionPackage:
    updates = {}
    for field_name in ("detections", "texts", "routes", "connections", "issues"):
        observations = []
        for observation in sorted(
            getattr(packet, field_name), key=lambda item: item.observation_id
        ):
            references = {}
            for reference_name in ("route_ids", "observation_ids"):
                if hasattr(observation, reference_name):
                    references[reference_name] = tuple(
                        sorted(getattr(observation, reference_name))
                    )
            observations.append(
                observation.model_copy(update=references) if references else observation
            )
        updates[field_name] = tuple(observations)
    return packet.model_copy(update=updates)


def _packet_sha256(packet: RasterExtractionPackage) -> str:
    payload = packet.model_dump(mode="json", by_alias=True)
    for field_name in ("detections", "texts", "routes", "connections", "issues"):
        payload[field_name] = sorted(
            payload[field_name], key=lambda observation: observation["observation_id"]
        )
        for observation in payload[field_name]:
            for reference_name in ("route_ids", "observation_ids"):
                if reference_name in observation:
                    observation[reference_name] = sorted(observation[reference_name])
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _pixel_bounds(box: PixelBox) -> tuple[float, float, float, float]:
    return box.x, box.y, box.x + box.width, box.y + box.height


def _route_bounds(route: RasterRoute) -> tuple[float, float, float, float]:
    xs = [point[0] for point in route.points]
    ys = [point[1] for point in route.points]
    return min(xs), min(ys), max(xs), max(ys)


def _region(
    packet: RasterExtractionPackage,
    artifact: SourceArtifactRef,
    *,
    geometry: tuple[float, float, float, float] | None,
    element_refs: list[str] | tuple[str, ...],
    texts: tuple[RasterTextObservation, ...] = (),
) -> SourceRegion:
    ordered_texts = tuple(sorted(texts, key=lambda item: item.observation_id))
    region = build_source_region(
        artifact=artifact,
        geometry_selector=bbox_geometry(geometry) if geometry is not None else None,
        element_refs=sorted(set(element_refs)),
        text_spans=[
            TextSpan(text=text.text, bounds=bbox_geometry(_pixel_bounds(text.box)))
            for text in ordered_texts
        ],
    )
    return region.model_copy(update={"page": packet.page, "coordinate_frame": "pixels"})


def _candidate(
    packet: RasterExtractionPackage,
    *,
    artifact: SourceArtifactRef,
    region: SourceRegion,
    target_document_id: str,
    candidate_type: FactKind,
    facts: ProposedSemantics,
    evidence: list[CandidateEvidence],
    model_producer: bool,
    confidence_value: float,
) -> SemanticCandidate:
    producer = ProducerRef(
        key="repair_llm_model" if model_producer else "deterministic_rule_engine",
        version=packet.extractor_version if model_producer else packet.procedure_version,
    )
    candidate_id = "cand_m6_" + canonical_digest(
        {
            "rules": M6_RASTER_RULES,
            "packet_sha256": _packet_sha256(packet),
            "artifact": artifact.artifact_id,
            "source_revision": artifact.source_revision,
            "region": region.region_id,
            "target_document_id": target_document_id,
            "candidate_type": candidate_type,
            "facts": facts.model_dump(mode="json"),
            "producer": producer.key,
            "producer_version": producer.version,
        }
    )
    return SemanticCandidate(
        candidate_id=candidate_id,
        artifact=artifact,
        region=region,
        target_document_id=target_document_id,
        candidate_type=candidate_type,
        proposed_semantics=facts,
        confidence=Confidence(
            value=confidence_value,
            calibration_class="not_measured",
            source="model" if model_producer else "deterministic_rule",
        ),
        evidence=evidence,
        producer=producer,
        provenance=ProvenanceRef(
            provider="agentcad",
            model=packet.checkpoint_model or "",
            procedure_version=M6_RASTER_RULES,
        ),
        review_status="proposed",
    )


def _reach(detection: RasterDetection) -> float:
    return max(
        RASTER_BINDING_MIN_REACH,
        RASTER_BINDING_SIZE_MULTIPLE * max(detection.box.width, detection.box.height),
    )


def _nearest_detection(
    point: tuple[float, float], detections: tuple[RasterDetection, ...]
) -> _Binding:
    best_distance: float | None = None
    best: list[str] = []
    for detection in detections:
        distance = quantized_point_rect_distance(point, detection.box)
        if distance > _reach(detection):
            continue
        if best_distance is None or distance < best_distance:
            best_distance = distance
            best = [detection.observation_id]
        elif distance == best_distance:
            best.append(detection.observation_id)
    if best_distance is None:
        return _Binding("unbound")
    ordered = tuple(sorted(best))
    if len(ordered) != 1:
        return _Binding("ambiguous", ordered, best_distance)
    return _Binding("unique", ordered, best_distance)


def _text_anchor(text: RasterTextObservation) -> tuple[float, float]:
    return (
        text.box.x + text.box.width / 2,
        text.box.y + text.box.height / 2,
    )


def _text_span_evidence(
    text: RasterTextObservation,
    tag: str,
    binding: _Binding,
    region_id: str,
) -> list[CandidateEvidence]:
    return [
        CandidateEvidence(
            kind="observed_text",
            detail=f"OCR text {text.observation_id} reads {text.text!r}; tag reading is {tag!r}",
            region_id=region_id,
            observed_value=text.text,
        ),
        CandidateEvidence(
            kind="neighbour",
            detail=(
                f"six-decimal nearest-host result={binding.status}, "
                f"distance={binding.distance}, competitors={list(binding.detection_ids)}"
            ),
            region_id=region_id,
            observed_value=json.dumps(list(binding.detection_ids), separators=(",", ":")),
        ),
    ]


def _direction_evidence(packet: RasterExtractionPackage) -> dict[str, _Direction]:
    route_ids = {route.observation_id for route in packet.routes}
    directions: dict[str, _Direction] = {}
    for issue in sorted(packet.issues, key=lambda item: item.observation_id):
        if issue.code != RASTER_FLOW_DIRECTION_ISSUE:
            continue
        for route_id in issue.observation_ids:
            if route_id not in route_ids:
                continue
            previous = directions.get(route_id, _Direction())
            issue_ids = tuple(sorted([*previous.issue_ids, issue.observation_id]))
            value = issue.message.strip().lower()
            valid = len(issue.observation_ids) == 1 and value in {"forward", "reverse"}
            if previous.status != "missing" or (previous.issue_ids and not valid):
                directions[route_id] = _Direction("ambiguous", issue_ids=issue_ids)
            elif valid:
                directions[route_id] = _Direction("unique", value, issue_ids)
            else:
                directions[route_id] = _Direction("invalid", issue_ids=issue_ids)
    return directions


def _merge_reason(current: str, new: str) -> str:
    if current == "ambiguous" or new == "ambiguous":
        return "ambiguous"
    return current or new


def _load_packet_class_map(
    packet: RasterExtractionPackage, registry: SymbolRegistry
) -> DetectionClassMap:
    class_map_bytes = _CLASS_MAP_PATH.read_bytes()
    if packet.class_map_sha256 != hashlib.sha256(class_map_bytes).hexdigest():
        raise RasterImportError(
            "packet class-map identity does not match the pinned class map",
            code="class_map_mismatch",
        )
    class_map = load_detection_class_map_bytes(class_map_bytes, registry=registry)
    if packet.registry_fingerprint != registry.fingerprint():
        raise RasterImportError(
            "packet registry identity does not match the service symbol registry",
            code="registry_mismatch",
        )
    return class_map


def _validate_derivation_identity(
    packet: RasterExtractionPackage,
    *,
    registry: SymbolRegistry,
    class_map: DetectionClassMap,
) -> None:
    class_map.verify_source_sha256(packet.class_map_sha256)
    fingerprint = registry.fingerprint()
    if class_map.registry_fingerprint != fingerprint or packet.registry_fingerprint != fingerprint:
        raise ValueError("packet, class map and service registry fingerprints must match")


def derive_raster_candidates(
    packet: RasterExtractionPackage,
    *,
    artifact: SourceArtifactRef,
    target_document_id: str,
    registry: SymbolRegistry,
    class_map: DetectionClassMap,
) -> list[SemanticCandidate]:
    packet = _canonical_packet(packet)
    _validate_derivation_identity(packet, registry=registry, class_map=class_map)
    detections = tuple(sorted(packet.detections, key=lambda item: item.observation_id))
    detection_by_id = {item.observation_id: item for item in detections}
    reverse_map: dict[str, list[str]] = {}
    visible_keys = {definition.key for definition in registry.list()}
    for mapping in class_map.symbol_mappings:
        if mapping.exact_symbol_key in visible_keys:
            reverse_map.setdefault(mapping.class_key, []).append(mapping.exact_symbol_key)
    for matches in reverse_map.values():
        matches.sort()

    tag_readings = {
        text.observation_id: match.group(1)
        for text in packet.texts
        if (match := TAG_TEXT_PATTERN.match(text.text)) is not None
    }
    bindings = {
        text.observation_id: _nearest_detection(_text_anchor(text), detections)
        for text in packet.texts
        if text.observation_id in tag_readings
    }
    host_tags: dict[str, list[RasterTextObservation]] = {item.observation_id: [] for item in detections}
    for text in packet.texts:
        binding = bindings.get(text.observation_id)
        if binding is not None and binding.status == "unique":
            host_tags[binding.detection_ids[0]].append(text)

    tag_hosts: dict[str, set[str]] = {}
    tag_texts: dict[str, set[str]] = {}
    for detection_id, texts in host_tags.items():
        for text in texts:
            tag = tag_readings[text.observation_id]
            tag_hosts.setdefault(tag, set()).add(detection_id)
            tag_texts.setdefault(tag, set()).add(text.observation_id)
    duplicate_tags = {tag for tag, hosts in tag_hosts.items() if len(hosts) > 1}

    candidates: list[SemanticCandidate] = []
    host_states: dict[str, _HostState] = {}
    for detection in detections:
        matches = reverse_map.get(detection.class_key, [])
        texts = tuple(sorted(host_tags[detection.observation_id], key=lambda item: item.observation_id))
        tags = sorted({tag_readings[text.observation_id] for text in texts})
        unresolved_reason = ""
        symbol_key = ""
        if len(matches) == 1:
            symbol_key = matches[0]
        elif matches:
            unresolved_reason = "ambiguous"
        else:
            unresolved_reason = "out_of_catalog"
        if len(tags) > 1:
            unresolved_reason = "ambiguous"
        region_detection_ids = {detection.observation_id}
        region_text_ids = {text.observation_id for text in texts}
        for tag in tags:
            if tag in duplicate_tags:
                unresolved_reason = "ambiguous"
                region_detection_ids.update(tag_hosts[tag])
                region_text_ids.update(tag_texts[tag])
        region_texts = tuple(
            text
            for text in sorted(packet.texts, key=lambda item: item.observation_id)
            if text.observation_id in region_text_ids
        )
        region = _region(
            packet,
            artifact,
            geometry=_pixel_bounds(detection.box),
            element_refs=[*region_detection_ids, *region_text_ids],
            texts=region_texts,
        )
        evidence = [
            CandidateEvidence(
                kind="element_ref",
                detail=(
                    f"detection {detection.observation_id} class={detection.class_key!r} "
                    f"score={detection.score}"
                ),
                region_id=region.region_id,
                observed_value=detection.class_key,
            ),
            *(
                CandidateEvidence(
                    kind="catalogue",
                    detail=(
                        f"reverse class-map competitors for {detection.class_key!r}: {matches}"
                    ),
                    region_id=region.region_id,
                    observed_value=match,
                )
                for match in matches
            ),
            CandidateEvidence(
                kind="rule",
                detail=(
                    f"{M6_RASTER_RULES}: reverse exact-symbol mapping; "
                    f"all {len(matches)} competitors retained"
                ),
                region_id=region.region_id,
                observed_value=detection.class_key if not matches else "",
            ),
        ]
        evidence.extend(
            CandidateEvidence(
                kind="neighbour",
                detail=(
                    f"tag {tag!r} is bound to multiple hosts "
                    f"{sorted(tag_hosts[tag])} with texts {sorted(tag_texts[tag])}"
                ),
                region_id=region.region_id,
                observed_value=tag,
            )
            for tag in tags
            if tag in duplicate_tags
        )
        for text in texts:
            evidence.extend(
                _text_span_evidence(
                    text,
                    tag_readings[text.observation_id],
                    bindings[text.observation_id],
                    region.region_id,
                )
            )
        if symbol_key and not unresolved_reason:
            facts = ProposedSemantics(
                symbol_class=symbol_key,
                equipment_tag=tags[0] if len(tags) == 1 else "",
            )
            host_states[detection.observation_id] = _HostState(
                symbol_key=symbol_key,
                tag=tags[0] if len(tags) == 1 else "",
            )
            candidates.append(
                _candidate(
                    packet,
                    artifact=artifact,
                    region=region,
                    target_document_id=target_document_id,
                    candidate_type="symbol_class",
                    facts=facts,
                    evidence=evidence,
                    model_producer=True,
                    confidence_value=detection.score,
                )
            )
        else:
            reason = unresolved_reason or "insufficient_evidence"
            host_states[detection.observation_id] = _HostState(unresolved_reason=reason)
            candidates.append(
                _candidate(
                    packet,
                    artifact=artifact,
                    region=region,
                    target_document_id=target_document_id,
                    candidate_type="unresolved",
                    facts=ProposedSemantics(unresolved_reason=reason),
                    evidence=evidence,
                    model_producer=True,
                    confidence_value=0.0,
                )
            )

    for text in packet.texts:
        binding = bindings.get(text.observation_id)
        if binding is None or binding.status == "unique":
            continue
        tied_detections = [detection_by_id[item] for item in binding.detection_ids]
        region = _region(
            packet,
            artifact,
            geometry=_pixel_bounds(text.box),
            element_refs=[text.observation_id, *binding.detection_ids],
            texts=(text,),
        )
        reason = "ambiguous" if binding.status == "ambiguous" else "insufficient_evidence"
        evidence = _text_span_evidence(
            text, tag_readings[text.observation_id], binding, region.region_id
        )
        evidence.append(
            CandidateEvidence(
                kind="rule",
                detail=(
                    f"{M6_RASTER_RULES}: reach=max(24.0, 2*max(host width, host height)); "
                    "no standalone tag fact is created for a new host"
                ),
                region_id=region.region_id,
                observed_value=json.dumps(
                    [item.class_key for item in tied_detections], separators=(",", ":")
                ),
            )
        )
        candidates.append(
            _candidate(
                packet,
                artifact=artifact,
                region=region,
                target_document_id=target_document_id,
                candidate_type="unresolved",
                facts=ProposedSemantics(unresolved_reason=reason),
                evidence=evidence,
                model_producer=False,
                confidence_value=0.0,
            )
        )

    tag_counts: dict[str, int] = {}
    for state in host_states.values():
        if state.resolved:
            tag_counts[state.tag] = tag_counts.get(state.tag, 0) + 1

    directions = _direction_evidence(packet)
    unsupported_route_ids = {
        route_id for connection in packet.connections for route_id in connection.route_ids
    }
    for route in packet.routes:
        start = _nearest_detection(route.points[0], detections)
        end = _nearest_detection(route.points[-1], detections)
        direction = directions.get(route.observation_id, _Direction())
        reason = ""
        for binding in (start, end):
            if binding.status == "ambiguous":
                reason = _merge_reason(reason, "ambiguous")
            elif binding.status != "unique":
                reason = _merge_reason(reason, "insufficient_evidence")
        if direction.status == "ambiguous":
            reason = _merge_reason(reason, "ambiguous")
        elif direction.status != "unique":
            reason = _merge_reason(reason, "insufficient_evidence")
        if route.observation_id in unsupported_route_ids:
            reason = _merge_reason(reason, "insufficient_evidence")
        if (
            start.status == "unique"
            and end.status == "unique"
            and start.detection_ids == end.detection_ids
        ):
            reason = _merge_reason(reason, "insufficient_evidence")
        involved_ids = tuple(sorted({*start.detection_ids, *end.detection_ids}))
        for detection_id in involved_ids:
            state = host_states.get(detection_id, _HostState())
            if not state.resolved:
                reason = _merge_reason(reason, state.unresolved_reason)
            elif tag_counts.get(state.tag) != 1:
                reason = _merge_reason(reason, "ambiguous")
        involved_texts = tuple(
            sorted(
                (
                    text
                    for detection_id in involved_ids
                    for text in host_tags.get(detection_id, [])
                ),
                key=lambda item: item.observation_id,
            )
        )
        direction_issues = tuple(
            sorted(
                (
                    issue
                    for issue in packet.issues
                    if issue.observation_id in direction.issue_ids
                ),
                key=lambda item: item.observation_id,
            )
        )
        region = _region(
            packet,
            artifact,
            geometry=_route_bounds(route),
            element_refs=[
                route.observation_id,
                *involved_ids,
                *(text.observation_id for text in involved_texts),
                *direction.issue_ids,
            ],
            texts=involved_texts,
        )
        evidence = [
            CandidateEvidence(
                kind="geometry",
                detail=(
                    f"traced route waypoints={json.dumps(route.points)}; "
                    f"start={start.status}/{start.distance}/{list(start.detection_ids)}, "
                    f"end={end.status}/{end.distance}/{list(end.detection_ids)}"
                ),
                region_id=region.region_id,
                observed_value=route.observation_id,
            ),
            CandidateEvidence(
                kind="geometry",
                detail=(
                    f"explicit direction status={direction.status}, value={direction.value!r}, "
                    f"issues={list(direction.issue_ids)}; traced junction involvement="
                    f"{route.observation_id in unsupported_route_ids}"
                ),
                region_id=region.region_id,
                observed_value=direction.value,
            ),
            CandidateEvidence(
                kind="rule",
                detail=(
                    f"{M6_RASTER_RULES}: unique resolved tags/classes/endpoints plus explicit "
                    "flow_direction evidence are required; waypoints and junctions are observations"
                ),
                region_id=region.region_id,
            ),
            *(
                CandidateEvidence(
                    kind="element_ref",
                    detail=f"direction evidence {issue.observation_id}: {issue.message}",
                    region_id=region.region_id,
                    observed_value=issue.message,
                )
                for issue in direction_issues
            ),
        ]
        if not reason and start.status == "unique" and end.status == "unique":
            source_id = start.detection_ids[0]
            target_id = end.detection_ids[0]
            if direction.value == "reverse":
                source_id, target_id = target_id, source_id
            facts = ProposedSemantics(
                relationship_source=host_states[source_id].tag,
                relationship_target=host_states[target_id].tag,
            )
            score = min(
                detection_by_id[source_id].score,
                detection_by_id[target_id].score,
            )
            candidates.append(
                _candidate(
                    packet,
                    artifact=artifact,
                    region=region,
                    target_document_id=target_document_id,
                    candidate_type="connection_relationship",
                    facts=facts,
                    evidence=evidence,
                    model_producer=True,
                    confidence_value=score,
                )
            )
        else:
            candidates.append(
                _candidate(
                    packet,
                    artifact=artifact,
                    region=region,
                    target_document_id=target_document_id,
                    candidate_type="unresolved",
                    facts=ProposedSemantics(
                        unresolved_reason=reason or "insufficient_evidence"
                    ),
                    evidence=evidence,
                    model_producer=bool(involved_ids),
                    confidence_value=0.0,
                )
            )

    route_by_id = {route.observation_id: route for route in packet.routes}
    for connection in packet.connections:
        region = _region(
            packet,
            artifact,
            geometry=(connection.point[0], connection.point[1], *connection.point),
            element_refs=[connection.observation_id, *connection.route_ids],
        )
        candidates.append(
            _candidate(
                packet,
                artifact=artifact,
                region=region,
                target_document_id=target_document_id,
                candidate_type="unresolved",
                facts=ProposedSemantics(unresolved_reason="insufficient_evidence"),
                evidence=[
                    CandidateEvidence(
                        kind="geometry",
                        detail=(
                            f"traced {connection.kind} at {connection.point}; "
                            f"routes={sorted(connection.route_ids)}"
                        ),
                        region_id=region.region_id,
                        observed_value=connection.kind,
                    ),
                    *(
                        CandidateEvidence(
                            kind="geometry",
                            detail=f"route {route_id} waypoints={json.dumps(route_by_id[route_id].points)}",
                            region_id=region.region_id,
                            observed_value=route_id,
                        )
                        for route_id in sorted(connection.route_ids)
                    ),
                ],
                model_producer=False,
                confidence_value=0.0,
            )
        )

    for issue in packet.issues:
        if issue.code == RASTER_FLOW_DIRECTION_ISSUE and any(
            route_id in route_by_id for route_id in issue.observation_ids
        ):
            continue
        geometry = _pixel_bounds(issue.region) if issue.region is not None else None
        region = _region(
            packet,
            artifact,
            geometry=geometry,
            element_refs=[issue.observation_id, *issue.observation_ids],
        )
        candidates.append(
            _candidate(
                packet,
                artifact=artifact,
                region=region,
                target_document_id=target_document_id,
                candidate_type="unresolved",
                facts=ProposedSemantics(unresolved_reason="insufficient_evidence"),
                evidence=[
                    CandidateEvidence(
                        kind="rule",
                        detail=f"{issue.code}: {issue.message}",
                        region_id=region.region_id,
                        observed_value=issue.code,
                    )
                ],
                model_producer=False,
                confidence_value=0.0,
            )
        )

    candidates.sort(key=lambda item: item.candidate_id)
    return candidates


def import_raster_source(
    service: DocumentService,
    packet: RasterExtractionPackage,
    image_bytes: bytes,
    *,
    source_bytes: bytes | None = None,
    name: str = "Raster P&ID source",
) -> Document:
    packet = _canonical_packet(packet)
    try:
        validate_raster_packet(packet, image_bytes=image_bytes, source_bytes=source_bytes)
    except ValueError as exc:
        raise RasterImportError(str(exc), code="raster_packet_invalid") from exc
    _load_packet_class_map(packet, service.symbols)
    return service.create_document(
        CreateDocumentRequest(
            name=name,
            width=packet.width,
            height=packet.height,
            metadata={
                "raster_source_sha256": packet.source_sha256,
                "raster_image_sha256": packet.image_sha256,
                "raster_packet_sha256": _packet_sha256(packet),
                "raster_page": packet.page,
                "raster_width": packet.width,
                "raster_height": packet.height,
                "raster_origin": [0, 0],
                "raster_coordinate_frame": "pixels",
                "raster_extractor_version": packet.extractor_version,
                "raster_procedure_version": packet.procedure_version,
                "raster_checkpoint_sha256": packet.checkpoint_sha256,
                "raster_checkpoint_model": packet.checkpoint_model,
                "raster_ocr_engine": packet.ocr_engine,
                "raster_ocr_version": packet.ocr_version,
                "raster_registry_fingerprint": packet.registry_fingerprint,
                "raster_class_map_sha256": packet.class_map_sha256,
                "raster_rules": M6_RASTER_RULES,
                "imported_artifact": True,
            },
        )
    )


def _target(service: DocumentService, source: Document, packet: RasterExtractionPackage, target_id: str) -> Document:
    if not target_id or target_id == source.id:
        raise TargetDocumentError(
            "a distinct engineering target is required", code="target_document_invalid"
        )
    try:
        target = service.get_document(target_id)
    except DocumentNotFoundError as exc:
        raise TargetDocumentError(
            "the engineering target does not exist", code="target_document_invalid"
        ) from exc
    origin = target.metadata.get("raster_origin", [0, 0])
    origin_is_zero = (
        isinstance(origin, (list, tuple))
        and len(origin) == 2
        and all(not isinstance(value, bool) and value == 0 for value in origin)
    )
    if (
        target.canvas.width != packet.width
        or target.canvas.height != packet.height
        or not origin_is_zero
    ):
        raise TargetDocumentError(
            "target canvas origin must be (0,0) and dimensions must exactly match packet pixels",
            code="target_canvas_mismatch",
        )
    return target


def _verify_packet_against_source(
    source: Document,
    packet: RasterExtractionPackage,
    image_bytes: bytes,
) -> None:
    expected = {
        "raster_source_sha256": packet.source_sha256,
        "raster_image_sha256": packet.image_sha256,
        "raster_packet_sha256": _packet_sha256(packet),
        "raster_page": packet.page,
        "raster_width": packet.width,
        "raster_height": packet.height,
        "raster_registry_fingerprint": packet.registry_fingerprint,
        "raster_class_map_sha256": packet.class_map_sha256,
    }
    if any(source.metadata.get(key) != value for key, value in expected.items()):
        raise RasterImportError(
            "packet does not match the pinned raster source evidence",
            code="source_payload_mismatch",
        )
    if packet.image_sha256 != hashlib.sha256(image_bytes).hexdigest():
        raise RasterImportError(
            "raster bytes do not match the pinned source evidence",
            code="source_payload_mismatch",
        )
    validation_packet = packet
    if packet.source_sha256 != packet.image_sha256:
        validation_packet = packet.model_copy(update={"source_sha256": packet.image_sha256})
    try:
        validate_raster_packet(validation_packet, image_bytes=image_bytes)
    except ValueError as exc:
        raise RasterImportError(str(exc), code="source_payload_mismatch") from exc


def ingest_raster(
    service: DocumentService,
    source: Document,
    image_bytes: bytes,
    packet: RasterExtractionPackage,
    *,
    target_document_id: str,
) -> RasterIngestionSummary:
    packet = _canonical_packet(packet)
    target = _target(service, source, packet, target_document_id)
    _verify_packet_against_source(source, packet, image_bytes)
    class_map = _load_packet_class_map(packet, service.symbols)
    adapter = M6SourceAdapter(service.store, service.symbols)
    artifact = adapter.pin_source(source.id)
    if artifact.source_revision != source.revision:
        raise SourceVerificationError(
            "source snapshot revision does not match the supplied pin",
            code="source_revision_drift",
        )
    if artifact.content_hash != document_content_hash(source):
        raise SourceVerificationError(
            "source snapshot content does not match the supplied pin",
            code="source_content_drift",
        )
    candidates = derive_raster_candidates(
        packet,
        artifact=artifact,
        target_document_id=target_document_id,
        registry=service.symbols,
        class_map=class_map,
    )
    try:
        filed, already_present = service.store.file_semantic_candidates(
            [(candidate, filing_decision(candidate)) for candidate in candidates],
            source_document_id=source.id,
            expected_source_revision=artifact.source_revision,
            expected_source_content_hash=artifact.content_hash,
            expected_target_document_id=target.id,
            expected_target_revision=target.revision,
            expected_target_content_hash=document_content_hash(target),
            expected_target_canvas=(target.canvas.width, target.canvas.height),
            expected_target_origin=(0.0, 0.0),
        )
    except M6FilingError as exc:
        if exc.code == "candidate_identity_conflict":
            raise CandidateIdentityConflict(str(exc)) from exc
        if exc.code.startswith("source_"):
            raise SourceVerificationError(str(exc), code=exc.code) from exc
        if exc.code.startswith("target_"):
            raise TargetDocumentError(str(exc), code=exc.code) from exc
        raise
    counts = {
        "candidates": len(candidates),
        "symbol_class": sum(item.candidate_type == "symbol_class" for item in candidates),
        "connection_relationship": sum(
            item.candidate_type == "connection_relationship" for item in candidates
        ),
        "unresolved": sum(item.candidate_type == "unresolved" for item in candidates),
    }
    candidate_ids = [candidate.candidate_id for candidate in candidates]
    return RasterIngestionSummary(
        artifact=artifact,
        source_document_id=source.id,
        target_document_id=target_document_id,
        candidate_ids=candidate_ids,
        filed=filed,
        already_present=already_present,
        filed_count=len(filed),
        already_present_count=len(already_present),
        counts=counts,
        unresolved_ids=sorted(
            candidate.region.element_refs[0]
            if candidate.region.element_refs
            else candidate.candidate_id
            for candidate in candidates
            if candidate.candidate_type == "unresolved"
        ),
        extraction_digest=canonical_digest(
            {
                "digest": "m6-raster-extraction/v1",
                "rules": M6_RASTER_RULES,
                "packet_sha256": _packet_sha256(packet),
                "class_map_sha256": packet.class_map_sha256,
                "registry_fingerprint": service.symbols.fingerprint(),
                "artifact": {
                    "artifact_id": artifact.artifact_id,
                    "source_document_id": artifact.source_document_id,
                    "source_revision": artifact.source_revision,
                    "content_hash": artifact.content_hash,
                },
                "target_document_id": target_document_id,
                "candidates": [
                    strip_volatile_keys(candidate.model_dump(mode="json", by_alias=True))
                    for candidate in candidates
                ],
            }
        ),
    )


__all__ = [
    "M6_RASTER_ADAPTER_VERSION",
    "M6_RASTER_RULES",
    "RASTER_BINDING_MIN_REACH",
    "RASTER_BINDING_SIZE_MULTIPLE",
    "RASTER_FLOW_DIRECTION_ISSUE",
    "RasterImportError",
    "RasterIngestionSummary",
    "derive_raster_candidates",
    "import_raster_source",
    "ingest_raster",
]
