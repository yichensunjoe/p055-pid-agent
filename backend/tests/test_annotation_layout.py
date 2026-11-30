from __future__ import annotations

import agentcad.semantic_compiler_engine as compiler_engine
from agentcad.agent_semantic_models import ConnectPortsOperation, SemanticTransaction
from agentcad.annotation_layout import (
    measure_annotation_quality,
    polish_full_diagram_transaction,
)
from agentcad.models import (
    AddElementOperation,
    ConnectorElement,
    ConnectorEndpoint,
    CreateDocumentRequest,
    Document,
    Point,
    SymbolElement,
    TextElement,
    TransactionRequest,
    UpdateElementOperation,
)
from agentcad.semantic_compiler_engine import SemanticTransactionCompiler
from agentcad.service import DocumentService
from agentcad.store import SQLiteDocumentStore
from agentcad.symbols import SymbolRegistry


def _service(tmp_path) -> DocumentService:
    return DocumentService(SQLiteDocumentStore(tmp_path / "annotations.db"), SymbolRegistry())


def _valve(element_id: str, x: float, label: str) -> SymbolElement:
    return SymbolElement(
        id=element_id,
        symbol_key="ball_valve",
        position=Point(x=x, y=280),
        width=60,
        height=40,
        label=label,
    )


def test_annotation_quality_detects_duplicate_overlap_and_pipe_intersection(tmp_path):
    service = _service(tmp_path)
    document = service.create_document(CreateDocumentRequest(name="Quality"), source="system")
    valve = _valve("v101", 200, "V-101")
    pipe = ConnectorElement(
        id="pipe",
        points=[Point(x=100, y=300), Point(x=500, y=300)],
        source=ConnectorEndpoint(point=Point(x=100, y=300)),
        target=ConnectorEndpoint(point=Point(x=500, y=300)),
        routing="manual",
    )
    duplicate = TextElement(
        id="duplicate",
        position=Point(x=230, y=330),
        text="V-101",
        anchor="middle",
    )
    covered = TextElement(
        id="covered",
        position=Point(x=230, y=300),
        text="equipment",
        anchor="middle",
    )
    result = service.apply_transaction(
        document.id,
        TransactionRequest(
            expected_revision=document.revision,
            label="Seed bad annotations",
            source="system",
            operations=[
                AddElementOperation(element=valve),
                AddElementOperation(element=pipe),
                AddElementOperation(element=duplicate),
                AddElementOperation(element=covered),
            ],
        ),
        source="system",
    ).document

    quality = measure_annotation_quality(result, service.symbols)
    assert quality.duplicate_label_count >= 1
    assert quality.text_text_overlaps >= 1
    assert quality.text_symbol_overlaps >= 1
    assert quality.text_connector_intersections >= 1


def test_attached_text_covering_its_parent_counts_as_symbol_overlap(tmp_path):
    service = _service(tmp_path)
    document = service.create_document(CreateDocumentRequest(name="Parent overlap"), source="system")
    valve = _valve("v101", 200, "")
    attached = TextElement(
        id="v101_label",
        position=Point(x=230, y=305),
        text="V-101",
        anchor="middle",
        metadata={"parent_element_id": "v101"},
    )
    result = service.apply_transaction(
        document.id,
        TransactionRequest(
            expected_revision=document.revision,
            label="Seed parent overlap",
            source="system",
            operations=[
                AddElementOperation(element=valve),
                AddElementOperation(element=attached),
            ],
        ),
        source="system",
    ).document

    quality = measure_annotation_quality(result, service.symbols)
    assert quality.text_symbol_overlaps == 1


