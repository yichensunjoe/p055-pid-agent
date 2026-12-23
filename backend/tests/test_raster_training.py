from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import types
from contextlib import nullcontext
from pathlib import Path

import pytest

import agentcad.raster_training as raster_training
from agentcad.pid_detector_dataset import DetectionClass, load_detection_class_map
from agentcad.raster_training import (
    build_framework_class_mapping,
    prepare_training_view,
    train_pid_detector,
)

ROOT = Path(__file__).resolve().parents[2]
CLASS_MAP_PATH = ROOT / "backend" / "agentcad" / "data" / "symbol_detection_class_map.json"
SCRIPT_PATH = ROOT / "scripts" / "train_pid_detector.py"
EXPECTED_PERSISTENT_IDS = tuple(id_ for id_ in range(169) if id_ != 14)


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _json_bytes(payload: object) -> bytes:
    return (
        json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    ).encode("utf-8")


def _record(path: str, payload: bytes) -> dict[str, object]:
    return {"path": path, "sha256": _sha256(payload), "bytes": len(payload)}


def _missing_record(path: str) -> dict[str, object]:
    return {"path": path, "sha256": "0" * 64, "bytes": 1}


def _sample_metadata(
    *,
    group: str,
    name: str,
    class_ids: tuple[int, ...],
    source_type: str,
) -> dict[str, object]:
    class_map = load_detection_class_map(CLASS_MAP_PATH)
    by_id = {entry.class_id: entry for entry in class_map.classes}
    detections = []
    for class_id in class_ids:
        detection = {
            "class_id": class_id,
            "class_key": by_id[class_id].class_key,
            "source_label": by_id[class_id].class_key,
            "element_id": None if source_type == "digitize" else f"element-{class_id}",
            "x_center": 0.5,
            "y_center": 0.5,
            "width": 0.25,
            "height": 0.25,
        }
        if source_type == "synthetic":
            detection["exact_symbol_key"] = by_id[class_id].class_key
        detections.append(detection)
    return {
        "source_type": source_type,
        "source_id": name,
        "source_split": "train" if group == "mixed_train" else "val",
        "output_group": group,
        "output_name": name,
        "family": None if source_type == "digitize" else "simple_process",
        "variant": None if source_type == "digitize" else "clean150",
        "semantic_digest": None if source_type == "digitize" else "a" * 64,
        "source_image": _missing_record(f"unused/{name}.png"),
        "source_annotation": _missing_record(f"unused/{name}.json"),
        "detections": detections,
    }


def _make_dataset(tmp_path: Path) -> tuple[Path, bytes]:
    root = tmp_path / "source-dataset"
    root.mkdir()
    class_map_bytes = CLASS_MAP_PATH.read_bytes()
    (root / "class-map.json").write_bytes(class_map_bytes)
    class_map = load_detection_class_map(CLASS_MAP_PATH)
    samples = []
    file_records = [_record("class-map.json", class_map_bytes)]
    for group, name, class_ids, source_type in (
        ("mixed_train", "train-sample", (13, 15), "digitize"),
        ("synthetic_val", "val-sample", (149,), "synthetic"),
    ):
        image = f"image bytes: {name}".encode()
        label = "".join(
            f"{class_id} 0.50000000 0.50000000 0.25000000 0.25000000\n"
            for class_id in class_ids
        ).encode()
        image_relative = f"images/{group}/{name}.png"
        label_relative = f"labels/{group}/{name}.txt"
        image_path = root / image_relative
        label_path = root / label_relative
        image_path.parent.mkdir(parents=True, exist_ok=True)
        label_path.parent.mkdir(parents=True, exist_ok=True)
        image_path.write_bytes(image)
        label_path.write_bytes(label)
        image_record = _record(image_relative, image)
        label_record = _record(label_relative, label)
        file_records.extend((image_record, label_record))
        samples.append(
            {
                **_sample_metadata(
                    group=group,
                    name=name,
                    class_ids=class_ids,
                    source_type=source_type,
                ),
                "output_image": image_record,
                "output_label": label_record,
            }
        )
    for group in ("external_val", "synthetic_test"):
        name = f"held-out-{group}"
        image_record = _missing_record(f"images/{group}/{name}.png")
        label_record = _missing_record(f"labels/{group}/{name}.txt")
        samples.append(
            {
                **_sample_metadata(
                    group=group, name=name, class_ids=(), source_type="digitize"
                ),
                "output_image": image_record,
                "output_label": label_record,
            }
        )
        file_records.extend((image_record, label_record))
    manifest = {
        "schema": "pid-agent.detector-dataset/1",
        "usage_scope": "research_only",
        "class_map": {
            "path": "class-map.json",
            "sha256": _sha256(class_map_bytes),
            "bytes": len(class_map_bytes),
            "registry_fingerprint": class_map.registry_fingerprint,
        },
        "sources": {
            "digitize": {"data_yaml_path": "data.yaml", "data_yaml_sha256": "1" * 64},
            "synthetic": {
                "root_manifest_path": "manifest.json",
                "root_manifest_sha256": "2" * 64,
            },
        },
        "sample_count": 4,
        "detection_count": 3,
        "group_counts": {
            "mixed_train": 1,
            "synthetic_val": 1,
            "external_val": 1,
            "synthetic_test": 1,
        },
        "files": sorted(file_records, key=lambda record: record["path"]),
        "samples": samples,
    }
    manifest_bytes = _json_bytes(manifest)
    (root / "manifest.json").write_bytes(manifest_bytes)
    return root, manifest_bytes


