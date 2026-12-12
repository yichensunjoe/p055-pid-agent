from __future__ import annotations

import importlib

import pytest

from agentcad.pidqa_reading_benchmark import CandidateEdge, CandidateGraph, CandidateNode
from agentcad.raster_models import PixelBox


@pytest.fixture()
def metrics():
    return importlib.import_module("agentcad.raster_reading_metrics")


def _box(x: float = 0.0, y: float = 0.0, width: float = 10.0, height: float = 10.0) -> PixelBox:
    return PixelBox(x=x, y=y, width=width, height=height)


def _detection(
    metrics,
    prediction_id: str,
    *,
    image_id: str = "image-a",
    class_key: str = "pump",
    score: float = 0.9,
    box: PixelBox | None = None,
):
    return metrics.ScoredDetection(
        prediction_id=prediction_id,
        image_id=image_id,
        class_key=class_key,
        score=score,
        box=box or _box(),
    )


def _ground_truth_box(
    metrics,
    ground_truth_id: str,
    *,
    image_id: str = "image-a",
    class_key: str = "pump",
    box: PixelBox | None = None,
):
    return metrics.GroundTruthBox(
        ground_truth_id=ground_truth_id,
        image_id=image_id,
        class_key=class_key,
        box=box or _box(),
    )


def _candidate_node(
    node_id: str,
    *,
    canonical_class: str | None = "pump",
    tags: tuple[str, ...] = (),
    resolution_status: str = "resolved",
    with_box: bool = True,
    box: PixelBox | None = None,
    kind: str = "equipment",
) -> CandidateNode:
    return CandidateNode(
        candidate_id=node_id,
        canonical_class=canonical_class,
        kind=kind,
        tags=tags,
        resolution_status=resolution_status,
        box=(box or _box()) if with_box else None,
    )


def _truth_node(
    metrics,
    node_id: str,
    *,
    canonical_class: str = "pump",
    tags: tuple[str, ...] = (),
    box: PixelBox | None = None,
):
    return metrics.GroundTruthNode(
        node_id=node_id,
        canonical_class=canonical_class,
        tags=tags,
        box=box or _box(),
    )


def _candidate_edge(
    edge_id: str,
    source: str,
    target: str,
    *,
    edge_class: str = "process",
    resolution_status: str = "resolved",
    flow_direction: str = "forward",
    source_port: str | None = "out",
    target_port: str | None = "in",
) -> CandidateEdge:
    return CandidateEdge(
        candidate_id=edge_id,
        source_candidate_id=source,
        target_candidate_id=target,
        edge_class=edge_class,
        resolution_status=resolution_status,
        flow_direction=flow_direction,
        source_port=source_port,
        target_port=target_port,
    )


def _truth_edge(
    metrics,
    edge_id: str,
    source: str,
    target: str,
    *,
    edge_class: str = "process",
    flow_direction: str = "forward",
    source_port: str | None = "out",
    target_port: str | None = "in",
):
    return metrics.GroundTruthEdge(
        edge_id=edge_id,
        source_node_id=source,
        target_node_id=target,
        edge_class=edge_class,
        flow_direction=flow_direction,
        source_port=source_port,
        target_port=target_port,
    )


def test_intersection_over_union_is_hand_computed(metrics):
    predicted = PixelBox(x=0.0, y=0.0, width=2.0, height=1.0)
    expected = PixelBox(x=0.0, y=0.0, width=2.0, height=2.0)
    disjoint = PixelBox(x=10.0, y=10.0, width=1.0, height=1.0)

    assert metrics.intersection_over_union(predicted, expected) == 0.5
    assert metrics.intersection_over_union(expected, predicted) == 0.5
    assert metrics.intersection_over_union(predicted, disjoint) == 0.0


def test_symbol_map_accepts_exact_iou_one_half(metrics):
    result = metrics.symbol_map_at_50(
        [_detection(metrics, "prediction", box=PixelBox(x=0.0, y=0.0, width=2.0, height=1.0))],
        [
            _ground_truth_box(
                metrics,
                "truth",
                box=PixelBox(x=0.0, y=0.0, width=2.0, height=2.0),
            )
        ],
    )

    assert result.mean_average_precision == 1.0
    assert result.true_positives == 1
    assert result.false_positives == 0
    assert result.false_negatives == 0
    assert result.per_class["pump"].matches[0].intersection_over_union == 0.5


