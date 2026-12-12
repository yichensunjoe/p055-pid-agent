from __future__ import annotations

import ast
import csv
import hashlib
import io
import json
import os
import re
import tempfile
from collections import Counter, deque
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr

from .engineering_ir import EngineeringGraph, document_content_hash, engineering_kind_for_symbol
from .exporting import ExportBounds, visible_elements
from .m6_raster_adapter import _direction_evidence, _nearest_detection, _text_anchor
from .models import Document, Point, SymbolElement
from .multimodal_pid_corpus import _balanced_questions, _transform_bbox
from .pid_detector_dataset import (
    SYNTHETIC_VARIANTS,
    SourceImage,
    assert_source_isolation,
    load_detection_class_map,
    load_digitize_sources,
    load_synthetic_sources,
    verify_pid_detector_dataset,
)
from .pidqa_verifier import (
    PIDQA_SCHEMA,
    PIDQA_VERSION,
    PidqaAnswerKind,
    PidqaCategory,
    PidqaQuiz,
    _annotations,
    _digest,
    _display_name,
    _object_label,
    generate_pidqa_quiz,
)
from .raster_geometry import quantized_point_rect_distance
from .raster_models import PixelBox, RasterExtractionPackage, RasterRoute, validate_raster_packet
from .raster_predictions import (
    PREDICTION_BUNDLE_SCHEMA,
    PREDICTION_SOURCE_INDEX_SCHEMA,
    RasterPredictionEntry,
    RasterPredictionIdentity,
    _atomic_write_bytes,
    _validate_prediction_destination,
)
from .symbols import SymbolRegistry

BlankValuePolicy = "blank_as_empty_list/v1"

ExternalCategory = Literal[
    "simple_counting",
    "spatial_counting",
    "spatial_connections",
    "value_tag_reading",
]
ResolutionStatus = Literal["resolved", "unresolved"]
SyntheticVariant = Literal[
    "clean150",
    "clean200",
    "rotate",
    "gaussian",
    "salt_pepper",
    "jpeg",
    "monochrome",
    "linewidth_paper",
]

_SHA256_PATTERN = r"^[0-9a-f]{64}$"
_BENCHMARK_TAG_PATTERN = re.compile(
    r"^\s*([A-Za-z]{1,5}(?:(?:-[A-Za-z0-9]+)+| [0-9]+[A-Za-z]?))\s*$"
)
_CATEGORY_ORDER = {
    "simple_counting": 0,
    "spatial_counting": 1,
    "spatial_connections": 2,
    "value_tag_reading": 3,
}
_EXTERNAL_FILES = {
    "simple_counting": ("Simple Counting", "simple_counting.csv"),
    "spatial_counting": ("Spatial Counting", "spatial_counting.csv"),
    "spatial_connections": ("Spatial Connections", "spatial_connectivity.csv"),
    "value_tag_reading": ("Value", "value_based.csv"),
}
_EXTERNAL_HEADERS = {
    "simple_counting": [
        "P&ID_number",
        "Type",
        "Symbol_Class",
        "Q_id",
        "Question",
        "GT",
        "Cypher",
    ],
    "spatial_counting": [
        "P&ID_number",
        "Type",
        "Symbol_XX",
        "Symbol_YY",
        "Q_id",
        "Question",
        "GT",
        "Cypher",
    ],
    "spatial_connections": [
        "P&ID_number",
        "Type",
        "Symbol_XX",
        "Symbol_YY",
        "Symbol_ZZ",
        "Q_id",
        "Question",
        "GT",
        "Cypher",
    ],
    "value_tag_reading": [
        "P&ID_number",
        "Type",
        "Symbol_Class",
        "Prefix",
        "Q_id",
        "Question",
        "GT",
        "Cypher",
    ],
}
_EXTERNAL_TYPES = {
    "simple_counting": "Count",
    "spatial_counting": "Spatial-Count",
    "spatial_connections": "Spatial-Connection",
    "value_tag_reading": "Value-Based",
}
_EXTERNAL_CSV_SHA256 = {
    "simple_counting": "c948ca1b7970095eb719a13cf2bd207b9c70d25e76b3a7211c462df1872deec5",
    "spatial_counting": "2227d1410d07082727f5c38988a164344cb465ed672247b1a6cfc59e29c01090",
    "spatial_connections": "8a6a2d242e44379e95b77fc68f28a9878a866c0a41f6815096c3f0b38210ca40",
    "value_tag_reading": "3e4277d9a23595deeb9b425d6b5b9200a5c177307f91d07fc93648d240989e04",
}
EXTERNAL_CSV_SHA256 = _EXTERNAL_CSV_SHA256
EXTERNAL_SELECTED_IDS_SHA256 = "cc7588fc2fbe3e185b39f12a01b180baec9186d7f5977cd51bd28d3435b6bc13"
SYNTHETIC_SELECTED_IDS_SHA256 = "19027b28122116b57f4f4b9ea0b1aca09870f85109417e52f98da6866a4e5d3a"
RASTER_BENCHMARK_SCHEMA = "pid-agent.raster-reading-benchmark/1"
_REAL_EXTERNAL_COUNTS = {"sources": 100, "rasters": 100, "questions": 12_800}
_REAL_SYNTHETIC_COUNTS = {"sources": 100, "rasters": 800, "questions": 40_000}

_EXTERNAL_QUERY_FIELDS = {
    "simple_counting": {"symbol_class"},
    "spatial_counting": {"symbol_xx", "symbol_yy"},
    "spatial_connections": {"symbol_xx", "symbol_yy", "symbol_zz"},
    "value_tag_reading": {"symbol_class", "prefix"},
}


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class BenchmarkSource(_StrictModel):
    sample_key: StrictStr = Field(min_length=1)
    output_name: StrictStr = Field(min_length=1)
    source_split: Literal["val", "test"]
    output_group: Literal["external_val", "synthetic_test"]
    image_path: Path
    image_sha256: StrictStr = Field(pattern=_SHA256_PATTERN)
    variant: SyntheticVariant | None
    source_sample_id: StrictStr = Field(min_length=1)

    def model_post_init(self, __context: Any) -> None:
        if self.output_group == "external_val":
            if self.source_split != "val" or self.variant is not None:
                raise ValueError("external validation sources must use val without a variant")
            if not self.source_sample_id.isascii() or not self.source_sample_id.isdigit():
                raise ValueError("external source sample identity must be numeric")
            expected_name = f"digitize-val-{int(self.source_sample_id):06d}"
            expected_key = f"digitize:{self.source_sample_id}"
        else:
            if self.source_split != "test" or self.variant is None:
                raise ValueError("synthetic test sources require test split and a variant")
            if any(part in self.source_sample_id for part in ("/", "\\")):
                raise ValueError("invalid synthetic source sample identity")
            expected_name = f"{self.source_sample_id}-{self.variant}"
            expected_key = f"synthetic:{self.source_sample_id}:{self.variant}"
        if self.output_name != expected_name or self.sample_key != expected_key:
            raise ValueError("benchmark source key or output name does not match its source")


class BenchmarkSources(_StrictModel):
    external_validation: tuple[BenchmarkSource, ...] = Field(min_length=1)
    synthetic_test: tuple[BenchmarkSource, ...] = Field(min_length=1)
    detector_manifest_sha256: StrictStr = Field(pattern=_SHA256_PATTERN)
    synthetic_manifest_sha256: StrictStr = Field(pattern=_SHA256_PATTERN)

    @property
    def external_sheet_ids(self) -> set[int]:
        return {int(source.source_sample_id) for source in self.external_validation}

    def model_post_init(self, __context: Any) -> None:
        if any(source.output_group != "external_val" for source in self.external_validation):
            raise ValueError("external validation selection contains another output group")
        if any(source.output_group != "synthetic_test" for source in self.synthetic_test):
            raise ValueError("synthetic test selection contains another output group")
        for field_name in ("external_validation", "synthetic_test"):
            sources = getattr(self, field_name)
            for identity_field in ("sample_key", "output_name"):
                identities = [getattr(source, identity_field) for source in sources]
                if len(identities) != len(set(identities)):
                    raise ValueError(f"duplicate {identity_field} in {field_name}")
        external_keys = {source.sample_key for source in self.external_validation}
        synthetic_keys = {source.sample_key for source in self.synthetic_test}
        external_names = {source.output_name for source in self.external_validation}
        synthetic_names = {source.output_name for source in self.synthetic_test}
        if external_keys & synthetic_keys or external_names & synthetic_names:
            raise ValueError("external and synthetic benchmark selections are not disjoint")


class CandidateNode(_StrictModel):
    candidate_id: StrictStr = Field(min_length=1)
    canonical_class: StrictStr | None = None
    exact_symbol_key: StrictStr | None = None
    source_class_id: StrictInt | None = Field(default=None, ge=0)
    source_label: StrictStr | None = None
    kind: StrictStr | None = None
    tags: tuple[StrictStr, ...] = ()
    name: StrictStr | None = None
    resolution_status: ResolutionStatus
    box: PixelBox | None = None


class CandidateEdge(_StrictModel):
    candidate_id: StrictStr = Field(min_length=1)
    source_candidate_id: StrictStr = Field(min_length=1)
    target_candidate_id: StrictStr = Field(min_length=1)
    edge_class: Literal["process", "signal", "unknown"] = "unknown"
    resolution_status: ResolutionStatus
    flow_direction: Literal["forward", "reverse", "none", "unknown"] = "unknown"
    source_port: StrictStr | None = None
    target_port: StrictStr | None = None
    line_number: StrictStr | None = None
    nominal_diameter: StrictStr | None = None
    medium: StrictStr | None = None


class CandidateGraph(_StrictModel):
    nodes: tuple[CandidateNode, ...] = ()
    edges: tuple[CandidateEdge, ...] = ()

    def model_post_init(self, __context: Any) -> None:
        node_ids = [node.candidate_id for node in self.nodes]
        edge_ids = [edge.candidate_id for edge in self.edges]
        if len(node_ids) != len(set(node_ids)) or len(edge_ids) != len(set(edge_ids)):
            raise ValueError("candidate-local node and edge IDs must be unique")
        known = set(node_ids)
        if any(
            edge.source_candidate_id not in known or edge.target_candidate_id not in known
            for edge in self.edges
        ):
            raise ValueError("candidate edge references an unknown candidate node")


def _validate_external_query(category: ExternalCategory, query: dict[str, Any]) -> None:
    if set(query) != _EXTERNAL_QUERY_FIELDS[category]:
        raise ValueError(f"invalid public query fields for {category}")
    for field, value in query.items():
        if field == "prefix":
            if not isinstance(value, str) or not value:
                raise ValueError("external Value prefix must be a non-empty string")
        elif type(value) is not int or value < 0:
            raise ValueError(f"external query field {field} must be a non-negative integer")


class PublicExternalQuestion(_StrictModel):
    category: ExternalCategory
    sheet_id: StrictInt = Field(ge=0)
    csv_row_number: StrictInt = Field(ge=2)
    q_id: StrictInt = Field(ge=0)
    question: StrictStr = Field(min_length=1)
    query: dict[str, StrictInt | StrictStr]

    def model_post_init(self, __context: Any) -> None:
        _validate_external_query(self.category, self.query)


class ExternalQuestion(_StrictModel):
    category: ExternalCategory
    sheet_id: StrictInt = Field(ge=0)
    csv_row_number: StrictInt = Field(ge=2)
    q_id: StrictInt = Field(ge=0)
    question: StrictStr = Field(min_length=1)
    query: dict[str, StrictInt | StrictStr]
    ground_truth: StrictInt | StrictBool | list[StrictStr]
    cypher: StrictStr
    blank_value_policy: Literal["blank_as_empty_list/v1"] | None = None

    def model_post_init(self, __context: Any) -> None:
        _validate_external_query(self.category, self.query)
        if self.category in {"simple_counting", "spatial_counting"}:
            if type(self.ground_truth) is not int or self.ground_truth < 0:
                raise ValueError("external counting GT must be a non-negative integer")
        elif self.category == "spatial_connections":
            if type(self.ground_truth) is not bool:
                raise ValueError("external Spatial Connections GT must be Boolean")
        elif not isinstance(self.ground_truth, list) or any(
            not isinstance(value, str) for value in self.ground_truth
        ):
            raise ValueError("external Value GT must be a list of strings")
        if self.category != "value_tag_reading" and self.blank_value_policy is not None:
            raise ValueError("blank Value policy is only valid for Value questions")
        if self.blank_value_policy is not None and self.ground_truth != []:
            raise ValueError("blank Value policy requires an empty-list interpretation")

    def public_payload(self) -> PublicExternalQuestion:
        return PublicExternalQuestion(
            category=self.category,
            sheet_id=self.sheet_id,
            csv_row_number=self.csv_row_number,
            q_id=self.q_id,
            question=self.question,
            query=dict(self.query),
        )


class PublicQuestion(_StrictModel):
    sample_key: StrictStr = Field(min_length=1)
    output_name: StrictStr = Field(min_length=1)
    source_sample_id: StrictStr = Field(min_length=1)
    variant: SyntheticVariant
    question_index: StrictInt = Field(ge=0)
    question_id: StrictStr = Field(min_length=1)
    category: PidqaCategory
    prompt: StrictStr = Field(min_length=1)
    answer_kind: PidqaAnswerKind
    query: dict[str, StrictStr]


class SyntheticEvaluationQuestion(_StrictModel):
    public: PublicQuestion
    expected: Any

    def model_post_init(self, __context: Any) -> None:
        if self.public.answer_kind == "integer":
            valid = type(self.expected) is int and self.expected >= 0
        elif self.public.answer_kind == "text":
            valid = isinstance(self.expected, str)
        else:
            valid = isinstance(self.expected, list) and all(
                isinstance(item, str) for item in self.expected
            )
        if not valid:
            raise ValueError("synthetic expected answer does not match its public answer kind")


AnswerStatus = Literal["correct", "incorrect", "unresolved", "unanswered", "unsupported"]
_Evidence = Literal["definite", "possible", "none"]


class AnswerOutcome(_StrictModel):
    status: AnswerStatus
    predicted: Any = None
    expected: Any = None
    reason_code: StrictStr = Field(min_length=1)

    def with_expected(
        self, expected: Any, *, sorted_multiset: bool = False
    ) -> AnswerOutcome:
        if self.expected is not None:
            raise ValueError("expected truth has already been paired with this outcome")
        status = self.status
        if status == "unanswered" and self.predicted is not None:
            if sorted_multiset:
                if (
                    not isinstance(self.predicted, (list, tuple))
                    or not isinstance(expected, (list, tuple))
                    or any(not isinstance(item, str) for item in self.predicted)
                    or any(not isinstance(item, str) for item in expected)
                ):
                    raise TypeError("sorted-multiset comparison requires string lists")
                matches = Counter(self.predicted) == Counter(expected)
            else:
                matches = self.predicted == expected
            status = "correct" if matches else "incorrect"
        return AnswerOutcome(
            status=status,
            predicted=self.predicted,
            expected=expected,
            reason_code=self.reason_code,
        )


