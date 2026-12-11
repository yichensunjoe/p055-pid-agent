from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import shutil
import stat
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

from .symbols import SymbolRegistry

DETECTION_CLASS_MAP_SCHEMA = "pid-agent.symbol-detection-class-map/1"
DIGITIZE_SOURCE_LABELS = (
    "Gate_Valve",
    "Globe_Valve",
    "Ball_Valve",
    "Plug_Valve",
    "Butterfly_Valve",
    "Needle_Valve",
    "Orifice",
    "Check_Valve",
    "3-Way_Valve",
    "Angle_Valve",
    "Diaphragm_Valve",
    "Double_Block_Valve",
    "Flame_Arrestor",
    "Control_Valve",
    "Butterfly_Valve_Alt",
    "Blind_Flange",
    "Safety_Valve",
    "Relief_Valve",
    "Pressure_Relief_Valve",
    "Reducer",
    "Strainer",
    "Spectacle_Blind",
    "Spacer",
    "Silencer",
    "Closed_Valve",
    "Indicator_General",
    "Rotameter",
    "Solenoid_Valve",
    "Differential_Indicator",
    "Static_Mixer",
    "Position_Switch",
    "Controller",
)


@dataclass(frozen=True)
class DetectionClassAssignment:
    class_id: int
    class_key: str
    exact_symbol_key: str | None
    source_label: str | None


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DetectionClass(_StrictModel):
    class_id: int = Field(ge=0, strict=True)
    class_key: str = Field(
        min_length=1,
        pattern=r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$",
        strict=True,
    )


class ExternalDetectionMapping(_StrictModel):
    source_id: int = Field(ge=0, strict=True)
    source_label: str = Field(min_length=1, strict=True)
    class_key: str = Field(min_length=1, strict=True)
    exact_symbol_key: None


class SymbolDetectionMapping(_StrictModel):
    symbol_key: str = Field(min_length=1, strict=True)
    class_key: str = Field(min_length=1, strict=True)
    exact_symbol_key: str = Field(min_length=1, strict=True)
    relation: Literal["exact", "specialization"]


class DetectionClassMap(_StrictModel):
    schema_: Literal[DETECTION_CLASS_MAP_SCHEMA] = Field(alias="schema")
    usage_scope: Literal["research_only"]
    registry_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$", strict=True)
    classes: tuple[DetectionClass, ...] = Field(min_length=1)
    external_mappings: tuple[ExternalDetectionMapping, ...] = Field(min_length=1)
    symbol_mappings: tuple[SymbolDetectionMapping, ...] = Field(min_length=1)
    _class_ids: dict[str, int] = PrivateAttr()
    _external_by_id: dict[int, ExternalDetectionMapping] = PrivateAttr()
    _symbols_by_key: dict[str, SymbolDetectionMapping] = PrivateAttr()
    _source_sha256: str | None = PrivateAttr(default=None)
    _source_canonical_json: str | None = PrivateAttr(default=None)

    @property
    def schema(self) -> str:
        return self.schema_

    @property
    def source_sha256(self) -> str | None:
        return self._source_sha256

    def verify_source_sha256(self, expected: str) -> None:
        if self._source_sha256 is None or self._source_canonical_json is None:
            raise ValueError("class map source SHA-256 is unavailable; load pinned source bytes")
        if self._source_sha256 != expected:
            raise ValueError("class map source SHA-256 does not match packet class_map_sha256")
        current = json.dumps(
            self.model_dump(mode="json", by_alias=True),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        if current != self._source_canonical_json:
            raise ValueError("class map content does not match its source SHA-256")

    def model_post_init(self, __context: Any) -> None:
        class_ids: dict[str, int] = {}
        used_class_ids: set[int] = set()
        for entry in self.classes:
            if entry.class_key in class_ids:
                raise ValueError(f"duplicate detection class key: {entry.class_key}")
            if entry.class_id in used_class_ids:
                raise ValueError(f"duplicate detection class ID: {entry.class_id}")
            class_ids[entry.class_key] = entry.class_id
            used_class_ids.add(entry.class_id)

        external_by_id: dict[int, ExternalDetectionMapping] = {}
        for entry in self.external_mappings:
            if entry.source_id in external_by_id:
                raise ValueError(f"duplicate Digitize source ID: {entry.source_id}")
            if entry.class_key not in class_ids:
                raise ValueError(f"unknown detection class: {entry.class_key}")
            external_by_id[entry.source_id] = entry

        symbols_by_key: dict[str, SymbolDetectionMapping] = {}
        for entry in self.symbol_mappings:
            if entry.symbol_key in symbols_by_key:
                raise ValueError(f"duplicate exact symbol mapping: {entry.symbol_key}")
            if entry.class_key not in class_ids:
                raise ValueError(f"unknown detection class: {entry.class_key}")
            if entry.exact_symbol_key != entry.symbol_key:
                raise ValueError(f"exact symbol key mismatch: {entry.symbol_key}")
            expected_relation = (
                "exact" if entry.class_key == entry.symbol_key else "specialization"
            )
            if entry.relation != expected_relation:
                raise ValueError(f"invalid symbol relation: {entry.symbol_key}")
            symbols_by_key[entry.symbol_key] = entry

        object.__setattr__(self, "_class_ids", class_ids)
        object.__setattr__(self, "_external_by_id", external_by_id)
        object.__setattr__(self, "_symbols_by_key", symbols_by_key)

    def _validate_registry(self, registry: SymbolRegistry) -> None:
        if self.registry_fingerprint != registry.fingerprint():
            raise ValueError("symbol registry fingerprint does not match the detection class map")
        expected_sources = dict(enumerate(DIGITIZE_SOURCE_LABELS))
        actual_sources = {
            source_id: entry.source_label for source_id, entry in self._external_by_id.items()
        }
        if actual_sources != expected_sources:
            raise ValueError("Digitize source IDs and labels must exactly match data.yaml")
        visible_keys = {symbol.key for symbol in registry.list()}
        if set(self._symbols_by_key) != visible_keys:
            raise ValueError("exact symbol mappings must exactly cover the visible registry")

    def for_digitize(self, source_id: int) -> DetectionClassAssignment:
        if isinstance(source_id, bool) or not isinstance(source_id, int):
            raise KeyError(source_id)
        try:
            mapping = self._external_by_id[source_id]
        except KeyError as exc:
            raise KeyError(f"unknown Digitize source ID: {source_id}") from exc
        return DetectionClassAssignment(
            class_id=self._class_ids[mapping.class_key],
            class_key=mapping.class_key,
            exact_symbol_key=None,
            source_label=mapping.source_label,
        )

    def for_symbol(self, symbol_key: str) -> DetectionClassAssignment:
        if not isinstance(symbol_key, str):
            raise KeyError(symbol_key)
        try:
            mapping = self._symbols_by_key[symbol_key]
        except KeyError as exc:
            raise KeyError(f"unknown visible symbol key: {symbol_key}") from exc
        return DetectionClassAssignment(
            class_id=self._class_ids[mapping.class_key],
            class_key=mapping.class_key,
            exact_symbol_key=mapping.exact_symbol_key,
            source_label=None,
        )


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def load_detection_class_map_bytes(
    payload_bytes: bytes, *, registry: SymbolRegistry | None = None
) -> DetectionClassMap:
    payload = json.loads(
        payload_bytes.decode("utf-8"), object_pairs_hook=_reject_duplicate_json_keys
    )
    class_map = DetectionClassMap.model_validate(payload)
    class_map._validate_registry(registry if registry is not None else SymbolRegistry())
    canonical_json = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    object.__setattr__(class_map, "_source_sha256", hashlib.sha256(payload_bytes).hexdigest())
    object.__setattr__(class_map, "_source_canonical_json", canonical_json)
    return class_map


def load_detection_class_map(
    path: Path, *, registry: SymbolRegistry | None = None
) -> DetectionClassMap:
    return load_detection_class_map_bytes(path.read_bytes(), registry=registry)


@dataclass(frozen=True)
class SourceDetection:
    class_id: int
    class_key: str
    exact_symbol_key: str | None
    x_center: float
    y_center: float
    width: float
    height: float
    source_label: str
    element_id: str | None


@dataclass(frozen=True)
class SourceImage:
    source_id: str
    output_name: str
    source_split: str
    output_group: str
    image_path: Path
    detections: tuple[SourceDetection, ...]
    image_sha256: str
    family: str | None
    variant: str | None
    semantic_digest: str | None


SYNTHETIC_VARIANTS = (
    "clean150",
    "clean200",
    "rotate",
    "gaussian",
    "salt_pepper",
    "jpeg",
    "monochrome",
    "linewidth_paper",
)
_EXTERNAL_OUTPUT_GROUPS = {"train": "mixed_train", "val": "external_val"}
_SYNTHETIC_OUTPUT_GROUPS = {
    "train": "mixed_train",
    "val": "synthetic_val",
    "test": "synthetic_test",
}
_BOX_TOLERANCE = 1e-9


def _read_required_file(path: Path) -> bytes:
    if not path.is_file():
        raise ValueError(f"required source file is missing: {path}")
    return path.read_bytes()


def _json_object(payload: bytes, description: str) -> dict[str, Any]:
    try:
        value = json.loads(payload, object_pairs_hook=_reject_duplicate_json_keys)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(f"invalid JSON in {description}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{description} must be a JSON object")
    return value


def _require_sha256(value: Any, description: str) -> str:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(character not in "0123456789abcdef" for character in value)
    ):
        raise ValueError(f"{description} must be a lowercase SHA-256 digest")
    return value


