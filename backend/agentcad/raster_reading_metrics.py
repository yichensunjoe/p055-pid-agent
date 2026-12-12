from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, StrictStr

from .pidqa_reading_benchmark import CandidateGraph
from .raster_models import PixelBox

_EdgeClass = Literal["process", "signal", "unknown"]
_FlowDirection = Literal["forward", "reverse", "none", "unknown"]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class ScoredDetection(_StrictModel):
    prediction_id: StrictStr = Field(min_length=1)
    image_id: StrictStr = Field(min_length=1)
    class_key: StrictStr = Field(min_length=1)
    score: StrictFloat = Field(ge=0.0, le=1.0, allow_inf_nan=False)
    box: PixelBox


class GroundTruthBox(_StrictModel):
    ground_truth_id: StrictStr = Field(min_length=1)
    image_id: StrictStr = Field(min_length=1)
    class_key: StrictStr = Field(min_length=1)
    box: PixelBox


class GroundTruthNode(_StrictModel):
    node_id: StrictStr = Field(min_length=1)
    canonical_class: StrictStr = Field(min_length=1)
    box: PixelBox
    tags: tuple[StrictStr, ...] = ()


class GroundTruthEdge(_StrictModel):
    edge_id: StrictStr = Field(min_length=1)
    source_node_id: StrictStr = Field(min_length=1)
    target_node_id: StrictStr = Field(min_length=1)
    edge_class: _EdgeClass = "unknown"
    flow_direction: _FlowDirection = "unknown"
    source_port: StrictStr | None = None
    target_port: StrictStr | None = None


def _validate_truth_nodes(nodes: tuple[GroundTruthNode, ...]) -> None:
    node_ids = [node.node_id for node in nodes]
    if len(node_ids) != len(set(node_ids)):
        raise ValueError("ground-truth node IDs must be unique")


class TagTruth(_StrictModel):
    nodes: tuple[GroundTruthNode, ...] = ()

    def model_post_init(self, __context: object) -> None:
        _validate_truth_nodes(self.nodes)


class EdgeTruth(_StrictModel):
    nodes: tuple[GroundTruthNode, ...] = ()
    edges: tuple[GroundTruthEdge, ...] = ()

    def model_post_init(self, __context: object) -> None:
        _validate_truth_nodes(self.nodes)
        edge_ids = [edge.edge_id for edge in self.edges]
        if len(edge_ids) != len(set(edge_ids)):
            raise ValueError("ground-truth edge IDs must be unique")
        known = {node.node_id for node in self.nodes}
        if any(
            edge.source_node_id not in known or edge.target_node_id not in known
            for edge in self.edges
        ):
            raise ValueError("ground-truth edge references an unknown node")


class DetectionMatch(_StrictModel):
    prediction_id: StrictStr
    image_id: StrictStr
    ground_truth_id: StrictStr | None
    intersection_over_union: float = Field(ge=0.0, le=1.0)
    is_true_positive: bool


class ClassAveragePrecision(_StrictModel):
    average_precision: float | None = Field(default=None, ge=0.0, le=1.0)
    included_in_map: bool
    support: StrictInt = Field(ge=0)
    predicted_count: StrictInt = Field(ge=0)
    true_positives: StrictInt = Field(ge=0)
    false_positives: StrictInt = Field(ge=0)
    false_negatives: StrictInt = Field(ge=0)
    matches: tuple[DetectionMatch, ...] = ()

    @property
    def tp(self) -> int:
        return self.true_positives

    @property
    def fp(self) -> int:
        return self.false_positives

    @property
    def fn(self) -> int:
        return self.false_negatives


class SymbolMapResult(_StrictModel):
    mean_average_precision: float = Field(ge=0.0, le=1.0)
    classes_evaluated: StrictInt = Field(ge=0)
    support: StrictInt = Field(ge=0)
    predicted_count: StrictInt = Field(ge=0)
    true_positives: StrictInt = Field(ge=0)
    false_positives: StrictInt = Field(ge=0)
    false_negatives: StrictInt = Field(ge=0)
    per_class: dict[str, ClassAveragePrecision]

    @property
    def map_at_50(self) -> float:
        return self.mean_average_precision

    @property
    def tp(self) -> int:
        return self.true_positives

    @property
    def fp(self) -> int:
        return self.false_positives

    @property
    def fn(self) -> int:
        return self.false_negatives