def _make_view(tmp_path: Path) -> Path:
    dataset_root, _ = _make_dataset(tmp_path)
    report = prepare_training_view(dataset_root, tmp_path / "framework-view")
    return report.out


def _tree_bytes(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_framework_mapping_is_contiguous_and_round_trips_the_intentional_gap() -> None:
    class_map = load_detection_class_map(CLASS_MAP_PATH)
    original_payload = class_map.model_dump(mode="json", by_alias=True)

    mapping = build_framework_class_mapping(class_map)
    replay = build_framework_class_mapping(class_map)

    assert tuple(mapping.persistent_to_framework) == EXPECTED_PERSISTENT_IDS
    assert tuple(mapping.framework_to_persistent) == tuple(range(168))
    assert 14 not in mapping.persistent_to_framework
    assert mapping.to_framework(13) == 13
    assert mapping.to_framework(15) == 14
    assert mapping.to_framework(149) == 148
    assert mapping.to_framework(168) == 167
    assert mapping.to_persistent(14) == 15
    assert mapping.to_persistent(148) == 149
    assert mapping.to_persistent(167) == 168
    assert len(mapping.framework_class_keys) == 168
    assert mapping.framework_class_keys[14] == "blind_flange"
    assert mapping.framework_class_keys[148] == "axial_fan"
    assert mapping.framework_class_keys[167] == "inline_flowmeter"
    for persistent_id in EXPECTED_PERSISTENT_IDS:
        framework_id = mapping.to_framework(persistent_id)
        assert mapping.to_persistent(framework_id) == persistent_id
    assert mapping.mapping_sha256 == replay.mapping_sha256
    assert len(mapping.mapping_sha256) == 64
    assert class_map.model_dump(mode="json", by_alias=True) == original_payload


def test_framework_mapping_rejects_any_other_persistent_id_set() -> None:
    class_map = load_detection_class_map(CLASS_MAP_PATH)
    missing = class_map.model_copy(
        update={
            "classes": tuple(entry for entry in class_map.classes if entry.class_id != 13)
        }
    )
    filled_gap = class_map.model_copy(
        update={
            "classes": (
                *class_map.classes,
                DetectionClass(class_id=14, class_key="unexpected_gap_class"),
            )
        }
    )

    with pytest.raises(ValueError, match="persistent class IDs"):
        build_framework_class_mapping(missing)
    with pytest.raises(ValueError, match="persistent class IDs"):
        build_framework_class_mapping(filled_gap)


def test_training_view_copies_only_train_and_synthetic_val_and_remaps_labels(
    tmp_path: Path,
) -> None:
    dataset_root, source_manifest_bytes = _make_dataset(tmp_path)
    source_before = _tree_bytes(dataset_root)
    out = tmp_path / "framework-view"

    report = prepare_training_view(dataset_root, out)

    assert report.out == out
    assert report.source_manifest_sha256 == _sha256(source_manifest_bytes)
    assert report.group_counts == {"mixed_train": 1, "synthetic_val": 1}
    assert report.sample_count == 2
    assert report.detection_count == 3
    assert report.manifest_sha256 == _sha256((out / "training-view.json").read_bytes())
    assert (out / "images" / "mixed_train" / "train-sample.png").read_bytes() == (
        b"image bytes: train-sample"
    )
    assert (out / "labels" / "mixed_train" / "train-sample.txt").read_text() == (
        "13 0.50000000 0.50000000 0.25000000 0.25000000\n"
        "14 0.50000000 0.50000000 0.25000000 0.25000000\n"
    )
    assert (out / "labels" / "synthetic_val" / "val-sample.txt").read_text() == (
        "148 0.50000000 0.50000000 0.25000000 0.25000000\n"
    )
    assert {path.name for path in (out / "images").iterdir()} == {
        "mixed_train",
        "synthetic_val",
    }
    assert {path.name for path in (out / "labels").iterdir()} == {
        "mixed_train",
        "synthetic_val",
    }
    config = (out / "data.yaml").read_text()
    assert "train: images/mixed_train\n" in config
    assert "val: images/synthetic_val\n" in config
    assert "external_val" not in config
    assert "synthetic_test" not in config
    assert "  14: blind_flange\n" in config
    assert "  148: axial_fan\n" in config
    manifest = json.loads((out / "training-view.json").read_text())
    assert manifest["source_manifest_sha256"] == _sha256(source_manifest_bytes)
    assert manifest["mapping_sha256"] == report.mapping.mapping_sha256
    assert manifest["framework_mapping"]["persistent_to_framework"]["15"] == 14
    assert manifest["framework_mapping"]["framework_to_persistent"]["14"] == 15
    assert not (dataset_root / "images" / "external_val").exists()
    assert not (dataset_root / "labels" / "synthetic_test").exists()
    assert _tree_bytes(dataset_root) == source_before


def _install_with_late_empty_destination(monkeypatch: pytest.MonkeyPatch) -> None:
    install = getattr(raster_training, "_rename_directory_noreplace", None)

    def late_install(source, destination):
        Path(destination).mkdir()
        return install(source, destination)

    if install is None:
        install = raster_training.os.replace
        monkeypatch.setattr(raster_training.os, "replace", late_install)
    else:
        monkeypatch.setattr(
            raster_training, "_rename_directory_noreplace", late_install
        )


def test_training_view_refuses_to_clobber_and_cleans_failed_staging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dataset_root, _ = _make_dataset(tmp_path)
    source_before = _tree_bytes(dataset_root)
    existing = tmp_path / "existing-view"
    existing.mkdir()
    sentinel = existing / "sentinel.txt"
    sentinel.write_text("preserve me")

    with pytest.raises(FileExistsError):
        prepare_training_view(dataset_root, existing)
    assert sentinel.read_text() == "preserve me"

    atomic_out = tmp_path / "atomic-view"

    def fail_install(source, destination):
        raise OSError("injected install failure")

    monkeypatch.setattr(raster_training, "_rename_directory_noreplace", fail_install)
    with pytest.raises(OSError, match="injected install failure"):
        prepare_training_view(dataset_root, atomic_out)
    assert not atomic_out.exists()
    assert list(tmp_path.glob(".atomic-view.staging-*")) == []
    assert _tree_bytes(dataset_root) == source_before


def test_training_view_preserves_empty_destination_created_at_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dataset_root, _ = _make_dataset(tmp_path)
    out = tmp_path / "late-view"
    _install_with_late_empty_destination(monkeypatch)

    with pytest.raises(FileExistsError):
        prepare_training_view(dataset_root, out)

    assert out.is_dir()
    assert list(out.iterdir()) == []
    assert list(tmp_path.glob(".late-view.staging-*")) == []


def test_training_output_preserves_empty_destination_created_at_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    view = _make_view(tmp_path)
    weights = tmp_path / "initial.pt"
    weights.write_bytes(b"fake initial weights")
    out = tmp_path / "late-training-output"
    _install_fake_framework(monkeypatch)
    _install_with_late_empty_destination(monkeypatch)

    with pytest.raises(FileExistsError):
        train_pid_detector(view, weights, out)

    assert out.is_dir()
    assert list(out.iterdir()) == []
    assert list(tmp_path.glob(".late-training-output.staging-*")) == []


def test_atomic_no_replace_helper_real_host_smoke(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "payload.txt").write_text("new output")
    occupied = tmp_path / "occupied"
    occupied.mkdir()

    with pytest.raises(FileExistsError):
        raster_training._rename_directory_noreplace(source, occupied)

    assert source.joinpath("payload.txt").read_text() == "new output"
    assert list(occupied.iterdir()) == []

    destination = tmp_path / "destination"
    raster_training._rename_directory_noreplace(source, destination)
    assert destination.joinpath("payload.txt").read_text() == "new output"
    assert not source.exists()


class _FakeTensor:
    def __init__(self, values, device: str = "mps:0") -> None:
        self.values = list(values)
        self.device = device

    def __mul__(self, other):
        if isinstance(other, _FakeTensor):
            return _FakeTensor(
                [left * right for left, right in zip(self.values, other.values, strict=True)],
                self.device,
            )
        return _FakeTensor([value * other for value in self.values], self.device)

    def sum(self):
        return _FakeTensor([sum(self.values)], self.device)

    def item(self):
        return self.values[0]


class _FakeNetwork:
    def __init__(self) -> None:
        self.parameter = _FakeTensor([1.0], "cpu")

    def to(self, device: str):
        self.parameter.device = "mps:0" if device == "mps" else device
        return self

    def eval(self):
        return self

    def parameters(self):
        return (self.parameter,)

    def __call__(self, tensor):
        return {"output": tensor}


class _FakeYOLO:
    train_calls = []
    log_stream = None

    def __init__(self, checkpoint: str) -> None:
        self.checkpoint = checkpoint
        self.model = _FakeNetwork()

    def train(self, **kwargs):
        type(self).train_calls.append(kwargs)
        view = Path(kwargs["data"]).parent
        (view / "labels" / "mixed_train.cache").write_bytes(b"fake train cache")
        (view / "labels" / "synthetic_val.cache").write_bytes(b"fake val cache")
        weights = Path(kwargs["project"]) / kwargs["name"] / "weights"
        weights.mkdir(parents=True)
        (weights / "best.pt").write_bytes(b"fake best checkpoint")
        (weights / "last.pt").write_bytes(b"fake last checkpoint")
        print("fake framework completed one-batch training", file=type(self).log_stream)


def _install_fake_framework(monkeypatch: pytest.MonkeyPatch, *, mps_available: bool = True):
    torch = types.SimpleNamespace(
        __version__="2.12.1",
        backends=types.SimpleNamespace(
            mps=types.SimpleNamespace(
                is_available=lambda: mps_available,
                is_built=lambda: True,
            )
        ),
        tensor=lambda values, device: _FakeTensor(values, "mps:0"),
        zeros=lambda shape, device: _FakeTensor([0.0], "mps:0"),
        no_grad=nullcontext,
    )
    torchvision = types.SimpleNamespace(__version__="0.27.1")
    ultralytics = types.SimpleNamespace(__version__="8.4.234", YOLO=_FakeYOLO)
    modules = {"torch": torch, "torchvision": torchvision, "ultralytics": ultralytics}

    def fake_import(name: str):
        if name == "ultralytics":
            _FakeYOLO.log_stream = sys.stderr
        return modules[name]

    monkeypatch.setattr(raster_training, "import_module", fake_import)
    _FakeYOLO.train_calls = []
    _FakeYOLO.log_stream = None
    return torch, ultralytics


def test_runner_uses_exact_configuration_and_records_checkpoint_and_mps_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    view = _make_view(tmp_path)
    weights = tmp_path / "initial.pt"
    weights.write_bytes(b"fake initial weights")
    out = tmp_path / "training-output"
    view_manifest_sha256 = _sha256((view / "training-view.json").read_bytes())
    _install_fake_framework(monkeypatch)

    result = train_pid_detector(view, weights, out)

    assert result.configuration == {
        "data": "data.yaml",
        "epochs": 12,
        "imgsz": 960,
        "batch": 4,
        "device": "mps",
        "seed": 20261211,
        "deterministic": True,
        "workers": 0,
        "project": "runs",
        "name": "train",
        "exist_ok": False,
        "val": True,
        "save": True,
        "verbose": True,
    }
    assert len(_FakeYOLO.train_calls) == 1
    actual_kwargs = _FakeYOLO.train_calls[0]
    assert actual_kwargs["data"] == str(view / "data.yaml")
    assert actual_kwargs["epochs"] == 12
    assert actual_kwargs["imgsz"] == 960
    assert actual_kwargs["batch"] == 4
    assert actual_kwargs["device"] == "mps"
    assert actual_kwargs["seed"] == 20261211
    assert actual_kwargs["project"] != str(out / "runs")
    assert result.best_checkpoint == out / "runs" / "train" / "weights" / "best.pt"
    assert result.best_checkpoint_sha256 == _sha256(b"fake best checkpoint")
    assert result.last_checkpoint_sha256 == _sha256(b"fake last checkpoint")
    assert result.weights_sha256 == _sha256(b"fake initial weights")
    assert weights.read_bytes() == b"fake initial weights"
    assert result.environment["mps_available"] is True
    assert result.environment["mps_built"] is True
    assert result.environment["mps_tensor_operation"] == {
        "expression": "sum([1, 2] * [1, 2])",
        "result": 5.0,
        "device": "mps:0",
    }
    assert result.environment["inference_devices"] == {
        "parameters": ["mps:0"],
        "input": "mps:0",
        "outputs": ["mps:0"],
    }
    assert not (view / "labels" / "mixed_train.cache").exists()
    assert not (view / "labels" / "synthetic_val.cache").exists()
    assert "fake framework completed one-batch training" in result.log.read_text()
    result_payload = json.loads(result.result_path.read_text())
    assert result_payload["best_checkpoint_sha256"] == result.best_checkpoint_sha256
    assert result_payload["training_view_manifest_sha256"] == view_manifest_sha256
    assert result.result_sha256 == _sha256(result.result_path.read_bytes())


def test_runner_rejects_data_config_missing_from_manifest_file_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    view = _make_view(tmp_path)
    config_path = view / "data.yaml"
    config_path.write_text(
        config_path.read_text().replace("val: images/synthetic_val", "val: images/synthetic_test")
    )
    manifest_path = view / "training-view.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["files"] = [
        record for record in manifest["files"] if record["path"] != "data.yaml"
    ]
    manifest_path.write_bytes(_json_bytes(manifest))
    weights = tmp_path / "initial.pt"
    weights.write_bytes(b"fake initial weights")
    out = tmp_path / "training-output"
    _install_fake_framework(monkeypatch)

    with pytest.raises(ValueError, match="training view file set"):
        train_pid_detector(view, weights, out)
    assert not out.exists()
    assert _FakeYOLO.train_calls == []


