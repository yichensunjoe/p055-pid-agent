from __future__ import annotations

import csv
import hashlib
import importlib
import json
from collections import Counter
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image
from pydantic import ValidationError

from agentcad.engineering_ir import EngineeringGraph, document_content_hash
from agentcad.models import Document
from agentcad.multimodal_pid_corpus import (
    _balanced_questions,
    materialize_scenario,
    scenario_for_index,
    semantic_digest,
    semantic_document_projection,
)
from agentcad.pid_detector_dataset import (
    build_pid_detector_dataset,
    load_detection_class_map,
    load_synthetic_sources,
)
from agentcad.pidqa_verifier import _digest, generate_pidqa_quiz
from agentcad.raster_models import PixelBox
from agentcad.service import DocumentService
from agentcad.store import SQLiteDocumentStore
from agentcad.symbols import SymbolRegistry

MAP_PATH = Path(__file__).parents[1] / "agentcad" / "data" / "symbol_detection_class_map.json"
VARIANTS = (
    "clean150",
    "clean200",
    "rotate",
    "gaussian",
    "salt_pepper",
    "jpeg",
    "monochrome",
    "linewidth_paper",
)
CATEGORIES = {
    "simple_counting": ("Simple Counting", "simple_counting.csv"),
    "spatial_counting": ("Spatial Counting", "spatial_counting.csv"),
    "spatial_connections": ("Spatial Connections", "spatial_connectivity.csv"),
    "value_tag_reading": ("Value", "value_based.csv"),
}
HEADERS = {
    "simple_counting": [
        "P&ID_number",
        "Type",
        "Symbol_Class",
        "Q_id",
        "Question",
        "GT",
        "Cypher",
    ],
    "spatial_counting": [
        "P&ID_number",
        "Type",
        "Symbol_XX",
        "Symbol_YY",
        "Q_id",
        "Question",
        "GT",
        "Cypher",
    ],
    "spatial_connections": [
        "P&ID_number",
        "Type",
        "Symbol_XX",
        "Symbol_YY",
        "Symbol_ZZ",
        "Q_id",
        "Question",
        "GT",
        "Cypher",
    ],
    "value_tag_reading": [
        "P&ID_number",
        "Type",
        "Symbol_Class",
        "Prefix",
        "Q_id",
        "Question",
        "GT",
        "Cypher",
    ],
}


def _benchmark():
    return importlib.import_module("agentcad.pidqa_reading_benchmark")


@pytest.fixture(autouse=True)
def _isolate_symbol_registry_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PID_AGENT_SYMBOL_PATHS", raising=False)
    monkeypatch.delenv("AGENTCAD_SYMBOL_PATHS", raising=False)


def _json_bytes(payload) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_json_bytes(payload))


def _write_image(path: Path, size: tuple[int, int], color: tuple[int, int, int]) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    output = BytesIO()
    with Image.new("RGB", size, color) as image:
        image.save(output, format="JPEG" if path.suffix.lower() == ".jpg" else "PNG")
    payload = output.getvalue()
    path.write_bytes(payload)
    return payload


def _make_digitize_fixture(root: Path) -> Path:
    (root / "labels" / "train").mkdir(parents=True)
    (root / "labels" / "val").mkdir(parents=True)
    (root / "data.yaml").write_text(
        "path: /nonexistent\ntrain: images/train\nval: images/val\nnames: [Gate_Valve]\n",
        encoding="utf-8",
    )
    for split, stems in (("train", (0, 8, 100)), ("val", (7, 101, 499))):
        for stem in stems:
            _write_image(
                root / "images" / f"{stem}.jpg",
                (200, 100),
                ((stem * 17) % 256, (stem * 29 + 3) % 256, (stem * 43 + 7) % 256),
            )
            (root / "labels" / split / f"{stem}.txt").write_text(
                "1 0.5 0.5 0.4 0.2\n", encoding="utf-8"
            )
    return root


def _qa_files(tmp_path: Path) -> tuple[dict[str, bytes], str, int, str]:
    registry = SymbolRegistry()
    service = DocumentService(
        SQLiteDocumentStore(tmp_path / "qa-generation" / "corpus.db"), registry
    )
    bundle = materialize_scenario(scenario_for_index(7, registry=registry), service)
    from agentcad.multimodal_pid_corpus import render_vector_and_qa

    vector = render_vector_and_qa(bundle.document, bundle.graph, registry)
    files = {
        "semantic/spec.json": _json_bytes(
            semantic_document_projection(bundle.document, bundle.spec)
        ),
        "semantic/intent_spec.json": bundle.spec.model_dump_json(indent=2).encode(),
        "semantic/document.json": _json_bytes(
            bundle.document.model_dump(mode="json", exclude={"created_at", "updated_at"})
        ),
        "semantic/graph.json": _json_bytes(
            bundle.graph.model_dump(mode="json", by_alias=True)
        ),
        "qa/questions.json": _json_bytes(vector.qa),
    }
    qa_content = {
        key: value
        for key, value in vector.qa.items()
        if key not in {"document_id", "revision", "quiz_digest"}
    }
    return (
        files,
        semantic_digest(bundle.document, registry),
        len(vector.qa["questions"]),
        hashlib.sha256(_json_bytes(qa_content)).hexdigest(),
    )


def _write_synthetic_sample(
    root: Path,
    *,
    sample_id: str,
    split: str,
    family: str,
    digest: str,
    color_offset: int,
    qa: tuple[dict[str, bytes], str, int, str] | None = None,
) -> dict:
    sample_root = root / sample_id
    if qa is not None:
        digest = qa[1]
    files: dict[str, bytes] = {}
    transforms = {}
    dimensions = {variant: (200, 100) for variant in VARIANTS}
    dimensions["clean200"] = (400, 200)
    dimensions["rotate"] = (100, 200)
    for index, variant in enumerate(VARIANTS):
        width, height = dimensions[variant]
        raster_relative = f"raster/{variant}.png"
        image_bytes = _write_image(
            sample_root / raster_relative,
            (width, height),
            (
                (20 + color_offset + index * 20) % 256,
                (80 + color_offset + index * 10) % 256,
                (120 + color_offset + index * 5) % 256,
            ),
        )
        image_sha256 = hashlib.sha256(image_bytes).hexdigest()
        coco = {
            "images": [
                {
                    "id": 1,
                    "file_name": raster_relative,
                    "width": width,
                    "height": height,
                }
            ],
            "annotations": [
                {
                    "id": 1,
                    "image_id": 1,
                    "category_id": 1,
                    "element_id": "el_gate",
                    "bbox": [20, 10, 40, 20],
                    "area": 800,
                    "iscrowd": 0,
                },
                {
                    "id": 2,
                    "image_id": 1,
                    "category_id": 2,
                    "element_id": "el_globe",
                    "bbox": [60, 30, 20, 10],
                    "area": 200,
                    "iscrowd": 0,
                },
            ],
            "categories": [
                {"id": 1, "name": "gate_valve", "supercategory": "pid_symbol"},
                {"id": 2, "name": "dwg_gas_globe_valve", "supercategory": "pid_symbol"},
            ],
        }
        transform = {
            "view_box": [0, 0, 200, 100],
            "matrix": [1, 0, 0, 1, 0, 0],
            "width": width,
            "height": height,
            "source_png_sha256": image_sha256,
            "document_digest": digest,
        }
        coco_relative = f"annotations/{variant}/coco.json"
        transform_relative = f"annotations/{variant}/transform.json"
        files[raster_relative] = image_bytes
        files[coco_relative] = _json_bytes(coco)
        files[transform_relative] = _json_bytes(transform)
        transforms[variant] = {
            **transform,
            "requested_dpi": 150 if variant == "clean150" else 200 if variant == "clean200" else None,
            "effective_dpi": 96 if variant in {"clean150", "clean200"} else None,
        }
    files["annotations/yolo_classes.json"] = _json_bytes(
        {"0": "gate_valve", "1": "dwg_gas_globe_valve"}
    )
    qa_count = 30
    qa_content_digest = "c" * 64
    if qa is not None:
        qa_files, digest, qa_count, qa_content_digest = qa
        files.update(qa_files)
    manifest = {
        "sample_id": sample_id,
        "split": split,
        "family": family,
        "semantic_digest": digest,
        "content_digest": "b" * 64,
        "qa_content_digest": qa_content_digest,
        "raster_sha256": hashlib.sha256(files["raster/clean150.png"]).hexdigest(),
        "qa_count": qa_count,
        "symbol_keys": ["gate_valve", "dwg_gas_globe_valve"],
        "intent_symbol_keys": ["gate_valve", "dwg_gas_globe_valve"],
        "files": [
            {
                "path": relative,
                "sha256": hashlib.sha256(payload).hexdigest(),
                "bytes": len(payload),
            }
            for relative, payload in sorted(files.items())
        ],
        "transforms": transforms,
    }
    for relative, payload in files.items():
        path = sample_root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
    _write_json(sample_root / "manifest.json", manifest)
    return manifest


