from __future__ import annotations

import ctypes
import hashlib
import json
import math
import os
import platform
import shutil
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .pid_detector_dataset import DetectionClassMap, load_detection_class_map_bytes

FRAMEWORK_CLASS_MAPPING_SCHEMA = "pid-agent.framework-class-mapping/1"
TRAINING_VIEW_SCHEMA = "pid-agent.detector-training-view/1"
TRAINING_RESULT_SCHEMA = "pid-agent.detector-training-result/1"
EXPECTED_PERSISTENT_IDS = tuple(id_ for id_ in range(150) if id_ != 14)
TORCH_VERSION = "2.12.1"
TORCHVISION_VERSION = "0.27.1"
ULTRALYTICS_VERSION = "8.4.234"
_TRAIN = "mixed_train"
_VAL = "synthetic_val"
_SELECTED_GROUPS = (_TRAIN, _VAL)
_ALL_GROUPS = {*_SELECTED_GROUPS, "external_val", "synthetic_test"}


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class FrameworkClassMapping(_StrictModel):
    schema_: Literal[FRAMEWORK_CLASS_MAPPING_SCHEMA] = Field(alias="schema")
    class_map_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    registry_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    persistent_to_framework: dict[int, int]
    framework_to_persistent: dict[int, int]
    framework_class_keys: tuple[str, ...]
    mapping_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @property
    def schema(self) -> str:
        return self.schema_

    def to_framework(self, persistent_id: int) -> int:
        if isinstance(persistent_id, bool) or not isinstance(persistent_id, int):
            raise KeyError(persistent_id)
        return self.persistent_to_framework[persistent_id]

    def to_persistent(self, framework_id: int) -> int:
        if isinstance(framework_id, bool) or not isinstance(framework_id, int):
            raise KeyError(framework_id)
        return self.framework_to_persistent[framework_id]


@dataclass(frozen=True)
class TrainingViewReport:
    out: Path
    manifest_path: Path
    manifest_sha256: str
    source_manifest_sha256: str
    class_map_sha256: str
    mapping: FrameworkClassMapping
    group_counts: dict[str, int]
    sample_count: int
    detection_count: int


@dataclass(frozen=True)
class TrainingResult:
    out: Path
    result_path: Path
    result_sha256: str
    log: Path
    best_checkpoint: Path
    best_checkpoint_sha256: str
    last_checkpoint: Path
    last_checkpoint_sha256: str
    weights_sha256: str
    training_view_manifest_sha256: str
    data_config_sha256: str
    configuration: dict[str, Any]
    environment: dict[str, Any]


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


def _class_map_sha256(class_map: DetectionClassMap) -> str:
    if class_map.source_sha256 is not None:
        return class_map.source_sha256
    return hashlib.sha256(
        _canonical_json_bytes(class_map.model_dump(mode="json", by_alias=True))
    ).hexdigest()


def _mapping_without_hash(mapping: FrameworkClassMapping) -> dict[str, Any]:
    return mapping.model_dump(
        mode="json", by_alias=True, exclude={"mapping_sha256"}
    )


def _mapping_hash_bytes(content: dict[str, Any]) -> bytes:
    normalized = dict(content)
    for field in ("persistent_to_framework", "framework_to_persistent"):
        normalized[field] = {int(key): value for key, value in content[field].items()}
    return _canonical_json_bytes(normalized)


def _validate_framework_mapping(mapping: FrameworkClassMapping) -> None:
    persistent_ids = tuple(sorted(mapping.persistent_to_framework))
    framework_ids = tuple(sorted(mapping.framework_to_persistent))
    if persistent_ids != EXPECTED_PERSISTENT_IDS or framework_ids != tuple(range(149)):
        raise ValueError("framework mapping must use the exact persistent class IDs and gap")
    if len(mapping.framework_class_keys) != 149:
        raise ValueError("framework mapping must contain 149 class keys")
    for persistent_id in EXPECTED_PERSISTENT_IDS:
        framework_id = mapping.persistent_to_framework[persistent_id]
        if mapping.framework_to_persistent.get(framework_id) != persistent_id:
            raise ValueError("framework mapping is not bidirectional")
    expected_hash = hashlib.sha256(
        _mapping_hash_bytes(_mapping_without_hash(mapping))
    ).hexdigest()
    if mapping.mapping_sha256 != expected_hash:
        raise ValueError("framework mapping SHA-256 does not match its content")


