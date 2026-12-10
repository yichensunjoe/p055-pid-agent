from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError

from .m7_diagram_spec import DiagramConnection, DiagramEntity, DiagramSpec
from .models import Document, StrictModel
from .symbols import SymbolRegistry

DEFAULT_PRIOR_LIBRARY_PATH = (
    Path(__file__).parent / "data" / "engineering_priors" / "process_hookup_patterns.json"
)


class EngineeringPriorError(ValueError):
    def __init__(self, message: str, *, code: str = "engineering_prior_invalid") -> None:
        super().__init__(message)
        self.code = code


class PriorProvenance(StrictModel):
    basis: str
    scope: str
    review_reference: str


class PriorApplicability(StrictModel):
    kind: Literal["connection", "entity"]
    source_symbol_keys: tuple[str, ...] = ()
    target_symbol_keys: tuple[str, ...] = ()
    entity_symbol_keys: tuple[str, ...] = ()
    boundary_tags: dict[str, str] = Field(default_factory=dict)
    boundary_symbol_keys: dict[str, str] = Field(default_factory=dict)


class PriorInsertion(StrictModel):
    id: str
    symbol_key: str
    tag_prefix: str
    kind: Literal["equipment", "instrument"] = "equipment"
    instrument_type: str = ""
    measurement: str = ""
    host: str = ""


class PriorSegment(StrictModel):
    source: str
    source_port: str
    target: str
    target_port: str
    medium: str = ""
    nominal_diameter: str = ""
    inherit_medium: bool = True
    inherit_tag: bool = True


class PriorTopology(StrictModel):
    insertions: tuple[PriorInsertion, ...] = ()
    segments: tuple[PriorSegment, ...]


class PriorLayoutHint(StrictModel):
    band: str = ""
    symmetry: str = ""
    corridor: str = ""


class PriorSource(StrictModel):
    document_id: str
    revision: int = Field(ge=0)
    content_hash: str


class EngineeringPriorPattern(StrictModel):
    pattern_id: str
    order: int = Field(ge=1)
    domain: Literal["process"]
    provenance: PriorProvenance
    review_status: Literal["approved_template", "candidate_draft"]
    trigger_phrases: tuple[str, ...]
    applies_to: PriorApplicability
    sub_topology: PriorTopology
    port_bindings: dict[str, str]
    default_layout_hint: PriorLayoutHint
    occurrences: int = Field(default=1, ge=1)
    sources: tuple[PriorSource, ...] = ()
    tag_examples: dict[str, tuple[str, ...]] = Field(default_factory=dict)


class EngineeringPriorLibrary(StrictModel):
    schema_version: Literal["engineering-priors/1"]
    library_id: str
    version: str
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    patterns: tuple[EngineeringPriorPattern, ...]