def _make_source_roots(tmp_path: Path, *, with_qa: bool = False) -> tuple[Path, Path]:
    digitize = _make_digitize_fixture(tmp_path / "digitize")
    synthetic = tmp_path / "synthetic"
    synthetic.mkdir()
    qa = _qa_files(tmp_path) if with_qa else None
    declarations = [
        _write_synthetic_sample(
            synthetic,
            sample_id="mm_0001",
            split="train",
            family="simple_process",
            digest="a" * 64,
            color_offset=0,
        ),
        _write_synthetic_sample(
            synthetic,
            sample_id="mm_0006",
            split="val",
            family="instrumented_vessel",
            digest="d" * 64,
            color_offset=37,
        ),
        _write_synthetic_sample(
            synthetic,
            sample_id="mm_0007",
            split="test",
            family="heat_exchanger_utility",
            digest="e" * 64,
            color_offset=73,
            qa=qa,
        ),
    ]
    _write_json(
        synthetic / "manifest.json",
        {
            "schema": "pid-agent.multimodal-corpus/1",
            "seed": 42,
            "sample_count": 3,
            "split_counts": {"train": 1, "val": 1, "test": 1},
            "family_counts": {item["family"]: 1 for item in declarations},
            "symbol_coverage": {"covered": 2, "total": 144, "keys": ["gate_valve", "dwg_gas_globe_valve"]},
            "qa_min": 30,
            "qa_max": declarations[-1]["qa_count"],
            "alignment_failures": 0,
            "samples": declarations,
        },
    )
    return digitize, synthetic


def _build_mixed(digitize: Path, synthetic: Path, out: Path):
    return build_pid_detector_dataset(
        digitize_root=digitize,
        synthetic_root=synthetic,
        class_map_path=MAP_PATH,
        out=out,
        expected_digitize_data_yaml_sha256=hashlib.sha256(
            (digitize / "data.yaml").read_bytes()
        ).hexdigest(),
        expected_synthetic_manifest_sha256=hashlib.sha256(
            (synthetic / "manifest.json").read_bytes()
        ).hexdigest(),
    )


def _load_sources(digitize: Path, synthetic: Path, mixed: Path):
    return _benchmark().load_benchmark_sources(
        mixed,
        digitize,
        synthetic,
        expected_detector_manifest_sha256=hashlib.sha256(
            (mixed / "manifest.json").read_bytes()
        ).hexdigest(),
        expected_synthetic_manifest_sha256=hashlib.sha256(
            (synthetic / "manifest.json").read_bytes()
        ).hexdigest(),
    )


def _selected_synthetic_sources(root: Path):
    samples = load_synthetic_sources(
        root,
        load_detection_class_map(MAP_PATH),
        expected_manifest_sha256=hashlib.sha256(
            (root / "manifest.json").read_bytes()
        ).hexdigest(),
    )
    benchmark = _benchmark()
    return [
        benchmark.BenchmarkSource(
            sample_key=f"synthetic:{sample.source_id}:{sample.variant}",
            output_name=sample.output_name,
            source_split=sample.source_split,
            output_group=sample.output_group,
            image_path=sample.image_path,
            image_sha256=sample.image_sha256,
            variant=sample.variant,
            source_sample_id=sample.source_id,
        )
        for sample in samples
        if sample.output_group == "synthetic_test"
    ]


def _refresh_synthetic_manifest(root: Path, sample_id: str = "mm_0007") -> None:
    sample_path = root / sample_id / "manifest.json"
    sample = json.loads(sample_path.read_text(encoding="utf-8"))
    for record in sample["files"]:
        payload = (root / sample_id / record["path"]).read_bytes()
        record["sha256"] = hashlib.sha256(payload).hexdigest()
        record["bytes"] = len(payload)
    _write_json(sample_path, sample)
    root_path = root / "manifest.json"
    root_manifest = json.loads(root_path.read_text(encoding="utf-8"))
    root_manifest["samples"] = [
        sample if item["sample_id"] == sample_id else item
        for item in root_manifest["samples"]
    ]
    _write_json(root_path, root_manifest)


def _pidqa_row(category: str, sheet_id: int, index: int) -> dict[str, str]:
    row = {header: "" for header in HEADERS[category]}
    row.update(
        {
            "P&ID_number": str(sheet_id),
            "Q_id": str(index % 4),
            "Question": f"Official {category} question {sheet_id}/{index}",
            "Cypher": "MATCH (s:Symbol)\nRETURN s",
        }
    )
    if category == "simple_counting":
        row.update(
            Type="Count",
            Symbol_Class=str(index + 1),
            GT=str(index % 3),
        )
    elif category == "spatial_counting":
        row.update(
            Type="Spatial-Count",
            Symbol_XX=str(index + 1),
            Symbol_YY=str((index + 1) % 32 + 1),
            GT=str(index % 2),
        )
    elif category == "spatial_connections":
        row.update(
            Type="Spatial-Connection",
            Symbol_XX=str(index + 1),
            Symbol_YY=str((index + 1) % 32 + 1),
            Symbol_ZZ=str((index + 2) % 32 + 1),
            GT="True" if index % 2 else "False",
        )
    else:
        row.update(
            Type="Value-Based",
            Symbol_Class=str(index + 1),
            Prefix="ZLO" if index == 0 else f"P{index}",
            GT=f"['TAG-{sheet_id}-{index}']",
        )
    return row


def _make_pidqa_fixture(root: Path) -> dict[str, str]:
    hashes = {}
    for category, (directory, filename) in CATEGORIES.items():
        path = root / directory / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=HEADERS[category])
            writer.writeheader()
            for sheet_id in (7, 8, 101, 499):
                for index in range(32):
                    row = _pidqa_row(category, sheet_id, index)
                    if sheet_id == 7 and category == "simple_counting" and index == 1:
                        row = _pidqa_row(category, sheet_id, 0)
                    if sheet_id == 7 and category == "value_tag_reading" and index == 0:
                        row["GT"] = "['ZLO 9', 'ZLO 1', 'ZLO 9']"
                    if sheet_id == 7 and category == "value_tag_reading" and index == 1:
                        row["GT"] = ""
                    writer.writerow(row)
        hashes[category] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


@pytest.fixture
def pidqa_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "pidqa"
    hashes = _make_pidqa_fixture(root)
    monkeypatch.setattr(_benchmark(), "_EXTERNAL_CSV_SHA256", hashes)
    return root


def _assert_no_private_keys(payload) -> None:
    forbidden = {
        "gt",
        "ground_truth",
        "ground_truth_json",
        "cypher",
        "expected",
        "document_id",
        "element_id",
        "connector_id",
        "source_element_id",
        "target_element_id",
        "blank_value_policy",
    }
    if isinstance(payload, dict):
        assert not forbidden & set(payload)
        for value in payload.values():
            _assert_no_private_keys(value)
    elif isinstance(payload, list):
        for value in payload:
            _assert_no_private_keys(value)


def test_candidate_graph_is_strict_and_preserves_duplicate_public_observations(tmp_path: Path):
    benchmark = _benchmark()
    first = benchmark.CandidateNode(
        candidate_id="candidate-node-a",
        canonical_class="gate_valve",
        exact_symbol_key="gate_valve",
        kind="valve",
        tags=("ZLO 9", "ZLO 1", "ZLO 9"),
        name="Isolation valve",
        resolution_status="resolved",
        box=PixelBox(x=1, y=2, width=10, height=12),
    )
    second = benchmark.CandidateNode(
        candidate_id="candidate-node-b",
        canonical_class="globe_valve",
        resolution_status="unresolved",
    )
    edges = [
        benchmark.CandidateEdge(
            candidate_id=f"candidate-edge-{index}",
            source_candidate_id=first.candidate_id,
            target_candidate_id=second.candidate_id,
            edge_class="process",
            resolution_status="resolved",
            flow_direction="forward",
        )
        for index in range(2)
    ]
    graph = benchmark.CandidateGraph(nodes=(first, second), edges=edges)

    assert graph.nodes[0].tags == ("ZLO 9", "ZLO 1", "ZLO 9")
    assert len(graph.edges) == 2
    assert graph.edges[0] is not graph.edges[1]
    with pytest.raises(ValidationError):
        benchmark.CandidateNode(
            candidate_id="candidate-node-c",
            resolution_status="resolved",
            ground_truth="secret",
        )
    with pytest.raises(ValidationError):
        benchmark.CandidateGraph(nodes=(first,), edges=edges)


