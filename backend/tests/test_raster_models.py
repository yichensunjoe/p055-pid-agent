from __future__ import annotations

import binascii
import hashlib
import math
import struct
from io import BytesIO

import pytest
from PIL import Image
from pydantic import ValidationError

from agentcad.raster_models import (
    PixelBox,
    RasterConnectionObservation,
    RasterDetection,
    RasterExtractionPackage,
    RasterIssue,
    RasterRoute,
    RasterTextObservation,
    validate_raster_packet,
)


def _image_bytes(width: int = 32, height: int = 24) -> bytes:
    output = BytesIO()
    Image.new("L", (width, height), 255).save(output, format="PNG")
    return output.getvalue()


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _packet(
    image_bytes: bytes,
    *,
    width: int = 32,
    height: int = 24,
    detections: tuple[RasterDetection, ...] = (),
    texts: tuple[RasterTextObservation, ...] = (),
    routes: tuple[RasterRoute, ...] = (),
    connections: tuple[RasterConnectionObservation, ...] = (),
    issues: tuple[RasterIssue, ...] = (),
    source_bytes: bytes | None = None,
) -> RasterExtractionPackage:
    image_sha256 = _sha256(image_bytes)
    source_sha256 = image_sha256 if source_bytes is None else _sha256(source_bytes)
    return RasterExtractionPackage(
        schema="pid-agent.raster-extraction/1",
        source_sha256=source_sha256,
        image_sha256=image_sha256,
        page=1,
        width=width,
        height=height,
        coordinate_frame="pixels",
        extractor_version="test-extractor/1",
        procedure_version="orthogonal-runs/1",
        checkpoint_sha256=_sha256(b"checkpoint"),
        checkpoint_model="test-detector/1",
        ocr_engine="test-ocr",
        ocr_version="1",
        registry_fingerprint=_sha256(b"registry"),
        class_map_sha256=_sha256(b"class-map"),
        detections=detections,
        texts=texts,
        routes=routes,
        connections=connections,
        issues=issues,
    )


def _crossing_observations() -> tuple[
    RasterDetection,
    RasterDetection,
    RasterTextObservation,
    RasterRoute,
    RasterRoute,
    RasterConnectionObservation,
]:
    first = RasterDetection(box=PixelBox(x=1.0, y=1.0, width=4.0, height=4.0), class_key="pump", score=0.9)
    second = RasterDetection(box=PixelBox(x=7.0, y=1.0, width=4.0, height=4.0), class_key="valve", score=0.8)
    text = RasterTextObservation(
        box=PixelBox(x=13.0, y=1.0, width=8.0, height=3.0),
        text="P-101",
        score=0.95,
    )
    horizontal = RasterRoute(points=((2.0, 10.0), (26.0, 10.0)))
    vertical = RasterRoute(points=((14.0, 6.0), (14.0, 20.0)))
    crossing = RasterConnectionObservation(
        kind="crossing",
        point=(14.0, 10.0),
        route_ids=(vertical.observation_id, horizontal.observation_id),
    )
    return first, second, text, horizontal, vertical, crossing


def test_packet_round_trip_and_normalized_observation_ids() -> None:
    first, second, text, horizontal, vertical, crossing = _crossing_observations()
    issue = RasterIssue(
        code="manual_review",
        message="Review the observed crossing.",
        observation_ids=(text.observation_id, first.observation_id),
    )
    image_bytes = _image_bytes()
    packet = _packet(
        image_bytes,
        detections=(first, second),
        texts=(text,),
        routes=(horizontal, vertical),
        connections=(crossing,),
        issues=(issue,),
    )

    validate_raster_packet(packet, image_bytes=image_bytes)
    restored = RasterExtractionPackage.model_validate_json(packet.model_dump_json(by_alias=True))
    validate_raster_packet(restored, image_bytes=image_bytes)

    assert restored == packet
    assert packet.schema == "pid-agent.raster-extraction/1"
    assert first.observation_id.startswith("raster_detection_")
    assert text.observation_id.startswith("raster_text_")
    assert horizontal.observation_id.startswith("raster_route_")
    assert crossing.observation_id.startswith("raster_connection_")
    assert issue.observation_id.startswith("raster_issue_")
    assert crossing.route_ids == tuple(sorted((horizontal.observation_id, vertical.observation_id)))


