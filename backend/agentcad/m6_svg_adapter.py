"""Deterministic vector-SVG observations into the governed M6 review queue."""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass
from typing import Any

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
from .m6_region import bbox_geometry, build_source_region, union_bbox
from .m6_source_adapter import M6SourceAdapter
from .models import CreateDocumentRequest, Document
from .service import DocumentNotFoundError, DocumentService
from .svg_vector import (
    SVG_VECTOR_VERSION,
    Bounds,
    SvgDocument,
    SvgGeometry,
    SvgImportError,
    SvgText,
    parse_svg_document,
)
from .symbols import SymbolRegistry

M6_SVG_ADAPTER_VERSION = "0.1.0"
M6_SVG_RULES = "m6-svg-rules/1"
SVG_CLUSTER_LINK_GAP = 0.25
SVG_TAG_BINDING_MIN_REACH = 40.0
SVG_TAG_BINDING_FONT_MULTIPLE = 6.0
SVG_ENDPOINT_REACH = 4.0
TAG_TEXT_PATTERN = re.compile(r"^\s*[A-Za-z]{1,5}[-\s]?\d{2,5}[A-Za-z]?\s*$")


@dataclass(frozen=True)
class _Cluster:
    ref: str
    geometry_refs: tuple[str, ...]
    bbox: Bounds
    hints: tuple[str, ...]
    explicit: bool = False


@dataclass(frozen=True)
class _Binding:
    status: str
    clusters: tuple[_Cluster, ...] = ()
    distance: float | None = None


@dataclass(frozen=True)
class _Derivation:
    candidates: list[SemanticCandidate]
    cluster_count: int
    tag_text_count: int
    bound_text_count: int


def _find_root(parent: dict[str, str], item: str) -> str:
    while parent[item] != item:
        parent[item] = parent[parent[item]]
        item = parent[item]
    return item


def _boxes_touch(left: Bounds, right: Bounds) -> bool:
    return (
        left[0] - SVG_CLUSTER_LINK_GAP <= right[2]
        and right[0] - SVG_CLUSTER_LINK_GAP <= left[2]
        and left[1] - SVG_CLUSTER_LINK_GAP <= right[3]
        and right[1] - SVG_CLUSTER_LINK_GAP <= left[3]
    )


def _contains(outer: Bounds, inner: Bounds) -> bool:
    return outer[0] <= inner[0] and outer[1] <= inner[1] and outer[2] >= inner[2] and outer[3] >= inner[3]


def _area(box: Bounds) -> float:
    return (box[2] - box[0]) * (box[3] - box[1])


def _grid_cells(box: Bounds) -> list[tuple[int, int]]:
    x0 = math.floor(box[0] / 128.0)
    y0 = math.floor(box[1] / 128.0)
    x1 = math.floor(box[2] / 128.0)
    y1 = math.floor(box[3] / 128.0)
    if (x1 - x0 + 1) * (y1 - y0 + 1) > 4096:
        return []
    return [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]


def _box_grid(boxes: dict[str, Bounds]) -> dict[tuple[int, int] | str, list[str]]:
    grid: dict[tuple[int, int] | str, list[str]] = {}
    for ref, box in boxes.items():
        cells = _grid_cells(box)
        if not cells:
            grid.setdefault("global", []).append(ref)
        for cell in cells:
            grid.setdefault(cell, []).append(ref)
    return grid


def _grid_candidates(grid: dict[tuple[int, int] | str, list[str]], box: Bounds) -> set[str]:
    candidates = set(grid.get("global", []))
    for cell in _grid_cells(box):
        candidates.update(grid.get(cell, []))
    return candidates