def test_benchmark_source_rejects_truth_fields_and_cross_split_metadata(tmp_path: Path):
    benchmark = _benchmark()
    image = tmp_path / "7.jpg"
    image.write_bytes(b"image")
    values = {
        "sample_key": "digitize:7",
        "output_name": "digitize-val-000007",
        "source_split": "val",
        "output_group": "external_val",
        "image_path": image,
        "image_sha256": hashlib.sha256(b"image").hexdigest(),
        "variant": None,
        "source_sample_id": "7",
    }
    source = benchmark.BenchmarkSource(**values)
    assert source.output_name == "digitize-val-000007"
    with pytest.raises(ValidationError):
        benchmark.BenchmarkSource(**values, ground_truth=[])
    with pytest.raises(ValidationError):
        benchmark.BenchmarkSource(**{**values, "source_split": "train"})


def test_source_selection_uses_actual_noncontiguous_val_stems_and_is_disjoint(tmp_path: Path):
    digitize, synthetic = _make_source_roots(tmp_path)
    mixed = tmp_path / "mixed"
    _build_mixed(digitize, synthetic, mixed)

    sources = _load_sources(digitize, synthetic, mixed)

    assert [source.source_sample_id for source in sources.external_validation] == [
        "7",
        "101",
        "499",
    ]
    assert sources.external_sheet_ids == {7, 101, 499}
    assert all(source.output_group == "external_val" for source in sources.external_validation)
    assert all(source.source_split == "val" for source in sources.external_validation)
    assert len(sources.synthetic_test) == 8
    assert {source.variant for source in sources.synthetic_test} == set(VARIANTS)
    assert all(source.source_sample_id == "mm_0007" for source in sources.synthetic_test)
    assert all(source.output_group == "synthetic_test" for source in sources.synthetic_test)
    assert not {source.sample_key for source in sources.external_validation} & {
        source.sample_key for source in sources.synthetic_test
    }
    assert not {source.output_name for source in sources.external_validation} & {
        source.output_name for source in sources.synthetic_test
    }
    assert "8" not in sources.external_sheet_ids
    assert "100" not in sources.external_sheet_ids


@pytest.mark.parametrize("leak", ["duplicate_stem", "shared_image_content"])
def test_source_selection_rejects_train_validation_leakage(leak: str, tmp_path: Path):
    digitize, synthetic = _make_source_roots(tmp_path)
    mixed = tmp_path / "mixed"
    _build_mixed(digitize, synthetic, mixed)
    if leak == "duplicate_stem":
        (digitize / "labels" / "train" / "7.txt").write_text(
            "1 0.5 0.5 0.4 0.2\n", encoding="utf-8"
        )
    else:
        (digitize / "images" / "8.jpg").write_bytes(
            (digitize / "images" / "7.jpg").read_bytes()
        )

    with pytest.raises(ValueError, match="split|stems"):
        _load_sources(digitize, synthetic, mixed)


@pytest.mark.parametrize("drift", ["detector_manifest", "synthetic_manifest"])
def test_source_selection_rejects_expected_manifest_hash_drift(drift: str, tmp_path: Path):
    digitize, synthetic = _make_source_roots(tmp_path)
    mixed = tmp_path / "mixed"
    _build_mixed(digitize, synthetic, mixed)
    expected = {
        "expected_detector_manifest_sha256": hashlib.sha256(
            (mixed / "manifest.json").read_bytes()
        ).hexdigest(),
        "expected_synthetic_manifest_sha256": hashlib.sha256(
            (synthetic / "manifest.json").read_bytes()
        ).hexdigest(),
    }
    expected[f"expected_{drift}_sha256"] = "0" * 64

    with pytest.raises(ValueError, match="SHA-256"):
        _benchmark().load_benchmark_sources(mixed, digitize, synthetic, **expected)


@pytest.mark.parametrize("drift", ["mixed_image", "original_image"])
def test_source_selection_rejects_image_hash_drift(drift: str, tmp_path: Path):
    digitize, synthetic = _make_source_roots(tmp_path)
    mixed = tmp_path / "mixed"
    _build_mixed(digitize, synthetic, mixed)
    image = (
        mixed / "images" / "external_val" / "digitize-val-000007.jpg"
        if drift == "mixed_image"
        else digitize / "images" / "7.jpg"
    )
    image.write_bytes(_write_image(tmp_path / "replacement.jpg", (200, 100), (1, 2, 3)))

    with pytest.raises(ValueError, match="hash|identity|image"):
        _load_sources(digitize, synthetic, mixed)


def test_external_adapter_loads_all_four_schemas_and_only_public_queries(pidqa_root: Path):
    benchmark = _benchmark()
    questions = benchmark.load_external_questions(pidqa_root, {7, 101, 499})

    assert len(questions) == 3 * 4 * 32
    assert Counter(question.category for question in questions) == {
        category: 96 for category in CATEGORIES
    }
    assert {question.sheet_id for question in questions} == {7, 101, 499}
    assert 8 not in {question.sheet_id for question in questions}
    by_category = {}
    for question in questions:
        if question.sheet_id == 7 and question.csv_row_number == 2:
            by_category[question.category] = question
    assert by_category["simple_counting"].query == {"symbol_class": 1}
    assert by_category["spatial_counting"].query == {"symbol_xx": 1, "symbol_yy": 2}
    assert by_category["spatial_connections"].query == {
        "symbol_xx": 1,
        "symbol_yy": 2,
        "symbol_zz": 3,
    }
    assert by_category["value_tag_reading"].query == {"symbol_class": 1, "prefix": "ZLO"}
    for question in questions:
        public = question.public_payload()
        assert public.csv_row_number == question.csv_row_number
        assert public.q_id == question.q_id
        assert public.question == question.question
        assert public.query == question.query
        _assert_no_private_keys(public.model_dump(mode="json"))


def test_external_multiset_duplicate_questions_and_blank_policy(pidqa_root: Path):
    benchmark = _benchmark()
    questions = benchmark.load_external_questions(pidqa_root, {7})
    simple = [question for question in questions if question.category == "simple_counting"]
    values = [question for question in questions if question.category == "value_tag_reading"]

    assert len(simple) == 32
    assert simple[0].q_id == simple[1].q_id
    assert simple[0].question == simple[1].question
    assert simple[0].query == simple[1].query
    assert simple[0].ground_truth == simple[1].ground_truth
    assert (simple[0].csv_row_number, simple[1].csv_row_number) == (2, 3)
    assert simple[0].public_payload() != simple[1].public_payload()
    assert values[0].ground_truth == ["ZLO 9", "ZLO 1", "ZLO 9"]
    assert values[0].blank_value_policy is None
    assert values[1].ground_truth == []
    assert values[1].blank_value_policy == benchmark.BlankValuePolicy == "blank_as_empty_list/v1"
    assert "ZLO 9" not in json.dumps(values[0].public_payload().model_dump(mode="json"))
    _assert_no_private_keys(values[1].public_payload().model_dump(mode="json"))


def test_external_adapter_requires_32_rows_for_every_category_and_sheet(
    pidqa_root: Path, monkeypatch: pytest.MonkeyPatch
):
    benchmark = _benchmark()
    path = pidqa_root / "Spatial Counting" / "spatial_counting.csv"
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    rows.pop(next(index for index, row in enumerate(rows) if row["P&ID_number"] == "101"))
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=HEADERS["spatial_counting"])
        writer.writeheader()
        writer.writerows(rows)
    hashes = dict(benchmark._EXTERNAL_CSV_SHA256)
    hashes["spatial_counting"] = hashlib.sha256(path.read_bytes()).hexdigest()
    monkeypatch.setattr(benchmark, "_EXTERNAL_CSV_SHA256", hashes)

    with pytest.raises(ValueError, match="32"):
        benchmark.load_external_questions(pidqa_root, {7, 101, 499})


def test_external_adapter_rejects_csv_hash_drift(pidqa_root: Path):
    path = pidqa_root / "Value" / "value_based.csv"
    path.write_bytes(path.read_bytes() + b"\n")

    with pytest.raises(ValueError, match="SHA-256"):
        _benchmark().load_external_questions(pidqa_root, {7})


