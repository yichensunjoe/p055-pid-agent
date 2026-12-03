from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from test_dexpi_export import _document
from test_layout_bands import _parallel_spec

from agentcad.api_semantic_agent import _finalize_spec_layout
from agentcad.engineering_ir import build_engineering_graph
from agentcad.m7_diagram_spec import DiagramConnection, DiagramEntity
from agentcad.m7_layout_materialization import (
    apply_materialized_layout,
    materialize_canonical_layout,
)
from agentcad.models import (
    ConnectorElement,
    ConnectorEndpoint,
    CreateDocumentRequest,
    Document,
    Layer,
    Point,
    SymbolElement,
)
from agentcad.pidqa_verifier import (
    engineering_semantic_digest,
    generate_pidqa_quiz,
)
from agentcad.service import DocumentService
from agentcad.store import SQLiteDocumentStore
from agentcad.symbols import SymbolRegistry


def _answer(quiz, category: str, **query: str):
    matches = [
        question
        for question in quiz.questions
        if question.category == category
        and all(question.query.get(key) == value for key, value in query.items())
    ]
    assert len(matches) == 1, [(question.category, question.query) for question in matches]
    return json.loads(matches[0].ground_truth_json)


def _single_path_spec():
    spec = _parallel_spec()
    spec.entities = [entity for entity in spec.entities if entity.engineering_id != "pb"]
    spec.connections = [
        connection
        for connection in spec.connections
        if connection.engineering_id not in {"cb", "db"}
    ]
    spec.entities.append(
        DiagramEntity(
            engineering_id="exit",
            kind="equipment",
            system_id="S",
            tag="OUT-1",
            name="出料接口",
            symbol_key="off_page_connector_out",
        )
    )
    spec.connections.append(
        DiagramConnection(
            engineering_id="exit_edge",
            source_engineering_id="out",
            source_port_id="out",
            target_engineering_id="exit",
            target_port_id="process",
        )
    )
    return spec


def _materialize_spec(tmp_path, spec, name: str):
    service = DocumentService(SQLiteDocumentStore(tmp_path / "path.db"), SymbolRegistry())
    document = service.create_document(CreateDocumentRequest(name=name))
    layout = materialize_canonical_layout(_finalize_spec_layout(spec), document_id=document.id)
    return apply_materialized_layout(service, layout, expected_revision=document.revision).document


def test_quiz_covers_four_categories_with_hand_derived_ground_truth(tmp_path) -> None:
    document = _document(tmp_path)
    symbols = SymbolRegistry()
    graph = build_engineering_graph(document, symbols)

    quiz = generate_pidqa_quiz(document, graph)

    assert {question.category for question in quiz.questions} == {
        "simple_counting",
        "spatial_counting",
        "spatial_connections",
        "value_tag_reading",
    }
    assert _answer(
        quiz, "simple_counting", kind="equipment", symbol_key="centrifugal_pump"
    ) == 2
    assert _answer(
        quiz, "spatial_counting", subject="degree", element_id="el_symbol_out"
    ) == 2
    assert _answer(
        quiz, "spatial_connections", subject="direct_connections", element_id="el_symbol_in"
    ) == ["P-101A", "P-101B"]
    assert _answer(
        quiz, "value_tag_reading", element_id="el_symbol_pa", field="tag"
    ) == "P-101A"
    assert _answer(
        quiz, "value_tag_reading", element_id="el_symbol_pa", field="name"
    ) == "备用泵A"
    assert generate_pidqa_quiz(document, graph).model_dump_json() == quiz.model_dump_json()


def test_unique_directed_path_has_an_exact_ordered_answer(tmp_path) -> None:
    document = _materialize_spec(tmp_path, _single_path_spec(), "PIDQA path")
    graph = build_engineering_graph(document, SymbolRegistry())

    quiz = generate_pidqa_quiz(document, graph)
    exit_element = next(
        element.id
        for element in document.elements
        if element.type == "symbol" and element.properties.get("tag") == "OUT-1"
    )

    assert _answer(
        quiz,
        "spatial_connections",
        subject="directed_path",
        source_element_id="el_symbol_in",
        target_element_id=exit_element,
    ) == ["IN-1", "P-101A", "V-101", "OUT-1"]
    path_question = next(
        question for question in quiz.questions if question.query.get("subject") == "directed_path"
    )
    assert "unique shortest directed path" in path_question.prompt


def test_public_vlm_questions_cannot_leak_ground_truth_or_source_graph(tmp_path) -> None:
    document = _document(tmp_path)
    quiz = generate_pidqa_quiz(document, build_engineering_graph(document, SymbolRegistry()))

    forbidden = {"ground_truth", "ground_truth_json", "answer", "document", "elements", "objects", "edges", "query"}
    for question in quiz.questions:
        payload = question.public_payload()
        assert set(payload) == {"question_id", "category", "prompt", "answer_kind"}
        assert not forbidden & set(payload)
        assert question.ground_truth_json
        assert question.query


