from __future__ import annotations

from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from agentcad.exporting import ExportBounds, element_bounds
from agentcad.models import ConnectorElement, Document, Point, SymbolElement, TextElement
from agentcad.multimodal_pid_corpus import (
    bind_annotation_source,
    degrade_raster,
    materialize_scenario,
    render_annotation_bundle,
    render_overlay,
    render_vector_and_qa,
    scenario_for_index,
    semantic_digest,
)
from agentcad.pidqa_verifier import generate_pidqa_quiz
from agentcad.service import DocumentService
from agentcad.store import SQLiteDocumentStore
from agentcad.symbols import SymbolRegistry

EXPECTED_FAMILIES = {
    "simple_process": "train",
    "parallel_pumps": "train",
    "control_valve_bypass": "train",
    "recycle_branch": "train",
    "coverage_train": "train",
    "instrumented_vessel": "val",
    "heat_exchanger_utility": "val",
    "coverage_val": "val",
    "multi_sheet_opc": "test",
    "coverage_test": "test",
}


def test_500_scenarios_have_exclusive_interleaved_families_and_deterministic_specs() -> None:
    scenarios = [scenario_for_index(index, registry=SymbolRegistry()) for index in range(1, 501)]

    assert Counter(scenario.split for scenario in scenarios) == {"train": 250, "val": 150, "test": 100}
    assert Counter(scenario.family for scenario in scenarios) == {
        family: 50 for family in EXPECTED_FAMILIES
    }
    assert {scenario.family for scenario in scenarios[:20]} == set(EXPECTED_FAMILIES)
    assert {scenario.split for scenario in scenarios[:20]} == {"train", "val", "test"}
    for index, scenario in enumerate(scenarios, 1):
        assert scenario.sample_id == f"mm_{index:04d}"
        assert scenario.document_id == f"doc_mm_{index:04d}"
        assert EXPECTED_FAMILIES[scenario.family] == scenario.split
        assert 5 <= len(scenario.spec.entities) <= 40
        assert scenario_for_index(index, registry=SymbolRegistry()).spec.model_dump_json() == scenario.spec.model_dump_json()
        tags = [entity.tag for entity in scenario.spec.entities]
        assert len(tags) == len(set(tags))


def test_all_visible_symbols_are_assigned_without_hard_wiring_zero_port_accessories() -> None:
    registry = SymbolRegistry()
    scenarios = [scenario_for_index(index, registry=registry) for index in range(1, 501)]
    covered = {entity.symbol_key for scenario in scenarios for entity in scenario.spec.entities}

    assert covered == {definition.key for definition in registry.list()}

    for scenario in scenarios:
        connected = {
            endpoint
            for connection in scenario.spec.connections
            for endpoint in (connection.source_engineering_id, connection.target_engineering_id)
        }
        for definition in registry.list():
            if definition.ports:
                continue
            auxiliary = next(
                (entity for entity in scenario.spec.entities if entity.symbol_key == definition.key),
                None,
            )
            if auxiliary is not None:
                assert auxiliary.engineering_id not in connected
                assert auxiliary.kind == "equipment"


def test_coverage_galleries_never_create_unbound_off_page_connectors() -> None:
    registry = SymbolRegistry()
    for index in range(1, 501):
        scenario = scenario_for_index(index, registry=registry)
        if scenario.family.startswith("coverage_"):
            assert all(
                not entity.symbol_key.startswith("off_page_connector_")
                for entity in scenario.spec.entities
            ), scenario.sample_id


def test_gallery_entities_have_legal_connections_and_only_instruments_have_measurements(tmp_path) -> None:
    service = _service(tmp_path)
    for index in (5, 15, 25):
        scenario = scenario_for_index(index, registry=service.symbols)
        document, graph = materialize_scenario(scenario, service)[:2]
        objects = {obj.declared_id: obj for obj in graph.objects if obj.kind != "annotation"}
        for entity in scenario.spec.entities:
            if entity.kind != "instrument":
                assert not entity.measurement and not entity.instrument_type, entity.engineering_id
            definition = service.symbols.get(entity.symbol_key)
            if any(port.direction != "none" for port in definition.ports):
                assert objects[entity.engineering_id].connection_count > 0, (
                    scenario.sample_id,
                    entity.engineering_id,
                )
        assert {obj.symbol_key for obj in graph.objects if obj.symbol_key} >= {
            entity.symbol_key for entity in scenario.spec.entities
        }