def _generic_clusters(geometries: list[SvgGeometry], hints: tuple[str, ...]) -> list[_Cluster]:
    members = sorted(geometries, key=lambda item: item.ref)
    if not members:
        return []
    boxes = {item.ref: item.bounds for item in members}
    parent = {item.ref: item.ref for item in members}
    active: list[str] = []
    for item in sorted(members, key=lambda row: (boxes[row.ref][0], row.ref)):
        x0 = boxes[item.ref][0]
        active = [other for other in active if boxes[other][2] + SVG_CLUSTER_LINK_GAP >= x0]
        for other in active:
            if _boxes_touch(boxes[other], boxes[item.ref]):
                parent[_find_root(parent, other)] = _find_root(parent, item.ref)
        active.append(item.ref)
    groups: dict[str, list[str]] = {}
    for item in members:
        groups.setdefault(_find_root(parent, item.ref), []).append(item.ref)
    group_boxes = {
        root: union_bbox([boxes[ref] for ref in refs]) or (0.0, 0.0, 0.0, 0.0)
        for root, refs in groups.items()
    }
    grid = _box_grid(group_boxes)
    group_parent = {root: root for root in groups}
    order = sorted(groups, key=lambda root: (_area(group_boxes[root]), root))
    for inner in order:
        candidates = sorted(_grid_candidates(grid, group_boxes[inner]), key=lambda root: (_area(group_boxes[root]), root))
        for outer in candidates:
            outer_root = _find_root(group_parent, outer)
            inner_root = _find_root(group_parent, inner)
            if outer_root == inner_root:
                continue
            if _contains(group_boxes[outer_root], group_boxes[inner_root]):
                group_parent[inner_root] = outer_root
                group_boxes[outer_root] = union_bbox([group_boxes[outer_root], group_boxes[inner_root]]) or group_boxes[outer_root]
                break
    merged: dict[str, list[str]] = {}
    for root, refs in groups.items():
        merged.setdefault(_find_root(group_parent, root), []).extend(refs)
    clusters = []
    for refs in merged.values():
        ordered = tuple(sorted(refs))
        all_hints = tuple(sorted({*hints, *(item.symbol_hint for item in members if item.ref in ordered)}))
        clusters.append(
            _Cluster(
                ref=f"cluster:{ordered[0]}",
                geometry_refs=ordered,
                bbox=union_bbox([boxes[ref] for ref in ordered]) or (0.0, 0.0, 0.0, 0.0),
                hints=tuple(hint for hint in all_hints if hint),
            )
        )
    return sorted(clusters, key=lambda item: item.ref)


def _catalogue_matches(hint: str, registry: SymbolRegistry) -> set[str]:
    needle = hint.strip().casefold()
    if not needle:
        return set()
    matches = set()
    for definition in registry.list():
        names = [definition.key, definition.name, *(str(item) for item in definition.metadata.get("aliases", []))]
        if any(needle == name.strip().casefold() for name in names):
            matches.add(definition.key)
    return matches


def _is_sheet_background(item: SvgGeometry, document: SvgDocument) -> bool:
    return (
        item.kind == "rect"
        and not item.group_ref
        and not item.symbol_hint
        and item.bounds == document.view_box
    )


def _clusters(document: SvgDocument, registry: SymbolRegistry) -> list[_Cluster]:
    geometry = {item.ref: item for item in document.geometry if not _is_sheet_background(item, document)}
    groups = {item.ref: item for item in document.groups}
    claimed: set[str] = set()
    clusters: list[_Cluster] = []
    for group in sorted(document.groups, key=lambda item: item.ref):
        refs = tuple(sorted(ref for ref in group.geometry_refs if ref in geometry))
        if group.is_layer or not refs:
            continue
        matches = _catalogue_matches(group.symbol_hint, registry)
        if not group.semantic and not matches:
            continue
        hints = tuple(sorted({group.symbol_hint, *(geometry[ref].symbol_hint for ref in refs)}))
        clusters.append(
            _Cluster(
                ref=group.ref,
                geometry_refs=refs,
                bbox=union_bbox([geometry[ref].bounds for ref in refs]) or (0.0, 0.0, 0.0, 0.0),
                hints=tuple(hint for hint in hints if hint),
                explicit=True,
            )
        )
        claimed.update(refs)
    generic_by_group: dict[str, list[SvgGeometry]] = {}
    for item in document.geometry:
        if _is_sheet_background(item, document) or item.ref in claimed or item.decorative or item.traceable:
            continue
        generic_by_group.setdefault(item.group_ref, []).append(item)
    for group_ref, members in sorted(generic_by_group.items()):
        group = groups.get(group_ref)
        hints = (group.symbol_hint,) if group is not None else ()
        clusters.extend(_generic_clusters(members, hints))
    return sorted(clusters, key=lambda item: item.ref)


def _point_rect_distance(point: tuple[float, float], box: Bounds) -> float:
    dx = max(box[0] - point[0], 0.0, point[0] - box[2])
    dy = max(box[1] - point[1], 0.0, point[1] - box[3])
    return math.hypot(dx, dy)