def test_symbol_map_without_predictions_preserves_support_and_fn(metrics):
    result = metrics.symbol_map_at_50(
        [],
        [
            _ground_truth_box(metrics, "truth-a"),
            _ground_truth_box(metrics, "truth-b", image_id="image-b"),
        ],
    )

    assert result.mean_average_precision == 0.0
    assert result.support == 2
    assert result.true_positives == 0
    assert result.false_positives == 0
    assert result.false_negatives == 2
    assert result.per_class["pump"].average_precision == 0.0


def test_symbol_map_counts_lower_scored_duplicate_as_fp(metrics):
    result = metrics.symbol_map_at_50(
        [
            _detection(metrics, "duplicate", score=0.8),
            _detection(metrics, "first", score=0.9),
        ],
        [_ground_truth_box(metrics, "truth")],
    )

    assert result.mean_average_precision == 1.0
    assert result.true_positives == 1
    assert result.false_positives == 1
    assert result.false_negatives == 0
    assert result.per_class["pump"].matches[0].ground_truth_id == "truth"
    assert result.per_class["pump"].matches[1].ground_truth_id is None


def test_symbol_map_wrong_class_is_fn_and_absent_class_fp(metrics):
    result = metrics.symbol_map_at_50(
        [_detection(metrics, "wrong", class_key="valve")],
        [_ground_truth_box(metrics, "truth", class_key="pump")],
    )

    assert result.mean_average_precision == 0.0
    assert result.true_positives == 0
    assert result.false_positives == 1
    assert result.false_negatives == 1
    assert result.per_class["pump"].support == 1
    assert result.per_class["valve"].support == 0
    assert result.per_class["valve"].average_precision is None
    assert result.per_class["valve"].false_positives == 1


def test_symbol_map_averages_only_gt_bearing_classes(metrics):
    result = metrics.symbol_map_at_50(
        [
            _detection(metrics, "pump-prediction", class_key="pump"),
            _detection(metrics, "ghost-prediction", class_key="ghost"),
        ],
        [
            _ground_truth_box(metrics, "pump-truth", class_key="pump"),
            _ground_truth_box(metrics, "valve-truth", class_key="valve"),
        ],
    )

    assert result.per_class["pump"].average_precision == 1.0
    assert result.per_class["valve"].average_precision == 0.0
    assert result.per_class["ghost"].average_precision is None
    assert result.mean_average_precision == 0.5
    assert result.support == 2
    assert result.false_positives == 1
    assert result.false_negatives == 1


@pytest.mark.parametrize("reverse_input", [False, True], ids=["forward", "reversed"])
def test_symbol_map_uses_global_score_then_image_and_prediction_id_order(
    metrics, reverse_input: bool
):
    predictions = [
        _detection(metrics, "prediction-a", image_id="image-b", score=0.7),
        _detection(metrics, "prediction-z", image_id="image-a", score=0.7, box=_box(x=100.0)),
    ]
    if reverse_input:
        predictions.reverse()
    truth = [
        _ground_truth_box(metrics, "truth-b", image_id="image-b"),
        _ground_truth_box(metrics, "truth-a", image_id="image-a"),
    ]

    result = metrics.symbol_map_at_50(predictions, truth)
    matches = result.per_class["pump"].matches

    assert [(match.image_id, match.prediction_id) for match in matches] == [
        ("image-a", "prediction-z"),
        ("image-b", "prediction-a"),
    ]
    assert [match.is_true_positive for match in matches] == [False, True]
    assert result.mean_average_precision == pytest.approx(51 / 202)


@pytest.mark.parametrize("reverse_input", [False, True], ids=["forward", "reversed"])
def test_symbol_map_same_image_equal_scores_use_prediction_id_order(
    metrics, reverse_input: bool
):
    predictions = [
        _detection(metrics, "prediction-z", score=0.7, box=_box(x=100.0)),
        _detection(metrics, "prediction-a", score=0.7),
    ]
    if reverse_input:
        predictions.reverse()

    result = metrics.symbol_map_at_50(predictions, [_ground_truth_box(metrics, "truth")])
    matches = result.per_class["pump"].matches

    assert [match.prediction_id for match in matches] == ["prediction-a", "prediction-z"]
    assert [match.is_true_positive for match in matches] == [True, False]
    assert result.mean_average_precision == 1.0


