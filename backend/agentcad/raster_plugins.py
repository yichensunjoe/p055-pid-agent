from __future__ import annotations

import csv
import hashlib
import math
import shutil
import subprocess
import tempfile
from importlib import import_module
from io import BytesIO, StringIO
from pathlib import Path
from typing import Any, Protocol

from .pid_detector_dataset import load_detection_class_map
from .raster_geometry import trace_orthogonal_routes
from .raster_models import (
    PixelBox,
    RasterDetection,
    RasterExtractionPackage,
    RasterTextObservation,
    _load_raster_pixels,
    validate_raster_packet,
)

RASTER_EXTRACTOR_VERSION = "raster-dual-path/1"
_TESSERACT_TSV_FIELDS = (
    "level",
    "page_num",
    "block_num",
    "par_num",
    "line_num",
    "word_num",
    "left",
    "top",
    "width",
    "height",
    "conf",
    "text",
)


class RasterDetector(Protocol):
    @property
    def checkpoint_sha256(self) -> str: ...

    @property
    def checkpoint_model(self) -> str: ...

    @property
    def registry_fingerprint(self) -> str: ...

    @property
    def class_map_sha256(self) -> str: ...

    def detect(self, image_bytes: bytes) -> list[RasterDetection]: ...


class RasterOcr(Protocol):
    @property
    def ocr_engine(self) -> str: ...

    @property
    def ocr_version(self) -> str: ...

    def extract(self, image_bytes: bytes) -> list[RasterTextObservation]: ...


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tensor_values(value: Any) -> list[Any]:
    if hasattr(value, "detach"):
        value = value.detach()
    if hasattr(value, "cpu"):
        value = value.cpu()
    if hasattr(value, "tolist"):
        value = value.tolist()
    if not isinstance(value, list):
        raise ValueError("Ultralytics result tensors must convert to lists")
    return value


def _normalized_checkpoint_class_names(model: Any) -> tuple[Any, ...]:
    names = getattr(model, "names", None)
    if names is None:
        names = getattr(getattr(model, "model", None), "names", None)
    if isinstance(names, dict):
        normalized: dict[int, Any] = {}
        for key, value in names.items():
            if isinstance(key, bool):
                raise ValueError("checkpoint class names must use integer framework IDs")
            if isinstance(key, int):
                framework_id = key
            elif isinstance(key, str) and key.isdecimal():
                framework_id = int(key)
            else:
                raise ValueError("checkpoint class names must use integer framework IDs")
            if framework_id in normalized:
                raise ValueError("checkpoint class names contain duplicate framework IDs")
            normalized[framework_id] = value
        if set(normalized) != set(range(len(normalized))):
            raise ValueError("checkpoint class names must use contiguous framework IDs")
        return tuple(normalized[index] for index in range(len(normalized)))
    if isinstance(names, (list, tuple)):
        return tuple(names)
    raise ValueError("checkpoint class names are unavailable or unsupported")


def _validate_checkpoint_class_names(model: Any, expected: tuple[str, ...]) -> None:
    actual = _normalized_checkpoint_class_names(model)
    if actual != expected:
        raise ValueError(
            "checkpoint class names do not match the ordered class-map framework keys"
        )