def test_gallery_temperature_transmitter_keeps_its_actual_symbol_key(tmp_path) -> None:
    service = _service(tmp_path)
    scenario = next(
        scenario_for_index(index, registry=service.symbols)
        for index in range(1, 501)
        if any(
            entity.symbol_key == "temperature_transmitter"
            for entity in scenario_for_index(index, registry=service.symbols).spec.entities
        )
    )
    document, graph = materialize_scenario(scenario, service)[:2]

    assert "temperature_transmitter" in {obj.symbol_key for obj in graph.objects}
    assert any(element.symbol_key == "temperature_transmitter" for element in document.elements)


def _service(tmp_path: Path) -> DocumentService:
    return DocumentService(SQLiteDocumentStore(tmp_path / "corpus.db"), SymbolRegistry())


def test_first_twenty_materialize_real_documents_qa_and_unique_semantic_digests(tmp_path) -> None:
    service = _service(tmp_path)
    digests = set()
    for index in range(1, 21):
        scenario = scenario_for_index(index, registry=service.symbols)
        bundle = materialize_scenario(scenario, service)
        document, graph, spec, split, family, _ = bundle
        assert document.id == scenario.document_id
        assert document.revision >= 1
        assert split == scenario.split
        assert family == scenario.family
        assert 5 <= len(spec.entities) <= 40
        assert graph.document_id == document.id
        quiz = generate_pidqa_quiz(document, graph)
        assert 30 <= len(quiz.questions[:50]) <= 50
        digests.add(semantic_digest(document, service.symbols))
    assert len(digests) == 20


def test_any_minimum_augmentation_has_real_connections_in_the_engineering_graph(tmp_path) -> None:
    service = _service(tmp_path)
    for index in range(1, 21):
        scenario = scenario_for_index(index, registry=service.symbols)
        document, graph = materialize_scenario(scenario, service)[:2]
        auxiliary = [
            obj
            for obj in graph.objects
            if obj.declared_id.startswith("el_aux_")
        ]
        assert all(obj.connection_count > 0 for obj in auxiliary), (
            scenario.sample_id,
            [(obj.declared_id, obj.connection_count) for obj in auxiliary],
        )


def test_natural_instruments_stay_inside_canvas_without_symbol_overlap(tmp_path) -> None:
    service = _service(tmp_path)
    document = materialize_scenario(scenario_for_index(1, registry=service.symbols), service)[0]
    instruments = [
        element
        for element in document.elements
        if element.type == "symbol" and service.symbols.get(element.symbol_key).category == "仪表"
    ]
    bounds = [(element.id, element_bounds(element, service.symbols)) for element in instruments]

    assert bounds
    for element_id, box in bounds:
        assert box.x >= 0 and box.y >= 0, element_id
        assert box.x + box.width <= document.canvas.width, element_id
        assert box.y + box.height <= document.canvas.height, element_id
    for index, (left_id, left) in enumerate(bounds):
        for right_id, right in bounds[index + 1 :]:
            separated = (
                left.x + left.width <= right.x
                or right.x + right.width <= left.x
                or left.y + left.height <= right.y
                or right.y + right.height <= left.y
            )
            assert separated, (left_id, right_id)


def test_heat_exchanger_outlet_instrument_uses_process_outlet(tmp_path) -> None:
    service = _service(tmp_path)
    document = materialize_scenario(scenario_for_index(7, registry=service.symbols), service)[0]
    instrument = next(
        element
        for element in document.elements
        if element.type == "symbol" and element.symbol_key == "temperature_indicator"
    )

    assert instrument.metadata["main_connector_id"] == "el_connector_cn_process_out"


def test_heat_exchanger_instrument_does_not_overlap_opc(tmp_path) -> None:
    service = _service(tmp_path)
    document = materialize_scenario(scenario_for_index(7, registry=service.symbols), service)[0]
    instrument = next(
        element
        for element in document.elements
        if element.type == "symbol" and element.symbol_key == "temperature_indicator"
    )
    instrument_box = element_bounds(instrument, service.symbols)

    for other in document.elements:
        if other.type != "symbol" or not other.symbol_key.startswith("off_page_connector_"):
            continue
        other_box = element_bounds(other, service.symbols)
        separated = (
            instrument_box.x + instrument_box.width <= other_box.x
            or other_box.x + other_box.width <= instrument_box.x
            or instrument_box.y + instrument_box.height <= other_box.y
            or other_box.y + other_box.height <= instrument_box.y
        )
        assert separated, other.id


