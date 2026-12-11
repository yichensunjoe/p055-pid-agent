"""Deterministic, governed source truth for the Phase 4C multimodal corpus."""

from __future__ import annotations

import base64
import hashlib
import math
import random
from dataclasses import dataclass, replace
from io import BytesIO
from typing import Any, NamedTuple

from .agent_semantic_models import InstrumentTapOperation, SemanticTransaction
from .annotation_layout import _symbol_label_text, relocate_replaced_symbol_annotations, text_bounds
from .dexpi_export import export_dexpi_xml
from .drafting_geometry import symbol_port_point
from .dxf_export import render_dxf
from .engineering_ir import EngineeringGraph, build_engineering_graph
from .engineering_priors import UtilityPeerTarget, expand_engineering_priors
from .exporting import ExportBounds, element_bounds
from .m7_diagram_spec import (
    DiagramConnection,
    DiagramEntity,
    DiagramRequiredLoop,
    DiagramSpec,
    DiagramSystem,
)
from .models import (
    AddElementOperation,
    CreateDocumentRequest,
    Document,
    Point,
    SymbolElement,
    SymbolPort,
    TextElement,
    TransactionRequest,
    UpdateElementOperation,
)
from .pidqa_verifier import (
    PIDQA_SCHEMA,
    PIDQA_VERSION,
    _digest,
    engineering_semantic_digest,
    generate_pidqa_quiz,
)
from .semantic_compiler_engine import SemanticTransactionCompiler
from .service import DocumentService
from .svg import render_svg
from .symbols import SymbolDefinition, SymbolRegistry

CORPUS_SEED = 20261210
FAMILY_SPLITS = (
    ("simple_process", "train"),
    ("parallel_pumps", "train"),
    ("control_valve_bypass", "train"),
    ("recycle_branch", "train"),
    ("coverage_train", "train"),
    ("instrumented_vessel", "val"),
    ("heat_exchanger_utility", "val"),
    ("coverage_val", "val"),
    ("multi_sheet_opc", "test"),
    ("coverage_test", "test"),
)
MIN_SCENARIO_ENTITIES = 12
MAX_SCENARIO_ENTITIES = 40
SAFE_CHAIN_KEYS = frozenset({"buffer_tank", "centrifugal_pump", "gate_valve", "check_valve", "basket_strainer"})


class CorpusScenario(NamedTuple):
    sample_id: str
    split: str
    family: str
    spec: DiagramSpec
    document_id: str
    prior_uses: tuple[Any, ...] = ()
    peer_documents: dict[str, Document] = {}
    boundary_peer_targets: dict[str, UtilityPeerTarget] = {}


class CorpusDocument(NamedTuple):
    document: Document
    graph: EngineeringGraph
    spec: DiagramSpec
    split: str
    family: str
    prior_uses: tuple[Any, ...]


@dataclass(frozen=True)
class _TapRequest:
    entity: DiagramEntity
    measurement: str


def _entity(
    engineering_id: str,
    symbol_key: str,
    tag: str,
    name: str,
    *,
    kind: str = "equipment",
    host: str | None = None,
    instrument_type: str = "",
    measurement: str = "",
) -> DiagramEntity:
    return DiagramEntity(
        engineering_id=engineering_id,
        kind=kind,
        system_id="S_main",
        tag=tag,
        name=name,
        symbol_key=symbol_key,
        host_engineering_id=host,
        instrument_type=instrument_type,
        measurement=measurement,
    )


def _connection(
    engineering_id: str,
    source: str,
    target: str,
    *,
    source_port: str = "",
    target_port: str = "",
    medium: str = "process",
    tag: str = "",
    nominal_diameter: str = "DN50",
) -> DiagramConnection:
    return DiagramConnection(
        engineering_id=engineering_id,
        source_engineering_id=source,
        target_engineering_id=target,
        source_port_id=source_port,
        target_port_id=target_port,
        medium=medium,
        nominal_diameter=nominal_diameter,
        tag=tag,
    )


def _base_two_tanks(sample_number: int) -> DiagramSpec:
    return DiagramSpec(
        label=f"tank process {sample_number}",
        systems=[DiagramSystem(system_id="S_main", name="主工艺")],
        entities=[
            _entity("el_source", "buffer_tank", f"V-{sample_number}-A", "缓冲罐A"),
            _entity("el_target", "buffer_tank", f"V-{sample_number}-B", "缓冲罐B"),
        ],
        connections=[_connection("cn_1", "el_source", "el_target", source_port="out", target_port="in", tag=f"PL-{sample_number:04d}")],
    )


def _parallel_spec(sample_number: int) -> DiagramSpec:
    entities = [
        _entity("el_source", "parallelogram_io", f"IN-{sample_number}", "工艺入口"),
        _entity("el_target", "parallelogram_io", f"OUT-{sample_number}", "工艺出口"),
    ]
    connections: list[DiagramConnection] = []
    for branch in ("A", "B"):
        entities.extend(
            [
                _entity(f"el_pump_{branch}", "centrifugal_pump", f"P-{sample_number}-{branch}", f"离心泵{branch}"),
                _entity(f"el_check_{branch}", "check_valve", f"CV-{sample_number}-{branch}", f"止回阀{branch}"),
            ]
        )
        connections.extend(
            [
                _connection(
                    f"cn_suction_{branch}",
                    "el_source",
                    f"el_pump_{branch}",
                    source_port="out",
                    target_port="suction",
                ),
                _connection(
                    f"cn_discharge_{branch}",
                    f"el_pump_{branch}",
                    f"el_check_{branch}",
                    source_port="discharge",
                    target_port="in",
                ),
                _connection(
                    f"cn_check_{branch}",
                    f"el_check_{branch}",
                    "el_target",
                    source_port="out",
                    target_port="in",
                ),
            ]
        )
    return DiagramSpec(
        label=f"parallel pumps {sample_number}",
        systems=[DiagramSystem(system_id="S_main", name="主工艺")],
        entities=entities,
        connections=connections,
    )


