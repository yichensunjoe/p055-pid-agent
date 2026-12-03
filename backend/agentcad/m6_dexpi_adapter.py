"""M6 governed ingestion of DEXPI/Proteus XML, implemented clean-room.

The adapter creates a pinned source document and files proposed candidates through the
existing atomic M6 review queue. It never applies a candidate and never writes the
engineering target; human confirmation and apply-v2 remain the only write path.
"""

from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from typing import Any

from .dexpi_mapping import symbol_key_for
from .m6_candidate_core import canonical_digest, filing_decision
from .m6_candidate_models import (
    CandidateEvidence,
    Confidence,
    ProducerRef,
    ProposedSemantics,
    ProvenanceRef,
    RegionGeometry,
    SemanticCandidate,
    SourceRegion,
)
from .m6_source_adapter import M6SourceAdapter
from .models import CreateDocumentRequest, Document
from .service import DocumentService

M6_DEXPI_ADAPTER_VERSION = "0.2.0"
M6_DEXPI_RULES = "m6-dexpi-rules/2"

_OBJECT_TAGS = {
    "Equipment",
    "PipingComponent",
    "ProcessInstrumentationFunction",
    "OffPageConnector",
}


class DexpiImportError(ValueError):
    def __init__(self, message: str, *, code: str):
        super().__init__(message)
        self.code = code


def parse_dexpi_xml(xml_bytes: bytes) -> ET.Element:
    if xml_bytes.startswith((b"\xff\xfe", b"\xfe\xff")) or b"\x00<\x00" in xml_bytes[:32] or xml_bytes.startswith(b"\x00<"):
        try:
            text = xml_bytes.decode("utf-16")
        except UnicodeDecodeError as exc:
            raise DexpiImportError(str(exc), code="dexpi_xml_invalid") from exc
    else:
        try:
            text = xml_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise DexpiImportError(str(exc), code="dexpi_xml_invalid") from exc
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.IGNORECASE):
        raise DexpiImportError("DTD and external entities are not allowed", code="xxe_not_allowed")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise DexpiImportError(str(exc), code="dexpi_xml_invalid") from exc
    if root.tag != "PlantModel":
        raise DexpiImportError("expected a Proteus PlantModel root", code="dexpi_schema_invalid")
    return root


def _generic_values(element: ET.Element) -> dict[str, str]:
    return {
        item.get("Name", ""): item.get("Value", "")
        for item in element.findall("./GenericAttributes/GenericAttribute")
    }


def _geometry(element: ET.Element) -> RegionGeometry:
    location = element.find("./Position/Location")
    x = float(location.get("X", "0")) if location is not None else 0.0
    y = float(location.get("Y", "0")) if location is not None else 0.0
    extent_min = element.find("./Extent/Min")
    extent_max = element.find("./Extent/Max")
    width = height = 1.0
    if extent_min is not None and extent_max is not None:
        width = max(1.0, abs(float(extent_max.get("X", "0")) - float(extent_min.get("X", "0"))))
        height = max(1.0, abs(float(extent_max.get("Y", "0")) - float(extent_min.get("Y", "0"))))
    return RegionGeometry(x=x, y=y, width=width, height=height)


def _symbol_key(element: ET.Element) -> str | None:
    values = _generic_values(element)
    declared = values.get("AgentcadSymbolKey", "").strip()
    if declared:
        return declared
    component_class = element.get("ComponentClass", "")
    if component_class == "ProcessInstrumentationFunction":
        return None
    return symbol_key_for(component_class, kind_hint=element.tag)


def _walk_placed_elements(root: ET.Element):
    def visit(parent: ET.Element, path: str):
        for index, child in enumerate(parent):
            if child.tag == "ShapeCatalogue":
                continue
            child_path = f"{path}/{child.tag}[{index}]"
            yield child, child_path
            yield from visit(child, child_path)

    yield from visit(root, "/PlantModel")