def test_synthetic_public_compilation_covers_all_subjects_without_truth_or_internal_ids(
    tmp_path: Path,
):
    benchmark = _benchmark()
    _, synthetic = _make_source_roots(tmp_path, with_qa=True)
    selected = _selected_synthetic_sources(synthetic)

    questions = benchmark.load_synthetic_questions(synthetic, selected)

    source_quiz = json.loads(
        (synthetic / "mm_0007" / "qa" / "questions.json").read_text(encoding="utf-8")
    )
    internal_id_fields = {
        "element_id",
        "connector_id",
        "source_element_id",
        "target_element_id",
    }
    internal_ids = {
        value
        for question in source_quiz["questions"]
        for field, value in question["query"].items()
        if field in internal_id_fields
    }
    assert internal_ids
    serialized_public = json.dumps(
        [question.model_dump(mode="json") for question in questions], ensure_ascii=False
    )
    assert source_quiz["document_id"] not in serialized_public
    assert all(internal_id not in serialized_public for internal_id in internal_ids)
    assert len(selected) == 8
    assert len(questions) == 8 * 34
    assert {question.query["subject"] for question in questions} == {
        "symbol_count",
        "degree",
        "direct_connections",
        "directed_path",
        "object_value",
        "line_value",
        "flow_direction",
    }
    assert Counter(question.variant for question in questions) == {variant: 34 for variant in VARIANTS}
    expected_query_keys = {
        "symbol_count": {"subject", "kind", "symbol_key"},
        "degree": {"subject", "element_label"},
        "direct_connections": {"subject", "element_label"},
        "directed_path": {"subject", "source_label", "target_label"},
        "line_value": {"subject", "field", "source_label", "target_label"},
        "flow_direction": {"subject", "source_label", "target_label"},
    }
    for question in questions:
        payload = question.model_dump(mode="json")
        _assert_no_private_keys(payload)
        if question.query["subject"] != "object_value":
            assert set(question.query) == expected_query_keys[question.query["subject"]]
        else:
            assert set(question.query) == {
                "subject",
                "field",
                "subject_name" if "subject_name" in question.query else "subject_tag",
            }
        assert all(str(value) for value in question.query.values())
    first_variant = [question for question in questions if question.variant == "clean150"]
    assert [question.question_index for question in first_variant] == list(range(34))
    assert all(question.sample_key == "synthetic:mm_0007:clean150" for question in first_variant)


def test_synthetic_adapter_rejects_stale_quiz_digest(tmp_path: Path):
    _, synthetic = _make_source_roots(tmp_path, with_qa=True)
    path = synthetic / "mm_0007" / "qa" / "questions.json"
    quiz = json.loads(path.read_text(encoding="utf-8"))
    quiz["quiz_digest"] = "0" * 64
    _write_json(path, quiz)
    _refresh_synthetic_manifest(synthetic)
    selected = _selected_synthetic_sources(synthetic)

    with pytest.raises(ValueError, match="quiz digest|quiz_digest"):
        _benchmark().load_synthetic_questions(synthetic, selected)


def test_synthetic_adapter_rejects_unbalanced_delivered_questions(tmp_path: Path):
    _, synthetic = _make_source_roots(tmp_path, with_qa=True)
    path = synthetic / "mm_0007" / "qa" / "questions.json"
    quiz = json.loads(path.read_text(encoding="utf-8"))
    quiz["questions"] = quiz["questions"][:4]
    quiz["quiz_digest"] = _digest(
        {
            "schema": quiz["schema"],
            "version": quiz["version"],
            "document_id": quiz["document_id"],
            "revision": quiz["revision"],
            "questions": quiz["questions"],
        }
    )
    _write_json(path, quiz)
    manifest_path = synthetic / "mm_0007" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["qa_count"] = 4
    manifest["qa_content_digest"] = hashlib.sha256(
        _json_bytes(
            {
                key: value
                for key, value in quiz.items()
                if key not in {"document_id", "revision", "quiz_digest"}
            }
        )
    ).hexdigest()
    _write_json(manifest_path, manifest)
    _refresh_synthetic_manifest(synthetic)
    selected = _selected_synthetic_sources(synthetic)

    with pytest.raises(ValueError, match="balanced|30|delivered"):
        _benchmark().load_synthetic_questions(synthetic, selected)



def _rewrite_synthetic_quiz(
    root: Path, document_payload: dict, graph_payload: dict
) -> dict:
    document = Document.model_validate(document_payload)
    graph = EngineeringGraph.model_validate(graph_payload)
    graph = graph.model_copy(update={"content_hash": document_content_hash(document)})
    quiz_path = root / "mm_0007" / "qa" / "questions.json"
    quiz = json.loads(quiz_path.read_text(encoding="utf-8"))
    questions = _balanced_questions(generate_pidqa_quiz(document, graph).questions, 50)
    quiz["questions"] = [question.model_dump(mode="json") for question in questions]
    quiz["quiz_digest"] = _digest(
        {
            "schema": quiz["schema"],
            "version": quiz["version"],
            "document_id": quiz["document_id"],
            "revision": quiz["revision"],
            "questions": quiz["questions"],
        }
    )
    _write_json(
        root / "mm_0007" / "semantic" / "document.json",
        document.model_dump(mode="json", exclude={"created_at", "updated_at"}),
    )
    _write_json(
        root / "mm_0007" / "semantic" / "graph.json",
        graph.model_dump(mode="json", by_alias=True),
    )
    _write_json(quiz_path, quiz)
    manifest_path = root / "mm_0007" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["qa_count"] = len(quiz["questions"])
    manifest["qa_content_digest"] = hashlib.sha256(
        _json_bytes(
            {
                key: value
                for key, value in quiz.items()
                if key not in {"document_id", "revision", "quiz_digest"}
            }
        )
    ).hexdigest()
    _write_json(manifest_path, manifest)
    _refresh_synthetic_manifest(root)
    return quiz


def _public_identity_map(questions, *, object_names_only: bool = False) -> dict[str, str]:
    identities = {}
    for question in questions:
        if question.variant != "clean150":
            continue
        if object_names_only and (
            question.query.get("subject") != "object_value"
            or question.query.get("field") != "name"
        ):
            continue
        public_fields = {
            "category": question.category,
            "prompt": question.prompt,
            "answer_kind": question.answer_kind,
            "query": question.query,
        }
        identity = json.dumps(public_fields, sort_keys=True)
        assert identity not in identities
        identities[identity] = question.question_id
    return identities


def _rename_json_identity(value, old: str, new: str):
    if isinstance(value, dict):
        return {
            (new if key == old else key): _rename_json_identity(item, old, new)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_rename_json_identity(item, old, new) for item in value]
    return new if value == old else value


def test_public_question_id_is_independent_of_internal_element_ids(tmp_path: Path):
    benchmark = _benchmark()
    _, synthetic = _make_source_roots(tmp_path, with_qa=True)
    selected = _selected_synthetic_sources(synthetic)
    baseline = benchmark.load_synthetic_questions(synthetic, selected)
    quiz_path = synthetic / "mm_0007" / "qa" / "questions.json"
    original_quiz = json.loads(quiz_path.read_text(encoding="utf-8"))
    private_question = next(
        question
        for question in original_quiz["questions"]
        if question["query"]["subject"] == "object_value"
        and question["query"]["field"] == "name"
    )
    old_id = private_question["query"]["element_id"]
    new_id = f"{old_id}_renamed_for_public_identity"
    document_path = synthetic / "mm_0007" / "semantic" / "document.json"
    graph_path = synthetic / "mm_0007" / "semantic" / "graph.json"
    document = _rename_json_identity(
        json.loads(document_path.read_text(encoding="utf-8")), old_id, new_id
    )
    graph = _rename_json_identity(
        json.loads(graph_path.read_text(encoding="utf-8")), old_id, new_id
    )

    renamed_quiz = _rewrite_synthetic_quiz(synthetic, document, graph)
    renamed = benchmark.load_synthetic_questions(synthetic, selected)

    assert {question["question_id"] for question in renamed_quiz["questions"]} != {
        question["question_id"] for question in original_quiz["questions"]
    }
    assert _public_identity_map(renamed) == _public_identity_map(baseline)