def test_symbol_map_equal_iou_uses_ground_truth_id_tie(metrics):
    result = metrics.symbol_map_at_50(
        [_detection(metrics, "prediction")],
        [
            _ground_truth_box(metrics, "truth-b"),
            _ground_truth_box(metrics, "truth-a"),
        ],
    )

    match = result.per_class["pump"].matches[0]
    assert match.ground_truth_id == "truth-a"
    assert result.true_positives == 1
    assert result.false_negatives == 1
    assert result.mean_average_precision == pytest.approx(51 / 101)


def test_symbol_map_uses_101_point_interpolated_precision_envelope(metrics):
    predictions = [
        _detection(metrics, "tp-first", score=0.9, box=_box(x=0.0)),
        _detection(metrics, "fp-middle", score=0.8, box=_box(x=200.0)),
        _detection(metrics, "tp-last", score=0.7, box=_box(x=100.0)),
    ]
    truth = [
        _ground_truth_box(metrics, "truth-first", box=_box(x=0.0)),
        _ground_truth_box(metrics, "truth-last", box=_box(x=100.0)),
    ]

    result = metrics.symbol_map_at_50(predictions, truth)

    # Recalls are 1/2, 1/2, 1 and precisions are 1, 1/2, 2/3.
    # The envelope contributes 51 points at 1 and 50 points at 2/3.
    assert result.per_class["pump"].average_precision == pytest.approx(253 / 303)
    assert result.mean_average_precision == pytest.approx(253 / 303)
    assert result.true_positives == 2
    assert result.false_positives == 1
    assert result.false_negatives == 0


def test_tag_ocr_correct_host_and_exact_tag(metrics):
    graph = CandidateGraph(nodes=(_candidate_node("candidate", tags=("P-101",)),))
    truth = metrics.TagTruth(nodes=(_truth_node(metrics, "truth", tags=("P-101",)),))

    result = metrics.tag_ocr_f1(graph, truth)

    assert (result.true_positives, result.false_positives, result.false_negatives) == (1, 0, 0)
    assert (result.precision, result.recall, result.f1) == (1.0, 1.0, 1.0)
    assert result.matched_nodes == 1
    assert result.support == 1
    assert result.predicted_count == 1


def test_tag_ocr_wrong_text_on_matched_host_is_fp_and_fn(metrics):
    graph = CandidateGraph(nodes=(_candidate_node("candidate", tags=("P-102",)),))
    truth = metrics.TagTruth(nodes=(_truth_node(metrics, "truth", tags=("P-101",)),))

    result = metrics.tag_ocr_f1(graph, truth)

    assert (result.true_positives, result.false_positives, result.false_negatives) == (0, 1, 1)
    assert result.matched_nodes == 1
    assert result.f1 == 0.0


def test_tag_ocr_tags_on_swapped_hosts_do_not_match(metrics):
    graph = CandidateGraph(
        nodes=(
            _candidate_node("candidate-a", tags=("P-102",), box=_box(x=0.0)),
            _candidate_node("candidate-b", tags=("P-101",), box=_box(x=100.0)),
        )
    )
    truth = metrics.TagTruth(
        nodes=(
            _truth_node(metrics, "truth-a", tags=("P-101",), box=_box(x=0.0)),
            _truth_node(metrics, "truth-b", tags=("P-102",), box=_box(x=100.0)),
        )
    )

    result = metrics.tag_ocr_f1(graph, truth)

    assert (result.true_positives, result.false_positives, result.false_negatives) == (0, 2, 2)
    assert result.matched_nodes == 2


@pytest.mark.parametrize(
    ("resolution_status", "with_box"),
    [("resolved", False), ("unresolved", True)],
)
def test_tag_ocr_missing_or_unresolved_binding_is_not_a_host_match(
    metrics, resolution_status: str, with_box: bool
):
    graph = CandidateGraph(
        nodes=(
            _candidate_node(
                "candidate",
                tags=("P-101",),
                resolution_status=resolution_status,
                with_box=with_box,
            ),
        )
    )
    truth = metrics.TagTruth(nodes=(_truth_node(metrics, "truth", tags=("P-101",)),))

    result = metrics.tag_ocr_f1(graph, truth)

    assert (result.true_positives, result.false_positives, result.false_negatives) == (0, 1, 1)
    assert result.matched_nodes == 0
    assert result.unmatched_prediction_nodes == 1
    assert result.unmatched_ground_truth_nodes == 1