def _candidate(
    *,
    artifact,
    target_document_id: str,
    source_document_id: str,
    element: ET.Element,
    candidate_type: str,
    semantics: ProposedSemantics,
    unresolved: bool = False,
    xml_id_override: str = "",
    xml_path: str = "",
) -> SemanticCandidate:
    xml_id = xml_id_override or element.get("ID", "") or xml_path
    region_id = "m6reg_" + canonical_digest(
        {
            "artifact": artifact.artifact_id,
            "xml_id": xml_id,
            "xml_path": xml_path,
            "type": candidate_type,
        }
    )[:32]
    candidate_id = "m6cand_" + canonical_digest(
        {"region": region_id, "type": candidate_type, "semantics": semantics.model_dump(mode="json")}
    )[:48]
    region = SourceRegion(
        region_id=region_id,
        artifact_id=artifact.artifact_id,
        source_document_id=source_document_id,
        source_revision=artifact.source_revision,
        geometry_selector=_geometry(element),
        element_refs=[xml_id],
        page=1,
        coordinate_frame="dexpi",
    )
    return SemanticCandidate(
        candidate_id=candidate_id,
        artifact=artifact,
        region=region,
        target_document_id=target_document_id,
        candidate_type=candidate_type,
        proposed_semantics=semantics,
        confidence=Confidence(
            value=1.0, calibration_class="not_measured", source="deterministic_rule"
        ),
        evidence=[
            CandidateEvidence(
                kind="element_ref",
                detail=f"DEXPI {element.tag} {xml_id}",
                region_id=region_id,
                observed_value=element.get("ComponentClass", ""),
            )
        ],
        producer=ProducerRef(key="deterministic_rule_engine", version=M6_DEXPI_ADAPTER_VERSION),
        provenance=ProvenanceRef(procedure_version=M6_DEXPI_RULES),
        review_status="proposed",
    )


def import_dexpi_source(
    service: DocumentService, xml_bytes: bytes, *, name: str = "DEXPI source"
) -> Document:
    parse_dexpi_xml(xml_bytes)
    return service.create_document(
        CreateDocumentRequest(
            name=name,
            metadata={
                "dexpi_sha256": hashlib.sha256(xml_bytes).hexdigest(),
                "dexpi_schema": "Proteus-4.x",
                "imported_artifact": True,
            },
        )
    )


