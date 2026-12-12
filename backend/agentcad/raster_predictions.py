from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictFloat

from .pid_detector_dataset import load_detection_class_map
from .raster_models import (
    RASTER_PROCEDURE_VERSION,
    PixelBox,
    RasterDetection,
    RasterExtractionPackage,
    validate_raster_packet,
)
from .raster_plugins import (
    RASTER_EXTRACTOR_VERSION,
    RasterDetector,
    RasterOcr,
    TesseractRasterOcr,
    UltralyticsRasterDetector,
    _tensor_values,
    extract_raster_packet,
)
from .raster_training import (
    _load_ml_frameworks,
    _output_tensor_devices,
    _require_mps_devices,
)

PREDICTION_BUNDLE_SCHEMA = "pid-agent.raster-prediction-bundle/1"
PREDICTION_SOURCE_INDEX_SCHEMA = "pid-agent.raster-prediction-source-index/1"
EXTERNAL_VAL = "external_val"
SYNTHETIC_TEST = "synthetic_test"
REQUIRED_GROUP_COUNTS = {EXTERNAL_VAL: 100, SYNTHETIC_TEST: 800}
SYNTHETIC_FAMILIES = ("coverage_test", "multi_sheet_opc")
SYNTHETIC_VARIANTS = (
    "clean150",
    "clean200",
    "gaussian",
    "jpeg",
    "linewidth_paper",
    "monochrome",
    "rotate",
    "salt_pepper",
)
_SHA256_PATTERN = r"^[0-9a-f]{64}$"
_OUTPUT_NAME_PATTERN = (
    r"^(?:digitize-val-[0-9]{6}|mm_[0-9]{4}-(?:clean150|clean200|gaussian|jpeg|"
    r"linewidth_paper|monochrome|rotate|salt_pepper))$"
)


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class RasterInferenceThresholds(_StrictModel):
    detector_confidence: StrictFloat = Field(ge=0.0, le=1.0)
    detector_iou: StrictFloat = Field(gt=0.0, le=1.0)
    low_confidence: StrictFloat = Field(ge=0.0, le=1.0)


class RasterDeviceEvidence(_StrictModel):
    parameter_devices: tuple[str, ...] = Field(min_length=1)
    input_device: str = Field(min_length=1)
    output_devices: tuple[str, ...] = Field(min_length=1)
    torch_version: str = Field(min_length=1)
    ultralytics_version: str = Field(min_length=1)

    def model_post_init(self, __context: Any) -> None:
        devices = (*self.parameter_devices, self.input_device, *self.output_devices)
        if any(not device.startswith("mps") for device in devices):
            raise ValueError(f"inference devices must all be MPS: {devices}")


class RasterPredictionIdentity(_StrictModel):
    checkpoint_sha256: str = Field(pattern=_SHA256_PATTERN)
    checkpoint_model: str = Field(min_length=1)
    detector_plugin: str = Field(min_length=1)
    ocr_engine: str = Field(min_length=1)
    ocr_version: str = Field(min_length=1)
    ocr_plugin: str = Field(min_length=1)
    registry_fingerprint: str = Field(pattern=_SHA256_PATTERN)
    class_map_sha256: str = Field(pattern=_SHA256_PATTERN)
    extractor_version: str = Field(min_length=1)
    procedure_version: str = Field(min_length=1)
    thresholds: RasterInferenceThresholds
    device_evidence: RasterDeviceEvidence


class RasterPredictionSample(_StrictModel):
    output_name: str = Field(pattern=_OUTPUT_NAME_PATTERN)
    source_split: Literal["val", "test"]
    source_group: Literal[EXTERNAL_VAL, SYNTHETIC_TEST]
    family: Literal["coverage_test", "multi_sheet_opc"] | None
    variant: Literal[
        "clean150",
        "clean200",
        "gaussian",
        "jpeg",
        "linewidth_paper",
        "monochrome",
        "rotate",
        "salt_pepper",
    ] | None
    source_sha256: str = Field(pattern=_SHA256_PATTERN)
    image_sha256: str = Field(pattern=_SHA256_PATTERN)
    image_path: str = Field(min_length=1)

    def model_post_init(self, __context: Any) -> None:
        _validate_sample_metadata(
            output_name=self.output_name,
            source_split=self.source_split,
            source_group=self.source_group,
            family=self.family,
            variant=self.variant,
            image_path=self.image_path,
        )


