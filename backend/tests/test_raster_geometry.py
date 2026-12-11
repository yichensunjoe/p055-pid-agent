from __future__ import annotations

import os
import subprocess
import sys
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from agentcad.raster_geometry import (
    nearest_observation_ids,
    quantized_point_rect_distance,
    trace_orthogonal_routes,
)
from agentcad.raster_models import PixelBox, RasterDetection, RasterTextObservation


def _png(width: int, height: int, draw=None) -> bytes:
    image = Image.new("L", (width, height), 255)
    if draw is not None:
        draw(ImageDraw.Draw(image))
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def _detection(x: float, y: float, width: float, height: float, key: str = "pump") -> RasterDetection:
    return RasterDetection(
        box=PixelBox(x=x, y=y, width=width, height=height),
        class_key=key,
        score=0.9,
    )


def _text(x: float, y: float, width: float, height: float, value: str = "P-101") -> RasterTextObservation:
    return RasterTextObservation(
        box=PixelBox(x=x, y=y, width=width, height=height),
        text=value,
        score=0.9,
    )


def test_quantized_distance_handles_inside_and_six_decimal_rounding() -> None:
    box = PixelBox(x=2.0, y=2.0, width=4.0, height=4.0)

    assert quantized_point_rect_distance((3.0, 4.0), box) == 0.0
    assert quantized_point_rect_distance((6.0, 6.0), box) == 0.0
    assert quantized_point_rect_distance((0.0, 3.0), box) == 2.0
    assert quantized_point_rect_distance((7.0, 7.0), box) == 1.414214


def test_nearest_observation_ids_retains_quantized_ties_and_is_sorted() -> None:
    first = _detection(1.0000001, 2.0, 2.0, 2.0, "first")
    second = _detection(1.0000002, 2.0, 2.0, 2.0, "second")
    far = _detection(9.0, 2.0, 2.0, 2.0, "far")

    tied = nearest_observation_ids((0.0, 3.0), [far, second, first])
    unique = nearest_observation_ids((8.0, 3.0), [first, second, far])

    assert tied == tuple(sorted((first.observation_id, second.observation_id)))
    assert unique == (far.observation_id,)
    assert nearest_observation_ids((0.0, 0.0), []) == ()


def test_thick_horizontal_and_vertical_runs_collapse_to_centerlines() -> None:
    horizontal = trace_orthogonal_routes(
        _png(40, 40, lambda draw: draw.rectangle((4, 10, 30, 12), fill=0)),
        detections=[],
        texts=[],
    )
    vertical = trace_orthogonal_routes(
        _png(40, 40, lambda draw: draw.rectangle((20, 4, 22, 30), fill=0)),
        detections=[],
        texts=[],
    )

    assert [route.points for route in horizontal.routes] == [((4.0, 11.0), (30.0, 11.0))]
    assert [route.points for route in vertical.routes] == [((21.0, 4.0), (21.0, 30.0))]
    assert horizontal.issues == ()
    assert vertical.issues == ()


def test_contiguous_collinear_ink_is_one_route() -> None:
    def draw(draw: ImageDraw.ImageDraw) -> None:
        draw.rectangle((2, 5, 15, 6), fill=0)
        draw.rectangle((16, 5, 35, 6), fill=0)

    result = trace_orthogonal_routes(_png(40, 20, draw), detections=[], texts=[])

    assert [route.points for route in result.routes] == [((2.0, 5.5), (35.0, 5.5))]


def test_detector_and_ocr_boxes_are_masked_without_bridging() -> None:
    image_bytes = _png(60, 40, lambda draw: draw.rectangle((2, 19, 57, 20), fill=0))
    detection = _detection(20.0, 10.0, 10.0, 20.0)
    other_detection = _detection(2.0, 2.0, 5.0, 5.0, "vessel")
    text = _text(40.0, 15.0, 8.0, 9.0)
    other_text = _text(50.0, 2.0, 5.0, 3.0, "V-101")

    result = trace_orthogonal_routes(
        image_bytes,
        detections=[detection, other_detection],
        texts=[text, other_text],
    )
    shuffled = trace_orthogonal_routes(
        image_bytes,
        detections=[other_detection, detection],
        texts=[other_text, text],
    )

    assert [route.points for route in result.routes] == [
        ((2.0, 19.5), (19.0, 19.5)),
        ((30.0, 19.5), (39.0, 19.5)),
        ((48.0, 19.5), (57.0, 19.5)),
    ]
    assert result.model_dump_json(by_alias=True) == shuffled.model_dump_json(by_alias=True)


def test_collinear_gap_is_not_merged_and_has_an_explicit_issue() -> None:
    def draw(draw: ImageDraw.ImageDraw) -> None:
        draw.rectangle((2, 9, 20, 10), fill=0)
        draw.rectangle((24, 9, 44, 10), fill=0)

    result = trace_orthogonal_routes(_png(50, 20, draw), detections=[], texts=[])

    assert [route.points for route in result.routes] == [
        ((2.0, 9.5), (20.0, 9.5)),
        ((24.0, 9.5), (44.0, 9.5)),
    ]
    assert [issue.code for issue in result.issues] == ["collinear_route_gap"]
    assert set(result.issues[0].observation_ids) == {route.observation_id for route in result.routes}