def _strict_int(value: Any, description: str, *, minimum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{description} must be an integer")
    if minimum is not None and value < minimum:
        raise ValueError(f"{description} must be at least {minimum}")
    return value


def _finite_number(value: Any, description: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{description} must be numeric")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{description} must be finite")
    return result


def _validate_normalized_box(x_center: float, y_center: float, width: float, height: float) -> None:
    if width <= 0 or height <= 0:
        raise ValueError("detection box width and height must be positive")
    edges = (
        x_center - width / 2,
        x_center + width / 2,
        y_center - height / 2,
        y_center + height / 2,
    )
    if any(edge < -_BOX_TOLERANCE or edge > 1 + _BOX_TOLERANCE for edge in edges):
        raise ValueError("detection box edge lies outside [0, 1] beyond 1e-9")


def _decode_image(payload: bytes, description: str, expected_format: str) -> tuple[int, int]:
    try:
        from PIL import Image
    except ImportError as exc:  # pragma: no cover - Pillow is a development dependency
        raise RuntimeError("source image verification requires the declared Pillow dependency") from exc
    try:
        with Image.open(BytesIO(payload)) as image:
            image.load()
            image_format = image.format
            dimensions = image.size
    except Exception as exc:
        raise ValueError(f"unreadable source image: {description}") from exc
    if image_format != expected_format:
        raise ValueError(f"source image format mismatch for {description}: {image_format}")
    width, height = dimensions
    if width <= 0 or height <= 0:
        raise ValueError(f"source image dimensions must be positive: {description}")
    return dimensions


def _external_stem_number(stem: str) -> int:
    if not stem.isascii() or not stem.isdigit():
        raise ValueError(f"Digitize image stem must be a non-negative integer: {stem}")
    return int(stem)


def _parse_digitize_label(
    path: Path, class_map: DetectionClassMap
) -> tuple[SourceDetection, ...]:
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"Digitize label is not UTF-8: {path}") from exc
    detections = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        columns = line.split()
        if not columns:
            continue
        location = f"{path}:{line_number}"
        if len(columns) != 5:
            raise ValueError(f"Digitize YOLO row must have five columns: {location}")
        try:
            source_id = int(columns[0])
        except ValueError as exc:
            raise ValueError(f"invalid Digitize class ID: {location}") from exc
        try:
            assignment = class_map.for_digitize(source_id)
        except KeyError as exc:
            raise ValueError(f"unknown Digitize class ID {source_id}: {location}") from exc
        coordinates = []
        for token in columns[1:]:
            try:
                value = float(token)
            except ValueError as exc:
                raise ValueError(f"non-numeric Digitize box value: {location}") from exc
            if not math.isfinite(value):
                raise ValueError(f"non-finite Digitize box value: {location}")
            coordinates.append(value)
        x_center, y_center, width, height = coordinates
        _validate_normalized_box(x_center, y_center, width, height)
        if assignment.source_label is None:
            raise ValueError(f"Digitize source label is missing for class ID {source_id}")
        detections.append(
            SourceDetection(
                class_id=assignment.class_id,
                class_key=assignment.class_key,
                exact_symbol_key=None,
                x_center=x_center,
                y_center=y_center,
                width=width,
                height=height,
                source_label=assignment.source_label,
                element_id=None,
            )
        )
    return tuple(detections)


def load_digitize_sources(
    root: Path,
    class_map: DetectionClassMap,
    *,
    expected_data_yaml_sha256: str | None = None,
) -> list[SourceImage]:
    root = Path(root)
    data_yaml = _read_required_file(root / "data.yaml")
    actual_data_yaml_sha256 = hashlib.sha256(data_yaml).hexdigest()
    if (
        expected_data_yaml_sha256 is not None
        and actual_data_yaml_sha256 != expected_data_yaml_sha256
    ):
        raise ValueError("Digitize data.yaml SHA-256 mismatch")

    image_root = root / "images"
    if not image_root.is_dir():
        raise ValueError(f"Digitize flat image directory is missing: {image_root}")
    images: dict[str, Path] = {}
    for path in sorted(image_root.iterdir()):
        if not path.is_file() or path.suffix.lower() not in {".jpg", ".jpeg"}:
            continue
        if path.stem in images:
            raise ValueError(f"duplicate Digitize image stem: {path.stem}")
        images[path.stem] = path

    labels: dict[str, dict[str, Path]] = {}
    for split in _EXTERNAL_OUTPUT_GROUPS:
        label_root = root / "labels" / split
        if not label_root.is_dir():
            raise ValueError(f"Digitize label directory is missing: {label_root}")
        split_labels: dict[str, Path] = {}
        for path in sorted(label_root.iterdir()):
            if not path.is_file() or path.suffix.lower() != ".txt":
                continue
            if path.stem in split_labels:
                raise ValueError(f"duplicate Digitize label stem: {split}/{path.stem}")
            split_labels[path.stem] = path
        labels[split] = split_labels
    duplicate_stems = set(labels["train"]) & set(labels["val"])
    if duplicate_stems:
        raise ValueError(f"duplicate Digitize source stems across splits: {sorted(duplicate_stems)}")

    label_stems = set(labels["train"]) | set(labels["val"])
    missing_images = label_stems - set(images)
    orphan_images = set(images) - label_stems
    if missing_images or orphan_images:
        raise ValueError(
            "Digitize image/label stems do not match: "
            f"missing images={sorted(missing_images)}, orphan images={sorted(orphan_images)}"
        )

    samples = []
    output_names: set[str] = set()
    for split, output_group in _EXTERNAL_OUTPUT_GROUPS.items():
        for stem in sorted(labels[split], key=lambda value: (_external_stem_number(value), value)):
            image_path = images[stem]
            image_bytes = _read_required_file(image_path)
            _decode_image(image_bytes, str(image_path), "JPEG")
            output_name = f"digitize-{split}-{_external_stem_number(stem):06d}"
            if output_name in output_names:
                raise ValueError(f"duplicate Digitize output name: {output_name}")
            output_names.add(output_name)
            samples.append(
                SourceImage(
                    source_id=stem,
                    output_name=output_name,
                    source_split=split,
                    output_group=output_group,
                    image_path=image_path,
                    detections=_parse_digitize_label(labels[split][stem], class_map),
                    image_sha256=hashlib.sha256(image_bytes).hexdigest(),
                    family=None,
                    variant=None,
                    semantic_digest=None,
                )
            )
    return samples