class RasterPredictionSourceIndex(_StrictModel):
    schema_: Literal[PREDICTION_SOURCE_INDEX_SCHEMA] = Field(alias="schema")
    usage_scope: Literal["research_only"] = "research_only"
    dataset_manifest_sha256: str = Field(pattern=_SHA256_PATTERN)
    class_map_sha256: str = Field(pattern=_SHA256_PATTERN)
    registry_fingerprint: str = Field(pattern=_SHA256_PATTERN)
    group_counts: dict[str, int]
    samples: tuple[RasterPredictionSample, ...] = Field(min_length=900, max_length=900)

    @property
    def schema(self) -> str:
        return self.schema_

    def model_post_init(self, __context: Any) -> None:
        if self.group_counts != REQUIRED_GROUP_COUNTS:
            raise ValueError(f"source index group counts must be {REQUIRED_GROUP_COUNTS}")
        object.__setattr__(
            self,
            "samples",
            tuple(sorted(self.samples, key=lambda sample: (sample.source_group, sample.output_name))),
        )
        _validate_coverage(self.samples)


class RasterPredictionEntry(_StrictModel):
    output_name: str = Field(pattern=_OUTPUT_NAME_PATTERN)
    source_split: Literal["val", "test"]
    source_group: Literal[EXTERNAL_VAL, SYNTHETIC_TEST]
    family: Literal["coverage_test", "multi_sheet_opc"] | None
    variant: Literal[
        "clean150",
        "clean200",
        "gaussian",
        "jpeg",
        "linewidth_paper",
        "monochrome",
        "rotate",
        "salt_pepper",
    ] | None
    source_sha256: str = Field(pattern=_SHA256_PATTERN)
    image_sha256: str = Field(pattern=_SHA256_PATTERN)
    thresholds: RasterInferenceThresholds
    packet: RasterExtractionPackage

    def model_post_init(self, __context: Any) -> None:
        _validate_sample_metadata(
            output_name=self.output_name,
            source_split=self.source_split,
            source_group=self.source_group,
            family=self.family,
            variant=self.variant,
            image_path=None,
        )
        if self.packet.source_sha256 != self.source_sha256:
            raise ValueError("packet source_sha256 does not match prediction metadata")
        if self.packet.image_sha256 != self.image_sha256:
            raise ValueError("packet image_sha256 does not match prediction metadata")


class RasterPredictionBundle(_StrictModel):
    schema_: Literal[PREDICTION_BUNDLE_SCHEMA] = Field(alias="schema")
    usage_scope: Literal["research_only"] = "research_only"
    source_index_sha256: str = Field(pattern=_SHA256_PATTERN)
    dataset_manifest_sha256: str = Field(pattern=_SHA256_PATTERN)
    class_map_sha256: str = Field(pattern=_SHA256_PATTERN)
    registry_fingerprint: str = Field(pattern=_SHA256_PATTERN)
    prediction_count: Literal[900] = 900
    group_counts: dict[str, int]
    identity: RasterPredictionIdentity
    predictions: tuple[RasterPredictionEntry, ...] = Field(min_length=900, max_length=900)

    @property
    def schema(self) -> str:
        return self.schema_

    def model_post_init(self, __context: Any) -> None:
        if self.group_counts != REQUIRED_GROUP_COUNTS:
            raise ValueError(f"prediction group counts must be {REQUIRED_GROUP_COUNTS}")
        object.__setattr__(
            self,
            "predictions",
            tuple(sorted(self.predictions, key=lambda entry: (entry.source_group, entry.output_name))),
        )
        _validate_coverage(self.predictions)


@dataclass(frozen=True)
class PredictionBundleBuildReport:
    out: Path
    bundle_sha256: str
    source_index_sha256: str
    prediction_count: int
    group_counts: dict[str, int]
    identity: RasterPredictionIdentity