def test_public_question_id_ignores_private_name_count_metadata(tmp_path: Path):
    benchmark = _benchmark()
    _, synthetic = _make_source_roots(tmp_path, with_qa=True)
    selected = _selected_synthetic_sources(synthetic)
    baseline = benchmark.load_synthetic_questions(synthetic, selected)
    quiz_path = synthetic / "mm_0007" / "qa" / "questions.json"
    original_quiz = json.loads(quiz_path.read_text(encoding="utf-8"))
    private_question = next(
        question
        for question in original_quiz["questions"]
        if question["query"]["subject"] == "object_value"
        and question["query"]["field"] == "name"
    )
    graph_path = synthetic / "mm_0007" / "semantic" / "graph.json"
    graph = json.loads(graph_path.read_text(encoding="utf-8"))
    target = next(
        obj for obj in graph["objects"] if obj["primary_element_id"] == private_question["query"]["element_id"]
    )
    target["name"] = f"{target['name']} with changed private name metadata"
    document = json.loads(
        (synthetic / "mm_0007" / "semantic" / "document.json").read_text(encoding="utf-8")
    )

    changed_quiz = _rewrite_synthetic_quiz(synthetic, document, graph)
    changed = benchmark.load_synthetic_questions(synthetic, selected)

    changed_private_question = next(
        question
        for question in changed_quiz["questions"]
        if question["query"]["subject"] == "object_value"
        and question["query"]["field"] == "name"
        and question["query"]["subject_tag"] == private_question["query"]["subject_tag"]
    )
    assert changed_private_question["query"]["name_character_count"] != private_question["query"][
        "name_character_count"
    ]
    assert changed_private_question["question_id"] != private_question["question_id"]
    assert _public_identity_map(changed, object_names_only=True) == _public_identity_map(
        baseline, object_names_only=True
    )


def test_duplicate_public_question_identity_is_rejected(tmp_path: Path):
    benchmark = _benchmark()
    _, synthetic = _make_source_roots(tmp_path, with_qa=True)
    document = Document.model_validate(
        json.loads(
            (synthetic / "mm_0007" / "semantic" / "document.json").read_text(encoding="utf-8")
        )
    )
    graph = EngineeringGraph.model_validate(
        json.loads(
            (synthetic / "mm_0007" / "semantic" / "graph.json").read_text(encoding="utf-8")
        )
    )
    source_question = next(
        question
        for question in generate_pidqa_quiz(document, graph).questions
        if question.query["subject"] == "degree"
    )
    duplicate = source_question.model_copy(update={"question_id": "pidqa_private_duplicate"})

    with pytest.raises(ValueError, match="duplicate public question identity"):
        benchmark._compile_public_quiz(
            [source_question, duplicate], benchmark._public_label_compiler(document, graph)
        )


def _duplicate_process_edge_for_subject(root: Path, subject: str) -> None:
    quiz = json.loads((root / "mm_0007" / "qa" / "questions.json").read_text(encoding="utf-8"))
    private_question = next(
        question for question in quiz["questions"] if question["query"]["subject"] == subject
    )
    connector_id = private_question["query"]["connector_id"]
    document = json.loads(
        (root / "mm_0007" / "semantic" / "document.json").read_text(encoding="utf-8")
    )
    graph = json.loads(
        (root / "mm_0007" / "semantic" / "graph.json").read_text(encoding="utf-8")
    )
    parallel_id = f"{connector_id}_parallel_review"
    connector = next(element for element in document["elements"] if element["id"] == connector_id)
    parallel_connector = json.loads(json.dumps(connector))
    parallel_connector["id"] = parallel_id
    document["elements"].append(parallel_connector)
    edge = next(edge for edge in graph["edges"] if edge["connector_id"] == connector_id)
    parallel_edge = json.loads(json.dumps(edge))
    parallel_edge["connector_id"] = parallel_id
    graph["edges"].append(parallel_edge)
    _rewrite_synthetic_quiz(root, document, graph)


def test_parallel_process_edges_reject_ambiguous_line_value_reference(tmp_path: Path):
    _, synthetic = _make_source_roots(tmp_path, with_qa=True)
    selected = _selected_synthetic_sources(synthetic)
    _duplicate_process_edge_for_subject(synthetic, "line_value")

    with pytest.raises(ValueError, match="ambiguous public connector reference"):
        _benchmark().load_synthetic_questions(synthetic, selected)


def test_parallel_process_edges_reject_ambiguous_flow_direction_reference(tmp_path: Path):
    _, synthetic = _make_source_roots(tmp_path, with_qa=True)
    selected = _selected_synthetic_sources(synthetic)
    _duplicate_process_edge_for_subject(synthetic, "flow_direction")

    with pytest.raises(ValueError, match="ambiguous public connector reference"):
        _benchmark().load_synthetic_questions(synthetic, selected)



def _candidate_node(candidate_id: str, **overrides):
    values = {
        "candidate_id": candidate_id,
        "canonical_class": None,
        "exact_symbol_key": None,
        "kind": "valve",
        "tags": (),
        "name": None,
        "resolution_status": "resolved",
    }
    values.update(overrides)
    return _benchmark().CandidateNode(**values)


def _candidate_edge(
    candidate_id: str,
    source: str,
    target: str,
    **overrides,
):
    values = {
        "candidate_id": candidate_id,
        "source_candidate_id": source,
        "target_candidate_id": target,
        "edge_class": "process",
        "resolution_status": "resolved",
        "flow_direction": "forward",
    }
    values.update(overrides)
    return _benchmark().CandidateEdge(**values)


def _candidate_graph(nodes=(), edges=()):
    return _benchmark().CandidateGraph(nodes=tuple(nodes), edges=tuple(edges))


def _external_question(category: str, query: dict, *, csv_row_number: int = 2):
    return _benchmark().PublicExternalQuestion(
        category=category,
        sheet_id=7,
        csv_row_number=csv_row_number,
        q_id=1,
        question=f"Public {category} question",
        query=query,
    )


def _synthetic_question(
    subject: str,
    query: dict | None = None,
    *,
    answer_kind: str | None = None,
    category: str | None = None,
):
    categories = {
        "symbol_count": "simple_counting",
        "degree": "spatial_counting",
        "direct_connections": "spatial_connections",
        "directed_path": "spatial_connections",
        "object_value": "value_tag_reading",
        "line_value": "value_tag_reading",
        "flow_direction": "value_tag_reading",
    }
    kinds = {
        "symbol_count": "integer",
        "degree": "integer",
        "direct_connections": "string_list",
        "directed_path": "string_list",
        "object_value": "text",
        "line_value": "text",
        "flow_direction": "text",
    }
    return _benchmark().PublicQuestion(
        sample_key="synthetic:mm_0007:clean150",
        output_name="mm_0007-clean150",
        source_sample_id="mm_0007",
        variant="clean150",
        question_index=0,
        question_id=f"public_{subject}",
        category=category or categories.get(subject, "simple_counting"),
        prompt=f"Public {subject} question",
        answer_kind=answer_kind or kinds.get(subject, "integer"),
        query={"subject": subject, **(query or {})},
    )


def _assert_pending(outcome, predicted):
    assert outcome.status == "unanswered"
    assert outcome.reason_code == "prediction_ready"
    assert outcome.predicted == predicted
    assert outcome.expected is None


def test_external_simple_count_uses_original_classes_and_candidate_multiplicity():
    benchmark = _benchmark()
    graph = _candidate_graph(
        [
            _candidate_node("gate-a", canonical_class="gate_valve"),
            _candidate_node("gate-b", source_class_id=0),
            _candidate_node("globe", canonical_class="globe_valve"),
        ]
    )
    question = _external_question("simple_counting", {"symbol_class": 1})

    outcome = benchmark.answer_external_question(question, graph)

    _assert_pending(outcome, 2)
    scored = outcome.with_expected(2)
    assert scored.status == "correct"
    assert scored.expected == 2
    assert outcome.with_expected(1).status == "incorrect"


def test_external_spatial_counting_preserves_parallel_relationships():
    graph = _candidate_graph(
        [
            _candidate_node("gate", canonical_class="gate_valve"),
            _candidate_node("globe", canonical_class="globe_valve"),
        ],
        [
            _candidate_edge("edge-a", "gate", "globe"),
            _candidate_edge("edge-b", "globe", "gate"),
        ],
    )
    question = _external_question("spatial_counting", {"symbol_xx": 1, "symbol_yy": 2})

    _assert_pending(_benchmark().answer_external_question(question, graph), 2)