def test_vessel_instrument_label_does_not_overlap_safety_valve_annotation(tmp_path) -> None:
    from agentcad.annotation_layout import measure_annotation_quality

    service = _service(tmp_path)
    document = materialize_scenario(scenario_for_index(6, registry=service.symbols), service)[0]

    assert measure_annotation_quality(document, service.symbols).text_text_overlaps == 0


def test_recycle_instrument_labels_are_non_overlapping_and_match_spec(tmp_path) -> None:
    service = _service(tmp_path)
    bundle = materialize_scenario(scenario_for_index(4, registry=service.symbols), service)
    document, graph, spec = bundle[:3]
    annotations = render_annotation_bundle(
        document,
        service.symbols,
        view_box=ExportBounds(0, 0, document.canvas.width, document.canvas.height),
        image_width=round(document.canvas.width),
        image_height=round(document.canvas.height),
    )
    pressure_ids = {
        entity.engineering_id
        for entity in spec.entities
        if entity.symbol_key == "pressure_indicator"
    }
    labels = [
        row
        for row in annotations.ocr
        if row["kind"] == "symbol_label" and row["parent_element_id"] in pressure_ids
    ]

    assert len(labels) == 2
    assert {row["text"] for row in labels} == {
        entity.tag for entity in spec.entities if entity.symbol_key == "pressure_indicator"
    }
    assert {obj.tag for obj in graph.objects if obj.symbol_key == "pressure_indicator"} == {
        row["text"] for row in labels
    }
    left, right = sorted(labels, key=lambda row: row["bbox"][0])
    assert left["bbox"][0] + left["bbox"][2] <= right["bbox"][0]


def test_multi_sheet_opc_has_real_process_boundaries_and_distinct_parallel_topology(tmp_path) -> None:
    service = _service(tmp_path)
    multi_scenario = scenario_for_index(9, registry=service.symbols)
    heat_scenario = scenario_for_index(7, registry=service.symbols)
    document = materialize_scenario(multi_scenario, service)[0]
    symbols = {
        element.id: element
        for element in document.elements
        if element.type == "symbol"
    }

    assert multi_scenario.spec.model_dump_json() != heat_scenario.spec.model_dump_json()
    assert sum(entity.symbol_key == "centrifugal_pump" for entity in multi_scenario.spec.entities) == 2
    for engineering_id, expected_key in (("el_source", "off_page_connector_in"), ("el_target", "off_page_connector_out")):
        element = symbols[f"el_symbol_{engineering_id}"]
        assert element.symbol_key == expected_key
        peer = service.get_document(element.properties["target_document_id"])
        reciprocal = next(
            item
            for item in peer.elements
            if item.type == "symbol"
            and item.properties["connection_id"] == element.properties["connection_id"]
        )
        assert reciprocal.properties["target_document_id"] == document.id
        assert reciprocal.symbol_key != element.symbol_key


def test_opc_samples_have_real_reciprocal_peers_and_instruments_have_real_taps(tmp_path) -> None:
    service = _service(tmp_path)
    saw_flow_instrument = False
    flow_index = next(
        index
        for index in range(1, 501)
        if any(
            entity.symbol_key == "flow_indicator"
            for entity in scenario_for_index(index, registry=service.symbols).spec.entities
        )
    )
    for index in (6, 7, 9, 11, 16, 17, 19, 28, flow_index):
        scenario = scenario_for_index(index, registry=service.symbols)
        bundle = materialize_scenario(scenario, service)
        document = bundle[0]
        symbols = {element.id: element for element in document.elements if element.type == "symbol"}
        for element in symbols.values():
            if element.symbol_key.startswith("off_page_connector_"):
                target_id = element.properties.get("target_document_id")
                connection_id = element.properties.get("connection_id")
                assert target_id
                assert connection_id
                peer = service.get_document(target_id)
                reciprocal = next(
                    item for item in peer.elements
                    if item.type == "symbol" and item.properties.get("connection_id") == connection_id
                )
                assert reciprocal.properties["target_document_id"] == document.id
                assert reciprocal.symbol_key != element.symbol_key
        for connector in document.elements:
            if connector.type != "connector":
                continue
            if connector.target and connector.target.element_id in symbols:
                target = symbols[connector.target.element_id]
                if target.symbol_key == "flow_indicator":
                    saw_flow_instrument = True
                    assert connector.target.port_id == "process"
                    assert connector.source is not None
    assert saw_flow_instrument