def _canonical_fingerprint(payload: dict) -> str:
    unsigned = dict(payload)
    unsigned.pop("fingerprint", None)
    canonical = json.dumps(unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _require_port(registry: SymbolRegistry, symbol_key: str, port_id: str, context: str) -> str:
    try:
        definition = registry.get(symbol_key)
    except KeyError as exc:
        raise EngineeringPriorError(f"unknown symbol {symbol_key!r} in {context}") from exc
    port = next((port for port in definition.ports if port.id == port_id), None)
    if port is None:
        raise EngineeringPriorError(f"unknown port {symbol_key}.{port_id} in {context}")
    return port.direction


def _validate_library(library: EngineeringPriorLibrary, registry: SymbolRegistry) -> None:
    pattern_ids = [pattern.pattern_id for pattern in library.patterns]
    orders = [pattern.order for pattern in library.patterns]
    if len(set(pattern_ids)) != len(pattern_ids) or len(set(orders)) != len(orders):
        raise EngineeringPriorError("pattern ids and orders must be unique")
    for pattern in library.patterns:
        if pattern.review_status != "approved_template":
            raise EngineeringPriorError(
                f"pattern {pattern.pattern_id!r} is not an approved_template"
            )
        if not pattern.trigger_phrases or not pattern.port_bindings:
            raise EngineeringPriorError(f"pattern {pattern.pattern_id!r} has no trigger or binding")
        insertions = pattern.sub_topology.insertions
        insertion_ids = [row.id for row in insertions]
        if len(set(insertion_ids)) != len(insertion_ids):
            raise EngineeringPriorError(f"duplicate insertion id in {pattern.pattern_id}")
        for row in insertions:
            try:
                registry.get(row.symbol_key)
            except KeyError as exc:
                raise EngineeringPriorError(
                    f"unknown insertion symbol {row.symbol_key!r} in {pattern.pattern_id}"
                ) from exc
            if row.kind == "instrument" and not row.instrument_type:
                raise EngineeringPriorError(f"instrument {row.id} has no instrument_type")
        references: dict[str, tuple[str, ...]] = {row.id: (row.symbol_key,) for row in insertions}
        applicability = pattern.applies_to
        references.update(
            source=applicability.source_symbol_keys,
            target=applicability.target_symbol_keys,
            host=applicability.entity_symbol_keys,
        )
        references.update(
            {role: (symbol_key,) for role, symbol_key in applicability.boundary_symbol_keys.items()}
        )
        for row in insertions:
            if row.host and row.host not in references:
                raise EngineeringPriorError(
                    f"unknown attachment host {row.host!r} in {pattern.pattern_id}"
                )
            if row.host and row.kind != "instrument":
                raise EngineeringPriorError(f"attachment host on non-instrument {row.id!r}")
        for role in applicability.boundary_symbol_keys:
            if role not in applicability.boundary_tags:
                raise EngineeringPriorError(f"boundary {role!r} has symbol but no tag")
        for role, tag in applicability.boundary_tags.items():
            if role not in applicability.boundary_symbol_keys:
                raise EngineeringPriorError(f"boundary {role!r} has tag but no symbol")
            if not tag:
                raise EngineeringPriorError(f"boundary {role!r} has an empty tag")
        for segment in pattern.sub_topology.segments:
            for ref, port_id, allowed in (
                (segment.source, segment.source_port, {"out", "bidirectional"}),
                (segment.target, segment.target_port, {"in", "bidirectional"}),
            ):
                symbol_keys = references.get(ref)
                if not symbol_keys:
                    raise EngineeringPriorError(f"unknown reference {ref!r} in {pattern.pattern_id}")
                for symbol_key in symbol_keys:
                    direction = _require_port(registry, symbol_key, port_id, pattern.pattern_id)
                    if direction not in allowed:
                        raise EngineeringPriorError(
                            f"port direction {direction!r} is incompatible with {ref} in {pattern.pattern_id}"
                        )
            if segment.source == segment.target:
                raise EngineeringPriorError(f"self-loop {segment.source!r} in {pattern.pattern_id}")
        for role, binding in pattern.port_bindings.items():
            ref, separator, port_id = binding.rpartition(".")
            if not separator or ref not in references:
                raise EngineeringPriorError(f"invalid binding {role!r} in {pattern.pattern_id}")
            for symbol_key in references[ref]:
                _require_port(registry, symbol_key, port_id, f"binding {role}")


def load_engineering_prior_library(
    path: str | Path | None = None, *, registry: SymbolRegistry
) -> EngineeringPriorLibrary:
    source = Path(path) if path is not None else DEFAULT_PRIOR_LIBRARY_PATH
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
        library = EngineeringPriorLibrary.model_validate(payload)
    except (OSError, json.JSONDecodeError, ValidationError) as exc:
        raise EngineeringPriorError(f"cannot load engineering prior library: {exc}") from exc
    if library.fingerprint != _canonical_fingerprint(payload):
        raise EngineeringPriorError(
            "engineering prior fingerprint mismatch", code="engineering_prior_fingerprint"
        )
    _validate_library(library, registry)
    return library.model_copy(
        update={"patterns": tuple(sorted(library.patterns, key=lambda item: item.order))}
    )


@dataclass(frozen=True)
class UtilityPeerTarget:
    document_id: str
    connection_id: str
    revision: int


@dataclass(frozen=True)
class EngineeringPriorUse:
    pattern_id: str
    fingerprint: str
    source_connection_id: str
    expanded_engineering_ids: tuple[str, ...]
    boundary_peer_targets: tuple[tuple[str, UtilityPeerTarget], ...] = ()
    boundary_element_ids: tuple[tuple[str, str], ...] = ()


def _triggered(pattern: EngineeringPriorPattern, source: str) -> bool:
    if any(token in source for token in ("不要", "禁止", "无需", "不用", "不按")):
        return False
    return any(phrase in source for phrase in pattern.trigger_phrases)


def _connection_match(
    pattern: EngineeringPriorPattern,
    connection: DiagramConnection,
    entities: dict[str, DiagramEntity],
) -> bool:
    applies = pattern.applies_to
    if applies.kind != "connection":
        return False
    source = entities[connection.source_engineering_id]
    target = entities[connection.target_engineering_id]
    return (
        source.symbol_key in applies.source_symbol_keys
        and target.symbol_key in applies.target_symbol_keys
    )


def _entity_match(pattern: EngineeringPriorPattern, entity: DiagramEntity) -> bool:
    return (
        pattern.applies_to.kind == "entity"
        and entity.symbol_key in pattern.applies_to.entity_symbol_keys
    )


def _unique_tag(prefix: str, used: set[str]) -> str:
    candidate = prefix
    suffix = 2
    while candidate in used:
        candidate = f"{prefix}-{suffix:02d}"
        suffix += 1
    used.add(candidate)
    return candidate


def _expand_one(
    pattern: EngineeringPriorPattern,
    *,
    fingerprint: str,
    context: str,
    source_connection_id: str,
    references: dict[str, DiagramEntity],
    system_id: str,
    medium: str,
    nominal_diameter: str,
    tag: str,
    entities: list[DiagramEntity],
    registry: SymbolRegistry,
    boundary_peer_targets: dict[str, UtilityPeerTarget] | None = None,
    existing_connection_ids: set[str],
) -> tuple[list[DiagramEntity], list[DiagramConnection], EngineeringPriorUse]:
    existing_ids = {entity.engineering_id for entity in entities}
    generated_ids = {
        row.id: f"prior__{pattern.pattern_id}__{context}__{row.id}"
        for row in pattern.sub_topology.insertions
    }
    present = set(generated_ids.values()) & existing_ids
    if present:
        expected_connection_ids = {
            f"prior__{pattern.pattern_id}__{context}__{index:02d}"
            for index in range(1, len(pattern.sub_topology.segments) + 1)
        }
        missing_connections = expected_connection_ids - existing_connection_ids
        if len(present) == len(generated_ids) and not missing_connections:
            return [], [], EngineeringPriorUse("", "", "", ())
        raise EngineeringPriorError(
            "partial prior expansion already exists: "
            f"{sorted(present)}; missing connections: {sorted(missing_connections)}"
        )
    used_tags = {entity.tag for entity in entities}
    added: list[DiagramEntity] = []
    by_reference = dict(references)
    for row in pattern.sub_topology.insertions:
        definition = registry.get(row.symbol_key)
        entity = DiagramEntity(
            engineering_id=generated_ids[row.id],
            kind=row.kind,
            system_id=system_id,
            tag=_unique_tag(row.tag_prefix, used_tags),
            name=definition.name,
            equipment_class=definition.category,
            instrument_type=row.instrument_type,
            measurement=row.measurement,
            symbol_key=row.symbol_key,
            host_engineering_id=(
                by_reference[row.host].engineering_id if row.host else None
            ),
        )
        added.append(entity)
        by_reference[row.id] = entity
    connections: list[DiagramConnection] = []
    for index, segment in enumerate(pattern.sub_topology.segments, start=1):
        source = by_reference[segment.source]
        target = by_reference[segment.target]
        connections.append(
            DiagramConnection(
                engineering_id=f"prior__{pattern.pattern_id}__{context}__{index:02d}",
                source_engineering_id=source.engineering_id,
                target_engineering_id=target.engineering_id,
                source_port_id=segment.source_port,
                target_port_id=segment.target_port,
                medium=medium if segment.inherit_medium else segment.medium,
                nominal_diameter=nominal_diameter if segment.inherit_tag else "",
                tag=tag if segment.inherit_tag else "",
            )
        )
    use = EngineeringPriorUse(
        pattern_id=pattern.pattern_id,
        fingerprint=fingerprint,
        source_connection_id=source_connection_id,
        expanded_engineering_ids=tuple(entity.engineering_id for entity in added),
        boundary_peer_targets=tuple(sorted((boundary_peer_targets or {}).items())),
        boundary_element_ids=tuple(
            sorted(
                (role, references[role].engineering_id)
                for role in (boundary_peer_targets or {})
            )
        ),
    )
    return added, connections, use


def _validate_utility_peer(
    *,
    role: str,
    evidence: UtilityPeerTarget | None,
    peer_documents: dict[str, Document] | None,
    target_document_id: str,
) -> None:
    if (
        evidence is None
        or not evidence.document_id.strip()
        or not evidence.connection_id.strip()
        or not target_document_id.strip()
    ):
        raise EngineeringPriorError(
            f"engineering_prior_boundary_peer_missing:{role}",
            code="engineering_prior_boundary_invalid",
        )
    document = (peer_documents or {}).get(evidence.document_id)
    if (
        document is None
        or document.id != evidence.document_id
        or document.revision != evidence.revision
    ):
        raise EngineeringPriorError(
            f"engineering_prior_boundary_peer_stale:{role}",
            code="engineering_prior_boundary_invalid",
        )
    expected_symbol = (
        "off_page_connector_out" if role == "utility_in" else "off_page_connector_in"
    )
    if not any(
        element.type == "symbol"
        and element.symbol_key == expected_symbol
        and str(element.properties.get("connection_id", "")) == evidence.connection_id
        and str(element.properties.get("target_document_id", "")) == target_document_id
        for element in document.elements
    ):
        raise EngineeringPriorError(
            f"engineering_prior_boundary_reciprocal_missing:{role}",
            code="engineering_prior_boundary_invalid",
        )


def expand_engineering_priors(
    spec: DiagramSpec,
    *,
    source: str,
    registry: SymbolRegistry,
    library: EngineeringPriorLibrary | None = None,
    utility_peer_targets: dict[str, UtilityPeerTarget] | None = None,
    peer_documents: dict[str, Document] | None = None,
    target_document_id: str = "",
    connection_ids: set[str] | None = None,
    entity_ids: set[str] | None = None,
) -> tuple[DiagramSpec, list[EngineeringPriorUse]]:
    library = library or load_engineering_prior_library(registry=registry)
    if library.fingerprint != _canonical_fingerprint(
        library.model_dump(mode="json", exclude_defaults=True)
    ):
        raise EngineeringPriorError(
            "engineering prior fingerprint mismatch", code="engineering_prior_fingerprint"
        )
    _validate_library(library, registry)
    triggered = [pattern for pattern in library.patterns if _triggered(pattern, source)]
    if not triggered:
        return spec, []
    entities = list(spec.entities)
    connections = list(spec.connections)
    uses: list[EngineeringPriorUse] = []

    for connection in list(spec.connections):
        if connection_ids is not None and connection.engineering_id not in connection_ids:
            continue
        matches = [
            pattern
            for pattern in triggered
            if _connection_match(pattern, connection, {entity.engineering_id: entity for entity in entities})
        ]
        if len(matches) > 1:
            raise EngineeringPriorError(
                f"engineering_prior_match_ambiguous:{connection.engineering_id}",
                code="engineering_prior_match_ambiguous",
            )
        if not matches:
            continue
        pattern = matches[0]
        source_entity = next(
            entity for entity in entities if entity.engineering_id == connection.source_engineering_id
        )
        target_entity = next(
            entity for entity in entities if entity.engineering_id == connection.target_engineering_id
        )
        added, generated, use = _expand_one(
            pattern,
            fingerprint=library.fingerprint,
            context=connection.engineering_id,
            source_connection_id=connection.engineering_id,
            references={"source": source_entity, "target": target_entity},
            system_id=source_entity.system_id,
            medium=connection.medium,
            nominal_diameter=connection.nominal_diameter,
            tag=connection.tag,
            entities=entities,
            registry=registry,
            existing_connection_ids={connection.engineering_id for connection in connections},
        )
        if not use.pattern_id:
            continue
        entities.extend(added)
        index = connections.index(connection)
        connections[index : index + 1] = generated
        uses.append(use)

    for host in list(spec.entities):
        if entity_ids is not None and host.engineering_id not in entity_ids:
            continue
        matches = [pattern for pattern in triggered if _entity_match(pattern, host)]
        if len(matches) > 1:
            raise EngineeringPriorError(
                f"engineering_prior_match_ambiguous:{host.engineering_id}",
                code="engineering_prior_match_ambiguous",
            )
        if not matches:
            continue
        pattern = matches[0]
        references = {"host": host}
        for role, boundary_tag in pattern.applies_to.boundary_tags.items():
            _validate_utility_peer(
                role=role,
                evidence=(utility_peer_targets or {}).get(role),
                peer_documents=peer_documents,
                target_document_id=target_document_id,
            )
            candidates = [
                entity
                for entity in entities
                if entity.tag == boundary_tag
                and entity.symbol_key == pattern.applies_to.boundary_symbol_keys[role]
            ]
            if len(candidates) != 1:
                raise EngineeringPriorError(
                    f"engineering_prior_boundary_missing_or_ambiguous:{role}",
                    code="engineering_prior_boundary_invalid",
                )
            references[role] = candidates[0]
        added, generated, use = _expand_one(
            pattern,
            fingerprint=library.fingerprint,
            context=host.engineering_id,
            source_connection_id="",
            references=references,
            system_id=host.system_id,
            medium="",
            nominal_diameter="",
            tag="",
            entities=entities,
            registry=registry,
            existing_connection_ids={connection.engineering_id for connection in connections},
            boundary_peer_targets=utility_peer_targets,
        )
        if not use.pattern_id:
            continue
        entities.extend(added)
        connections.extend(generated)
        uses.append(use)

    if not uses:
        return spec, []
    expanded = spec.model_copy(update={"entities": entities, "connections": connections})
    problems = expanded.problems()
    if problems:
        raise EngineeringPriorError("; ".join(problems))
    return expanded, uses


__all__ = [
    "DEFAULT_PRIOR_LIBRARY_PATH",
    "EngineeringPriorError",
    "EngineeringPriorLibrary",
    "EngineeringPriorPattern",
    "EngineeringPriorUse",
    "expand_engineering_priors",
    "load_engineering_prior_library",
]