def _gallery_spec(sample_number: int, registry: SymbolRegistry, seed: int) -> DiagramSpec:
    definitions = [
        definition
        for definition in registry.list()
        if not definition.key.startswith("off_page_connector_")
        and definition.key != "safety_relief_valve"
    ]
    definition = definitions[(sample_number * 17 + seed) % len(definitions)]
    engineering_id = f"el_{definition.key}_{sample_number}_coverage"
    kind = "instrument" if definition.category == "仪表" else "equipment"
    measurement = _measurement(definition.key) if kind == "instrument" else ""
    auxiliary = _entity(
        engineering_id,
        definition.key,
        f"GEN-{sample_number:04d}-COV",
        definition.name,
        kind=kind,
        instrument_type=measurement,
        measurement=measurement,
    )
    base = _base_two_tanks(sample_number)
    entities = [*base.entities, auxiliary]
    connections = list(base.connections)
    active_ports = [port for port in definition.ports if port.direction != "none" and port.medium != "instrument"]
    if active_ports:
        medium = next(
            (port.medium for port in active_ports if port.medium == "process"),
            sorted({port.medium for port in active_ports})[0],
        )
        boundary_id = "el_coverage_boundary"
        incoming = [
            port
            for port in active_ports
            if port.direction in {"in", "bidirectional"} and port.medium == medium
        ]
        if incoming:
            target_port = next(
                (port.id for port in incoming if port.id == "in"),
                sorted(incoming, key=lambda port: (port.x, port.id))[0].id,
            )
            entities.append(
                _entity(boundary_id, "parallelogram_io", f"COV-IN-{sample_number}", "覆盖介质入口")
            )
            connections.append(
                _connection(
                    "cn_coverage",
                    boundary_id,
                    engineering_id,
                    source_port="out",
                    target_port=target_port,
                    medium=medium,
                    nominal_diameter="",
                )
            )
        else:
            outgoing = [
                port
                for port in active_ports
                if port.direction in {"out", "bidirectional"} and port.medium == medium
            ]
            if not outgoing:
                raise ValueError(f"coverage symbol {definition.key} has no usable {medium} port")
            source_port = next(
                (port.id for port in outgoing if port.id == "out"),
                sorted(outgoing, key=lambda port: (-port.x, port.id))[0].id,
            )
            entities.append(
                _entity(boundary_id, "parallelogram_io", f"COV-OUT-{sample_number}", "覆盖介质出口")
            )
            connections.append(
                _connection(
                    "cn_coverage",
                    engineering_id,
                    boundary_id,
                    source_port=source_port,
                    target_port="in",
                    medium=medium,
                    nominal_diameter="",
                )
            )
    return base.model_copy(
        update={
            "label": f"coverage gallery {sample_number}",
            "entities": entities,
            "connections": connections,
        }
    )


def _measurement(symbol_key: str) -> str:
    if symbol_key == "level_gauge":
        return "level"
    if symbol_key == "flow_indicator":
        return "flow"
    if symbol_key == "analyzer_indicator":
        return "analysis"
    if symbol_key.startswith("temperature"):
        return "temperature"
    return "pressure"


def _instrument_host(symbol_key: str) -> str | None:
    if symbol_key in {"pressure_indicator", "flow_indicator", "temperature_indicator"}:
        return None
    return "el_host"


def _source_flow_port(definition: SymbolDefinition) -> str:
    outgoing = [port.id for port in definition.ports if port.direction in {"out", "bidirectional"} and port.medium == "process"]
    if not outgoing:
        raise ValueError(f"symbol {definition.key} has no outgoing process port")
    return next((item for item in outgoing if item == "out"), sorted(outgoing)[0])


def _target_flow_port(definition: SymbolDefinition) -> str:
    incoming = [port.id for port in definition.ports if port.direction in {"in", "bidirectional"} and port.medium == "process"]
    if not incoming:
        raise ValueError(f"symbol {definition.key} has no incoming process port")
    return next((item for item in incoming if item == "in"), sorted(incoming)[0])


def _flow_ports(definition: SymbolDefinition) -> tuple[str, str]:
    return _source_flow_port(definition), _target_flow_port(definition)


def _utility_peers(sample_number: int, document_id: str, registry: SymbolRegistry, *, prefix: str = "CW"):
    documents: dict[str, Document] = {}
    targets: dict[str, UtilityPeerTarget] = {}
    for role, symbol_key in (("utility_in", "off_page_connector_out"), ("utility_out", "off_page_connector_in")):
        connection_id = f"{prefix}-{role}-{sample_number:04d}"
        document_id_peer = f"{document_id}_{role}"
        definition = registry.get(symbol_key)
        peer = Document(
            id=document_id_peer,
            name=f"{'Process sheet' if prefix == 'P' else 'Cooling water'} {role} {sample_number}",
            revision=1,
            elements=[
                SymbolElement(
                    id=f"opc_{role}",
                    symbol_key=symbol_key,
                    position=Point(x=100, y=100),
                    width=definition.width,
                    height=definition.height,
                    label=f"{prefix}-{sample_number:04d}",
                    properties={"target_document_id": document_id, "connection_id": connection_id},
                )
            ],
        )
        documents[document_id_peer] = peer
        targets[role] = UtilityPeerTarget(document_id_peer, connection_id, 1)
    return documents, targets