def ingest_dexpi_xml(
    service: DocumentService,
    source: Document,
    xml_bytes: bytes,
    *,
    target_document_id: str,
) -> dict[str, Any]:
    if not target_document_id or target_document_id == source.id:
        raise DexpiImportError("a distinct engineering target is required", code="target_document_invalid")
    expected_sha256 = source.metadata.get("dexpi_sha256", "")
    if expected_sha256 != hashlib.sha256(xml_bytes).hexdigest():
        raise DexpiImportError(
            "payload does not match the pinned source evidence",
            code="source_payload_mismatch",
        )
    root = parse_dexpi_xml(xml_bytes)
    adapter = M6SourceAdapter(service.store, service.symbols)
    artifact = adapter.pin_source(source.id)
    candidates: list[SemanticCandidate] = []
    unresolved: list[str] = []
    placed = list(_walk_placed_elements(root))
    paths = {id(element): path for element, path in placed}
    id_to_object: dict[str, ET.Element] = {}

    def index_objects(element: ET.Element, owner: ET.Element | None = None) -> None:
        if element.tag == "ShapeCatalogue":
            return
        current_owner = element if element.tag in _OBJECT_TAGS else owner
        element_id = element.get("ID", "")
        if element_id and current_owner is not None:
            id_to_object[element_id] = current_owner
        for child in element:
            index_objects(child, current_owner)

    for child in root:
        index_objects(child)

    for element, path in placed:
        if element.tag not in _OBJECT_TAGS:
            continue
        xml_id = element.get("ID", "") or path
        symbol_key = _symbol_key(element)
        if symbol_key is None:
            candidate_type = "unresolved"
            semantics = ProposedSemantics(unresolved_reason="out_of_catalog")
            unresolved.append(xml_id)
        else:
            candidate_type = "symbol_class"
            semantics = ProposedSemantics(
                symbol_class=symbol_key,
                equipment_tag=element.get("TagName", "").strip(),
            )
        candidates.append(
            _candidate(
                artifact=artifact,
                target_document_id=target_document_id,
                source_document_id=source.id,
                element=element,
                candidate_type=candidate_type,
                semantics=semantics,
                unresolved=symbol_key is None,
                xml_path=path,
            )
        )

    segments = [element for element, _path in placed if element.tag == "PipingNetworkSegment"]
    standard_connections = {
        id(segment): tuple(
            connection
            for connection in segment.iter("Connection")
            if connection.get("FromID") and connection.get("ToID")
        )
        for segment in segments
    }
    resolved_connection_ids: set[int] = set()
    seen_connections: set[tuple[str, str, str, str]] = set()
    for connection, path in placed:
        if connection.tag != "Connection":
            continue
        from_id = connection.get("FromID", "")
        to_id = connection.get("ToID", "")
        if not from_id or not to_id:
            continue
        source_object = id_to_object.get(from_id)
        target_object = id_to_object.get(to_id)
        if source_object is None or target_object is None:
            continue
        source_tag = source_object.get("TagName", "").strip()
        target_tag = target_object.get("TagName", "").strip()
        if not source_tag or not target_tag:
            continue
        key = (from_id, to_id, source_tag, target_tag)
        if key in seen_connections:
            resolved_connection_ids.add(id(connection))
            continue
        seen_connections.add(key)
        resolved_connection_ids.add(id(connection))
        candidates.append(
            _candidate(
                artifact=artifact,
                target_document_id=target_document_id,
                source_document_id=source.id,
                element=connection,
                candidate_type="connection_relationship",
                semantics=ProposedSemantics(
                    relationship_source=source_tag, relationship_target=target_tag
                ),
                xml_id_override=f"{from_id}->{to_id}",
                xml_path=path,
            )
        )

    for segment in segments:
        connections = standard_connections[id(segment)]
        if connections and all(id(connection) in resolved_connection_ids for connection in connections):
            continue
        path = paths[id(segment)]
        if connections:
            source_tag = target_tag = ""
        else:
            values = _generic_values(segment)
            source_tag = values.get("AgentcadSourceTag", "").strip()
            target_tag = values.get("AgentcadTargetTag", "").strip()
        if source_tag and target_tag:
            candidate_type = "connection_relationship"
            semantics = ProposedSemantics(
                relationship_source=source_tag, relationship_target=target_tag
            )
        else:
            candidate_type = "unresolved"
            semantics = ProposedSemantics(unresolved_reason="insufficient_evidence")
            unresolved.append(segment.get("ID", "") or path)
        candidates.append(
            _candidate(
                artifact=artifact,
                target_document_id=target_document_id,
                source_document_id=source.id,
                element=segment,
                candidate_type=candidate_type,
                semantics=semantics,
                unresolved=candidate_type == "unresolved",
                xml_path=path,
            )
        )
    filed, present = service.store.file_semantic_candidates(
        [(candidate, filing_decision(candidate)) for candidate in candidates],
        source_document_id=source.id,
        expected_source_revision=artifact.source_revision,
        expected_source_content_hash=artifact.content_hash,
    )
    return {
        "artifact": artifact.model_dump(mode="json"),
        "source_document_id": source.id,
        "target_document_id": target_document_id,
        "candidate_ids": [candidate.candidate_id for candidate in candidates],
        "filed": filed,
        "already_present": present,
        "counts": {
            "candidates": len(candidates),
            "symbol_class": sum(c.candidate_type == "symbol_class" for c in candidates),
            "connection_relationship": sum(c.candidate_type == "connection_relationship" for c in candidates),
            "unresolved": sum(c.candidate_type == "unresolved" for c in candidates),
        },
        "unresolved_ids": sorted(unresolved),
        "extraction_digest": canonical_digest(
            {
                "rules": M6_DEXPI_RULES,
                "source_sha256": hashlib.sha256(xml_bytes).hexdigest(),
                "candidates": [c.candidate_id for c in candidates],
            }
        ),
        "engineering_write_performed": False,
    }


__all__ = [
    "DexpiImportError",
    "M6_DEXPI_ADAPTER_VERSION",
    "M6_DEXPI_RULES",
    "import_dexpi_source",
    "ingest_dexpi_xml",
    "parse_dexpi_xml",
]
