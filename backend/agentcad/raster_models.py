from __future__ import annotations

import hashlib
import json
import math
from io import BytesIO
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, field_validator

RASTER_PACKET_SCHEMA = "pid-agent.raster-extraction/1"
RASTER_GEOMETRY_SCHEMA = "pid-agent.raster-geometry/1"
RASTER_PROCEDURE_VERSION = "raster-orthogonal-runs/1"
MAX_RASTER_PIXELS = 40_000_000
MAX_RASTER_BYTES = 128 * 1024 * 1024
MAX_PACKET_OBSERVATIONS = 100_000
MAX_ROUTE_POINTS = 1_000_000
MAX_TEXT_CHARACTERS = 16_384

_SHA256_PATTERN = r"^[0-9a-f]{64}$"
_CLASS_KEY_PATTERN = r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$"
_ISSUE_CODE_PATTERN = r"^[a-z][a-z0-9_]*$"


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class PixelBox(_StrictModel):
    x: StrictFloat = Field(ge=0.0, allow_inf_nan=False)
    y: StrictFloat = Field(ge=0.0, allow_inf_nan=False)
    width: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    height: StrictFloat = Field(gt=0.0, allow_inf_nan=False)


_RasterPoint = tuple[StrictFloat, StrictFloat]


def _normalized_json_value(value: Any) -> Any:
    if isinstance(value, float):
        return 0.0 if value == 0.0 else value
    if isinstance(value, dict):
        return {key: _normalized_json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_normalized_json_value(item) for item in value]
    return value