class UltralyticsRasterDetector:
    def __init__(self, checkpoint: Path, class_map_path: Path) -> None:
        self.checkpoint = Path(checkpoint)
        self.class_map_path = Path(class_map_path)
        self._checkpoint_sha256 = _file_sha256(self.checkpoint)
        self._class_map_sha256 = _file_sha256(self.class_map_path)
        self._class_map = load_detection_class_map(self.class_map_path)
        if _file_sha256(self.class_map_path) != self._class_map_sha256:
            raise ValueError("class map content drift while loading")
        self.registry_fingerprint = self._class_map.registry_fingerprint
        self._class_keys = tuple(
            entry.class_key
            for entry in sorted(self._class_map.classes, key=lambda entry: entry.class_id)
        )
        self._model: Any | None = None
        self._checkpoint_model: str | None = None

    @property
    def checkpoint_sha256(self) -> str:
        return self._checkpoint_sha256

    @property
    def class_map_sha256(self) -> str:
        return self._class_map_sha256

    @property
    def checkpoint_model(self) -> str:
        if self._checkpoint_model is None:
            raise RuntimeError("checkpoint model is unavailable before detector inference")
        return self._checkpoint_model

    def _pinned_checkpoint_bytes(self) -> bytes:
        payload = self.checkpoint.read_bytes()
        if hashlib.sha256(payload).hexdigest() != self._checkpoint_sha256:
            raise ValueError("checkpoint content drift after content pinning")
        return payload

    def _load_model(self) -> Any:
        if self._model is not None:
            return self._model
        checkpoint_bytes = self._pinned_checkpoint_bytes()
        ultralytics = import_module("ultralytics")
        version = getattr(ultralytics, "__version__", None)
        if not isinstance(version, str) or not version:
            raise RuntimeError("Ultralytics version is unavailable")
        with tempfile.TemporaryDirectory(prefix="raster-ultralytics-") as directory:
            pinned_checkpoint = Path(directory) / "checkpoint.pt"
            pinned_checkpoint.write_bytes(checkpoint_bytes)
            model = ultralytics.YOLO(str(pinned_checkpoint))
        _validate_checkpoint_class_names(model, self._class_keys)
        self._model = model
        self._checkpoint_model = f"ultralytics-yolo/{version}"
        return self._model

    def detect(self, image_bytes: bytes) -> list[RasterDetection]:
        model = self._load_model()
        from PIL import Image

        with Image.open(BytesIO(image_bytes)) as source:
            with source.convert("RGB") as image:
                results = list(model.predict(source=image, verbose=False))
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

        detections: list[RasterDetection] = []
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


class TesseractRasterOcr:
    ocr_engine = "tesseract"

    def __init__(self, language: str = "eng", timeout_seconds: float = 30.0) -> None:
        if not isinstance(language, str) or not language or language != language.strip():
            raise ValueError("Tesseract language must be a non-empty trimmed string")
        if any(character.isspace() for character in language):
            raise ValueError("Tesseract language must not contain whitespace")
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            raise ValueError("Tesseract timeout must be a finite positive number")
        self.language = language
        self.timeout_seconds = float(timeout_seconds)
        self._executable: str | None = None
        self._ocr_version: str | None = None

    @property
    def ocr_version(self) -> str:
        self._ensure_version()
        assert self._ocr_version is not None
        return self._ocr_version

    def _run(self, arguments: list[str], *, input_bytes: bytes | None = None):
        if self._executable is None:
            self._executable = shutil.which("tesseract")
        if self._executable is None:
            raise RuntimeError("tesseract executable not found")
        command = [self._executable, *arguments]
        try:
            result = subprocess.run(
                command,
                input=input_bytes,
                capture_output=True,
                timeout=self.timeout_seconds,
                check=False,
                shell=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                f"tesseract timed out after {self.timeout_seconds:g} seconds"
            ) from exc
        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"tesseract failed with exit code {result.returncode}: {detail}")
        return result

    def _ensure_version(self) -> None:
        if self._ocr_version is not None:
            return
        result = self._run(["--version"])
        lines = result.stdout.decode("utf-8", errors="replace").splitlines()
        if not lines or not lines[0].startswith("tesseract "):
            raise ValueError("malformed Tesseract version output")
        version = lines[0].removeprefix("tesseract ").strip()
        if not version:
            raise ValueError("malformed Tesseract version output")
        self._ocr_version = version

    def extract(self, image_bytes: bytes) -> list[RasterTextObservation]:
        self._ensure_version()
        result = self._run(
            ["stdin", "stdout", "-l", self.language, "tsv"],
            input_bytes=image_bytes,
        )
        try:
            payload = result.stdout.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("malformed Tesseract TSV: output is not UTF-8") from exc
        return _parse_tesseract_tsv(payload)