def _bind(text: SvgText, clusters: list[_Cluster]) -> _Binding:
    reach = max(SVG_TAG_BINDING_MIN_REACH, text.font_size * SVG_TAG_BINDING_FONT_MULTIPLE)
    best: list[_Cluster] = []
    best_distance: float | None = None
    for cluster in clusters:
        distance = round(_point_rect_distance(text.anchor, cluster.bbox), 6)
        if distance > reach:
            continue
        if best_distance is None or distance < best_distance:
            best_distance = distance
            best = [cluster]
        elif distance == best_distance:
            best.append(cluster)
    if best_distance is None:
        return _Binding("unbound")
    if len(best) != 1:
        return _Binding("ambiguous", tuple(best), best_distance)
    return _Binding("unique", tuple(best), best_distance)


def _region(
    artifact: SourceArtifactRef,
    *,
    geometry_refs: list[str],
    boxes: list[Bounds],
    texts: list[SvgText],
) -> SourceRegion:
    box = union_bbox(boxes)
    region = build_source_region(
        artifact=artifact,
        geometry_selector=bbox_geometry(box) if box is not None else None,
        element_refs=sorted(geometry_refs),
        text_spans=[TextSpan(text=text.text, bounds=bbox_geometry(text.bounds)) for text in texts],
    )
    return region.model_copy(update={"page": 1, "coordinate_frame": "svg"})


def _candidate(
    *,
    artifact: SourceArtifactRef,
    region: SourceRegion,
    target_document_id: str,
    candidate_type: FactKind,
    facts: ProposedSemantics,
    evidence: list[CandidateEvidence],
) -> SemanticCandidate:
    producer = ProducerRef(key="deterministic_rule_engine", version=M6_SVG_ADAPTER_VERSION)
    candidate_id = "cand_m6_" + canonical_digest(
        {
            "rules": M6_SVG_RULES,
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
            value=0.0 if candidate_type == "unresolved" else 1.0,
            calibration_class="not_measured",
            source="deterministic_rule",
        ),
        evidence=evidence,
        producer=producer,
        provenance=ProvenanceRef(provider="agentcad", procedure_version=M6_SVG_RULES),
    )


def _classify(cluster: _Cluster, registry: SymbolRegistry) -> tuple[str, str]:
    matches = set().union(*(_catalogue_matches(hint, registry) for hint in cluster.hints))
    if len(matches) > 1:
        return "", "ambiguous"
    if len(matches) == 1:
        return next(iter(matches)), ""
    if cluster.hints:
        return "", "out_of_catalog"
    return "", "insufficient_evidence"


def _endpoint(point: tuple[float, float], clusters: list[_Cluster]) -> _Binding:
    best: list[_Cluster] = []
    best_distance: float | None = None
    for cluster in clusters:
        distance = round(_point_rect_distance(point, cluster.bbox), 6)
        if distance > SVG_ENDPOINT_REACH:
            continue
        if best_distance is None or distance < best_distance:
            best_distance = distance
            best = [cluster]
        elif distance == best_distance:
            best.append(cluster)
    if best_distance is None:
        return _Binding("unbound")
    if len(best) != 1:
        return _Binding("ambiguous", tuple(best), best_distance)
    return _Binding("unique", tuple(best), best_distance)


