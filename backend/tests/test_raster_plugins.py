from __future__ import annotations

import hashlib
import importlib.util
import os
import subprocess
import sys
import tomllib
import types
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from agentcad.pid_detector_dataset import load_detection_class_map
from agentcad.raster_models import (
    RASTER_PROCEDURE_VERSION,
    PixelBox,
    RasterDetection,
    RasterExtractionPackage,
    RasterTextObservation,
    validate_raster_packet,
)
from agentcad.raster_plugins import (
    TesseractRasterOcr,
    UltralyticsRasterDetector,
    extract_raster_packet,
)

ROOT = Path(__file__).resolve().parents[2]
CLASS_MAP_PATH = ROOT / "backend" / "agentcad" / "data" / "symbol_detection_class_map.json"
SCRIPT_PATH = ROOT / "scripts" / "raster_pid_extractor.py"
TSV_HEADER = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"


def _png(width: int = 72, height: int = 48, *, line: bool = False) -> bytes:
    image = Image.new("L", (width, height), 255)
    if line:
        ImageDraw.Draw(image).line((4, 40, width - 5, 40), fill=0, width=2)
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def _detection(x: float, class_key: str, score: float = 0.9) -> RasterDetection:
    return RasterDetection(
        box=PixelBox(x=x, y=3.0, width=8.0, height=8.0),
        class_key=class_key,
        score=score,
    )


def _text(value: str = "P-101") -> RasterTextObservation:
    return RasterTextObservation(
        box=PixelBox(x=48.0, y=3.0, width=16.0, height=8.0),
        text=value,
        score=0.95,
    )


class _FakeDetector:
    checkpoint_sha256 = hashlib.sha256(b"fake checkpoint").hexdigest()
    checkpoint_model = "fake-detector/1"
    registry_fingerprint = "a" * 64
    class_map_sha256 = "b" * 64

    def __init__(self, detections: list[RasterDetection]) -> None:
        self._detections = detections
        self.calls: list[bytes] = []

    def detect(self, image_bytes: bytes) -> list[RasterDetection]:
        self.calls.append(image_bytes)
        return list(self._detections)


class _FakeOcr:
    ocr_engine = "tesseract"
    ocr_version = "fake-ocr/1"

    def __init__(self, texts: list[RasterTextObservation]) -> None:
        self._texts = texts
        self.calls: list[bytes] = []

    def extract(self, image_bytes: bytes) -> list[RasterTextObservation]:
        self.calls.append(image_bytes)
        return list(self._texts)


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def test_extract_raster_packet_runs_both_paths_and_has_stable_ordering() -> None:
    image_bytes = _png(line=True)
    source_bytes = b"original PDF bytes distinct from the rendered raster"
    first = _detection(3.0, "pump", 0.91)
    second = _detection(25.0, "valve", 0.82)
    text = _text()
    forward_detector = _FakeDetector([second, first])
    forward_ocr = _FakeOcr([text])

    packet = extract_raster_packet(
        image_bytes,
        source_bytes=source_bytes,
        page=2,
        detector=forward_detector,
        ocr=forward_ocr,
    )
    replay = extract_raster_packet(
        image_bytes,
        source_bytes=source_bytes,
        page=2,
        detector=_FakeDetector([first, second]),
        ocr=_FakeOcr([text]),
    )

    validate_raster_packet(packet, image_bytes=image_bytes, source_bytes=source_bytes)
    assert packet.model_dump_json(by_alias=True) == replay.model_dump_json(by_alias=True)
    assert forward_detector.calls == forward_ocr.calls == [image_bytes]
    assert packet.page == 2
    assert packet.source_sha256 == _sha256(source_bytes)
    assert packet.image_sha256 == _sha256(image_bytes)
    assert packet.source_sha256 != packet.image_sha256
    assert packet.checkpoint_sha256 == _FakeDetector.checkpoint_sha256
    assert packet.checkpoint_model == "fake-detector/1"
    assert packet.ocr_engine == "tesseract"
    assert packet.ocr_version == "fake-ocr/1"
    assert packet.registry_fingerprint == "a" * 64
    assert packet.class_map_sha256 == "b" * 64
    assert packet.procedure_version == RASTER_PROCEDURE_VERSION
    assert list(packet.detections) == sorted((first, second), key=lambda item: item.observation_id)
    assert packet.texts == (text,)
    assert len(packet.routes) == 1
    assert packet.routes[0].points == ((4.0, 40.5), (67.0, 40.5))