def test_external_spatial_counting_same_class_counts_both_orientations():
    graph = _candidate_graph(
        [
            _candidate_node("angle-a", canonical_class="angle_valve"),
            _candidate_node("angle-b", canonical_class="angle_valve"),
        ],
        [
            _candidate_edge("edge-a", "angle-a", "angle-b"),
            _candidate_edge("edge-b", "angle-b", "angle-a"),
        ],
    )
    question = _external_question("spatial_counting", {"symbol_xx": 10, "symbol_yy": 10})

    _assert_pending(_benchmark().answer_external_question(question, graph), 4)


def test_external_spatial_counting_self_loop_counts_once():
    graph = _candidate_graph(
        [_candidate_node("angle", canonical_class="angle_valve")],
        [_candidate_edge("self-loop", "angle", "angle")],
    )
    question = _external_question("spatial_counting", {"symbol_xx": 10, "symbol_yy": 10})

    _assert_pending(_benchmark().answer_external_question(question, graph), 1)


def test_external_spatial_counting_unresolved_self_loop_has_single_match_upper_bound():
    graph = _candidate_graph(
        [_candidate_node("angle", canonical_class="angle_valve")],
        [
            _candidate_edge(
                "possible-self-loop",
                "angle",
                "angle",
                resolution_status="unresolved",
            )
        ],
    )
    question = _external_question("spatial_counting", {"symbol_xx": 10, "symbol_yy": 10})

    outcome = _benchmark().answer_external_question(question, graph)

    assert outcome.status == "unresolved"
    assert outcome.predicted == {"minimum": 0, "maximum": 1}


def test_external_count_unresolved_possible_members_return_an_interval():
    benchmark = _benchmark()
    simple = _external_question("simple_counting", {"symbol_class": 1})
    simple_graph = _candidate_graph(
        [
            _candidate_node("known", canonical_class="gate_valve"),
            _candidate_node(
                "possible",
                canonical_class="gate_valve",
                resolution_status="unresolved",
            ),
            _candidate_node(
                "excluded",
                canonical_class="globe_valve",
                resolution_status="unresolved",
            ),
        ]
    )
    interval = benchmark.answer_external_question(simple, simple_graph)
    assert interval.status == "unresolved"
    assert interval.reason_code == "unresolved_count_members"
    assert interval.predicted == {"minimum": 1, "maximum": 2}
    assert interval.expected is None

    direct = _external_question("spatial_counting", {"symbol_xx": 1, "symbol_yy": 2})
    direct_graph = _candidate_graph(
        [
            _candidate_node("gate", canonical_class="gate_valve"),
            _candidate_node("globe", canonical_class="globe_valve"),
        ],
        [
            _candidate_edge("known-edge", "gate", "globe"),
            _candidate_edge(
                "possible-edge",
                "gate",
                "globe",
                resolution_status="unresolved",
            ),
        ],
    )
    direct_interval = benchmark.answer_external_question(direct, direct_graph)
    assert direct_interval.status == "unresolved"
    assert direct_interval.predicted == {"minimum": 1, "maximum": 2}


def test_external_spatial_connections_requires_distinct_length_two_witnesses():
    benchmark = _benchmark()
    nodes = [
        _candidate_node("center", canonical_class="check_valve"),
        _candidate_node("neighbour", canonical_class="three_way_valve"),
    ]
    question = _external_question(
        "spatial_connections",
        {"symbol_xx": 8, "symbol_yy": 9, "symbol_zz": 9},
    )
    one_edge = _candidate_graph(
        nodes, [_candidate_edge("one", "center", "neighbour")]
    )
    _assert_pending(benchmark.answer_external_question(question, one_edge), False)

    parallel_edges = _candidate_graph(
        nodes,
        [
            _candidate_edge("one", "center", "neighbour"),
            _candidate_edge("two", "neighbour", "center"),
        ],
    )
    _assert_pending(benchmark.answer_external_question(question, parallel_edges), True)


def test_external_spatial_connections_uses_the_center_class_and_two_neighbours():
    graph = _candidate_graph(
        [
            _candidate_node("wrong-center", canonical_class="gate_valve"),
            _candidate_node("center", canonical_class="check_valve"),
            _candidate_node("left", canonical_class="three_way_valve"),
            _candidate_node("right", canonical_class="reducer"),
        ],
        [
            _candidate_edge("wrong-left", "wrong-center", "left"),
            _candidate_edge("wrong-right", "wrong-center", "right"),
            _candidate_edge("known-left", "center", "left"),
            _candidate_edge("known-right", "right", "center"),
        ],
    )
    question = _external_question(
        "spatial_connections",
        {"symbol_xx": 8, "symbol_yy": 9, "symbol_zz": 20},
    )

    _assert_pending(_benchmark().answer_external_question(question, graph), True)


def test_unresolved_is_not_negative_truth():
    benchmark = _benchmark()
    boolean_question = _external_question(
        "spatial_connections",
        {"symbol_xx": 8, "symbol_yy": 9, "symbol_zz": 20},
    )
    nodes = [
        _candidate_node("center", canonical_class="check_valve"),
        _candidate_node("left", canonical_class="three_way_valve"),
        _candidate_node("right", canonical_class="reducer"),
    ]
    known_edge = _candidate_edge("known", "center", "left")
    possible_edge = _candidate_edge(
        "possible", "center", "right", resolution_status="unresolved"
    )
    possible = benchmark.answer_external_question(
        boolean_question, _candidate_graph(nodes, [known_edge, possible_edge])
    )
    assert possible.status == "unresolved"
    assert possible.predicted is None
    _assert_pending(
        benchmark.answer_external_question(
            boolean_question, _candidate_graph(nodes, [known_edge])
        ),
        False,
    )

    value_question = _external_question(
        "value_tag_reading", {"symbol_class": 31, "prefix": "STA"}
    )
    possible_value = benchmark.answer_external_question(
        value_question,
        _candidate_graph(
            [
                _candidate_node(
                    "possible-tag",
                    canonical_class="position_switch",
                    resolution_status="unresolved",
                )
            ]
        ),
    )
    assert possible_value.status == "unresolved"
    assert possible_value.predicted is None
    _assert_pending(
        benchmark.answer_external_question(value_question, _candidate_graph()), []
    )


def test_external_multiset_and_duplicate_questions(pidqa_root: Path):
    benchmark = _benchmark()
    private = benchmark.ExternalQuestion(
        category="value_tag_reading",
        sheet_id=7,
        csv_row_number=2,
        q_id=1,
        question="Which STA tags are shown?",
        query={"symbol_class": 31, "prefix": "STA"},
        ground_truth=["STA 9", "STA", "STA"],
        cypher="MATCH private truth",
    )
    graph = _candidate_graph(
        [
            _candidate_node(
                "one", canonical_class="position_switch", tags=("STA 9", "STA")
            ),
            _candidate_node("two", canonical_class="position_switch", tags=("STA",)),
        ]
    )
    outcome = benchmark.answer_external_question(private.public_payload(), graph)
    _assert_pending(outcome, ["STA", "STA", "STA 9"])
    assert outcome.with_expected(private.ground_truth, sorted_multiset=True).status == "correct"
    assert outcome.with_expected(["STA", "STA 9"], sorted_multiset=True).status == "incorrect"

    officials = [
        question
        for question in benchmark.load_external_questions(pidqa_root, {7})
        if question.category == "simple_counting"
    ][:2]
    assert officials[0].query == officials[1].query
    assert officials[0].q_id == officials[1].q_id
    outcomes = [
        benchmark.answer_external_question(question.public_payload(), _candidate_graph()).with_expected(
            question.ground_truth
        )
        for question in officials
    ]
    assert [outcome.status for outcome in outcomes] == ["correct", "correct"]
    assert [outcome.expected for outcome in outcomes] == [0, 0]
    assert outcomes[0] is not outcomes[1]


def test_external_blank_value_policy_is_applied_only_by_the_outer_comparator():
    benchmark = _benchmark()
    private = benchmark.ExternalQuestion(
        category="value_tag_reading",
        sheet_id=7,
        csv_row_number=3,
        q_id=2,
        question="Which GI tags are shown?",
        query={"symbol_class": 26, "prefix": "GI"},
        ground_truth=[],
        cypher="MATCH private blank truth",
        blank_value_policy=benchmark.BlankValuePolicy,
    )

    public = private.public_payload()
    outcome = benchmark.answer_external_question(public, _candidate_graph())

    assert "blank_value_policy" not in public.model_dump()
    _assert_pending(outcome, [])
    scored = outcome.with_expected(private.ground_truth, sorted_multiset=True)
    assert scored.status == "correct"
    assert scored.expected == []


