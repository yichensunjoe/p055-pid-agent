from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import types
from contextlib import nullcontext
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from agentcad.pid_detector_dataset import load_detection_class_map
from agentcad.raster_models import (
    RASTER_PROCEDURE_VERSION,
    PixelBox,
    RasterDetection,
    RasterTextObservation,
)
from agentcad.raster_plugins import RASTER_EXTRACTOR_VERSION
from agentcad.raster_predictions import (
    PREDICTION_BUNDLE_SCHEMA,
    PREDICTION_SOURCE_INDEX_SCHEMA,
    MpsUltralyticsRasterDetector,
    PredictionTesseractRasterOcr,
    RasterDeviceEvidence,
    RasterInferenceThresholds,
    RasterPredictionBundle,
    RasterPredictionSourceIndex,
    build_prediction_bundle,
    build_prediction_source_index,
    summarize_prediction_bundle,
    verify_prediction_bundle,
)

ROOT = Path(__file__).resolve().parents[2]
CLASS_MAP_PATH = ROOT / "backend" / "agentcad" / "data" / "symbol_detection_class_map.json"
SCRIPT_PATH = ROOT / "scripts" / "build_raster_prediction_bundle.py"
VARIANTS = (
    "clean150",
    "clean200",
    "gaussian",
    "jpeg",
    "linewidth_paper",
    "monochrome",
    "rotate",
    "salt_pepper",
)


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _json_bytes(payload: object) -> bytes:
    return (
        json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    ).encode("utf-8")


def _png(gray: int = 255) -> bytes:
    with BytesIO() as output:
        Image.new("L", (16, 16), gray).save(output, format="PNG")
        return output.getvalue()


def _record(path: str, payload: bytes) -> dict[str, object]:
    return {"path": path, "sha256": _sha256(payload), "bytes": len(payload)}


def _sample_declarations(image_root: Path) -> list[dict[str, object]]:
    declarations: list[dict[str, object]] = []
    external_image = _png(255)
    synthetic_image = _png(254)
    for index in range(100):
        name = f"digitize-val-{index:06d}"
        relative = f"images/external_val/{name}.png"
        path = image_root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(external_image)
        declarations.append(
            {
                "source_split": "val",
                "output_group": "external_val",
                "output_name": name,
                "family": None,
                "variant": None,
                "source_image": _record(f"original/{name}.png", external_image),
                "output_image": _record(relative, external_image),
            }
        )
    for family, first in (("coverage_test", 0), ("multi_sheet_opc", 50)):
        for offset in range(50):
            base = first + offset
            for variant in VARIANTS:
                name = f"mm_{base:04d}-{variant}"
                relative = f"images/synthetic_test/{name}.png"
                path = image_root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(synthetic_image)
                declarations.append(
                    {
                        "source_split": "test",
                        "output_group": "synthetic_test",
                        "output_name": name,
                        "family": family,
                        "variant": variant,
                        "source_image": _record(f"original/{name}.png", synthetic_image),
                        "output_image": _record(relative, synthetic_image),
                    }
                )
    return declarations