def test_shuffled_input_identity_is_byte_stable() -> None:
    first, second, text, horizontal, vertical, crossing = _crossing_observations()
    issue = RasterIssue(
        code="manual_review",
        message="Review the observed crossing.",
        observation_ids=(text.observation_id, first.observation_id),
    )
    image_bytes = _image_bytes()
    left = _packet(
        image_bytes,
        detections=(first, second),
        texts=(text,),
        routes=(horizontal, vertical),
        connections=(crossing,),
        issues=(issue,),
    )
    right = _packet(
        image_bytes,
        detections=(second, first),
        texts=(text,),
        routes=(vertical, horizontal),
        connections=(crossing,),
        issues=(issue,),
    )

    assert left.model_dump_json(by_alias=True) == right.model_dump_json(by_alias=True)
    assert first.observation_id == RasterDetection(
        box=first.box,
        class_key=first.class_key,
        score=first.score,
    ).observation_id


def test_observation_id_cannot_be_supplied_by_a_caller() -> None:
    with pytest.raises(ValidationError, match="normalized content"):
        RasterDetection(
            box=PixelBox(x=1.0, y=1.0, width=2.0, height=2.0),
            class_key="pump",
            score=0.9,
            observation_id="caller-selected-id",
        )


@pytest.mark.parametrize(
    "overrides",
    [
        {"x": -0.1},
        {"y": -1.0},
        {"x": math.nan},
        {"y": math.inf},
        {"width": 0.0},
        {"height": -1.0},
        {"width": math.nan},
        {"height": math.inf},
    ],
)
def test_pixel_box_rejects_malformed_and_non_finite_values(overrides: dict[str, float]) -> None:
    values = {"x": 1.0, "y": 1.0, "width": 2.0, "height": 2.0}
    values.update(overrides)
    with pytest.raises(ValidationError):
        PixelBox(**values)


@pytest.mark.parametrize("score", [-0.001, 1.001, math.nan, math.inf, -math.inf])
def test_detection_and_text_scores_are_finite_unit_intervals(score: float) -> None:
    box = PixelBox(x=1.0, y=1.0, width=2.0, height=2.0)
    with pytest.raises(ValidationError):
        RasterDetection(box=box, class_key="pump", score=score)
    with pytest.raises(ValidationError):
        RasterTextObservation(box=box, text="P-101", score=score)


@pytest.mark.parametrize("value", [True, "1.0"])
def test_numeric_observation_fields_reject_booleans_and_strings(value: object) -> None:
    with pytest.raises(ValidationError):
        PixelBox(x=value, y=1.0, width=2.0, height=2.0)
    with pytest.raises(ValidationError):
        RasterDetection(
            box=PixelBox(x=1.0, y=1.0, width=2.0, height=2.0),
            class_key="pump",
            score=value,
        )
    with pytest.raises(ValidationError):
        RasterRoute(points=((0.0, 0.0), (value, 0.0)))


def test_validator_rechecks_scores_after_unchecked_model_copy() -> None:
    detection = RasterDetection(
        box=PixelBox(x=1.0, y=1.0, width=2.0, height=2.0),
        class_key="pump",
        score=0.9,
    ).model_copy(update={"score": math.nan})
    packet = _packet(_image_bytes(), detections=(detection,))

    with pytest.raises(ValueError, match="score"):
        validate_raster_packet(packet, image_bytes=_image_bytes())


def test_duplicate_observation_ids_fail_closed() -> None:
    detection = RasterDetection(
        box=PixelBox(x=1.0, y=1.0, width=2.0, height=2.0),
        class_key="pump",
        score=0.9,
    )
    image_bytes = _image_bytes()
    packet = _packet(image_bytes, detections=(detection, detection))

    with pytest.raises(ValueError, match="duplicate observation ID"):
        validate_raster_packet(packet, image_bytes=image_bytes)