def _sample_path(sample_root: Path, relative: Any) -> str:
    if not isinstance(relative, str) or not relative or "\\" in relative:
        raise ValueError("sample file path must be a non-empty POSIX relative path")
    path = PurePosixPath(relative)
    if path.is_absolute() or path.as_posix() != relative or any(part in {"", ".", ".."} for part in path.parts):
        raise ValueError(f"unsafe sample file path: {relative}")
    if not (sample_root / Path(*path.parts)).is_file():
        raise ValueError(f"required source file is missing: {sample_root / Path(*path.parts)}")
    return relative


def _validate_sample_declaration(sample: Any) -> None:
    if not isinstance(sample, dict):
        raise ValueError("synthetic sample manifest entry must be an object")
    sample_id = sample.get("sample_id")
    if (
        not isinstance(sample_id, str)
        or not sample_id
        or sample_id in {".", ".."}
        or "/" in sample_id
        or "\\" in sample_id
    ):
        raise ValueError(f"invalid synthetic sample identity: {sample_id!r}")
    if sample.get("split") not in _SYNTHETIC_OUTPUT_GROUPS:
        raise ValueError(f"invalid synthetic source split: {sample.get('split')!r}")
    if not isinstance(sample.get("family"), str) or not sample["family"]:
        raise ValueError(f"synthetic sample family is required: {sample_id}")
    for field in ("semantic_digest", "content_digest", "qa_content_digest", "raster_sha256"):
        _require_sha256(sample.get(field), f"{sample_id}.{field}")
    symbol_keys = sample.get("symbol_keys")
    if not isinstance(symbol_keys, list) or not symbol_keys:
        raise ValueError(f"synthetic sample symbol_keys must be non-empty: {sample_id}")
    if any(not isinstance(key, str) or not key for key in symbol_keys) or len(set(symbol_keys)) != len(symbol_keys):
        raise ValueError(f"invalid synthetic sample symbol_keys: {sample_id}")
    transforms = sample.get("transforms")
    if not isinstance(transforms, dict) or set(transforms) != set(SYNTHETIC_VARIANTS):
        raise ValueError(f"synthetic sample must declare all eight variants: {sample_id}")
    if not isinstance(sample.get("files"), list):
        raise ValueError(f"synthetic sample files must be a list: {sample_id}")


def _verify_sample_files(
    sample_root: Path, sample: dict[str, Any]
) -> dict[str, bytes]:
    contents: dict[str, bytes] = {}
    for record in sample["files"]:
        if not isinstance(record, dict):
            raise ValueError(f"invalid sample file record for {sample['sample_id']}")
        relative = _sample_path(sample_root, record.get("path"))
        if relative in contents:
            raise ValueError(f"duplicate sample file record: {sample['sample_id']}/{relative}")
        expected_sha256 = _require_sha256(
            record.get("sha256"), f"{sample['sample_id']}/{relative}.sha256"
        )
        expected_bytes = _strict_int(
            record.get("bytes"), f"{sample['sample_id']}/{relative}.bytes", minimum=0
        )
        payload = (sample_root / relative).read_bytes()
        if len(payload) != expected_bytes:
            raise ValueError(f"sample file size mismatch: {sample['sample_id']}/{relative}")
        if hashlib.sha256(payload).hexdigest() != expected_sha256:
            raise ValueError(f"sample file hash mismatch: {sample['sample_id']}/{relative}")
        contents[relative] = payload
    actual_files = {
        path.relative_to(sample_root).as_posix()
        for path in sample_root.rglob("*")
        if path.is_file() and path.relative_to(sample_root).as_posix() != "manifest.json"
    }
    if actual_files != set(contents):
        raise ValueError(f"sample file listing mismatch: {sample['sample_id']}")
    return contents


def _yolo_class_assignments(
    payload: bytes, class_map: DetectionClassMap, sample_id: str
) -> dict[int, DetectionClassAssignment]:
    classes = _json_object(payload, f"{sample_id}/annotations/yolo_classes.json")
    if not classes:
        raise ValueError(f"synthetic YOLO classes are empty: {sample_id}")
    assignments: dict[int, DetectionClassAssignment] = {}
    for raw_class_id, symbol_key in classes.items():
        if not raw_class_id.isascii() or not raw_class_id.isdigit() or str(int(raw_class_id)) != raw_class_id:
            raise ValueError(f"invalid synthetic YOLO class ID: {sample_id}/{raw_class_id!r}")
        class_id = int(raw_class_id)
        if class_id in assignments or not isinstance(symbol_key, str) or not symbol_key:
            raise ValueError(f"invalid synthetic YOLO class mapping: {sample_id}/{raw_class_id}")
        try:
            assignments[class_id] = class_map.for_symbol(symbol_key)
        except KeyError as exc:
            raise ValueError(f"unknown synthetic symbol key: {sample_id}/{symbol_key}") from exc
    return assignments


def _coco_categories(
    coco: dict[str, Any], assignments: dict[int, DetectionClassAssignment], location: str
) -> dict[int, str]:
    raw_categories = coco.get("categories")
    if not isinstance(raw_categories, list):
        raise ValueError(f"COCO categories must be a list: {location}")
    categories: dict[int, str] = {}
    for category in raw_categories:
        if not isinstance(category, dict):
            raise ValueError(f"invalid COCO category: {location}")
        category_id = _strict_int(category.get("id"), f"COCO category ID: {location}", minimum=1)
        symbol_key = category.get("name")
        if category_id in categories or not isinstance(symbol_key, str):
            raise ValueError(f"duplicate or invalid COCO category: {location}/{category_id}")
        assignment = assignments.get(category_id - 1)
        if assignment is None or assignment.exact_symbol_key != symbol_key:
            raise ValueError(f"unknown or misaligned COCO category: {location}/{category_id}")
        categories[category_id] = symbol_key
    return categories


def _validate_variant_transform(
    transform: dict[str, Any],
    declared: Any,
    *,
    dimensions: tuple[int, int],
    image_sha256: str,
    semantic_digest: str,
    location: str,
) -> None:
    if not isinstance(declared, dict):
        raise ValueError(f"missing manifest transform: {location}")
    actual_dimensions = (
        _strict_int(transform.get("width"), f"transform width: {location}", minimum=1),
        _strict_int(transform.get("height"), f"transform height: {location}", minimum=1),
    )
    if actual_dimensions != dimensions:
        raise ValueError(f"image/annotation dimension mismatch: {location}")
    declared_dimensions = (
        _strict_int(declared.get("width"), f"manifest transform width: {location}", minimum=1),
        _strict_int(declared.get("height"), f"manifest transform height: {location}", minimum=1),
    )
    if declared_dimensions != dimensions:
        raise ValueError(f"manifest/image dimension mismatch: {location}")
    source_sha256 = _require_sha256(
        transform.get("source_png_sha256"), f"transform source PNG SHA: {location}"
    )
    if source_sha256 != image_sha256:
        raise ValueError(f"source PNG SHA-256 mismatch: {location}")
    if declared.get("source_png_sha256") != image_sha256:
        raise ValueError(f"manifest source PNG SHA-256 mismatch: {location}")
    if transform.get("document_digest") != semantic_digest or declared.get("document_digest") != semantic_digest:
        raise ValueError(f"semantic digest mismatch: {location}")