def test_tag_ocr_extra_and_duplicate_tags_are_false_positives(metrics):
    graph = CandidateGraph(nodes=(_candidate_node("candidate", tags=("P-101", "P-101", "EXTRA")),))
    truth = metrics.TagTruth(nodes=(_truth_node(metrics, "truth", tags=("P-101",)),))

    result = metrics.tag_ocr_f1(graph, truth)

    assert (result.true_positives, result.false_positives, result.false_negatives) == (1, 2, 0)
    assert result.precision == pytest.approx(1 / 3)
    assert result.recall == 1.0
    assert result.f1 == 0.5


def test_tag_ocr_host_alignment_is_one_to_one_and_class_aware(metrics):
    graph = CandidateGraph(
        nodes=(
            _candidate_node("candidate-a", tags=("P-101",)),
            _candidate_node("candidate-b", tags=("P-101",)),
            _candidate_node("wrong-class", canonical_class="valve", tags=("P-101",)),
        )
    )
    truth = metrics.TagTruth(nodes=(_truth_node(metrics, "truth", tags=("P-101",)),))

    result = metrics.tag_ocr_f1(graph, truth)

    assert result.matched_nodes == 1
    assert result.unmatched_prediction_nodes == 2
    assert (result.true_positives, result.false_positives, result.false_negatives) == (1, 2, 0)


def test_topology_preserves_parallel_edge_multiplicity(metrics):
    nodes = (
        _candidate_node("a", box=_box(x=0.0)),
        _candidate_node("b", box=_box(x=100.0)),
    )
    graph = CandidateGraph(
        nodes=nodes,
        edges=(
            _candidate_edge("edge-a", "a", "b"),
            _candidate_edge("edge-b", "a", "b"),
            _candidate_edge("edge-extra", "a", "b"),
        ),
    )
    truth = metrics.EdgeTruth(
        nodes=(
            _truth_node(metrics, "truth-a", box=_box(x=0.0)),
            _truth_node(metrics, "truth-b", box=_box(x=100.0)),
        ),
        edges=(
            _truth_edge(metrics, "truth-edge-a", "truth-a", "truth-b"),
            _truth_edge(metrics, "truth-edge-b", "truth-a", "truth-b"),
        ),
    )

    result = metrics.topology_edge_f1(graph, truth)

    assert (result.true_positives, result.false_positives, result.false_negatives) == (2, 1, 0)
    assert result.precision == pytest.approx(2 / 3)
    assert result.recall == 1.0
    assert result.f1 == 0.8
    assert result.direction_correct == 2
    assert result.port_correct == 2


def test_topology_retains_junction_endpoints(metrics):
    graph = CandidateGraph(
        nodes=(
            _candidate_node("junction", canonical_class="junction", kind="junction"),
            _candidate_node("a", box=_box(x=100.0)),
            _candidate_node("b", box=_box(x=200.0)),
            _candidate_node("c", box=_box(x=300.0)),
        ),
        edges=(
            _candidate_edge("edge-a", "junction", "a"),
            _candidate_edge("edge-b", "junction", "b"),
            _candidate_edge("edge-c", "junction", "c"),
        ),
    )
    truth = metrics.EdgeTruth(
        nodes=(
            _truth_node(metrics, "truth-junction", canonical_class="junction"),
            _truth_node(metrics, "truth-a", box=_box(x=100.0)),
            _truth_node(metrics, "truth-b", box=_box(x=200.0)),
            _truth_node(metrics, "truth-c", box=_box(x=300.0)),
        ),
        edges=(
            _truth_edge(metrics, "truth-edge-a", "truth-junction", "truth-a"),
            _truth_edge(metrics, "truth-edge-b", "truth-junction", "truth-b"),
            _truth_edge(metrics, "truth-edge-c", "truth-junction", "truth-c"),
        ),
    )

    result = metrics.topology_edge_f1(graph, truth)

    assert (result.true_positives, result.false_positives, result.false_negatives) == (3, 0, 0)
    assert result.matched_nodes == 4
    assert result.f1 == 1.0


