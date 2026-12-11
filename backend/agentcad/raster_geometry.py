from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from .raster_models import (
    MAX_RASTER_PIXELS,
    PixelBox,
    RasterConnectionObservation,
    RasterDetection,
    RasterGeometryResult,
    RasterIssue,
    RasterRoute,
    RasterTextObservation,
    _load_raster_pixels,
    _validate_box,
    _validate_score,
)

_INK_THRESHOLD = 128


def quantized_point_rect_distance(point: tuple[float, float], box: PixelBox) -> float:
    if not isinstance(point, (tuple, list)) or len(point) != 2:
        raise ValueError("point must contain exactly two coordinates")
    if any(
        isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
        for value in point
    ):
        raise ValueError("point coordinates must be finite numbers")
    if not isinstance(box, PixelBox):
        raise ValueError("box must be a PixelBox")
    dx = max(box.x - point[0], 0.0, point[0] - (box.x + box.width))
    dy = max(box.y - point[1], 0.0, point[1] - (box.y + box.height))
    return round(math.hypot(dx, dy), 6)


def nearest_observation_ids(
    point: tuple[float, float],
    observations: Iterable[RasterDetection | RasterTextObservation],
) -> tuple[str, ...]:
    minimum: float | None = None
    nearest: list[str] = []
    for observation in observations:
        distance = quantized_point_rect_distance(point, observation.box)
        if minimum is None or distance < minimum:
            minimum = distance
            nearest = [observation.observation_id]
        elif distance == minimum:
            nearest.append(observation.observation_id)
    return tuple(sorted(nearest))


@dataclass(frozen=True)
class _Run:
    axis: Literal["horizontal", "vertical"]
    fixed: int
    start: int
    end: int


@dataclass(frozen=True)
class _Band:
    axis: Literal["horizontal", "vertical"]
    start: int
    end: int
    first_fixed: int
    last_fixed: int

    @property
    def center(self) -> float:
        return (self.first_fixed + self.last_fixed) / 2.0


def _mask_box(ink: bytearray, width: int, box: PixelBox) -> None:
    left = math.floor(box.x)
    top = math.floor(box.y)
    right = math.ceil(box.x + box.width)
    bottom = math.ceil(box.y + box.height)
    blank = bytes(right - left)
    for y in range(top, bottom):
        offset = y * width + left
        ink[offset : offset + right - left] = blank


def _horizontal_runs(ink: bytearray, width: int, height: int) -> list[_Run]:
    runs: list[_Run] = []
    for y in range(height):
        row_offset = y * width
        x = 0
        while x < width:
            while x < width and not ink[row_offset + x]:
                x += 1
            start = x
            while x < width and ink[row_offset + x]:
                x += 1
            if x > start:
                runs.append(_Run("horizontal", y, start, x - 1))
    return runs


def _vertical_runs(ink: bytearray, width: int, height: int) -> list[_Run]:
    runs: list[_Run] = []
    for x in range(width):
        y = 0
        while y < height:
            while y < height and not ink[y * width + x]:
                y += 1
            start = y
            while y < height and ink[y * width + x]:
                y += 1
            if y > start:
                runs.append(_Run("vertical", x, start, y - 1))
    return runs


def _claim_band(unclaimed: bytearray, width: int, band: _Band) -> None:
    for fixed in range(band.first_fixed, band.last_fixed + 1):
        for point in range(band.start, band.end + 1):
            index = fixed * width + point if band.axis == "horizontal" else point * width + fixed
            unclaimed[index] = 0


def _collapse_runs(runs: list[_Run]) -> list[_Band]:
    grouped: dict[tuple[str, int, int], list[int]] = {}
    for run in runs:
        grouped.setdefault((run.axis, run.start, run.end), []).append(run.fixed)

    bands: list[_Band] = []
    for (axis, start, end), fixed_values in sorted(grouped.items()):
        ordered = sorted(fixed_values)
        first = previous = ordered[0]
        for fixed in ordered[1:] + [ordered[-1] + 2]:
            if fixed == previous + 1:
                previous = fixed
                continue
            bands.append(_Band(axis, start, end, first, previous))
            first = previous = fixed
    return _merge_collinear_bands(bands)