def _make_source_tree(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    image_root = tmp_path / "dataset"
    image_root.mkdir()
    class_map_bytes = CLASS_MAP_PATH.read_bytes()
    class_map = load_detection_class_map(CLASS_MAP_PATH)
    (image_root / "class-map.json").write_bytes(class_map_bytes)
    samples = []
    for declaration in _sample_declarations(image_root):
        name = declaration["output_name"]
        samples.append(
            {
                **declaration,
                "source_id": f"internal-source-id-{name}",
                "semantic_digest": "f" * 64,
                "source_annotation": {
                    "path": f"truth/{name}.json",
                    "sha256": "0" * 64,
                    "bytes": 999,
                },
                "output_label": {
                    "path": f"labels/{name}.txt",
                    "sha256": "1" * 64,
                    "bytes": 999,
                },
                "detections": [{"element_id": "internal-element-id", "class_id": 13}],
                "ocr_truth": [{"text": "must not reach inference"}],
                "graph_truth": {"edges": ["must-not-reach-inference"]},
                "qa": [{"answer": "must not reach inference"}],
            }
        )
    manifest = {
        "schema": "pid-agent.detector-dataset/1",
        "usage_scope": "research_only",
        "class_map": {
            "path": "class-map.json",
            "sha256": _sha256(class_map_bytes),
            "bytes": len(class_map_bytes),
            "registry_fingerprint": class_map.registry_fingerprint,
        },
        "sample_count": 900,
        "group_counts": {
            "external_val": 100,
            "mixed_train": 2400,
            "synthetic_val": 1200,
            "synthetic_test": 800,
        },
        "samples": samples,
    }
    manifest_path = image_root / "manifest.json"
    manifest_path.write_bytes(_json_bytes(manifest))
    source_index_path = tmp_path / "source-index.json"
    checkpoint_path = tmp_path / "best.pt"
    checkpoint_path.write_bytes(b"hermetic fake checkpoint")
    return image_root, manifest_path, source_index_path, checkpoint_path


class _FakeDetector:
    plugin_id = "hermetic-detector/1"
    checkpoint_model = "hermetic-yolo/1"

    def __init__(self, checkpoint_path: Path) -> None:
        self.checkpoint = checkpoint_path
        self.class_map_path = CLASS_MAP_PATH
        self.checkpoint_sha256 = _sha256(checkpoint_path.read_bytes())
        class_map = load_detection_class_map(CLASS_MAP_PATH)
        self.registry_fingerprint = class_map.registry_fingerprint
        self.class_map_sha256 = _sha256(CLASS_MAP_PATH.read_bytes())
        self.thresholds = RasterInferenceThresholds(
            detector_confidence=0.25,
            detector_iou=0.7,
            low_confidence=0.5,
        )
        self.device_evidence = RasterDeviceEvidence(
            parameter_devices=("mps:0",),
            input_device="mps:0",
            output_devices=("mps:0",),
            torch_version="fake-torch",
            ultralytics_version="fake-ultralytics",
        )
        self.calls: list[bytes] = []

    def detect(self, image_bytes: bytes) -> list[RasterDetection]:
        self.calls.append(image_bytes)
        return [
            RasterDetection(
                box=PixelBox(x=1.0, y=1.0, width=4.0, height=4.0),
                class_key="gate_valve",
                score=0.25 if _sha256(image_bytes) == _sha256(_png(255)) else 0.75,
            )
        ]


class _FakeOcr:
    plugin_id = "hermetic-ocr/1"
    ocr_engine = "tesseract"
    ocr_version = "fake-tesseract-5.5.2"

    def __init__(self) -> None:
        self.calls: list[bytes] = []

    def extract(self, image_bytes: bytes) -> list[RasterTextObservation]:
        self.calls.append(image_bytes)
        if _sha256(image_bytes) != _sha256(_png(255)):
            return []
        return [
            RasterTextObservation(
                box=PixelBox(x=10.0, y=10.0, width=4.0, height=4.0),
                text="P-101",
                score=0.8,
            )
        ]


@pytest.fixture(scope="module")
def qualified_bundle(tmp_path_factory: pytest.TempPathFactory) -> dict[str, object]:
    tmp_path = tmp_path_factory.mktemp("qualified-predictions")
    image_root, manifest_path, source_index_path, checkpoint_path = _make_source_tree(
        tmp_path
    )
    build_prediction_source_index(manifest_path, source_index_path)
    detector = _FakeDetector(checkpoint_path)
    ocr = _FakeOcr()
    output_path = tmp_path / "predictions.json"
    report = build_prediction_bundle(
        source_index_path=source_index_path,
        image_root=image_root,
        detector=detector,
        ocr=ocr,
        out=output_path,
    )
    return {
        "root": tmp_path,
        "image_root": image_root,
        "manifest_path": manifest_path,
        "source_index_path": source_index_path,
        "checkpoint_path": checkpoint_path,
        "class_map_path": image_root / "class-map.json",
        "output_path": output_path,
        "report": report,
        "detector": detector,
        "ocr": ocr,
    }


def _verify(context: dict[str, object]):
    return verify_prediction_bundle(
        bundle_path=context["output_path"],
        source_index_path=context["source_index_path"],
        image_root=context["image_root"],
        checkpoint_path=context["checkpoint_path"],
        class_map_path=context["class_map_path"],
        expected_identity=context["report"].identity,
    )


def _mutated_bundle(context: dict[str, object], mutate, name: str) -> None:
    payload = json.loads(Path(context["output_path"]).read_text())
    mutate(payload)
    Path(context["output_path"]).write_bytes(_json_bytes(payload))


def test_source_index_contains_only_sanitized_inference_metadata(
    qualified_bundle: dict[str, object],
) -> None:
    source_index_path = Path(qualified_bundle["source_index_path"])
    raw = source_index_path.read_bytes()
    index = RasterPredictionSourceIndex.model_validate_json(raw)
    payload = json.loads(raw)

    assert index.schema_ == PREDICTION_SOURCE_INDEX_SCHEMA
    assert index.dataset_manifest_sha256 == _sha256(
        Path(qualified_bundle["manifest_path"]).read_bytes()
    )
    assert len(index.samples) == 900
    assert set(payload) == {
        "schema",
        "usage_scope",
        "dataset_manifest_sha256",
        "class_map_sha256",
        "registry_fingerprint",
        "group_counts",
        "samples",
    }
    assert set(payload["samples"][0]) == {
        "output_name",
        "source_split",
        "source_group",
        "family",
        "variant",
        "source_sha256",
        "image_sha256",
        "image_path",
    }
    forbidden = (
        b"source_annotation",
        b"output_label",
        b"detections",
        b"ocr_truth",
        b"graph_truth",
        b"semantic_digest",
        b"internal-element-id",
        b"internal-source-id",
        b"must not reach inference",
    )
    assert all(token not in raw for token in forbidden)
    assert not (Path(qualified_bundle["image_root"]) / "truth").exists()
    assert not (Path(qualified_bundle["image_root"]) / "labels").exists()


def test_builder_covers_exact_outputs_and_binds_images_plugins_and_thresholds(
    qualified_bundle: dict[str, object],
) -> None:
    report = qualified_bundle["report"]
    output_path = Path(qualified_bundle["output_path"])
    detector = qualified_bundle["detector"]
    ocr = qualified_bundle["ocr"]
    bundle = RasterPredictionBundle.model_validate_json(output_path.read_bytes())

    assert bundle.schema_ == PREDICTION_BUNDLE_SCHEMA
    assert bundle.prediction_count == 900
    assert bundle.group_counts == {"external_val": 100, "synthetic_test": 800}
    assert report.bundle_sha256 == _sha256(output_path.read_bytes())
    assert len(detector.calls) == len(ocr.calls) == 900
    assert len({entry.output_name for entry in bundle.predictions}) == 900
    assert {entry.variant for entry in bundle.predictions if entry.source_group == "synthetic_test"} == set(VARIANTS)
    assert {entry.family for entry in bundle.predictions if entry.source_group == "synthetic_test"} == {
        "coverage_test",
        "multi_sheet_opc",
    }
    for entry in bundle.predictions:
        packet = entry.packet
        assert packet.source_sha256 == entry.source_sha256 == entry.image_sha256
        assert packet.image_sha256 == entry.image_sha256
        assert packet.checkpoint_sha256 == bundle.identity.checkpoint_sha256
        assert packet.checkpoint_model == bundle.identity.checkpoint_model
        assert packet.ocr_engine == bundle.identity.ocr_engine
        assert packet.ocr_version == bundle.identity.ocr_version
        assert packet.extractor_version == RASTER_EXTRACTOR_VERSION
        assert packet.procedure_version == RASTER_PROCEDURE_VERSION
        assert entry.thresholds == bundle.identity.thresholds
    assert bundle.identity.device_evidence.parameter_devices == ("mps:0",)
    assert bundle.identity.device_evidence.input_device == "mps:0"
    assert bundle.identity.device_evidence.output_devices == ("mps:0",)
    assert bundle.identity.thresholds == RasterInferenceThresholds(
        detector_confidence=0.25,
        detector_iou=0.7,
        low_confidence=0.5,
    )

    reloaded = _verify(qualified_bundle)
    assert reloaded.model_dump(mode="json", by_alias=True) == bundle.model_dump(
        mode="json", by_alias=True
    )


def test_builder_failure_preserves_existing_output_and_leaves_no_staging(
    tmp_path: Path,
) -> None:
    image_root, manifest_path, source_index_path, checkpoint_path = _make_source_tree(
        tmp_path
    )
    build_prediction_source_index(manifest_path, source_index_path)
    output_path = tmp_path / "predictions.json"
    output_path.write_bytes(b"existing frozen bundle")

    class FailAtLastDetector(_FakeDetector):
        def detect(self, image_bytes: bytes) -> list[RasterDetection]:
            if len(self.calls) == 899:
                raise RuntimeError("injected final inference failure")
            return super().detect(image_bytes)

    with pytest.raises(RuntimeError, match="injected final inference failure"):
        build_prediction_bundle(
            source_index_path=source_index_path,
            image_root=image_root,
            detector=FailAtLastDetector(checkpoint_path),
            ocr=_FakeOcr(),
            out=output_path,
        )

    assert output_path.read_bytes() == b"existing frozen bundle"
    assert list(tmp_path.glob(".predictions.json.staging-*")) == []


def test_source_index_rejects_truth_or_internal_id_fields(
    qualified_bundle: dict[str, object],
) -> None:
    path = Path(qualified_bundle["source_index_path"])
    original = path.read_bytes()
    payload = json.loads(original)
    payload["samples"][0]["ocr_truth_path"] = "truth/ocr.json"
    try:
        path.write_bytes(_json_bytes(payload))
        with pytest.raises(ValueError, match="extra_forbidden"):
            _verify(qualified_bundle)
    finally:
        path.write_bytes(original)


@pytest.mark.parametrize(
    ("case", "error"),
    [
        ("missing", "prediction_count|coverage|too_short"),
        ("duplicate", "prediction_count|duplicate"),
        ("extra", "prediction_count|coverage|unexpected|too_long"),
        ("cross_split", "source_split|source_group|cross|test split"),
        ("wrong_output_name", "output_name|string_pattern"),
        ("missing_variant", "prediction_count|coverage|variant|too_short"),
        ("stale_packet", "extractor_version|identity"),
        ("source_hash", "source_sha256"),
        ("image_hash", "image_sha256"),
        ("checkpoint", "checkpoint_sha256|identity"),
        ("plugin", "checkpoint_model|identity"),
        ("thresholds", "thresholds|detector_confidence"),
        ("schema", "schema|literal_error"),
    ],
)
def test_verifier_rejects_missing_stale_duplicate_extra_and_identity_drift(
    qualified_bundle: dict[str, object], case: str, error: str
) -> None:
    output_path = Path(qualified_bundle["output_path"])
    original = output_path.read_bytes()

    def mutate(payload: dict[str, object]) -> None:
        predictions = payload["predictions"]
        if case == "missing":
            predictions.pop()
        elif case == "duplicate":
            predictions[1] = predictions[0]
        elif case == "extra":
            extra = json.loads(json.dumps(predictions[0]))
            extra["output_name"] = "digitize-val-999999"
            predictions.append(extra)
        elif case == "cross_split":
            predictions[0]["source_group"] = "synthetic_test"
            predictions[0]["source_split"] = "test"
        elif case == "wrong_output_name":
            predictions[0]["output_name"] = "train-substitute"
        elif case == "missing_variant":
            index = next(
                i
                for i, entry in enumerate(predictions)
                if entry["variant"] == "gaussian"
            )
            predictions.pop(index)
        elif case == "stale_packet":
            predictions[0]["packet"]["extractor_version"] = "stale-extractor/0"
        elif case == "source_hash":
            predictions[0]["source_sha256"] = "0" * 64
        elif case == "image_hash":
            predictions[0]["image_sha256"] = "0" * 64
            predictions[0]["packet"]["image_sha256"] = "0" * 64
        elif case == "checkpoint":
            payload["identity"]["checkpoint_sha256"] = "0" * 64
        elif case == "plugin":
            predictions[0]["packet"]["checkpoint_model"] = "stale-plugin/0"
        elif case == "thresholds":
            predictions[0]["thresholds"]["detector_confidence"] = 0.99
        elif case == "schema":
            payload["schema"] = "pid-agent.raster-prediction-bundle/0"

    try:
        _mutated_bundle(qualified_bundle, mutate, case)
        with pytest.raises((ValueError, TypeError), match=error):
            _verify(qualified_bundle)
    finally:
        output_path.write_bytes(original)


def test_verifier_rejects_checkpoint_and_class_map_drift(
    qualified_bundle: dict[str, object],
) -> None:
    checkpoint_path = Path(qualified_bundle["checkpoint_path"])
    original_checkpoint = checkpoint_path.read_bytes()
    try:
        checkpoint_path.write_bytes(b"changed checkpoint")
        with pytest.raises(ValueError, match="checkpoint_sha256"):
            _verify(qualified_bundle)
    finally:
        checkpoint_path.write_bytes(original_checkpoint)

    class_map_path = Path(qualified_bundle["class_map_path"])
    original_class_map = class_map_path.read_bytes()
    try:
        class_map_path.write_bytes(b"{}")
        with pytest.raises(ValueError):
            _verify(qualified_bundle)
    finally:
        class_map_path.write_bytes(original_class_map)


def test_verifier_rejects_source_index_byte_drift(
    qualified_bundle: dict[str, object],
) -> None:
    path = Path(qualified_bundle["source_index_path"])
    original = path.read_bytes()
    try:
        path.write_bytes(original + b"\n")
        with pytest.raises(ValueError, match="source_index_sha256"):
            _verify(qualified_bundle)
    finally:
        path.write_bytes(original)


def test_verifier_rejects_missing_and_extra_image_bytes(
    qualified_bundle: dict[str, object],
) -> None:
    index = RasterPredictionSourceIndex.model_validate_json(
        Path(qualified_bundle["source_index_path"]).read_bytes()
    )
    image_path = Path(qualified_bundle["image_root"]) / index.samples[0].image_path
    original = image_path.read_bytes()
    try:
        image_path.unlink()
        with pytest.raises(ValueError, match="image.*missing|missing.*image"):
            _verify(qualified_bundle)
    finally:
        image_path.write_bytes(original)

    extra = Path(qualified_bundle["image_root"]) / "images/external_val/extra.png"
    extra.write_bytes(_png())
    try:
        with pytest.raises(ValueError, match="image file set|extra image"):
            _verify(qualified_bundle)
    finally:
        extra.unlink()


def test_prediction_module_and_script_help_do_not_import_optional_ml() -> None:
    program = """
import builtins
import sys
blocked = {'torch', 'torchvision', 'ultralytics', 'cv2', 'numpy', 'pytesseract', 'easyocr', 'paddleocr'}
original_import = builtins.__import__
def guarded_import(name, *args, **kwargs):
    if name.split('.')[0] in blocked:
        raise AssertionError(f'optional ML import attempted: {name}')
    return original_import(name, *args, **kwargs)
builtins.__import__ = guarded_import
import agentcad.raster_predictions
assert not blocked.intersection(sys.modules)
"""
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "backend")
    for arguments in (
        [sys.executable, "-c", program],
        [sys.executable, str(SCRIPT_PATH), "--help"],
    ):
        result = subprocess.run(
            arguments,
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr


def test_summary_reports_packet_only_low_confidence_and_unresolved_distributions(
    qualified_bundle: dict[str, object],
) -> None:
    bundle = RasterPredictionBundle.model_validate_json(
        Path(qualified_bundle["output_path"]).read_bytes()
    )

    summary = summarize_prediction_bundle(bundle)

    assert summary["prediction_count"] == 900
    assert summary["group_counts"] == {"external_val": 100, "synthetic_test": 800}
    assert summary["family_counts"] == {"coverage_test": 400, "multi_sheet_opc": 400}
    assert summary["variant_counts"] == {variant: 100 for variant in VARIANTS}
    assert summary["observation_counts"]["detections"] == 900
    assert summary["observation_counts"]["texts"] == 100
    assert summary["low_confidence"]["detections"]["total"] == 100
    assert summary["low_confidence"]["detections"]["by_group"] == {
        "external_val": 100,
        "synthetic_test": 0,
    }
    assert summary["low_confidence"]["texts"]["total"] == 0
    assert summary["unresolved"]["samples_without_detections"] == 0
    assert summary["unresolved"]["samples_without_text"] == 800
    assert summary["failure_examples"][0]["output_name"] == "digitize-val-000000"
    assert summary["failure_examples"][0]["reasons"] == ["low_confidence_detection"]
    assert {example["source_group"] for example in summary["failure_examples"]} == {
        "external_val",
        "synthetic_test",
    }
    assert {example["family"] for example in summary["failure_examples"] if example["family"]} == {
        "coverage_test",
        "multi_sheet_opc",
    }
    assert {example["variant"] for example in summary["failure_examples"] if example["variant"]} == set(VARIANTS)
    assert "mAP" not in json.dumps(summary)
    assert "ground_truth" not in json.dumps(summary)


class _FakeTensor:
    def __init__(self, values: list, device: str = "mps:0") -> None:
        self.values = values
        self.device = device

    def detach(self):
        return self

    def cpu(self):
        return _FakeTensor(self.values, "cpu")

    def tolist(self):
        return self.values


class _FakeNetwork:
    def __init__(self, *, output_device: str = "mps:0") -> None:
        self.parameter = _FakeTensor([1.0])
        self.output_device = output_device
        self.calls: list[object] = []

    def to(self, device: str):
        assert device == "mps"
        self.parameter.device = "mps:0"
        return self

    def eval(self):
        return self

    def parameters(self):
        return (self.parameter,)

    def __call__(self, tensor):
        self.calls.append(tensor)
        return {"output": _FakeTensor([0.0], self.output_device)}


class _FakeBoxes:
    xyxy = _FakeTensor([[1.0, 2.0, 11.0, 22.0]])
    cls = _FakeTensor([14.0])
    conf = _FakeTensor([0.875])


def _install_fake_mps_framework(
    monkeypatch: pytest.MonkeyPatch,
    *,
    output_device: str = "mps:0",
    class_names: object | None = None,
) -> tuple[types.SimpleNamespace, types.SimpleNamespace, list[dict], _FakeNetwork]:
    import agentcad.raster_plugins as raster_plugins
    import agentcad.raster_predictions as raster_predictions

    network = _FakeNetwork(output_device=output_device)
    predict_calls: list[dict] = []
    result = types.SimpleNamespace(boxes=_FakeBoxes())
    ultralytics = types.SimpleNamespace(__version__="8.4.234")

    class YOLO:
        def __init__(self, checkpoint: str) -> None:
            assert Path(checkpoint).read_bytes() == b"mps checkpoint"
            self.model = network
            if class_names is None:
                class_map = load_detection_class_map(CLASS_MAP_PATH)
                self.names = {
                    framework_id: entry.class_key
                    for framework_id, entry in enumerate(
                        sorted(class_map.classes, key=lambda entry: entry.class_id)
                    )
                }
            else:
                self.names = class_names

        def predict(self, **kwargs):
            predict_calls.append(kwargs)
            return [result]

    ultralytics.YOLO = YOLO
    torch = types.SimpleNamespace(
        __version__="2.12.1",
        backends=types.SimpleNamespace(
            mps=types.SimpleNamespace(
                is_available=lambda: True,
                is_built=lambda: True,
            )
        ),
        zeros=lambda shape, device: _FakeTensor([0.0], "mps:0"),
        no_grad=nullcontext,
    )
    monkeypatch.setattr(
        raster_predictions,
        "_load_ml_frameworks",
        lambda: (torch, ultralytics),
    )
    monkeypatch.setattr(raster_plugins, "import_module", lambda name: ultralytics)
    return torch, ultralytics, predict_calls, network


def test_mps_detector_proves_raw_network_devices_and_passes_exact_inference_arguments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkpoint = tmp_path / "best.pt"
    checkpoint.write_bytes(b"mps checkpoint")
    _, _, predict_calls, network = _install_fake_mps_framework(monkeypatch)
    thresholds = RasterInferenceThresholds(
        detector_confidence=0.3,
        detector_iou=0.65,
        low_confidence=0.5,
    )
    detector = MpsUltralyticsRasterDetector(
        checkpoint,
        CLASS_MAP_PATH,
        thresholds=thresholds,
    )

    detector.prepare()
    detections = detector.detect(_png())

    assert detector.plugin_id == "mps-ultralytics-raster-detector/1"
    assert detector.checkpoint_model == "ultralytics-yolo/8.4.234"
    assert detector.device_evidence.parameter_devices == ("mps:0",)
    assert detector.device_evidence.input_device == "mps:0"
    assert detector.device_evidence.output_devices == ("mps:0",)
    assert detector.device_evidence.torch_version == "2.12.1"
    assert detector.device_evidence.ultralytics_version == "8.4.234"
    assert len(network.calls) == 1
    assert len(predict_calls) == 1
    assert predict_calls[0]["verbose"] is False
    assert predict_calls[0]["device"] == "mps"
    assert predict_calls[0]["imgsz"] == 960
    assert predict_calls[0]["conf"] == 0.3
    assert predict_calls[0]["iou"] == 0.65
    assert predict_calls[0]["source"].size == (16, 16)
    assert len(detections) == 1
    assert detections[0].class_key == "blind_flange"
    assert detections[0].score == 0.875
    assert detector.checkpoint_sha256 == _sha256(b"mps checkpoint")


def test_mps_detector_rejects_cpu_and_non_mps_raw_outputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkpoint = tmp_path / "best.pt"
    checkpoint.write_bytes(b"mps checkpoint")
    thresholds = RasterInferenceThresholds(
        detector_confidence=0.25,
        detector_iou=0.7,
        low_confidence=0.5,
    )
    with pytest.raises(ValueError, match="device must be 'mps'"):
        MpsUltralyticsRasterDetector(
            checkpoint,
            CLASS_MAP_PATH,
            device="cpu",
            thresholds=thresholds,
        )

    _install_fake_mps_framework(monkeypatch, output_device="cpu")
    detector = MpsUltralyticsRasterDetector(
        checkpoint,
        CLASS_MAP_PATH,
        thresholds=thresholds,
    )
    with pytest.raises(RuntimeError, match="inference output.*MPS"):
        detector.prepare()


def test_prediction_tesseract_adapter_declares_plugin_without_running_ocr() -> None:
    ocr = PredictionTesseractRasterOcr()
    assert ocr.plugin_id == "tesseract-raster-ocr/1"


@pytest.mark.parametrize("identity_input", ("checkpoint", "class_map"))
def test_builder_refuses_to_overwrite_checkpoint_or_class_map(
    tmp_path: Path, identity_input: str
) -> None:
    image_root, manifest_path, source_index_path, checkpoint_path = _make_source_tree(
        tmp_path
    )
    build_prediction_source_index(manifest_path, source_index_path)
    class_map_path = image_root / "class-map.json"
    output_path = checkpoint_path if identity_input == "checkpoint" else class_map_path
    original = output_path.read_bytes()
    detector = _FakeDetector(checkpoint_path)
    detector.class_map_path = class_map_path

    with pytest.raises(ValueError, match="output.*overwrite.*inference input"):
        build_prediction_bundle(
            source_index_path=source_index_path,
            image_root=image_root,
            detector=detector,
            ocr=_FakeOcr(),
            out=output_path,
        )

    assert output_path.read_bytes() == original


@pytest.mark.parametrize("drift_target", ("checkpoint", "class_map", "source_index"))
def test_builder_rejects_identity_inputs_that_drift_during_inference(
    tmp_path: Path, drift_target: str
) -> None:
    image_root, manifest_path, source_index_path, checkpoint_path = _make_source_tree(
        tmp_path
    )
    build_prediction_source_index(manifest_path, source_index_path)
    class_map_path = image_root / "class-map.json"
    output_path = tmp_path / "predictions.json"
    output_path.write_bytes(b"existing frozen bundle")

    class DriftingDetector(_FakeDetector):
        def detect(self, image_bytes: bytes) -> list[RasterDetection]:
            detections = super().detect(image_bytes)
            if len(self.calls) == 900:
                if drift_target == "checkpoint":
                    self.checkpoint.write_bytes(b"changed during inference")
                elif drift_target == "class_map":
                    self.class_map_path.write_bytes(b"changed during inference")
                else:
                    source_index_path.write_bytes(source_index_path.read_bytes() + b"\n")
            return detections

    detector = DriftingDetector(checkpoint_path)
    detector.class_map_path = class_map_path
    with pytest.raises(ValueError, match="drift"):
        build_prediction_bundle(
            source_index_path=source_index_path,
            image_root=image_root,
            detector=detector,
            ocr=_FakeOcr(),
            out=output_path,
        )

    assert output_path.read_bytes() == b"existing frozen bundle"
    assert list(tmp_path.glob(".predictions.json.staging-*")) == []


@pytest.mark.parametrize("alias", ("manifest", "class_map", "held_out_image", "nested"))
def test_source_index_output_cannot_be_inside_dataset_root(
    tmp_path: Path, alias: str
) -> None:
    image_root, manifest_path, _, _ = _make_source_tree(tmp_path)
    targets = {
        "manifest": manifest_path,
        "class_map": image_root / "class-map.json",
        "held_out_image": image_root
        / "images/external_val/digitize-val-000000.png",
        "nested": image_root / "nested/new-source-index.json",
    }
    destination = targets[alias]
    original = destination.read_bytes() if destination.exists() else None

    with pytest.raises(ValueError, match="dataset root|overwrite"):
        build_prediction_source_index(manifest_path, destination)

    if original is None:
        assert not destination.exists()
    else:
        assert destination.read_bytes() == original


@pytest.mark.parametrize("alias", ("manifest", "held_out_image", "nested"))
def test_bundle_output_cannot_be_inside_dataset_root(
    tmp_path: Path, alias: str
) -> None:
    image_root, manifest_path, source_index_path, checkpoint_path = _make_source_tree(
        tmp_path
    )
    build_prediction_source_index(manifest_path, source_index_path)
    targets = {
        "manifest": manifest_path,
        "held_out_image": image_root
        / "images/external_val/digitize-val-000000.png",
        "nested": image_root / "nested/new-predictions.json",
    }
    destination = targets[alias]
    original = destination.read_bytes() if destination.exists() else None
    detector = _FakeDetector(checkpoint_path)

    with pytest.raises(ValueError, match="dataset root"):
        build_prediction_bundle(
            source_index_path=source_index_path,
            image_root=image_root,
            detector=detector,
            ocr=_FakeOcr(),
            out=destination,
        )

    assert detector.calls == []
    if original is None:
        assert not destination.exists()
    else:
        assert destination.read_bytes() == original


@pytest.mark.parametrize("builder", ("source_index", "bundle"))
def test_prediction_outputs_reject_symlink_destinations_before_work(
    tmp_path: Path, builder: str
) -> None:
    image_root, manifest_path, source_index_path, checkpoint_path = _make_source_tree(
        tmp_path
    )
    build_prediction_source_index(manifest_path, source_index_path)
    protected = tmp_path / "protected.json"
    protected.write_bytes(b"preserve target bytes")
    destination = tmp_path / "output.json"
    destination.symlink_to(protected)
    detector = _FakeDetector(checkpoint_path)

    with pytest.raises(ValueError, match="destination.*symlink|symlink.*destination"):
        if builder == "source_index":
            build_prediction_source_index(manifest_path, destination)
        else:
            build_prediction_bundle(
                source_index_path=source_index_path,
                image_root=image_root,
                detector=detector,
                ocr=_FakeOcr(),
                out=destination,
            )

    assert protected.read_bytes() == b"preserve target bytes"
    assert destination.is_symlink()
    assert detector.calls == []


def test_bundle_output_rejects_non_regular_destination_before_prediction(
    tmp_path: Path,
) -> None:
    image_root, manifest_path, source_index_path, checkpoint_path = _make_source_tree(
        tmp_path
    )
    build_prediction_source_index(manifest_path, source_index_path)
    destination = tmp_path / "destination-directory"
    destination.mkdir()
    detector = _FakeDetector(checkpoint_path)

    with pytest.raises(ValueError, match="destination.*regular"):
        build_prediction_bundle(
            source_index_path=source_index_path,
            image_root=image_root,
            detector=detector,
            ocr=_FakeOcr(),
            out=destination,
        )

    assert destination.is_dir()
    assert list(destination.iterdir()) == []
    assert detector.calls == []


def _invalid_mps_class_names(case: str) -> dict[int, str]:
    class_map = load_detection_class_map(CLASS_MAP_PATH)
    names = {
        framework_id: entry.class_key
        for framework_id, entry in enumerate(
            sorted(class_map.classes, key=lambda entry: entry.class_id)
        )
    }
    if case == "wrong_count":
        names.pop(148)
    elif case == "wrong_order":
        names[13], names[14] = names[14], names[13]
    elif case == "wrong_name":
        names[14] = "not_blind_flange"
    else:
        raise AssertionError(case)
    return names


@pytest.mark.parametrize("case", ("wrong_count", "wrong_order", "wrong_name"))
def test_mps_detector_rejects_incompatible_checkpoint_classes_before_network_or_prediction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    checkpoint = tmp_path / "best.pt"
    checkpoint.write_bytes(b"mps checkpoint")
    _, _, predict_calls, network = _install_fake_mps_framework(
        monkeypatch,
        class_names=_invalid_mps_class_names(case),
    )
    detector = MpsUltralyticsRasterDetector(
        checkpoint,
        CLASS_MAP_PATH,
        thresholds=RasterInferenceThresholds(
            detector_confidence=0.25,
            detector_iou=0.7,
            low_confidence=0.5,
        ),
    )

    with pytest.raises(ValueError, match="checkpoint class names"):
        detector.prepare()

    assert network.calls == []
    assert predict_calls == []
    assert detector.checkpoint_sha256 == _sha256(b"mps checkpoint")
    assert detector.class_map_sha256 == _sha256(CLASS_MAP_PATH.read_bytes())
