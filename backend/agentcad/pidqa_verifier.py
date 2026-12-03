from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict, deque
from typing import Any, Literal

from pydantic import Field

from .engineering_ir import EngineeringGraph, EngineeringObject
from .exporting import visible_elements
from .models import Document, StrictModel
from .symbols import SymbolRegistry

PIDQA_SCHEMA = "pid-agent.pidqa-quiz"
PIDQA_VERSION = 1
SEMANTIC_DIGEST_VERSION = "pid-agent.engineering-semantic-digest/1"

_LAYOUT_ONLY_PROPERTIES = frozenset(
    {
        "annotation_label_anchor",
        "annotation_label_position",
        "annotation_wrap_width",
        "label_anchor",
        "label_position",
        "manual_route",
        "micro_dogleg_points_removed",
        "ordered_waypoints",
        "requested_waypoints",
        "route_normalized",
        "points",
        "position",
        "route",
        "route_points",
        "routing",
        "style",
        "text_overrides",
        "virtual_label_override",
        "waypoints",
        "wrap_width",
    }
)

PidqaCategory = Literal[
    "simple_counting",
    "spatial_counting",
    "spatial_connections",
    "value_tag_reading",
]
PidqaAnswerKind = Literal["integer", "text", "string_list"]


class PidqaQuestion(StrictModel):
    question_id: str
    category: PidqaCategory
    prompt: str
    answer_kind: PidqaAnswerKind
    query: dict[str, str] = Field(default_factory=dict)
    ground_truth_json: str

    def public_payload(self) -> dict[str, str]:
        return {
            "question_id": self.question_id,
            "category": self.category,
            "prompt": self.prompt,
            "answer_kind": self.answer_kind,
        }


class PidqaQuiz(StrictModel):
    schema_name: Literal["pid-agent.pidqa-quiz"] = Field(
        default=PIDQA_SCHEMA, alias="schema"
    )
    version: Literal[1] = PIDQA_VERSION
    document_id: str
    revision: int
    questions: list[PidqaQuestion]
    quiz_digest: str


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _semantic_text(value: str) -> str:
    return "".join(value.split())


def _annotations(
    document: Document, visible_ids: set[str] | None = None
) -> dict[str, list[str]]:
    rows: dict[str, list[str]] = {}
    for element in document.elements:
        if element.type != "text" or (visible_ids is not None and element.id not in visible_ids):
            continue
        parent_id = str(element.metadata.get("parent_element_id", ""))
        if parent_id:
            rows[parent_id] = element.text.splitlines()
    return rows


def _display_name(obj: EngineeringObject, annotations: dict[str, list[str]]) -> str:
    if obj.name:
        return obj.name
    lines = annotations.get(obj.primary_element_id, [])
    if obj.tag and len(lines) > 1 and lines[-1] == obj.tag:
        return "\n".join(lines[:-1])
    return ""


def _object_label(
    obj: EngineeringObject, annotations: dict[str, list[str]]
) -> str:
    return obj.tag or _display_name(obj, annotations)


def _question(
    category: PidqaCategory,
    prompt: str,
    answer_kind: PidqaAnswerKind,
    query: dict[str, str],
    answer: Any,
) -> PidqaQuestion:
    return PidqaQuestion(
        question_id="pidqa_" + _digest({"category": category, "query": query})[:32],
        category=category,
        prompt=prompt,
        answer_kind=answer_kind,
        query=query,
        ground_truth_json=_canonical(answer),
    )


def _directed_path(
    start: str,
    target: str,
    adjacency: dict[str, list[str]],
) -> list[str] | None:
    distance = {start: 0}
    path_counts = {start: 1}
    parents: dict[str, list[str]] = {}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        for neighbour in sorted(set(adjacency.get(node, []))):
            next_distance = distance[node] + 1
            if neighbour not in distance:
                distance[neighbour] = next_distance
                path_counts[neighbour] = path_counts[node]
                parents[neighbour] = [node]
                queue.append(neighbour)
            elif distance[neighbour] == next_distance:
                path_counts[neighbour] += path_counts[node]
                parents[neighbour].append(node)
    if path_counts.get(target) != 1:
        return None
    path = [target]
    while path[-1] != start:
        path.append(parents[path[-1]][0])
    path.reverse()
    return path