def test_polisher_converts_symbol_labels_and_removes_nearby_duplicates(tmp_path):
    service = _service(tmp_path)
    document = service.create_document(CreateDocumentRequest(name="Polish"), source="system")
    source = _valve("source", 160, "V-101")
    target = _valve("target", 500, "V-102")
    source_point = Point(x=220, y=300)
    target_point = Point(x=500, y=300)
    pipe = ConnectorElement(
        id="main",
        points=[source_point, target_point],
        source=ConnectorEndpoint(element_id="source", port_id="out", point=source_point),
        target=ConnectorEndpoint(element_id="target", port_id="in", point=target_point),
        routing="manual",
    )
    duplicate = TextElement(
        id="duplicate_v101",
        position=Point(x=190, y=330),
        text=" V-101 ",
        anchor="middle",
    )
    description = TextElement(
        id="description",
        position=Point(x=330, y=300),
        text="Main process line",
        anchor="middle",
    )
    transaction = TransactionRequest(
        expected_revision=document.revision,
        label="Generate rough diagram",
        source="llm",
        operations=[
            AddElementOperation(element=source),
            AddElementOperation(element=target),
            AddElementOperation(element=pipe),
            AddElementOperation(element=duplicate),
            AddElementOperation(element=description),
        ],
    )

    polished, metrics = polish_full_diagram_transaction(service, document.id, transaction)
    assert metrics.before.duplicate_label_count >= 1
    assert "duplicate_v101" in metrics.deleted_text_ids
    assert {"source__label", "target__label"}.issubset(metrics.generated_text_ids)

    result = service.apply_transaction(document.id, polished, source="llm").document
    elements = {element.id: element for element in result.elements}
    assert elements["source"].type == "symbol" and elements["source"].label == ""
    assert elements["target"].type == "symbol" and elements["target"].label == ""
    assert "duplicate_v101" not in elements
    assert elements["source__label"].type == "text"
    assert elements["source__label"].metadata["parent_element_id"] == "source"
    assert elements["target__label"].metadata["parent_element_id"] == "target"

    after = measure_annotation_quality(result, service.symbols)
    assert after == metrics.after
    assert after.duplicate_label_count == 0
    assert (
        after.text_text_overlaps
        + after.text_symbol_overlaps
        + after.text_connector_intersections
        <= metrics.before.text_text_overlaps
        + metrics.before.text_symbol_overlaps
        + metrics.before.text_connector_intersections
    )


def test_same_text_for_different_attached_equipment_is_preserved(tmp_path):
    service = _service(tmp_path)
    document = service.create_document(CreateDocumentRequest(name="Distinct subjects"), source="system")
    first = _valve("first", 180, "")
    second = _valve("second", 320, "")
    first_text = TextElement(
        id="first_status",
        position=Point(x=210, y=330),
        text="OPEN",
        anchor="middle",
        metadata={"parent_element_id": "first"},
    )
    second_text = TextElement(
        id="second_status",
        position=Point(x=350, y=330),
        text="OPEN",
        anchor="middle",
        metadata={"parent_element_id": "second"},
    )
    transaction = TransactionRequest(
        expected_revision=document.revision,
        label="Two equipment statuses",
        source="llm",
        operations=[
            AddElementOperation(element=first),
            AddElementOperation(element=second),
            AddElementOperation(element=first_text),
            AddElementOperation(element=second_text),
        ],
    )

    polished, metrics = polish_full_diagram_transaction(service, document.id, transaction)
    assert metrics.before.duplicate_label_count == 0
    assert metrics.deleted_text_ids == []

    result = service.apply_transaction(document.id, polished, source="llm").document
    labels = {
        element.id: element
        for element in result.elements
        if element.type == "text" and element.text == "OPEN"
    }
    assert set(labels) == {"first_status", "second_status"}
    assert labels["first_status"].metadata["parent_element_id"] == "first"
    assert labels["second_status"].metadata["parent_element_id"] == "second"


def test_empty_document_semantic_compile_polishes_but_local_compile_does_not(tmp_path):
    service = _service(tmp_path)
    empty = service.create_document(CreateDocumentRequest(name="Full diagram"), source="system")
    compiler = SemanticTransactionCompiler(service)
    transaction = SemanticTransaction(
        expected_revision=empty.revision,
        label="Full diagram",
        operations=[
            AddElementOperation(element=_valve("source", 160, "V-101")),
            AddElementOperation(element=_valve("target", 500, "V-102")),
            ConnectPortsOperation(
                connector_id="main",
                source_element_id="source",
                source_port_id="out",
                target_element_id="target",
                target_port_id="in",
            ),
        ],
    )
    compiled = compiler.compile(empty.id, transaction)
    assert compiled.assessment.valid
    assert compiled.transaction is not None
    assert compiled.annotation_metrics is not None
    assert len(compiled.annotation_metrics.generated_text_ids) == 2

    full_result = service.apply_transaction(empty.id, compiled.transaction, source="llm").document
    assert all(
        element.label == ""
        for element in full_result.elements
        if element.type == "symbol"
    )
    assert sum(element.type == "text" for element in full_result.elements) == 2

    local = service.create_document(CreateDocumentRequest(name="Local edit"), source="system")
    seeded = service.apply_transaction(
        local.id,
        TransactionRequest(
            expected_revision=local.revision,
            label="Seed",
            source="system",
            operations=[AddElementOperation(element=_valve("existing", 100, "V-100"))],
        ),
        source="system",
    ).document
    local_compiled = compiler.compile(
        seeded.id,
        SemanticTransaction(
            expected_revision=seeded.revision,
            label="Add local valve",
            operations=[AddElementOperation(element=_valve("new", 400, "V-200"))],
        ),
    )
    assert local_compiled.assessment.valid
    assert local_compiled.annotation_metrics is None
    assert local_compiled.transaction is not None
    assert len(local_compiled.transaction.operations) == 1