def build_framework_class_mapping(
    class_map: DetectionClassMap,
) -> FrameworkClassMapping:
    ordered = tuple(sorted(class_map.classes, key=lambda entry: entry.class_id))
    if tuple(entry.class_id for entry in ordered) != EXPECTED_PERSISTENT_IDS:
        raise ValueError(
            "persistent class IDs must be exactly 0–149 except intentional gap 14"
        )
    persistent_to_framework = {
        entry.class_id: framework_id for framework_id, entry in enumerate(ordered)
    }
    framework_to_persistent = {
        framework_id: persistent_id
        for persistent_id, framework_id in persistent_to_framework.items()
    }
    content = {
        "schema": FRAMEWORK_CLASS_MAPPING_SCHEMA,
        "class_map_sha256": _class_map_sha256(class_map),
        "registry_fingerprint": class_map.registry_fingerprint,
        "persistent_to_framework": persistent_to_framework,
        "framework_to_persistent": framework_to_persistent,
        "framework_class_keys": [entry.class_key for entry in ordered],
    }
    mapping = FrameworkClassMapping.model_validate(
        {
            **content,
            "mapping_sha256": hashlib.sha256(_mapping_hash_bytes(content)).hexdigest(),
        }
    )
    _validate_framework_mapping(mapping)
    return mapping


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


def _validate_record(record: Any, description: str) -> dict[str, Any]:
    if not isinstance(record, dict) or set(record) != {"path", "sha256", "bytes"}:
        raise ValueError(f"invalid {description} record")
    _relative_path(record["path"], description)
    sha256 = record["sha256"]
    if (
        not isinstance(sha256, str)
        or len(sha256) != 64
        or any(character not in "0123456789abcdef" for character in sha256)
    ):
        raise ValueError(f"{description} SHA-256 must be lowercase hexadecimal")
    if (
        isinstance(record["bytes"], bool)
        or not isinstance(record["bytes"], int)
        or record["bytes"] < 0
    ):
        raise ValueError(f"{description} byte count must be a nonnegative integer")
    return record


def _verify_record_payload(record: dict[str, Any], payload: bytes, description: str) -> None:
    if len(payload) != record["bytes"] or hashlib.sha256(payload).hexdigest() != record["sha256"]:
        raise ValueError(f"{description} hash or size mismatch: {record['path']}")


def _read_record(root: Path, record: Any, description: str) -> tuple[dict[str, Any], bytes]:
    validated = _validate_record(record, description)
    path = _path_from_relative(root, validated["path"])
    if not path.is_file():
        raise ValueError(f"required {description} is missing: {path}")
    payload = path.read_bytes()
    _verify_record_payload(validated, payload, description)
    return validated, payload


def _output_record(relative: str, payload: bytes) -> dict[str, Any]:
    return {
        "path": _relative_path(relative, "training view output"),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "bytes": len(payload),
    }


def _path_is_within(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def _validate_disjoint_trees(first: Path, second: Path, description: str) -> None:
    resolved_first = first.resolve()
    resolved_second = second.resolve()
    if _path_is_within(resolved_first, resolved_second) or _path_is_within(
        resolved_second, resolved_first
    ):
        raise ValueError(description)


def _rename_directory_noreplace(source: Path, destination: Path) -> None:
    if sys.platform == "darwin":
        function_name = "renameatx_np"
        at_fdcwd = -2
        no_replace = 0x00000004
    elif sys.platform.startswith("linux"):
        function_name = "renameat2"
        at_fdcwd = -100
        no_replace = 0x00000001
    else:
        raise RuntimeError(
            f"atomic no-replace directory rename is unsupported on {sys.platform}"
        )
    libc = ctypes.CDLL(None, use_errno=True)
    try:
        rename = getattr(libc, function_name)
    except AttributeError as exc:
        raise RuntimeError(
            f"atomic no-replace directory rename requires {function_name}"
        ) from exc
    rename.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    ]
    rename.restype = ctypes.c_int
    ctypes.set_errno(0)
    result = rename(
        at_fdcwd,
        os.fsencode(source),
        at_fdcwd,
        os.fsencode(destination),
        no_replace,
    )
    if result != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(destination))