def _merge_collinear_bands(bands: list[_Band]) -> list[_Band]:
    merged: list[_Band] = []
    for band in sorted(
        bands,
        key=lambda item: (item.axis, item.center, item.start, item.end, item.first_fixed),
    ):
        if merged:
            previous = merged[-1]
            spans_touch = band.start <= previous.end + 1
            thickness_touches = band.first_fixed <= previous.last_fixed + 1
            if (
                previous.axis == band.axis
                and previous.center == band.center
                and spans_touch
                and thickness_touches
            ):
                merged[-1] = _Band(
                    previous.axis,
                    min(previous.start, band.start),
                    max(previous.end, band.end),
                    min(previous.first_fixed, band.first_fixed),
                    max(previous.last_fixed, band.last_fixed),
                )
                continue
        merged.append(band)
    return merged


def _without_staggered_bands(bands: list[_Band]) -> list[_Band]:
    rejected: set[_Band] = set()
    for axis in ("horizontal", "vertical"):
        active: list[_Band] = []
        ordered = sorted(
            (band for band in bands if band.axis == axis),
            key=lambda band: (band.first_fixed, band.last_fixed, band.start, band.end),
        )
        for band in ordered:
            active = [
                candidate
                for candidate in active
                if candidate.last_fixed + 1 >= band.first_fixed
            ]
            for candidate in active:
                spans_touch = max(candidate.start, band.start) <= min(candidate.end, band.end) + 1
                if candidate.center != band.center and spans_touch:
                    rejected.add(candidate)
                    rejected.add(band)
            active.append(band)
    return [band for band in bands if band not in rejected]


def _route_for_band(band: _Band) -> RasterRoute:
    center = band.center
    if band.axis == "horizontal":
        points = ((float(band.start), center), (float(band.end), center))
    else:
        points = ((center, float(band.start)), (center, float(band.end)))
    return RasterRoute(points=points)


def _gap_issues(
    band_routes: list[tuple[_Band, RasterRoute]],
) -> list[RasterIssue]:
    issues: list[RasterIssue] = []
    for axis in ("horizontal", "vertical"):
        groups: dict[float, list[tuple[_Band, RasterRoute]]] = {}
        for band, route in band_routes:
            if band.axis == axis:
                groups.setdefault(band.center, []).append((band, route))
        for center, entries in groups.items():
            entries.sort(key=lambda entry: (entry[0].start, entry[0].end))
            for (left, left_route), (right, right_route) in zip(
                entries, entries[1:], strict=False
            ):
                gap = right.start - left.end - 1
                if gap > 0:
                    issues.append(
                        RasterIssue(
                            code="collinear_route_gap",
                            message=(
                                f"Observed {gap} pixel gap on {axis} center {center:.6f}; "
                                "routes were not bridged."
                            ),
                            observation_ids=(left_route.observation_id, right_route.observation_id),
                        )
                    )
    return issues


def _connection_observations(
    band_routes: list[tuple[_Band, RasterRoute]],
) -> list[RasterConnectionObservation]:
    horizontal = [entry for entry in band_routes if entry[0].axis == "horizontal"]
    vertical = [entry for entry in band_routes if entry[0].axis == "vertical"]
    observations: dict[str, RasterConnectionObservation] = {}
    for horizontal_band, horizontal_route in horizontal:
        for vertical_band, vertical_route in vertical:
            x = vertical_band.center
            y = horizontal_band.center
            if not (
                horizontal_band.start <= x <= horizontal_band.end
                and vertical_band.start <= y <= vertical_band.end
            ):
                continue
            horizontal_passes = (
                horizontal_band.start < vertical_band.first_fixed
                and horizontal_band.end > vertical_band.last_fixed
            )
            vertical_passes = (
                vertical_band.start < horizontal_band.first_fixed
                and vertical_band.end > horizontal_band.last_fixed
            )
            if not horizontal_passes and not vertical_passes:
                continue
            kind = "crossing" if horizontal_passes and vertical_passes else "t_junction"
            observation = RasterConnectionObservation(
                kind=kind,
                point=(x, y),
                route_ids=(horizontal_route.observation_id, vertical_route.observation_id),
            )
            observations[observation.observation_id] = observation
    return list(observations.values())