def test_annotation_polish_failure_returns_original_valid_transaction(tmp_path, monkeypatch):
    service = _service(tmp_path)
    document = service.create_document(CreateDocumentRequest(name="Polish fallback"), source="system")
    transaction = SemanticTransaction(
        expected_revision=document.revision,
        label="Fallback",
        operations=[AddElementOperation(element=_valve("source", 160, "V-101"))],
    )

    def fail_polish(*_args, **_kwargs):
        raise RuntimeError("layout engine failed")

    monkeypatch.setattr(compiler_engine, "polish_full_diagram_transaction", fail_polish)
    compiled = compiler_engine.SemanticTransactionCompiler(service).compile(document.id, transaction)

    assert compiled.assessment.valid
    assert compiled.annotation_metrics is None
    assert compiled.transaction is not None
    assert len(compiled.transaction.operations) == 1
    operation = compiled.transaction.operations[0]
    assert operation.op == "add_element"
    assert operation.element.type == "symbol"
    assert operation.element.label == "V-101"


def test_text_bounds_measure_cjk_and_multiline_content() -> None:
    from agentcad.annotation_layout import text_bounds

    single = TextElement(
        id="single", position=Point(x=100, y=100), text="高温", font_size=12, anchor="middle"
    )
    multi = single.model_copy(update={"text": "高温\nA"})
    single_bounds = text_bounds(single)
    multi_bounds = text_bounds(multi)
    assert single_bounds.x2 - single_bounds.x1 == 24
    assert multi_bounds.x2 - multi_bounds.x1 == 24
    assert multi_bounds.y2 - multi_bounds.y1 > single_bounds.y2 - single_bounds.y1


def test_wrapping_normalizes_whitespace_before_measuring() -> None:
    from agentcad.annotation_layout import annotation_text_width, text_bounds, wrap_annotation_lines

    lines = wrap_annotation_lines(
        "  高温\t  干式  过滤\u00a0装置 \r\n  备用列  ",
        10,
        60,
    )

    assert lines
    assert all(line == " ".join(line.split()) and line == line.strip() for line in lines)
    assert all(annotation_text_width(line, 10) <= 60 for line in lines)
    wrapped = TextElement(
        id="normalized",
        position=Point(x=100, y=100),
        text="\n".join(lines),
        font_size=10,
    )
    assert text_bounds(wrapped).x2 - text_bounds(wrapped).x1 <= 60
    assert "\n".join(wrap_annotation_lines(wrapped.text, 10, 60)) == wrapped.text


def test_long_adjacent_chinese_labels_wrap_without_overlap(tmp_path):
    from agentcad.annotation_layout import text_bounds

    service = _service(tmp_path)
    document = service.create_document(CreateDocumentRequest(name="Long labels"), source="system")
    labels = {
        "first": "WQG-A-102A 高温干式过滤",
        "second": "WQG-A-102B 高温干式过滤（备用列）",
    }
    transaction = TransactionRequest(
        expected_revision=document.revision,
        label="Long adjacent labels",
        source="llm",
        operations=[
            AddElementOperation(element=_valve("first", 160, labels["first"])),
            AddElementOperation(element=_valve("second", 300, labels["second"])),
        ],
    )
    polished, _metrics = polish_full_diagram_transaction(service, document.id, transaction)
    result = service.apply_transaction(document.id, polished, source="llm").document
    annotations = [
        element for element in result.elements
        if element.type == "text" and element.metadata.get("annotation_role") == "symbol_label"
    ]
    assert len(annotations) == 2
    assert any("\n" in annotation.text for annotation in annotations)
    for annotation in annotations:
        expected = labels[str(annotation.metadata["parent_element_id"])]
        assert annotation.text.replace("\n", " ") == expected
        bounds = text_bounds(annotation)
        assert bounds.x1 >= 0 and bounds.x2 <= result.canvas.width
    quality = measure_annotation_quality(result, service.symbols)
    assert quality.text_text_overlaps == 0
    assert quality.text_symbol_overlaps == 0