def test_runner_rejects_unlisted_image_in_training_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    view = _make_view(tmp_path)
    (view / "images" / "mixed_train" / "held-out.png").write_bytes(b"held-out image")
    weights = tmp_path / "initial.pt"
    weights.write_bytes(b"fake initial weights")
    out = tmp_path / "training-output"
    _install_fake_framework(monkeypatch)

    with pytest.raises(ValueError, match="training view file set"):
        train_pid_detector(view, weights, out)
    assert not out.exists()
    assert _FakeYOLO.train_calls == []


def test_runner_rejects_unavailable_mps_without_creating_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    view = _make_view(tmp_path)
    weights = tmp_path / "initial.pt"
    weights.write_bytes(b"fake initial weights")
    out = tmp_path / "training-output"
    _install_fake_framework(monkeypatch, mps_available=False)

    with pytest.raises(RuntimeError, match="MPS is unavailable"):
        train_pid_detector(view, weights, out, epochs=1, imgsz=64, batch=1)
    assert not out.exists()
    assert _FakeYOLO.train_calls == []


def test_runner_rejects_cpu_and_existing_output_before_framework_loading(
    tmp_path: Path,
) -> None:
    view = _make_view(tmp_path)
    weights = tmp_path / "initial.pt"
    weights.write_bytes(b"fake initial weights")
    with pytest.raises(ValueError, match="device must be 'mps'"):
        train_pid_detector(view, weights, tmp_path / "cpu-output", device="cpu")

    out = tmp_path / "existing-output"
    out.mkdir()
    sentinel = out / "sentinel.txt"
    sentinel.write_text("preserve me")
    with pytest.raises(FileExistsError):
        train_pid_detector(view, weights, out)
    assert sentinel.read_text() == "preserve me"


def test_script_help_and_core_import_do_not_load_ml_frameworks() -> None:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "backend")
    help_result = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--help"],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert help_result.returncode == 0, help_result.stdout + help_result.stderr
    assert "prepare" in help_result.stdout and "train" in help_result.stdout

    import_result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; import agentcad.raster_training; "
                "assert not {'torch', 'torchvision', 'ultralytics'} & set(sys.modules)"
            ),
        ],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert import_result.returncode == 0, import_result.stdout + import_result.stderr