def test_same_image_packet_binds_source_to_image_by_default() -> None:
    image_bytes = _png(line=True)
    packet = extract_raster_packet(
        image_bytes,
        source_bytes=None,
        page=1,
        detector=_FakeDetector([]),
        ocr=_FakeOcr([]),
    )

    validate_raster_packet(packet, image_bytes=image_bytes)
    assert packet.source_sha256 == packet.image_sha256 == _sha256(image_bytes)


def _fresh_import_environment() -> dict[str, str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "backend")
    environment["PID_AGENT_DATABASE_PATH"] = str(ROOT / "data" / "pid-agent.db")
    return environment


def test_fresh_core_imports_need_no_ml_ocr_packages_or_live_db() -> None:
    program = r"""
import builtins
import sqlite3
import sys

blocked = {
    'torch', 'torchvision', 'ultralytics', 'cv2', 'numpy',
    'pytesseract', 'easyocr', 'paddleocr', 'PIL',
}
original_import = builtins.__import__
def guarded_import(name, *args, **kwargs):
    if name.split('.')[0] in blocked:
        raise AssertionError(f'optional import attempted: {name}')
    return original_import(name, *args, **kwargs)
def forbidden_connect(*args, **kwargs):
    raise AssertionError('database connection attempted')
builtins.__import__ = guarded_import
sqlite3.connect = forbidden_connect

import agentcad.raster_models
import agentcad.raster_geometry
import agentcad.raster_plugins

assert not blocked.intersection(sys.modules)
assert 'agentcad.store' not in sys.modules
assert 'agentcad.service' not in sys.modules
"""
    result = subprocess.run(
        [sys.executable, "-c", program],
        cwd=ROOT,
        env=_fresh_import_environment(),
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == result.stderr == ""


def test_fresh_detector_construction_does_not_import_ml(tmp_path: Path) -> None:
    checkpoint = tmp_path / "checkpoint.pt"
    checkpoint.write_bytes(b"not loaded during construction")
    program = r"""
import builtins
import hashlib
import os
import sys
from pathlib import Path

blocked = {'torch', 'torchvision', 'ultralytics', 'cv2', 'numpy'}
original_import = builtins.__import__
def guarded_import(name, *args, **kwargs):
    if name.split('.')[0] in blocked:
        raise AssertionError(f'ML import attempted: {name}')
    return original_import(name, *args, **kwargs)
builtins.__import__ = guarded_import

from agentcad.raster_plugins import UltralyticsRasterDetector
checkpoint = Path(os.environ['RASTER_TEST_CHECKPOINT'])
detector = UltralyticsRasterDetector(checkpoint, Path(os.environ['RASTER_TEST_CLASS_MAP']))
assert detector.checkpoint_sha256 == hashlib.sha256(checkpoint.read_bytes()).hexdigest()
assert not blocked.intersection(sys.modules)
"""
    environment = _fresh_import_environment()
    environment["RASTER_TEST_CHECKPOINT"] = str(checkpoint)
    environment["RASTER_TEST_CLASS_MAP"] = str(CLASS_MAP_PATH)
    result = subprocess.run(
        [sys.executable, "-c", program],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == result.stderr == ""


class _FakeTensor:
    def __init__(self, values: list) -> None:
        self._values = values

    def detach(self) -> _FakeTensor:
        return self

    def cpu(self) -> _FakeTensor:
        return self

    def tolist(self) -> list:
        return self._values


def _framework_class_names(*, string_keys: bool = False) -> dict[object, str]:
    class_map = load_detection_class_map(CLASS_MAP_PATH)
    return {
        str(framework_id) if string_keys else framework_id: entry.class_key
        for framework_id, entry in enumerate(
            sorted(class_map.classes, key=lambda entry: entry.class_id)
        )
    }


def _fake_ultralytics(
    monkeypatch: pytest.MonkeyPatch,
    *,
    class_ids: list[float],
    calls: list[tuple],
    class_names: object | None = None,
) -> None:
    module = types.ModuleType("ultralytics")
    module.__version__ = "8.4.234-test"
    boxes = types.SimpleNamespace(
        xyxy=_FakeTensor([[1.0, 2.0, 11.0, 22.0]]),
        cls=_FakeTensor(class_ids),
        conf=_FakeTensor([0.875]),
    )
    result = types.SimpleNamespace(boxes=boxes)

    class YOLO:
        def __init__(self, checkpoint: str) -> None:
            calls.append(("load", Path(checkpoint).read_bytes()))
            self.names = (
                _framework_class_names(string_keys=True)
                if class_names is None
                else class_names
            )

        def predict(self, *, source, verbose: bool):
            calls.append(("predict", source.size, verbose))
            return [result]

    module.YOLO = YOLO
    monkeypatch.setitem(sys.modules, "ultralytics", module)


def test_ultralytics_adapter_lazily_loads_pinned_bytes_and_maps_framework_ids(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkpoint = tmp_path / "detector.pt"
    checkpoint.write_bytes(b"pinned checkpoint bytes")
    calls: list[tuple] = []
    _fake_ultralytics(monkeypatch, class_ids=[14.0], calls=calls)
    detector = UltralyticsRasterDetector(checkpoint, CLASS_MAP_PATH)

    assert calls == []
    detections = detector.detect(_png())

    assert calls[0] == ("load", b"pinned checkpoint bytes")
    assert calls[1] == ("predict", (72, 48), False)
    assert len(detections) == 1
    detection = detections[0]
    assert detection.class_key == "blind_flange"
    assert detection.box == PixelBox(x=1.0, y=2.0, width=10.0, height=20.0)
    assert detection.score == 0.875
    assert detector.checkpoint_sha256 == _sha256(b"pinned checkpoint bytes")
    assert detector.checkpoint_model == "ultralytics-yolo/8.4.234-test"
    assert detector.class_map_sha256 == _sha256(CLASS_MAP_PATH.read_bytes())
    assert len(detector.registry_fingerprint) == 64


def test_ultralytics_adapter_rejects_checkpoint_content_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkpoint = tmp_path / "detector.pt"
    checkpoint.write_bytes(b"original")
    detector = UltralyticsRasterDetector(checkpoint, CLASS_MAP_PATH)
    checkpoint.write_bytes(b"changed after pinning")
    calls: list[tuple] = []
    _fake_ultralytics(monkeypatch, class_ids=[0.0], calls=calls)

    with pytest.raises(ValueError, match="checkpoint content drift"):
        detector.detect(_png())
    assert calls == []


def test_ultralytics_adapter_rejects_unknown_framework_class(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkpoint = tmp_path / "detector.pt"
    checkpoint.write_bytes(b"checkpoint")
    calls: list[tuple] = []
    _fake_ultralytics(monkeypatch, class_ids=[149.0], calls=calls)
    detector = UltralyticsRasterDetector(checkpoint, CLASS_MAP_PATH)

    with pytest.raises(ValueError, match="unknown framework class ID: 149"):
        detector.detect(_png())


def _completed(args: list[str], stdout: bytes, *, returncode: int = 0, stderr: bytes = b""):
    return subprocess.CompletedProcess(args, returncode, stdout=stdout, stderr=stderr)


def _fake_tesseract_run(
    calls: list[tuple[list[str], dict]],
    *,
    tsv: str | None = None,
    timeout_on_extract: bool = False,
):
    def run(args: list[str], **kwargs):
        calls.append((args, kwargs))
        if args[1:] == ["--version"]:
            return _completed(args, b"tesseract 5.5.2\nleptonica-1.87.0\n")
        if timeout_on_extract:
            raise subprocess.TimeoutExpired(args, kwargs["timeout"])
        assert tsv is not None
        return _completed(args, tsv.encode("utf-8"))

    return run


def _extract_fake_tsv(monkeypatch: pytest.MonkeyPatch, tsv: str) -> list[RasterTextObservation]:
    calls: list[tuple[list[str], dict]] = []
    monkeypatch.setattr("agentcad.raster_plugins.shutil.which", lambda name: "/fake/tesseract")
    monkeypatch.setattr(
        "agentcad.raster_plugins.subprocess.run",
        _fake_tesseract_run(calls, tsv=tsv),
    )
    return TesseractRasterOcr().extract(_png())


def test_tesseract_adapter_uses_argument_lists_and_parses_tsv(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    image_bytes = _png()
    row = "5\t1\t1\t1\t1\t1\t10\t20\t30\t12\t96.5\tP-101\n"
    calls: list[tuple[list[str], dict]] = []
    monkeypatch.setattr("agentcad.raster_plugins.shutil.which", lambda name: "/fake/tesseract")
    monkeypatch.setattr(
        "agentcad.raster_plugins.subprocess.run",
        _fake_tesseract_run(calls, tsv=TSV_HEADER + row),
    )
    ocr = TesseractRasterOcr(language="eng", timeout_seconds=12.5)

    texts = ocr.extract(image_bytes)

    assert len(texts) == 1
    assert texts[0].text == "P-101"
    assert texts[0].box == PixelBox(x=10.0, y=20.0, width=30.0, height=12.0)
    assert texts[0].score == 0.965
    assert ocr.ocr_engine == "tesseract"
    assert ocr.ocr_version == "5.5.2"
    assert [call[0][1:] for call in calls] == [
        ["--version"],
        ["stdin", "stdout", "-l", "eng", "tsv"],
    ]
    assert calls[1][1]["input"] == image_bytes
    for _, kwargs in calls:
        assert kwargs["shell"] is False
        assert kwargs["check"] is False
        assert kwargs["capture_output"] is True
        assert kwargs["timeout"] == 12.5


def test_tesseract_adapter_preserves_leading_quote_verbatim(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = '"P-101'
    row = f"5\t1\t1\t1\t1\t1\t10\t20\t30\t12\t96.5\t{text}\n"

    observations = _extract_fake_tsv(monkeypatch, TSV_HEADER + row)

    assert [observation.text for observation in observations] == [text]


def test_tesseract_adapter_preserves_embedded_quotes_verbatim(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = '"P-""101"-A'
    row = f"5\t1\t1\t1\t1\t1\t10\t20\t30\t12\t96.5\t{text}\n"

    observations = _extract_fake_tsv(monkeypatch, TSV_HEADER + row)

    assert [observation.text for observation in observations] == [text]


def test_tesseract_adapter_preserves_multiple_text_observations_verbatim(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = '"P-101'
    second = "V-102"
    first_row = f"5\t1\t1\t1\t1\t1\t10\t20\t30\t12\t96.5\t{first}\n"
    second_row = f"5\t1\t1\t1\t1\t2\t50\t20\t30\t12\t88.0\t{second}\n"

    observations = _extract_fake_tsv(monkeypatch, TSV_HEADER + first_row + second_row)

    assert len(observations) == 2
    assert {observation.text for observation in observations} == {first, second}


@pytest.mark.parametrize(
    "row, message",
    [
        ("5\t1\t1\t1\t1\t1\tbad\t20\t30\t12\t96.5\tP-101\n", "left"),
        ("5\t1\t1\t1\t1\t1\t10\t20\t30\t12\tnot-a-score\tP-101\n", "conf"),
        ("5\t1\t1\t1\t1\t1\t10\t20\t30\t12\t96.5\n", "columns"),
    ],
)
def test_tesseract_adapter_rejects_malformed_rows(
    row: str, message: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[list[str], dict]] = []
    monkeypatch.setattr("agentcad.raster_plugins.shutil.which", lambda name: "/fake/tesseract")
    monkeypatch.setattr(
        "agentcad.raster_plugins.subprocess.run",
        _fake_tesseract_run(calls, tsv=TSV_HEADER + row),
    )

    with pytest.raises(ValueError, match=message):
        TesseractRasterOcr().extract(_png())


def test_tesseract_adapter_rejects_bad_header(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[list[str], dict]] = []
    monkeypatch.setattr("agentcad.raster_plugins.shutil.which", lambda name: "/fake/tesseract")
    monkeypatch.setattr(
        "agentcad.raster_plugins.subprocess.run",
        _fake_tesseract_run(calls, tsv="level\tleft\ttext\n5\t10\tP-101\n"),
    )

    with pytest.raises(ValueError, match="header"):
        TesseractRasterOcr().extract(_png())


def test_tesseract_adapter_surfaces_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[list[str], dict]] = []
    monkeypatch.setattr("agentcad.raster_plugins.shutil.which", lambda name: "/fake/tesseract")
    monkeypatch.setattr(
        "agentcad.raster_plugins.subprocess.run",
        _fake_tesseract_run(calls, timeout_on_extract=True),
    )

    with pytest.raises(RuntimeError, match="timed out"):
        TesseractRasterOcr(timeout_seconds=0.25).extract(_png())


def test_tesseract_adapter_reports_missing_executable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("agentcad.raster_plugins.shutil.which", lambda name: None)

    with pytest.raises(RuntimeError, match="tesseract executable not found"):
        TesseractRasterOcr().extract(_png())


def _load_script():
    spec = importlib.util.spec_from_file_location("raster_pid_extractor_test", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _install_cli_fakes(
    monkeypatch: pytest.MonkeyPatch,
    module,
    *,
    image_bytes: bytes,
    fail_ocr: bool = False,
) -> None:
    detections = [_detection(3.0, "pump")]
    texts = [_text()]

    class Detector(_FakeDetector):
        def __init__(self, checkpoint: Path, class_map_path: Path) -> None:
            super().__init__(detections)

    class Ocr(_FakeOcr):
        def __init__(self, language: str = "eng", timeout_seconds: float = 30.0) -> None:
            super().__init__(texts)

        def extract(self, image: bytes) -> list[RasterTextObservation]:
            if fail_ocr:
                raise RuntimeError("injected OCR failure")
            assert image == image_bytes
            return super().extract(image)

    monkeypatch.setattr(module, "UltralyticsRasterDetector", Detector)
    monkeypatch.setattr(module, "TesseractRasterOcr", Ocr)


def _cli_input_files(tmp_path: Path, image_bytes: bytes) -> tuple[Path, Path, Path]:
    source = tmp_path / "source.png"
    checkpoint = tmp_path / "checkpoint.pt"
    class_map = tmp_path / "class-map.json"
    source.write_bytes(image_bytes)
    checkpoint.write_bytes(b"checkpoint")
    class_map.write_bytes(b"class map")
    return source, checkpoint, class_map


def test_cli_image_writes_valid_packet_atomically(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = _load_script()
    image_bytes = _png(line=True)
    source, checkpoint, class_map = _cli_input_files(tmp_path, image_bytes)
    output = tmp_path / "packet.json"
    output.write_bytes(b"old output")
    _install_cli_fakes(monkeypatch, module, image_bytes=image_bytes)
    replacements: list[tuple[Path, Path]] = []
    real_replace = os.replace

    def record_replace(source_path, target_path):
        replacements.append((Path(source_path), Path(target_path)))
        real_replace(source_path, target_path)

    monkeypatch.setattr(module.os, "replace", record_replace)
    result = module.main(
        [
            str(source),
            "--checkpoint",
            str(checkpoint),
            "--class-map",
            str(class_map),
            "--out",
            str(output),
        ]
    )

    assert result == 0
    packet = RasterExtractionPackage.model_validate_json(output.read_text(encoding="utf-8"))
    validate_raster_packet(packet, image_bytes=image_bytes)
    assert packet.source_sha256 == packet.image_sha256 == _sha256(image_bytes)
    assert len(replacements) == 1
    assert replacements[0][0].parent == output.parent
    assert replacements[0][1] == output
    assert list(tmp_path.glob("*.tmp")) == []


def test_cli_failure_preserves_existing_output_and_cleans_temporary_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = _load_script()
    image_bytes = _png(line=True)
    source, checkpoint, class_map = _cli_input_files(tmp_path, image_bytes)
    output = tmp_path / "packet.json"
    output.write_bytes(b"known good output")
    _install_cli_fakes(monkeypatch, module, image_bytes=image_bytes, fail_ocr=True)

    with pytest.raises(RuntimeError, match="injected OCR failure"):
        module.main(
            [
                str(source),
                "--checkpoint",
                str(checkpoint),
                "--class-map",
                str(class_map),
                "--out",
                str(output),
            ]
        )

    assert output.read_bytes() == b"known good output"
    assert list(tmp_path.glob("*.tmp")) == []


def test_cli_pdf_page_uses_temporary_render_and_preserves_source_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = _load_script()
    rendered_bytes = _png(line=True)
    pdf_bytes = b"%PDF-1.7\nfake single-source PDF"
    source = tmp_path / "source.pdf"
    checkpoint = tmp_path / "checkpoint.pt"
    class_map = tmp_path / "class-map.json"
    output = tmp_path / "packet.json"
    source.write_bytes(pdf_bytes)
    checkpoint.write_bytes(b"checkpoint")
    class_map.write_bytes(b"class map")
    _install_cli_fakes(monkeypatch, module, image_bytes=rendered_bytes)
    calls: list[tuple[list[str], dict]] = []

    monkeypatch.setattr(module.shutil, "which", lambda name: "/fake/pdftoppm")

    def render(args: list[str], **kwargs):
        calls.append((args, kwargs))
        Path(args[-1]).with_suffix(".png").write_bytes(rendered_bytes)
        return _completed(args, b"")

    monkeypatch.setattr(module.subprocess, "run", render)
    result = module.main(
        [
            str(source),
            "--page",
            "2",
            "--checkpoint",
            str(checkpoint),
            "--class-map",
            str(class_map),
            "--out",
            str(output),
        ]
    )

    assert result == 0
    packet = RasterExtractionPackage.model_validate_json(output.read_text(encoding="utf-8"))
    validate_raster_packet(packet, image_bytes=rendered_bytes, source_bytes=pdf_bytes)
    assert packet.page == 2
    assert packet.source_sha256 == _sha256(pdf_bytes)
    assert packet.image_sha256 == _sha256(rendered_bytes)
    args, kwargs = calls[0]
    assert args[:2] == ["/fake/pdftoppm", "-f"]
    assert args[2:5] == ["2", "-l", "2"]
    assert "-singlefile" in args
    assert kwargs["shell"] is False
    assert not Path(args[-2]).exists()
    assert not Path(args[-1]).parent.exists()


def test_cli_pdf_requires_an_explicit_page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    module = _load_script()
    source = tmp_path / "source.pdf"
    source.write_bytes(b"%PDF-1.7\n")
    _install_cli_fakes(monkeypatch, module, image_bytes=_png())

    with pytest.raises(SystemExit) as error:
        module.main(
            [
                str(source),
                "--checkpoint",
                str(tmp_path / "checkpoint"),
                "--class-map",
                str(tmp_path / "class-map"),
                "--out",
                str(tmp_path / "out.json"),
            ]
        )

    assert error.value.code == 2


def test_pdf_missing_tool_and_page_failure_are_explicit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = _load_script()
    monkeypatch.setattr(module.shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError, match="pdftoppm executable not found"):
        module._render_pdf_page(b"%PDF-1.7\n", page=1)

    monkeypatch.setattr(module.shutil, "which", lambda name: "/fake/pdftoppm")

    def fail_page(args: list[str], **kwargs):
        return _completed(args, b"", returncode=1, stderr=b"page 9 is outside the document")

    monkeypatch.setattr(module.subprocess, "run", fail_page)
    with pytest.raises(RuntimeError, match="page 9.*outside the document"):
        module._render_pdf_page(b"%PDF-1.7\n", page=9)


def test_cli_help_has_no_store_service_database_or_approval_arguments() -> None:
    module = _load_script()
    help_text = module.build_parser().format_help()

    for argument in ("--store", "--service", "--database", "--approval", "--document-id"):
        assert argument not in help_text
    assert "--page" in help_text
    assert "--out" in help_text


def test_vision_ml_extra_has_an_exact_ultralytics_requirement() -> None:
    with (ROOT / "pyproject.toml").open("rb") as stream:
        project = tomllib.load(stream)

    requirements = project["project"]["optional-dependencies"]["vision-ml"]
    assert any(requirement.startswith("ultralytics==") for requirement in requirements)


def _invalid_framework_class_names(case: str) -> dict[object, str]:
    names = _framework_class_names()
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
def test_ultralytics_adapter_rejects_incompatible_checkpoint_class_names_before_prediction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    checkpoint = tmp_path / "detector.pt"
    checkpoint.write_bytes(b"pinned checkpoint bytes")
    calls: list[tuple] = []
    _fake_ultralytics(
        monkeypatch,
        class_ids=[14.0],
        calls=calls,
        class_names=_invalid_framework_class_names(case),
    )
    detector = UltralyticsRasterDetector(checkpoint, CLASS_MAP_PATH)

    with pytest.raises(ValueError, match="checkpoint class names"):
        detector.detect(_png())

    assert [call for call in calls if call[0] == "predict"] == []
    assert detector.checkpoint_sha256 == _sha256(b"pinned checkpoint bytes")
    assert detector.class_map_sha256 == _sha256(CLASS_MAP_PATH.read_bytes())