def generate_pidqa_quiz(document: Document, graph: EngineeringGraph) -> PidqaQuiz:
    visible_ids = {element.id for element in visible_elements(document)}
    annotations = _annotations(document, visible_ids)
    objects = sorted(
        (obj for obj in graph.objects if obj.primary_element_id in visible_ids),
        key=lambda item: item.engineering_id,
    )
    by_id = {obj.engineering_id: obj for obj in objects}
    labels = {obj.engineering_id: _object_label(obj, annotations) for obj in objects}
    label_counts = Counter(label for label in labels.values() if label)

    def unique_label(obj: EngineeringObject) -> str:
        label = labels[obj.engineering_id]
        return label if label_counts[label] == 1 else ""

    questions: list[PidqaQuestion] = []

    count_groups: dict[tuple[str, str], int] = Counter()
    for obj in objects:
        if obj.kind in {"equipment", "valve", "instrument", "off_page_connector"} and obj.symbol_key:
            count_groups[(obj.kind, obj.symbol_key)] += 1
    for (kind, symbol_key), count in sorted(count_groups.items()):
        questions.append(
            _question(
                "simple_counting",
                f"How many {symbol_key} objects of kind {kind} are shown?",
                "integer",
                {"subject": "symbol_count", "kind": kind, "symbol_key": symbol_key},
                count,
            )
        )

    process_edges = sorted(
        (
            edge
            for edge in graph.edges
            if edge.edge_class == "process" and edge.connector_id in visible_ids
        ),
        key=lambda item: item.connector_id,
    )
    connector_elements = {
        element.id: element
        for element in document.elements
        if element.type == "connector" and element.id in visible_ids
    }
    incident: dict[str, set[str]] = defaultdict(set)
    direct: dict[str, set[str]] = defaultdict(set)
    for edge in process_edges:
        source = by_id.get(edge.source_engineering_id)
        target = by_id.get(edge.target_engineering_id)
        if source is None or target is None:
            continue
        incident[source.engineering_id].add(edge.connector_id)
        incident[target.engineering_id].add(edge.connector_id)
        source_label = unique_label(source)
        target_label = unique_label(target)
        if source_label and target_label:
            direct[source.primary_element_id].add(target_label)
            direct[target.primary_element_id].add(source_label)

    for obj in objects:
        label = unique_label(obj)
        connectors = incident.get(obj.engineering_id, set())
        if connectors and label:
            questions.append(
                _question(
                    "spatial_counting",
                    f"How many process connections touch {label}?",
                    "integer",
                    {"subject": "degree", "element_id": obj.primary_element_id},
                    len(connectors),
                )
            )
        peers = direct.get(obj.primary_element_id, set())
        if peers and label:
            questions.append(
                _question(
                    "spatial_connections",
                    f"Which objects are directly connected to {label}?",
                    "string_list",
                    {"subject": "direct_connections", "element_id": obj.primary_element_id},
                    sorted(peers),
                )
            )

    adjacency: dict[str, list[str]] = defaultdict(list)
    for edge in process_edges:
        if edge.source_engineering_id not in by_id or edge.target_engineering_id not in by_id:
            continue
        if edge.flow_direction == "reverse":
            adjacency[edge.target_engineering_id].append(edge.source_engineering_id)
        elif edge.flow_direction == "none":
            adjacency[edge.source_engineering_id].append(edge.target_engineering_id)
            adjacency[edge.target_engineering_id].append(edge.source_engineering_id)
        else:
            adjacency[edge.source_engineering_id].append(edge.target_engineering_id)
    starts = [obj for obj in objects if obj.kind == "off_page_connector" and obj.opc_direction == "in"]
    ends = [obj for obj in objects if obj.kind == "off_page_connector" and obj.opc_direction == "out"]
    for start in starts:
        for end in ends:
            path = _directed_path(start.engineering_id, end.engineering_id, adjacency)
            if path is None:
                continue
            path_labels = [unique_label(by_id[node_id]) for node_id in path]
            if not all(path_labels):
                continue
            questions.append(
                _question(
                    "spatial_connections",
                    f"Which objects lie on the unique shortest directed path from {path_labels[0]} to {path_labels[-1]}?",
                    "string_list",
                    {
                        "subject": "directed_path",
                        "source_element_id": start.primary_element_id,
                        "target_element_id": end.primary_element_id,
                    },
                    path_labels,
                )
            )

    names = {
        obj.engineering_id: _display_name(obj, annotations)
        for obj in objects
    }
    name_counts = Counter(name for name in names.values() if name)
    tag_counts = Counter(obj.tag for obj in objects if obj.tag)
    for obj in objects:
        if obj.kind not in {"equipment", "valve", "instrument", "off_page_connector"}:
            continue
        name = names[obj.engineering_id]
        if obj.tag and name and name_counts[name] == 1:
            questions.append(
                _question(
                    "value_tag_reading",
                    f"What tag is shown for {name}?",
                    "text",
                    {
                        "subject": "object_value",
                        "element_id": obj.primary_element_id,
                        "field": "tag",
                        "subject_name": name,
                    },
                    obj.tag,
                )
            )
        if obj.tag and name and tag_counts[obj.tag] == 1:
            questions.append(
                _question(
                    "value_tag_reading",
                    f"What equipment name is shown next to {obj.tag}?",
                    "text",
                    {
                        "subject": "object_value",
                        "element_id": obj.primary_element_id,
                        "field": "name",
                        "subject_tag": obj.tag,
                        "name_line_count": str(len(name.splitlines())),
                        "name_character_count": str(len(name)),
                    },
                    name,
                )
            )

    for edge in process_edges:
        source = by_id.get(edge.source_engineering_id)
        target = by_id.get(edge.target_engineering_id)
        if source is None or target is None:
            continue
        source_label = unique_label(source)
        target_label = unique_label(target)
        if not source_label or not target_label:
            continue
        connector = connector_elements.get(edge.connector_id)
        if connector is not None:
            values = {
                "line_number": connector.process_tag,
                "nominal_diameter": connector.nominal_diameter,
                "medium": edge.medium,
            }
            for field, value in values.items():
                if not value:
                    continue
                questions.append(
                    _question(
                        "value_tag_reading",
                        f"What {field} is shown for the connection from {source_label} to {target_label}?",
                        "text",
                        {
                            "subject": "line_value",
                            "connector_id": edge.connector_id,
                            "field": field,
                        },
                        value,
                    )
                )
        if edge.flow_direction != "none":
            questions.append(
                _question(
                    "value_tag_reading",
                    f"What flow direction is declared from {source_label} to {target_label}? Answer exactly 'forward' or 'reverse'.",
                    "text",
                    {"subject": "flow_direction", "connector_id": edge.connector_id},
                    edge.flow_direction,
                )
            )

    category_order = {
        "simple_counting": 0,
        "spatial_counting": 1,
        "spatial_connections": 2,
        "value_tag_reading": 3,
    }
    questions.sort(key=lambda item: (category_order[item.category], item.question_id))
    payload = {
        "schema": PIDQA_SCHEMA,
        "version": PIDQA_VERSION,
        "document_id": document.id,
        "revision": document.revision,
        "questions": [question.model_dump(mode="json") for question in questions],
    }
    return PidqaQuiz(
        document_id=document.id,
        revision=document.revision,
        questions=questions,
        quiz_digest=_digest(payload),
    )