def _data_config_bytes(mapping: FrameworkClassMapping, out: Path) -> bytes:
    lines = [
        f"path: {json.dumps(str(out.resolve()), ensure_ascii=False)}",
        "usage_scope: research_only",
        f"train: images/{_TRAIN}",
        f"val: images/{_VAL}",
        "names:",
    ]
    lines.extend(
        f"  {framework_id}: {class_key}"
        for framework_id, class_key in enumerate(mapping.framework_class_keys)
    )
    return ("\n".join(lines) + "\n").encode("utf-8")


def _remap_label(
    payload: bytes, mapping: FrameworkClassMapping, description: str
) -> tuple[bytes, int]:
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{description} is not UTF-8") from exc
    output_lines = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        columns = line.split()
        if len(columns) != 5:
            raise ValueError(f"{description}:{line_number} must have five columns")
        try:
            persistent_id = int(columns[0])
            coordinates = [float(value) for value in columns[1:]]
        except ValueError as exc:
            raise ValueError(f"invalid label row at {description}:{line_number}") from exc
        if str(persistent_id) != columns[0]:
            raise ValueError(f"noncanonical class ID at {description}:{line_number}")
        if not all(math.isfinite(value) for value in coordinates):
            raise ValueError(f"non-finite label row at {description}:{line_number}")
        x_center, y_center, width, height = coordinates
        if (
            not 0 <= x_center <= 1
            or not 0 <= y_center <= 1
            or not 0 < width <= 1
            or not 0 < height <= 1
            or x_center - width / 2 < -1e-9
            or y_center - height / 2 < -1e-9
            or x_center + width / 2 > 1 + 1e-9
            or y_center + height / 2 > 1 + 1e-9
        ):
            raise ValueError(f"out-of-image label row at {description}:{line_number}")
        try:
            framework_id = mapping.to_framework(persistent_id)
        except KeyError as exc:
            raise ValueError(
                f"unknown persistent class ID {persistent_id} at {description}:{line_number}"
            ) from exc
        output_lines.append(f"{framework_id} {' '.join(columns[1:])}\n")
    return "".join(output_lines).encode("utf-8"), len(output_lines)