def _prediction(predicted: Any) -> AnswerOutcome:
    return AnswerOutcome(
        status="unanswered", predicted=predicted, reason_code="prediction_ready"
    )


def _unresolved(reason_code: str, predicted: Any = None) -> AnswerOutcome:
    return AnswerOutcome(status="unresolved", predicted=predicted, reason_code=reason_code)


def _unanswered(reason_code: str) -> AnswerOutcome:
    return AnswerOutcome(status="unanswered", reason_code=reason_code)


def _unsupported(reason_code: str = "unsupported_query") -> AnswerOutcome:
    return AnswerOutcome(status="unsupported", reason_code=reason_code)


_ANSWER_CLASS_MAP = load_detection_class_map(
    Path(__file__).parent / "data" / "symbol_detection_class_map.json"
)
_EXTERNAL_CLASSES = {
    mapping.source_id + 1: mapping for mapping in _ANSWER_CLASS_MAP.external_mappings
}
_EXTERNAL_LABELS = {
    mapping.source_label: source_id + 1
    for source_id, mapping in enumerate(_ANSWER_CLASS_MAP.external_mappings)
}
_SYNTHETIC_SYMBOLS = {
    mapping.symbol_key: mapping for mapping in _ANSWER_CLASS_MAP.symbol_mappings
}
_SYNTHETIC_CLASS_SIZES = Counter(
    mapping.class_key for mapping in _ANSWER_CLASS_MAP.symbol_mappings
)


def _resolved_evidence(node: CandidateNode) -> _Evidence:
    return "definite" if node.resolution_status == "resolved" else "possible"


def _external_class_evidence(node: CandidateNode, original_class: int) -> _Evidence:
    mapping = _EXTERNAL_CLASSES[original_class]
    source_originals: list[int | None] = []
    if node.source_class_id is not None:
        source_originals.append(
            node.source_class_id + 1 if node.source_class_id + 1 in _EXTERNAL_CLASSES else None
        )
    if node.source_label is not None:
        source_originals.append(_EXTERNAL_LABELS.get(node.source_label))
    canonical_matches = node.canonical_class == mapping.class_key
    if source_originals:
        if any(original is None for original in source_originals):
            source_evidence = "possible"
        elif all(original == original_class for original in source_originals):
            source_evidence = "definite"
        elif len(set(source_originals)) == 1:
            source_evidence = "none"
        elif original_class in source_originals:
            source_evidence = "possible"
        else:
            source_evidence = "none"
        if source_evidence == "definite":
            if node.canonical_class is not None and not canonical_matches:
                return "possible"
            return _resolved_evidence(node)
        if source_evidence == "possible":
            return "possible"
        source_original = source_originals[0]
        if canonical_matches and source_original in _EXTERNAL_CLASSES:
            source_class = _EXTERNAL_CLASSES[source_original].class_key
            if source_class != mapping.class_key:
                return "possible"
        return "none"
    if node.canonical_class is not None:
        if not canonical_matches:
            return "none"
        canonical_originals = [
            original
            for original, candidate in _EXTERNAL_CLASSES.items()
            if candidate.class_key == node.canonical_class
        ]
        if len(canonical_originals) != 1:
            return "possible"
        return _resolved_evidence(node)
    return "possible" if node.resolution_status == "unresolved" else "none"


def _count_outcome(evidence: list[_Evidence]) -> AnswerOutcome:
    definite = evidence.count("definite")
    possible = evidence.count("possible")
    if possible:
        return _unresolved(
            "unresolved_count_members",
            {"minimum": definite, "maximum": definite + possible},
        )
    return _prediction(definite)


def _external_direct_count(
    graph: CandidateGraph, symbol_xx: int, symbol_yy: int
) -> AnswerOutcome:
    nodes = {node.candidate_id: node for node in graph.nodes}
    definite = 0
    possible = 0
    for edge in graph.edges:
        source = nodes[edge.source_candidate_id]
        target = nodes[edge.target_candidate_id]
        orientations = [(source, target, symbol_xx, symbol_yy)]
        if edge.source_candidate_id != edge.target_candidate_id:
            orientations.append((target, source, symbol_xx, symbol_yy))
        for left, right, left_class, right_class in orientations:
            left_evidence = _external_class_evidence(left, left_class)
            right_evidence = _external_class_evidence(right, right_class)
            if left_evidence == "none" or right_evidence == "none":
                continue
            if (
                edge.resolution_status == "resolved"
                and left_evidence == "definite"
                and right_evidence == "definite"
            ):
                definite += 1
            else:
                possible += 1
    if possible:
        return _unresolved(
            "unresolved_count_members",
            {"minimum": definite, "maximum": definite + possible},
        )
    return _prediction(definite)


def _external_path_witness(graph: CandidateGraph, query: dict[str, Any]) -> AnswerOutcome:
    center_class = query["symbol_xx"]
    left_class = query["symbol_yy"]
    right_class = query["symbol_zz"]
    nodes = {node.candidate_id: node for node in graph.nodes}
    incidence: dict[str, list[tuple[CandidateEdge, str]]] = {
        candidate_id: [] for candidate_id in nodes
    }
    for edge in graph.edges:
        incidence[edge.source_candidate_id].append((edge, edge.target_candidate_id))
        if edge.target_candidate_id != edge.source_candidate_id:
            incidence[edge.target_candidate_id].append((edge, edge.source_candidate_id))
    possible = False
    for center_id, center in nodes.items():
        center_evidence = _external_class_evidence(center, center_class)
        if center_evidence == "none":
            continue
        incident = incidence[center_id]
        for first_index, (first_edge, first_other_id) in enumerate(incident):
            for second_edge, second_other_id in incident[first_index + 1 :]:
                if first_edge.candidate_id == second_edge.candidate_id:
                    continue
                first_other = nodes[first_other_id]
                second_other = nodes[second_other_id]
                for left, right in ((first_other, second_other), (second_other, first_other)):
                    left_evidence = _external_class_evidence(left, left_class)
                    right_evidence = _external_class_evidence(right, right_class)
                    if left_evidence == "none" or right_evidence == "none":
                        continue
                    if (
                        center_evidence == "definite"
                        and left_evidence == "definite"
                        and right_evidence == "definite"
                        and first_edge.resolution_status == "resolved"
                        and second_edge.resolution_status == "resolved"
                    ):
                        return _prediction(True)
                    possible = True
    if possible:
        return _unresolved("unresolved_witness")
    return _prediction(False)


def answer_external_question(
    question: PublicExternalQuestion, graph: CandidateGraph
) -> AnswerOutcome:
    if not isinstance(question, PublicExternalQuestion) or not isinstance(graph, CandidateGraph):
        return _unsupported("unsupported_public_input")
    if question.category == "simple_counting":
        original_class = question.query["symbol_class"]
        if original_class not in _EXTERNAL_CLASSES:
            return _unsupported("unsupported_external_class")
        return _count_outcome(
            [_external_class_evidence(node, original_class) for node in graph.nodes]
        )
    if question.category == "spatial_counting":
        if any(question.query[field] not in _EXTERNAL_CLASSES for field in ("symbol_xx", "symbol_yy")):
            return _unsupported("unsupported_external_class")
        return _external_direct_count(
            graph, question.query["symbol_xx"], question.query["symbol_yy"]
        )
    if question.category == "spatial_connections":
        if any(
            question.query[field] not in _EXTERNAL_CLASSES
            for field in ("symbol_xx", "symbol_yy", "symbol_zz")
        ):
            return _unsupported("unsupported_external_class")
        return _external_path_witness(graph, question.query)
    if question.category == "value_tag_reading":
        original_class = question.query["symbol_class"]
        if original_class not in _EXTERNAL_CLASSES:
            return _unsupported("unsupported_external_class")
        prefix = question.query["prefix"]
        tags: list[str] = []
        possible = False
        for node in graph.nodes:
            evidence = _external_class_evidence(node, original_class)
            if evidence == "definite":
                tags.extend(tag for tag in node.tags if tag.startswith(prefix))
            elif evidence == "possible":
                possible = True
        if possible:
            return _unresolved("unresolved_value_members")
        return _prediction(sorted(tags))
    return _unsupported()


def _synthetic_class_evidence(
    node: CandidateNode, *, kind: str, symbol_key: str
) -> _Evidence:
    mapping = _SYNTHETIC_SYMBOLS[symbol_key]
    kind_possible = False
    if node.kind != kind:
        if node.kind is None and node.resolution_status == "unresolved":
            kind_possible = True
        else:
            return "none"
    canonical_matches = node.canonical_class == mapping.class_key
    if node.exact_symbol_key is not None:
        if node.exact_symbol_key == symbol_key:
            if node.canonical_class is not None and not canonical_matches:
                return "possible"
            evidence = _resolved_evidence(node)
        elif canonical_matches and node.resolution_status == "unresolved":
            evidence = "possible"
        else:
            return "none"
    elif node.canonical_class is not None:
        if not canonical_matches:
            return "none"
        if _SYNTHETIC_CLASS_SIZES[mapping.class_key] != 1:
            evidence = "possible"
        else:
            evidence = _resolved_evidence(node)
    elif node.resolution_status == "unresolved":
        evidence = "possible"
    else:
        return "none"
    if evidence == "definite" and kind_possible:
        return "possible"
    return evidence


def _reference_labels(node: CandidateNode, mode: str) -> set[str]:
    if mode == "name":
        return {node.name} if node.name else set()
    if mode == "tag":
        return {tag for tag in node.tags if tag}
    if node.resolution_status == "resolved":
        if len(node.tags) == 1 and node.tags[0]:
            return {node.tags[0]}
        if len(node.tags) > 1:
            return {tag for tag in node.tags if tag}
        return {node.name} if node.name else set()
    return {value for value in (*node.tags, node.name) if value}


def _reference_is_definite(node: CandidateNode, mode: str) -> bool:
    if node.resolution_status != "resolved":
        return False
    if mode == "name":
        return bool(node.name)
    if mode == "tag":
        return len(node.tags) == 1 and bool(node.tags[0])
    if len(node.tags) == 1:
        return bool(node.tags[0])
    return not node.tags and bool(node.name)


def _resolve_reference(
    graph: CandidateGraph, value: str, mode: str = "label"
) -> tuple[CandidateNode | None, AnswerOutcome | None]:
    matches = [node for node in graph.nodes if value in _reference_labels(node, mode)]
    if not matches:
        return None, _unanswered("reference_not_found")
    if len(matches) != 1:
        return None, _unresolved("ambiguous_visible_reference")
    node = matches[0]
    if not _reference_is_definite(node, mode):
        return None, _unresolved("unresolved_reference")
    return node, None


def _unique_node_label(graph: CandidateGraph, node: CandidateNode) -> str | None:
    if not _reference_is_definite(node, "label"):
        return None
    labels = _reference_labels(node, "label")
    if len(labels) != 1:
        return None
    label = next(iter(labels))
    if any(
        other.candidate_id != node.candidate_id and label in _reference_labels(other, "label")
        for other in graph.nodes
    ):
        return None
    return label


def _process_edge_evidence(edge: CandidateEdge) -> _Evidence:
    if edge.edge_class == "signal":
        return "none"
    if edge.edge_class == "unknown":
        return "possible"
    return "definite" if edge.resolution_status == "resolved" else "possible"


def _synthetic_degree(graph: CandidateGraph, node: CandidateNode) -> AnswerOutcome:
    definite = 0
    possible = 0
    for edge in graph.edges:
        if node.candidate_id not in {edge.source_candidate_id, edge.target_candidate_id}:
            continue
        evidence = _process_edge_evidence(edge)
        if evidence == "definite":
            definite += 1
        elif evidence == "possible":
            possible += 1
    if possible:
        return _unresolved(
            "unresolved_count_members",
            {"minimum": definite, "maximum": definite + possible},
        )
    return _prediction(definite)


def _synthetic_direct_connections(
    graph: CandidateGraph, node: CandidateNode
) -> AnswerOutcome:
    nodes = {candidate.candidate_id: candidate for candidate in graph.nodes}
    peers: set[str] = set()
    possible_labels: set[str] = set()
    unknown_possible = False
    for edge in graph.edges:
        evidence = _process_edge_evidence(edge)
        if evidence == "none":
            continue
        if edge.source_candidate_id == node.candidate_id:
            peer = nodes[edge.target_candidate_id]
        elif edge.target_candidate_id == node.candidate_id:
            peer = nodes[edge.source_candidate_id]
        else:
            continue
        label = _unique_node_label(graph, peer)
        if evidence == "definite" and label is not None:
            peers.add(label)
        elif label is None:
            unknown_possible = True
        else:
            possible_labels.add(label)
    if unknown_possible or possible_labels - peers:
        return _unresolved("unresolved_connections")
    return _prediction(sorted(peers))


def _add_directions(
    adjacency: dict[str, set[str]], edge: CandidateEdge, *, possible: bool
) -> None:
    source = edge.source_candidate_id
    target = edge.target_candidate_id
    if edge.flow_direction == "forward":
        adjacency[source].add(target)
    elif edge.flow_direction == "reverse":
        adjacency[target].add(source)
    elif edge.flow_direction == "none":
        adjacency[source].add(target)
        adjacency[target].add(source)
    elif possible:
        adjacency[source].add(target)
        adjacency[target].add(source)


def _path_adjacency(
    graph: CandidateGraph, *, possible: bool
) -> dict[str, set[str]]:
    nodes = {node.candidate_id: node for node in graph.nodes}
    adjacency = {candidate_id: set() for candidate_id in nodes}
    for edge in graph.edges:
        evidence = _process_edge_evidence(edge)
        if evidence == "none" or (not possible and evidence != "definite"):
            continue
        if not possible and any(
            nodes[candidate_id].resolution_status != "resolved"
            for candidate_id in (edge.source_candidate_id, edge.target_candidate_id)
        ):
            continue
        if not possible and edge.flow_direction == "unknown":
            continue
        _add_directions(adjacency, edge, possible=possible)
    return adjacency


def _shortest_node_path(
    adjacency: dict[str, set[str]], start: str, target: str
) -> tuple[str, list[str] | None]:
    distance = {start: 0}
    path_counts = {start: 1}
    parents: dict[str, list[str]] = {start: []}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        for neighbour in sorted(adjacency.get(node, set())):
            next_distance = distance[node] + 1
            if neighbour not in distance:
                distance[neighbour] = next_distance
                path_counts[neighbour] = path_counts[node]
                parents[neighbour] = [node]
                queue.append(neighbour)
            elif distance[neighbour] == next_distance:
                path_counts[neighbour] = min(2, path_counts[neighbour] + path_counts[node])
                parents[neighbour].append(node)
    if path_counts.get(target, 0) == 0:
        return "none", None
    if path_counts[target] != 1:
        return "ambiguous", None
    path = [target]
    while path[-1] != start:
        path.append(parents[path[-1]][0])
    path.reverse()
    return "unique", path