def test_diagonal_stroke_is_an_issue_not_an_orthogonal_route() -> None:
    result = trace_orthogonal_routes(
        _png(34, 34, lambda draw: draw.line((2, 2, 30, 30), fill=0, width=1)),
        detections=[],
        texts=[],
    )

    assert result.routes == ()
    assert result.connections == ()
    assert [issue.code for issue in result.issues] == ["non_orthogonal_stroke"]
    assert result.issues[0].region == PixelBox(x=2.0, y=2.0, width=29.0, height=29.0)


def test_shallow_diagonal_is_not_promoted_to_horizontal_routes() -> None:
    result = trace_orthogonal_routes(
        _png(42, 20, lambda draw: draw.line((2, 2, 38, 6), fill=0)),
        detections=[],
        texts=[],
    )

    assert result.routes == ()
    assert result.connections == ()
    assert [issue.code for issue in result.issues] == ["non_orthogonal_stroke"]


def test_crossing_is_an_observation_with_both_route_references() -> None:
    def draw(draw: ImageDraw.ImageDraw) -> None:
        draw.line((2, 20, 38, 20), fill=0)
        draw.line((20, 2, 20, 38), fill=0)

    result = trace_orthogonal_routes(_png(41, 41, draw), detections=[], texts=[])

    assert len(result.routes) == 2
    assert len(result.connections) == 1
    crossing = result.connections[0]
    assert crossing.kind == "crossing"
    assert crossing.point == (20.0, 20.0)
    assert set(crossing.route_ids) == {route.observation_id for route in result.routes}


def test_thick_crossing_has_one_deterministic_observation() -> None:
    def draw(draw: ImageDraw.ImageDraw) -> None:
        draw.line((2, 20, 38, 20), fill=0, width=3)
        draw.line((20, 2, 20, 38), fill=0, width=3)

    result = trace_orthogonal_routes(_png(41, 41, draw), detections=[], texts=[])

    assert len(result.routes) == 2
    assert [(connection.kind, connection.point) for connection in result.connections] == [
        ("crossing", (20.0, 20.0))
    ]


def test_t_observation_is_distinct_from_a_crossing() -> None:
    def draw(draw: ImageDraw.ImageDraw) -> None:
        draw.line((2, 20, 38, 20), fill=0)
        draw.line((20, 2, 20, 20), fill=0)

    result = trace_orthogonal_routes(_png(41, 41, draw), detections=[], texts=[])

    assert len(result.routes) == 2
    assert len(result.connections) == 1
    observation = result.connections[0]
    assert observation.kind == "t_junction"
    assert observation.point == (20.0, 20.0)
    assert set(observation.route_ids) == {route.observation_id for route in result.routes}


def test_thin_t_branch_on_thick_host_is_not_a_crossing() -> None:
    def draw(draw: ImageDraw.ImageDraw) -> None:
        draw.line((2, 20, 45, 20), fill=0, width=3)
        draw.line((20, 2, 20, 45), fill=0, width=3)
        draw.line((35, 20, 35, 40), fill=0)

    result = trace_orthogonal_routes(_png(50, 50, draw), detections=[], texts=[])

    assert [(connection.kind, connection.point) for connection in result.connections] == [
        ("crossing", (20.0, 20.0)),
        ("t_junction", (35.0, 20.0)),
    ]
    assert result.issues == ()


def test_short_runs_and_empty_images_are_explicit_and_deterministic() -> None:
    short = trace_orthogonal_routes(
        _png(20, 20, lambda draw: draw.line((2, 10, 6, 10), fill=0)),
        detections=[],
        texts=[],
    )
    empty = trace_orthogonal_routes(_png(20, 20), detections=[], texts=[])

    assert short.routes == ()
    assert [issue.code for issue in short.issues] == ["short_run"]
    assert empty.routes == ()
    assert empty.connections == ()
    assert empty.issues == ()


def test_geometry_rejects_bad_limits_out_of_image_masks_and_corrupt_images() -> None:
    image_bytes = _png(20, 20)
    with pytest.raises(ValueError, match="min_run_length"):
        trace_orthogonal_routes(image_bytes, detections=[], texts=[], min_run_length=0)
    with pytest.raises(ValueError, match="pixel limit"):
        trace_orthogonal_routes(image_bytes, detections=[], texts=[], max_pixels=399)
    with pytest.raises(ValueError, match="outside image"):
        trace_orthogonal_routes(
            image_bytes,
            detections=[_detection(19.0, 1.0, 2.0, 2.0)],
            texts=[],
        )
    with pytest.raises(ValueError, match="decode"):
        trace_orthogonal_routes(b"not an image", detections=[], texts=[])


def test_fresh_process_geometry_replay_is_byte_identical() -> None:
    root = Path(__file__).resolve().parents[2]
    program = """
from io import BytesIO
from PIL import Image, ImageDraw
from agentcad.raster_geometry import trace_orthogonal_routes
image = Image.new('L', (41, 41), 255)
draw = ImageDraw.Draw(image)
draw.line((2, 20, 38, 20), fill=0, width=3)
draw.line((20, 2, 20, 38), fill=0, width=3)
output = BytesIO()
image.save(output, format='PNG')
result = trace_orthogonal_routes(output.getvalue(), detections=[], texts=[])
print(result.model_dump_json(by_alias=True))
"""
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(root / "backend")

    runs = [
        subprocess.run(
            [sys.executable, "-c", program],
            cwd=root,
            env=environment,
            check=True,
            capture_output=True,
            text=True,
        )
        for _ in range(2)
    ]

    assert runs[0].stdout == runs[1].stdout
    assert runs[0].stderr == runs[1].stderr == ""
    assert '"kind":"crossing"' in runs[0].stdout