def prepare_training_view(dataset_root: Path, out: Path) -> TrainingViewReport:
    dataset_root = Path(dataset_root)
    out = Path(out)
    if dataset_root.is_symlink() or not dataset_root.is_dir():
        raise ValueError("detector dataset root must be a real directory")
    _validate_disjoint_trees(
        dataset_root, out, "training view must be disjoint from the delivered dataset"
    )
    if os.path.lexists(out):
        raise FileExistsError(f"refusing to overwrite existing training view: {out}")

    source_manifest_bytes = dataset_root.joinpath("manifest.json").read_bytes()
    source_manifest = _json_object(source_manifest_bytes, "detector dataset manifest")
    if source_manifest.get("schema") != "pid-agent.detector-dataset/1":
        raise ValueError("unsupported detector dataset schema")
    if source_manifest.get("usage_scope") != "research_only":
        raise ValueError("detector dataset usage scope must be research_only")
    class_map_record = source_manifest.get("class_map")
    if not isinstance(class_map_record, dict) or class_map_record.get("path") != "class-map.json":
        raise ValueError("detector class map must be class-map.json")
    _, class_map_bytes = _read_record(
        dataset_root,
        {key: class_map_record.get(key) for key in ("path", "sha256", "bytes")},
        "detector class map",
    )
    class_map = load_detection_class_map_bytes(class_map_bytes)
    if class_map.registry_fingerprint != class_map_record.get("registry_fingerprint"):
        raise ValueError("detector class map registry fingerprint drift")
    mapping = build_framework_class_mapping(class_map)

    raw_samples = source_manifest.get("samples")
    if not isinstance(raw_samples, list) or not raw_samples:
        raise ValueError("detector dataset samples must be a nonempty list")
    if source_manifest.get("sample_count") != len(raw_samples):
        raise ValueError("detector dataset sample count drift")
    declared_group_counts = source_manifest.get("group_counts")
    if not isinstance(declared_group_counts, dict):
        raise ValueError("detector dataset group counts are missing")
    actual_all_groups = {}
    selected_samples = []
    for sample in raw_samples:
        if not isinstance(sample, dict) or sample.get("output_group") not in _ALL_GROUPS:
            raise ValueError("detector dataset has an unknown output group")
        group = sample["output_group"]
        actual_all_groups[group] = actual_all_groups.get(group, 0) + 1
        if group in _SELECTED_GROUPS:
            selected_samples.append(sample)
    if actual_all_groups != declared_group_counts:
        raise ValueError("detector dataset group counts drift")
    selected_samples.sort(
        key=lambda sample: (
            sample["output_group"],
            sample["output_image"]["path"],
        )
    )
    if not selected_samples or any(
        group not in actual_all_groups for group in _SELECTED_GROUPS
    ):
        raise ValueError("training view requires mixed_train and synthetic_val samples")

    out.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{out.name}.staging-", dir=out.parent))
    try:
        for group in _SELECTED_GROUPS:
            (staging / "images" / group).mkdir(parents=True)
            (staging / "labels" / group).mkdir(parents=True)
        mapping_bytes = _canonical_json_bytes(
            mapping.model_dump(mode="json", by_alias=True)
        )
        (staging / "framework-class-map.json").write_bytes(mapping_bytes)
        data_config_bytes = _data_config_bytes(mapping, out)
        (staging / "data.yaml").write_bytes(data_config_bytes)
        output_records = [
            _output_record("framework-class-map.json", mapping_bytes),
            _output_record("data.yaml", data_config_bytes),
        ]
        view_samples = []
        seen_paths = set()
        detection_count = 0
        for sample in selected_samples:
            group = sample["output_group"]
            image_record, image_bytes = _read_record(
                dataset_root, sample.get("output_image"), "source image"
            )
            label_record, label_bytes = _read_record(
                dataset_root, sample.get("output_label"), "source label"
            )
            image_relative = image_record["path"]
            label_relative = label_record["path"]
            if not image_relative.startswith(f"images/{group}/") or not label_relative.startswith(
                f"labels/{group}/"
            ):
                raise ValueError("selected sample path does not match its output group")
            if image_relative in seen_paths or label_relative in seen_paths:
                raise ValueError("duplicate selected sample output path")
            seen_paths.update((image_relative, label_relative))
            destination_image = _path_from_relative(staging, image_relative)
            shutil.copyfile(
                _path_from_relative(dataset_root, image_relative), destination_image
            )
            copied_image_bytes = destination_image.read_bytes()
            _verify_record_payload(image_record, copied_image_bytes, "copied image")
            if copied_image_bytes != image_bytes:
                raise ValueError("source image drift while copying")
            remapped_label, label_count = _remap_label(
                label_bytes, mapping, label_relative
            )
            _path_from_relative(staging, label_relative).write_bytes(remapped_label)
            detection_count += label_count
            output_image = _output_record(image_relative, copied_image_bytes)
            output_label = _output_record(label_relative, remapped_label)
            output_records.extend((output_image, output_label))
            view_samples.append(
                {
                    "output_group": group,
                    "source_image_sha256": image_record["sha256"],
                    "source_label_sha256": label_record["sha256"],
                    "output_image": output_image,
                    "output_label": output_label,
                }
            )

        group_counts = {
            group: actual_all_groups[group] for group in _SELECTED_GROUPS
        }
        manifest_payload = {
            "schema": TRAINING_VIEW_SCHEMA,
            "usage_scope": "research_only",
            "train": _TRAIN,
            "val": _VAL,
            "source_manifest_sha256": hashlib.sha256(source_manifest_bytes).hexdigest(),
            "class_map_sha256": mapping.class_map_sha256,
            "registry_fingerprint": mapping.registry_fingerprint,
            "mapping_sha256": mapping.mapping_sha256,
            "framework_mapping": mapping.model_dump(mode="json", by_alias=True),
            "group_counts": group_counts,
            "sample_count": len(selected_samples),
            "detection_count": detection_count,
            "files": sorted(output_records, key=lambda record: record["path"]),
            "samples": view_samples,
        }
        view_manifest_bytes = _canonical_json_bytes(manifest_payload)
        (staging / "training-view.json").write_bytes(view_manifest_bytes)
        if os.path.lexists(out):
            raise FileExistsError(f"refusing to overwrite late-created training view: {out}")
        _rename_directory_noreplace(staging, out)
    except BaseException:
        if staging.exists():
            shutil.rmtree(staging)
        raise
    return TrainingViewReport(
        out=out,
        manifest_path=out / "training-view.json",
        manifest_sha256=hashlib.sha256(view_manifest_bytes).hexdigest(),
        source_manifest_sha256=hashlib.sha256(source_manifest_bytes).hexdigest(),
        class_map_sha256=mapping.class_map_sha256,
        mapping=mapping,
        group_counts=group_counts,
        sample_count=len(selected_samples),
        detection_count=detection_count,
    )