class F1Result(_StrictModel):
    true_positives: StrictInt = Field(ge=0)
    false_positives: StrictInt = Field(ge=0)
    false_negatives: StrictInt = Field(ge=0)
    support: StrictInt = Field(ge=0)
    predicted_count: StrictInt = Field(ge=0)
    precision: float = Field(ge=0.0, le=1.0)
    recall: float = Field(ge=0.0, le=1.0)
    f1: float = Field(ge=0.0, le=1.0)

    @property
    def tp(self) -> int:
        return self.true_positives

    @property
    def fp(self) -> int:
        return self.false_positives

    @property
    def fn(self) -> int:
        return self.false_negatives


class TagF1Result(F1Result):
    matched_nodes: StrictInt = Field(ge=0)
    predicted_nodes: StrictInt = Field(ge=0)
    ground_truth_nodes: StrictInt = Field(ge=0)
    unmatched_prediction_nodes: StrictInt = Field(ge=0)
    unmatched_ground_truth_nodes: StrictInt = Field(ge=0)


class EdgeF1Result(F1Result):
    matched_nodes: StrictInt = Field(ge=0)
    predicted_nodes: StrictInt = Field(ge=0)
    ground_truth_nodes: StrictInt = Field(ge=0)
    unmatched_prediction_edges: StrictInt = Field(ge=0)
    unmatched_ground_truth_edges: StrictInt = Field(ge=0)
    unresolved_prediction_edges: StrictInt = Field(ge=0)
    direction_correct: StrictInt = Field(ge=0)
    direction_errors: StrictInt = Field(ge=0)
    direction_accuracy: float = Field(ge=0.0, le=1.0)
    port_correct: StrictInt = Field(ge=0)
    port_errors: StrictInt = Field(ge=0)
    port_accuracy: float = Field(ge=0.0, le=1.0)


class ReadingMetricSample(_StrictModel):
    sample_id: StrictStr = Field(min_length=1)
    domain: StrictStr = Field(min_length=1)
    variant: StrictStr = Field(min_length=1)
    family: StrictStr = Field(min_length=1)
    predictions: tuple[ScoredDetection, ...] = ()
    ground_truth: tuple[GroundTruthBox, ...] = ()
    candidate_graph: CandidateGraph | None = None
    tag_truth: TagTruth | None = None
    edge_truth: EdgeTruth | None = None

    def model_post_init(self, __context: object) -> None:
        if self.candidate_graph is None and (self.tag_truth is not None or self.edge_truth is not None):
            raise ValueError("tag or edge truth requires a candidate graph")


class MetricAggregate(_StrictModel):
    sample_count: StrictInt = Field(ge=0)
    symbol: SymbolMapResult
    tag: TagF1Result | None = None
    topology: EdgeF1Result | None = None


class ReadingMetricAggregation(_StrictModel):
    overall: MetricAggregate
    by_domain: dict[str, MetricAggregate]
    by_variant: dict[str, MetricAggregate]
    by_family: dict[str, MetricAggregate]


def intersection_over_union(predicted: PixelBox, expected: PixelBox) -> float:
    intersection_width = max(
        0.0,
        min(predicted.x + predicted.width, expected.x + expected.width)
        - max(predicted.x, expected.x),
    )
    intersection_height = max(
        0.0,
        min(predicted.y + predicted.height, expected.y + expected.height)
        - max(predicted.y, expected.y),
    )
    intersection = intersection_width * intersection_height
    union = predicted.width * predicted.height + expected.width * expected.height - intersection
    if union <= 0.0:
        return 0.0
    ratio = intersection / union
    return 1.0 if 1.0 < ratio <= 1.0 + 1e-12 else ratio


def _validate_detection_identities(
    predictions: list[ScoredDetection], ground_truth: list[GroundTruthBox]
) -> None:
    prediction_ids = [(item.image_id, item.prediction_id) for item in predictions]
    ground_truth_ids = [(item.image_id, item.ground_truth_id) for item in ground_truth]
    if len(prediction_ids) != len(set(prediction_ids)):
        raise ValueError("prediction IDs must be unique within an image")
    if len(ground_truth_ids) != len(set(ground_truth_ids)):
        raise ValueError("ground-truth box IDs must be unique within an image")


def _interpolated_average_precision(matches: list[DetectionMatch], support: int) -> float:
    true_positives = 0
    false_positives = 0
    points: list[tuple[float, float]] = []
    for match in matches:
        if match.is_true_positive:
            true_positives += 1
        else:
            false_positives += 1
        points.append(
            (
                true_positives / support,
                true_positives / (true_positives + false_positives),
            )
        )
    return sum(
        max(
            (precision for recall, precision in points if recall >= threshold / 100),
            default=0.0,
        )
        for threshold in range(101)
    ) / 101