def _content_observation_id(prefix: str, payload: dict[str, Any]) -> str:
    normalized = _normalized_json_value(payload)
    encoded = json.dumps(
        normalized,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return f"{prefix}_{hashlib.sha256(encoded).hexdigest()}"


class _RasterObservation(_StrictModel):
    observation_id: str = ""

    _identity_prefix: ClassVar[str]

    def model_post_init(self, __context: Any) -> None:
        expected = self._derived_observation_id()
        if self.observation_id and self.observation_id != expected:
            raise ValueError("observation_id must be derived from normalized content")
        object.__setattr__(self, "observation_id", expected)

    def _derived_observation_id(self) -> str:
        payload = self.model_dump(mode="json", exclude={"observation_id"})
        for field_name in ("route_ids", "observation_ids"):
            if field_name in payload:
                payload[field_name] = sorted(payload[field_name])
        return _content_observation_id(self._identity_prefix, payload)


class RasterDetection(_RasterObservation):
    box: PixelBox
    class_key: str = Field(min_length=1, pattern=_CLASS_KEY_PATTERN, strict=True)
    score: StrictFloat = Field(ge=0.0, le=1.0, allow_inf_nan=False)

    _identity_prefix: ClassVar[str] = "raster_detection"


class RasterTextObservation(_RasterObservation):
    box: PixelBox
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARACTERS, strict=True)
    score: StrictFloat = Field(ge=0.0, le=1.0, allow_inf_nan=False)

    _identity_prefix: ClassVar[str] = "raster_text"

    @field_validator("text")
    @classmethod
    def _text_must_have_content(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("raster text must contain non-whitespace content")
        return value


class RasterRoute(_RasterObservation):
    points: tuple[_RasterPoint, ...] = Field(min_length=2)

    _identity_prefix: ClassVar[str] = "raster_route"

    def model_post_init(self, __context: Any) -> None:
        _validate_orthogonal_points(self.points)
        super().model_post_init(__context)


class RasterConnectionObservation(_RasterObservation):
    kind: Literal["crossing", "t_junction"]
    point: _RasterPoint
    route_ids: tuple[str, ...] = Field(min_length=2)

    _identity_prefix: ClassVar[str] = "raster_connection"

    @field_validator("route_ids")
    @classmethod
    def _normalize_route_ids(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not isinstance(item, str) or not item for item in value):
            raise ValueError("route references must be non-empty strings")
        if len(set(value)) != len(value):
            raise ValueError("route references must be unique")
        return tuple(sorted(value))


class RasterIssue(_RasterObservation):
    code: str = Field(min_length=1, pattern=_ISSUE_CODE_PATTERN, strict=True)
    message: str = Field(min_length=1, strict=True)
    severity: Literal["info", "warning", "error"] = "warning"
    observation_ids: tuple[str, ...] = ()
    region: PixelBox | None = None

    _identity_prefix: ClassVar[str] = "raster_issue"

    @field_validator("observation_ids")
    @classmethod
    def _normalize_observation_ids(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not isinstance(item, str) or not item for item in value):
            raise ValueError("issue references must be non-empty strings")
        if len(set(value)) != len(value):
            raise ValueError("issue references must be unique")
        return tuple(sorted(value))


def _sorted_observations(items: tuple[Any, ...]) -> tuple[Any, ...]:
    return tuple(sorted(items, key=lambda item: item.observation_id))


class RasterExtractionPackage(_StrictModel):
    schema_: Literal[RASTER_PACKET_SCHEMA] = Field(alias="schema")
    source_sha256: str = Field(pattern=_SHA256_PATTERN, strict=True)
    image_sha256: str = Field(pattern=_SHA256_PATTERN, strict=True)
    page: int = Field(ge=1, strict=True)
    width: int = Field(gt=0, strict=True)
    height: int = Field(gt=0, strict=True)
    coordinate_frame: Literal["pixels"] = "pixels"
    extractor_version: str = Field(min_length=1, strict=True)
    procedure_version: str = Field(min_length=1, strict=True)
    checkpoint_sha256: str | None = Field(default=None, pattern=_SHA256_PATTERN, strict=True)
    checkpoint_model: str | None = Field(default=None, min_length=1, strict=True)
    ocr_engine: str | None = Field(default=None, min_length=1, strict=True)
    ocr_version: str | None = Field(default=None, min_length=1, strict=True)
    registry_fingerprint: str = Field(pattern=_SHA256_PATTERN, strict=True)
    class_map_sha256: str = Field(pattern=_SHA256_PATTERN, strict=True)
    detections: tuple[RasterDetection, ...] = ()
    texts: tuple[RasterTextObservation, ...] = ()
    routes: tuple[RasterRoute, ...] = ()
    connections: tuple[RasterConnectionObservation, ...] = ()
    issues: tuple[RasterIssue, ...] = ()

    @property
    def schema(self) -> str:
        return self.schema_

    def model_post_init(self, __context: Any) -> None:
        if (self.checkpoint_sha256 is None) != (self.checkpoint_model is None):
            raise ValueError("checkpoint_sha256 and checkpoint_model must be provided together")
        if (self.ocr_engine is None) != (self.ocr_version is None):
            raise ValueError("OCR engine and version must be provided together")
        for field_name in ("detections", "texts", "routes", "connections", "issues"):
            object.__setattr__(self, field_name, _sorted_observations(getattr(self, field_name)))


class RasterGeometryResult(_StrictModel):
    schema_: Literal[RASTER_GEOMETRY_SCHEMA] = Field(default=RASTER_GEOMETRY_SCHEMA, alias="schema")
    image_sha256: str = Field(pattern=_SHA256_PATTERN, strict=True)
    width: int = Field(gt=0, strict=True)
    height: int = Field(gt=0, strict=True)
    coordinate_frame: Literal["pixels"] = "pixels"
    procedure_version: Literal[RASTER_PROCEDURE_VERSION] = RASTER_PROCEDURE_VERSION
    routes: tuple[RasterRoute, ...] = ()
    connections: tuple[RasterConnectionObservation, ...] = ()
    issues: tuple[RasterIssue, ...] = ()

    @property
    def schema(self) -> str:
        return self.schema_

    def model_post_init(self, __context: Any) -> None:
        object.__setattr__(
            self,
            "routes",
            tuple(sorted(self.routes, key=lambda route: (route.points, route.observation_id))),
        )
        object.__setattr__(
            self,
            "connections",
            tuple(
                sorted(
                    self.connections,
                    key=lambda connection: (
                        connection.kind,
                        connection.point,
                        connection.route_ids,
                        connection.observation_id,
                    ),
                )
            ),
        )
        object.__setattr__(self, "issues", _sorted_observations(self.issues))


def _is_sha256(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


def _require_sha256(value: Any, field_name: str) -> None:
    if not _is_sha256(value):
        raise ValueError(f"{field_name} must be a lowercase SHA-256 digest")


def _load_raster_pixels(
    image_bytes: bytes, *, max_pixels: int = MAX_RASTER_PIXELS
) -> tuple[int, int, str, bytes]:
    if not isinstance(image_bytes, bytes) or not image_bytes:
        raise ValueError("could not decode raster image: input must be non-empty bytes")
    if len(image_bytes) > MAX_RASTER_BYTES:
        raise ValueError("raster byte limit exceeded")
    if isinstance(max_pixels, bool) or not isinstance(max_pixels, int) or max_pixels < 1:
        raise ValueError("max_pixels must be a positive integer")

    image_sha256 = hashlib.sha256(image_bytes).hexdigest()
    from PIL import Image

    try:
        image = Image.open(BytesIO(image_bytes))
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise ValueError("could not decode raster image") from exc

    with image:
        width, height = image.size
        if width < 1 or height < 1:
            raise ValueError("raster dimensions must be positive")
        if width * height > max_pixels:
            raise ValueError(f"raster pixel limit exceeded: {width * height} > {max_pixels}")
        try:
            image.load()
            pixels = image.convert("L").tobytes()
        except (OSError, SyntaxError, ValueError) as exc:
            raise ValueError("could not decode raster image pixels") from exc
    return width, height, image_sha256, pixels


def _validate_box(box: Any, image_width: int, image_height: int) -> None:
    if not isinstance(box, PixelBox):
        raise ValueError("observation box must be a PixelBox")
    values = (box.x, box.y, box.width, box.height)
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) for value in values):
        raise ValueError("PixelBox values must be numeric")
    if not all(math.isfinite(value) for value in values):
        raise ValueError("PixelBox values must be finite")
    if box.x < 0 or box.y < 0 or box.width <= 0 or box.height <= 0:
        raise ValueError("PixelBox coordinates must be non-negative and sizes positive")
    if box.x + box.width > image_width or box.y + box.height > image_height:
        raise ValueError("PixelBox is outside image dimensions")