def _validate_training_view(view: Path) -> tuple[dict[str, Any], bytes, bytes]:
    manifest_bytes = view.joinpath("training-view.json").read_bytes()
    manifest = _json_object(manifest_bytes, "training view manifest")
    if manifest.get("schema") != TRAINING_VIEW_SCHEMA:
        raise ValueError("unsupported training view schema")
    if manifest.get("usage_scope") != "research_only":
        raise ValueError("training view usage scope must be research_only")
    if manifest.get("train") != _TRAIN or manifest.get("val") != _VAL:
        raise ValueError("training view must train on mixed_train and validate on synthetic_val")
    mapping = FrameworkClassMapping.model_validate(manifest.get("framework_mapping"))
    _validate_framework_mapping(mapping)
    mapping_bytes = view.joinpath("framework-class-map.json").read_bytes()
    if _json_object(mapping_bytes, "framework class mapping") != manifest["framework_mapping"]:
        raise ValueError("framework class mapping file drift")
    expected_config = _data_config_bytes(mapping, view)
    records = manifest.get("files")
    if not isinstance(records, list) or not records:
        raise ValueError("training view files are missing")
    allowed_static = {"data.yaml", "framework-class-map.json"}
    manifest_paths = set()
    for record in records:
        validated, payload = _read_record(view, record, "training view file")
        relative = validated["path"]
        if relative in manifest_paths:
            raise ValueError(f"duplicate training view file record: {relative}")
        manifest_paths.add(relative)
        allowed_groups = tuple(
            f"{kind}/{group}/" for kind in ("images", "labels") for group in _SELECTED_GROUPS
        )
        if relative not in allowed_static and not relative.startswith(allowed_groups):
            raise ValueError(f"held-out or unknown training view input: {relative}")
        if relative == "data.yaml" and payload != expected_config:
            raise ValueError("training view data config drift")
    actual_paths = {
        path.relative_to(view).as_posix()
        for path in view.rglob("*")
        if path.is_file()
    }
    if actual_paths != {*manifest_paths, "training-view.json"}:
        raise ValueError("training view file set does not exactly match its manifest")
    return manifest, manifest_bytes, expected_config


class _Tee:
    def __init__(self, *streams) -> None:
        self.streams = streams

    def write(self, value: str) -> int:
        for stream in self.streams:
            stream.write(value)
        return len(value)

    def flush(self) -> None:
        for stream in self.streams:
            stream.flush()


def _output_tensor_devices(value: Any) -> list[str]:
    if hasattr(value, "device"):
        return [str(value.device)]
    if isinstance(value, dict):
        return [
            device
            for key in sorted(value, key=str)
            for device in _output_tensor_devices(value[key])
        ]
    if isinstance(value, (list, tuple)):
        return [device for item in value for device in _output_tensor_devices(item)]
    return []