def test_long_free_annotation_wraps_inside_the_canvas(tmp_path):
    from agentcad.annotation_layout import text_bounds

    service = _service(tmp_path)
    document = service.create_document(CreateDocumentRequest(name="Boundary note"), source="system")
    note = TextElement(
        id="note",
        position=Point(x=1290, y=96),
        text="PSV-301 → 泄放至专用回收母管；整定值 0.12/0.32/0.38 三口径未裁（D-A24-02）",
        font_size=10,
        anchor="start",
    )
    transaction = TransactionRequest(
        expected_revision=document.revision,
        label="Long boundary note",
        source="llm",
        operations=[AddElementOperation(element=note)],
    )
    polished, _metrics = polish_full_diagram_transaction(service, document.id, transaction)
    result = service.apply_transaction(document.id, polished, source="llm").document
    annotation = next(element for element in result.elements if element.id == "note")
    assert annotation.type == "text" and "\n" in annotation.text
    assert text_bounds(annotation).x2 <= result.canvas.width


def test_repeated_polish_preserves_wrapping_and_position(tmp_path):
    service = _service(tmp_path)
    document = service.create_document(CreateDocumentRequest(name="Repeat polish"), source="system")
    operations = [
        AddElementOperation(element=SymbolElement(
            id="obstacle",
            symbol_key="ball_valve",
            position=Point(x=1320, y=60),
            width=60,
            height=160,
        )),
        AddElementOperation(element=TextElement(
            id="note",
            position=Point(x=1350, y=100),
            text="PSV-301 → 泄放至专用回收母管；整定值 0.12/0.32/0.38 三口径未裁（D-A24-02）",
            font_size=10,
            anchor="start",
        )),
    ]
    transaction = TransactionRequest(
        expected_revision=document.revision, operations=operations, label="first", source="system"
    )
    polished, _ = polish_full_diagram_transaction(service, document.id, transaction)
    first = service.apply_transaction(document.id, polished, source="system").document
    repeat_operation = UpdateElementOperation(element_id="note", patch={})
    repeated, _ = polish_full_diagram_transaction(
        service,
        document.id,
        TransactionRequest(
            expected_revision=first.revision,
            operations=[repeat_operation],
            label="repeat",
            source="system",
        ),
    )
    assert repeated.operations == [repeat_operation]


def test_repeated_polish_reuses_existing_leader_lines(tmp_path):
    service = _service(tmp_path)
    document = service.create_document(CreateDocumentRequest(name="Repeat leaders"), source="system")
    texts = [
        "WQG-A-102A 高温干式过滤" + "长标签需要避让" * 10,
        "WQG-A-102B 高温干式过滤（备用列）" + "长标签需要避让" * 10,
        "WQG-A-103A 干法碱性固体吸附" + "长标签需要避让" * 10,
    ]
    polished, _ = polish_full_diagram_transaction(
        service,
        document.id,
        TransactionRequest(
            expected_revision=document.revision,
            operations=[
                AddElementOperation(element=_valve(f"v{index}", 160 + (index - 1) * 140, text))
                for index, text in enumerate(texts, 1)
            ],
            label="first",
            source="system",
        ),
    )
    first = service.apply_transaction(document.id, polished, source="system").document
    assert any(element.type == "line" for element in first.elements)
    repeat_operation = UpdateElementOperation(element_id="v2__label", patch={})
    repeated, _ = polish_full_diagram_transaction(
        service,
        document.id,
        TransactionRequest(
            expected_revision=first.revision,
            operations=[repeat_operation],
            label="repeat",
            source="system",
        ),
    )
    assert repeated.operations == [repeat_operation]


def test_tall_annotation_is_relocated_inside_the_canvas(tmp_path):
    from agentcad.annotation_layout import text_bounds

    service = _service(tmp_path)
    document = service.create_document(CreateDocumentRequest(name="Tall note"), source="system")
    note = TextElement(
        id="tall-note",
        position=Point(x=100, y=890),
        text="底部注释：" + "高温干式过滤与放射性包容边界。" * 16,
        font_size=12,
        anchor="start",
    )
    transaction = TransactionRequest(
        expected_revision=document.revision,
        operations=[AddElementOperation(element=note)],
        label="bottom note",
        source="system",
    )
    polished, _ = polish_full_diagram_transaction(service, document.id, transaction)
    result = service.apply_transaction(document.id, polished, source="system").document
    placed = next(element for element in result.elements if element.id == "tall-note")
    assert placed.type == "text"
    bounds = text_bounds(placed)
    assert bounds.x1 >= 0 and bounds.y1 >= 0
    assert bounds.x2 <= result.canvas.width and bounds.y2 <= result.canvas.height
    assert measure_annotation_quality(result, service.symbols).out_of_bounds_annotation_count == 0