def test_topology_reports_edges_with_unmatched_endpoints_separately(metrics):
    graph = CandidateGraph(
        nodes=(
            _candidate_node("a", box=_box(x=0.0)),
            _candidate_node("b", box=_box(x=100.0)),
            _candidate_node("extra", box=_box(x=300.0)),
        ),
        edges=(
            _candidate_edge("edge-match", "a", "b"),
            _candidate_edge("edge-unmatched", "a", "extra"),
        ),
    )
    truth = metrics.EdgeTruth(
        nodes=(
            _truth_node(metrics, "truth-a", box=_box(x=0.0)),
            _truth_node(metrics, "truth-b", box=_box(x=100.0)),
            _truth_node(metrics, "truth-c", box=_box(x=200.0)),
        ),
        edges=(
            _truth_edge(metrics, "truth-edge-ab", "truth-a", "truth-b"),
            _truth_edge(metrics, "truth-edge-bc", "truth-b", "truth-c"),
        ),
    )

    result = metrics.topology_edge_f1(graph, truth)

    assert (result.true_positives, result.false_positives, result.false_negatives) == (1, 1, 1)
    assert result.unmatched_prediction_edges == 1
    assert result.unmatched_ground_truth_edges == 1
    assert result.direction_correct == 1
    assert result.port_correct == 1


def test_topology_direction_and_port_errors_do_not_change_adjacency_f1(metrics):
    graph = CandidateGraph(
        nodes=(
            _candidate_node("a", box=_box(x=0.0)),
            _candidate_node("b", box=_box(x=100.0)),
        ),
        edges=(
            _candidate_edge(
                "edge",
                "a",
                "b",
                flow_direction="reverse",
                source_port="wrong-out",
                target_port="wrong-in",
            ),
        ),
    )
    truth = metrics.EdgeTruth(
        nodes=(
            _truth_node(metrics, "truth-a", box=_box(x=0.0)),
            _truth_node(metrics, "truth-b", box=_box(x=100.0)),
        ),
        edges=(_truth_edge(metrics, "truth-edge", "truth-a", "truth-b"),),
    )

    result = metrics.topology_edge_f1(graph, truth)

    assert (result.true_positives, result.false_positives, result.false_negatives) == (1, 0, 0)
    assert result.f1 == 1.0
    assert result.direction_correct == 0
    assert result.direction_errors == 1
    assert result.direction_accuracy == 0.0
    assert result.port_correct == 0
    assert result.port_errors == 1
    assert result.port_accuracy == 0.0


@pytest.mark.parametrize(
    ("flow_direction", "source_port", "target_port", "direction_errors", "port_errors"),
    [
        ("reverse", "out", "in", 1, 0),
        ("forward", "wrong-out", "in", 0, 1),
    ],
)
def test_topology_direction_and_port_diagnostics_are_independent(
    metrics,
    flow_direction: str,
    source_port: str,
    target_port: str,
    direction_errors: int,
    port_errors: int,
):
    graph = CandidateGraph(
        nodes=(
            _candidate_node("a", box=_box(x=0.0)),
            _candidate_node("b", box=_box(x=100.0)),
        ),
        edges=(
            _candidate_edge(
                "edge",
                "a",
                "b",
                flow_direction=flow_direction,
                source_port=source_port,
                target_port=target_port,
            ),
        ),
    )
    truth = metrics.EdgeTruth(
        nodes=(
            _truth_node(metrics, "truth-a", box=_box(x=0.0)),
            _truth_node(metrics, "truth-b", box=_box(x=100.0)),
        ),
        edges=(_truth_edge(metrics, "truth-edge", "truth-a", "truth-b"),),
    )

    result = metrics.topology_edge_f1(graph, truth)

    assert result.f1 == 1.0
    assert result.direction_errors == direction_errors
    assert result.direction_correct == 1 - direction_errors
    assert result.port_errors == port_errors
    assert result.port_correct == 1 - port_errors


def test_topology_direction_and_ports_are_normalized_for_reversed_records(metrics):
    graph = CandidateGraph(
        nodes=(
            _candidate_node("a", box=_box(x=0.0)),
            _candidate_node("b", box=_box(x=100.0)),
        ),
        edges=(
            _candidate_edge(
                "edge",
                "b",
                "a",
                flow_direction="reverse",
                source_port="in",
                target_port="out",
            ),
        ),
    )
    truth = metrics.EdgeTruth(
        nodes=(
            _truth_node(metrics, "truth-a", box=_box(x=0.0)),
            _truth_node(metrics, "truth-b", box=_box(x=100.0)),
        ),
        edges=(_truth_edge(metrics, "truth-edge", "truth-a", "truth-b"),),
    )

    result = metrics.topology_edge_f1(graph, truth)

    assert result.f1 == 1.0
    assert result.direction_correct == 1
    assert result.direction_errors == 0
    assert result.port_correct == 1
    assert result.port_errors == 0