def test_materialization_is_isolated_and_replays_with_identical_document_content(tmp_path) -> None:
    first_service = _service(tmp_path / "first")
    second_service = _service(tmp_path / "second")
    scenario = scenario_for_index(1, registry=SymbolRegistry())
    first = materialize_scenario(scenario, first_service)[0]
    second = materialize_scenario(scenario, second_service)[0]

    assert semantic_digest(first, first_service.symbols) == semantic_digest(second, second_service.symbols)
    assert first.model_dump(mode="json", exclude={"created_at", "updated_at"}) == second.model_dump(
        mode="json", exclude={"created_at", "updated_at"}
    )
    assert all("pid-agent.db" not in str(path) for path in (tmp_path / "first", tmp_path / "second"))


def _geometry_document() -> Document:
    return Document(
        id="doc_geometry",
        canvas={"width": 200, "height": 100},
        elements=[
            SymbolElement(
                id="valve",
                symbol_key="gate_valve",
                position=Point(x=20, y=20),
                width=60,
                height=40,
                label="X",
            ),
            ConnectorElement(id="pipe", points=[Point(x=80, y=40), Point(x=160, y=40)]),
            TextElement(id="note", position=Point(x=100, y=80), text="HI", font_size=10),
        ],
    )


def test_vector_and_qa_come_from_real_exporters(tmp_path) -> None:
    service = _service(tmp_path)
    bundle = materialize_scenario(scenario_for_index(1, registry=service.symbols), service)
    document, graph = bundle[:2]

    vector = render_vector_and_qa(document, graph, service.symbols)

    assert vector.svg.startswith(b"<?xml")
    assert "PlantModel" in vector.dexpi.decode("utf-8")
    assert "SECTION" in vector.dxf.decode("utf-8")
    assert 30 <= len(vector.qa["questions"]) <= 50
    assert vector.qa["document_id"] == document.id
    assert vector.qa_digest == vector.qa["quiz_digest"]


def test_qa_payload_roundtrips_and_digest_covers_the_delimited_question_set(tmp_path) -> None:
    from agentcad.pidqa_verifier import PIDQA_SCHEMA, PIDQA_VERSION, PidqaQuiz, _digest

    service = _service(tmp_path)
    bundle = materialize_scenario(scenario_for_index(4, registry=service.symbols), service)
    vector = render_vector_and_qa(bundle.document, bundle.graph, service.symbols)

    quiz = PidqaQuiz.model_validate(vector.qa)
    payload = {
        "schema": PIDQA_SCHEMA,
        "version": PIDQA_VERSION,
        "document_id": bundle.document.id,
        "revision": bundle.document.revision,
        "questions": [question.model_dump(mode="json") for question in quiz.questions],
    }
    assert vector.qa["schema"] == PIDQA_SCHEMA
    assert vector.qa_digest == quiz.quiz_digest == _digest(payload)
    assert len(quiz.questions) == 50
    assert {question.category for question in quiz.questions} == {
        "simple_counting",
        "spatial_counting",
        "spatial_connections",
        "value_tag_reading",
    }


def test_annotations_use_hand_computed_document_to_pixel_transforms() -> None:
    document = _geometry_document()
    registry = SymbolRegistry()

    bundle = render_annotation_bundle(
        document,
        registry,
        view_box=ExportBounds(0, 0, 200, 100),
        image_width=400,
        image_height=200,
    )

    assert min(bundle.yolo_classes) == 0
    assert max(bundle.yolo_classes) == len(registry.list()) - 1
    assert set(bundle.yolo_classes) == set(range(len(registry.list())))
    assert set(bundle.yolo_classes.values()) == {symbol.key for symbol in registry.list()}
    assert bundle.coco["images"][0]["file_name"] == "raster/clean150.png"
    gate_class = next(key for key, value in bundle.yolo_classes.items() if value == "gate_valve")
    row = next(row for row in bundle.yolo if row["class_id"] == gate_class and row["element_id"] == "valve")
    assert row["x_center"] == 0.25
    assert row["y_center"] == 0.484
    assert row["width"] == 0.3
    assert row["height"] == 0.568
    coco = next(item for item in bundle.coco["annotations"] if item["element_id"] == "valve")
    assert coco["category_id"] == gate_class + 1
    assert coco["bbox"] == [40.0, 40.0, 120.0, 113.6]
    assert {(item["port_id"], item["x"], item["y"]) for item in bundle.ports} == {
        ("in", 40.0, 88.0),
        ("out", 160.0, 88.0),
    }
    assert bundle.routes[0]["points"] == [[160.0, 80.0], [320.0, 80.0]]
    ocr = {item["text"]: item for item in bundle.ocr}
    assert ocr["HI"]["bbox"] == [200.0, 140.0, 24.0, 26.0]
    assert ocr["X"]["bbox"] == pytest.approx([90.4, 126.4, 19.2, 24.96])
    assert bundle.width == 400
    assert bundle.height == 200