def _canonical_json_bytes(value: Any) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    ).encode("utf-8")


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _json_object(payload: bytes, description: str) -> dict[str, Any]:
    try:
        value = json.loads(
            payload.decode("utf-8"), object_pairs_hook=_reject_duplicate_json_keys
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid JSON in {description}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{description} must be a JSON object")
    return value


def _validate_prediction_destination(out: Path, *, dataset_roots: tuple[Path, ...]) -> None:
    resolved = out.resolve()
    for dataset_root in dataset_roots:
        resolved_root = dataset_root.resolve()
        if resolved == resolved_root or resolved_root in resolved.parents:
            raise ValueError("prediction output destination must be outside the dataset root")
    if os.path.lexists(out):
        if out.is_symlink():
            raise ValueError("prediction output destination must not be a symlink")
        if not out.is_file():
            raise ValueError("prediction output destination must be a regular file")


def _atomic_write_bytes(out: Path, payload: bytes) -> None:
    out = Path(out)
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
        os.replace(temporary, out)
        directory_descriptor = os.open(out.parent, os.O_RDONLY)
        try:
            os.fsync(directory_descriptor)
        finally:
            os.close(directory_descriptor)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _validate_sample_metadata(
    *,
    output_name: str,
    source_split: str,
    source_group: str,
    family: str | None,
    variant: str | None,
    image_path: str | None,
) -> None:
    if source_group == EXTERNAL_VAL:
        if source_split != "val" or family is not None or variant is not None:
            raise ValueError("external_val predictions must use source split val without family/variant")
        if not output_name.startswith("digitize-val-"):
            raise ValueError("external_val output_name is cross-split or malformed")
    else:
        if source_split != "test" or family not in SYNTHETIC_FAMILIES or variant not in SYNTHETIC_VARIANTS:
            raise ValueError("synthetic_test predictions require test split, family and variant")
        prefix = f"mm_{output_name[3:7]}-"
        if not output_name.startswith("mm_") or output_name != f"{prefix}{variant}":
            raise ValueError("synthetic_test output_name does not match its variant")
    if image_path is None:
        return
    path = PurePosixPath(image_path)
    if (
        path.is_absolute()
        or path.as_posix() != image_path
        or "\\" in image_path
        or any(part in {"", ".", ".."} for part in path.parts)
    ):
        raise ValueError(f"unsafe prediction image path: {image_path!r}")
    expected_prefix = f"images/{source_group}/{output_name}."
    if not image_path.startswith(expected_prefix) or path.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
        raise ValueError("prediction image_path must be the required group raster")


def _validate_coverage(entries: tuple[Any, ...]) -> None:
    names = [entry.output_name for entry in entries]
    if len(set(names)) != len(names):
        raise ValueError("duplicate prediction output_name")
    actual_counts = {
        group: sum(entry.source_group == group for entry in entries)
        for group in REQUIRED_GROUP_COUNTS
    }
    if actual_counts != REQUIRED_GROUP_COUNTS:
        raise ValueError(f"prediction coverage must be exactly {REQUIRED_GROUP_COUNTS}")
    synthetic = [entry for entry in entries if entry.source_group == SYNTHETIC_TEST]
    family_counts = {
        family: sum(entry.family == family for entry in synthetic)
        for family in SYNTHETIC_FAMILIES
    }
    if family_counts != {family: 400 for family in SYNTHETIC_FAMILIES}:
        raise ValueError("synthetic_test must contain 400 rasters from each test family")
    by_base: dict[tuple[str, str], set[str]] = {}
    for entry in synthetic:
        base = entry.output_name.rsplit("-", 1)[0]
        by_base.setdefault((entry.family, base), set()).add(entry.variant)
    if len(by_base) != 100 or any(variants != set(SYNTHETIC_VARIANTS) for variants in by_base.values()):
        raise ValueError("synthetic_test coverage requires all eight variants for 100 source rasters")


def _load_source_index(source_index_path: Path) -> tuple[RasterPredictionSourceIndex, bytes]:
    payload = Path(source_index_path).read_bytes()
    raw = _json_object(payload, "raster prediction source index")
    return RasterPredictionSourceIndex.model_validate(raw), payload


def load_prediction_source_index(source_index_path: Path) -> RasterPredictionSourceIndex:
    index, _ = _load_source_index(source_index_path)
    return index


def _validate_file_record(record: Any, description: str) -> dict[str, Any]:
    if not isinstance(record, dict):
        raise ValueError(f"{description} must be an object")
    path = record.get("path")
    sha256 = record.get("sha256")
    byte_count = record.get("bytes")
    if not isinstance(path, str) or not path:
        raise ValueError(f"{description} path is missing")
    if (
        not isinstance(sha256, str)
        or len(sha256) != 64
        or any(character not in "0123456789abcdef" for character in sha256)
    ):
        raise ValueError(f"{description} SHA-256 is invalid")
    if isinstance(byte_count, bool) or not isinstance(byte_count, int) or byte_count < 1:
        raise ValueError(f"{description} byte count is invalid")
    return record


def build_prediction_source_index(manifest_path: Path, out: Path) -> RasterPredictionSourceIndex:
    manifest_path = Path(manifest_path)
    out = Path(out)
    if manifest_path.resolve() == out.resolve():
        raise ValueError("prediction source index must not overwrite the dataset manifest")
    _validate_prediction_destination(out, dataset_roots=(manifest_path.parent,))
    manifest_bytes = manifest_path.read_bytes()
    manifest = _json_object(manifest_bytes, "detector dataset manifest")
    if manifest.get("schema") != "pid-agent.detector-dataset/1":
        raise ValueError("unsupported detector dataset schema")
    if manifest.get("usage_scope") != "research_only":
        raise ValueError("prediction inputs must remain research_only")
    raw_samples = manifest.get("samples")
    if not isinstance(raw_samples, list) or manifest.get("sample_count") != len(raw_samples):
        raise ValueError("detector dataset sample count drift")
    declared_counts = manifest.get("group_counts")
    if not isinstance(declared_counts, dict):
        raise ValueError("detector dataset group counts are missing")
    selected_counts = {
        group: sum(sample.get("output_group") == group for sample in raw_samples if isinstance(sample, dict))
        for group in REQUIRED_GROUP_COUNTS
    }
    if selected_counts != REQUIRED_GROUP_COUNTS or any(
        declared_counts.get(group) != count for group, count in REQUIRED_GROUP_COUNTS.items()
    ):
        raise ValueError("detector dataset held-out group counts drift")

    class_map_record = manifest.get("class_map")
    if not isinstance(class_map_record, dict):
        raise ValueError("detector class-map identity is missing")
    class_map_sha256 = class_map_record.get("sha256")
    registry_fingerprint = class_map_record.get("registry_fingerprint")
    samples = []
    for raw_sample in raw_samples:
        if not isinstance(raw_sample, dict) or raw_sample.get("output_group") not in REQUIRED_GROUP_COUNTS:
            continue
        source_image = _validate_file_record(raw_sample.get("source_image"), "source image")
        output_image = _validate_file_record(raw_sample.get("output_image"), "output image")
        if source_image["sha256"] != output_image["sha256"]:
            raise ValueError("source-only inference requires identical original and delivered raster bytes")
        samples.append(
            RasterPredictionSample(
                output_name=raw_sample.get("output_name"),
                source_split=raw_sample.get("source_split"),
                source_group=raw_sample.get("output_group"),
                family=raw_sample.get("family"),
                variant=raw_sample.get("variant"),
                source_sha256=source_image["sha256"],
                image_sha256=output_image["sha256"],
                image_path=output_image["path"],
            )
        )
    index = RasterPredictionSourceIndex(
        schema=PREDICTION_SOURCE_INDEX_SCHEMA,
        dataset_manifest_sha256=hashlib.sha256(manifest_bytes).hexdigest(),
        class_map_sha256=class_map_sha256,
        registry_fingerprint=registry_fingerprint,
        group_counts=REQUIRED_GROUP_COUNTS,
        samples=tuple(samples),
    )
    _atomic_write_bytes(
        out,
        _canonical_json_bytes(index.model_dump(mode="json", by_alias=True)),
    )
    return index


class _ImageBytesMapping(Mapping[str, bytes]):
    def __init__(self, image_root: Path, samples: tuple[RasterPredictionSample, ...]) -> None:
        self.image_root = Path(image_root)
        if self.image_root.is_symlink() or not self.image_root.is_dir():
            raise ValueError("prediction image root must be a real directory")
        self.samples = {sample.output_name: sample for sample in samples}

    def __iter__(self) -> Iterator[str]:
        return iter(self.samples)

    def __len__(self) -> int:
        return len(self.samples)

    def __getitem__(self, output_name: str) -> bytes:
        sample = self.samples[output_name]
        path = self.image_root.joinpath(*PurePosixPath(sample.image_path).parts)
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"required prediction image is missing: {sample.image_path}")
        resolved_root = self.image_root.resolve()
        resolved_path = path.resolve()
        if resolved_root != resolved_path and resolved_root not in resolved_path.parents:
            raise ValueError("prediction image escapes the image root")
        return path.read_bytes()

    def validate_file_set(self) -> None:
        expected = {sample.image_path for sample in self.samples.values()}
        actual = set()
        for group in REQUIRED_GROUP_COUNTS:
            directory = self.image_root / "images" / group
            if directory.is_symlink() or not directory.is_dir():
                raise ValueError(f"required prediction image directory is missing: {group}")
            actual.update(
                path.relative_to(self.image_root).as_posix()
                for path in directory.rglob("*")
                if path.is_file()
            )
        if actual != expected:
            raise ValueError("prediction image file set has missing or extra image files")