def test_aggregation_groups_raw_metrics_and_keeps_absent_class_fp(metrics):
    sample_clean = metrics.ReadingMetricSample(
        sample_id="sample-clean",
        domain="synthetic",
        variant="clean",
        family="family-a",
        predictions=(
            _detection(metrics, "pump-clean", image_id="clean", class_key="pump"),
            _detection(metrics, "ghost-clean", image_id="clean", class_key="ghost"),
        ),
        ground_truth=(_ground_truth_box(metrics, "pump-clean", image_id="clean"),),
        candidate_graph=CandidateGraph(
            nodes=(
                _candidate_node("clean-a", tags=("P-1",), box=_box(x=0.0)),
                _candidate_node("clean-b", box=_box(x=100.0)),
            ),
            edges=(_candidate_edge("clean-edge", "clean-a", "clean-b"),),
        ),
        tag_truth=metrics.TagTruth(
            nodes=(
                _truth_node(metrics, "clean-truth-a", tags=("P-1",), box=_box(x=0.0)),
                _truth_node(metrics, "clean-truth-b", box=_box(x=100.0)),
            )
        ),
        edge_truth=metrics.EdgeTruth(
            nodes=(
                _truth_node(metrics, "clean-truth-a", box=_box(x=0.0)),
                _truth_node(metrics, "clean-truth-b", box=_box(x=100.0)),
            ),
            edges=(_truth_edge(metrics, "clean-truth-edge", "clean-truth-a", "clean-truth-b"),),
        ),
    )
    sample_noisy = metrics.ReadingMetricSample(
        sample_id="sample-noisy",
        domain="synthetic",
        variant="noisy",
        family="family-b",
        predictions=(_detection(metrics, "valve-noisy", image_id="noisy", class_key="valve"),),
        ground_truth=(
            _ground_truth_box(metrics, "pump-noisy", image_id="noisy", class_key="pump"),
            _ground_truth_box(metrics, "valve-noisy", image_id="noisy", class_key="valve"),
        ),
        candidate_graph=CandidateGraph(
            nodes=(
                _candidate_node("noisy-a", tags=("WRONG",), box=_box(x=0.0)),
                _candidate_node("noisy-b", box=_box(x=100.0)),
            )
        ),
        tag_truth=metrics.TagTruth(
            nodes=(
                _truth_node(metrics, "noisy-truth-a", tags=("P-2",), box=_box(x=0.0)),
                _truth_node(metrics, "noisy-truth-b", box=_box(x=100.0)),
            )
        ),
        edge_truth=metrics.EdgeTruth(
            nodes=(
                _truth_node(metrics, "noisy-truth-a", box=_box(x=0.0)),
                _truth_node(metrics, "noisy-truth-b", box=_box(x=100.0)),
            ),
            edges=(_truth_edge(metrics, "noisy-truth-edge", "noisy-truth-a", "noisy-truth-b"),),
        ),
    )

    result = metrics.aggregate_reading_metrics([sample_noisy, sample_clean])
    overall = result.overall

    assert overall.sample_count == 2
    assert overall.symbol.mean_average_precision == pytest.approx(76 / 101)
    assert overall.symbol.support == 3
    assert overall.symbol.true_positives == 2
    assert overall.symbol.false_positives == 1
    assert overall.symbol.false_negatives == 1
    assert overall.symbol.per_class["ghost"].support == 0
    assert overall.symbol.per_class["ghost"].false_positives == 1
    assert (overall.tag.true_positives, overall.tag.false_positives, overall.tag.false_negatives) == (1, 1, 1)
    assert overall.tag.f1 == 0.5
    assert (
        overall.topology.true_positives,
        overall.topology.false_positives,
        overall.topology.false_negatives,
    ) == (1, 0, 1)
    assert overall.topology.f1 == pytest.approx(2 / 3)
    assert overall.topology.direction_correct == 1
    assert overall.topology.direction_errors == 0
    assert list(result.by_domain) == ["synthetic"]
    assert list(result.by_variant) == ["clean", "noisy"]
    assert list(result.by_family) == ["family-a", "family-b"]
    assert result.by_variant["clean"].symbol.mean_average_precision == 1.0
    assert result.by_variant["noisy"].symbol.mean_average_precision == 0.5
    assert result.by_variant["clean"].symbol.per_class["ghost"].false_positives == 1
    assert result.by_family["family-b"].tag.false_negatives == 1