def test_rotation_transforms_image_annotations_ports_and_routes_together() -> None:
    document = _geometry_document()
    annotations = render_annotation_bundle(
        document,
        SymbolRegistry(),
        view_box=ExportBounds(0, 0, 200, 100),
        image_width=400,
        image_height=200,
    )

    from agentcad.svg import render_png
    png = render_png(document, SymbolRegistry(), output_width=400, output_height=200, bounds=ExportBounds(0, 0, 200, 100))
    annotations = bind_annotation_source(annotations, png)
    variant = degrade_raster(
        png,
        annotations,
        variant="rotate",
        seed=1,
        angle_degrees=90,
    )

    assert (variant.width, variant.height) == (200, 400)
    assert variant.annotations.coco["images"][0]["file_name"] == "raster/rotate.png"
    coco = next(item for item in variant.annotations.coco["annotations"] if item["element_id"] == "valve")
    assert coco["bbox"] == pytest.approx([40.0, 240.0, 113.6, 120.0])
    coordinates = sorted((item["port_id"], item["x"], item["y"]) for item in variant.annotations.ports)
    assert [item[0] for item in coordinates] == ["in", "out"]
    for (_, x, y), (_, expected_x, expected_y) in zip(coordinates, (("in", 88.0, 360.0), ("out", 88.0, 240.0)), strict=True):
        assert x == pytest.approx(expected_x)
        assert y == pytest.approx(expected_y)
    assert variant.annotations.routes[0]["points"] == [[80.0, 240.0], [80.0, 80.0]]


def test_degradation_is_deterministic_real_and_nonblank() -> None:
    document = _geometry_document()
    annotations = render_annotation_bundle(
        document,
        SymbolRegistry(),
        view_box=ExportBounds(0, 0, 200, 100),
        image_width=400,
        image_height=200,
    )
    from agentcad.svg import render_png
    png = render_png(document, SymbolRegistry(), output_width=400, output_height=200, bounds=ExportBounds(0, 0, 200, 100))
    annotations = bind_annotation_source(annotations, png)

    for variant_name in ("clean150", "clean200", "rotate", "gaussian", "salt_pepper", "jpeg", "monochrome", "linewidth_paper"):
        first = degrade_raster(png, annotations, variant=variant_name, seed=42)
        second = degrade_raster(png, annotations, variant=variant_name, seed=42)
        assert first.png_bytes == second.png_bytes
        assert len(first.png_bytes) > 100
        assert first.annotations.width == first.width
        assert first.annotations.height == first.height
        assert len(first.annotations.ocr) == len(annotations.ocr)
        for row in first.annotations.coco["annotations"]:
            x, y, width, height = row["bbox"]
            assert x >= 0 and y >= 0
            assert x + width <= first.width
            assert y + height <= first.height
        overlay = render_overlay(first.png_bytes, first.annotations)
        assert overlay != first.png_bytes


def test_annotation_dimension_mismatch_is_refused() -> None:
    document = _geometry_document()
    annotations = render_annotation_bundle(
        document,
        SymbolRegistry(),
        view_box=ExportBounds(0, 0, 200, 100),
        image_width=400,
        image_height=200,
    )
    from agentcad.svg import render_png
    png = render_png(document, SymbolRegistry(), output_width=400, output_height=200, bounds=ExportBounds(0, 0, 200, 100))
    annotations = bind_annotation_source(annotations, png)
    mismatched = replace(annotations, width=100, height=100)
    with pytest.raises(ValueError, match="dimension"):
        degrade_raster(png, mismatched, variant="rotate", seed=1, angle_degrees=90)