def symbol_map_at_50(
    predictions: list[ScoredDetection], ground_truth: list[GroundTruthBox]
) -> SymbolMapResult:
    _validate_detection_identities(predictions, ground_truth)
    per_class: dict[str, ClassAveragePrecision] = {}
    class_keys = sorted({item.class_key for item in predictions} | {item.class_key for item in ground_truth})
    for class_key in class_keys:
        class_truth = sorted(
            (item for item in ground_truth if item.class_key == class_key),
            key=lambda item: (item.image_id, item.ground_truth_id),
        )
        class_predictions = sorted(
            (item for item in predictions if item.class_key == class_key),
            key=lambda item: (-item.score, item.image_id, item.prediction_id),
        )
        matched_truth: set[tuple[str, str]] = set()
        matches: list[DetectionMatch] = []
        for prediction in class_predictions:
            best_truth: GroundTruthBox | None = None
            best_iou = 0.0
            for expected in class_truth:
                identity = (expected.image_id, expected.ground_truth_id)
                if expected.image_id != prediction.image_id or identity in matched_truth:
                    continue
                iou = intersection_over_union(prediction.box, expected.box)
                if iou >= 0.5 and (best_truth is None or iou > best_iou):
                    best_truth = expected
                    best_iou = iou
            if best_truth is not None:
                matched_truth.add((best_truth.image_id, best_truth.ground_truth_id))
            matches.append(
                DetectionMatch(
                    prediction_id=prediction.prediction_id,
                    image_id=prediction.image_id,
                    ground_truth_id=best_truth.ground_truth_id if best_truth else None,
                    intersection_over_union=best_iou,
                    is_true_positive=best_truth is not None,
                )
            )
        support = len(class_truth)
        true_positives = len(matched_truth)
        average_precision = _interpolated_average_precision(matches, support) if support else None
        per_class[class_key] = ClassAveragePrecision(
            average_precision=average_precision,
            included_in_map=support > 0,
            support=support,
            predicted_count=len(class_predictions),
            true_positives=true_positives,
            false_positives=len(class_predictions) - true_positives,
            false_negatives=support - true_positives,
            matches=tuple(matches),
        )
    evaluated = [item.average_precision for item in per_class.values() if item.included_in_map]
    true_positives = sum(item.true_positives for item in per_class.values())
    return SymbolMapResult(
        mean_average_precision=sum(evaluated) / len(evaluated) if evaluated else 0.0,
        classes_evaluated=len(evaluated),
        support=len(ground_truth),
        predicted_count=len(predictions),
        true_positives=true_positives,
        false_positives=len(predictions) - true_positives,
        false_negatives=len(ground_truth) - true_positives,
        per_class=per_class,
    )


@dataclass(frozen=True)
class _NodeAlignment:
    candidate_id: str
    ground_truth_id: str
    intersection_over_union: float


def _align_nodes(
    predictions: CandidateGraph, ground_truth_nodes: tuple[GroundTruthNode, ...]
) -> list[_NodeAlignment]:
    pairs: list[_NodeAlignment] = []
    for candidate in sorted(predictions.nodes, key=lambda node: node.candidate_id):
        if (
            candidate.resolution_status != "resolved"
            or candidate.canonical_class is None
            or candidate.box is None
        ):
            continue
        for expected in sorted(ground_truth_nodes, key=lambda node: node.node_id):
            if candidate.canonical_class != expected.canonical_class:
                continue
            iou = intersection_over_union(candidate.box, expected.box)
            if iou >= 0.5:
                pairs.append(_NodeAlignment(candidate.candidate_id, expected.node_id, iou))
    pairs.sort(
        key=lambda pair: (
            -pair.intersection_over_union,
            pair.candidate_id,
            pair.ground_truth_id,
        )
    )
    matched_candidates: set[str] = set()
    matched_truth: set[str] = set()
    alignments: list[_NodeAlignment] = []
    for pair in pairs:
        if pair.candidate_id in matched_candidates or pair.ground_truth_id in matched_truth:
            continue
        matched_candidates.add(pair.candidate_id)
        matched_truth.add(pair.ground_truth_id)
        alignments.append(pair)
    return alignments


def _f1_fields(true_positives: int, false_positives: int, false_negatives: int) -> dict[str, int | float]:
    predicted_count = true_positives + false_positives
    support = true_positives + false_negatives
    precision = true_positives / predicted_count if predicted_count else 0.0
    recall = true_positives / support if support else 0.0
    return {
        "true_positives": true_positives,
        "false_positives": false_positives,
        "false_negatives": false_negatives,
        "support": support,
        "predicted_count": predicted_count,
        "precision": precision,
        "recall": recall,
        "f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.0,
    }