def engineering_semantic_digest(document: Document, registry: SymbolRegistry) -> str:
    from .engineering_ir import build_engineering_graph

    graph = build_engineering_graph(document, registry)
    annotations = _annotations(document)
    objects = []
    for obj in sorted(graph.objects, key=lambda item: item.engineering_id):
        objects.append(
            {
                "engineering_id": obj.engineering_id,
                "kind": obj.kind,
                "declared_id": obj.declared_id,
                "tag": obj.tag,
                "name": _semantic_text(_display_name(obj, annotations)),
                "symbol_key": obj.symbol_key,
                "element_ids": sorted(obj.element_ids),
                "primary_element_id": obj.primary_element_id,
                "system_id": obj.system_id,
                "media": obj.media,
                "medium_class": obj.medium_class,
                "nominal_diameter": obj.nominal_diameter,
                "flow_direction": obj.flow_direction,
                "required_port_count": obj.required_port_count,
                "opc_direction": obj.opc_direction,
                "target_document_id": obj.target_document_id,
                "off_page_connection_id": obj.off_page_connection_id,
                "signal": obj.signal.model_dump(mode="json") if obj.signal else None,
                "properties": {
                    key: value
                    for key, value in obj.properties.items()
                    if key not in _LAYOUT_ONLY_PROPERTIES
                },
            }
        )
    annotation_rows = [
        {
            "id": element.id,
            "text": _semantic_text(element.text),
            "parent_element_id": element.metadata.get("parent_element_id", ""),
            "annotation_role": element.metadata.get("annotation_role", ""),
        }
        for element in sorted(document.elements, key=lambda item: item.id)
        if element.type == "text"
    ]
    payload = {
        "version": SEMANTIC_DIGEST_VERSION,
        "document_name": document.name,
        "systems": [
            system.model_dump(mode="json")
            for system in sorted(document.systems, key=lambda item: item.id)
        ],
        "objects": objects,
        "edges": [
            edge.model_dump(mode="json")
            for edge in sorted(graph.edges, key=lambda item: item.connector_id)
        ],
        "annotations": annotation_rows,
    }
    return _digest(payload)


__all__ = [
    "PIDQA_SCHEMA",
    "PIDQA_VERSION",
    "PidqaQuiz",
    "PidqaQuestion",
    "engineering_semantic_digest",
    "generate_pidqa_quiz",
]