def _parse_synthetic_coco(
    coco: dict[str, Any],
    *,
    categories: dict[int, str],
    assignments: dict[int, DetectionClassAssignment],
    dimensions: tuple[int, int],
    raster_relative: str,
    symbol_keys: set[str],
    location: str,
) -> tuple[SourceDetection, ...]:
    images = coco.get("images")
    raw_annotations = coco.get("annotations")
    if not isinstance(images, list) or len(images) != 1 or not isinstance(images[0], dict):
        raise ValueError(f"COCO must declare exactly one image: {location}")
    if not isinstance(raw_annotations, list):
        raise ValueError(f"COCO annotations must be a list: {location}")
    image = images[0]
    image_id = _strict_int(image.get("id"), f"COCO image ID: {location}")
    image_dimensions = (
        _strict_int(image.get("width"), f"COCO image width: {location}", minimum=1),
        _strict_int(image.get("height"), f"COCO image height: {location}", minimum=1),
    )
    if image_dimensions != dimensions:
        raise ValueError(f"COCO/image dimension mismatch: {location}")
    if image.get("file_name") != raster_relative:
        raise ValueError(f"COCO image identity mismatch: {location}")

    detections = []
    annotation_ids: set[int] = set()
    element_ids: set[str] = set()
    image_width, image_height = dimensions
    for annotation in raw_annotations:
        if not isinstance(annotation, dict):
            raise ValueError(f"invalid COCO annotation: {location}")
        annotation_id = _strict_int(annotation.get("id"), f"COCO annotation ID: {location}", minimum=1)
        if annotation_id in annotation_ids:
            raise ValueError(f"duplicate COCO annotation ID: {location}/{annotation_id}")
        annotation_ids.add(annotation_id)
        if annotation.get("image_id") != image_id:
            raise ValueError(f"COCO annotation/image identity mismatch: {location}/{annotation_id}")
        category_id = _strict_int(
            annotation.get("category_id"), f"COCO annotation category: {location}", minimum=1
        )
        if category_id not in categories:
            raise ValueError(f"unknown COCO annotation category: {location}/{category_id}")
        symbol_key = categories[category_id]
        if symbol_key not in symbol_keys:
            raise ValueError(f"emitted exact symbol is absent from final manifest: {location}/{symbol_key}")
        element_id = annotation.get("element_id")
        if not isinstance(element_id, str) or not element_id or element_id in element_ids:
            raise ValueError(f"invalid or duplicate COCO element ID: {location}/{annotation_id}")
        element_ids.add(element_id)
        bbox = annotation.get("bbox")
        if not isinstance(bbox, list) or len(bbox) != 4:
            raise ValueError(f"COCO bbox must have four numeric values: {location}/{annotation_id}")
        x, y, width, height = (
            _finite_number(value, f"COCO bbox: {location}/{annotation_id}") for value in bbox
        )
        if width <= 0 or height <= 0:
            raise ValueError(f"COCO bbox size must be positive: {location}/{annotation_id}")
        x_center = (x + width / 2) / image_width
        y_center = (y + height / 2) / image_height
        normalized_width = width / image_width
        normalized_height = height / image_height
        _validate_normalized_box(x_center, y_center, normalized_width, normalized_height)
        assignment = assignments[category_id - 1]
        detections.append(
            SourceDetection(
                class_id=assignment.class_id,
                class_key=assignment.class_key,
                exact_symbol_key=assignment.exact_symbol_key,
                x_center=x_center,
                y_center=y_center,
                width=normalized_width,
                height=normalized_height,
                source_label=symbol_key,
                element_id=element_id,
            )
        )
    return tuple(detections)


def load_synthetic_sources(
    root: Path,
    class_map: DetectionClassMap,
    *,
    expected_manifest_sha256: str | None = None,
) -> list[SourceImage]:
    root = Path(root)
    manifest_bytes = _read_required_file(root / "manifest.json")
    actual_manifest_sha256 = hashlib.sha256(manifest_bytes).hexdigest()
    if expected_manifest_sha256 is not None and actual_manifest_sha256 != expected_manifest_sha256:
        raise ValueError("synthetic root manifest SHA-256 mismatch")
    manifest = _json_object(manifest_bytes, str(root / "manifest.json"))
    if manifest.get("schema") != "pid-agent.multimodal-corpus/1":
        raise ValueError(f"unsupported synthetic corpus schema: {manifest.get('schema')!r}")
    raw_samples = manifest.get("samples")
    if not isinstance(raw_samples, list):
        raise ValueError("synthetic root manifest samples must be a list")

    declarations: dict[str, dict[str, Any]] = {}
    for sample in raw_samples:
        _validate_sample_declaration(sample)
        sample_id = sample["sample_id"]
        if sample_id in declarations:
            raise ValueError(f"duplicate synthetic sample identity: {sample_id}")
        declarations[sample_id] = sample

    samples = []
    output_names: set[str] = set()
    for sample_id in sorted(declarations):
        declaration = declarations[sample_id]
        sample_root = root / sample_id
        sample_manifest = _json_object(
            _read_required_file(sample_root / "manifest.json"),
            f"{sample_id}/manifest.json",
        )
        if sample_manifest != declaration:
            raise ValueError(f"root and per-sample manifest mismatch: {sample_id}")
        contents = _verify_sample_files(sample_root, declaration)
        assignments = _yolo_class_assignments(
            _read_required_file(sample_root / "annotations" / "yolo_classes.json")
            if "annotations/yolo_classes.json" not in contents
            else contents["annotations/yolo_classes.json"],
            class_map,
            sample_id,
        )
        final_symbol_keys = set(declaration["symbol_keys"])
        emitted_symbol_keys: set[str] = set()
        for variant in SYNTHETIC_VARIANTS:
            raster_relative = f"raster/{variant}.png"
            coco_relative = f"annotations/{variant}/coco.json"
            transform_relative = f"annotations/{variant}/transform.json"
            for relative in (raster_relative, coco_relative, transform_relative):
                if relative not in contents:
                    raise ValueError(f"missing required synthetic file: {sample_id}/{relative}")
            image_bytes = contents[raster_relative]
            image_sha256 = hashlib.sha256(image_bytes).hexdigest()
            dimensions = _decode_image(image_bytes, f"{sample_id}/{raster_relative}", "PNG")
            transform = _json_object(contents[transform_relative], f"{sample_id}/{transform_relative}")
            _validate_variant_transform(
                transform,
                declaration["transforms"][variant],
                dimensions=dimensions,
                image_sha256=image_sha256,
                semantic_digest=declaration["semantic_digest"],
                location=f"{sample_id}/{variant}",
            )
            if variant == "clean150" and declaration["raster_sha256"] != image_sha256:
                raise ValueError(f"sample clean150 raster SHA-256 mismatch: {sample_id}")
            coco = _json_object(contents[coco_relative], f"{sample_id}/{coco_relative}")
            categories = _coco_categories(coco, assignments, f"{sample_id}/{variant}")
            detections = _parse_synthetic_coco(
                coco,
                categories=categories,
                assignments=assignments,
                dimensions=dimensions,
                raster_relative=raster_relative,
                symbol_keys=final_symbol_keys,
                location=f"{sample_id}/{variant}",
            )
            emitted_symbol_keys.update(
                detection.exact_symbol_key
                for detection in detections
                if detection.exact_symbol_key is not None
            )
            output_name = f"{sample_id}-{variant}"
            if output_name in output_names:
                raise ValueError(f"duplicate synthetic output name: {output_name}")
            output_names.add(output_name)
            samples.append(
                SourceImage(
                    source_id=sample_id,
                    output_name=output_name,
                    source_split=declaration["split"],
                    output_group=_SYNTHETIC_OUTPUT_GROUPS[declaration["split"]],
                    image_path=sample_root / raster_relative,
                    detections=detections,
                    image_sha256=image_sha256,
                    family=declaration["family"],
                    variant=variant,
                    semantic_digest=declaration["semantic_digest"],
                )
            )
        if emitted_symbol_keys != final_symbol_keys:
            raise ValueError(
                f"synthetic variant union does not equal final manifest symbol keys: {sample_id}"
            )
    return samples