def _connection_candidates(
    document: SvgDocument,
    clusters: list[_Cluster],
    cluster_tags: dict[str, list[str]],
    cluster_symbols: dict[str, str],
    artifact: SourceArtifactRef,
    target_document_id: str,
    facts_allowed: bool,
) -> list[SemanticCandidate]:
    by_ref = {cluster.ref: cluster for cluster in clusters}
    semantic_groups = {cluster.ref for cluster in clusters if cluster.explicit}
    candidates: list[SemanticCandidate] = []
    for item in document.geometry:
        if not item.traceable or item.group_ref in semantic_groups:
            continue
        start = _endpoint(item.points[0], clusters)
        end = _endpoint(item.points[-1], clusters)
        start_cluster = start.clusters[0] if start.status == "unique" else None
        end_cluster = end.clusters[0] if end.status == "unique" else None
        declared_start = by_ref.get(item.source_element_id)
        declared_end = by_ref.get(item.target_element_id)
        reason = "" if facts_allowed else "insufficient_evidence"
        if start.status == "ambiguous" or end.status == "ambiguous":
            reason = "ambiguous"
        if item.source_element_id or item.target_element_id:
            if not item.source_element_id or not item.target_element_id:
                reason = reason or "insufficient_evidence"
            elif declared_start is None or declared_end is None:
                reason = "ambiguous"
            elif start_cluster != declared_start or end_cluster != declared_end:
                reason = "ambiguous"
            else:
                start_cluster, end_cluster = declared_start, declared_end
        elif start_cluster is None or end_cluster is None:
            reason = reason or "insufficient_evidence"
        if item.flow_direction not in {"forward", "reverse"}:
            reason = reason or "insufficient_evidence"
        if start_cluster is None or end_cluster is None or start_cluster == end_cluster:
            reason = reason or "insufficient_evidence"
        involved = [cluster for cluster in (start_cluster, end_cluster) if cluster is not None]
        if any(len(cluster_tags.get(cluster.ref, [])) != 1 for cluster in involved):
            reason = reason or "insufficient_evidence"
        if any(not cluster_symbols.get(cluster.ref) for cluster in involved):
            reason = reason or "insufficient_evidence"
        refs = [item.ref, *(ref for cluster in involved for ref in cluster.geometry_refs)]
        boxes = [item.bounds, *(cluster.bbox for cluster in involved)]
        region = _region(artifact, geometry_refs=refs, boxes=boxes, texts=[])
        evidence = [
            CandidateEvidence(
                kind="geometry",
                detail=(
                    f"connector {item.ref}: start={start.status}, end={end.status}, "
                    f"declared={item.source_element_id!r}->{item.target_element_id!r}, "
                    f"flow={item.flow_direction!r}"
                ),
                region_id=region.region_id,
                observed_value=item.flow_direction,
            ),
            CandidateEvidence(
                kind="rule",
                detail=f"{M6_SVG_RULES}: explicit flow plus independently resolved endpoints within {SVG_ENDPOINT_REACH}",
                region_id=region.region_id,
            ),
        ]
        if not reason and start_cluster is not None and end_cluster is not None:
            source_cluster, target_cluster = start_cluster, end_cluster
            if item.flow_direction == "reverse":
                source_cluster, target_cluster = target_cluster, source_cluster
            facts = ProposedSemantics(
                relationship_source=cluster_tags[source_cluster.ref][0],
                relationship_target=cluster_tags[target_cluster.ref][0],
            )
            candidates.append(
                _candidate(
                    artifact=artifact,
                    region=region,
                    target_document_id=target_document_id,
                    candidate_type="connection_relationship",
                    facts=facts,
                    evidence=evidence,
                )
            )
        else:
            candidates.append(
                _candidate(
                    artifact=artifact,
                    region=region,
                    target_document_id=target_document_id,
                    candidate_type="unresolved",
                    facts=ProposedSemantics(unresolved_reason=reason or "insufficient_evidence"),
                    evidence=evidence,
                )
            )
    return candidates


def _nested_conflicts(clusters: list[_Cluster], registry: SymbolRegistry) -> set[str]:
    explicit = [cluster for cluster in clusters if cluster.explicit]
    classes = {
        cluster.ref: set().union(*(_catalogue_matches(hint, registry) for hint in cluster.hints))
        for cluster in explicit
    }
    conflicts: set[str] = set()
    for index, left in enumerate(explicit):
        left_refs = set(left.geometry_refs)
        for right in explicit[index + 1 :]:
            if left_refs.intersection(right.geometry_refs) and classes[left.ref] != classes[right.ref]:
                conflicts.update({left.ref, right.ref})
    return conflicts