def test_quiz_is_byte_identical_in_two_fresh_processes(tmp_path) -> None:
    document = _document(tmp_path)
    root = Path(__file__).parents[2]
    script = (
        "import sys; from agentcad.models import Document; "
        "from agentcad.engineering_ir import build_engineering_graph; "
        "from agentcad.symbols import SymbolRegistry; "
        "from agentcad.pidqa_verifier import generate_pidqa_quiz; "
        "d=Document.model_validate_json(sys.stdin.read()); "
        "g=build_engineering_graph(d,SymbolRegistry()); "
        "sys.stdout.write(generate_pidqa_quiz(d,g).model_dump_json())"
    )
    outputs = [
        subprocess.run(
            [sys.executable, "-c", script],
            input=document.model_dump_json().encode(),
            capture_output=True,
            check=True,
            cwd=root,
            env={**os.environ, "PYTHONPATH": str(root / "backend")},
        ).stdout
        for _ in range(2)
    ]

    assert outputs[0] == outputs[1]
    assert json.loads(outputs[0])["quiz_digest"] == json.loads(outputs[1])["quiz_digest"]


def test_semantic_digest_ignores_geometry_but_detects_engineering_changes(tmp_path) -> None:
    document = _document(tmp_path)
    symbols = SymbolRegistry()
    before = engineering_semantic_digest(document, symbols)

    moved = document.model_copy(deep=True)
    for element in moved.elements:
        if element.type == "symbol":
            element.position.x += 17
            element.position.y += 9
        if element.type == "text":
            element.position.x += 4
    assert engineering_semantic_digest(moved, symbols) == before

    label_moved = document.model_copy(deep=True)
    pump = next(element for element in label_moved.elements if element.id == "el_symbol_pa")
    pump.metadata["annotation_label_position"] = {
        "x": pump.position.x + 25,
        "y": pump.position.y + 40,
    }
    assert engineering_semantic_digest(label_moved, symbols) == before

    wrapped = document.model_copy(deep=True)
    wrapped_label = next(element for element in wrapped.elements if element.id == "el_label_pa")
    wrapped_label.text = "备用\n泵A\nP-101A"
    assert engineering_semantic_digest(wrapped, symbols) == before

    signal = document.model_copy(deep=True)
    signal_connector = next(element for element in signal.elements if element.id == "el_connector_ca")
    signal_connector.medium = "electric signal"
    signal_before = engineering_semantic_digest(signal, symbols)
    signal_connector.metadata["requested_waypoints"] = [
        {"x": 260.0, "y": 120.0},
        {"x": 260.0, "y": 240.0},
    ]
    signal_connector.metadata["route_normalized"] = True
    signal_connector.metadata["micro_dogleg_points_removed"] = 1
    assert engineering_semantic_digest(signal, symbols) == signal_before

    renamed = document.model_copy(deep=True)
    pump = next(element for element in renamed.elements if element.id == "el_symbol_pa")
    pump.properties["tag"] = "P-999"
    assert engineering_semantic_digest(renamed, symbols) != before

    changed_name = document.model_copy(deep=True)
    label = next(element for element in changed_name.elements if element.id == "el_label_pa")
    label.text = "改名泵\nP-101A"
    assert engineering_semantic_digest(changed_name, symbols) != before


def test_spatial_questions_never_require_invisible_internal_ids() -> None:
    symbols = SymbolRegistry()
    definition = symbols.get("centrifugal_pump")
    source = SymbolElement(
        id="hidden_a",
        symbol_key=definition.key,
        position=Point(x=0, y=0),
        width=definition.width,
        height=definition.height,
    )
    target = SymbolElement(
        id="hidden_b",
        symbol_key=definition.key,
        position=Point(x=300, y=0),
        width=definition.width,
        height=definition.height,
    )
    source_port = next(port for port in definition.ports if port.id == "discharge")
    target_port = next(port for port in definition.ports if port.id == "suction")
    source_point = Point(x=source_port.x, y=source_port.y)
    target_point = Point(x=300 + target_port.x, y=target_port.y)
    connector = ConnectorElement(
        id="hidden_pipe",
        points=[source_point, target_point],
        source=ConnectorEndpoint(
            element_id="hidden_a", port_id="discharge", point=source_point
        ),
        target=ConnectorEndpoint(
            element_id="hidden_b", port_id="suction", point=target_point
        ),
    )
    document = Document(
        id="doc_hidden",
        name="Hidden labels",
        revision=1,
        elements=[source, target, connector],
    )
    graph = build_engineering_graph(document, symbols)

    quiz = generate_pidqa_quiz(document, graph)

    assert [question for question in quiz.questions if question.category.startswith("spatial")] == []
    assert any(question.category == "simple_counting" for question in quiz.questions)