def scenario_for_index(index: int, *, registry: SymbolRegistry, seed: int = CORPUS_SEED) -> CorpusScenario:
    if index < 1:
        raise ValueError("corpus indices are 1-based")
    family, split = FAMILY_SPLITS[(index - 1) % len(FAMILY_SPLITS)]
    sample_number = (index - 1) // len(FAMILY_SPLITS) + 1
    sample_id = f"mm_{index:04d}"
    document_id = f"doc_mm_{index:04d}"
    peers: dict[str, Document] = {}
    utility_targets: dict[str, UtilityPeerTarget] = {}
    if family == "simple_process":
        spec = _base_two_tanks(sample_number)
        source = "按离心泵标准接管连接"
    elif family == "parallel_pumps":
        spec = _parallel_spec(sample_number)
        source = ""
    elif family == "control_valve_bypass":
        spec = _base_two_tanks(sample_number)
        source = "按控制阀标准旁路连接"
    elif family == "recycle_branch":
        spec = _base_two_tanks(sample_number)
        source = "按离心泵标准接管连接"
    elif family in {"instrumented_vessel", "relief_path"}:
        spec = _base_two_tanks(sample_number).model_copy(
            update={
                "entities": [
                    _entity("el_source", "horizontal_vessel", f"V-{sample_number}-A", "卧式容器"),
                    _entity("el_target", "buffer_tank", f"V-{sample_number}-B", "缓冲罐B"),
                ]
            }
        )
        source = "容器标准安全附件"
    elif family == "heat_exchanger_utility":
        spec = DiagramSpec(
            label=f"heat exchanger {sample_number}",
            systems=[DiagramSystem(system_id="S_main", name="主工艺")],
            entities=[
                _entity("el_source", "buffer_tank", f"V-{sample_number}-A", "缓冲罐A"),
                _entity("el_exchanger", "heat_exchanger_horizontal_shell", f"E-{sample_number}", "管壳式换热器"),
                _entity("el_target", "buffer_tank", f"V-{sample_number}-B", "缓冲罐B"),
                _entity("el_cw_in", "off_page_connector_in", "CW-IN", "冷却水入口"),
                _entity("el_cw_out", "off_page_connector_out", "CW-OUT", "冷却水出口"),
            ],
            connections=[
                _connection("cn_process_in", "el_source", "el_exchanger", source_port="out", target_port="tube_in"),
                _connection("cn_process_out", "el_exchanger", "el_target", source_port="tube_out", target_port="in"),
            ],
        )
        source = "换热器标准公用工程"
        peers, utility_targets = _utility_peers(index, document_id, registry)
    elif family == "multi_sheet_opc":
        spec = DiagramSpec(
            label=f"multi-sheet parallel pumps {sample_number}",
            systems=[DiagramSystem(system_id="S_main", name="主工艺")],
            entities=[
                _entity("el_source", "off_page_connector_in", f"IN-{sample_number}", "跨页工艺入口"),
                _entity("el_target", "off_page_connector_out", f"OUT-{sample_number}", "跨页工艺出口"),
            ],
            connections=[
                _connection(
                    "cn_parallel_pumps",
                    "el_source",
                    "el_target",
                    source_port="process",
                    target_port="process",
                )
            ],
        )
        source = "双泵并联标准接管"
        peers, utility_targets = _utility_peers(index, document_id, registry, prefix="P")
    elif family.startswith("coverage_"):
        coverage_positions = {"coverage_train": 0, "coverage_val": 1, "coverage_test": 2}
        coverage_ordinal = ((index - 1) // len(FAMILY_SPLITS)) * len(coverage_positions) + coverage_positions[family] + 1
        spec = _gallery_spec(coverage_ordinal, registry, seed)
        source = "按离心泵标准接管连接"
    else:  # pragma: no cover - the family table is closed by tests
        raise ValueError(f"unsupported family {family}")

    if family == "recycle_branch":
        spec = spec.model_copy(
            update={
                "connections": [
                    *spec.connections,
                    _connection("cn_recycle", "el_target", "el_source", source_port="out", target_port="in", medium="recycle"),
                ],
                "required_loops": [
                    DiagramRequiredLoop(loop_id=f"recycle_{sample_number}", engineering_ids=["el_source", "el_target"])
                ],
            }
        )
    prior_uses: tuple[Any, ...] = ()
    if source:
        kwargs: dict[str, Any] = {}
        if peers:
            kwargs = {
                "utility_peer_targets": utility_targets,
                "peer_documents": peers,
                "target_document_id": document_id,
            }
        spec, uses = expand_engineering_priors(
            spec,
            source=source,
            registry=registry,
            **kwargs,
        )
        prior_uses = tuple(uses)
    tap_counts: dict[str, int] = {}
    entities = []
    for entity in spec.entities:
        request = _tap_request(entity)
        if request is None:
            entities.append(entity)
            continue
        code = {"pressure": "PI", "temperature": "TI", "flow": "FI"}[request.measurement]
        tap_counts[code] = tap_counts.get(code, 0) + 1
        entities.append(entity.model_copy(update={"tag": f"{code}-{tap_counts[code]}"}))
    spec = spec.model_copy(update={"entities": entities})
    if len(spec.entities) > MAX_SCENARIO_ENTITIES:
        raise ValueError(f"scenario {sample_id} exceeds the entity limit")
    return CorpusScenario(sample_id, split, family, spec, document_id, prior_uses, peers, utility_targets)


def _persist_peer(service: DocumentService, peer: Document) -> None:
    request = CreateDocumentRequest(name=peer.name, width=peer.canvas.width, height=peer.canvas.height)
    service.create_document_with_operations(
        request,
        operations=[AddElementOperation(element=element) for element in peer.elements],
        label="Corpus utility peer",
        source="system",
        document_id=peer.id,
    )


def _tap_request(entity: DiagramEntity) -> _TapRequest | None:
    if entity.kind != "instrument" or entity.symbol_key == "level_gauge":
        return None
    if entity.symbol_key in {
        "temperature_transmitter",
        "temperature_element",
        "analyzer_indicator",
        "dwg_gas_field_instrument_disc",
        "dwg_gas_pressure_transmitter",
    }:
        return None
    return _TapRequest(entity, entity.measurement or _measurement(entity.symbol_key))


def _point_along_polyline(points: list[Point], fraction: float) -> Point:
    segments = []
    total = 0.0
    for start, end in zip(points, points[1:], strict=False):
        length = ((end.x - start.x) ** 2 + (end.y - start.y) ** 2) ** 0.5
        if length > 0:
            segments.append((start, end, length))
            total += length
    if not segments:
        raise ValueError("cannot place an instrument tap on a zero-length route")
    remaining = total * fraction
    for start, end, length in segments:
        if remaining <= length:
            ratio = remaining / length
            return Point(x=start.x + (end.x - start.x) * ratio, y=start.y + (end.y - start.y) * ratio)
        remaining -= length
    return points[-1]


def _tap_instrument_bounds(
    entity: DiagramEntity,
    point: Point,
    direction: str,
    registry: SymbolRegistry,
) -> ExportBounds:
    definition = registry.get(entity.symbol_key)
    instrument = SymbolElement(
        id=entity.engineering_id,
        symbol_key=entity.symbol_key,
        position=Point(x=0, y=0),
        width=definition.width,
        height=definition.height,
        rotation=0 if direction == "up" else 180,
    )
    process_port = next(port for port in definition.ports if port.id == "process")
    port_at_origin = symbol_port_point(instrument, process_port, definition)
    process_y = point.y + (-150 if direction == "up" else 150)
    instrument.position = Point(
        x=point.x - port_at_origin.x,
        y=process_y - port_at_origin.y,
    )
    return element_bounds(instrument, registry)


def _apply_taps(document: Document, spec: DiagramSpec, service: DocumentService) -> Document:
    requests = [
        request
        for entity in spec.entities
        if entity.engineering_id.startswith("prior__") and (request := _tap_request(entity)) is not None
    ]
    if not requests:
        return document
    connectors = sorted(
        (
            element
            for element in document.elements
            if element.type == "connector" and element.medium in {"", "process", "waste_gas"}
        ),
        key=lambda element: element.id,
    )
    if not connectors:
        raise ValueError(f"no process connector is available for instrument taps in {document.id}")
    relations = {
        connection.target_engineering_id: connection
        for connection in spec.connections
        if connection.medium == "instrument"
    }
    occupied = [
        (element.id, element_bounds(element, service.symbols))
        for element in document.elements
        if element.type == "symbol"
    ]
    operations = []
    for index, request in enumerate(requests, 1):
        entity = request.entity
        mains = [connectors[0]]
        relation = relations.get(entity.engineering_id)
        if relation is not None:
            host_ids = {relation.source_engineering_id, f"el_symbol_{relation.source_engineering_id}"}
            related = [
                connector
                for connector in connectors
                if connector.source is not None
                and connector.source.element_id in host_ids
                and connector.source.port_id == relation.source_port_id
            ]
            if related:
                mains = related
        candidates = []
        for main in mains:
            segments = [
                (start, end)
                for start, end in zip(main.points, main.points[1:], strict=False)
                if start.y == end.y and start.x != end.x
            ]
            if not segments:
                segments = list(zip(main.points, main.points[1:], strict=False))
            for start, end in segments:
                for fraction in (index / (len(requests) + 1), 0.5, 0.25, 0.75):
                    point = _point_along_polyline([start, end], fraction)
                    for direction in ("up", "down"):
                        box = _tap_instrument_bounds(entity, point, direction, service.symbols)
                        if (
                            box.x < 0
                            or box.y < 0
                            or box.x + box.width > document.canvas.width
                            or box.y + box.height > document.canvas.height
                        ):
                            continue
                        collision = any(
                            not (
                                box.x + box.width <= other.x
                                or other.x + other.width <= box.x
                                or box.y + box.height <= other.y
                                or other.y + other.height <= box.y
                            )
                            for _, other in occupied
                        )
                        if not collision:
                            candidates.append((main, point, direction, box))
        if not candidates:
            raise ValueError(f"no collision-free instrument tap placement for {entity.engineering_id}")
        main, point, direction, box = candidates[0]
        occupied.append((entity.engineering_id, box))
        suffix = entity.engineering_id
        operations.append(
            InstrumentTapOperation(
                main_connector_id=main.id,
                junction_point=point,
                direction=direction,
                measurement=request.measurement,
                instrument_label=entity.tag,
                instrument_symbol_key=entity.symbol_key,
                junction_id=f"j_{suffix}",
                downstream_connector_id=f"{main.id}_after_{suffix}",
                root_valve_id=f"root_{suffix}",
                instrument_id=suffix,
                junction_to_valve_connector_id=f"branch_{suffix}_a",
                valve_to_instrument_connector_id=f"branch_{suffix}_b",
            )
        )
    compiled = SemanticTransactionCompiler(service).compile(
        document.id,
        SemanticTransaction(
            expected_revision=document.revision,
            label=f"Corpus instrument taps {document.id}",
            operations=operations,
        ),
    )
    if not compiled.assessment.valid or compiled.transaction is None:
        reasons = "; ".join(issue.message for issue in compiled.assessment.issues)
        raise ValueError(f"instrument taps failed in {document.id}: {reasons}")
    document = service.apply_transaction(document.id, compiled.transaction, source="system").document
    working = Document.model_validate(document.model_dump(mode="python"))
    annotation_operations = []
    for request in requests:
        annotation_operations.extend(
            relocate_replaced_symbol_annotations(service, working, request.entity.engineering_id)
        )
    if not annotation_operations:
        return document
    return service.apply_transaction(
        document.id,
        TransactionRequest(
            expected_revision=document.revision,
            operations=annotation_operations,
            label=f"Corpus instrument annotations {document.id}",
            source="system",
        ),
        source="system",
    ).document


def materialize_scenario(scenario: CorpusScenario, service: DocumentService) -> CorpusDocument:
    from .api_semantic_agent import _finalize_spec_layout
    from .m7_layout_materialization import materialize_canonical_layout_with_priors

    for peer in scenario.peer_documents.values():
        _persist_peer(service, peer)
    tap_entities = {
        entity.engineering_id
        for entity in scenario.spec.entities
        if entity.engineering_id.startswith("prior__") and _tap_request(entity) is not None
    }
    filtered = scenario.spec.model_copy(
        update={
            "entities": [entity for entity in scenario.spec.entities if entity.engineering_id not in tap_entities],
            "connections": [
                connection
                for connection in scenario.spec.connections
                if connection.source_engineering_id not in tap_entities
                and connection.target_engineering_id not in tap_entities
            ],
        }
    )
    layout = materialize_canonical_layout_with_priors(
        _finalize_spec_layout(filtered),
        document_id=scenario.document_id,
        prior_uses=scenario.prior_uses,
    )
    result = service.create_document_with_operations(
        CreateDocumentRequest(
            name=f"Corpus {scenario.sample_id}",
            width=layout.canvas_width,
            height=layout.canvas_height,
            metadata={"corpus_sample_id": scenario.sample_id, "corpus_family": scenario.family},
        ),
        operations=list(layout.operations),
        label=f"Corpus {scenario.sample_id}",
        source="system",
        document_id=scenario.document_id,
    )
    document = result.document
    if scenario.family == "multi_sheet_opc":
        operations = []
        for engineering_id, role in (("el_source", "utility_in"), ("el_target", "utility_out")):
            element_id = f"el_symbol_{engineering_id}"
            element = next(item for item in document.elements if item.id == element_id)
            target = scenario.boundary_peer_targets[role]
            operations.append(
                UpdateElementOperation(
                    element_id=element_id,
                    patch={
                        "properties": {
                            **element.properties,
                            "target_document_id": target.document_id,
                            "connection_id": target.connection_id,
                            "target_revision": target.revision,
                        }
                    },
                )
            )
        document = service.apply_transaction(
            document.id,
            TransactionRequest(
                expected_revision=document.revision,
                operations=operations,
                label=f"Corpus process boundaries {document.id}",
                source="system",
            ),
            source="system",
        ).document
    document = _apply_taps(document, scenario.spec, service)
    graph = build_engineering_graph(document, service.symbols)
    return CorpusDocument(document, graph, scenario.spec, scenario.split, scenario.family, scenario.prior_uses)


def semantic_digest(document: Document, registry: SymbolRegistry) -> str:
    return engineering_semantic_digest(document, registry)


def normalized_content_digest(document: Document, registry: SymbolRegistry) -> str:
    elements = [
        element.model_copy(
            update={
                "properties": {
                    key: value
                    for key, value in element.properties.items()
                    if key not in {"target_document_id", "target_revision", "peer_revision"}
                }
            }
        )
        if element.type == "symbol"
        else element
        for element in document.elements
    ]
    normalized = document.model_copy(
        update={"id": "doc_normalized", "name": "", "elements": elements},
        deep=True,
    )
    return engineering_semantic_digest(normalized, registry)


def semantic_document_projection(document: Document, spec: DiagramSpec) -> dict[str, Any]:
    final_document = document.model_dump(mode="json", exclude={"created_at", "updated_at"})
    return {
        "schema": "pid-agent.multimodal-semantic/2",
        "intent_spec": spec.model_dump(mode="json"),
        "document": final_document,
        "symbol_keys": sorted(
            {element.symbol_key for element in document.elements if element.type == "symbol"}
        ),
    }


@dataclass(frozen=True)
class VectorQaBundle:
    svg: bytes
    dxf: bytes
    dexpi: bytes
    qa: dict[str, Any]
    qa_digest: str


@dataclass(frozen=True)
class AnnotationBundle:
    yolo_classes: dict[int, str]
    yolo: list[dict[str, Any]]
    coco: dict[str, Any]
    ports: list[dict[str, Any]]
    routes: list[dict[str, Any]]
    ocr: list[dict[str, Any]]
    edges: list[dict[str, Any]]
    view_box: tuple[float, float, float, float]
    transform: tuple[float, float, float, float, float, float]
    width: int
    height: int
    source_png_sha256: str = ""
    document_digest: str = ""


@dataclass(frozen=True)
class RasterVariant:
    name: str
    png_bytes: bytes
    annotations: AnnotationBundle
    width: int
    height: int
    angle_degrees: float = 0.0


def _balanced_questions(questions: list[Any], limit: int) -> list[Any]:
    groups: dict[str, list[Any]] = {}
    for question in questions:
        groups.setdefault(question.category, []).append(question)
    selected = []
    while len(selected) < min(limit, len(questions)):
        for category in ("simple_counting", "spatial_counting", "spatial_connections", "value_tag_reading"):
            if groups.get(category):
                selected.append(groups[category].pop(0))
                if len(selected) == min(limit, len(questions)):
                    break
    return selected


def render_vector_and_qa(
    document: Document,
    graph: EngineeringGraph,
    registry: SymbolRegistry,
) -> VectorQaBundle:
    quiz = generate_pidqa_quiz(document, graph)
    questions = _balanced_questions(quiz.questions, 50)
    if not 30 <= len(questions) <= 50:
        raise ValueError(f"corpus document {document.id} has {len(questions)} QA questions")
    digest = _digest(
        {
            "schema": PIDQA_SCHEMA,
            "version": PIDQA_VERSION,
            "document_id": document.id,
            "revision": document.revision,
            "questions": [question.model_dump(mode="json") for question in questions],
        }
    )
    qa = quiz.model_copy(update={"questions": questions, "quiz_digest": digest}).model_dump(
        mode="json",
        by_alias=True,
    )
    bounds = ExportBounds(0, 0, document.canvas.width, document.canvas.height)
    return VectorQaBundle(
        svg=render_svg(document, registry, bounds).encode("utf-8"),
        dxf=render_dxf(document, registry, bounds).payload.encode("utf-8"),
        dexpi=export_dexpi_xml(document, registry),
        qa=qa,
        qa_digest=digest,
    )


def _apply_matrix(matrix: tuple[float, ...], point: tuple[float, float]) -> tuple[float, float]:
    a, b, c, d, e, f = matrix
    x, y = point
    return a * x + c * y + e, b * x + d * y + f


def _matrix_multiply(left: tuple[float, ...], right: tuple[float, ...]) -> tuple[float, ...]:
    a1, b1, c1, d1, e1, f1 = left
    a2, b2, c2, d2, e2, f2 = right
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def _scale_matrix(view_box: ExportBounds, width: int, height: int) -> tuple[float, ...]:
    if view_box.width <= 0 or view_box.height <= 0 or width <= 0 or height <= 0:
        raise ValueError("view box and image dimensions must be positive")
    sx = width / view_box.width
    sy = height / view_box.height
    return sx, 0.0, 0.0, sy, -view_box.x * sx, -view_box.y * sy


def _transform_bbox(bounds: ExportBounds, matrix: tuple[float, ...]) -> list[float]:
    corners = [
        _apply_matrix(matrix, point)
        for point in (
            (bounds.x, bounds.y),
            (bounds.x2, bounds.y),
            (bounds.x2, bounds.y2),
            (bounds.x, bounds.y2),
        )
    ]
    x0 = min(point[0] for point in corners)
    y0 = min(point[1] for point in corners)
    x1 = max(point[0] for point in corners)
    y1 = max(point[1] for point in corners)
    return [x0, y0, x1 - x0, y1 - y0]


def _transform_box_tuple(box: list[float], matrix: tuple[float, ...]) -> list[float]:
    x, y, width, height = box
    return _transform_bbox(ExportBounds(x, y, width, height), matrix)


def _route_mask(points: list[list[float]], width: int, height: int) -> str:
    Image, ImageDraw, _, _ = _pillow()
    mask = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    if len(points) >= 2:
        ImageDraw.Draw(mask).line(
            [(round(point[0]), round(point[1])) for point in points],
            fill=(255, 255, 255, 255),
            width=2,
        )
    output = BytesIO()
    mask.save(output, format="PNG")
    return base64.b64encode(output.getvalue()).decode("ascii")


def _pillow():
    try:
        from PIL import Image, ImageDraw, ImageFilter, ImageOps
    except ImportError as exc:  # pragma: no cover - dependency is declared in dev
        raise RuntimeError("Phase 4C requires the declared Pillow development dependency") from exc
    return Image, ImageDraw, ImageFilter, ImageOps


def _text_records(document: Document, registry: SymbolRegistry):
    for element in document.elements:
        if element.type == "text":
            yield element, "text"
            continue
        if element.type != "symbol":
            continue
        if virtual := _symbol_label_text(element, registry):
            yield virtual, "symbol_label"
        definition = registry.get(element.symbol_key)
        sx = element.width / definition.width
        sy = element.height / definition.height
        embedded = element.metadata.get("embedded_off_page_label")
        for shape in definition.shapes:
            if shape.get("type") != "text":
                continue
            content = str(embedded or shape.get("text", ""))
            if not content:
                continue
            font_size = (
                max(7.0, min(13.0, 96.0 / max(1, len(embedded))))
                if embedded
                else float(shape.get("font_size", 12)) * min(sx, sy)
            )
            port = SymbolPort(
                id="_text",
                name="embedded text",
                x=float(shape.get("x", definition.width / 2)),
                y=float(shape.get("y", definition.height / 2)),
            )
            position = symbol_port_point(element, port, definition)
            yield (
                TextElement(
                    id=f"{element.id}::embedded-{shape.get('x')}-{shape.get('y')}",
                    position=position,
                    text=content,
                    font_size=font_size,
                    anchor=shape.get("anchor", "middle"),
                ),
                "embedded",
            )


def render_annotation_bundle(
    document: Document,
    registry: SymbolRegistry,
    *,
    view_box: ExportBounds,
    image_width: int,
    image_height: int,
    transform: tuple[float, float, float, float, float, float] | None = None,
    raster_file_name: str = "raster/clean150.png",
) -> AnnotationBundle:
    matrix = transform or _scale_matrix(view_box, image_width, image_height)
    class_rows = sorted((index, definition.key) for index, definition in enumerate(registry.list()))
    yolo_classes = {class_id: key for class_id, key in class_rows}
    class_ids = {key: class_id for class_id, key in class_rows}
    coco_class_ids = {key: class_id + 1 for class_id, key in class_rows}
    coco_annotations = []
    yolo = []
    for element in document.elements:
        if element.type != "symbol":
            continue
        bbox = _transform_bbox(element_bounds(element, registry), matrix)
        x, y, width, height = bbox
        yolo.append(
            {
                "class_id": class_ids[element.symbol_key],
                "element_id": element.id,
                "x_center": (x + width / 2) / image_width,
                "y_center": (y + height / 2) / image_height,
                "width": width / image_width,
                "height": height / image_height,
            }
        )
        coco_annotations.append(
            {
                "id": len(coco_annotations) + 1,
                "image_id": 1,
                "category_id": coco_class_ids[element.symbol_key],
                "element_id": element.id,
                "bbox": bbox,
                "area": width * height,
                "iscrowd": 0,
            }
        )
    ports = []
    for element in document.elements:
        if element.type != "symbol":
            continue
        definition = registry.get(element.symbol_key)
        for port in definition.ports:
            absolute = symbol_port_point(element, port, definition)
            x, y = _apply_matrix(matrix, (absolute.x, absolute.y))
            ports.append(
                {
                    "element_id": element.id,
                    "port_id": port.id,
                    "direction": port.direction,
                    "medium": port.medium,
                    "x": x,
                    "y": y,
                }
            )
    routes = []
    for element in document.elements:
        if element.type != "connector":
            continue
        points = [list(_apply_matrix(matrix, (point.x, point.y))) for point in element.points]
        routes.append(
            {
                "connector_id": element.id,
                "points": points,
                "mask_base64": _route_mask(points, image_width, image_height),
            }
        )
    ocr = []
    for text, kind in _text_records(document, registry):
        bbox = _transform_box_tuple(
            [
                text_bounds(text).x1,
                text_bounds(text).y1,
                text_bounds(text).x2 - text_bounds(text).x1,
                text_bounds(text).y2 - text_bounds(text).y1,
            ],
            matrix,
        )
        ocr.append(
            {
                "element_id": text.id,
                "parent_element_id": text.metadata.get("parent_element_id", ""),
                "kind": kind,
                "text": text.text,
                "bbox": bbox,
            }
        )
    graph = build_engineering_graph(document, registry)
    edges = [edge.model_dump(mode="json") for edge in sorted(graph.edges, key=lambda item: item.connector_id)]
    coco = {
        "images": [{"id": 1, "file_name": raster_file_name, "width": image_width, "height": image_height}],
        "annotations": coco_annotations,
        "categories": [
            {"id": class_id + 1, "name": key, "supercategory": "pid_symbol"}
            for class_id, key in class_rows
        ],
    }
    return AnnotationBundle(
        yolo_classes=yolo_classes,
        yolo=yolo,
        coco=coco,
        ports=ports,
        routes=routes,
        ocr=ocr,
        edges=edges,
        view_box=(view_box.x, view_box.y, view_box.width, view_box.height),
        transform=matrix,
        width=image_width,
        height=image_height,
        document_digest=semantic_digest(document, registry),
    )


def _transform_annotations(
    annotations: AnnotationBundle,
    matrix: tuple[float, ...],
    width: int,
    height: int,
    *,
    document_transform: tuple[float, ...] | None = None,
    file_name: str | None = None,
) -> AnnotationBundle:
    coco_annotations = []
    yolo = []
    yolo_by_coco = {
        category["id"]: next(
            yolo_id for yolo_id, key in annotations.yolo_classes.items() if key == category["name"]
        )
        for category in annotations.coco["categories"]
    }
    for row in annotations.coco["annotations"]:
        bbox = _transform_box_tuple(row["bbox"], matrix)
        x, y, w, h = bbox
        coco_annotations.append({**row, "bbox": bbox, "area": w * h})
        yolo.append(
            {
                "class_id": yolo_by_coco[row["category_id"]],
                "element_id": row["element_id"],
                "x_center": (x + w / 2) / width,
                "y_center": (y + h / 2) / height,
                "width": w / width,
                "height": h / height,
            }
        )
    ports = [
        {**row, **_xy(_apply_matrix(matrix, (row["x"], row["y"])))}
        for row in annotations.ports
    ]
    routes = []
    for route in annotations.routes:
        points = [list(_apply_matrix(matrix, tuple(point))) for point in route["points"]]
        routes.append({**route, "points": points, "mask_base64": _route_mask(points, width, height)})
    ocr = [{**row, "bbox": _transform_box_tuple(row["bbox"], matrix)} for row in annotations.ocr]
    coco = {
        **annotations.coco,
        "images": [
            {
                **annotations.coco["images"][0],
                "file_name": file_name or annotations.coco["images"][0]["file_name"],
                "width": width,
                "height": height,
            }
        ],
        "annotations": coco_annotations,
    }
    return replace(
        annotations,
        yolo=yolo,
        coco=coco,
        ports=ports,
        routes=routes,
        ocr=ocr,
        transform=document_transform or matrix,
        width=width,
        height=height,
    )


def _xy(point: tuple[float, float]) -> dict[str, float]:
    return {"x": point[0], "y": point[1]}


def bind_annotation_source(annotations: AnnotationBundle, png_bytes: bytes) -> AnnotationBundle:
    Image, _, _, _ = _pillow()
    with Image.open(BytesIO(png_bytes)) as image:
        if image.size != (annotations.width, annotations.height):
            raise ValueError("image and annotation dimension mismatch")
    return replace(annotations, source_png_sha256=hashlib.sha256(png_bytes).hexdigest())


def _require_annotation_source(png_bytes: bytes, annotations: AnnotationBundle) -> None:
    if not annotations.source_png_sha256:
        raise ValueError("annotation source binding is required")
    if hashlib.sha256(png_bytes).hexdigest() != annotations.source_png_sha256:
        raise ValueError("source PNG digest mismatch")


def _deterministic_noise(size: tuple[int, int], seed: int, sigma: float):
    Image, _, _, _ = _pillow()
    rng = random.Random(seed)
    small = (max(1, size[0] // 8), max(1, size[1] // 8))
    noise = Image.new("L", small)
    noise.putdata([max(0, min(255, round(rng.gauss(128, sigma)))) for _ in range(small[0] * small[1])])
    return noise.resize(size, Image.Resampling.BILINEAR).convert("RGBA")


def degrade_raster(
    png_bytes: bytes,
    annotations: AnnotationBundle,
    *,
    variant: str,
    seed: int,
    angle_degrees: float | None = None,
) -> RasterVariant:
    Image, ImageDraw, ImageFilter, ImageOps = _pillow()
    supported = {"clean150", "clean200", "rotate", "gaussian", "salt_pepper", "jpeg", "monochrome", "linewidth_paper"}
    if variant not in supported:
        raise ValueError(f"unsupported raster variant {variant}")
    _require_annotation_source(png_bytes, annotations)
    try:
        source = Image.open(BytesIO(png_bytes)).convert("RGBA")
    except Exception as exc:
        raise ValueError("invalid PNG payload") from exc
    if source.size != (annotations.width, annotations.height):
        raise ValueError("image and annotation dimension mismatch")
    image = source.copy()
    angle = 0.0
    matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    rng = random.Random(seed)
    if variant == "rotate":
        angle = rng.uniform(-1.5, 1.5) if angle_degrees is None else angle_degrees
        width, height = source.size
        expanded = image.rotate(
            angle,
            resample=Image.Resampling.BICUBIC,
            expand=True,
            fillcolor=(255, 255, 255, 255),
        )
        new_width, new_height = expanded.size
        cx, cy = width / 2, height / 2
        new_cx, new_cy = new_width / 2, new_height / 2
        theta = math.radians(angle)
        rotation = (
            math.cos(theta),
            -math.sin(theta),
            math.sin(theta),
            math.cos(theta),
            new_cx - math.cos(theta) * cx - math.sin(theta) * cy,
            new_cy + math.sin(theta) * cx - math.cos(theta) * cy,
        )
        matrix = rotation
        image = expanded
    elif variant == "gaussian":
        image = Image.blend(source, _deterministic_noise(source.size, seed, 32.0), 0.12)
    elif variant == "salt_pepper":
        draw = ImageDraw.Draw(image)
        for _ in range(max(1, annotations.width * annotations.height // 200)):
            x = rng.randrange(annotations.width)
            y = rng.randrange(annotations.height)
            shade = 255 if rng.random() > 0.5 else 0
            draw.point((x, y), fill=(shade, shade, shade, 255))
    elif variant == "jpeg":
        compressed = BytesIO()
        image.convert("RGB").save(compressed, format="JPEG", quality=25)
        image = Image.open(BytesIO(compressed.getvalue())).convert("RGBA")
    elif variant == "monochrome":
        image = ImageOps.grayscale(image).point(lambda value: 255 if value > 180 else 0).convert("RGBA")
    elif variant == "linewidth_paper":
        image = image.filter(ImageFilter.MinFilter(3))
        image = Image.blend(image, _deterministic_noise(source.size, seed, 8.0), 0.04)
    output = BytesIO()
    image.save(output, format="PNG")
    transformed = _transform_annotations(
        annotations,
        matrix,
        *image.size,
        document_transform=_matrix_multiply(matrix, annotations.transform),
        file_name=f"raster/{variant}.png",
    )
    transformed = bind_annotation_source(transformed, output.getvalue())
    return RasterVariant(variant, output.getvalue(), transformed, image.size[0], image.size[1], angle)


def render_overlay(png_bytes: bytes, annotations: AnnotationBundle) -> bytes:
    _require_annotation_source(png_bytes, annotations)
    Image, ImageDraw, _, _ = _pillow()
    image = Image.open(BytesIO(png_bytes)).convert("RGBA")
    draw = ImageDraw.Draw(image)
    for row in annotations.coco["annotations"]:
        x, y, width, height = row["bbox"]
        draw.rectangle((x, y, x + width, y + height), outline=(255, 0, 0, 255), width=2)
    for route in annotations.routes:
        points = [(point[0], point[1]) for point in route["points"]]
        if len(points) >= 2:
            draw.line(points, fill=(255, 0, 0, 255), width=2)
    for port in annotations.ports:
        x, y = port["x"], port["y"]
        draw.ellipse((x - 3, y - 3, x + 3, y + 3), outline=(255, 0, 0, 255), width=2)
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


__all__ = [
    "CORPUS_SEED",
    "FAMILY_SPLITS",
    "MAX_SCENARIO_ENTITIES",
    "MIN_SCENARIO_ENTITIES",
    "AnnotationBundle",
    "CorpusDocument",
    "CorpusScenario",
    "RasterVariant",
    "VectorQaBundle",
    "bind_annotation_source",
    "degrade_raster",
    "materialize_scenario",
    "render_annotation_bundle",
    "render_overlay",
    "render_vector_and_qa",
    "scenario_for_index",
    "normalized_content_digest",
    "semantic_digest",
    "semantic_document_projection",
]