def test_class_space_ambiguity_is_not_laundered():
    benchmark = _benchmark()
    coarse_graph = _candidate_graph(
        [_candidate_node("butterfly", canonical_class="butterfly_valve")]
    )
    for original_class in (5, 15):
        question = _external_question("simple_counting", {"symbol_class": original_class})
        outcome = benchmark.answer_external_question(question, coarse_graph)
        assert outcome.status == "unresolved"
        assert outcome.reason_code == "unresolved_count_members"
        assert outcome.predicted == {"minimum": 0, "maximum": 1}

    primary_graph = _candidate_graph(
        [
            _candidate_node(
                "primary",
                canonical_class="butterfly_valve",
                source_class_id=4,
                source_label="Butterfly_Valve",
            )
        ]
    )
    _assert_pending(
        benchmark.answer_external_question(
            _external_question("simple_counting", {"symbol_class": 5}), primary_graph
        ),
        1,
    )
    _assert_pending(
        benchmark.answer_external_question(
            _external_question("simple_counting", {"symbol_class": 15}), primary_graph
        ),
        0,
    )
    alternate_graph = _candidate_graph(
        [
            _candidate_node(
                "alternate",
                canonical_class="butterfly_valve",
                source_class_id=14,
                source_label="Butterfly_Valve_Alt",
            )
        ]
    )
    _assert_pending(
        benchmark.answer_external_question(
            _external_question("simple_counting", {"symbol_class": 15}), alternate_graph
        ),
        1,
    )


def test_conflicting_secondary_class_evidence_is_unresolved():
    graph = _candidate_graph(
        [
            _candidate_node(
                "conflict",
                canonical_class="butterfly_valve",
                source_class_id=4,
                source_label="Butterfly_Valve_Alt",
            )
        ]
    )
    for original_class in (5, 15):
        outcome = _benchmark().answer_external_question(
            _external_question("simple_counting", {"symbol_class": original_class}), graph
        )
        assert outcome.status == "unresolved"


@pytest.mark.parametrize(
    ("symbol_key", "canonical_class", "kind"),
    [
        ("check_valve", "check_valve", "valve"),
        ("dwg_gas_control_valve_6q1c15", "control_valve", "valve"),
        ("dwg_gas_vertical_diaphragm_valve", "diaphragm_valve", "valve"),
        ("dwg_gas_globe_valve", "globe_valve", "valve"),
        ("concentric_reducer", "reducer", "equipment"),
        ("spectacle_blind_open", "spectacle_blind", "equipment"),
        ("dwg_gas_angle_three_way_valve", "three_way_valve", "valve"),
    ],
)
def test_all_seven_exact_symbol_multi_mapping_classes_require_real_exact_evidence(
    symbol_key: str, canonical_class: str, kind: str
):
    benchmark = _benchmark()
    question = _synthetic_question(
        "symbol_count", {"kind": kind, "symbol_key": symbol_key}
    )
    coarse = _candidate_graph(
        [_candidate_node("coarse", canonical_class=canonical_class, kind=kind)]
    )
    assert benchmark.answer_synthetic_question(question, coarse).status == "unresolved"

    exact = _candidate_graph(
        [
            _candidate_node(
                "exact",
                canonical_class=canonical_class,
                exact_symbol_key=symbol_key,
                kind=kind,
            )
        ]
    )
    _assert_pending(benchmark.answer_synthetic_question(question, exact), 1)


def test_unique_canonical_class_can_answer_exact_symbol_count():
    question = _synthetic_question(
        "symbol_count", {"kind": "equipment", "symbol_key": "orifice_plate"}
    )
    graph = _candidate_graph(
        [_candidate_node("orifice", canonical_class="orifice", kind="equipment")]
    )

    _assert_pending(_benchmark().answer_synthetic_question(question, graph), 1)


def test_synthetic_symbol_count_unresolved_members_return_an_interval():
    question = _synthetic_question(
        "symbol_count", {"kind": "valve", "symbol_key": "gate_valve"}
    )
    graph = _candidate_graph(
        [
            _candidate_node(
                "known",
                canonical_class="gate_valve",
                exact_symbol_key="gate_valve",
            ),
            _candidate_node(
                "possible",
                canonical_class="gate_valve",
                resolution_status="unresolved",
            ),
        ]
    )

    outcome = _benchmark().answer_synthetic_question(question, graph)

    assert outcome.status == "unresolved"
    assert outcome.predicted == {"minimum": 1, "maximum": 2}


def test_synthetic_degree_counts_parallel_process_edges_only():
    question = _synthetic_question("degree", {"element_label": "P-101"})
    graph = _candidate_graph(
        [
            _candidate_node("a", tags=("P-101",), kind="equipment"),
            _candidate_node("b", tags=("B",), kind="equipment"),
            _candidate_node("c", tags=("C",), kind="equipment"),
        ],
        [
            _candidate_edge("one", "a", "b"),
            _candidate_edge("two", "b", "a"),
            _candidate_edge("three", "a", "c"),
            _candidate_edge("signal", "a", "c", edge_class="signal"),
        ],
    )

    _assert_pending(_benchmark().answer_synthetic_question(question, graph), 3)


def test_synthetic_degree_unresolved_incident_edges_return_an_interval():
    question = _synthetic_question("degree", {"element_label": "P-101"})
    graph = _candidate_graph(
        [
            _candidate_node("a", tags=("P-101",)),
            _candidate_node("b", tags=("B",)),
        ],
        [
            _candidate_edge("known", "a", "b"),
            _candidate_edge("possible", "a", "b", resolution_status="unresolved"),
        ],
    )

    outcome = _benchmark().answer_synthetic_question(question, graph)

    assert outcome.status == "unresolved"
    assert outcome.predicted == {"minimum": 1, "maximum": 2}


def test_synthetic_direct_connections_are_sorted_unique_visible_labels():
    question = _synthetic_question("direct_connections", {"element_label": "A"})
    graph = _candidate_graph(
        [
            _candidate_node("a", tags=("A",)),
            _candidate_node("b", tags=("B",)),
            _candidate_node("c", tags=("C",)),
        ],
        [
            _candidate_edge("one", "a", "b"),
            _candidate_edge("two", "b", "a"),
            _candidate_edge("three", "c", "a"),
        ],
    )

    _assert_pending(_benchmark().answer_synthetic_question(question, graph), ["B", "C"])


def test_synthetic_direct_connections_unresolved_peer_is_not_an_empty_list():
    question = _synthetic_question("direct_connections", {"element_label": "A"})
    graph = _candidate_graph(
        [
            _candidate_node("a", tags=("A",)),
            _candidate_node(
                "b", tags=("B",), resolution_status="unresolved"
            ),
        ],
        [_candidate_edge("possible", "a", "b", resolution_status="unresolved")],
    )

    outcome = _benchmark().answer_synthetic_question(question, graph)

    assert outcome.status == "unresolved"
    assert outcome.predicted is None


def test_synthetic_directed_path_returns_the_unique_shortest_ordered_labels():
    question = _synthetic_question(
        "directed_path", {"source_label": "IN", "target_label": "OUT"}
    )
    graph = _candidate_graph(
        [
            _candidate_node("in", tags=("IN",), kind="off_page_connector"),
            _candidate_node("a", tags=("A",)),
            _candidate_node("out", tags=("OUT",), kind="off_page_connector"),
        ],
        [
            _candidate_edge("one", "in", "a"),
            _candidate_edge("two", "out", "a", flow_direction="reverse"),
        ],
    )

    _assert_pending(
        _benchmark().answer_synthetic_question(question, graph), ["IN", "A", "OUT"]
    )


def test_synthetic_directed_path_rejects_multiple_or_unresolved_shortest_paths():
    benchmark = _benchmark()
    question = _synthetic_question(
        "directed_path", {"source_label": "IN", "target_label": "OUT"}
    )
    nodes = [
        _candidate_node("in", tags=("IN",)),
        _candidate_node("a", tags=("A",)),
        _candidate_node("b", tags=("B",)),
        _candidate_node("out", tags=("OUT",)),
    ]
    multiple = _candidate_graph(
        nodes,
        [
            _candidate_edge("in-a", "in", "a"),
            _candidate_edge("a-out", "a", "out"),
            _candidate_edge("in-b", "in", "b"),
            _candidate_edge("b-out", "b", "out"),
        ],
    )
    assert benchmark.answer_synthetic_question(question, multiple).status == "unresolved"

    shortcut = _candidate_graph(
        nodes,
        [
            _candidate_edge("in-a", "in", "a"),
            _candidate_edge("a-out", "a", "out"),
            _candidate_edge(
                "possible-shortcut", "in", "out", resolution_status="unresolved"
            ),
        ],
    )
    assert benchmark.answer_synthetic_question(question, shortcut).status == "unresolved"