def assert_source_isolation(samples: list[SourceImage]) -> None:
    source_identities: dict[tuple[str, str], tuple[str, str | None, str | None]] = {}
    image_content: dict[str, tuple[str, str]] = {}
    semantic_content: dict[str, tuple[str, str]] = {}
    family_splits: dict[str, str] = {}
    output_names: set[str] = set()
    for sample in samples:
        origin = "synthetic" if sample.variant is not None else "digitize"
        if origin == "digitize":
            if sample.source_split not in _EXTERNAL_OUTPUT_GROUPS:
                raise ValueError(f"invalid external source split: {sample.source_id}")
            if sample.family is not None or sample.semantic_digest is not None:
                raise ValueError(f"external source has synthetic provenance: {sample.source_id}")
            if any(detection.exact_symbol_key is not None for detection in sample.detections):
                raise ValueError(f"external detection cannot have an exact symbol key: {sample.source_id}")
            expected_group = _EXTERNAL_OUTPUT_GROUPS[sample.source_split]
            expected_name = f"digitize-{sample.source_split}-{_external_stem_number(sample.source_id):06d}"
        else:
            if sample.variant not in SYNTHETIC_VARIANTS:
                raise ValueError(f"unknown synthetic variant: {sample.source_id}/{sample.variant}")
            if sample.source_split not in _SYNTHETIC_OUTPUT_GROUPS:
                raise ValueError(f"invalid synthetic source split: {sample.source_id}")
            if not sample.family or not sample.semantic_digest:
                raise ValueError(f"synthetic source provenance is incomplete: {sample.source_id}")
            expected_group = _SYNTHETIC_OUTPUT_GROUPS[sample.source_split]
            expected_name = f"{sample.source_id}-{sample.variant}"
            previous_family_split = family_splits.setdefault(sample.family, sample.source_split)
            if previous_family_split != sample.source_split:
                raise ValueError(f"family-exclusive split violation: {sample.family}")
        if sample.output_group != expected_group:
            raise ValueError(f"source split/output group mismatch: {sample.source_id}")
        if sample.output_name != expected_name:
            raise ValueError(f"source split/output name mismatch: {sample.source_id}")
        if sample.output_name in output_names:
            raise ValueError(f"duplicate source output name: {sample.output_name}")
        output_names.add(sample.output_name)

        source_key = (origin, sample.source_id)
        identity = (sample.source_split, sample.family, sample.semantic_digest)
        if source_key in source_identities and source_identities[source_key] != identity:
            raise ValueError(f"source sample split or identity changed: {sample.source_id}")
        source_identities[source_key] = identity

        content_key = f"{origin}:{sample.source_id}"
        if sample.image_sha256 in image_content:
            previous_content_key, previous_split = image_content[sample.image_sha256]
            if previous_content_key != content_key and previous_split != sample.source_split:
                raise ValueError("identical source image content occurs across splits")
        else:
            image_content[sample.image_sha256] = (content_key, sample.source_split)
        if origin == "synthetic" and sample.semantic_digest is not None:
            if sample.semantic_digest in semantic_content:
                previous_content_key, previous_split = semantic_content[sample.semantic_digest]
                if previous_content_key != content_key and previous_split != sample.source_split:
                    raise ValueError("identical synthetic semantic content occurs across splits")
            else:
                semantic_content[sample.semantic_digest] = (content_key, sample.source_split)


DETECTOR_DATASET_SCHEMA = "pid-agent.detector-dataset/1"
_OUTPUT_GROUPS = ("mixed_train", "synthetic_val", "external_val", "synthetic_test")
_CLASS_MAP_OUTPUT = "class-map.json"


@dataclass(frozen=True)
class DatasetBuildReport:
    sample_count: int
    detection_count: int
    group_counts: dict[str, int]
    manifest_sha256: str
    out: str
    backup_path: str | None


def _canonical_json_bytes(value: Any) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    ).encode("utf-8")


def _relative_path(value: Any, description: str) -> str:
    if not isinstance(value, str) or not value or "\\" in value:
        raise ValueError(f"{description} must be a non-empty POSIX relative path")
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or path.as_posix() != value
        or any(part in {"", ".", ".."} for part in path.parts)
    ):
        raise ValueError(f"unsafe relative path for {description}: {value!r}")
    return value


def _path_from_relative(root: Path, relative: str) -> Path:
    return root.joinpath(*PurePosixPath(relative).parts)


def _record_bytes(relative: str, payload: bytes) -> dict[str, Any]:
    return {
        "path": _relative_path(relative, "file record"),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "bytes": len(payload),
    }


def _yolo_label_bytes(detections: tuple[SourceDetection, ...]) -> bytes:
    lines = []
    for detection in detections:
        coordinates = tuple(
            _finite_number(value, "source detection coordinate")
            for value in (
                detection.x_center,
                detection.y_center,
                detection.width,
                detection.height,
            )
        )
        _validate_normalized_box(*coordinates)
        formatted = tuple(f"{value:.8f}" for value in coordinates)
        quantized = tuple(float(value) for value in formatted)
        try:
            _validate_normalized_box(*quantized)
        except ValueError as exc:
            raise ValueError(
                f"quantized detection box is invalid for class {detection.class_id}"
            ) from exc
        lines.append(f"{detection.class_id} {' '.join(formatted)}\n")
    return "".join(lines).encode("utf-8")


def _data_config_bytes(
    class_map: DetectionClassMap, *, evaluation_group: str | None = None
) -> bytes:
    lines = ["path: .", "usage_scope: research_only"]
    if evaluation_group is None:
        lines.extend(("train: images/mixed_train", "val: images/synthetic_val"))
    else:
        if evaluation_group not in {"external_val", "synthetic_test"}:
            raise ValueError(f"invalid evaluation-only group: {evaluation_group}")
        lines.extend(("evaluation_only: true", f"val: images/{evaluation_group}"))
    lines.append("names:")
    lines.extend(
        f"  {entry.class_id}: {entry.class_key}"
        for entry in sorted(class_map.classes, key=lambda entry: entry.class_id)
    )
    return ("\n".join(lines) + "\n").encode("utf-8")


def _detection_manifest(detection: SourceDetection) -> dict[str, Any]:
    payload = {
        "class_id": detection.class_id,
        "class_key": detection.class_key,
        "source_label": detection.source_label,
        "element_id": detection.element_id,
        "x_center": detection.x_center,
        "y_center": detection.y_center,
        "width": detection.width,
        "height": detection.height,
    }
    if detection.exact_symbol_key is not None:
        payload["exact_symbol_key"] = detection.exact_symbol_key
    return payload


def _source_annotation_path(
    digitize_root: Path, synthetic_root: Path, sample: SourceImage
) -> Path:
    if sample.variant is None:
        return (
            digitize_root
            / "labels"
            / sample.source_split
            / f"{sample.source_id}.txt"
        )
    return (
        synthetic_root
        / sample.source_id
        / "annotations"
        / sample.variant
        / "coco.json"
    )


def _path_is_within(path: Path, directory: Path) -> bool:
    return path == directory or directory in path.parents


def _validate_output_boundaries(
    out: Path, digitize_root: Path, synthetic_root: Path, class_map_path: Path
) -> None:
    resolved_out = out.resolve()
    for source_root in (digitize_root.resolve(), synthetic_root.resolve()):
        if _path_is_within(resolved_out, source_root) or _path_is_within(
            source_root, resolved_out
        ):
            raise ValueError("dataset output must be disjoint from both source trees")
    resolved_class_map = class_map_path.resolve()
    if _path_is_within(resolved_class_map, resolved_out):
        raise ValueError("class-map input must not be inside the output tree")


@contextmanager
def _output_lock(out: Path) -> Iterator[None]:
    lock_path = out.parent / f".{out.name}.lock"
    descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def _available_sidecar(out: Path, kind: str, extension: str = "") -> Path:
    base_name = f".{out.name}.{kind}-{os.getpid()}"
    candidate = out.parent / f"{base_name}{extension}"
    suffix = 1
    while os.path.lexists(candidate):
        candidate = out.parent / f"{base_name}-{suffix}{extension}"
        suffix += 1
    return candidate


def _recover_interrupted_commit(out: Path) -> None:
    out = Path(out)
    for record in sorted(out.parent.glob(f".{out.name}.commit-*.json")):
        payload = _json_object(record.read_bytes(), str(record))
        if Path(payload.get("out", "")).resolve() != out.resolve():
            raise ValueError(f"recovery record targets another output: {record}")
        backup_value = payload.get("backup")
        staging_value = payload.get("staging")
        if backup_value is not None and not isinstance(backup_value, str):
            raise ValueError(f"invalid recovery backup path: {record}")
        if not isinstance(staging_value, str):
            raise ValueError(f"invalid recovery staging path: {record}")
        backup = Path(backup_value) if backup_value is not None else None
        staging = Path(staging_value)
        if not os.path.lexists(out):
            if backup is not None and os.path.lexists(backup):
                os.replace(backup, out)
            elif staging.exists():
                verify_pid_detector_dataset(staging)
                os.replace(staging, out)
            else:
                raise FileNotFoundError(f"cannot recover detector dataset commit for {out}")
        if staging.exists():
            shutil.rmtree(staging)
        record.unlink()