def _derive(
    document: SvgDocument,
    *,
    artifact: SourceArtifactRef,
    target_document_id: str,
    registry: SymbolRegistry,
) -> _Derivation:
    clusters = _clusters(document, registry)
    nested_conflicts = _nested_conflicts(clusters, registry)
    css_unsafe = any(issue.code == "svg_stylesheet_unsupported" for issue in document.issues)
    tag_texts = [text for text in document.texts if not text.parent_element_id and TAG_TEXT_PATTERN.fullmatch(text.text)]
    bindings = {text.ref: _bind(text, clusters) for text in tag_texts}
    candidates: list[SemanticCandidate] = []
    bound_text_count = 0
    cluster_tags: dict[str, list[str]] = {}
    cluster_symbols: dict[str, str] = {}
    for cluster in clusters:
        texts = [
            text
            for text in tag_texts
            if bindings[text.ref].status == "unique" and bindings[text.ref].clusters[0].ref == cluster.ref
        ]
        if texts:
            bound_text_count += len(texts)
        distinct_tags = sorted({text.text for text in texts})
        symbol_key, unresolved_reason = _classify(cluster, registry)
        if cluster.ref in nested_conflicts:
            symbol_key = ""
            unresolved_reason = "ambiguous"
        if css_unsafe:
            symbol_key = ""
            unresolved_reason = unresolved_reason or "insufficient_evidence"
        cluster_tags[cluster.ref] = distinct_tags
        cluster_symbols[cluster.ref] = symbol_key
        refs = [*cluster.geometry_refs, *(text.ref for text in texts)]
        boxes = [cluster.bbox, *(text.bounds for text in texts)]
        region = _region(artifact, geometry_refs=refs, boxes=boxes, texts=texts)
        evidence = [
            CandidateEvidence(
                kind="geometry",
                detail=f"SVG cluster {cluster.ref} contains {len(cluster.geometry_refs)} geometry observations",
                region_id=region.region_id,
            ),
            *(CandidateEvidence(kind="observed_text", detail=f"nearby text reads {text.text!r}", region_id=region.region_id, observed_value=text.text) for text in texts),
            CandidateEvidence(kind="rule", detail=f"{M6_SVG_RULES}: exact catalogue names and unique quantized nearest text binding", region_id=region.region_id),
        ]
        if len(distinct_tags) > 1:
            unresolved_reason = "ambiguous"
        if symbol_key and unresolved_reason != "ambiguous":
            facts = ProposedSemantics(
                symbol_class=symbol_key,
                equipment_tag=distinct_tags[0] if len(distinct_tags) == 1 else "",
            )
            evidence.append(
                CandidateEvidence(kind="catalogue", detail=f"exact catalogue match {symbol_key}", region_id=region.region_id, observed_value=symbol_key)
            )
            candidates.append(
                _candidate(
                    artifact=artifact,
                    region=region,
                    target_document_id=target_document_id,
                    candidate_type="symbol_class",
                    facts=facts,
                    evidence=evidence,
                )
            )
        else:
            candidates.append(
                _candidate(
                    artifact=artifact,
                    region=region,
                    target_document_id=target_document_id,
                    candidate_type="unresolved",
                    facts=ProposedSemantics(unresolved_reason=unresolved_reason or "insufficient_evidence"),
                    evidence=evidence,
                )
            )
    candidates.extend(
        _connection_candidates(
            document,
            clusters,
            cluster_tags,
            cluster_symbols,
            artifact,
            target_document_id,
            not css_unsafe,
        )
    )
    for text in tag_texts:
        binding = bindings[text.ref]
        if binding.status == "unique":
            continue
        tied = list(binding.clusters)
        refs = [text.ref, *(ref for cluster in tied for ref in cluster.geometry_refs)]
        boxes = [text.bounds, *(cluster.bbox for cluster in tied)]
        region = _region(artifact, geometry_refs=refs, boxes=boxes, texts=[text])
        reason = "ambiguous" if binding.status == "ambiguous" else "insufficient_evidence"
        candidates.append(
            _candidate(
                artifact=artifact,
                region=region,
                target_document_id=target_document_id,
                candidate_type="unresolved",
                facts=ProposedSemantics(unresolved_reason=reason),
                evidence=[
                    CandidateEvidence(kind="observed_text", detail=f"tag-like text {text.text!r} has {binding.status} spatial binding", region_id=region.region_id, observed_value=text.text),
                    CandidateEvidence(kind="rule", detail=f"{M6_SVG_RULES}: equidistant or out-of-reach text is never assigned", region_id=region.region_id),
                ],
            )
        )
    for issue in document.issues:
        if not issue.ref:
            continue
        region = _region(artifact, geometry_refs=[issue.ref], boxes=[], texts=[])
        candidates.append(
            _candidate(
                artifact=artifact,
                region=region,
                target_document_id=target_document_id,
                candidate_type="unresolved",
                facts=ProposedSemantics(unresolved_reason="insufficient_evidence"),
                evidence=[CandidateEvidence(kind="rule", detail=f"{issue.code}: {issue.message}", region_id=region.region_id)],
            )
        )
    candidates.sort(key=lambda item: item.candidate_id)
    return _Derivation(candidates, len(clusters), len(tag_texts), bound_text_count)


def derive_svg_candidates(
    document: SvgDocument,
    *,
    artifact: SourceArtifactRef,
    target_document_id: str,
    registry: SymbolRegistry,
) -> list[SemanticCandidate]:
    return _derive(
        document,
        artifact=artifact,
        target_document_id=target_document_id,
        registry=registry,
    ).candidates