def test_synthetic_object_value_reads_tag_and_multiline_name_by_public_reference():
    benchmark = _benchmark()
    graph = _candidate_graph(
        [_candidate_node("pump", tags=("P-101",), name="Feed\nPump", kind="equipment")]
    )
    tag = _synthetic_question(
        "object_value", {"field": "tag", "subject_name": "Feed\nPump"}
    )
    name = _synthetic_question(
        "object_value", {"field": "name", "subject_tag": "P-101"}
    )

    _assert_pending(benchmark.answer_synthetic_question(tag, graph), "P-101")
    _assert_pending(benchmark.answer_synthetic_question(name, graph), "Feed\nPump")


@pytest.mark.parametrize(
    ("field", "expected"),
    [
        ("line_number", "L-100"),
        ("nominal_diameter", "DN50"),
        ("medium", "cooling_air"),
    ],
)
def test_synthetic_line_value_reads_the_only_ordered_public_edge(field: str, expected: str):
    question = _synthetic_question(
        "line_value", {"field": field, "source_label": "A", "target_label": "B"}
    )
    graph = _candidate_graph(
        [
            _candidate_node("a", tags=("A",)),
            _candidate_node("b", tags=("B",)),
        ],
        [
            _candidate_edge(
                "line",
                "a",
                "b",
                line_number="L-100",
                nominal_diameter="DN50",
                medium="cooling_air",
            )
        ],
    )

    _assert_pending(_benchmark().answer_synthetic_question(question, graph), expected)


@pytest.mark.parametrize("direction", ["forward", "reverse"])
def test_synthetic_flow_direction_uses_declared_direction(direction: str):
    question = _synthetic_question(
        "flow_direction", {"source_label": "A", "target_label": "B"}
    )
    graph = _candidate_graph(
        [
            _candidate_node("a", tags=("A",)),
            _candidate_node("b", tags=("B",)),
        ],
        [_candidate_edge("line", "a", "b", flow_direction=direction)],
    )

    _assert_pending(_benchmark().answer_synthetic_question(question, graph), direction)


def test_synthetic_parallel_public_edges_fail_closed_for_line_queries():
    benchmark = _benchmark()
    graph = _candidate_graph(
        [
            _candidate_node("a", tags=("A",)),
            _candidate_node("b", tags=("B",)),
        ],
        [
            _candidate_edge("one", "a", "b", line_number="L-1"),
            _candidate_edge("two", "a", "b", line_number="L-1"),
        ],
    )
    line = _synthetic_question(
        "line_value",
        {"field": "line_number", "source_label": "A", "target_label": "B"},
    )
    flow = _synthetic_question(
        "flow_direction", {"source_label": "A", "target_label": "B"}
    )

    assert benchmark.answer_synthetic_question(line, graph).status == "unresolved"
    assert benchmark.answer_synthetic_question(flow, graph).status == "unresolved"


def test_ambiguous_visible_labels_and_unresolved_references_fail_closed():
    benchmark = _benchmark()
    degree = _synthetic_question("degree", {"element_label": "P-101"})
    ambiguous = _candidate_graph(
        [
            _candidate_node("one", tags=("P-101",)),
            _candidate_node("two", tags=("P-101",)),
        ]
    )
    assert benchmark.answer_synthetic_question(degree, ambiguous).status == "unresolved"

    unresolved = _candidate_graph(
        [_candidate_node("one", tags=("P-101",), resolution_status="unresolved")]
    )
    assert benchmark.answer_synthetic_question(degree, unresolved).status == "unresolved"

    missing = benchmark.answer_synthetic_question(degree, _candidate_graph())
    assert missing.status == "unanswered"
    assert missing.predicted is None
    assert missing.expected is None


@pytest.mark.parametrize(
    "question",
    [
        _external_question("simple_counting", {"symbol_class": 0}),
        _synthetic_question("unknown_subject", {"element_label": "A"}),
        _synthetic_question("object_value", {"field": "secret", "subject_tag": "A"}),
        _synthetic_question(
            "line_value", {"field": "secret", "source_label": "A", "target_label": "B"}
        ),
        _synthetic_question("degree", {"element_label": "A"}, answer_kind="text"),
    ],
)
def test_unsupported_queries_fail_closed(question):
    answerer = (
        _benchmark().answer_external_question
        if isinstance(question, _benchmark().PublicExternalQuestion)
        else _benchmark().answer_synthetic_question
    )

    outcome = answerer(question, _candidate_graph())

    assert outcome.status == "unsupported"
    assert outcome.predicted is None
    assert outcome.expected is None


def test_answerers_have_only_public_inputs_and_make_no_runtime_imports_or_reads():
    benchmark = _benchmark()
    import inspect
    import subprocess
    import sys

    for answerer in (benchmark.answer_external_question, benchmark.answer_synthetic_question):
        assert list(inspect.signature(answerer).parameters) == ["question", "graph"]

    program = r'''
import json
import sys
from agentcad import pidqa_reading_benchmark as b

node_a = b.CandidateNode(
    candidate_id="candidate-a",
    canonical_class="gate_valve",
    exact_symbol_key="gate_valve",
    kind="valve",
    tags=("A",),
    name="Alpha",
    resolution_status="resolved",
)
node_b = b.CandidateNode(
    candidate_id="el_private_source_identity",
    canonical_class="globe_valve",
    exact_symbol_key="globe_valve",
    kind="valve",
    tags=("B",),
    name="Beta",
    resolution_status="resolved",
)
edge = b.CandidateEdge(
    candidate_id="candidate-edge",
    source_candidate_id="candidate-a",
    target_candidate_id="el_private_source_identity",
    edge_class="process",
    resolution_status="resolved",
    flow_direction="forward",
    line_number="L-1",
)
graph = b.CandidateGraph(nodes=(node_a, node_b), edges=(edge,))

def external(category, query):
    return b.PublicExternalQuestion(
        category=category,
        sheet_id=7,
        csv_row_number=2,
        q_id=1,
        question="public",
        query=query,
    )

def synthetic(subject, answer_kind, category, **query):
    return b.PublicQuestion(
        sample_key="synthetic:s:clean150",
        output_name="s-clean150",
        source_sample_id="s",
        variant="clean150",
        question_index=0,
        question_id="public-" + subject,
        category=category,
        prompt="public",
        answer_kind=answer_kind,
        query={"subject": subject, **query},
    )

calls = [
    (b.answer_external_question, external("simple_counting", {"symbol_class": 1})),
    (b.answer_external_question, external("spatial_counting", {"symbol_xx": 1, "symbol_yy": 2})),
    (b.answer_external_question, external("spatial_connections", {"symbol_xx": 1, "symbol_yy": 2, "symbol_zz": 3})),
    (b.answer_external_question, external("value_tag_reading", {"symbol_class": 1, "prefix": "A"})),
    (b.answer_synthetic_question, synthetic("symbol_count", "integer", "simple_counting", kind="valve", symbol_key="gate_valve")),
    (b.answer_synthetic_question, synthetic("degree", "integer", "spatial_counting", element_label="A")),
    (b.answer_synthetic_question, synthetic("direct_connections", "string_list", "spatial_connections", element_label="A")),
    (b.answer_synthetic_question, synthetic("directed_path", "string_list", "spatial_connections", source_label="A", target_label="B")),
    (b.answer_synthetic_question, synthetic("object_value", "text", "value_tag_reading", field="tag", subject_name="Alpha")),
    (b.answer_synthetic_question, synthetic("line_value", "text", "value_tag_reading", field="line_number", source_label="A", target_label="B")),
    (b.answer_synthetic_question, synthetic("flow_direction", "text", "value_tag_reading", source_label="A", target_label="B")),
    (b.answer_synthetic_question, synthetic("degree", "integer", "spatial_counting", element_id="el_private_source_identity")),
]

def guard(event, args):
    if event in {"open", "import"}:
        raise RuntimeError("forbidden answerer side effect: " + event)

sys.addaudithook(guard)
statuses = [answerer(question, graph).status for answerer, question in calls]
print(json.dumps(statuses))
'''
    completed = subprocess.run(
        [sys.executable, "-c", program],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    statuses = json.loads(completed.stdout)
    assert len(statuses) == 12
    assert statuses[-1] == "unsupported"