def test_degradation_rejects_unbound_stale_or_cropped_source_png() -> None:
    from io import BytesIO

    from PIL import Image

    from agentcad.svg import render_png

    document = _geometry_document()
    annotations = render_annotation_bundle(
        document,
        SymbolRegistry(),
        view_box=ExportBounds(0, 0, 200, 100),
        image_width=400,
        image_height=200,
    )
    png = render_png(document, SymbolRegistry(), output_width=400, output_height=200, bounds=ExportBounds(0, 0, 200, 100))
    with pytest.raises(ValueError, match="source binding"):
        degrade_raster(png, annotations, variant="gaussian", seed=1)
    bound = bind_annotation_source(annotations, png)
    with Image.new("RGBA", (400, 200), (0, 0, 0, 255)) as black:
        payload = BytesIO()
        black.save(payload, format="PNG")
    with pytest.raises(ValueError, match="source PNG digest mismatch"):
        degrade_raster(payload.getvalue(), bound, variant="gaussian", seed=1)
    with Image.open(BytesIO(png)) as source:
        cropped = source.crop((0, 0, 100, 100)).resize((400, 200))
        payload = BytesIO()
        cropped.save(payload, format="PNG")
    with pytest.raises(ValueError, match="source PNG digest mismatch"):
        degrade_raster(payload.getvalue(), bound, variant="gaussian", seed=1)


CORPUS_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "generate_multimodal_pid_corpus.py"