def _plugin_id(plugin: Any, description: str) -> str:
    value = getattr(plugin, "plugin_id", None)
    if not isinstance(value, str) or not value:
        raise ValueError(f"{description} plugin_id is required")
    return value


def prediction_identity_from_plugins(
    detector: RasterDetector,
    ocr: RasterOcr,
) -> RasterPredictionIdentity:
    prepare = getattr(detector, "prepare", None)
    if prepare is not None:
        prepare()
    thresholds = getattr(detector, "thresholds", None)
    if not isinstance(thresholds, RasterInferenceThresholds):
        raise ValueError("detector thresholds are required")
    device_evidence = getattr(detector, "device_evidence", None)
    if not isinstance(device_evidence, RasterDeviceEvidence):
        raise ValueError("detector MPS device evidence is required")
    return RasterPredictionIdentity(
        checkpoint_sha256=detector.checkpoint_sha256,
        checkpoint_model=detector.checkpoint_model,
        detector_plugin=_plugin_id(detector, "detector"),
        ocr_engine=ocr.ocr_engine,
        ocr_version=ocr.ocr_version,
        ocr_plugin=_plugin_id(ocr, "OCR"),
        registry_fingerprint=detector.registry_fingerprint,
        class_map_sha256=detector.class_map_sha256,
        extractor_version=RASTER_EXTRACTOR_VERSION,
        procedure_version=RASTER_PROCEDURE_VERSION,
        thresholds=thresholds,
        device_evidence=device_evidence,
    )