def import_svg_source(service: DocumentService, svg_bytes: bytes, *, name: str = "SVG source") -> Document:
    parsed = parse_svg_document(svg_bytes)
    return service.create_document(
        CreateDocumentRequest(
            name=name,
            width=parsed.view_box[2],
            height=parsed.view_box[3],
            metadata={
                "svg_sha256": hashlib.sha256(svg_bytes).hexdigest(),
                "svg_parser_version": SVG_VECTOR_VERSION,
                "svg_rules": M6_SVG_RULES,
                "svg_view_box": list(parsed.view_box),
                "svg_issue_count": len(parsed.issues),
                "imported_artifact": True,
            },
        )
    )


def ingest_svg(
    service: DocumentService,
    source: Document,
    svg_bytes: bytes,
    *,
    target_document_id: str,
) -> dict[str, Any]:
    if not target_document_id or target_document_id == source.id:
        raise SvgImportError("a distinct engineering target is required", code="target_document_invalid")
    try:
        service.get_document(target_document_id)
    except DocumentNotFoundError as exc:
        raise SvgImportError("the engineering target does not exist", code="target_document_invalid") from exc
    source_sha256 = hashlib.sha256(svg_bytes).hexdigest()
    if source.metadata.get("svg_sha256", "") != source_sha256:
        raise SvgImportError("payload does not match the pinned source evidence", code="source_payload_mismatch")
    adapter = M6SourceAdapter(service.store, service.symbols)
    artifact = adapter.pin_source(source.id)
    if artifact.source_revision != source.revision or artifact.content_hash != document_content_hash(source):
        raise SvgImportError("source snapshot does not match the supplied pin", code="source_snapshot_mismatch")
    parsed = parse_svg_document(svg_bytes)
    derivation = _derive(
        parsed,
        artifact=artifact,
        target_document_id=target_document_id,
        registry=service.symbols,
    )
    filed, present = service.store.file_semantic_candidates(
        [(candidate, filing_decision(candidate)) for candidate in derivation.candidates],
        source_document_id=source.id,
        expected_source_revision=artifact.source_revision,
        expected_source_content_hash=artifact.content_hash,
    )
    counts = {
        "candidates": len(derivation.candidates),
        "symbol_class": sum(item.candidate_type == "symbol_class" for item in derivation.candidates),
        "equipment_tag": sum(item.candidate_type == "equipment_tag" for item in derivation.candidates),
        "annotation_role": sum(item.candidate_type == "annotation_role" for item in derivation.candidates),
        "connection_relationship": sum(item.candidate_type == "connection_relationship" for item in derivation.candidates),
        "unresolved": sum(item.candidate_type == "unresolved" for item in derivation.candidates),
    }
    return {
        "artifact": artifact.model_dump(mode="json"),
        "source_document_id": source.id,
        "target_document_id": target_document_id,
        "candidate_ids": [item.candidate_id for item in derivation.candidates],
        "filed": filed,
        "already_present": present,
        "counts": counts,
        "cluster_count": derivation.cluster_count,
        "tag_text_count": derivation.tag_text_count,
        "bound_text_count": derivation.bound_text_count,
        "unresolved_ids": sorted(
            item.region.element_refs[0]
            for item in derivation.candidates
            if item.candidate_type == "unresolved" and item.region.element_refs
        ),
        "parser_issues": [issue.__dict__ for issue in parsed.issues],
        "extraction_digest": canonical_digest(
            {
                "rules": M6_SVG_RULES,
                "source_sha256": source_sha256,
                "catalogue": service.symbols.fingerprint(),
                "target_document_id": target_document_id,
                "candidates": [strip_volatile_keys(item.model_dump(mode="json", by_alias=True)) for item in derivation.candidates],
            }
        ),
        "engineering_write_performed": False,
    }


__all__ = [
    "M6_SVG_ADAPTER_VERSION",
    "M6_SVG_RULES",
    "SVG_CLUSTER_LINK_GAP",
    "SVG_ENDPOINT_REACH",
    "SVG_TAG_BINDING_FONT_MULTIPLE",
    "SVG_TAG_BINDING_MIN_REACH",
    "TAG_TEXT_PATTERN",
    "SvgImportError",
    "derive_svg_candidates",
    "import_svg_source",
    "ingest_svg",
]