def _synthetic_directed_path(
    graph: CandidateGraph, source: CandidateNode, target: CandidateNode
) -> AnswerOutcome:
    definite_status, definite_path = _shortest_node_path(
        _path_adjacency(graph, possible=False), source.candidate_id, target.candidate_id
    )
    if definite_status == "ambiguous":
        return _unresolved("ambiguous_shortest_path")
    possible_status, possible_path = _shortest_node_path(
        _path_adjacency(graph, possible=True), source.candidate_id, target.candidate_id
    )
    if definite_path is None:
        if possible_status == "none":
            return _prediction([])
        return _unresolved("unresolved_path")
    if possible_status != "unique" or possible_path != definite_path:
        return _unresolved("unresolved_path")
    nodes = {node.candidate_id: node for node in graph.nodes}
    labels = [_unique_node_label(graph, nodes[candidate_id]) for candidate_id in definite_path]
    if any(label is None for label in labels):
        return _unresolved("ambiguous_path_label")
    return _prediction(labels)


def _ordered_public_edge(
    graph: CandidateGraph, source: CandidateNode, target: CandidateNode
) -> tuple[CandidateEdge | None, AnswerOutcome | None]:
    definite: list[CandidateEdge] = []
    possible: list[CandidateEdge] = []
    for edge in graph.edges:
        if (
            edge.source_candidate_id != source.candidate_id
            or edge.target_candidate_id != target.candidate_id
        ):
            continue
        evidence = _process_edge_evidence(edge)
        if evidence == "definite":
            definite.append(edge)
        elif evidence == "possible":
            possible.append(edge)
    if possible or len(definite) > 1:
        return None, _unresolved("ambiguous_public_connector")
    if not definite:
        return None, _unanswered("connector_not_found")
    return definite[0], None


def _synthetic_object_value(
    graph: CandidateGraph, query: dict[str, str]
) -> AnswerOutcome:
    field = query.get("field")
    if field == "tag":
        if set(query) != {"subject", "field", "subject_name"}:
            return _unsupported()
        node, error = _resolve_reference(graph, query["subject_name"], "name")
        if error is not None:
            return error
        assert node is not None
        if len(node.tags) != 1 or not node.tags[0]:
            return _unanswered("object_tag_not_observed")
        return _prediction(node.tags[0])
    if field == "name":
        if set(query) != {"subject", "field", "subject_tag"}:
            return _unsupported()
        node, error = _resolve_reference(graph, query["subject_tag"], "tag")
        if error is not None:
            return error
        assert node is not None
        if not node.name:
            return _unanswered("object_name_not_observed")
        return _prediction(node.name)
    return _unsupported()


_SYNTHETIC_QUERY_CONTRACTS = {
    "symbol_count": ("simple_counting", "integer"),
    "degree": ("spatial_counting", "integer"),
    "direct_connections": ("spatial_connections", "string_list"),
    "directed_path": ("spatial_connections", "string_list"),
    "object_value": ("value_tag_reading", "text"),
    "line_value": ("value_tag_reading", "text"),
    "flow_direction": ("value_tag_reading", "text"),
}


def answer_synthetic_question(question: PublicQuestion, graph: CandidateGraph) -> AnswerOutcome:
    if not isinstance(question, PublicQuestion) or not isinstance(graph, CandidateGraph):
        return _unsupported("unsupported_public_input")
    subject = question.query.get("subject")
    if subject not in _SYNTHETIC_QUERY_CONTRACTS:
        return _unsupported()
    category, answer_kind = _SYNTHETIC_QUERY_CONTRACTS[subject]
    if question.category != category or question.answer_kind != answer_kind:
        return _unsupported()
    query = question.query
    if subject == "symbol_count":
        if set(query) != {"subject", "kind", "symbol_key"}:
            return _unsupported()
        if query["kind"] not in {"equipment", "valve", "instrument", "off_page_connector"}:
            return _unsupported()
        if query["symbol_key"] not in _SYNTHETIC_SYMBOLS:
            return _unsupported()
        return _count_outcome(
            [
                _synthetic_class_evidence(
                    node, kind=query["kind"], symbol_key=query["symbol_key"]
                )
                for node in graph.nodes
            ]
        )
    if subject in {"degree", "direct_connections"}:
        if set(query) != {"subject", "element_label"}:
            return _unsupported()
        node, error = _resolve_reference(graph, query["element_label"])
        if error is not None:
            return error
        assert node is not None
        if subject == "degree":
            return _synthetic_degree(graph, node)
        return _synthetic_direct_connections(graph, node)
    if subject == "directed_path":
        if set(query) != {"subject", "source_label", "target_label"}:
            return _unsupported()
        source, source_error = _resolve_reference(graph, query["source_label"])
        if source_error is not None:
            return source_error
        target, target_error = _resolve_reference(graph, query["target_label"])
        if target_error is not None:
            return target_error
        assert source is not None and target is not None
        return _synthetic_directed_path(graph, source, target)
    if subject == "object_value":
        return _synthetic_object_value(graph, query)
    if subject == "line_value":
        if set(query) != {"subject", "field", "source_label", "target_label"}:
            return _unsupported()
        if query["field"] not in {"line_number", "nominal_diameter", "medium"}:
            return _unsupported()
    elif set(query) != {"subject", "source_label", "target_label"}:
        return _unsupported()
    source, source_error = _resolve_reference(graph, query["source_label"])
    if source_error is not None:
        return source_error
    target, target_error = _resolve_reference(graph, query["target_label"])
    if target_error is not None:
        return target_error
    assert source is not None and target is not None
    edge, edge_error = _ordered_public_edge(graph, source, target)
    if edge_error is not None:
        return edge_error
    assert edge is not None
    if subject == "line_value":
        value = getattr(edge, query["field"])
        if not value:
            return _unanswered("line_value_not_observed")
        return _prediction(value)
    if edge.flow_direction not in {"forward", "reverse"}:
        return _unresolved("unresolved_flow_direction")
    return _prediction(edge.flow_direction)


def _json_object(payload: bytes, description: str) -> dict[str, Any]:
    def reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key in {description}: {key}")
            result[key] = value
        return result

    try:
        value = json.loads(payload, object_pairs_hook=reject_duplicates)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(f"invalid JSON in {description}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{description} must be a JSON object")
    return value


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _check_source_against_mixed(
    sample: SourceImage,
    record: dict[str, Any],
    *,
    source_root: Path,
) -> None:
    expected_type = "digitize" if sample.variant is None else "synthetic"
    if (
        record["source_type"] != expected_type
        or record["source_id"] != sample.source_id
        or record["source_split"] != sample.source_split
        or record["output_group"] != sample.output_group
        or record["output_name"] != sample.output_name
        or record["variant"] != sample.variant
        or record["source_image"]["sha256"] != sample.image_sha256
    ):
        raise ValueError(f"source/mixed sample identity mismatch: {sample.output_name}")
    source_image = record["source_image"]
    source_annotation = record["source_annotation"]
    if expected_type == "digitize":
        image_path = PurePosixPath(source_image["path"])
        if image_path.name != sample.image_path.name:
            raise ValueError(f"source/mixed image path mismatch: {sample.output_name}")
    elif source_image["path"] != f"{sample.source_id}/raster/{sample.variant}.png":
        raise ValueError(f"source/mixed image path mismatch: {sample.output_name}")
    annotation_path = source_root / Path(*PurePosixPath(source_annotation["path"]).parts)
    payload = annotation_path.read_bytes()
    if (
        len(payload) != source_annotation["bytes"]
        or _sha256(payload) != source_annotation["sha256"]
    ):
        raise ValueError(f"source/mixed annotation identity mismatch: {sample.output_name}")


def _benchmark_source(sample: SourceImage) -> BenchmarkSource:
    if sample.output_group == "external_val":
        sample_key = f"digitize:{sample.source_id}"
    elif sample.output_group == "synthetic_test":
        sample_key = f"synthetic:{sample.source_id}:{sample.variant}"
    else:
        raise ValueError(f"training or model-selection source selected: {sample.output_name}")
    return BenchmarkSource(
        sample_key=sample_key,
        output_name=sample.output_name,
        source_split=sample.source_split,
        output_group=sample.output_group,
        image_path=sample.image_path,
        image_sha256=sample.image_sha256,
        variant=sample.variant,
        source_sample_id=sample.source_id,
    )


def load_benchmark_sources(
    mixed_root: Path,
    digitize_root: Path,
    synthetic_root: Path,
    *,
    expected_detector_manifest_sha256: str,
    expected_synthetic_manifest_sha256: str,
) -> BenchmarkSources:
    mixed_root = Path(mixed_root)
    digitize_root = Path(digitize_root)
    synthetic_root = Path(synthetic_root)
    report = verify_pid_detector_dataset(mixed_root)
    if report.manifest_sha256 != expected_detector_manifest_sha256:
        raise ValueError("detector dataset manifest SHA-256 mismatch")
    manifest = _json_object((mixed_root / "manifest.json").read_bytes(), "detector manifest")
    source_pins = manifest["sources"]
    if source_pins["synthetic"]["root_manifest_sha256"] != expected_synthetic_manifest_sha256:
        raise ValueError("synthetic root manifest SHA-256 mismatch")
    class_map = load_detection_class_map(mixed_root / "class-map.json")
    digitize = load_digitize_sources(
        digitize_root,
        class_map,
        expected_data_yaml_sha256=source_pins["digitize"]["data_yaml_sha256"],
    )
    synthetic = load_synthetic_sources(
        synthetic_root,
        class_map,
        expected_manifest_sha256=expected_synthetic_manifest_sha256,
    )
    all_sources = [*digitize, *synthetic]
    assert_source_isolation(all_sources)
    records = {
        (record["output_group"], record["output_name"]): record
        for record in manifest["samples"]
    }
    if len(records) != len(manifest["samples"]) or set(records) != {
        (sample.output_group, sample.output_name) for sample in all_sources
    }:
        raise ValueError("source and mixed sample inventories differ")
    for sample in all_sources:
        record = records[(sample.output_group, sample.output_name)]
        source_root = digitize_root if sample.variant is None else synthetic_root
        _check_source_against_mixed(sample, record, source_root=source_root)
    external = tuple(
        _benchmark_source(sample) for sample in digitize if sample.output_group == "external_val"
    )
    synthetic_test = tuple(
        _benchmark_source(sample)
        for sample in synthetic
        if sample.output_group == "synthetic_test"
    )
    return BenchmarkSources(
        external_validation=external,
        synthetic_test=synthetic_test,
        detector_manifest_sha256=report.manifest_sha256,
        synthetic_manifest_sha256=expected_synthetic_manifest_sha256,
    )


def _csv_integer(value: Any, description: str) -> int:
    if not isinstance(value, str) or not value.isascii() or not value.isdigit():
        raise ValueError(f"{description} must be a non-negative decimal integer")
    return int(value)


def _external_query(category: ExternalCategory, row: dict[str, str]) -> dict[str, int | str]:
    if category == "simple_counting":
        return {"symbol_class": _csv_integer(row["Symbol_Class"], "Symbol_Class")}
    if category == "spatial_counting":
        return {
            "symbol_xx": _csv_integer(row["Symbol_XX"], "Symbol_XX"),
            "symbol_yy": _csv_integer(row["Symbol_YY"], "Symbol_YY"),
        }
    if category == "spatial_connections":
        return {
            "symbol_xx": _csv_integer(row["Symbol_XX"], "Symbol_XX"),
            "symbol_yy": _csv_integer(row["Symbol_YY"], "Symbol_YY"),
            "symbol_zz": _csv_integer(row["Symbol_ZZ"], "Symbol_ZZ"),
        }
    prefix = row["Prefix"]
    if not prefix:
        raise ValueError("Value Prefix must be non-empty")
    return {
        "symbol_class": _csv_integer(row["Symbol_Class"], "Symbol_Class"),
        "prefix": prefix,
    }


def _external_ground_truth(
    category: ExternalCategory, raw: str, location: str
) -> tuple[int | bool | list[str], str | None]:
    if category in {"simple_counting", "spatial_counting"}:
        return _csv_integer(raw, f"GT at {location}"), None
    if category == "spatial_connections":
        if raw not in {"True", "False"}:
            raise ValueError(f"Spatial Connections GT must be True or False: {location}")
        return raw == "True", None
    if raw == "":
        return [], BlankValuePolicy
    try:
        value = ast.literal_eval(raw)
    except (SyntaxError, ValueError) as exc:
        raise ValueError(f"invalid Value GT list: {location}") from exc
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ValueError(f"Value GT must be a list of strings: {location}")
    return value, None


def load_external_questions(
    pidqa_root: Path, selected_sheet_ids: set[int]
) -> list[ExternalQuestion]:
    pidqa_root = Path(pidqa_root)
    if any(type(sheet_id) is not int or sheet_id < 0 for sheet_id in selected_sheet_ids):
        raise ValueError("selected sheet IDs must be non-negative integers")
    questions = []
    for category, (directory, filename) in _EXTERNAL_FILES.items():
        path = pidqa_root / directory / filename
        payload = path.read_bytes()
        if _sha256(payload) != _EXTERNAL_CSV_SHA256[category]:
            raise ValueError(f"PIDQA {category} CSV SHA-256 mismatch")
        try:
            text = payload.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError(f"PIDQA {category} CSV is not UTF-8") from exc
        reader = csv.DictReader(io.StringIO(text, newline=""))
        if reader.fieldnames != _EXTERNAL_HEADERS[category]:
            raise ValueError(f"PIDQA {category} CSV schema mismatch")
        selected_counts = Counter()
        for csv_row_number, row in enumerate(reader, start=2):
            location = f"{path}:{csv_row_number}"
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"malformed PIDQA CSV row: {location}")
            sheet_id = _csv_integer(row["P&ID_number"], f"P&ID_number at {location}")
            if row["Type"] != _EXTERNAL_TYPES[category]:
                raise ValueError(f"PIDQA row Type mismatch: {location}")
            q_id = _csv_integer(row["Q_id"], f"Q_id at {location}")
            if sheet_id not in selected_sheet_ids:
                continue
            ground_truth, blank_policy = _external_ground_truth(
                category, row["GT"], location
            )
            question = ExternalQuestion(
                category=category,
                sheet_id=sheet_id,
                csv_row_number=csv_row_number,
                q_id=q_id,
                question=row["Question"],
                query=_external_query(category, row),
                ground_truth=ground_truth,
                cypher=row["Cypher"],
                blank_value_policy=blank_policy,
            )
            questions.append(question)
            selected_counts[sheet_id] += 1
        for sheet_id in sorted(selected_sheet_ids):
            if selected_counts[sheet_id] != 32:
                raise ValueError(
                    f"PIDQA {category} sheet {sheet_id} must contain exactly 32 rows"
                )
    questions.sort(
        key=lambda question: (
            _CATEGORY_ORDER[question.category],
            question.sheet_id,
            question.csv_row_number,
        )
    )
    return questions


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def _manifest_file(
    source_root: Path,
    sample_id: str,
    manifest: dict[str, Any],
    relative: str,
) -> bytes:
    records = [record for record in manifest["files"] if record.get("path") == relative]
    if len(records) != 1:
        raise ValueError(f"missing or duplicate synthetic file record: {sample_id}/{relative}")
    record = records[0]
    path = source_root / sample_id / Path(*PurePosixPath(relative).parts)
    payload = path.read_bytes()
    if len(payload) != record.get("bytes") or _sha256(payload) != record.get("sha256"):
        raise ValueError(f"synthetic file hash or size mismatch: {sample_id}/{relative}")
    return payload