def _validate_point(point: Any, image_width: int, image_height: int) -> None:
    if not isinstance(point, (tuple, list)) or len(point) != 2:
        raise ValueError("raster point must contain exactly two coordinates")
    if any(
        isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
        for value in point
    ):
        raise ValueError("raster point coordinates must be finite numbers")
    x, y = point
    if x < 0 or y < 0 or x > image_width or y > image_height:
        raise ValueError("raster point is outside image dimensions")


def _validate_orthogonal_points(points: Any) -> None:
    if not isinstance(points, (tuple, list)) or len(points) < 2:
        raise ValueError("raster route requires at least two points")
    for first, second in zip(points, points[1:], strict=False):
        if not isinstance(first, (tuple, list)) or not isinstance(second, (tuple, list)):
            raise ValueError("raster route points must be coordinate pairs")
        if len(first) != 2 or len(second) != 2:
            raise ValueError("raster route points must be coordinate pairs")
        dx = second[0] - first[0]
        dy = second[1] - first[1]
        if dx == 0 and dy == 0:
            raise ValueError("raster route contains a zero-length segment")
        if dx != 0 and dy != 0:
            raise ValueError("raster route must be orthogonal")


def _validate_score(score: Any) -> None:
    if (
        isinstance(score, bool)
        or not isinstance(score, (int, float))
        or not math.isfinite(score)
        or not 0.0 <= score <= 1.0
    ):
        raise ValueError("observation score must be finite and between zero and one")