def test_packet_source_and_identity_validation() -> None:
    image_bytes = _image_bytes()
    packet = _packet(image_bytes)

    with pytest.raises(ValueError, match="image_sha256"):
        validate_raster_packet(
            packet.model_copy(update={"image_sha256": "0" * 64}),
            image_bytes=image_bytes,
        )
    payload = packet.model_dump(by_alias=True)
    payload["source_sha256"] = "bad"
    with pytest.raises(ValidationError, match="source_sha256"):
        RasterExtractionPackage.model_validate(payload)
    with pytest.raises(ValueError, match="image_sha256"):
        validate_raster_packet(packet, image_bytes=_image_bytes() + b"changed")


def test_distinct_original_source_requires_matching_source_bytes() -> None:
    image_bytes = _image_bytes()
    source_bytes = b"original single-page PDF source"
    packet = _packet(image_bytes, source_bytes=source_bytes)

    with pytest.raises(ValueError, match="source_bytes is required"):
        validate_raster_packet(packet, image_bytes=image_bytes)

    validate_raster_packet(packet, image_bytes=image_bytes, source_bytes=source_bytes)


def test_same_file_source_rejects_explicit_source_drift() -> None:
    image_bytes = _image_bytes()
    packet = _packet(image_bytes)

    validate_raster_packet(packet, image_bytes=image_bytes, source_bytes=image_bytes)
    with pytest.raises(ValueError, match="source_sha256"):
        validate_raster_packet(packet, image_bytes=image_bytes, source_bytes=b"drifted source")


def test_distinct_original_source_rejects_content_drift() -> None:
    image_bytes = _image_bytes()
    packet = _packet(image_bytes, source_bytes=b"expected original source")

    with pytest.raises(ValueError, match="source_sha256"):
        validate_raster_packet(packet, image_bytes=image_bytes, source_bytes=b"drifted source")


def test_invalid_page_and_dimensions_are_rejected() -> None:
    image_bytes = _image_bytes()
    payload = _packet(image_bytes).model_dump(by_alias=True)
    payload["page"] = 0
    with pytest.raises(ValidationError, match="page"):
        RasterExtractionPackage.model_validate(payload)

    validate_raster_packet(_packet(image_bytes), image_bytes=image_bytes)
    with pytest.raises(ValueError, match="dimensions"):
        validate_raster_packet(
            _packet(image_bytes).model_copy(update={"width": 31}),
            image_bytes=image_bytes,
        )


def test_boxes_and_route_points_must_be_inside_the_image() -> None:
    image_bytes = _image_bytes()
    detection = RasterDetection(
        box=PixelBox(x=30.0, y=1.0, width=3.0, height=2.0),
        class_key="pump",
        score=0.9,
    )
    with pytest.raises(ValueError, match="outside image"):
        validate_raster_packet(_packet(image_bytes, detections=(detection,)), image_bytes=image_bytes)

    route = RasterRoute(points=((1.0, 2.0), (33.0, 2.0)))
    with pytest.raises(ValueError, match="outside image"):
        validate_raster_packet(_packet(image_bytes, routes=(route,)), image_bytes=image_bytes)


def test_non_orthogonal_routes_are_rejected_by_model_and_packet_validator() -> None:
    with pytest.raises(ValidationError, match="orthogonal"):
        RasterRoute(points=((1.0, 1.0), (3.0, 3.0)))

    route = RasterRoute(points=((1.0, 1.0), (4.0, 1.0))).model_copy(
        update={"points": ((1.0, 1.0), (3.0, 3.0))}
    )
    image_bytes = _image_bytes()
    with pytest.raises(ValueError, match="orthogonal"):
        validate_raster_packet(_packet(image_bytes, routes=(route,)), image_bytes=image_bytes)