def _quiz_digest_payload(quiz: PidqaQuiz) -> dict[str, Any]:
    return {
        "schema": PIDQA_SCHEMA,
        "version": PIDQA_VERSION,
        "document_id": quiz.document_id,
        "revision": quiz.revision,
        "questions": [question.model_dump(mode="json") for question in quiz.questions],
    }


def _public_label_compiler(document: Document, graph: EngineeringGraph):
    visible_ids = {element.id for element in visible_elements(document)}
    annotations = _annotations(document, visible_ids)
    objects = [
        obj for obj in graph.objects if obj.primary_element_id in visible_ids
    ]
    by_element = {obj.primary_element_id: obj for obj in objects}
    by_engineering = {obj.engineering_id: obj for obj in objects}
    labels = {obj.engineering_id: _object_label(obj, annotations) for obj in objects}
    label_counts = Counter(label for label in labels.values() if label)
    names = {obj.engineering_id: _display_name(obj, annotations) for obj in objects}
    name_counts = Counter(name for name in names.values() if name)
    tag_counts = Counter(obj.tag for obj in objects if obj.tag)

    def element_label(element_id: str) -> str:
        obj = by_element.get(element_id)
        if obj is None:
            raise ValueError(f"cannot compile hidden or unknown element reference: {element_id}")
        label = labels[obj.engineering_id]
        if not label or label_counts[label] != 1:
            raise ValueError(f"element reference has no unique visible label: {element_id}")
        return label

    visible_process_edges = [
        edge
        for edge in graph.edges
        if edge.edge_class == "process" and edge.connector_id in visible_ids
    ]

    def visible_connection_labels(edge) -> tuple[str, str] | None:
        source = by_engineering.get(edge.source_engineering_id)
        target = by_engineering.get(edge.target_engineering_id)
        if source is None or target is None:
            return None
        source_label = labels[source.engineering_id]
        target_label = labels[target.engineering_id]
        if (
            not source_label
            or not target_label
            or label_counts[source_label] != 1
            or label_counts[target_label] != 1
        ):
            return None
        return source_label, target_label

    public_connection_counts = Counter(
        pair
        for edge in visible_process_edges
        if (pair := visible_connection_labels(edge)) is not None
    )

    def connection_labels(connector_id: str) -> tuple[str, str]:
        matches = [edge for edge in visible_process_edges if edge.connector_id == connector_id]
        if len(matches) != 1:
            raise ValueError(f"connector reference is missing or ambiguous: {connector_id}")
        pair = visible_connection_labels(matches[0])
        if pair is None:
            raise ValueError(f"connector has a hidden or ambiguous endpoint: {connector_id}")
        if public_connection_counts[pair] != 1:
            raise ValueError(f"ambiguous public connector reference: {pair}")
        return pair

    def compile_query(question) -> dict[str, str]:
        query = question.query
        subject = query.get("subject")
        if subject == "symbol_count":
            if set(query) != {"subject", "kind", "symbol_key"}:
                raise ValueError("invalid symbol_count query")
            return dict(query)
        if subject in {"degree", "direct_connections"}:
            if set(query) != {"subject", "element_id"}:
                raise ValueError(f"invalid {subject} query")
            return {"subject": subject, "element_label": element_label(query["element_id"])}
        if subject == "directed_path":
            if set(query) != {"subject", "source_element_id", "target_element_id"}:
                raise ValueError("invalid directed_path query")
            return {
                "subject": subject,
                "source_label": element_label(query["source_element_id"]),
                "target_label": element_label(query["target_element_id"]),
            }
        if subject == "object_value":
            obj = by_element.get(query.get("element_id"))
            field = query.get("field")
            if obj is None:
                raise ValueError("object_value references an unknown object")
            if field == "tag":
                if set(query) != {"subject", "element_id", "field", "subject_name"}:
                    raise ValueError("invalid object tag query")
                name = names[obj.engineering_id]
                if not name or name != query["subject_name"] or name_counts[name] != 1:
                    raise ValueError("object tag query has no unique visible name")
                return {"subject": subject, "field": field, "subject_name": name}
            if field == "name":
                expected = {
                    "subject",
                    "element_id",
                    "field",
                    "subject_tag",
                    "name_line_count",
                    "name_character_count",
                }
                if set(query) != expected:
                    raise ValueError("invalid object name query")
                if not obj.tag or obj.tag != query["subject_tag"] or tag_counts[obj.tag] != 1:
                    raise ValueError("object name query has no unique visible tag")
                return {"subject": subject, "field": field, "subject_tag": obj.tag}
            raise ValueError(f"unsupported object_value field: {field}")
        if subject in {"line_value", "flow_direction"}:
            expected = {"subject", "connector_id"}
            if subject == "line_value":
                expected.add("field")
            if set(query) != expected:
                raise ValueError(f"invalid {subject} query")
            source_label, target_label = connection_labels(query["connector_id"])
            compiled = {
                "subject": subject,
                "source_label": source_label,
                "target_label": target_label,
            }
            if subject == "line_value":
                compiled["field"] = query["field"]
            return compiled
        raise ValueError(f"unsupported synthetic query subject: {subject}")

    return compile_query


def _public_question_id(
    *, category: str, prompt: str, answer_kind: str, query: dict[str, str]
) -> str:
    payload = {
        "category": category,
        "prompt": prompt,
        "answer_kind": answer_kind,
        "query": query,
    }
    return "pidqa_public_" + _digest(payload)[:32]


def _compile_public_quiz(questions, compile_query):
    compiled = []
    public_identities = set()
    for question in questions:
        public_query = compile_query(question)
        public_question_id = _public_question_id(
            category=question.category,
            prompt=question.prompt,
            answer_kind=question.answer_kind,
            query=public_query,
        )
        if public_question_id in public_identities:
            raise ValueError("duplicate public question identity within sample")
        public_identities.add(public_question_id)
        compiled.append((question, public_query, public_question_id))
    return compiled


def _load_synthetic_evaluation_data(
    source_root: Path, selected_sources: list[BenchmarkSource]
) -> tuple[
    list[SyntheticEvaluationQuestion],
    dict[str, tuple[Document, EngineeringGraph, dict[str, Any]]],
]:
    source_root = Path(source_root)
    if not selected_sources or any(not isinstance(item, BenchmarkSource) for item in selected_sources):
        raise ValueError("selected synthetic sources must be BenchmarkSource instances")
    if any(item.output_group != "synthetic_test" for item in selected_sources):
        raise ValueError("synthetic QA selection contains a non-test source")
    by_source: dict[str, dict[str, BenchmarkSource]] = {}
    for source in selected_sources:
        variants = by_source.setdefault(source.source_sample_id, {})
        if source.variant in variants:
            raise ValueError(f"duplicate selected synthetic variant: {source.sample_key}")
        variants[source.variant] = source
    if any(set(variants) != set(SYNTHETIC_VARIANTS) for variants in by_source.values()):
        raise ValueError("each selected synthetic source must include all eight variants")
    root_manifest = _json_object(
        (source_root / "manifest.json").read_bytes(), "synthetic root manifest"
    )
    if root_manifest.get("schema") != "pid-agent.multimodal-corpus/1":
        raise ValueError("unsupported synthetic corpus schema")
    declarations = root_manifest.get("samples")
    if not isinstance(declarations, list):
        raise ValueError("synthetic root manifest samples must be a list")
    evaluation_questions = []
    source_facts = {}
    for sample_id in sorted(by_source):
        matches = [item for item in declarations if item.get("sample_id") == sample_id]
        if len(matches) != 1:
            raise ValueError(f"missing or duplicate synthetic declaration: {sample_id}")
        declaration = matches[0]
        sample_manifest = _json_object(
            (source_root / sample_id / "manifest.json").read_bytes(),
            f"{sample_id}/manifest.json",
        )
        if sample_manifest != declaration or declaration.get("split") != "test":
            raise ValueError(f"synthetic declaration drift or cross-split QA: {sample_id}")
        document = Document.model_validate(
            _json_object(
                _manifest_file(source_root, sample_id, declaration, "semantic/document.json"),
                f"{sample_id}/semantic/document.json",
            )
        )
        graph_payload = _json_object(
            _manifest_file(source_root, sample_id, declaration, "semantic/graph.json"),
            f"{sample_id}/semantic/graph.json",
        )
        if "schema_name" in graph_payload and "schema" not in graph_payload:
            graph_payload["schema"] = graph_payload.pop("schema_name")
        graph = EngineeringGraph.model_validate(graph_payload)
        quiz_bytes = _manifest_file(source_root, sample_id, declaration, "qa/questions.json")
        quiz = PidqaQuiz.model_validate(_json_object(quiz_bytes, f"{sample_id}/qa/questions.json"))
        if (
            quiz.document_id != document.id
            or quiz.revision != document.revision
            or graph.document_id != document.id
            or graph.revision != document.revision
            or graph.content_hash != document_content_hash(document)
        ):
            raise ValueError(f"synthetic quiz/document identity mismatch: {sample_id}")
        if quiz.quiz_digest != _digest(_quiz_digest_payload(quiz)):
            raise ValueError(f"synthetic quiz digest mismatch: {sample_id}")
        if declaration.get("qa_count") != len(quiz.questions):
            raise ValueError(f"synthetic quiz count mismatch: {sample_id}")
        qa_content = {
            key: value
            for key, value in quiz.model_dump(mode="json", by_alias=True).items()
            if key not in {"document_id", "revision", "quiz_digest"}
        }
        if declaration.get("qa_content_digest") != _sha256(_json_bytes(qa_content)):
            raise ValueError(f"synthetic QA content digest mismatch: {sample_id}")
        source_facts[sample_id] = (document, graph, declaration)
        expected_questions = _balanced_questions(
            generate_pidqa_quiz(document, graph).questions, 50
        )
        if not 30 <= len(quiz.questions) <= 50 or [
            question.model_dump(mode="json") for question in quiz.questions
        ] != [question.model_dump(mode="json") for question in expected_questions]:
            raise ValueError(f"delivered quiz is not the balanced source quiz: {sample_id}")
        compile_query = _public_label_compiler(document, graph)
        compiled_questions = _compile_public_quiz(quiz.questions, compile_query)
        for variant in SYNTHETIC_VARIANTS:
            source = by_source[sample_id][variant]
            expected_path = source_root / sample_id / "raster" / f"{variant}.png"
            if source.image_path.resolve() != expected_path.resolve():
                raise ValueError(f"synthetic selected image path mismatch: {source.sample_key}")
            image_bytes = _manifest_file(
                source_root, sample_id, declaration, f"raster/{variant}.png"
            )
            if _sha256(image_bytes) != source.image_sha256:
                raise ValueError(f"synthetic selected image SHA-256 mismatch: {source.sample_key}")
            for question_index, (question, public_query, public_question_id) in enumerate(
                compiled_questions
            ):
                public = PublicQuestion(
                    sample_key=source.sample_key,
                    output_name=source.output_name,
                    source_sample_id=source.source_sample_id,
                    variant=source.variant,
                    question_index=question_index,
                    question_id=public_question_id,
                    category=question.category,
                    prompt=question.prompt,
                    answer_kind=question.answer_kind,
                    query=public_query,
                )
                evaluation_questions.append(
                    SyntheticEvaluationQuestion(
                        public=public,
                        expected=json.loads(question.ground_truth_json),
                    )
                )
    return evaluation_questions, source_facts


def load_synthetic_evaluation_questions(
    source_root: Path, selected_sources: list[BenchmarkSource]
) -> list[SyntheticEvaluationQuestion]:
    questions, _ = _load_synthetic_evaluation_data(source_root, selected_sources)
    return questions


def load_synthetic_questions(
    source_root: Path, selected_sources: list[BenchmarkSource]
) -> list[PublicQuestion]:
    return [
        question.public
        for question in load_synthetic_evaluation_questions(source_root, selected_sources)
    ]



class SelectionCount(_StrictModel):
    source_count: StrictInt = Field(ge=0)
    raster_count: StrictInt = Field(ge=0)
    question_count: StrictInt = Field(ge=0)


class SelectionReport(_StrictModel):
    profile: Literal["real_frozen", "hermetic_fixture"]
    external_validation: SelectionCount
    synthetic_test: SelectionCount


class MetricReport(_StrictModel):
    status: Literal["measured", "not_measured"]
    reason_code: StrictStr | None = None
    reason: StrictStr | None = None
    result: dict[str, Any] | None = None

    def model_post_init(self, __context: Any) -> None:
        if self.status == "measured":
            if self.result is None or self.reason_code is not None or self.reason is not None:
                raise ValueError("measured metrics require a result and no unavailable reason")
        elif self.result is not None or not self.reason_code or not self.reason:
            raise ValueError("not_measured metrics require an explicit reason and no result")


class TrivialBaselineReport(_StrictModel):
    correct: StrictInt = Field(ge=0)
    support: StrictInt = Field(ge=0)
    accuracy: float = Field(ge=0.0, le=1.0)


class QACategoryReport(_StrictModel):
    support: StrictInt = Field(ge=0)
    correct: StrictInt = Field(ge=0)
    accuracy: float = Field(ge=0.0, le=1.0)
    resolved_answer_coverage: float = Field(ge=0.0, le=1.0)
    status_counts: dict[str, StrictInt]


class QADomainReport(_StrictModel):
    support: StrictInt = Field(ge=0)
    correct: StrictInt = Field(ge=0)
    accuracy: float = Field(ge=0.0, le=1.0)
    resolved_answer_coverage: float = Field(ge=0.0, le=1.0)
    status_counts: dict[str, StrictInt]
    by_category: dict[str, QACategoryReport]
    trivial_baselines: dict[str, dict[str, TrivialBaselineReport]]
    blank_value_policy: StrictStr | None = None
    blank_value_count: StrictInt = Field(default=0, ge=0)
    nonblank_empty_value_count: StrictInt = Field(default=0, ge=0)
    butterfly_affected_questions: StrictInt = Field(default=0, ge=0)


class FailureExample(_StrictModel):
    kind: Literal["qa", "symbol", "packet"]
    sample_key: StrictStr
    output_name: StrictStr
    category: StrictStr | None = None
    question_id: StrictStr | None = None
    status: StrictStr | None = None
    reason_code: StrictStr | None = None
    issue_codes: tuple[StrictStr, ...] = ()


class BenchmarkSliceReport(_StrictModel):
    sample_count: StrictInt = Field(ge=0)
    support_counts: dict[str, StrictInt]
    metrics: dict[str, MetricReport]
    qa: QADomainReport