def tag_ocr_f1(predictions: CandidateGraph, ground_truth: TagTruth) -> F1Result:
    alignments = _align_nodes(predictions, ground_truth.nodes)
    candidates = {node.candidate_id: node for node in predictions.nodes}
    expected_nodes = {node.node_id: node for node in ground_truth.nodes}
    true_positives = 0
    for alignment in alignments:
        predicted_tags = Counter(candidates[alignment.candidate_id].tags)
        expected_tags = Counter(expected_nodes[alignment.ground_truth_id].tags)
        true_positives += sum((predicted_tags & expected_tags).values())
    predicted_count = sum(len(node.tags) for node in predictions.nodes)
    support = sum(len(node.tags) for node in ground_truth.nodes)
    return TagF1Result(
        **_f1_fields(
            true_positives,
            predicted_count - true_positives,
            support - true_positives,
        ),
        matched_nodes=len(alignments),
        predicted_nodes=len(predictions.nodes),
        ground_truth_nodes=len(ground_truth.nodes),
        unmatched_prediction_nodes=len(predictions.nodes) - len(alignments),
        unmatched_ground_truth_nodes=len(ground_truth.nodes) - len(alignments),
    )


@dataclass(frozen=True)
class _NormalizedEdge:
    edge_class: str
    source_id: str
    target_id: str
    flow_direction: str
    source_port: str | None
    target_port: str | None


def _adjacency_key(edge: _NormalizedEdge) -> tuple[str, str, str]:
    source, target = sorted((edge.source_id, edge.target_id))
    return edge.edge_class, source, target


def _direction_key(edge: _NormalizedEdge) -> tuple[str, ...]:
    if edge.flow_direction in {"forward", "reverse"}:
        source, target = (
            (edge.source_id, edge.target_id)
            if edge.flow_direction == "forward"
            else (edge.target_id, edge.source_id)
        )
        return edge.edge_class, source, target
    return (*_adjacency_key(edge), edge.flow_direction)


def _port_key(edge: _NormalizedEdge) -> tuple:
    endpoints = sorted(
        (
            (edge.source_id, edge.source_port is not None, edge.source_port or ""),
            (edge.target_id, edge.target_port is not None, edge.target_port or ""),
        )
    )
    return edge.edge_class, *endpoints