def test_duplicate_visible_labels_do_not_create_ambiguous_spatial_answers(tmp_path) -> None:
    document = _document(tmp_path)
    for element in document.elements:
        if element.id in {"el_symbol_pa", "el_symbol_pb"}:
            element.properties["tag"] = "P-101"
        if element.id in {"el_label_pa", "el_label_pb"}:
            element.text = f"{element.text.splitlines()[0]}\nP-101"
    graph = build_engineering_graph(document, SymbolRegistry())

    quiz = generate_pidqa_quiz(document, graph)

    spatial = [question for question in quiz.questions if question.category.startswith("spatial")]
    assert all("P-101" not in question.prompt for question in spatial)
    assert all("P-101" not in question.ground_truth_json for question in spatial)
    assert _answer(
        quiz, "simple_counting", kind="equipment", symbol_key="centrifugal_pump"
    ) == 2


def test_hidden_objects_are_not_counted_as_shown(tmp_path) -> None:
    document = _document(tmp_path)
    document.layers.append(Layer(id="layer_hidden", name="Hidden", visible=False))
    for element in document.elements:
        if element.id in {"el_symbol_pb", "el_label_pb", "el_connector_cb", "el_connector_db"}:
            element.layer_id = "layer_hidden"
    graph = build_engineering_graph(document, SymbolRegistry())

    quiz = generate_pidqa_quiz(document, graph)

    assert _answer(
        quiz, "simple_counting", kind="equipment", symbol_key="centrifugal_pump"
    ) == 1
    assert all("P-101B" not in question.prompt for question in quiz.questions)
    assert all("P-101B" not in question.ground_truth_json for question in quiz.questions)


def test_connection_medium_comes_from_that_connector_not_an_aggregate(tmp_path) -> None:
    document = _document(tmp_path)
    for element in document.elements:
        if element.id == "el_connector_ca":
            element.process_tag = "L-1"
            element.nominal_diameter = "DN50"
            element.medium = "air"
        if element.id == "el_connector_cb":
            element.process_tag = "L-1"
            element.nominal_diameter = "DN50"
            element.medium = "steam"
    graph = build_engineering_graph(document, SymbolRegistry())

    quiz = generate_pidqa_quiz(document, graph)

    assert _answer(
        quiz,
        "value_tag_reading",
        subject="line_value",
        connector_id="el_connector_ca",
        field="medium",
    ) == "air"
    assert _answer(
        quiz,
        "value_tag_reading",
        subject="line_value",
        connector_id="el_connector_cb",
        field="medium",
    ) == "steam"


def test_reverse_flow_question_declares_exact_response_vocabulary(tmp_path) -> None:
    document = _document(tmp_path)
    connector = next(element for element in document.elements if element.id == "el_connector_ca")
    connector.flow_direction = "reverse"
    graph = build_engineering_graph(document, SymbolRegistry())

    quiz = generate_pidqa_quiz(document, graph)

    question = next(
        question
        for question in quiz.questions
        if question.query.get("subject") == "flow_direction"
        and question.query.get("connector_id") == "el_connector_ca"
    )
    assert json.loads(question.ground_truth_json) == "reverse"
    assert "Answer exactly 'forward' or 'reverse'." in question.prompt


def test_hidden_intermediate_object_cannot_crash_path_generation(tmp_path) -> None:
    document = _materialize_spec(tmp_path, _single_path_spec(), "Hidden path")
    document.layers.append(Layer(id="layer_hidden", name="Hidden", visible=False))
    pump = next(element for element in document.elements if element.id == "el_symbol_pa")
    pump.layer_id = "layer_hidden"
    graph = build_engineering_graph(document, SymbolRegistry())

    quiz = generate_pidqa_quiz(document, graph)

    assert all(question.query.get("subject") != "directed_path" for question in quiz.questions)


def test_visible_connector_values_survive_hidden_aggregate_primary(tmp_path) -> None:
    document = _document(tmp_path)
    document.layers.append(Layer(id="layer_hidden", name="Hidden", visible=False))
    for element in document.elements:
        if element.id in {"el_connector_ca", "el_connector_cb"}:
            element.process_tag = "L-1"
            element.nominal_diameter = "DN50"
            element.medium = "air"
        if element.id == "el_connector_ca":
            element.layer_id = "layer_hidden"
    graph = build_engineering_graph(document, SymbolRegistry())

    quiz = generate_pidqa_quiz(document, graph)

    for field, expected in (
        ("line_number", "L-1"),
        ("nominal_diameter", "DN50"),
        ("medium", "air"),
    ):
        assert _answer(
            quiz,
            "value_tag_reading",
            subject="line_value",
            connector_id="el_connector_cb",
            field=field,
        ) == expected
    assert all(question.query.get("connector_id") != "el_connector_ca" for question in quiz.questions)