def test_annotation_out_of_bounds_is_a_visible_quality_error() -> None:
    from agentcad.diagram_quality import analyze_diagram_quality

    document = Document(
        name="outside",
        elements=[TextElement(id="outside", position=Point(x=100, y=950), text="越界文字")],
    )
    report = analyze_diagram_quality(document, SymbolRegistry())
    assert any(issue.code == "ANNOTATION_OUT_OF_BOUNDS" for issue in report.issues)


def test_replace_symbol_relocates_only_the_replaced_symbol_label(tmp_path) -> None:
    from agentcad.agent_semantic import SemanticTransactionCompiler
    from agentcad.agent_semantic_models import ReplaceSymbolOperation
    from agentcad.models import (
        AddElementOperation,
        CreateDocumentRequest,
        Point,
        SymbolElement,
        TransactionRequest,
    )

    service = DocumentService(SQLiteDocumentStore(tmp_path / "replace-label.db"), SymbolRegistry())
    document = service.create_document(CreateDocumentRequest(name="replace label"))
    target = SymbolElement(
        id="target", symbol_key="ball_valve", position=Point(x=100, y=100),
        width=80, height=50, label="LONG TARGET NAME", properties={"tag": "LONG TARGET NAME"},
    )
    other = SymbolElement(
        id="other", symbol_key="gate_valve", position=Point(x=190, y=175),
        width=60, height=50, label="OTHER",
    )
    service.apply_transaction(
        document.id,
        TransactionRequest(
            expected_revision=0,
            operations=[AddElementOperation(element=target), AddElementOperation(element=other)],
        ),
    )
    document = service.get_document(document.id)
    operations = SemanticTransactionCompiler(service)._replace_symbol(
        document,
        ReplaceSymbolOperation(
            element_id="target", symbol_key="horizontal_vessel", preserve_size=False
        ),
        0,
    )
    working = service._stage_mutation(document, operations)
    quality = measure_annotation_quality(working, service.symbols)
    assert quality.text_symbol_overlaps == 0
    assert quality.text_text_overlaps == 0
    assert quality.out_of_bounds_annotation_count == 0
    from agentcad.drafting_engine import DraftingEngine

    assert DraftingEngine(service).report_document(working).score >= 98
    other_after = next(item for item in working.elements if item.id == "other")
    assert other_after.position == other.position
    assert other_after.width == other.width
    assert other_after.height == other.height


def test_svg_renderer_honours_the_replaced_virtual_label_override(tmp_path) -> None:
    from agentcad.agent_semantic import SemanticTransactionCompiler
    from agentcad.agent_semantic_models import ReplaceSymbolOperation
    from agentcad.models import (
        AddElementOperation,
        CreateDocumentRequest,
        Point,
        SymbolElement,
        TransactionRequest,
    )
    from agentcad.svg import render_svg

    service = DocumentService(SQLiteDocumentStore(tmp_path / "replace-render.db"), SymbolRegistry())
    document = service.create_document(CreateDocumentRequest(name="replace render"))
    target = SymbolElement(
        id="target", symbol_key="ball_valve", position=Point(x=100, y=100),
        width=80, height=50, label="LONG TARGET NAME", properties={"tag": "LONG TARGET NAME"},
    )
    other = SymbolElement(
        id="other", symbol_key="gate_valve", position=Point(x=190, y=175),
        width=60, height=50, label="OTHER",
    )
    service.apply_transaction(
        document.id,
        TransactionRequest(
            expected_revision=0,
            operations=[AddElementOperation(element=target), AddElementOperation(element=other)],
        ),
    )
    document = service.get_document(document.id)
    operations = SemanticTransactionCompiler(service)._replace_symbol(
        document,
        ReplaceSymbolOperation(element_id="target", symbol_key="horizontal_vessel", preserve_size=False),
        0,
    )
    working = service._stage_mutation(document, operations)
    replacement = next(item for item in working.elements if item.id == "target")
    assert "annotation_label_position" in replacement.metadata
    svg = render_svg(working, service.symbols)
    override = replacement.metadata["annotation_label_position"]
    from math import cos, radians, sin

    dx = override["x"] - replacement.position.x
    dy = override["y"] - replacement.position.y
    angle = radians(replacement.rotation)
    sx = replacement.width / service.symbols.get(replacement.symbol_key).width
    sy = replacement.height / service.symbols.get(replacement.symbol_key).height
    expected_x = (dx * cos(angle) + dy * sin(angle)) / sx
    expected_y = (-dx * sin(angle) + dy * cos(angle)) / sy
    assert f'x="{expected_x:g}"' in svg
    assert f'y="{expected_y:g}"' in svg