def _ratio(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def topology_edge_f1(predictions: CandidateGraph, ground_truth: EdgeTruth) -> EdgeF1Result:
    alignments = _align_nodes(predictions, ground_truth.nodes)
    truth_to_candidate = {
        alignment.ground_truth_id: alignment.candidate_id for alignment in alignments
    }
    matched_candidates = set(truth_to_candidate.values())
    expected_edges = [
        _NormalizedEdge(
            edge.edge_class,
            truth_to_candidate[edge.source_node_id],
            truth_to_candidate[edge.target_node_id],
            edge.flow_direction,
            edge.source_port,
            edge.target_port,
        )
        for edge in ground_truth.edges
        if edge.source_node_id in truth_to_candidate and edge.target_node_id in truth_to_candidate
    ]
    predicted_edges = [
        _NormalizedEdge(
            edge.edge_class,
            edge.source_candidate_id,
            edge.target_candidate_id,
            edge.flow_direction,
            edge.source_port,
            edge.target_port,
        )
        for edge in predictions.edges
        if edge.resolution_status == "resolved"
        and edge.source_candidate_id in matched_candidates
        and edge.target_candidate_id in matched_candidates
    ]
    expected_adjacency = Counter(_adjacency_key(edge) for edge in expected_edges)
    predicted_adjacency = Counter(_adjacency_key(edge) for edge in predicted_edges)
    true_positives = sum((predicted_adjacency & expected_adjacency).values())
    direction_correct = sum(
        (
            Counter(_direction_key(edge) for edge in predicted_edges)
            & Counter(_direction_key(edge) for edge in expected_edges)
        ).values()
    )
    port_correct = sum(
        (
            Counter(_port_key(edge) for edge in predicted_edges)
            & Counter(_port_key(edge) for edge in expected_edges)
        ).values()
    )
    unmatched_prediction_edges = sum(
        edge.source_candidate_id not in matched_candidates
        or edge.target_candidate_id not in matched_candidates
        for edge in predictions.edges
    )
    unmatched_ground_truth_edges = sum(
        edge.source_node_id not in truth_to_candidate or edge.target_node_id not in truth_to_candidate
        for edge in ground_truth.edges
    )
    return EdgeF1Result(
        **_f1_fields(
            true_positives,
            len(predictions.edges) - true_positives,
            len(ground_truth.edges) - true_positives,
        ),
        matched_nodes=len(alignments),
        predicted_nodes=len(predictions.nodes),
        ground_truth_nodes=len(ground_truth.nodes),
        unmatched_prediction_edges=unmatched_prediction_edges,
        unmatched_ground_truth_edges=unmatched_ground_truth_edges,
        unresolved_prediction_edges=sum(
            edge.resolution_status == "unresolved" for edge in predictions.edges
        ),
        direction_correct=direction_correct,
        direction_errors=true_positives - direction_correct,
        direction_accuracy=_ratio(direction_correct, true_positives),
        port_correct=port_correct,
        port_errors=true_positives - port_correct,
        port_accuracy=_ratio(port_correct, true_positives),
    )


def _combine_tag_results(results: list[TagF1Result]) -> TagF1Result:
    true_positives = sum(result.true_positives for result in results)
    false_positives = sum(result.false_positives for result in results)
    false_negatives = sum(result.false_negatives for result in results)
    matched_nodes = sum(result.matched_nodes for result in results)
    predicted_nodes = sum(result.predicted_nodes for result in results)
    ground_truth_nodes = sum(result.ground_truth_nodes for result in results)
    return TagF1Result(
        **_f1_fields(true_positives, false_positives, false_negatives),
        matched_nodes=matched_nodes,
        predicted_nodes=predicted_nodes,
        ground_truth_nodes=ground_truth_nodes,
        unmatched_prediction_nodes=predicted_nodes - matched_nodes,
        unmatched_ground_truth_nodes=ground_truth_nodes - matched_nodes,
    )


def _combine_edge_results(results: list[EdgeF1Result]) -> EdgeF1Result:
    true_positives = sum(result.true_positives for result in results)
    false_positives = sum(result.false_positives for result in results)
    false_negatives = sum(result.false_negatives for result in results)
    direction_correct = sum(result.direction_correct for result in results)
    port_correct = sum(result.port_correct for result in results)
    return EdgeF1Result(
        **_f1_fields(true_positives, false_positives, false_negatives),
        matched_nodes=sum(result.matched_nodes for result in results),
        predicted_nodes=sum(result.predicted_nodes for result in results),
        ground_truth_nodes=sum(result.ground_truth_nodes for result in results),
        unmatched_prediction_edges=sum(result.unmatched_prediction_edges for result in results),
        unmatched_ground_truth_edges=sum(result.unmatched_ground_truth_edges for result in results),
        unresolved_prediction_edges=sum(result.unresolved_prediction_edges for result in results),
        direction_correct=direction_correct,
        direction_errors=true_positives - direction_correct,
        direction_accuracy=_ratio(direction_correct, true_positives),
        port_correct=port_correct,
        port_errors=true_positives - port_correct,
        port_accuracy=_ratio(port_correct, true_positives),
    )


def _aggregate_group(samples: list[ReadingMetricSample]) -> MetricAggregate:
    symbol = symbol_map_at_50(
        [prediction for sample in samples for prediction in sample.predictions],
        [expected for sample in samples for expected in sample.ground_truth],
    )
    tag_results = [
        tag_ocr_f1(sample.candidate_graph, sample.tag_truth)
        for sample in samples
        if sample.candidate_graph is not None and sample.tag_truth is not None
    ]
    edge_results = [
        topology_edge_f1(sample.candidate_graph, sample.edge_truth)
        for sample in samples
        if sample.candidate_graph is not None and sample.edge_truth is not None
    ]
    return MetricAggregate(
        sample_count=len(samples),
        symbol=symbol,
        tag=_combine_tag_results(tag_results) if tag_results else None,
        topology=_combine_edge_results(edge_results) if edge_results else None,
    )


def aggregate_reading_metrics(
    samples: list[ReadingMetricSample],
) -> ReadingMetricAggregation:
    sample_ids = [sample.sample_id for sample in samples]
    if len(sample_ids) != len(set(sample_ids)):
        raise ValueError("metric sample IDs must be unique")

    def grouped(field_name: str) -> dict[str, MetricAggregate]:
        keys = sorted({getattr(sample, field_name) for sample in samples})
        return {
            key: _aggregate_group(
                [sample for sample in samples if getattr(sample, field_name) == key]
            )
            for key in keys
        }

    return ReadingMetricAggregation(
        overall=_aggregate_group(samples),
        by_domain=grouped("domain"),
        by_variant=grouped("variant"),
        by_family=grouped("family"),
    )