def _component_issue(
    component: list[int], width: int, min_run_length: int
) -> RasterIssue:
    xs = [index % width for index in component]
    ys = [index // width for index in component]
    left, right = min(xs), max(xs)
    top, bottom = min(ys), max(ys)
    region = PixelBox(
        x=float(left),
        y=float(top),
        width=float(right - left + 1),
        height=float(bottom - top + 1),
    )
    if left == right or top == bottom:
        return RasterIssue(
            code="short_run",
            message=f"Orthogonal ink run is shorter than min_run_length={min_run_length}.",
            severity="info",
            region=region,
        )
    return RasterIssue(
        code="non_orthogonal_stroke",
        message="Unclaimed ink has extent in both axes and was not promoted to an orthogonal route.",
        region=region,
    )


def _unclaimed_issues(
    unclaimed: bytearray, width: int, height: int, min_run_length: int
) -> list[RasterIssue]:
    issues: list[RasterIssue] = []
    for index in range(width * height):
        if not unclaimed[index]:
            continue
        unclaimed[index] = 0
        stack = [index]
        component: list[int] = []
        while stack:
            current = stack.pop()
            component.append(current)
            x = current % width
            y = current // width
            for neighbor_y in range(max(0, y - 1), min(height, y + 2)):
                for neighbor_x in range(max(0, x - 1), min(width, x + 2)):
                    neighbor = neighbor_y * width + neighbor_x
                    if neighbor != current and unclaimed[neighbor]:
                        unclaimed[neighbor] = 0
                        stack.append(neighbor)
        issues.append(_component_issue(component, width, min_run_length))
    return issues


def trace_orthogonal_routes(
    image_bytes: bytes,
    *,
    detections: list[RasterDetection],
    texts: list[RasterTextObservation],
    min_run_length: int = 8,
    max_pixels: int = MAX_RASTER_PIXELS,
) -> RasterGeometryResult:
    if (
        isinstance(min_run_length, bool)
        or not isinstance(min_run_length, int)
        or min_run_length < 1
    ):
        raise ValueError("min_run_length must be a positive integer")
    width, height, image_sha256, pixels = _load_raster_pixels(
        image_bytes, max_pixels=max_pixels
    )
    ink = bytearray(1 if value < _INK_THRESHOLD else 0 for value in pixels)

    masks = sorted((*detections, *texts), key=lambda observation: observation.observation_id)
    for observation in masks:
        if not isinstance(observation, (RasterDetection, RasterTextObservation)):
            raise ValueError("masks must be raster detections or text observations")
        _validate_box(observation.box, width, height)
        _validate_score(observation.score)
        _mask_box(ink, width, observation.box)

    runs = _horizontal_runs(ink, width, height) + _vertical_runs(ink, width, height)
    qualifying_runs = [
        run for run in runs if run.end - run.start + 1 >= min_run_length
    ]
    bands = _without_staggered_bands(_collapse_runs(qualifying_runs))
    unclaimed = bytearray(ink)
    for band in bands:
        _claim_band(unclaimed, width, band)

    band_routes = [(band, _route_for_band(band)) for band in bands]
    issues = _gap_issues(band_routes)
    issues.extend(_unclaimed_issues(unclaimed, width, height, min_run_length))
    return RasterGeometryResult(
        image_sha256=image_sha256,
        width=width,
        height=height,
        routes=tuple(route for _, route in band_routes),
        connections=tuple(_connection_observations(band_routes)),
        issues=tuple(issues),
    )