def _verify_bundle_data(
    bundle: RasterPredictionBundle,
    *,
    source_index: RasterPredictionSourceIndex,
    source_index_bytes: bytes,
    images: Mapping[str, bytes],
    expected_identity: RasterPredictionIdentity,
) -> None:
    if bundle.source_index_sha256 != hashlib.sha256(source_index_bytes).hexdigest():
        raise ValueError("source_index_sha256 does not match the sanitized source index")
    if bundle.dataset_manifest_sha256 != source_index.dataset_manifest_sha256:
        raise ValueError("dataset manifest identity drift")
    if bundle.class_map_sha256 != source_index.class_map_sha256:
        raise ValueError("class_map_sha256 does not match the source index")
    if bundle.registry_fingerprint != source_index.registry_fingerprint:
        raise ValueError("registry_fingerprint does not match the source index")
    if bundle.identity != expected_identity:
        raise ValueError("checkpoint/plugin/threshold/device identity mismatch")
    if source_index.class_map_sha256 != expected_identity.class_map_sha256:
        raise ValueError("source-index and checkpoint class maps differ")
    if source_index.registry_fingerprint != expected_identity.registry_fingerprint:
        raise ValueError("source-index and checkpoint registry fingerprints differ")
    if set(images) != {sample.output_name for sample in source_index.samples}:
        raise ValueError("prediction image coverage does not match source index")
    validate_files = getattr(images, "validate_file_set", None)
    if validate_files is not None:
        validate_files()

    indexed = {sample.output_name: sample for sample in source_index.samples}
    if set(indexed) != {entry.output_name for entry in bundle.predictions}:
        raise ValueError("prediction output-name coverage does not match source index")
    for entry in bundle.predictions:
        sample = indexed[entry.output_name]
        for field_name in (
            "source_split",
            "source_group",
            "family",
            "variant",
            "source_sha256",
            "image_sha256",
        ):
            if getattr(entry, field_name) != getattr(sample, field_name):
                raise ValueError(f"prediction {field_name} does not match source index")
        if entry.thresholds != expected_identity.thresholds:
            raise ValueError("prediction thresholds do not match the frozen identity")
        packet = entry.packet
        expected_packet_values = {
            "checkpoint_sha256": expected_identity.checkpoint_sha256,
            "checkpoint_model": expected_identity.checkpoint_model,
            "ocr_engine": expected_identity.ocr_engine,
            "ocr_version": expected_identity.ocr_version,
            "registry_fingerprint": expected_identity.registry_fingerprint,
            "class_map_sha256": expected_identity.class_map_sha256,
            "extractor_version": expected_identity.extractor_version,
            "procedure_version": expected_identity.procedure_version,
        }
        for field_name, expected in expected_packet_values.items():
            if getattr(packet, field_name) != expected:
                raise ValueError(f"packet {field_name} does not match plugin identity")
        if packet.page != 1:
            raise ValueError("prediction packets must describe raster page 1")
        image_bytes = images[entry.output_name]
        actual_image_sha256 = hashlib.sha256(image_bytes).hexdigest()
        if entry.image_sha256 != actual_image_sha256:
            raise ValueError("image_sha256 does not match the indexed image bytes")
        if entry.source_sha256 != actual_image_sha256:
            raise ValueError("source_sha256 must bind the original source raster bytes")
        validate_raster_packet(packet, image_bytes=image_bytes, source_bytes=image_bytes)