def _require_mps_devices(devices: list[str], description: str) -> None:
    if not devices or any(not device.startswith("mps") for device in devices):
        raise RuntimeError(f"{description} did not execute on MPS: {devices}")


def _remove_framework_caches(training_view: Path) -> None:
    for group in _SELECTED_GROUPS:
        training_view.joinpath("labels", f"{group}.cache").unlink(missing_ok=True)


def _load_ml_frameworks():
    torch = import_module("torch")
    torchvision = import_module("torchvision")
    ultralytics = import_module("ultralytics")
    actual_versions = (
        getattr(torch, "__version__", None),
        getattr(torchvision, "__version__", None),
        getattr(ultralytics, "__version__", None),
    )
    expected_versions = (TORCH_VERSION, TORCHVISION_VERSION, ULTRALYTICS_VERSION)
    if actual_versions != expected_versions:
        raise RuntimeError(
            f"pinned ML framework versions are required: {expected_versions}; "
            f"got {actual_versions}"
        )
    return torch, ultralytics


def train_pid_detector(
    training_view: Path,
    weights: Path,
    out: Path,
    *,
    epochs: int = 12,
    imgsz: int = 960,
    batch: int = 4,
    device: str = "mps",
    seed: int = 20261211,
) -> TrainingResult:
    training_view = Path(training_view)
    weights = Path(weights)
    out = Path(out)
    if os.path.lexists(out):
        raise FileExistsError(f"refusing to overwrite existing training output: {out}")
    if device != "mps":
        raise ValueError("device must be 'mps'; CPU fallback is disabled")
    for value, name in ((epochs, "epochs"), (imgsz, "imgsz"), (batch, "batch")):
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError(f"{name} must be a positive integer")
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise ValueError("seed must be a nonnegative integer")
    if not weights.is_file():
        raise ValueError(f"initial weights are missing: {weights}")
    _validate_disjoint_trees(
        training_view, out, "training output must be disjoint from the training view"
    )
    view_manifest, view_manifest_bytes, data_config_bytes = _validate_training_view(
        training_view
    )
    weights_sha256 = hashlib.sha256(weights.read_bytes()).hexdigest()

    configuration = {
        "data": "data.yaml",
        "epochs": epochs,
        "imgsz": imgsz,
        "batch": batch,
        "device": device,
        "seed": seed,
        "deterministic": True,
        "workers": 0,
        "project": "runs",
        "name": "train",
        "exist_ok": False,
        "val": True,
        "save": True,
        "verbose": True,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{out.name}.staging-", dir=out.parent))
    log_path = staging / "training.log"
    try:
        pinned_weights = staging / "initial-weights.pt"
        shutil.copyfile(weights, pinned_weights)
        if hashlib.sha256(pinned_weights.read_bytes()).hexdigest() != weights_sha256:
            raise ValueError("initial weights drift while pinning")
        with log_path.open("w", encoding="utf-8") as log_stream:
            tee_out = _Tee(sys.stdout, log_stream)
            tee_err = _Tee(sys.stderr, log_stream)
            with redirect_stdout(tee_out), redirect_stderr(tee_err):
                torch, ultralytics = _load_ml_frameworks()
                mps_available = bool(torch.backends.mps.is_available())
                mps_built = bool(torch.backends.mps.is_built())
                if not mps_available:
                    raise RuntimeError("MPS is unavailable; refusing to fall back to CPU")
                probe = torch.tensor([1.0, 2.0], device=device)
                probe_result = (probe * probe).sum()
                probe_value = float(probe_result.item())
                if probe_value != 5.0:
                    raise RuntimeError(f"unexpected MPS tensor operation result: {probe_value}")
                _require_mps_devices([str(probe.device)], "MPS tensor operation")
                print(
                    "MPS preflight: "
                    f"available={mps_available} built={mps_built} "
                    f"tensor={probe_value:g} device={probe.device}"
                )
                model = ultralytics.YOLO(str(pinned_weights))
                try:
                    model.train(
                        data=str(training_view / "data.yaml"),
                        epochs=epochs,
                        imgsz=imgsz,
                        batch=batch,
                        device=device,
                        seed=seed,
                        deterministic=True,
                        workers=0,
                        project=str(staging / "runs"),
                        name="train",
                        exist_ok=False,
                        val=True,
                        save=True,
                        verbose=True,
                    )
                finally:
                    _remove_framework_caches(training_view)
                best_checkpoint = staging / "runs" / "train" / "weights" / "best.pt"
                last_checkpoint = staging / "runs" / "train" / "weights" / "last.pt"
                if not best_checkpoint.is_file() or not last_checkpoint.is_file():
                    raise RuntimeError("Ultralytics did not produce best.pt and last.pt")

                inference_model = ultralytics.YOLO(str(best_checkpoint))
                network = inference_model.model.to(device).eval()
                parameter_devices = sorted(
                    {str(parameter.device) for parameter in network.parameters()}
                )
                _require_mps_devices(parameter_devices, "checkpoint parameters")
                inference_input = torch.zeros((1, 3, imgsz, imgsz), device=device)
                with torch.no_grad():
                    inference_output = network(inference_input)
                output_devices = sorted(set(_output_tensor_devices(inference_output)))
                _require_mps_devices([str(inference_input.device)], "inference input")
                _require_mps_devices(output_devices, "inference output")

        best_checkpoint_sha256 = hashlib.sha256(best_checkpoint.read_bytes()).hexdigest()
        last_checkpoint_sha256 = hashlib.sha256(last_checkpoint.read_bytes()).hexdigest()
        environment = {
            "python_version": sys.version,
            "platform": platform.platform(),
            "machine": platform.machine(),
            "torch_version": TORCH_VERSION,
            "torchvision_version": TORCHVISION_VERSION,
            "ultralytics_version": ULTRALYTICS_VERSION,
            "mps_built": mps_built,
            "mps_available": mps_available,
            "mps_tensor_operation": {
                "expression": "sum([1, 2] * [1, 2])",
                "result": probe_value,
                "device": str(probe.device),
            },
            "inference_devices": {
                "parameters": parameter_devices,
                "input": str(inference_input.device),
                "outputs": output_devices,
            },
        }
        result_payload = {
            "schema": TRAINING_RESULT_SCHEMA,
            "usage_scope": "research_only",
            "configuration": configuration,
            "environment": environment,
            "training_view_manifest_sha256": hashlib.sha256(
                view_manifest_bytes
            ).hexdigest(),
            "data_config_sha256": hashlib.sha256(data_config_bytes).hexdigest(),
            "weights": "initial-weights.pt",
            "weights_sha256": weights_sha256,
            "log": "training.log",
            "best_checkpoint": "runs/train/weights/best.pt",
            "best_checkpoint_sha256": best_checkpoint_sha256,
            "last_checkpoint": "runs/train/weights/last.pt",
            "last_checkpoint_sha256": last_checkpoint_sha256,
            "source_sample_count": view_manifest["sample_count"],
            "source_group_counts": view_manifest["group_counts"],
        }
        result_bytes = _canonical_json_bytes(result_payload)
        (staging / "training-result.json").write_bytes(result_bytes)
        if os.path.lexists(out):
            raise FileExistsError(f"refusing to overwrite late-created training output: {out}")
        _rename_directory_noreplace(staging, out)
    except BaseException:
        if staging.exists():
            shutil.rmtree(staging)
        raise
    return TrainingResult(
        out=out,
        result_path=out / "training-result.json",
        result_sha256=hashlib.sha256(result_bytes).hexdigest(),
        log=out / "training.log",
        best_checkpoint=out / "runs" / "train" / "weights" / "best.pt",
        best_checkpoint_sha256=best_checkpoint_sha256,
        last_checkpoint=out / "runs" / "train" / "weights" / "last.pt",
        last_checkpoint_sha256=last_checkpoint_sha256,
        weights_sha256=weights_sha256,
        training_view_manifest_sha256=hashlib.sha256(view_manifest_bytes).hexdigest(),
        data_config_sha256=hashlib.sha256(data_config_bytes).hexdigest(),
        configuration=configuration,
        environment=environment,
    )