def _load_corpus_script():
    import importlib.util
    import sys
    spec = importlib.util.spec_from_file_location("generate_multimodal_pid_corpus", CORPUS_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_clean_dimensions_use_the_requested_dpi_without_collapsing() -> None:
    module = _load_corpus_script()

    assert module._dimensions(2000, 1000, 150) == (3125, 1562)
    assert module._dimensions(2000, 1000, 200) == (4167, 2083)


def test_seed_changes_gallery_scenarios_deterministically() -> None:
    registry = SymbolRegistry()
    first = scenario_for_index(5, registry=registry, seed=1)
    second = scenario_for_index(5, registry=registry, seed=2)

    assert first.spec.model_dump_json() != second.spec.model_dump_json()
    assert scenario_for_index(5, registry=registry, seed=1).spec.model_dump_json() == first.spec.model_dump_json()
    assert scenario_for_index(5, registry=registry, seed=2).spec.model_dump_json() == second.spec.model_dump_json()


def test_two_sample_package_is_complete_and_byte_reproducible(tmp_path) -> None:
    module = _load_corpus_script()
    first_out = tmp_path / "first"
    second_out = tmp_path / "second"

    first = module.generate_corpus(count=2, out=first_out, seed=42)
    second = module.generate_corpus(count=2, out=second_out, seed=42)

    assert first.sample_count == second.sample_count == 2
    assert first.alignment_failures == second.alignment_failures == 0
    assert (first_out / "manifest.json").read_bytes() == (second_out / "manifest.json").read_bytes()
    assert first.manifest_sha256 == second.manifest_sha256
    manifest = __import__("json").loads((first_out / "manifest.json").read_text())
    assert "created_at" not in manifest
    assert "generated_at" not in manifest
    assert manifest["seed"] == 42
    assert len(manifest["samples"]) == 2
    for sample in manifest["samples"]:
        root = first_out / sample["sample_id"]
        for directory in ("semantic", "vector", "raster", "annotations", "qa"):
            assert (root / directory).is_dir()
        for name in ("spec.json", "graph.json"):
            assert (root / "semantic" / name).is_file()
        for name in ("drawing.svg", "drawing.dxf", "drawing.dexpi.xml"):
            assert (root / "vector" / name).is_file()
        for name in ("clean150", "clean200", "rotate", "gaussian", "salt_pepper", "jpeg", "monochrome", "linewidth_paper"):
            assert (root / "raster" / f"{name}.png").is_file()
        for name in ("yolo.txt", "yolo_classes.json", "coco.json", "ports.json", "routes.json", "ocr.json", "edges.json", "transform.json", "overlay.png", "overlay-rotate.png"):
            assert (root / "annotations" / name).is_file()
        questions = __import__("json").loads((root / "qa" / "questions.json").read_text())
        assert 30 <= len(questions["questions"]) <= 50
        for record in sample["files"]:
            path = root / record["path"]
            assert path.is_file()
            import hashlib
            assert hashlib.sha256(path.read_bytes()).hexdigest() == record["sha256"]
            assert path.stat().st_size == record["bytes"]


def test_sample_semantics_and_coverage_come_from_the_final_document(tmp_path) -> None:
    module = _load_corpus_script()
    registry = SymbolRegistry()
    index = next(
        index
        for index in range(1, 501)
        if any(
            entity.symbol_key == "temperature_transmitter"
            for entity in scenario_for_index(index, registry=registry).spec.entities
        )
    )

    files, manifest, _ = module._sample_files(index, registry)
    semantic = __import__("json").loads(files["semantic/spec.json"])
    final_document = Document.model_validate(semantic["document"])

    assert semantic["schema"] == "pid-agent.multimodal-semantic/2"
    assert semantic["intent_spec"]["schema_version"] == "m7-diagram-spec/3"
    assert "temperature_transmitter" in manifest["symbol_keys"]
    assert manifest["symbol_keys"] == sorted(
        {element.symbol_key for element in final_document.elements if element.type == "symbol"}
    )
    assert "created_at" not in semantic["document"]
    assert "updated_at" not in semantic["document"]
    assert "semantic/document.json" in files
    assert "semantic/intent_spec.json" in files


def test_normalized_duplicate_documents_across_splits_are_refused(tmp_path) -> None:
    module = _load_corpus_script()
    original = module.scenario_for_index

    def duplicated(index, *, registry, seed=20261210):
        scenario = original(1, registry=registry)
        if index == 1:
            return scenario
        return scenario._replace(
            sample_id="mm_0002",
            document_id="doc_mm_0002",
            split="val",
            family="instrumented_vessel",
        )

    module.scenario_for_index = duplicated
    with pytest.raises(ValueError, match="duplicate normalized content"):
        module.generate_corpus(count=2, out=tmp_path / "duplicates", seed=42)


def test_output_non_clobber_and_failure_preserves_existing_directory(tmp_path) -> None:
    module = _load_corpus_script()
    out = tmp_path / "corpus"
    out.mkdir()
    marker = out / "keep.txt"
    marker.write_text("original")
    with pytest.raises(FileExistsError):
        module.generate_corpus(count=2, out=out, seed=42)
    assert marker.read_text() == "original"

    original = module.render_vector_and_qa
    def broken(*args, **kwargs):
        raise RuntimeError("injected export failure")
    module.render_vector_and_qa = broken
    with pytest.raises(RuntimeError, match="injected export failure"):
        module.generate_corpus(count=2, out=out, seed=42, overwrite=True)
    assert marker.read_text() == "original"
    module.render_vector_and_qa = original


def test_interrupted_directory_commit_recovers_and_success_retains_backup(tmp_path) -> None:
    module = _load_corpus_script()
    out = tmp_path / "corpus"
    out.mkdir()
    (out / "old.txt").write_text("old")
    staging = tmp_path / "staging"
    staging.mkdir()
    (staging / "new.txt").write_text("new")
    original_replace = module.os.replace

    def interrupted(source, destination):
        if Path(destination) == out and Path(source) != out:
            raise KeyboardInterrupt
        return original_replace(source, destination)

    module.os.replace = interrupted
    with pytest.raises(KeyboardInterrupt):
        module._install_staging_directory(staging, out)
    assert not out.exists()
    module.os.replace = original_replace

    module._recover_interrupted_commit(out)
    assert (out / "old.txt").read_text() == "old"
    second = tmp_path / "staging-second"
    second.mkdir()
    (second / "new.txt").write_text("new")
    backup = module._install_staging_directory(second, out)
    assert (out / "new.txt").read_text() == "new"
    assert backup is not None and (backup / "old.txt").read_text() == "old"


def test_full_run_refuses_even_one_missing_actual_symbol(tmp_path) -> None:
    module = _load_corpus_script()
    registry = SymbolRegistry()
    keys = {definition.key for definition in registry.list()}
    missing = sorted(keys)[0]

    def lightweight(index, current_registry, seed=20261210):
        family, split = module.FAMILY_SPLITS[(index - 1) % len(module.FAMILY_SPLITS)]
        manifest = {
            "sample_id": f"mm_{index:04d}",
            "split": split,
            "family": family,
            "semantic_digest": f"semantic-{index}",
            "content_digest": f"content-{index}",
            "qa_content_digest": f"qa-{index}",
            "raster_sha256": f"raster-{index}",
            "qa_count": 30,
            "symbol_keys": sorted(keys - {missing}),
            "files": [],
            "transforms": {},
        }
        return {}, manifest, f"semantic-{index}"

    module._sample_files = lightweight
    with pytest.raises(ValueError, match="missing symbol coverage"):
        module.generate_corpus(count=500, out=tmp_path / "incomplete", seed=42)
    assert not (tmp_path / "incomplete").exists()


def test_duplicate_semantic_digest_and_family_leak_are_refused(tmp_path) -> None:
    module = _load_corpus_script()
    module.semantic_digest = lambda document, registry: "duplicate"
    with pytest.raises(ValueError, match="duplicate semantic digest"):
        module.generate_corpus(count=2, out=tmp_path / "duplicates", seed=42)
    assert not (tmp_path / "duplicates").exists()

    module = _load_corpus_script()
    original = module.scenario_for_index
    def leaked(index, *, registry, seed=20261210):
        scenario = original(index, registry=registry)
        return scenario._replace(split="val")
    module.scenario_for_index = leaked
    with pytest.raises(ValueError, match="family split"):
        module.generate_corpus(count=2, out=tmp_path / "leaked", seed=42)
    assert not (tmp_path / "leaked").exists()


def test_missing_modality_aborts_before_success(tmp_path) -> None:
    module = _load_corpus_script()
    original = module.render_vector_and_qa
    module.render_vector_and_qa = lambda *args, **kwargs: replace(original(*args, **kwargs), dexpi=b"")
    with pytest.raises(ValueError, match="missing modality"):
        module.generate_corpus(count=2, out=tmp_path / "missing", seed=42)
    assert not (tmp_path / "missing").exists()


def test_smoke_corpus_has_ten_families_and_all_modalities_validated(tmp_path) -> None:
    import hashlib
    import json
    import xml.etree.ElementTree as ET

    import ezdxf
    from PIL import Image

    module = _load_corpus_script()
    root = tmp_path / "smoke"
    generated = module.generate_corpus(count=20, out=root, seed=20261210)
    assert generated.sample_count == generated.passed == 20
    assert generated.alignment_failures == 0
    manifest_bytes = (root / "manifest.json").read_bytes()
    assert generated.manifest_sha256 == hashlib.sha256(manifest_bytes).hexdigest()
    manifest = json.loads(manifest_bytes)
    assert manifest["sample_count"] == 20
    assert manifest["split_counts"] == {"train": 10, "val": 6, "test": 4}
    assert set(manifest["family_counts"]) == set(EXPECTED_FAMILIES)
    assert set(manifest["family_counts"].values()) == {2}
    assert manifest["alignment_failures"] == 0
    assert manifest["qa_min"] >= 30
    assert manifest["qa_max"] <= 50
    assert len({sample["semantic_digest"] for sample in manifest["samples"]}) == 20
    assert {path.name for path in root.iterdir() if path.is_dir()} == {
        f"mm_{index:04d}" for index in range(1, 21)
    }
    for sample in manifest["samples"]:
        sample_root = root / sample["sample_id"]
        assert {path.name for path in sample_root.iterdir() if path.is_dir()} == {
            "semantic",
            "vector",
            "raster",
            "annotations",
            "qa",
        }
        assert json.loads((sample_root / "manifest.json").read_bytes()) == sample
        listed = [record["path"] for record in sample["files"]]
        assert len(listed) == len(set(listed))
        actual = {
            path.relative_to(sample_root).as_posix()
            for path in sample_root.rglob("*")
            if path.is_file() and path.name != "manifest.json"
        }
        assert actual == set(listed)
        for record in sample["files"]:
            path = sample_root / record["path"]
            payload = path.read_bytes()
            assert hashlib.sha256(payload).hexdigest() == record["sha256"]
            assert len(payload) == record["bytes"]
            if record["path"].endswith(".json"):
                json.loads(payload)
            elif record["path"].endswith(".svg"):
                assert ET.fromstring(payload).tag.rsplit("}", 1)[-1] == "svg"
            elif record["path"].endswith(".dxf"):
                assert len(ezdxf.readfile(path).modelspace()) > 0
            elif record["path"].endswith(".dexpi.xml"):
                assert ET.fromstring(payload).tag == "PlantModel"
            elif record["path"].endswith(".png"):
                with Image.open(path) as image:
                    image.load()
                    if record["path"].startswith("raster/"):
                        variant = path.stem
                    elif record["path"] == "annotations/overlay.png":
                        variant = "clean150"
                    elif record["path"] == "annotations/overlay-rotate.png":
                        variant = "rotate"
                    else:
                        variant = path.parent.name
                    assert image.size == (
                        sample["transforms"][variant]["width"],
                        sample["transforms"][variant]["height"],
                    )
        questions = json.loads((sample_root / "qa" / "questions.json").read_bytes())
        assert questions["document_id"] == f"doc_{sample['sample_id']}"
        assert 30 <= len(questions["questions"]) <= 50
        graph = json.loads((sample_root / "semantic" / "graph.json").read_bytes())
        assert graph["document_id"] == questions["document_id"]