def build_prediction_bundle(
    *,
    source_index_path: Path,
    image_root: Path,
    detector: RasterDetector,
    ocr: RasterOcr,
    out: Path,
) -> PredictionBundleBuildReport:
    source_index_path = Path(source_index_path)
    out = Path(out)
    if source_index_path.resolve() == out.resolve():
        raise ValueError("prediction bundle must not overwrite its source index")
    for attribute in ("checkpoint", "class_map_path"):
        input_path = getattr(detector, attribute, None)
        if input_path is not None and Path(input_path).resolve() == out.resolve():
            raise ValueError("prediction output must not overwrite an inference input")
    _validate_prediction_destination(out, dataset_roots=(Path(image_root),))
    source_index, source_index_bytes = _load_source_index(source_index_path)
    images = _ImageBytesMapping(image_root, source_index.samples)
    images.validate_file_set()

    identity: RasterPredictionIdentity | None = None
    predictions = []
    for sample in source_index.samples:
        image_bytes = images[sample.output_name]
        actual_hash = hashlib.sha256(image_bytes).hexdigest()
        if sample.source_sha256 != actual_hash or sample.image_sha256 != actual_hash:
            raise ValueError(f"stale source/image hash for {sample.output_name}")
        packet = extract_raster_packet(
            image_bytes,
            source_bytes=None,
            page=1,
            detector=detector,
            ocr=ocr,
        )
        current_identity = prediction_identity_from_plugins(detector, ocr)
        if identity is None:
            identity = current_identity
        elif current_identity != identity:
            raise ValueError("detector/OCR identity changed during prediction production")
        predictions.append(
            RasterPredictionEntry(
                output_name=sample.output_name,
                source_split=sample.source_split,
                source_group=sample.source_group,
                family=sample.family,
                variant=sample.variant,
                source_sha256=sample.source_sha256,
                image_sha256=sample.image_sha256,
                thresholds=identity.thresholds,
                packet=packet,
            )
        )
    if identity is None:
        raise ValueError("no predictions were produced")
    bundle = RasterPredictionBundle(
        schema=PREDICTION_BUNDLE_SCHEMA,
        source_index_sha256=hashlib.sha256(source_index_bytes).hexdigest(),
        dataset_manifest_sha256=source_index.dataset_manifest_sha256,
        class_map_sha256=source_index.class_map_sha256,
        registry_fingerprint=source_index.registry_fingerprint,
        group_counts=REQUIRED_GROUP_COUNTS,
        identity=identity,
        predictions=tuple(predictions),
    )
    _verify_bundle_data(
        bundle,
        source_index=source_index,
        source_index_bytes=source_index_bytes,
        images=images,
        expected_identity=identity,
    )
    if source_index_path.read_bytes() != source_index_bytes:
        raise ValueError("source index drift during prediction production")
    for attribute, expected_hash in (
        ("checkpoint", identity.checkpoint_sha256),
        ("class_map_path", identity.class_map_sha256),
    ):
        input_path = getattr(detector, attribute, None)
        if input_path is not None and hashlib.sha256(Path(input_path).read_bytes()).hexdigest() != expected_hash:
            raise ValueError(f"{attribute} drift during prediction production")
    bundle_bytes = _canonical_json_bytes(bundle.model_dump(mode="json", by_alias=True))
    _atomic_write_bytes(out, bundle_bytes)
    return PredictionBundleBuildReport(
        out=out,
        bundle_sha256=hashlib.sha256(bundle_bytes).hexdigest(),
        source_index_sha256=bundle.source_index_sha256,
        prediction_count=bundle.prediction_count,
        group_counts=dict(bundle.group_counts),
        identity=identity,
    )


def verify_prediction_bundle(
    *,
    bundle_path: Path,
    source_index_path: Path,
    image_root: Path,
    checkpoint_path: Path,
    class_map_path: Path,
    expected_identity: RasterPredictionIdentity,
) -> RasterPredictionBundle:
    bundle_bytes = Path(bundle_path).read_bytes()
    bundle = RasterPredictionBundle.model_validate(
        _json_object(bundle_bytes, "raster prediction bundle")
    )
    source_index, source_index_bytes = _load_source_index(source_index_path)
    actual_checkpoint_sha256 = hashlib.sha256(Path(checkpoint_path).read_bytes()).hexdigest()
    if actual_checkpoint_sha256 != expected_identity.checkpoint_sha256:
        raise ValueError("checkpoint_sha256 does not match the reloaded checkpoint")
    class_map_bytes = Path(class_map_path).read_bytes()
    if hashlib.sha256(class_map_bytes).hexdigest() != expected_identity.class_map_sha256:
        raise ValueError("class_map_sha256 does not match the reloaded class map")
    class_map = load_detection_class_map(class_map_path)
    if class_map.registry_fingerprint != expected_identity.registry_fingerprint:
        raise ValueError("registry_fingerprint does not match the reloaded class map")
    images = _ImageBytesMapping(image_root, source_index.samples)
    _verify_bundle_data(
        bundle,
        source_index=source_index,
        source_index_bytes=source_index_bytes,
        images=images,
        expected_identity=expected_identity,
    )
    return bundle


class PredictionTesseractRasterOcr(TesseractRasterOcr):
    plugin_id = "tesseract-raster-ocr/1"