def _install_staging_directory(
    staging: Path, out: Path, *, overwrite: bool = False
) -> Path | None:
    with _output_lock(out):
        _recover_interrupted_commit(out)
        output_exists = os.path.lexists(out)
        if output_exists and not overwrite:
            raise FileExistsError(
                f"refusing to overwrite late-created detector dataset: {out}"
            )
        backup = _available_sidecar(out, "backup") if output_exists else None
        record = _available_sidecar(out, "commit", ".json")
        record.write_bytes(
            _canonical_json_bytes(
                {
                    "schema": "pid-agent.detector-dataset-commit/1",
                    "out": str(out.resolve()),
                    "backup": str(backup.resolve()) if backup is not None else None,
                    "staging": str(staging.resolve()),
                }
            )
        )
        try:
            if backup is not None:
                os.replace(out, backup)
            os.replace(staging, out)
        except BaseException:
            if (
                not os.path.lexists(out)
                and backup is not None
                and os.path.lexists(backup)
            ):
                try:
                    os.replace(backup, out)
                except BaseException:
                    pass
            if os.path.lexists(out) or backup is None:
                record.unlink(missing_ok=True)
            raise
        record.unlink()
        return backup


def build_pid_detector_dataset(
    *,
    digitize_root: Path,
    synthetic_root: Path,
    class_map_path: Path,
    out: Path,
    expected_digitize_data_yaml_sha256: str | None = None,
    expected_synthetic_manifest_sha256: str | None = None,
    overwrite: bool = False,
) -> DatasetBuildReport:
    digitize_root = Path(digitize_root)
    synthetic_root = Path(synthetic_root)
    class_map_path = Path(class_map_path)
    out = Path(out)
    _validate_output_boundaries(out, digitize_root, synthetic_root, class_map_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with _output_lock(out):
        _recover_interrupted_commit(out)
        if os.path.lexists(out) and not overwrite:
            raise FileExistsError(f"refusing to overwrite existing detector dataset: {out}")

    class_map_bytes = _read_required_file(class_map_path)
    class_map = load_detection_class_map(class_map_path)
    digitize_data_yaml = _read_required_file(digitize_root / "data.yaml")
    synthetic_root_manifest = _read_required_file(synthetic_root / "manifest.json")
    digitize_samples = load_digitize_sources(
        digitize_root,
        class_map,
        expected_data_yaml_sha256=expected_digitize_data_yaml_sha256,
    )
    synthetic_samples = load_synthetic_sources(
        synthetic_root,
        class_map,
        expected_manifest_sha256=expected_synthetic_manifest_sha256,
    )
    samples = sorted(
        [*digitize_samples, *synthetic_samples],
        key=lambda sample: (sample.output_group, sample.output_name),
    )
    assert_source_isolation(samples)

    staging = Path(tempfile.mkdtemp(prefix=f".{out.name}.staging-", dir=out.parent))
    try:
        for group in _OUTPUT_GROUPS:
            (staging / "images" / group).mkdir(parents=True)
            (staging / "labels" / group).mkdir(parents=True)
        static_payloads = {
            _CLASS_MAP_OUTPUT: class_map_bytes,
            "data.yaml": _data_config_bytes(class_map),
            "data.external-val.yaml": _data_config_bytes(
                class_map, evaluation_group="external_val"
            ),
            "data.synthetic-test.yaml": _data_config_bytes(
                class_map, evaluation_group="synthetic_test"
            ),
        }
        for relative, payload in static_payloads.items():
            _path_from_relative(staging, relative).write_bytes(payload)

        sample_records = []
        output_records = []
        for sample in samples:
            source_type = "synthetic" if sample.variant is not None else "digitize"
            source_root = synthetic_root if source_type == "synthetic" else digitize_root
            source_image_relative = sample.image_path.relative_to(source_root).as_posix()
            _relative_path(source_image_relative, "source image")
            suffix = sample.image_path.suffix.lower()
            if suffix not in {".jpg", ".jpeg", ".png"}:
                raise ValueError(f"unsupported source image suffix: {sample.image_path}")
            output_image_relative = (
                f"images/{sample.output_group}/{sample.output_name}{suffix}"
            )
            output_label_relative = (
                f"labels/{sample.output_group}/{sample.output_name}.txt"
            )
            output_image_path = _path_from_relative(staging, output_image_relative)
            output_label_path = _path_from_relative(staging, output_label_relative)
            shutil.copyfile(sample.image_path, output_image_path)
            output_image_bytes = output_image_path.read_bytes()
            if hashlib.sha256(output_image_bytes).hexdigest() != sample.image_sha256:
                raise ValueError(f"copied image hash mismatch: {sample.output_name}")
            output_label_bytes = _yolo_label_bytes(sample.detections)
            output_label_path.write_bytes(output_label_bytes)
            output_image_record = _record_bytes(
                output_image_relative, output_image_bytes
            )
            output_label_record = _record_bytes(
                output_label_relative, output_label_bytes
            )
            output_records.extend((output_image_record, output_label_record))
            annotation_path = _source_annotation_path(
                digitize_root, synthetic_root, sample
            )
            annotation_bytes = _read_required_file(annotation_path)
            source_annotation_relative = annotation_path.relative_to(
                source_root
            ).as_posix()
            sample_records.append(
                {
                    "source_type": source_type,
                    "source_id": sample.source_id,
                    "source_split": sample.source_split,
                    "output_group": sample.output_group,
                    "output_name": sample.output_name,
                    "family": sample.family,
                    "variant": sample.variant,
                    "semantic_digest": sample.semantic_digest,
                    "source_image": {
                        "path": source_image_relative,
                        "sha256": sample.image_sha256,
                        "bytes": len(output_image_bytes),
                    },
                    "source_annotation": _record_bytes(
                        source_annotation_relative, annotation_bytes
                    ),
                    "output_image": output_image_record,
                    "output_label": output_label_record,
                    "detections": [
                        _detection_manifest(detection)
                        for detection in sample.detections
                    ],
                }
            )

        group_counts = {group: 0 for group in _OUTPUT_GROUPS}
        detection_count = 0
        for sample in sample_records:
            label = _path_from_relative(staging, sample["output_label"]["path"])
            lines = [
                line
                for line in label.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            group_counts[sample["output_group"]] += 1
            detection_count += len(lines)
        file_records = sorted(
            [
                *(
                    _record_bytes(relative, payload)
                    for relative, payload in static_payloads.items()
                ),
                *output_records,
            ],
            key=lambda record: record["path"],
        )
        manifest = {
            "schema": DETECTOR_DATASET_SCHEMA,
            "usage_scope": "research_only",
            "class_map": {
                "path": _CLASS_MAP_OUTPUT,
                "sha256": hashlib.sha256(class_map_bytes).hexdigest(),
                "bytes": len(class_map_bytes),
                "registry_fingerprint": class_map.registry_fingerprint,
            },
            "sources": {
                "digitize": {
                    "data_yaml_path": "data.yaml",
                    "data_yaml_sha256": hashlib.sha256(
                        digitize_data_yaml
                    ).hexdigest(),
                },
                "synthetic": {
                    "root_manifest_path": "manifest.json",
                    "root_manifest_sha256": hashlib.sha256(
                        synthetic_root_manifest
                    ).hexdigest(),
                },
            },
            "sample_count": len(sample_records),
            "detection_count": detection_count,
            "group_counts": group_counts,
            "files": file_records,
            "samples": sample_records,
        }
        (staging / "manifest.json").write_bytes(_canonical_json_bytes(manifest))
        staged_report = verify_pid_detector_dataset(staging)
        backup = _install_staging_directory(staging, out, overwrite=overwrite)
        return DatasetBuildReport(
            staged_report.sample_count,
            staged_report.detection_count,
            staged_report.group_counts,
            staged_report.manifest_sha256,
            str(out),
            str(backup) if backup is not None else None,
        )
    except BaseException:
        if staging.exists():
            shutil.rmtree(staging)
        raise


def _expect_object(
    value: Any, expected_keys: set[str], description: str
) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != expected_keys:
        raise ValueError(f"invalid {description} object or fields")
    return value


def _validate_record_shape(record: Any, description: str) -> None:
    record = _expect_object(record, {"path", "sha256", "bytes"}, description)
    _relative_path(record["path"], description)
    _require_sha256(record["sha256"], f"{description}.sha256")
    _strict_int(record["bytes"], f"{description}.bytes", minimum=0)


def _read_output_record(
    root: Path, record: Any, description: str
) -> tuple[dict[str, Any], bytes]:
    _validate_record_shape(record, description)
    payload = _read_required_file(_path_from_relative(root, record["path"]))
    if (
        len(payload) != record["bytes"]
        or hashlib.sha256(payload).hexdigest() != record["sha256"]
    ):
        raise ValueError(f"output file hash or size mismatch: {record['path']}")
    return record, payload


def _manifest_detection(
    value: Any,
    *,
    source_type: str,
    class_map: DetectionClassMap,
    external_by_label: dict[str, DetectionClassAssignment],
    description: str,
) -> SourceDetection:
    common_keys = {
        "class_id",
        "class_key",
        "source_label",
        "element_id",
        "x_center",
        "y_center",
        "width",
        "height",
    }
    expected_keys = common_keys | ({"exact_symbol_key"} if source_type == "synthetic" else set())
    detection = _expect_object(value, expected_keys, description)
    class_id = _strict_int(detection["class_id"], f"{description}.class_id", minimum=0)
    class_key = detection["class_key"]
    source_label = detection["source_label"]
    if not isinstance(class_key, str) or not class_key:
        raise ValueError(f"{description}.class_key must be non-empty")
    if not isinstance(source_label, str) or not source_label:
        raise ValueError(f"{description}.source_label must be non-empty")
    coordinates = tuple(
        _finite_number(detection[field], f"{description}.{field}")
        for field in ("x_center", "y_center", "width", "height")
    )
    _validate_normalized_box(*coordinates)
    if source_type == "digitize":
        assignment = external_by_label.get(source_label)
        element_id = detection["element_id"]
        if element_id is not None:
            raise ValueError(f"external detection element ID must be null: {description}")
        exact_symbol_key = None
    else:
        exact_symbol_key = detection["exact_symbol_key"]
        if not isinstance(exact_symbol_key, str) or not exact_symbol_key:
            raise ValueError(f"synthetic exact symbol key is required: {description}")
        try:
            assignment = class_map.for_symbol(exact_symbol_key)
        except KeyError as exc:
            raise ValueError(f"unknown exact symbol key: {description}") from exc
        element_id = detection["element_id"]
        if not isinstance(element_id, str) or not element_id:
            raise ValueError(f"synthetic element ID is required: {description}")
        if source_label != exact_symbol_key:
            raise ValueError(f"synthetic source label mismatch: {description}")
    if (
        assignment is None
        or assignment.class_id != class_id
        or assignment.class_key != class_key
        or assignment.source_label is not None
        and assignment.source_label != source_label
    ):
        raise ValueError(f"detection class mapping mismatch: {description}")
    return SourceDetection(
        class_id,
        class_key,
        exact_symbol_key,
        *coordinates,
        source_label,
        element_id,
    )


def _emitted_label_line_count(payload: bytes, description: str) -> int:
    try:
        lines = payload.decode("utf-8").splitlines()
    except UnicodeDecodeError as exc:
        raise ValueError(f"output label is not UTF-8: {description}") from exc
    count = 0
    for line in lines:
        if not line.strip():
            continue
        columns = line.split()
        if len(columns) != 5:
            raise ValueError(f"output label must have five columns: {description}")
        try:
            int(columns[0])
            coordinates = [float(value) for value in columns[1:]]
        except ValueError as exc:
            raise ValueError(f"invalid output label row: {description}") from exc
        if not all(math.isfinite(value) for value in coordinates):
            raise ValueError(f"non-finite output label row: {description}")
        _validate_normalized_box(*coordinates)
        count += 1
    return count


def verify_pid_detector_dataset(out: Path) -> DatasetBuildReport:
    out = Path(out)
    _recover_interrupted_commit(out)
    if out.is_symlink() or not out.is_dir():
        raise ValueError(f"detector dataset directory is missing or linked: {out}")
    manifest_bytes = _read_required_file(out / "manifest.json")
    manifest = _json_object(manifest_bytes, str(out / "manifest.json"))
    if manifest_bytes != _canonical_json_bytes(manifest):
        raise ValueError("detector dataset manifest is not canonical JSON")
    _expect_object(
        manifest,
        {
            "schema",
            "usage_scope",
            "class_map",
            "sources",
            "sample_count",
            "detection_count",
            "group_counts",
            "files",
            "samples",
        },
        "dataset manifest",
    )
    if manifest["schema"] != DETECTOR_DATASET_SCHEMA:
        raise ValueError(f"unsupported detector dataset schema: {manifest['schema']!r}")
    if manifest["usage_scope"] != "research_only":
        raise ValueError("detector dataset usage scope must be research_only")

    class_map_record = _expect_object(
        manifest["class_map"],
        {"path", "sha256", "bytes", "registry_fingerprint"},
        "class map provenance",
    )
    if class_map_record["path"] != _CLASS_MAP_OUTPUT:
        raise ValueError("class map output path must be class-map.json")
    _validate_record_shape(
        {key: class_map_record[key] for key in ("path", "sha256", "bytes")},
        "class map provenance",
    )
    class_map_bytes = _read_required_file(out / _CLASS_MAP_OUTPUT)
    if (
        len(class_map_bytes) != class_map_record["bytes"]
        or hashlib.sha256(class_map_bytes).hexdigest() != class_map_record["sha256"]
    ):
        raise ValueError("class map output hash or size mismatch")
    class_map = load_detection_class_map(out / _CLASS_MAP_OUTPUT)
    if class_map.registry_fingerprint != class_map_record["registry_fingerprint"]:
        raise ValueError("class map registry fingerprint drift")

    sources = _expect_object(
        manifest["sources"], {"digitize", "synthetic"}, "source manifests"
    )
    digitize_source = _expect_object(
        sources["digitize"], {"data_yaml_path", "data_yaml_sha256"}, "Digitize source"
    )
    synthetic_source = _expect_object(
        sources["synthetic"],
        {"root_manifest_path", "root_manifest_sha256"},
        "synthetic source",
    )
    if digitize_source["data_yaml_path"] != "data.yaml":
        raise ValueError("Digitize data.yaml provenance path drift")
    if synthetic_source["root_manifest_path"] != "manifest.json":
        raise ValueError("synthetic root manifest provenance path drift")
    _require_sha256(digitize_source["data_yaml_sha256"], "Digitize data.yaml SHA")
    _require_sha256(
        synthetic_source["root_manifest_sha256"], "synthetic root manifest SHA"
    )

    expected_static = {
        _CLASS_MAP_OUTPUT: class_map_bytes,
        "data.yaml": _data_config_bytes(class_map),
        "data.external-val.yaml": _data_config_bytes(
            class_map, evaluation_group="external_val"
        ),
        "data.synthetic-test.yaml": _data_config_bytes(
            class_map, evaluation_group="synthetic_test"
        ),
    }
    for relative, expected in expected_static.items():
        if _read_required_file(_path_from_relative(out, relative)) != expected:
            raise ValueError(f"dataset config or class map drift: {relative}")

    raw_samples = manifest["samples"]
    if not isinstance(raw_samples, list):
        raise ValueError("dataset manifest samples must be a list")
    external_by_label = {
        entry.source_label: class_map.for_digitize(entry.source_id)
        for entry in class_map.external_mappings
    }
    expected_file_records = [
        _record_bytes(relative, payload) for relative, payload in expected_static.items()
    ]
    verification_samples = []
    group_counts = {group: 0 for group in _OUTPUT_GROUPS}
    detection_count = 0
    sample_order = []
    for index, value in enumerate(raw_samples):
        description = f"sample[{index}]"
        sample = _expect_object(
            value,
            {
                "source_type",
                "source_id",
                "source_split",
                "output_group",
                "output_name",
                "family",
                "variant",
                "semantic_digest",
                "source_image",
                "source_annotation",
                "output_image",
                "output_label",
                "detections",
            },
            description,
        )
        source_type = sample["source_type"]
        source_id = sample["source_id"]
        if source_type not in {"digitize", "synthetic"} or not isinstance(source_id, str):
            raise ValueError(f"invalid source type or identity: {description}")
        for record_name in ("source_image", "source_annotation"):
            _validate_record_shape(sample[record_name], f"{description}.{record_name}")
        output_image, output_image_bytes = _read_output_record(
            out, sample["output_image"], f"{description}.output_image"
        )
        output_label, output_label_bytes = _read_output_record(
            out, sample["output_label"], f"{description}.output_label"
        )
        source_image = sample["source_image"]
        if (
            source_image["sha256"] != output_image["sha256"]
            or source_image["bytes"] != output_image["bytes"]
        ):
            raise ValueError(f"source/output image identity mismatch: {description}")
        if source_type == "digitize":
            source_split = sample["source_split"]
            if source_split not in _EXTERNAL_OUTPUT_GROUPS:
                raise ValueError(f"invalid external split: {description}")
            if (
                sample["family"] is not None
                or sample["variant"] is not None
                or sample["semantic_digest"] is not None
            ):
                raise ValueError(f"external sample has synthetic provenance: {description}")
            expected_group = _EXTERNAL_OUTPUT_GROUPS[source_split]
            expected_name = f"digitize-{source_split}-{_external_stem_number(source_id):06d}"
            source_path = PurePosixPath(source_image["path"])
            if (
                len(source_path.parts) != 2
                or source_path.parts[0] != "images"
                or source_path.stem != source_id
                or source_path.suffix.lower() not in {".jpg", ".jpeg"}
            ):
                raise ValueError(f"external source image path mismatch: {description}")
            if sample["source_annotation"]["path"] != (
                f"labels/{source_split}/{source_id}.txt"
            ):
                raise ValueError(f"external source annotation path mismatch: {description}")
            family = None
            variant = None
            semantic_digest = None
        else:
            source_split = sample["source_split"]
            family = sample["family"]
            variant = sample["variant"]
            semantic_digest = sample["semantic_digest"]
            if source_split not in _SYNTHETIC_OUTPUT_GROUPS:
                raise ValueError(f"invalid synthetic split: {description}")
            if not isinstance(family, str) or not family:
                raise ValueError(f"synthetic family is required: {description}")
            if variant not in SYNTHETIC_VARIANTS:
                raise ValueError(f"invalid synthetic variant: {description}")
            _require_sha256(semantic_digest, f"{description}.semantic_digest")
            if "/" in source_id or "\\" in source_id or source_id in {"", ".", ".."}:
                raise ValueError(f"invalid synthetic source identity: {description}")
            expected_group = _SYNTHETIC_OUTPUT_GROUPS[source_split]
            expected_name = f"{source_id}-{variant}"
            if source_image["path"] != f"{source_id}/raster/{variant}.png":
                raise ValueError(f"synthetic source image path mismatch: {description}")
            if sample["source_annotation"]["path"] != (
                f"{source_id}/annotations/{variant}/coco.json"
            ):
                raise ValueError(f"synthetic source annotation path mismatch: {description}")
        if sample["output_group"] != expected_group or sample["output_name"] != expected_name:
            raise ValueError(f"output group or name mismatch: {description}")
        suffix = PurePosixPath(source_image["path"]).suffix.lower()
        if output_image["path"] != f"images/{expected_group}/{expected_name}{suffix}":
            raise ValueError(f"output image path mismatch: {description}")
        if output_label["path"] != f"labels/{expected_group}/{expected_name}.txt":
            raise ValueError(f"output label path mismatch: {description}")

        raw_detections = sample["detections"]
        if not isinstance(raw_detections, list):
            raise ValueError(f"detections must be a list: {description}")
        detections = tuple(
            _manifest_detection(
                detection,
                source_type=source_type,
                class_map=class_map,
                external_by_label=external_by_label,
                description=f"{description}.detections[{detection_index}]",
            )
            for detection_index, detection in enumerate(raw_detections)
        )
        if output_label_bytes != _yolo_label_bytes(detections):
            raise ValueError(f"output label content mismatch: {description}")
        detection_count += _emitted_label_line_count(
            output_label_bytes, f"{description}.output_label"
        )
        group_counts[expected_group] += 1
        expected_file_records.extend((output_image, output_label))
        verification_samples.append(
            SourceImage(
                source_id=source_id,
                output_name=expected_name,
                source_split=source_split,
                output_group=expected_group,
                image_path=_path_from_relative(out, output_image["path"]),
                detections=detections,
                image_sha256=output_image["sha256"],
                family=family,
                variant=variant,
                semantic_digest=semantic_digest,
            )
        )
        sample_order.append((expected_group, expected_name))
    if sample_order != sorted(sample_order):
        raise ValueError("dataset manifest samples are not in canonical order")
    assert_source_isolation(verification_samples)

    actual_group_counts = dict(sorted(group_counts.items()))
    declared_groups = _expect_object(
        manifest["group_counts"], set(_OUTPUT_GROUPS), "group counts"
    )
    for group in _OUTPUT_GROUPS:
        _strict_int(declared_groups[group], f"group count {group}", minimum=0)
    if declared_groups != actual_group_counts:
        raise ValueError("dataset group counts drift")
    sample_count = _strict_int(manifest["sample_count"], "sample count", minimum=0)
    declared_detection_count = _strict_int(
        manifest["detection_count"], "detection count", minimum=0
    )
    if sample_count != len(verification_samples) or declared_detection_count != detection_count:
        raise ValueError("dataset sample or detection counts drift")

    raw_files = manifest["files"]
    if not isinstance(raw_files, list):
        raise ValueError("dataset manifest files must be a list")
    file_order = []
    for index, record in enumerate(raw_files):
        _validate_record_shape(record, f"files[{index}]")
        file_order.append(record["path"])
    if file_order != sorted(file_order) or len(file_order) != len(set(file_order)):
        raise ValueError("dataset manifest files are not unique and sorted")
    expected_file_records.sort(key=lambda record: record["path"])
    if raw_files != expected_file_records:
        raise ValueError("dataset file inventory drift")

    actual_files = set()
    actual_directories = set()
    for path in out.rglob("*"):
        metadata = path.lstat()
        relative = path.relative_to(out).as_posix()
        if stat.S_ISLNK(metadata.st_mode):
            raise ValueError(f"dataset output contains a symbolic link: {path}")
        if stat.S_ISREG(metadata.st_mode):
            if metadata.st_nlink != 1:
                raise ValueError(f"dataset output contains a hard-linked file: {path}")
            actual_files.add(relative)
        elif stat.S_ISDIR(metadata.st_mode):
            actual_directories.add(relative)
        else:
            raise ValueError(f"dataset output contains a non-regular entry: {path}")
    if actual_files != {record["path"] for record in expected_file_records} | {
        "manifest.json"
    }:
        raise ValueError("dataset actual file set differs from its manifest")
    expected_directories = {"images", "labels"}
    expected_directories.update(f"images/{group}" for group in _OUTPUT_GROUPS)
    expected_directories.update(f"labels/{group}" for group in _OUTPUT_GROUPS)
    if actual_directories != expected_directories:
        raise ValueError("dataset actual directory set drift")

    return DatasetBuildReport(
        sample_count,
        detection_count,
        actual_group_counts,
        hashlib.sha256(manifest_bytes).hexdigest(),
        str(out),
        None,
    )