def _parse_tesseract_tsv(payload: str) -> list[RasterTextObservation]:
    rows = csv.reader(StringIO(payload), delimiter="\t", quoting=csv.QUOTE_NONE)
    try:
        header = next(rows)
    except StopIteration as exc:
        raise ValueError("malformed Tesseract TSV header") from exc
    if tuple(header) != _TESSERACT_TSV_FIELDS:
        raise ValueError("malformed Tesseract TSV header")

    observations: list[RasterTextObservation] = []
    for line_number, row in enumerate(rows, start=2):
        if not row:
            continue
        if len(row) != len(_TESSERACT_TSV_FIELDS):
            raise ValueError(
                f"malformed Tesseract TSV row {line_number}: wrong number of columns"
            )
        values = dict(zip(_TESSERACT_TSV_FIELDS, row, strict=True))
        try:
            level = int(values["level"])
        except ValueError as exc:
            raise ValueError(f"malformed Tesseract TSV level at row {line_number}") from exc
        if level != 5:
            continue
        numeric: dict[str, int] = {}
        for field in ("left", "top", "width", "height"):
            try:
                numeric[field] = int(values[field])
            except ValueError as exc:
                raise ValueError(
                    f"malformed Tesseract TSV {field} at row {line_number}"
                ) from exc
        try:
            confidence = float(values["conf"])
        except ValueError as exc:
            raise ValueError(f"malformed Tesseract TSV conf at row {line_number}") from exc
        text = values["text"]
        if not text.strip():
            continue
        score = confidence / 100.0
        if numeric["width"] <= 0 or numeric["height"] <= 0:
            raise ValueError(f"invalid Tesseract box at row {line_number}")
        if not math.isfinite(score) or not 0.0 <= score <= 1.0:
            raise ValueError(f"invalid Tesseract confidence at row {line_number}")
        observations.append(
            RasterTextObservation(
                box=PixelBox(
                    x=float(numeric["left"]),
                    y=float(numeric["top"]),
                    width=float(numeric["width"]),
                    height=float(numeric["height"]),
                ),
                text=text,
                score=score,
            )
        )
    return observations


def extract_raster_packet(
    image_bytes: bytes,
    *,
    source_bytes: bytes | None,
    page: int,
    detector: RasterDetector,
    ocr: RasterOcr,
) -> RasterExtractionPackage:
    width, height, image_sha256, _ = _load_raster_pixels(image_bytes)
    if source_bytes is not None and not isinstance(source_bytes, bytes):
        raise ValueError("source_bytes must be bytes or None")
    actual_source = image_bytes if source_bytes is None else source_bytes
    detections = list(detector.detect(image_bytes))
    texts = list(ocr.extract(image_bytes))
    geometry = trace_orthogonal_routes(
        image_bytes,
        detections=detections,
        texts=texts,
    )
    packet = RasterExtractionPackage(
        schema="pid-agent.raster-extraction/1",
        source_sha256=hashlib.sha256(actual_source).hexdigest(),
        image_sha256=image_sha256,
        page=page,
        width=width,
        height=height,
        extractor_version=RASTER_EXTRACTOR_VERSION,
        procedure_version=geometry.procedure_version,
        checkpoint_sha256=detector.checkpoint_sha256,
        checkpoint_model=detector.checkpoint_model,
        ocr_engine=ocr.ocr_engine,
        ocr_version=ocr.ocr_version,
        registry_fingerprint=detector.registry_fingerprint,
        class_map_sha256=detector.class_map_sha256,
        detections=tuple(detections),
        texts=tuple(texts),
        routes=geometry.routes,
        connections=geometry.connections,
        issues=geometry.issues,
    )
    validate_raster_packet(packet, image_bytes=image_bytes, source_bytes=source_bytes)
    return packet