def validate_raster_packet(
    packet: RasterExtractionPackage,
    *,
    image_bytes: bytes,
    source_bytes: bytes | None = None,
) -> None:
    if not isinstance(packet, RasterExtractionPackage):
        raise ValueError("packet must be a RasterExtractionPackage")
    if packet.schema_ != RASTER_PACKET_SCHEMA or packet.coordinate_frame != "pixels":
        raise ValueError("unsupported raster packet schema or coordinate frame")
    if isinstance(packet.page, bool) or not isinstance(packet.page, int) or packet.page < 1:
        raise ValueError("page must be a positive integer")
    if (
        isinstance(packet.width, bool)
        or isinstance(packet.height, bool)
        or not isinstance(packet.width, int)
        or not isinstance(packet.height, int)
        or packet.width < 1
        or packet.height < 1
    ):
        raise ValueError("raster dimensions must be positive integers")
    if packet.width * packet.height > MAX_RASTER_PIXELS:
        raise ValueError("raster pixel limit exceeded")
    for field_name in (
        "source_sha256",
        "image_sha256",
        "registry_fingerprint",
        "class_map_sha256",
    ):
        _require_sha256(getattr(packet, field_name), field_name)
    if packet.checkpoint_sha256 is not None:
        _require_sha256(packet.checkpoint_sha256, "checkpoint_sha256")
    if (packet.checkpoint_sha256 is None) != (packet.checkpoint_model is None):
        raise ValueError("checkpoint provenance is incomplete")
    if (packet.ocr_engine is None) != (packet.ocr_version is None):
        raise ValueError("OCR provenance is incomplete")

    groups = (packet.detections, packet.texts, packet.routes, packet.connections, packet.issues)
    observations = tuple(observation for group in groups for observation in group)
    if len(observations) > MAX_PACKET_OBSERVATIONS:
        raise ValueError("raster packet observation limit exceeded")
    route_point_count = sum(len(route.points) for route in packet.routes)
    if route_point_count > MAX_ROUTE_POINTS:
        raise ValueError("raster packet route-point limit exceeded")

    for detection in packet.detections:
        if not isinstance(detection, RasterDetection):
            raise ValueError("invalid raster detection")
        _validate_box(detection.box, packet.width, packet.height)
        _validate_score(detection.score)
    for text in packet.texts:
        if not isinstance(text, RasterTextObservation):
            raise ValueError("invalid raster text observation")
        _validate_box(text.box, packet.width, packet.height)
        _validate_score(text.score)
        if not text.text.strip() or len(text.text) > MAX_TEXT_CHARACTERS:
            raise ValueError("invalid raster text content")
    for route in packet.routes:
        if not isinstance(route, RasterRoute):
            raise ValueError("invalid raster route")
        _validate_orthogonal_points(route.points)
        for point in route.points:
            _validate_point(point, packet.width, packet.height)
    for connection in packet.connections:
        if not isinstance(connection, RasterConnectionObservation):
            raise ValueError("invalid raster connection observation")
        _validate_point(connection.point, packet.width, packet.height)
        if len(set(connection.route_ids)) != len(connection.route_ids):
            raise ValueError("route references must be unique")
        if connection.route_ids != tuple(sorted(connection.route_ids)):
            raise ValueError("noncanonical route_ids: route references must be sorted")
    for issue in packet.issues:
        if not isinstance(issue, RasterIssue):
            raise ValueError("invalid raster issue")
        if issue.region is not None:
            _validate_box(issue.region, packet.width, packet.height)
        if len(set(issue.observation_ids)) != len(issue.observation_ids):
            raise ValueError("issue references must be unique")
        if issue.observation_ids != tuple(sorted(issue.observation_ids)):
            raise ValueError("noncanonical observation_ids: issue references must be sorted")

    observation_ids = [observation.observation_id for observation in observations]
    if len(set(observation_ids)) != len(observation_ids):
        raise ValueError("duplicate observation ID in raster packet")

    route_ids = {route.observation_id for route in packet.routes}
    for connection in packet.connections:
        for route_id in connection.route_ids:
            if route_id not in route_ids:
                raise ValueError(f"dangling route reference: {route_id}")
    known_ids = set(observation_ids)
    for issue in packet.issues:
        for observation_id in issue.observation_ids:
            if observation_id not in known_ids:
                raise ValueError(f"dangling issue reference: {observation_id}")

    for observation in observations:
        if observation.observation_id != observation._derived_observation_id():
            raise ValueError("observation ID does not match normalized content")

    actual_image_sha256 = hashlib.sha256(image_bytes).hexdigest() if image_bytes else ""
    if packet.image_sha256 != actual_image_sha256:
        raise ValueError("image_sha256 does not match the supplied raster bytes")
    actual_source_bytes = source_bytes
    if actual_source_bytes is None:
        if packet.source_sha256 != packet.image_sha256:
            raise ValueError("source_bytes is required when source and raster hashes differ")
        actual_source_bytes = image_bytes
    if not isinstance(actual_source_bytes, bytes):
        raise ValueError("source_bytes must be bytes")
    if packet.source_sha256 != hashlib.sha256(actual_source_bytes).hexdigest():
        raise ValueError("source_sha256 does not match the supplied original-source bytes")
    width, height, _, _ = _load_raster_pixels(image_bytes)
    if (packet.width, packet.height) != (width, height):
        raise ValueError(
            f"packet dimensions do not match raster dimensions: {(packet.width, packet.height)} != {(width, height)}"
        )