class RasterDomainReport(BenchmarkSliceReport):
    source_count: StrictInt = Field(ge=0)
    ambiguity_counts: dict[str, StrictInt]
    by_variant: dict[str, BenchmarkSliceReport]
    by_family: dict[str, BenchmarkSliceReport]
    exact_symbol_support: dict[str, StrictInt]
    failure_examples: tuple[FailureExample, ...]


class RasterBenchmarkSampleReport(_StrictModel):
    sample_key: StrictStr
    output_name: StrictStr
    domain: Literal["external_validation", "synthetic_test"]
    family: StrictStr | None = None
    variant: StrictStr | None = None
    source_sha256: StrictStr = Field(pattern=_SHA256_PATTERN)
    image_sha256: StrictStr = Field(pattern=_SHA256_PATTERN)
    prediction_sha256: StrictStr = Field(pattern=_SHA256_PATTERN)
    candidate_graph_sha256: StrictStr = Field(pattern=_SHA256_PATTERN)
    candidate_node_count: StrictInt = Field(ge=0)
    candidate_edge_count: StrictInt = Field(ge=0)
    packet_issue_codes: dict[str, StrictInt]
    qa_status_counts: dict[str, StrictInt]
    symbol_counts: dict[str, StrictInt]


class QuestionOutcomeReport(_StrictModel):
    domain: Literal["external_validation", "synthetic_test"]
    sample_key: StrictStr
    output_name: StrictStr
    category: ExternalCategory
    question_id: StrictStr
    question_index: StrictInt | None = Field(default=None, ge=0)
    sheet_id: StrictInt | None = Field(default=None, ge=0)
    csv_row_number: StrictInt | None = Field(default=None, ge=2)
    q_id: StrictInt | None = Field(default=None, ge=0)
    status: AnswerStatus
    predicted: Any = None
    expected: Any = None
    reason_code: StrictStr = Field(min_length=1)
    outcome_sha256: StrictStr = Field(pattern=_SHA256_PATTERN)


class RasterBenchmarkReport(_StrictModel):
    schema_: Literal[RASTER_BENCHMARK_SCHEMA] = Field(alias="schema")
    usage_scope: Literal["research_only"] = "research_only"
    source_identities: dict[str, Any]
    prediction_identity: dict[str, Any]
    checkpoint_identity: dict[str, StrictStr]
    plugin_identities: dict[str, Any]
    calibration: MetricReport
    selection: SelectionReport
    domains: dict[Literal["external_validation", "synthetic_test"], RasterDomainReport]
    samples: tuple[RasterBenchmarkSampleReport, ...]
    question_outcomes: tuple[QuestionOutcomeReport, ...]
    limitations: tuple[StrictStr, ...]

    @property
    def schema(self) -> str:
        return self.schema_

    def model_post_init(self, __context: Any) -> None:
        if set(self.domains) != {"external_validation", "synthetic_test"}:
            raise ValueError("benchmark report requires separate external and synthetic domains")


@dataclass(frozen=True)
class VerifiedPredictionBundle:
    bundle_sha256: str
    source_index_sha256: str
    dataset_manifest_sha256: str
    class_map_sha256: str
    registry_fingerprint: str
    prediction_count: int
    group_counts: dict[str, int]
    identity: RasterPredictionIdentity
    predictions: tuple[RasterPredictionEntry, ...]
    records: dict[str, dict[str, Any]]
    class_map: Any