def test_dangling_route_and_issue_references_are_rejected() -> None:
    _, _, _, horizontal, vertical, crossing = _crossing_observations()
    dangling_crossing = crossing.model_copy(update={"route_ids": ("missing-route",)})
    image_bytes = _image_bytes()
    with pytest.raises(ValueError, match="dangling route reference"):
        validate_raster_packet(
            _packet(
                image_bytes,
                routes=(horizontal, vertical),
                connections=(dangling_crossing,),
            ),
            image_bytes=image_bytes,
        )

    issue = RasterIssue(code="review", message="Review.").model_copy(
        update={"observation_ids": ("missing-observation",)}
    )
    with pytest.raises(ValueError, match="dangling issue reference"):
        validate_raster_packet(_packet(image_bytes, issues=(issue,)), image_bytes=image_bytes)


def test_model_copy_reversed_route_references_cannot_bypass_canonical_identity() -> None:
    _, _, _, horizontal, vertical, crossing = _crossing_observations()
    reversed_constructor = RasterConnectionObservation(
        kind=crossing.kind,
        point=crossing.point,
        route_ids=tuple(reversed(crossing.route_ids)),
    )
    assert reversed_constructor.observation_id == crossing.observation_id
    assert reversed_constructor.model_dump_json() == crossing.model_dump_json()

    reversed_copy = crossing.model_copy(update={"route_ids": tuple(reversed(crossing.route_ids))})
    recomputed_id = reversed_copy._derived_observation_id()
    bypass = reversed_copy.model_copy(update={"observation_id": recomputed_id})
    image_bytes = _image_bytes()
    packet = _packet(
        image_bytes,
        routes=(horizontal, vertical),
        connections=(bypass,),
    )

    with pytest.raises(ValueError, match="noncanonical route_ids"):
        validate_raster_packet(packet, image_bytes=image_bytes)
    assert recomputed_id == crossing.observation_id


def test_model_copy_reversed_issue_references_cannot_bypass_canonical_identity() -> None:
    first, _, text, _, _, _ = _crossing_observations()
    issue = RasterIssue(
        code="manual_review",
        message="Review the observations.",
        observation_ids=(first.observation_id, text.observation_id),
    )
    reversed_constructor = RasterIssue(
        code=issue.code,
        message=issue.message,
        observation_ids=tuple(reversed(issue.observation_ids)),
    )
    assert reversed_constructor.observation_id == issue.observation_id
    assert reversed_constructor.model_dump_json() == issue.model_dump_json()

    reversed_copy = issue.model_copy(
        update={"observation_ids": tuple(reversed(issue.observation_ids))}
    )
    recomputed_id = reversed_copy._derived_observation_id()
    bypass = reversed_copy.model_copy(update={"observation_id": recomputed_id})
    image_bytes = _image_bytes()
    packet = _packet(
        image_bytes,
        detections=(first,),
        texts=(text,),
        issues=(bypass,),
    )

    with pytest.raises(ValueError, match="noncanonical observation_ids"):
        validate_raster_packet(packet, image_bytes=image_bytes)
    assert recomputed_id == issue.observation_id


def _png_chunk(kind: bytes, payload: bytes) -> bytes:
    checksum = binascii.crc32(kind + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", checksum)


def _declared_png(width: int, height: int) -> bytes:
    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", header) + _png_chunk(b"IEND", b"")


def test_oversized_declared_image_is_rejected_before_pixel_decoding() -> None:
    image_bytes = _declared_png(6_001, 7_000)
    packet = _packet(image_bytes, width=6_001, height=7_000)

    with pytest.raises(ValueError, match="pixel limit"):
        validate_raster_packet(packet, image_bytes=image_bytes)


def test_corrupt_image_is_rejected() -> None:
    image_bytes = b"this is not an image"
    packet = _packet(image_bytes)

    with pytest.raises(ValueError, match="decode"):
        validate_raster_packet(packet, image_bytes=image_bytes)


def test_checkpoint_and_ocr_provenance_must_be_complete() -> None:
    image_bytes = _image_bytes()
    packet = _packet(image_bytes)
    payload = packet.model_dump(by_alias=True)
    payload["checkpoint_model"] = None
    with pytest.raises(ValidationError, match="checkpoint"):
        RasterExtractionPackage.model_validate(payload)

    payload = packet.model_dump(by_alias=True)
    payload["ocr_version"] = None
    with pytest.raises(ValidationError, match="OCR"):
        RasterExtractionPackage.model_validate(payload)