class MpsUltralyticsRasterDetector(UltralyticsRasterDetector):
    plugin_id = "mps-ultralytics-raster-detector/1"

    def __init__(
        self,
        checkpoint: Path,
        class_map_path: Path,
        *,
        device: str = "mps",
        imgsz: int = 960,
        thresholds: RasterInferenceThresholds,
    ) -> None:
        if device != "mps":
            raise ValueError("device must be 'mps'; CPU fallback is disabled")
        if isinstance(imgsz, bool) or not isinstance(imgsz, int) or imgsz <= 0:
            raise ValueError("imgsz must be a positive integer")
        if not isinstance(thresholds, RasterInferenceThresholds):
            raise ValueError("thresholds must be RasterInferenceThresholds")
        super().__init__(checkpoint, class_map_path)
        self.device = device
        self.imgsz = imgsz
        self.thresholds = thresholds
        self._device_evidence: RasterDeviceEvidence | None = None

    @property
    def device_evidence(self) -> RasterDeviceEvidence:
        if self._device_evidence is None:
            raise RuntimeError("MPS device evidence is unavailable before detector preparation")
        return self._device_evidence

    def prepare(self) -> None:
        if self._device_evidence is not None:
            return
        torch, ultralytics = _load_ml_frameworks()
        if not torch.backends.mps.is_available() or not torch.backends.mps.is_built():
            raise RuntimeError("MPS is unavailable; refusing to fall back to CPU")
        model = self._load_model()
        network = model.model.to(self.device).eval()
        parameter_devices = sorted(
            {str(parameter.device) for parameter in network.parameters()}
        )
        _require_mps_devices(parameter_devices, "inference parameters")
        inference_input = torch.zeros((1, 3, self.imgsz, self.imgsz), device=self.device)
        with torch.no_grad():
            inference_output = network(inference_input)
        output_devices = sorted(set(_output_tensor_devices(inference_output)))
        _require_mps_devices([str(inference_input.device)], "inference input")
        _require_mps_devices(output_devices, "inference output")
        self._device_evidence = RasterDeviceEvidence(
            parameter_devices=tuple(parameter_devices),
            input_device=str(inference_input.device),
            output_devices=tuple(output_devices),
            torch_version=str(torch.__version__),
            ultralytics_version=str(ultralytics.__version__),
        )

    def detect(self, image_bytes: bytes) -> list[RasterDetection]:
        self.prepare()
        from PIL import Image

        with Image.open(BytesIO(image_bytes)) as source:
            with source.convert("RGB") as image:
                results = list(
                    self._model.predict(
                        source=image,
                        verbose=False,
                        device=self.device,
                        imgsz=self.imgsz,
                        conf=self.thresholds.detector_confidence,
                        iou=self.thresholds.detector_iou,
                    )
                )
        if len(results) != 1:
            raise ValueError(f"Ultralytics returned {len(results)} results for one image")
        boxes = results[0].boxes
        if boxes is None:
            return []
        coordinates = _tensor_values(boxes.xyxy)
        class_values = _tensor_values(boxes.cls)
        scores = _tensor_values(boxes.conf)
        if not len(coordinates) == len(class_values) == len(scores):
            raise ValueError("Ultralytics detection fields have inconsistent lengths")

        detections = []
        for coordinate, class_value, score in zip(
            coordinates, class_values, scores, strict=True
        ):
            if not isinstance(coordinate, list) or len(coordinate) != 4:
                raise ValueError("Ultralytics boxes must contain four coordinates")
            numeric_class = float(class_value)
            if not math.isfinite(numeric_class) or not numeric_class.is_integer():
                raise ValueError(f"invalid framework class ID: {class_value}")
            class_id = int(numeric_class)
            if class_id < 0 or class_id >= len(self._class_keys):
                raise ValueError(f"unknown framework class ID: {class_id}")
            left, top, right, bottom = (float(value) for value in coordinate)
            detections.append(
                RasterDetection(
                    box=PixelBox(
                        x=left,
                        y=top,
                        width=right - left,
                        height=bottom - top,
                    ),
                    class_key=self._class_keys[class_id],
                    score=float(score),
                )
            )
        return detections


def _distribution(
    scores: list[tuple[RasterPredictionEntry, float]], threshold: float
) -> dict[str, Any]:
    low = [(entry, score) for entry, score in scores if score < threshold]
    return {
        "total": len(low),
        "by_group": {
            group: sum(entry.source_group == group for entry, _ in low)
            for group in REQUIRED_GROUP_COUNTS
        },
        "by_family": {
            family: sum(entry.family == family for entry, _ in low)
            for family in SYNTHETIC_FAMILIES
        },
        "by_variant": {
            variant: sum(entry.variant == variant for entry, _ in low)
            for variant in SYNTHETIC_VARIANTS
        },
        "affected_samples": len({entry.output_name for entry, _ in low}),
    }