def _compact_json_bytes(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _selected_id_sha256(values: list[int] | list[str]) -> str:
    return hashlib.sha256(_compact_json_bytes(sorted(values))).hexdigest()


def _selection_counts(
    sources: BenchmarkSources,
    external_questions: list[ExternalQuestion],
    synthetic_questions: list[SyntheticEvaluationQuestion],
) -> tuple[SelectionCount, SelectionCount]:
    synthetic_source_ids = {source.source_sample_id for source in sources.synthetic_test}
    return (
        SelectionCount(
            source_count=len(sources.external_validation),
            raster_count=len(sources.external_validation),
            question_count=len(external_questions),
        ),
        SelectionCount(
            source_count=len(synthetic_source_ids),
            raster_count=len(sources.synthetic_test),
            question_count=len(synthetic_questions),
        ),
    )


def validate_real_source_selection(
    sources: BenchmarkSources,
    external_questions: list[ExternalQuestion],
    synthetic_questions: list[SyntheticEvaluationQuestion],
) -> None:
    external, synthetic = _selection_counts(sources, external_questions, synthetic_questions)
    actual_external = external.model_dump(mode="json")
    actual_synthetic = synthetic.model_dump(mode="json")
    expected_external = {
        "source_count": _REAL_EXTERNAL_COUNTS["sources"],
        "raster_count": _REAL_EXTERNAL_COUNTS["rasters"],
        "question_count": _REAL_EXTERNAL_COUNTS["questions"],
    }
    expected_synthetic = {
        "source_count": _REAL_SYNTHETIC_COUNTS["sources"],
        "raster_count": _REAL_SYNTHETIC_COUNTS["rasters"],
        "question_count": _REAL_SYNTHETIC_COUNTS["questions"],
    }
    if actual_external != expected_external or actual_synthetic != expected_synthetic:
        raise ValueError(
            "real source selection requires external 100/100/12800 and synthetic 100/800/40000"
        )
    external_categories = Counter(question.category for question in external_questions)
    if external_categories != {category: 3200 for category in _CATEGORY_ORDER}:
        raise ValueError("real source selection requires 3200 questions per external category")
    external_hash = _selected_id_sha256(sorted(sources.external_sheet_ids))
    synthetic_hash = _selected_id_sha256(
        sorted({source.source_sample_id for source in sources.synthetic_test})
    )
    if external_hash != EXTERNAL_SELECTED_IDS_SHA256:
        raise ValueError("real source selection external selected-ID SHA-256 mismatch")
    if synthetic_hash != SYNTHETIC_SELECTED_IDS_SHA256:
        raise ValueError("real source selection synthetic selected-ID SHA-256 mismatch")
    by_source_variant = Counter(
        (question.public.source_sample_id, question.public.variant)
        for question in synthetic_questions
    )
    if len(by_source_variant) != 800 or set(by_source_variant.values()) != {50}:
        raise ValueError("real source selection requires 50 QA evaluations per synthetic raster")


def _selected_manifest_records(
    mixed_root: Path, sources: BenchmarkSources
) -> dict[str, dict[str, Any]]:
    manifest = _json_object((mixed_root / "manifest.json").read_bytes(), "detector manifest")
    expected_sources = [*sources.external_validation, *sources.synthetic_test]
    expected_names = {source.output_name for source in expected_sources}
    records = {
        record["output_name"]: record
        for record in manifest["samples"]
        if record.get("output_name") in expected_names
    }
    if set(records) != expected_names:
        raise ValueError("selected source coverage is missing or duplicated in detector manifest")
    return records


def _source_index_payload(
    sources: BenchmarkSources,
    records: dict[str, dict[str, Any]],
    *,
    class_map_sha256: str,
    registry_fingerprint: str,
) -> dict[str, Any]:
    selected = sorted(
        [*sources.external_validation, *sources.synthetic_test],
        key=lambda source: (source.output_group, source.output_name),
    )
    group_counts = dict(Counter(source.output_group for source in selected))
    samples = []
    for source in selected:
        record = records[source.output_name]
        samples.append(
            {
                "output_name": source.output_name,
                "source_split": source.source_split,
                "source_group": source.output_group,
                "family": record["family"],
                "variant": source.variant,
                "source_sha256": source.image_sha256,
                "image_sha256": record["output_image"]["sha256"],
                "image_path": record["output_image"]["path"],
            }
        )
    return {
        "schema": PREDICTION_SOURCE_INDEX_SCHEMA,
        "usage_scope": "research_only",
        "dataset_manifest_sha256": sources.detector_manifest_sha256,
        "class_map_sha256": class_map_sha256,
        "registry_fingerprint": registry_fingerprint,
        "group_counts": group_counts,
        "samples": samples,
    }


def _validate_prediction_input(predictions: Path) -> None:
    if predictions.is_symlink():
        raise ValueError("prediction input must not be a symlink")


def verify_prediction_bundle(
    *,
    predictions: Path,
    sources: BenchmarkSources,
    mixed_root: Path,
) -> VerifiedPredictionBundle:
    predictions = Path(predictions)
    mixed_root = Path(mixed_root)
    _validate_prediction_input(predictions)
    bundle_bytes = predictions.read_bytes()
    raw = _json_object(bundle_bytes, "raster prediction bundle")
    required_fields = {
        "schema",
        "usage_scope",
        "source_index_sha256",
        "dataset_manifest_sha256",
        "class_map_sha256",
        "registry_fingerprint",
        "prediction_count",
        "group_counts",
        "identity",
        "predictions",
    }
    if set(raw) != required_fields:
        raise ValueError("raster prediction bundle schema fields are missing or extra")
    if raw["schema"] != PREDICTION_BUNDLE_SCHEMA or raw["usage_scope"] != "research_only":
        raise ValueError("unsupported raster prediction bundle schema or usage scope")
    if not isinstance(raw["predictions"], list):
        raise ValueError("raster prediction bundle predictions must be a list")
    entries = tuple(
        RasterPredictionEntry.model_validate(entry) for entry in raw["predictions"]
    )
    names = [entry.output_name for entry in entries]
    if len(names) != len(set(names)):
        raise ValueError("duplicate prediction output_name")
    expected_sources = [*sources.external_validation, *sources.synthetic_test]
    expected_names = {source.output_name for source in expected_sources}
    actual_names = set(names)
    if actual_names != expected_names:
        missing = sorted(expected_names - actual_names)
        extra = sorted(actual_names - expected_names)
        raise ValueError(f"prediction coverage has missing={missing} extra={extra}")
    if type(raw["prediction_count"]) is not int or raw["prediction_count"] != len(entries):
        raise ValueError("prediction_count does not match prediction entries")
    actual_group_counts = dict(Counter(entry.source_group for entry in entries))
    if raw["group_counts"] != actual_group_counts:
        raise ValueError("prediction group_counts do not match prediction entries")

    records = _selected_manifest_records(mixed_root, sources)
    class_map_bytes = (mixed_root / "class-map.json").read_bytes()
    class_map_sha256 = _sha256(class_map_bytes)
    class_map = load_detection_class_map(mixed_root / "class-map.json")
    class_map.verify_source_sha256(class_map_sha256)
    identity = RasterPredictionIdentity.model_validate(raw["identity"])
    expected_index = _source_index_payload(
        sources,
        records,
        class_map_sha256=class_map_sha256,
        registry_fingerprint=class_map.registry_fingerprint,
    )
    expected_index_sha256 = _sha256(_json_bytes(expected_index))
    for field_name, expected in (
        ("source_index_sha256", expected_index_sha256),
        ("dataset_manifest_sha256", sources.detector_manifest_sha256),
        ("class_map_sha256", class_map_sha256),
        ("registry_fingerprint", class_map.registry_fingerprint),
    ):
        if raw[field_name] != expected:
            raise ValueError(f"prediction {field_name} does not match the selected source identity")
    if identity.class_map_sha256 != class_map_sha256:
        raise ValueError("prediction identity class_map_sha256 mismatch")
    if identity.registry_fingerprint != class_map.registry_fingerprint:
        raise ValueError("prediction identity registry_fingerprint mismatch")

    by_output_name = {source.output_name: source for source in expected_sources}
    ordered_entries = tuple(sorted(entries, key=lambda entry: (entry.source_group, entry.output_name)))
    for entry in ordered_entries:
        source = by_output_name[entry.output_name]
        record = records[entry.output_name]
        expected_metadata = (
            source.source_split,
            source.output_group,
            record["family"],
            source.variant,
        )
        actual_metadata = (entry.source_split, entry.source_group, entry.family, entry.variant)
        if actual_metadata != expected_metadata:
            raise ValueError(f"prediction source split or metadata mismatch: {entry.output_name}")
        image_bytes = source.image_path.read_bytes()
        actual_image_sha256 = _sha256(image_bytes)
        if (
            actual_image_sha256 != source.image_sha256
            or entry.source_sha256 != source.image_sha256
            or entry.image_sha256 != source.image_sha256
            or record["output_image"]["sha256"] != source.image_sha256
        ):
            raise ValueError(f"stale source or image_sha256 for {entry.output_name}")
        if entry.thresholds != identity.thresholds:
            raise ValueError(f"prediction thresholds mismatch: {entry.output_name}")
        packet = entry.packet
        for field_name, expected in (
            ("checkpoint_sha256", identity.checkpoint_sha256),
            ("checkpoint_model", identity.checkpoint_model),
            ("ocr_engine", identity.ocr_engine),
            ("ocr_version", identity.ocr_version),
            ("registry_fingerprint", identity.registry_fingerprint),
            ("class_map_sha256", identity.class_map_sha256),
            ("extractor_version", identity.extractor_version),
            ("procedure_version", identity.procedure_version),
        ):
            if getattr(packet, field_name) != expected:
                raise ValueError(f"packet {field_name} does not match plugin identity")
        if packet.page != 1:
            raise ValueError("prediction packets must describe raster page 1")
        validate_raster_packet(packet, image_bytes=image_bytes, source_bytes=image_bytes)
    return VerifiedPredictionBundle(
        bundle_sha256=_sha256(bundle_bytes),
        source_index_sha256=expected_index_sha256,
        dataset_manifest_sha256=sources.detector_manifest_sha256,
        class_map_sha256=class_map_sha256,
        registry_fingerprint=class_map.registry_fingerprint,
        prediction_count=len(entries),
        group_counts=actual_group_counts,
        identity=identity,
        predictions=ordered_entries,
        records=records,
        class_map=class_map,
    )



def _point_box(point: tuple[float, float], width: int, height: int) -> PixelBox:
    size = min(1.0, float(width), float(height))
    x = min(max(0.0, point[0] - size / 2), width - size)
    y = min(max(0.0, point[1] - size / 2), height - size)
    return PixelBox(x=x, y=y, width=size, height=size)


def _route_pixel_bounds(route: RasterRoute) -> PixelBox:
    xs = [point[0] for point in route.points]
    ys = [point[1] for point in route.points]
    x0 = min(xs)
    y0 = min(ys)
    return PixelBox(
        x=x0,
        y=y0,
        width=max(1e-6, max(xs) - x0),
        height=max(1e-6, max(ys) - y0),
    )


def _candidate_kinds(class_map: Any, registry: SymbolRegistry) -> dict[str, str | None]:
    mappings: dict[str, list[str]] = {}
    for mapping in class_map.symbol_mappings:
        mappings.setdefault(mapping.class_key, []).append(mapping.symbol_key)
    result = {}
    for class_key, symbol_keys in mappings.items():
        kinds = set()
        for symbol_key in symbol_keys:
            element = SymbolElement(
                id="candidate-kind-probe",
                symbol_key=symbol_key,
                position=Point(x=0, y=0),
                width=1,
                height=1,
            )
            kinds.add(engineering_kind_for_symbol(element, registry))
        result[class_key] = kinds.pop() if len(kinds) == 1 else None
    return result


def _line_observation(text: str) -> tuple[str, str] | None:
    stripped = text.strip()
    if re.fullmatch(r"L-[A-Za-z0-9][A-Za-z0-9-]*", stripped):
        return "line_number", stripped
    diameter = re.fullmatch(r"(?i:DN)\s*([0-9]+(?:\.[0-9]+)?)", stripped)
    if diameter is not None:
        return "nominal_diameter", f"DN{diameter.group(1)}"
    normalized = stripped.casefold().replace("-", "_").replace(" ", "_")
    if normalized in {
        "air",
        "cooling_air",
        "cooling_water",
        "instrument_air",
        "nitrogen",
        "oxygen",
        "process",
        "steam",
        "water",
    }:
        return "medium", normalized
    return None


def _nearest_route(
    point: tuple[float, float], routes: tuple[RasterRoute, ...]
) -> tuple[str, str | None]:
    best_distance = None
    best_ids = []
    for route in routes:
        distance = quantized_point_rect_distance(point, _route_pixel_bounds(route))
        if distance > 24.0:
            continue
        if best_distance is None or distance < best_distance:
            best_distance = distance
            best_ids = [route.observation_id]
        elif distance == best_distance:
            best_ids.append(route.observation_id)
    if len(best_ids) == 1:
        return "unique", best_ids[0]
    return ("ambiguous" if best_ids else "unbound"), None


def _route_distance_to_point(route: RasterRoute, point: tuple[float, float]) -> float | None:
    travelled = 0.0
    tolerance = 1e-6
    for first, second in zip(route.points, route.points[1:], strict=False):
        dx = second[0] - first[0]
        dy = second[1] - first[1]
        if abs(dx) < tolerance:
            on_segment = (
                abs(point[0] - first[0]) <= tolerance
                and min(first[1], second[1]) - tolerance
                <= point[1]
                <= max(first[1], second[1]) + tolerance
            )
            offset = abs(point[1] - first[1])
        elif abs(dy) < tolerance:
            on_segment = (
                abs(point[1] - first[1]) <= tolerance
                and min(first[0], second[0]) - tolerance
                <= point[0]
                <= max(first[0], second[0]) + tolerance
            )
            offset = abs(point[0] - first[0])
        else:
            raise ValueError("candidate routes must be orthogonal")
        if on_segment:
            return travelled + offset
        travelled += abs(dx) + abs(dy)
    return None


def candidate_graph_from_packet(
    packet: RasterExtractionPackage,
    class_map: Any,
    *,
    registry: SymbolRegistry | None = None,
) -> CandidateGraph:
    if not isinstance(packet, RasterExtractionPackage):
        raise ValueError("candidate graph input must be a validated raster packet")
    registry = registry or SymbolRegistry()
    if packet.registry_fingerprint != registry.fingerprint():
        raise ValueError("candidate graph registry fingerprint mismatch")
    class_map.verify_source_sha256(packet.class_map_sha256)
    detections = tuple(sorted(packet.detections, key=lambda item: item.observation_id))
    kinds = _candidate_kinds(class_map, registry)
    host_tags: dict[str, list[str]] = {item.observation_id: [] for item in detections}
    additional_nodes: list[CandidateNode] = []
    routes = tuple(sorted(packet.routes, key=lambda item: item.observation_id))
    line_values: dict[str, dict[str, list[str]]] = {
        route.observation_id: {} for route in routes
    }
    for text in sorted(packet.texts, key=lambda item: item.observation_id):
        line = _line_observation(text.text)
        if line is not None:
            if routes:
                status, route_id = _nearest_route(_text_anchor(text), routes)
                if status == "unique" and route_id is not None:
                    field, value = line
                    line_values[route_id].setdefault(field, []).append(value)
            continue
        match = _BENCHMARK_TAG_PATTERN.match(text.text)
        binding = _nearest_detection(_text_anchor(text), detections)
        if match is not None and binding.status == "unique":
            host_tags[binding.detection_ids[0]].append(match.group(1))
        elif match is not None:
            additional_nodes.append(
                CandidateNode(
                    candidate_id=f"unbound-text:{text.observation_id}",
                    kind="annotation",
                    tags=(match.group(1),),
                    resolution_status="resolved",
                    box=text.box,
                )
            )
    nodes = [
        CandidateNode(
            candidate_id=detection.observation_id,
            canonical_class=detection.class_key,
            exact_symbol_key=None,
            source_class_id=None,
            source_label=None,
            kind=kinds.get(detection.class_key),
            tags=tuple(host_tags[detection.observation_id]),
            name=None,
            resolution_status="resolved",
            box=detection.box,
        )
        for detection in detections
    ]
    nodes.extend(additional_nodes)

    junction_connections = [
        connection
        for connection in packet.connections
        if connection.kind == "t_junction"
    ]
    junction_by_point: dict[tuple[float, float], str] = {}
    junction_routes: dict[tuple[float, float], set[str]] = {}
    for connection in sorted(junction_connections, key=lambda item: item.observation_id):
        point = (connection.point[0], connection.point[1])
        junction_by_point.setdefault(point, f"junction:{connection.observation_id}")
        junction_routes.setdefault(point, set()).update(connection.route_ids)
    invalid_junctions: set[tuple[float, float]] = set()
    for point, candidate_id in sorted(junction_by_point.items()):
        nodes.append(
            CandidateNode(
                candidate_id=candidate_id,
                canonical_class="junction",
                kind="junction",
                resolution_status="resolved",
                box=_point_box(point, packet.width, packet.height),
            )
        )

    directions = _direction_evidence(packet)
    edges: list[CandidateEdge] = []

    def endpoint_node(route: RasterRoute, point: tuple[float, float], suffix: str) -> str:
        binding = _nearest_detection(point, detections)
        if binding.status == "unique":
            return binding.detection_ids[0]
        candidate_id = f"route-endpoint:{route.observation_id}:{suffix}"
        nodes.append(
            CandidateNode(
                candidate_id=candidate_id,
                resolution_status="unresolved",
                box=_point_box(point, packet.width, packet.height),
            )
        )
        return candidate_id

    for route in routes:
        points = sorted(
            point for point, route_ids in junction_routes.items() if route.observation_id in route_ids
        )
        total_length = sum(
            abs(second[0] - first[0]) + abs(second[1] - first[1])
            for first, second in zip(route.points, route.points[1:], strict=False)
        )
        anchors = []
        route_valid = True
        for point in points:
            distance = _route_distance_to_point(route, point)
            if distance is None:
                invalid_junctions.add(point)
                route_valid = False
            else:
                anchors.append((distance, junction_by_point[point]))
        start_junction = next(
            (candidate_id for distance, candidate_id in anchors if distance <= 1e-6), None
        )
        end_junction = next(
            (
                candidate_id
                for distance, candidate_id in anchors
                if distance >= total_length - 1e-6
            ),
            None,
        )
        start_id = start_junction or endpoint_node(route, route.points[0], "start")
        end_id = end_junction or endpoint_node(route, route.points[-1], "end")
        direction = directions.get(route.observation_id)
        direction_status = direction.status if direction is not None else "missing"
        resolution_status = (
            "resolved"
            if route_valid and direction_status not in {"ambiguous", "invalid"}
            else "unresolved"
        )
        values = line_values[route.observation_id]
        if any(len(set(observations)) > 1 for observations in values.values()):
            resolution_status = "unresolved"
        unique_values = {
            field: observations[0]
            for field, observations in values.items()
            if len(set(observations)) == 1
        }
        if not route_valid:
            anchors = []
        intermediate_ids = [
            candidate_id
            for distance, candidate_id in sorted(anchors)
            if 1e-6 < distance < total_length - 1e-6
        ]
        edge_endpoints = [start_id, *intermediate_ids, end_id]
        flow_direction = direction.value if direction_status == "unique" else "unknown"
        for index, (source_id, target_id) in enumerate(
            zip(edge_endpoints, edge_endpoints[1:], strict=False)
        ):
            edges.append(
                CandidateEdge(
                    candidate_id=f"route:{route.observation_id}:segment:{index}",
                    source_candidate_id=source_id,
                    target_candidate_id=target_id,
                    edge_class="unknown",
                    resolution_status=resolution_status,
                    flow_direction=flow_direction,
                    source_port=None,
                    target_port=None,
                    **unique_values,
                )
            )
    if invalid_junctions:
        nodes = [
            node.model_copy(update={"resolution_status": "unresolved"})
            if node.candidate_id in {
                junction_by_point[point] for point in invalid_junctions
            }
            else node
            for node in nodes
        ]
    nodes.sort(key=lambda node: node.candidate_id)
    edges.sort(key=lambda edge: edge.candidate_id)
    return CandidateGraph(nodes=tuple(nodes), edges=tuple(edges))



def score_external_question(
    question: ExternalQuestion, graph: CandidateGraph
) -> AnswerOutcome:
    if not isinstance(question, ExternalQuestion) or not isinstance(graph, CandidateGraph):
        raise ValueError("external scoring requires a private question and candidate graph")
    outcome = answer_external_question(question.public_payload(), graph)
    return outcome.with_expected(
        question.ground_truth,
        sorted_multiset=question.category == "value_tag_reading",
    )


def score_synthetic_question(
    question: SyntheticEvaluationQuestion, graph: CandidateGraph
) -> AnswerOutcome:
    if not isinstance(question, SyntheticEvaluationQuestion) or not isinstance(
        graph, CandidateGraph
    ):
        raise ValueError("synthetic scoring requires a private question and candidate graph")
    outcome = answer_synthetic_question(question.public, graph)
    return outcome.with_expected(question.expected)


def _expected_pixel_box(
    detection: dict[str, Any], *, width: int, height: int
) -> PixelBox:
    return PixelBox(
        x=(detection["x_center"] - detection["width"] / 2) * width,
        y=(detection["y_center"] - detection["height"] / 2) * height,
        width=detection["width"] * width,
        height=detection["height"] * height,
    )


def _reading_metric_samples(
    verified: VerifiedPredictionBundle,
    sources: BenchmarkSources,
    synthetic_root: Path,
    synthetic_facts: dict[str, tuple[Document, EngineeringGraph, dict[str, Any]]],
):
    from .raster_reading_metrics import (
        EdgeTruth,
        GroundTruthBox,
        GroundTruthEdge,
        GroundTruthNode,
        ReadingMetricSample,
        ScoredDetection,
        TagTruth,
    )

    source_by_name = {
        source.output_name: source
        for source in [*sources.external_validation, *sources.synthetic_test]
    }
    samples = []
    graphs = {}
    for entry in verified.predictions:
        source = source_by_name[entry.output_name]
        record = verified.records[entry.output_name]
        packet = entry.packet
        graph = candidate_graph_from_packet(packet, verified.class_map)
        graphs[source.sample_key] = graph
        domain = (
            "external_validation"
            if source.output_group == "external_val"
            else "synthetic_test"
        )
        predictions = tuple(
            ScoredDetection(
                prediction_id=detection.observation_id,
                image_id=entry.output_name,
                class_key=detection.class_key,
                score=detection.score,
                box=detection.box,
            )
            for detection in packet.detections
        )
        ground_truth = []
        truth_nodes = []
        for index, expected in enumerate(record["detections"]):
            element_id = expected.get("element_id")
            truth_id = element_id or f"{entry.output_name}:annotation:{index:06d}"
            box = _expected_pixel_box(expected, width=packet.width, height=packet.height)
            ground_truth.append(
                GroundTruthBox(
                    ground_truth_id=truth_id,
                    image_id=entry.output_name,
                    class_key=expected["class_key"],
                    box=box,
                )
            )
        tag_truth = None
        edge_truth = None
        if domain == "synthetic_test":
            document, engineering_graph, declaration = synthetic_facts[source.source_sample_id]
            objects = {obj.primary_element_id: obj for obj in engineering_graph.objects}
            by_engineering = {obj.engineering_id: obj for obj in engineering_graph.objects}
            for expected in record["detections"]:
                element_id = expected["element_id"]
                obj = objects.get(element_id)
                if obj is None:
                    raise ValueError(f"synthetic COCO element is absent from graph: {element_id}")
                truth_nodes.append(
                    GroundTruthNode(
                        node_id=element_id,
                        canonical_class=expected["class_key"],
                        box=_expected_pixel_box(
                            expected, width=packet.width, height=packet.height
                        ),
                        tags=(obj.tag,) if obj.tag else (),
                    )
                )
            transform = _json_object(
                _manifest_file(
                    synthetic_root,
                    source.source_sample_id,
                    declaration,
                    f"annotations/{source.variant}/transform.json",
                ),
                f"{source.source_sample_id} transform",
            )
            matrix = tuple(transform["matrix"])
            if len(matrix) != 6:
                raise ValueError("synthetic truth transform must contain six matrix values")
            for element in document.elements:
                if element.type != "junction":
                    continue
                box_values = _transform_bbox(
                    ExportBounds(
                        element.position.x - element.radius,
                        element.position.y - element.radius,
                        element.radius * 2,
                        element.radius * 2,
                    ),
                    matrix,
                )
                truth_nodes.append(
                    GroundTruthNode(
                        node_id=element.id,
                        canonical_class="junction",
                        box=PixelBox(
                            x=box_values[0],
                            y=box_values[1],
                            width=box_values[2],
                            height=box_values[3],
                        ),
                        tags=(element.label,) if element.label else (),
                    )
                )
            known_node_ids = {node.node_id for node in truth_nodes}
            truth_edges = []
            for edge in engineering_graph.edges:
                source_object = by_engineering.get(edge.source_engineering_id)
                target_object = by_engineering.get(edge.target_engineering_id)
                if source_object is None or target_object is None:
                    continue
                source_id = source_object.primary_element_id
                target_id = target_object.primary_element_id
                if source_id not in known_node_ids or target_id not in known_node_ids:
                    continue
                truth_edges.append(
                    GroundTruthEdge(
                        edge_id=edge.connector_id,
                        source_node_id=source_id,
                        target_node_id=target_id,
                        edge_class=edge.edge_class,
                        flow_direction=edge.flow_direction,
                        source_port=edge.source_port_id or None,
                        target_port=edge.target_port_id or None,
                    )
                )
            tag_truth = TagTruth(nodes=tuple(truth_nodes))
            edge_truth = EdgeTruth(nodes=tuple(truth_nodes), edges=tuple(truth_edges))
        samples.append(
            ReadingMetricSample(
                sample_id=entry.output_name,
                domain=domain,
                variant=source.variant or "original",
                family=record["family"] or "digitize",
                predictions=predictions,
                ground_truth=tuple(ground_truth),
                candidate_graph=graph,
                tag_truth=tag_truth,
                edge_truth=edge_truth,
            )
        )
    return samples, graphs


def _outcome_report(
    *,
    domain: str,
    sample_key: str,
    output_name: str,
    category: str,
    question_id: str,
    outcome: AnswerOutcome,
    question_index: int | None = None,
    sheet_id: int | None = None,
    csv_row_number: int | None = None,
    q_id: int | None = None,
) -> QuestionOutcomeReport:
    values = {
        "domain": domain,
        "sample_key": sample_key,
        "output_name": output_name,
        "category": category,
        "question_id": question_id,
        "question_index": question_index,
        "sheet_id": sheet_id,
        "csv_row_number": csv_row_number,
        "q_id": q_id,
        "status": outcome.status,
        "predicted": outcome.predicted,
        "expected": outcome.expected,
        "reason_code": outcome.reason_code,
    }
    return QuestionOutcomeReport(
        **values,
        outcome_sha256=_sha256(_compact_json_bytes(values)),
    )


def _score_questions(
    sources: BenchmarkSources,
    external_questions: list[ExternalQuestion],
    synthetic_questions: list[SyntheticEvaluationQuestion],
    graphs: dict[str, CandidateGraph],
) -> list[QuestionOutcomeReport]:
    external_sources = {source.source_sample_id: source for source in sources.external_validation}
    outcomes = []
    for question in external_questions:
        source = external_sources[str(question.sheet_id)]
        outcome = score_external_question(question, graphs[source.sample_key])
        outcomes.append(
            _outcome_report(
                domain="external_validation",
                sample_key=source.sample_key,
                output_name=source.output_name,
                category=question.category,
                question_id=(
                    f"external:{question.category}:{question.sheet_id}:{question.csv_row_number}"
                ),
                outcome=outcome,
                sheet_id=question.sheet_id,
                csv_row_number=question.csv_row_number,
                q_id=question.q_id,
            )
        )
    for question in synthetic_questions:
        public = question.public
        outcome = score_synthetic_question(question, graphs[public.sample_key])
        outcomes.append(
            _outcome_report(
                domain="synthetic_test",
                sample_key=public.sample_key,
                output_name=public.output_name,
                category=public.category,
                question_id=public.question_id,
                question_index=public.question_index,
                outcome=outcome,
            )
        )
    outcomes.sort(
        key=lambda outcome: (
            outcome.domain,
            outcome.sample_key,
            _CATEGORY_ORDER[outcome.category],
            outcome.question_id,
        )
    )
    return outcomes


def _status_counts(outcomes: list[QuestionOutcomeReport]) -> dict[str, int]:
    counts = Counter(outcome.status for outcome in outcomes)
    return {
        status: counts[status]
        for status in ("correct", "incorrect", "unresolved", "unanswered", "unsupported")
    }


def _ratio(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def _qa_category_report(outcomes: list[QuestionOutcomeReport]) -> QACategoryReport:
    statuses = _status_counts(outcomes)
    support = len(outcomes)
    return QACategoryReport(
        support=support,
        correct=statuses["correct"],
        accuracy=_ratio(statuses["correct"], support),
        resolved_answer_coverage=_ratio(
            statuses["correct"] + statuses["incorrect"], support
        ),
        status_counts=statuses,
    )


def _baseline_report(correct: int, support: int) -> TrivialBaselineReport:
    return TrivialBaselineReport(correct=correct, support=support, accuracy=_ratio(correct, support))


def _trivial_baselines(
    outcomes: list[QuestionOutcomeReport], domain: str
) -> dict[str, dict[str, TrivialBaselineReport]]:
    result = {}
    for category in _CATEGORY_ORDER:
        selected = [outcome for outcome in outcomes if outcome.category == category]
        baselines = {}
        if category in {"simple_counting", "spatial_counting"}:
            baselines["zero"] = _baseline_report(
                sum(outcome.expected == 0 for outcome in selected), len(selected)
            )
        elif category == "spatial_connections" and domain == "external_validation":
            for label, value in (("always_false", False), ("always_true", True)):
                baselines[label] = _baseline_report(
                    sum(outcome.expected is value for outcome in selected), len(selected)
                )
        elif category == "spatial_connections" or category == "value_tag_reading":
            baselines["empty_list"] = _baseline_report(
                sum(
                    isinstance(outcome.expected, list) and not outcome.expected
                    for outcome in selected
                ),
                len(selected),
            )
        result[category] = baselines
    return result


def _qa_domain_report(
    outcomes: list[QuestionOutcomeReport],
    *,
    domain: str,
    external_questions: list[ExternalQuestion],
) -> QADomainReport:
    statuses = _status_counts(outcomes)
    support = len(outcomes)
    value_questions = [
        question for question in external_questions if question.category == "value_tag_reading"
    ]
    butterfly_questions = [
        question
        for question in external_questions
        if any(value in {5, 15} for value in question.query.values())
    ]
    return QADomainReport(
        support=support,
        correct=statuses["correct"],
        accuracy=_ratio(statuses["correct"], support),
        resolved_answer_coverage=_ratio(
            statuses["correct"] + statuses["incorrect"], support
        ),
        status_counts=statuses,
        by_category={
            category: _qa_category_report(
                [outcome for outcome in outcomes if outcome.category == category]
            )
            for category in _CATEGORY_ORDER
        },
        trivial_baselines=_trivial_baselines(outcomes, domain),
        blank_value_policy=BlankValuePolicy if domain == "external_validation" else None,
        blank_value_count=sum(
            question.blank_value_policy == BlankValuePolicy for question in value_questions
        ),
        nonblank_empty_value_count=sum(
            question.ground_truth == [] and question.blank_value_policy is None
            for question in value_questions
        ),
        butterfly_affected_questions=len(butterfly_questions),
    )



def _unavailable_metric(reason_code: str, reason: str) -> MetricReport:
    return MetricReport(status="not_measured", reason_code=reason_code, reason=reason)


def _slice_report(
    samples: list[Any],
    outcomes: list[QuestionOutcomeReport],
    *,
    domain: str,
    external_questions: list[ExternalQuestion],
) -> BenchmarkSliceReport:
    from .raster_reading_metrics import aggregate_reading_metrics

    aggregate = aggregate_reading_metrics(samples).overall
    symbol = MetricReport(
        status="measured", result=aggregate.symbol.model_dump(mode="json")
    )
    if domain == "external_validation":
        tag = _unavailable_metric(
            "external_complete_word_truth_unavailable",
            "Complete external word-level OCR truth is unavailable; query-specific Value answers are not corpus-wide Tag OCR F1.",
        )
        topology = _unavailable_metric(
            "external_complete_edge_truth_unavailable",
            "Complete external edge-level topology truth is unavailable; query-specific connection answers are not corpus-wide Topology Edge F1.",
        )
    else:
        if aggregate.tag is None or aggregate.topology is None:
            raise ValueError("synthetic tag and topology truth must be available for every raster")
        tag = MetricReport(status="measured", result=aggregate.tag.model_dump(mode="json"))
        topology = MetricReport(
            status="measured", result=aggregate.topology.model_dump(mode="json")
        )
    sample_ids = {sample.sample_id for sample in samples}
    selected_outcomes = [outcome for outcome in outcomes if outcome.output_name in sample_ids]
    sheet_ids = {outcome.sheet_id for outcome in selected_outcomes if outcome.sheet_id is not None}
    selected_external = [
        question for question in external_questions if question.sheet_id in sheet_ids
    ]
    support_counts = {
        "rasters": len(samples),
        "symbol_ground_truth": aggregate.symbol.support,
        "symbol_predictions": aggregate.symbol.predicted_count,
        "qa_questions": len(selected_outcomes),
        "candidate_nodes": sum(len(sample.candidate_graph.nodes) for sample in samples),
        "candidate_edges": sum(len(sample.candidate_graph.edges) for sample in samples),
    }
    if aggregate.tag is not None:
        support_counts["tag_ground_truth"] = aggregate.tag.support
        support_counts["tag_predictions"] = aggregate.tag.predicted_count
    if aggregate.topology is not None:
        support_counts["topology_ground_truth"] = aggregate.topology.support
        support_counts["topology_predictions"] = aggregate.topology.predicted_count
    return BenchmarkSliceReport(
        sample_count=len(samples),
        support_counts=support_counts,
        metrics={
            "symbol_map_at_50": symbol,
            "tag_ocr_f1": tag,
            "topology_edge_f1": topology,
        },
        qa=_qa_domain_report(
            selected_outcomes, domain=domain, external_questions=selected_external
        ),
    )


def _failure_examples(
    outcomes: list[QuestionOutcomeReport], entries: tuple[RasterPredictionEntry, ...]
) -> tuple[FailureExample, ...]:
    failures = [
        FailureExample(
            kind="qa",
            sample_key=outcome.sample_key,
            output_name=outcome.output_name,
            category=outcome.category,
            question_id=outcome.question_id,
            status=outcome.status,
            reason_code=outcome.reason_code,
        )
        for outcome in outcomes
        if outcome.status != "correct"
    ]
    failures.sort(
        key=lambda example: (
            example.category or "",
            example.status or "",
            example.output_name,
            example.question_id or "",
        )
    )
    selected = failures[:25]
    if len(selected) < 25:
        output_names = {example.output_name for example in selected}
        for entry in entries:
            if entry.output_name in output_names or not entry.packet.issues:
                continue
            selected.append(
                FailureExample(
                    kind="packet",
                    sample_key=(
                        f"digitize:{int(entry.output_name.rsplit('-', 1)[1])}"
                        if entry.source_group == "external_val"
                        else f"synthetic:{entry.output_name.rsplit('-', 1)[0]}:{entry.variant}"
                    ),
                    output_name=entry.output_name,
                    issue_codes=tuple(sorted({issue.code for issue in entry.packet.issues})),
                    reason_code="raster_packet_issues",
                )
            )
            output_names.add(entry.output_name)
            if len(selected) == 25:
                break
    return tuple(selected)


def _candidate_ambiguity_counts(
    graphs: list[CandidateGraph], class_map: Any
) -> dict[str, int]:
    mapping_counts = Counter(mapping.class_key for mapping in class_map.symbol_mappings)
    candidate_nodes = [node for graph in graphs for node in graph.nodes]
    return {
        "exact_symbol_unresolved_candidates": sum(
            node.exact_symbol_key is None and mapping_counts[node.canonical_class] > 1
            for node in candidate_nodes
        ),
        "exact_symbol_observed_candidates": sum(
            node.exact_symbol_key is not None for node in candidate_nodes
        ),
        "butterfly_candidates": sum(
            node.canonical_class == "butterfly_valve" for node in candidate_nodes
        ),
    }


def _domain_report(
    domain: str,
    samples: list[Any],
    outcomes: list[QuestionOutcomeReport],
    external_questions: list[ExternalQuestion],
    sources: BenchmarkSources,
    verified: VerifiedPredictionBundle,
) -> RasterDomainReport:
    selected_sources = (
        sources.external_validation
        if domain == "external_validation"
        else sources.synthetic_test
    )
    overall = _slice_report(
        samples, outcomes, domain=domain, external_questions=external_questions
    )

    def sliced(field_name: str) -> dict[str, BenchmarkSliceReport]:
        keys = sorted({getattr(sample, field_name) for sample in samples})
        return {
            key: _slice_report(
                [sample for sample in samples if getattr(sample, field_name) == key],
                outcomes,
                domain=domain,
                external_questions=external_questions,
            )
            for key in keys
        }

    selected_names = {source.output_name for source in selected_sources}
    exact_symbol_support = Counter(
        detection["exact_symbol_key"]
        for output_name in selected_names
        for detection in verified.records[output_name]["detections"]
        if detection.get("exact_symbol_key") is not None
    )
    entries = tuple(
        entry for entry in verified.predictions if entry.output_name in selected_names
    )
    ambiguity_counts = _candidate_ambiguity_counts(
        [sample.candidate_graph for sample in samples], verified.class_map
    )
    return RasterDomainReport(
        **overall.model_dump(mode="python"),
        source_count=len({source.source_sample_id for source in selected_sources}),
        ambiguity_counts=ambiguity_counts,
        by_variant=sliced("variant"),
        by_family=sliced("family"),
        exact_symbol_support=dict(sorted(exact_symbol_support.items())),
        failure_examples=_failure_examples(outcomes, entries),
    )


def _sample_reports(
    samples: list[Any],
    entries: tuple[RasterPredictionEntry, ...],
    graphs: dict[str, CandidateGraph],
    sources: BenchmarkSources,
    outcomes: list[QuestionOutcomeReport],
) -> tuple[RasterBenchmarkSampleReport, ...]:
    from .raster_reading_metrics import symbol_map_at_50

    source_by_output = {
        source.output_name: source
        for source in [*sources.external_validation, *sources.synthetic_test]
    }
    entry_by_output = {entry.output_name: entry for entry in entries}
    sample_by_output = {sample.sample_id: sample for sample in samples}
    reports = []
    for output_name in sorted(sample_by_output):
        sample = sample_by_output[output_name]
        source = source_by_output[output_name]
        entry = entry_by_output[output_name]
        symbol = symbol_map_at_50(list(sample.predictions), list(sample.ground_truth))
        graph = graphs[source.sample_key]
        selected_outcomes = [
            outcome for outcome in outcomes if outcome.output_name == output_name
        ]
        reports.append(
            RasterBenchmarkSampleReport(
                sample_key=source.sample_key,
                output_name=output_name,
                domain=sample.domain,
                family=sample.family if sample.domain == "synthetic_test" else None,
                variant=sample.variant if sample.domain == "synthetic_test" else None,
                source_sha256=entry.source_sha256,
                image_sha256=entry.image_sha256,
                prediction_sha256=_sha256(
                    _json_bytes(entry.model_dump(mode="json", by_alias=True))
                ),
                candidate_graph_sha256=_sha256(
                    _json_bytes(graph.model_dump(mode="json", by_alias=True))
                ),
                candidate_node_count=len(graph.nodes),
                candidate_edge_count=len(graph.edges),
                packet_issue_codes=dict(
                    sorted(Counter(issue.code for issue in entry.packet.issues).items())
                ),
                qa_status_counts=_status_counts(selected_outcomes),
                symbol_counts={
                    "support": symbol.support,
                    "predicted": symbol.predicted_count,
                    "true_positives": symbol.true_positives,
                    "false_positives": symbol.false_positives,
                    "false_negatives": symbol.false_negatives,
                },
            )
        )
    return tuple(reports)


def _validate_report_destinations(
    json_report: Path | None,
    markdown_report: Path | None,
    *,
    protected_roots: tuple[Path, ...],
) -> None:
    destinations = [path for path in (json_report, markdown_report) if path is not None]
    if len(destinations) == 2 and destinations[0].resolve() == destinations[1].resolve():
        raise ValueError("report destination paths must be distinct")
    for destination in destinations:
        try:
            _validate_prediction_destination(destination, dataset_roots=protected_roots)
        except ValueError as exc:
            raise ValueError(f"unsafe report destination: {exc}") from exc


def raster_benchmark_json_bytes(report: RasterBenchmarkReport) -> bytes:
    if not isinstance(report, RasterBenchmarkReport):
        raise ValueError("canonical JSON requires a RasterBenchmarkReport")
    return _json_bytes(report.model_dump(mode="json", by_alias=True))


def _markdown_text(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return format(value, ".17g")
    return str(value).replace("|", "\\|").replace("\n", "<br>")


def _markdown_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    lines.extend(
        "| " + " | ".join(_markdown_text(value) for value in row) + " |" for row in rows
    )
    return lines


def raster_benchmark_markdown(report: RasterBenchmarkReport) -> str:
    if not isinstance(report, RasterBenchmarkReport):
        raise ValueError("canonical Markdown requires a RasterBenchmarkReport")
    lines = [
        "# Raster Independent Reading Benchmark",
        "",
        f"- Schema: `{report.schema_}`",
        f"- Usage scope: `{report.usage_scope}`",
        f"- Selection profile: `{report.selection.profile}`",
        f"- Prediction bundle SHA-256: `{report.prediction_identity['bundle_sha256']}`",
        f"- Checkpoint SHA-256: `{report.checkpoint_identity['checkpoint_sha256']}`",
        f"- Detector plugin: `{report.plugin_identities['detector_plugin']}`",
        f"- OCR plugin: `{report.plugin_identities['ocr_plugin']}`",
        f"- Calibration: `{report.calibration.status}` (`{report.calibration.reason_code}`)",
        "",
        "## Frozen selection",
        "",
        *_markdown_table(
            ["Domain", "Sources", "Rasters", "Questions"],
            [
                [domain, counts.source_count, counts.raster_count, counts.question_count]
                for domain, counts in (
                    ("external_validation", report.selection.external_validation),
                    ("synthetic_test", report.selection.synthetic_test),
                )
            ],
        ),
        "",
    ]
    for domain, domain_report in report.domains.items():
        lines.extend([f"## {domain}", "", "### Metrics", ""])
        metric_rows = []
        for name, metric in domain_report.metrics.items():
            value = None
            if metric.result is not None:
                value = metric.result.get(
                    "mean_average_precision", metric.result.get("f1")
                )
            metric_rows.append(
                [name, metric.status, value, metric.reason_code, metric.reason]
            )
        lines.extend(
            [
                *_markdown_table(
                    ["Metric", "Status", "Value", "Reason code", "Reason"], metric_rows
                ),
                "",
                "### Ambiguity diagnostics",
                "",
                *_markdown_table(
                    ["Diagnostic", "Count"],
                    sorted(domain_report.ambiguity_counts.items()),
                ),
                "",
                "### PIDQA outcomes",
                "",
                *_markdown_table(
                    ["Category", "Support", "Correct", "Accuracy", "Resolved coverage", "Statuses"],
                    [
                        [
                            category,
                            result.support,
                            result.correct,
                            result.accuracy,
                            result.resolved_answer_coverage,
                            json.dumps(result.status_counts, sort_keys=True, separators=(",", ":")),
                        ]
                        for category, result in domain_report.qa.by_category.items()
                    ],
                ),
                "",
                "### Trivial baselines",
                "",
                *_markdown_table(
                    ["Category", "Baseline", "Correct", "Support", "Accuracy"],
                    [
                        [category, name, baseline.correct, baseline.support, baseline.accuracy]
                        for category, baselines in domain_report.qa.trivial_baselines.items()
                        for name, baseline in baselines.items()
                    ],
                ),
                "",
                "### Per-class symbol support",
                "",
                *_markdown_table(
                    ["Class", "AP", "Support", "Predicted", "TP", "FP", "FN"],
                    [
                        [
                            class_key,
                            result["average_precision"],
                            result["support"],
                            result["predicted_count"],
                            result["true_positives"],
                            result["false_positives"],
                            result["false_negatives"],
                        ]
                        for class_key, result in domain_report.metrics["symbol_map_at_50"]
                        .result["per_class"]
                        .items()
                    ],
                ),
                "",
                "### Variant and family slices",
                "",
                *_markdown_table(
                    ["Slice", "Name", "Rasters", "QA support", "QA accuracy"],
                    [
                        [f"by_{kind}", name, result.sample_count, result.qa.support, result.qa.accuracy]
                        for kind, groups in (
                            ("variant", domain_report.by_variant),
                            ("family", domain_report.by_family),
                        )
                        for name, result in groups.items()
                    ],
                ),
                "",
                "### Failure examples",
                "",
                *_markdown_table(
                    ["Kind", "Sample", "Category", "Question", "Status", "Reason", "Issues"],
                    [
                        [
                            example.kind,
                            example.output_name,
                            example.category,
                            example.question_id,
                            example.status,
                            example.reason_code,
                            ",".join(example.issue_codes),
                        ]
                        for example in domain_report.failure_examples
                    ],
                ),
                "",
            ]
        )
    lines.extend(["## Per-sample identities and statuses", ""])
    lines.extend(
        _markdown_table(
            ["Sample", "Image SHA-256", "Prediction SHA-256", "Candidate graph SHA-256", "QA statuses", "Symbol TP/FP/FN"],
            [
                [
                    sample.output_name,
                    sample.image_sha256,
                    sample.prediction_sha256,
                    sample.candidate_graph_sha256,
                    json.dumps(sample.qa_status_counts, sort_keys=True, separators=(",", ":")),
                    "/".join(
                        str(sample.symbol_counts[key])
                        for key in ("true_positives", "false_positives", "false_negatives")
                    ),
                ]
                for sample in report.samples
            ],
        )
    )
    lines.extend(["", "## Limitations", ""])
    lines.extend(f"- {limitation}" for limitation in report.limitations)
    return "\n".join(lines) + "\n"


def _validate_real_detection_support(records: dict[str, dict[str, Any]]) -> None:
    external_records = [
        record for record in records.values() if record["output_group"] == "external_val"
    ]
    synthetic_records = [
        record for record in records.values() if record["output_group"] == "synthetic_test"
    ]
    external_classes = {
        detection["class_key"]
        for record in external_records
        for detection in record["detections"]
    }
    synthetic_classes = {
        detection["class_key"]
        for record in synthetic_records
        for detection in record["detections"]
    }
    exact_symbols = {
        detection["exact_symbol_key"]
        for record in synthetic_records
        for detection in record["detections"]
        if detection.get("exact_symbol_key") is not None
    }
    if len(external_classes) != 31 or len(synthetic_classes) != 54 or len(exact_symbols) != 56:
        raise ValueError("real source selection requires external 31 and synthetic 54/56 symbol support")


def _stage_report_bytes(out: Path, payload: bytes) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{out.name}.staging-", dir=out.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return temporary


def _sync_report_directory(directory: Path) -> None:
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _restore_report_bytes(out: Path, original: bytes | None) -> None:
    if original is None:
        out.unlink(missing_ok=True)
        _sync_report_directory(out.parent)
        return
    temporary = _stage_report_bytes(out, original)
    try:
        os.replace(temporary, out)
        _sync_report_directory(out.parent)
    finally:
        temporary.unlink(missing_ok=True)


def _atomic_write_report_pair(
    json_report: Path,
    json_payload: bytes,
    markdown_report: Path,
    markdown_payload: bytes,
) -> None:
    outputs = ((json_report, json_payload), (markdown_report, markdown_payload))
    staged: dict[Path, Path] = {}
    originals: dict[Path, bytes | None] = {}
    replaced: list[Path] = []
    try:
        for out, payload in outputs:
            staged[out] = _stage_report_bytes(out, payload)
        for out, _ in outputs:
            originals[out] = out.read_bytes() if out.exists() else None
        for out, _ in outputs:
            os.replace(staged[out], out)
            staged.pop(out)
            replaced.append(out)
        for directory in sorted({out.parent for out in replaced}):
            _sync_report_directory(directory)
    except BaseException as exc:
        for out in reversed(replaced):
            try:
                _restore_report_bytes(out, originals[out])
            except BaseException as rollback_error:
                exc.add_note(f"report rollback failed for {out}: {rollback_error}")
        for temporary in staged.values():
            temporary.unlink(missing_ok=True)
        raise


def evaluate_reading_benchmark(
    *,
    mixed_root: Path,
    digitize_root: Path,
    synthetic_root: Path,
    pidqa_root: Path,
    predictions: Path,
    expected_detector_manifest_sha256: str,
    expected_synthetic_manifest_sha256: str,
    json_report: Path | None = None,
    markdown_report: Path | None = None,
    validate_real_selection: bool = True,
) -> RasterBenchmarkReport:
    mixed_root = Path(mixed_root)
    digitize_root = Path(digitize_root)
    synthetic_root = Path(synthetic_root)
    pidqa_root = Path(pidqa_root)
    predictions = Path(predictions)
    json_report = Path(json_report) if json_report is not None else None
    markdown_report = Path(markdown_report) if markdown_report is not None else None
    _validate_prediction_input(predictions)
    _validate_report_destinations(
        json_report,
        markdown_report,
        protected_roots=(
            mixed_root,
            digitize_root,
            synthetic_root,
            pidqa_root,
            predictions.parent,
        ),
    )
    sources = load_benchmark_sources(
        mixed_root,
        digitize_root,
        synthetic_root,
        expected_detector_manifest_sha256=expected_detector_manifest_sha256,
        expected_synthetic_manifest_sha256=expected_synthetic_manifest_sha256,
    )
    external_questions = load_external_questions(pidqa_root, sources.external_sheet_ids)
    synthetic_questions, synthetic_facts = _load_synthetic_evaluation_data(
        synthetic_root, list(sources.synthetic_test)
    )
    if validate_real_selection:
        validate_real_source_selection(sources, external_questions, synthetic_questions)
    verified = verify_prediction_bundle(
        predictions=predictions, sources=sources, mixed_root=mixed_root
    )
    if validate_real_selection:
        _validate_real_detection_support(verified.records)
    samples, graphs = _reading_metric_samples(
        verified, sources, synthetic_root, synthetic_facts
    )
    outcomes = _score_questions(sources, external_questions, synthetic_questions, graphs)
    sample_reports = _sample_reports(samples, verified.predictions, graphs, sources, outcomes)
    domains = {
        domain: _domain_report(
            domain,
            [sample for sample in samples if sample.domain == domain],
            [outcome for outcome in outcomes if outcome.domain == domain],
            external_questions if domain == "external_validation" else [],
            sources,
            verified,
        )
        for domain in ("external_validation", "synthetic_test")
    }
    external_count, synthetic_count = _selection_counts(
        sources, external_questions, synthetic_questions
    )
    identity = verified.identity
    report = RasterBenchmarkReport(
        schema=RASTER_BENCHMARK_SCHEMA,
        source_identities={
            "detector_manifest_sha256": sources.detector_manifest_sha256,
            "synthetic_manifest_sha256": sources.synthetic_manifest_sha256,
            "external_selected_ids_sha256": _selected_id_sha256(
                sorted(sources.external_sheet_ids)
            ),
            "synthetic_selected_ids_sha256": _selected_id_sha256(
                sorted({source.source_sample_id for source in sources.synthetic_test})
            ),
            "expected_external_selected_ids_sha256": (
                EXTERNAL_SELECTED_IDS_SHA256 if validate_real_selection else None
            ),
            "expected_synthetic_selected_ids_sha256": (
                SYNTHETIC_SELECTED_IDS_SHA256 if validate_real_selection else None
            ),
            "external_csv_sha256": dict(sorted(_EXTERNAL_CSV_SHA256.items())),
            "class_map_sha256": verified.class_map_sha256,
            "registry_fingerprint": verified.registry_fingerprint,
        },
        prediction_identity={
            "schema": PREDICTION_BUNDLE_SCHEMA,
            "bundle_sha256": verified.bundle_sha256,
            "source_index_sha256": verified.source_index_sha256,
            "dataset_manifest_sha256": verified.dataset_manifest_sha256,
            "prediction_count": verified.prediction_count,
            "group_counts": verified.group_counts,
            "identity": identity.model_dump(mode="json"),
        },
        checkpoint_identity={
            "checkpoint_sha256": identity.checkpoint_sha256,
            "checkpoint_model": identity.checkpoint_model,
        },
        plugin_identities={
            "detector_plugin": identity.detector_plugin,
            "ocr_plugin": identity.ocr_plugin,
            "ocr_engine": identity.ocr_engine,
            "ocr_version": identity.ocr_version,
            "extractor_version": identity.extractor_version,
            "procedure_version": identity.procedure_version,
            "thresholds": identity.thresholds.model_dump(mode="json"),
            "device_evidence": identity.device_evidence.model_dump(mode="json"),
        },
        calibration=_unavailable_metric(
            "calibration_not_measured",
            "Confidence calibration was not measured by this independent reading benchmark.",
        ),
        selection=SelectionReport(
            profile="real_frozen" if validate_real_selection else "hermetic_fixture",
            external_validation=external_count,
            synthetic_test=synthetic_count,
        ),
        domains=domains,
        samples=sample_reports,
        question_outcomes=tuple(outcomes),
        limitations=(
            "External Tag OCR F1 and Topology Edge F1 are not_measured because complete corpus-wide word and edge truth is unavailable.",
            "External Value and connection QA remain query-specific metrics and are not relabelled as corpus-wide OCR or topology F1.",
            "Synthetic raster variants are correlated views of the same source documents; per-source and per-variant results are reported separately.",
            "Headline PIDQA accuracy is correct / all selected questions; unresolved, unanswered and unsupported outcomes remain in the denominator.",
            "Blank external Value cells use blank_as_empty_list/v1; blank and nonblank empty counts are disclosed for sensitivity review.",
            "Calibration is not_measured and all source data remains research_only; this report grants no engineering approval.",
        ),
    )
    json_payload = (
        raster_benchmark_json_bytes(report) if json_report is not None else None
    )
    markdown_payload = (
        raster_benchmark_markdown(report).encode("utf-8")
        if markdown_report is not None
        else None
    )
    if json_report is not None and markdown_report is not None:
        assert json_payload is not None and markdown_payload is not None
        _atomic_write_report_pair(
            json_report, json_payload, markdown_report, markdown_payload
        )
    elif json_report is not None:
        assert json_payload is not None
        _atomic_write_bytes(json_report, json_payload)
    elif markdown_report is not None:
        assert markdown_payload is not None
        _atomic_write_bytes(markdown_report, markdown_payload)
    return report


__all__ = [
    "AnswerOutcome",
    "BenchmarkSource",
    "BenchmarkSources",
    "BlankValuePolicy",
    "CandidateEdge",
    "CandidateGraph",
    "CandidateNode",
    "EXTERNAL_CSV_SHA256",
    "EXTERNAL_SELECTED_IDS_SHA256",
    "ExternalQuestion",
    "PublicExternalQuestion",
    "PublicQuestion",
    "RASTER_BENCHMARK_SCHEMA",
    "RasterBenchmarkReport",
    "SYNTHETIC_SELECTED_IDS_SHA256",
    "SyntheticEvaluationQuestion",
    "VerifiedPredictionBundle",
    "answer_external_question",
    "answer_synthetic_question",
    "candidate_graph_from_packet",
    "evaluate_reading_benchmark",
    "load_benchmark_sources",
    "load_external_questions",
    "load_synthetic_evaluation_questions",
    "load_synthetic_questions",
    "raster_benchmark_json_bytes",
    "raster_benchmark_markdown",
    "score_external_question",
    "score_synthetic_question",
    "validate_real_source_selection",
    "verify_prediction_bundle",
]
