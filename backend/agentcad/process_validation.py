"""Clean-room process-engineering checks derived from the semantic graph.

These checks are deliberately separate from the drawing-quality and report adapters:
they answer process-design questions (ISA loop identity, vessel protection and pump
discharge protection) rather than restating geometry or tag-presence findings. The
module contains no third-party validator code and performs no writes.
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from .diagram_quality import infer_flow_direction
from .engineering_ir import EngineeringGraph, EngineeringObject
from .models import Document
from .symbols import SymbolRegistry

DEFAULT_ISA_INSTRUMENT_TAG_PATTERN = r"^[PTFLASVXZHEIK][ITCRSAEVYGHL]{0,4}-?\d{1,4}[A-Z]?$"
DEFAULT_LINE_NUMBER_PATTERN = r"^[A-Za-z0-9]+(?:[-\"][A-Za-z0-9]+)*$"

_PRESSURE_VESSEL_KEYS = {
    "buffer_tank",
    "horizontal_vessel",
    "separator_vessel",
    "reactor_vessel",
    "drain_vessel",
}


@dataclass(frozen=True)
class ProcessFinding:
    code: str
    severity: str
    message: str
    object_ids: list[str] = field(default_factory=list)
    element_ids: list[str] = field(default_factory=list)
    expected: str = ""
    actual: str = ""
    suggested_repair: str = ""
    details: dict[str, Any] = field(default_factory=dict)


def _loop_number(tag: str) -> str:
    match = re.search(r"(\d{1,4})[A-Z]?$", tag.strip(), re.IGNORECASE)
    return match.group(1) if match else ""


def _pressure_vessels(graph: EngineeringGraph) -> list[EngineeringObject]:
    return [
        item
        for item in graph.objects
        if item.kind == "equipment"
        and (item.symbol_key in _PRESSURE_VESSEL_KEYS or item.symbol_key.endswith("_vessel"))
        and item.symbol_key != "open_tank"
    ]


def _process_adjacency(graph: EngineeringGraph) -> dict[str, set[str]]:
    adjacency: dict[str, set[str]] = {}
    for edge in graph.edges:
        if edge.edge_class != "process":
            continue
        adjacency.setdefault(edge.source_engineering_id, set()).add(edge.target_engineering_id)
        adjacency.setdefault(edge.target_engineering_id, set()).add(edge.source_engineering_id)
    return adjacency


def _nearby_objects(
    graph: EngineeringGraph, origin: EngineeringObject, *, max_depth: int = 2
) -> list[EngineeringObject]:
    adjacency = _process_adjacency(graph)
    by_id = {item.engineering_id: item for item in graph.objects}
    visited = {origin.engineering_id}
    queue = deque([(origin.engineering_id, 0)])
    found: list[EngineeringObject] = []
    while queue:
        current, depth = queue.popleft()
        if depth >= max_depth:
            continue
        for neighbor in sorted(adjacency.get(current, set())):
            if neighbor in visited:
                continue
            visited.add(neighbor)
            item = by_id.get(neighbor)
            if item is not None:
                found.append(item)
            queue.append((neighbor, depth + 1))
    return found


def _is_pressure_instrument(item: EngineeringObject) -> bool:
    if item.kind != "instrument":
        return False
    tag = item.tag.strip().upper()
    return bool(re.match(r"^P(?:I|T|G|S)", tag)) or "pressure" in item.symbol_key


def _is_relief_device(item: EngineeringObject) -> bool:
    tag = item.tag.strip().upper()
    return (
        "safety_relief" in item.symbol_key
        or "relief_valve" in item.symbol_key
        or "rupture" in item.symbol_key
        or bool(re.match(r"^(?:PSV|PRV|PSE|RD)-?\d", tag))
    )


def _is_check_valve(item: EngineeringObject) -> bool:
    return (
        item.kind == "valve"
        and (
            "check_valve" in item.symbol_key
            or "non_return" in item.symbol_key
            or "止回" in item.name
        )
    )


def _vessel_findings(graph: EngineeringGraph) -> list[ProcessFinding]:
    findings: list[ProcessFinding] = []
    for vessel in sorted(_pressure_vessels(graph), key=lambda item: item.engineering_id):
        nearby = _nearby_objects(graph, vessel)
        tag = vessel.tag or vessel.engineering_id
        if not any(_is_pressure_instrument(item) for item in nearby):
            findings.append(
                ProcessFinding(
                    code="VESSEL_MISSING_PRESSURE_INSTRUMENT",
                    severity="info",
                    message=f"pressure vessel {tag} has no nearby PI/PT/PG/PS measurement",
                    object_ids=[vessel.engineering_id],
                    element_ids=list(vessel.element_ids),
                    expected="a pressure measurement connected directly or through a nearby branch",
                    actual="no pressure instrument in the process neighborhood",
                    suggested_repair="confirm the vessel duty and add the required pressure measurement",
                )
            )
        if not any(_is_relief_device(item) for item in nearby):
            findings.append(
                ProcessFinding(
                    code="VESSEL_MISSING_RELIEF_PROTECTION",
                    severity="info",
                    message=f"pressure vessel {tag} has no nearby PSV/PRV/PSE/RD protection",
                    object_ids=[vessel.engineering_id],
                    element_ids=list(vessel.element_ids),
                    expected="a relief device connected directly or through a nearby branch",
                    actual="no relief device in the process neighborhood",
                    suggested_repair="confirm the pressure-protection design before issue",
                )
            )
    return findings


def _instrument_tag_findings(
    graph: EngineeringGraph, pattern: str
) -> list[ProcessFinding]:
    expression = re.compile(pattern)
    findings: list[ProcessFinding] = []
    for item in graph.objects:
        if item.kind != "instrument" or not item.tag.strip():
            continue
        tag = item.tag.strip()
        if expression.fullmatch(tag):
            continue
        findings.append(
            ProcessFinding(
                code="ISA_INSTRUMENT_TAG_FORMAT",
                severity="warning",
                message=f"instrument tag {tag!r} does not match the configured ISA-5.1 pattern",
                object_ids=[item.engineering_id],
                element_ids=list(item.element_ids),
                expected=pattern,
                actual=tag,
                suggested_repair="correct the measured-variable/function letters and loop number",
                details={"pattern": pattern},
            )
        )
    return findings


def _loop_findings(graph: EngineeringGraph) -> list[ProcessFinding]:
    loops: dict[str, list[EngineeringObject]] = {}
    for item in graph.objects:
        is_loop_valve = item.kind == "valve" and "control_valve" in item.symbol_key
        if item.kind != "instrument" and not is_loop_valve:
            continue
        loop = str(item.properties.get("loop_id", "")).strip() or _loop_number(item.tag)
        if loop and item.tag.strip():
            loops.setdefault(loop, []).append(item)
    findings: list[ProcessFinding] = []
    for loop, members in sorted(loops.items()):
        variables = {item.tag.strip()[0].upper() for item in members if item.tag.strip()}
        if len(variables) <= 1:
            continue
        findings.append(
            ProcessFinding(
                code="INSTRUMENT_LOOP_INCONSISTENT",
                severity="warning",
                message=f"instrument loop {loop} mixes measured variables {sorted(variables)}",
                object_ids=sorted(item.engineering_id for item in members),
                element_ids=sorted(item.primary_element_id for item in members),
                expected="one measured-variable letter within a loop",
                actual=", ".join(sorted(item.tag for item in members)),
                suggested_repair="confirm the loop number or correct the instrument function letters",
                details={"loop_id": loop, "measured_variables": sorted(variables)},
            )
        )
    return findings


def _downstream_objects(graph: EngineeringGraph, pump: EngineeringObject) -> list[EngineeringObject]:
    by_id = {item.engineering_id: item for item in graph.objects}
    outgoing: dict[str, set[str]] = {}
    for edge in graph.edges:
        if edge.edge_class != "process":
            continue
        if edge.flow_direction != "reverse":
            outgoing.setdefault(edge.source_engineering_id, set()).add(edge.target_engineering_id)
        if edge.flow_direction == "reverse":
            outgoing.setdefault(edge.target_engineering_id, set()).add(edge.source_engineering_id)
    queue = deque([(pump.engineering_id, 0)])
    visited = {pump.engineering_id}
    result: list[EngineeringObject] = []
    while queue:
        current, depth = queue.popleft()
        if depth >= 3:
            continue
        for neighbor in sorted(outgoing.get(current, set())):
            if neighbor in visited:
                continue
            visited.add(neighbor)
            item = by_id.get(neighbor)
            if item is not None:
                result.append(item)
            queue.append((neighbor, depth + 1))
    return result


def _pump_findings(graph: EngineeringGraph) -> list[ProcessFinding]:
    findings: list[ProcessFinding] = []
    for pump in graph.objects:
        if pump.kind != "equipment" or "pump" not in pump.symbol_key:
            continue
        outgoing = [
            edge
            for edge in graph.edges
            if edge.edge_class == "process"
            and (
                edge.source_engineering_id == pump.engineering_id
                or (edge.flow_direction == "reverse" and edge.target_engineering_id == pump.engineering_id)
            )
        ]
        if not outgoing:
            continue
        if any(_is_check_valve(item) for item in _downstream_objects(graph, pump)):
            continue
        tag = pump.tag or pump.engineering_id
        findings.append(
            ProcessFinding(
                code="PUMP_DISCHARGE_MISSING_CHECK_VALVE",
                severity="info",
                message=f"pump {tag} discharge path has no check valve",
                object_ids=[pump.engineering_id],
                element_ids=list(pump.element_ids),
                expected="a check valve on the discharge path",
                actual="no check valve within the downstream discharge neighborhood",
                suggested_repair="confirm backflow protection and add a discharge check valve if required",
            )
        )
    return findings


def _symbol_tip_direction(element: Any, registry: SymbolRegistry) -> str:
    """Read the closed triangular check-valve glyph, independently of flow metadata."""

    try:
        definition = registry.get(element.symbol_key)
    except KeyError:
        return "unknown"
    triangles = [
        shape
        for shape in definition.shapes
        if shape.get("type") == "polyline"
        and shape.get("closed") is True
        and len(shape.get("points", [])) == 3
    ]
    outlet = next((port for port in definition.ports if port.direction == "out"), None)
    if not triangles or outlet is None:
        return "unknown"
    points = [tuple(map(float, point)) for point in triangles[0]["points"]]
    sides = [
        (index, (points[index][0] - points[(index + 1) % 3][0]) ** 2
         + (points[index][1] - points[(index + 1) % 3][1]) ** 2)
        for index in range(3)
    ]
    base_index = max(sides, key=lambda item: item[1])[0]
    tip_index = (base_index + 2) % 3
    base = points[base_index]
    second_base = points[(base_index + 1) % 3]
    tip = points[tip_index]
    tip_vector = (tip[0] - (base[0] + second_base[0]) / 2, tip[1] - (base[1] + second_base[1]) / 2)
    outlet_vector = (outlet.x - definition.width / 2, outlet.y - definition.height / 2)
    dot = tip_vector[0] * outlet_vector[0] + tip_vector[1] * outlet_vector[1]
    if abs(dot) <= 1e-9:
        return "unknown"
    return "toward_outlet" if dot > 0 else "opposite_outlet"


def _check_valve_flow_findings(
    document: Document, graph: EngineeringGraph, registry: SymbolRegistry
) -> list[ProcessFinding]:
    findings: list[ProcessFinding] = []
    check_valves = [item for item in graph.objects if _is_check_valve(item)]
    element_map = {item.id: item for item in document.elements}
    for valve in sorted(check_valves, key=lambda item: item.engineering_id):
        element_ids = set(valve.element_ids)
        tip_directions = {
            _symbol_tip_direction(element_map[element_id], registry)
            for element_id in sorted(element_ids)
            if element_id in element_map
        }
        symbol_tip_direction = (
            "opposite_outlet" if "opposite_outlet" in tip_directions
            else "toward_outlet" if "toward_outlet" in tip_directions
            else "unknown"
        )
        symbol_reported = False
        for connector in document.elements:
            if connector.type != "connector" or connector.flow_direction not in {"forward", "reverse"}:
                continue
            incident = {
                endpoint.element_id
                for endpoint in (connector.source, connector.target)
                if endpoint is not None and endpoint.element_id in element_ids
            }
            if not incident:
                continue
            port_flow = infer_flow_direction(document, connector, registry)
            flow_conflict = (
                port_flow in {"forward", "reverse"} and port_flow != connector.flow_direction
            )
            if not flow_conflict and (symbol_tip_direction != "opposite_outlet" or symbol_reported):
                continue
            if not flow_conflict:
                symbol_reported = True
            findings.append(
                ProcessFinding(
                    code="CHECK_VALVE_FLOW_CONFLICT",
                    severity="error",
                    message=(
                        f"check valve {valve.tag or valve.engineering_id} connector {connector.id} "
                        "has conflicting port, connector-flow and symbol-tip directions"
                    ),
                    object_ids=[valve.engineering_id],
                    element_ids=sorted({*element_ids, connector.id}),
                    expected=(
                        port_flow if flow_conflict else "symbol tip toward the outlet port"
                    ),
                    actual=(
                        connector.flow_direction if flow_conflict else symbol_tip_direction
                    ),
                    suggested_repair="reverse the check-valve orientation or correct the connector flow direction",
                    details={
                        "port_flow_direction": port_flow,
                        "connector_flow_direction": connector.flow_direction,
                        "symbol_tip_direction": symbol_tip_direction,
                    },
                )
            )
    return findings


def _line_number_findings(document: Document, pattern: str) -> list[ProcessFinding]:
    expression = re.compile(pattern)
    findings: list[ProcessFinding] = []
    for connector in document.elements:
        if connector.type != "connector":
            continue
        line_number = connector.process_tag.strip()
        if not line_number or expression.fullmatch(line_number):
            continue
        findings.append(
            ProcessFinding(
                code="LINE_NUMBER_FORMAT_INVALID",
                severity="info",
                message=f"line number {line_number!r} does not match the configured project pattern",
                element_ids=[connector.id],
                expected=pattern,
                actual=line_number,
                suggested_repair="correct the line number to the project line-numbering convention",
                details={"pattern": pattern},
            )
        )
    return findings


def collect_process_findings(
    document: Document,
    graph: EngineeringGraph,
    registry: SymbolRegistry,
    *,
    instrument_tag_pattern: str = DEFAULT_ISA_INSTRUMENT_TAG_PATTERN,
    line_number_pattern: str = DEFAULT_LINE_NUMBER_PATTERN,
) -> list[ProcessFinding]:
    """Evaluate every process-engineering rule as a pure, read-only projection."""

    return [
        *_instrument_tag_findings(graph, instrument_tag_pattern),
        *_loop_findings(graph),
        *_vessel_findings(graph),
        *_pump_findings(graph),
        *_check_valve_flow_findings(document, graph, registry),
        *_line_number_findings(document, line_number_pattern),
    ]


__all__ = [
    "DEFAULT_ISA_INSTRUMENT_TAG_PATTERN",
    "DEFAULT_LINE_NUMBER_PATTERN",
    "ProcessFinding",
    "collect_process_findings",
]