def summarize_prediction_bundle(bundle: RasterPredictionBundle) -> dict[str, Any]:
    if not isinstance(bundle, RasterPredictionBundle):
        raise ValueError("bundle must be a RasterPredictionBundle")
    entries = list(bundle.predictions)
    threshold = bundle.identity.thresholds.low_confidence
    detection_scores = [
        (entry, detection.score)
        for entry in entries
        for detection in entry.packet.detections
    ]
    text_scores = [
        (entry, text.score)
        for entry in entries
        for text in entry.packet.texts
    ]
    issue_counts = Counter(
        issue.code for entry in entries for issue in entry.packet.issues
    )
    failure_examples = []
    for entry in entries:
        packet = entry.packet
        reasons = []
        if any(score < threshold for score in (detection.score for detection in packet.detections)):
            reasons.append("low_confidence_detection")
        if any(score < threshold for score in (text.score for text in packet.texts)):
            reasons.append("low_confidence_text")
        if not packet.detections:
            reasons.append("no_detections")
        if not packet.texts:
            reasons.append("no_text")
        if packet.issues:
            reasons.append("geometry_issues")
        if not reasons:
            continue
        failure_examples.append(
            {
                "output_name": entry.output_name,
                "source_group": entry.source_group,
                "family": entry.family,
                "variant": entry.variant,
                "reasons": reasons,
                "detection_count": len(packet.detections),
                "text_count": len(packet.texts),
                "route_count": len(packet.routes),
                "issue_codes": sorted({issue.code for issue in packet.issues}),
                "minimum_detection_score": min(
                    (detection.score for detection in packet.detections), default=None
                ),
                "minimum_text_score": min((text.score for text in packet.texts), default=None),
            }
        )
    failure_examples.sort(key=lambda example: (-len(example["reasons"]), example["output_name"]))
    selected: dict[str, dict[str, Any]] = {}

    def select(example: dict[str, Any]) -> None:
        selected.setdefault(example["output_name"], example)

    for group in REQUIRED_GROUP_COUNTS:
        match = next(
            (example for example in failure_examples if example["source_group"] == group),
            None,
        )
        if match is not None:
            select(match)
    for family in SYNTHETIC_FAMILIES:
        for variant in SYNTHETIC_VARIANTS:
            match = next(
                (
                    example
                    for example in failure_examples
                    if example["family"] == family and example["variant"] == variant
                ),
                None,
            )
            if match is not None:
                select(match)
    for example in failure_examples:
        if len(selected) >= 25:
            break
        select(example)
    failure_examples = sorted(
        selected.values(),
        key=lambda example: (-len(example["reasons"]), example["output_name"]),
    )
    return {
        "prediction_count": bundle.prediction_count,
        "group_counts": dict(bundle.group_counts),
        "family_counts": {
            family: sum(entry.family == family for entry in entries)
            for family in SYNTHETIC_FAMILIES
        },
        "variant_counts": {
            variant: sum(entry.variant == variant for entry in entries)
            for variant in SYNTHETIC_VARIANTS
        },
        "observation_counts": {
            "detections": sum(len(entry.packet.detections) for entry in entries),
            "texts": sum(len(entry.packet.texts) for entry in entries),
            "routes": sum(len(entry.packet.routes) for entry in entries),
            "connections": sum(len(entry.packet.connections) for entry in entries),
            "issues": sum(len(entry.packet.issues) for entry in entries),
        },
        "low_confidence": {
            "threshold": threshold,
            "comparison": "score < threshold",
            "detections": _distribution(detection_scores, threshold),
            "texts": _distribution(text_scores, threshold),
        },
        "unresolved": {
            "issue_total": sum(issue_counts.values()),
            "by_code": dict(sorted(issue_counts.items())),
            "samples_with_issues": sum(bool(entry.packet.issues) for entry in entries),
            "samples_without_detections": sum(not entry.packet.detections for entry in entries),
            "samples_without_text": sum(not entry.packet.texts for entry in entries),
            "samples_without_routes": sum(not entry.packet.routes for entry in entries),
            "by_group": {
                group: {
                    "samples_with_issues": sum(
                        entry.source_group == group and bool(entry.packet.issues)
                        for entry in entries
                    ),
                    "samples_without_detections": sum(
                        entry.source_group == group and not entry.packet.detections
                        for entry in entries
                    ),
                    "samples_without_text": sum(
                        entry.source_group == group and not entry.packet.texts
                        for entry in entries
                    ),
                    "samples_without_routes": sum(
                        entry.source_group == group and not entry.packet.routes
                        for entry in entries
                    ),
                }
                for group in REQUIRED_GROUP_COUNTS
            },
        },
        "failure_examples": failure_examples[:25],
        "failure_example_scope": "up to 25 packet-derived examples with group/family/variant stratification, then reason count and output_name",
    }
