from __future__ import annotations

import shutil
from io import BytesIO

import pytest
from test_dexpi_export import _document

from agentcad.dxf_export import render_dxf
from agentcad.engineering_ir import build_engineering_graph
from agentcad.exporting import ExportBounds
from agentcad.pdf_export import (
    PdfExportOptions,
    ProjectSettings,
    build_pdf_export_plan,
    render_pdf_bytes,
)
from agentcad.pidqa_verifier import generate_pidqa_quiz
from agentcad.readback_verifier import ReadbackError, verify_rendered_readback
from agentcad.svg import render_svg
from agentcad.symbols import SymbolRegistry


def _artifacts(tmp_path, document=None):
    document = document or _document(tmp_path)
    symbols = SymbolRegistry()
    quiz = generate_pidqa_quiz(document, build_engineering_graph(document, symbols))
    bounds = ExportBounds(0, 0, document.canvas.width, document.canvas.height)
    plan = build_pdf_export_plan(
        document, bounds, ProjectSettings(name="Readback QA"), PdfExportOptions()
    )
    return {
        "quiz": quiz,
        "svg_bytes": render_svg(document, symbols).encode("utf-8"),
        "pdf_bytes": render_pdf_bytes(document, symbols, plan),
        "dxf_bytes": render_dxf(document, symbols, bounds).payload.encode("utf-8"),
    }


def test_real_svg_pdf_and_dxf_answer_all_four_quiz_categories(tmp_path) -> None:
    artifacts = _artifacts(tmp_path)

    report = verify_rendered_readback(**artifacts)

    assert report.readback_qa_accuracy == 1.0, [
        (result.question_id, result.answers) for result in report.question_results if not result.correct
    ]
    assert set(report.formats) == {"svg", "pdf", "dxf"}
    assert all(health["valid"] for health in report.formats.values())
    assert {result.category for result in report.question_results} == {
        "simple_counting",
        "spatial_counting",
        "spatial_connections",
        "value_tag_reading",
    }
    assert report.issues == []
    assert report.findings == []


def test_deleting_artifact_text_cannot_be_hidden_by_ground_truth(tmp_path) -> None:
    artifacts = _artifacts(tmp_path)
    artifacts["svg_bytes"] = artifacts["svg_bytes"].replace(b"P-101A", b"")

    report = verify_rendered_readback(**artifacts)

    assert report.readback_qa_accuracy < 1.0
    assert any(not result.correct for result in report.question_results)


def test_svg_clipping_and_overlap_are_located_visual_findings(tmp_path) -> None:
    artifacts = _artifacts(tmp_path)
    artifacts["svg_bytes"] = b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">
      <text id="outside" x="190" y="20" font-size="12" text-anchor="start">LONG-TAG-OUTSIDE</text>
      <text id="overlap_a" x="20" y="50" font-size="12" text-anchor="start">P-101</text>
      <text id="overlap_b" x="20" y="50" font-size="12" text-anchor="start">P-102</text>
    </svg>"""

    report = verify_rendered_readback(**artifacts)

    outside = next(item for item in report.findings if "outside" in item.element_ids)
    assert outside.code == "VISUAL_TAG_AMBIGUOUS"
    assert outside.details["reason"] == "TEXT_CLIPPED"
    overlap = next(item for item in report.findings if item.details.get("reason") == "TEXT_OVERLAP")
    assert overlap.element_ids == ["overlap_a", "overlap_b"]


def test_missing_pdftoppm_is_explicitly_skipped_not_a_pass(tmp_path, monkeypatch) -> None:
    artifacts = _artifacts(tmp_path)
    monkeypatch.setattr(shutil, "which", lambda name: None if name == "pdftoppm" else shutil.which(name))

    report = verify_rendered_readback(**artifacts)

    assert "pdf_raster:pdftoppm_unavailable" in report.skipped_checks


@pytest.mark.skipif(shutil.which("pdftoppm") is None, reason="optional pdftoppm is unavailable")
def test_blank_pdf_page_is_an_independent_structural_issue(tmp_path) -> None:
    from pypdf import PdfWriter

    artifacts = _artifacts(tmp_path)
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    output = BytesIO()
    writer.write(output)
    artifacts["pdf_bytes"] = output.getvalue()

    report = verify_rendered_readback(**artifacts)

    issue = next(item for item in report.issues if item.code == "PDF_PAGE_BLANK")
    assert issue.format == "pdf"
    assert issue.page == 1


def test_malformed_artifacts_raise_typed_errors(tmp_path) -> None:
    artifacts = _artifacts(tmp_path)
    with pytest.raises(ReadbackError) as dxf:
        verify_rendered_readback(**{**artifacts, "dxf_bytes": b"not a dxf"})
    assert dxf.value.code == "dxf_invalid"

    with pytest.raises(ReadbackError) as svg:
        verify_rendered_readback(
            **{
                **artifacts,
                "svg_bytes": b'<!DOCTYPE svg [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><svg />',
            }
        )
    assert svg.value.code == "xxe_not_allowed"


def _crossing_svg(
    *, style: str = "none", junction: bool = False, jump_geometry: bool = False
) -> bytes:
    junction_markup = (
        '<g id="junction" data-element-type="junction"><circle cx="50" cy="50" r="4" /></g>'
        if junction
        else ""
    )
    jump_markup = (
        '<path data-jump-for="vertical" data-segment="0" d="M 50 43 L 50 57" />'
        '<path d="M 50 43 Q 57 50 50 57" />'
        if jump_geometry
        else ""
    )
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">
      <polyline id="horizontal" points="0,50 100,50" data-flow-direction="forward"
        data-source-element-id="a" data-target-element-id="b" data-crossing-style="none" />
      <polyline id="vertical" points="50,0 50,100" data-flow-direction="forward"
        data-source-element-id="c" data-target-element-id="d" data-crossing-style="{style}" />
      {jump_markup}
      {junction_markup}
    </svg>""".encode()


def test_unbridged_crossing_is_found_but_bridge_and_real_junction_are_clear(tmp_path) -> None:
    artifacts = _artifacts(tmp_path)
    artifacts["svg_bytes"] = _crossing_svg()
    unbridged = verify_rendered_readback(**artifacts)
    finding = next(
        item for item in unbridged.findings if item.details.get("reason") == "UNBRIDGED_CROSSING"
    )
    assert finding.code == "VISUAL_CROSSING_CONFUSED"
    assert finding.element_ids == ["horizontal", "vertical"]

    artifacts["svg_bytes"] = _crossing_svg(style="jump")
    bare_jump = verify_rendered_readback(**artifacts)
    assert any(item.details.get("reason") == "UNBRIDGED_CROSSING" for item in bare_jump.findings)

    artifacts["svg_bytes"] = _crossing_svg(style="jump", jump_geometry=True)
    bridged = verify_rendered_readback(**artifacts)
    assert all(item.details.get("reason") != "UNBRIDGED_CROSSING" for item in bridged.findings)

    artifacts["svg_bytes"] = _crossing_svg(junction=True)
    connected = verify_rendered_readback(**artifacts)
    assert all(item.details.get("reason") != "UNBRIDGED_CROSSING" for item in connected.findings)


@pytest.mark.skipif(shutil.which("pdftoppm") is None, reason="optional pdftoppm is unavailable")
def test_pdf_edge_ink_is_an_independent_clipping_issue(tmp_path) -> None:
    from agentcad.svg import load_cairosvg

    artifacts = _artifacts(tmp_path)
    artifacts["pdf_bytes"] = load_cairosvg().svg2pdf(
        bytestring=b'<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"><rect x="0" y="0" width="10" height="1" fill="black" /></svg>'
    )

    report = verify_rendered_readback(**artifacts)

    issue = next(item for item in report.issues if item.code == "PDF_PAGE_EDGE_CLIPPED")
    assert issue.page == 1


def test_multiline_equipment_names_read_back_from_all_formats(tmp_path) -> None:
    document = _document(tmp_path)
    label = next(element for element in document.elements if element.id == "el_label_pa")
    label.text = "备用\n泵A\nP-101A"
    artifacts = _artifacts(tmp_path, document)

    report = verify_rendered_readback(**artifacts)

    target_questions = {
        question.question_id: question
        for question in artifacts["quiz"].questions
        if question.query.get("element_id") == "el_symbol_pa"
        and question.query.get("subject") == "object_value"
    }
    assert len(target_questions) == 2
    for result in report.question_results:
        if result.question_id in target_questions:
            assert result.correct, (target_questions[result.question_id].query, result.answers)


def test_transparent_svg_text_cannot_answer_a_tag_question(tmp_path) -> None:
    artifacts = _artifacts(tmp_path)
    artifacts["svg_bytes"] = b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">
      <text id="transparent" data-parent-element-id="el_symbol_pa" x="10" y="20"
        font-size="12" opacity="0">P-101A</text>
    </svg>"""

    report = verify_rendered_readback(**artifacts)

    target = next(
        question
        for question in artifacts["quiz"].questions
        if question.query.get("element_id") == "el_symbol_pa"
        and question.query.get("field") == "tag"
    )
    result = next(item for item in report.question_results if item.question_id == target.question_id)
    assert result.answers["svg"].correct is False


def test_transformed_symbol_labels_get_clipping_and_overlap_findings(tmp_path) -> None:
    artifacts = _artifacts(tmp_path)
    artifacts["svg_bytes"] = b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">
      <g id="equipment" data-symbol-key="pump" transform="translate(90 90)">
        <text id="symbol_label" data-symbol-label="true" x="0" y="20" font-size="12">P-101</text>
        <text id="other_text" x="0" y="20" font-size="12">OTHER</text>
      </g>
    </svg>"""

    report = verify_rendered_readback(**artifacts)

    assert any(item.details.get("reason") == "TEXT_CLIPPED" for item in report.findings)
    overlap = next(item for item in report.findings if item.details.get("reason") == "TEXT_OVERLAP")
    assert overlap.element_ids == ["other_text", "symbol_label"]


def test_parallel_edges_keep_one_unique_object_path() -> None:
    from agentcad.readback_verifier import _Connector, _path

    connectors = {
        "ab": _Connector(source="A", target="B", flow_direction="forward"),
        "bc1": _Connector(source="B", target="C", flow_direction="forward"),
        "bc2": _Connector(source="B", target="C", flow_direction="forward"),
    }

    assert _path("A", "C", connectors) == ["A", "B", "C"]


def test_dxf_endpoint_ids_with_colons_round_trip() -> None:
    from agentcad.models import (
        ConnectorElement,
        ConnectorEndpoint,
        Document,
        JunctionElement,
        Point,
    )
    from agentcad.readback_verifier import _dxf_observation

    first = JunctionElement(id="eq:1", position=Point(x=50, y=50))
    second = JunctionElement(id="eq:2", position=Point(x=150, y=50))
    connector = ConnectorElement(
        id="pipe",
        points=[first.position, second.position],
        source=ConnectorEndpoint(element_id="eq:1", port_id="node", point=first.position),
        target=ConnectorEndpoint(element_id="eq:2", port_id="node", point=second.position),
    )
    document = Document(id="colon", name="Colon IDs", revision=1, elements=[first, second, connector])
    payload = render_dxf(
        document,
        SymbolRegistry(),
        ExportBounds(0, 0, 200, 100),
    ).payload.encode()

    observation, issues, _count = _dxf_observation(payload)

    assert issues == []
    assert observation.connectors["pipe"].source == "eq:1"
    assert observation.connectors["pipe"].target == "eq:2"


def test_inline_css_invisible_text_and_visible_stroked_geometry(tmp_path) -> None:
    from agentcad.readback_verifier import _svg_observation

    for style in ("opacity:0", "fill-opacity:0", "fill:none"):
        artifacts = _artifacts(tmp_path)
        artifacts["svg_bytes"] = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">
          <text data-parent-element-id="el_symbol_pa" x="10" y="20" font-size="12"
            style="{style}">P-101A</text>
        </svg>""".encode()
        report = verify_rendered_readback(**artifacts)
        target = next(
            question
            for question in artifacts["quiz"].questions
            if question.query.get("element_id") == "el_symbol_pa"
            and question.query.get("field") == "tag"
        )
        result = next(item for item in report.question_results if item.question_id == target.question_id)
        assert result.answers["svg"].correct is False, style

    observation, _findings = _svg_observation(
        b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><polyline id="c" points="0,50 100,50" stroke="black" fill="none" fill-opacity="0" data-flow-direction="forward" /></svg>'
    )
    assert "c" in observation.connectors


def test_pdf_overlapping_text_objects_remain_separate_chunks() -> None:
    from agentcad.readback_verifier import _pdf_observation
    from agentcad.svg import load_cairosvg

    payload = load_cairosvg().svg2pdf(
        bytestring=b'<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"><text x="10" y="20" font-size="12">P-101</text><text x="10" y="20" font-size="12">VESSEL</text></svg>'
    )

    observation = _pdf_observation(payload)
    lines = [line for page in observation.pages for line in page]

    assert "P-101" in lines
    assert "VESSEL" in lines


def test_instrument_tap_is_not_counted_as_process_topology(tmp_path) -> None:
    from test_layout_bands import _tap_probe_spec
    from test_pidqa_verifier import _materialize_spec

    document = _materialize_spec(tmp_path, _tap_probe_spec(hosted=True), "Instrument tap")
    artifacts = _artifacts(tmp_path, document)

    report = verify_rendered_readback(**artifacts)

    assert report.readback_qa_accuracy == 1.0, [
        (result.question_id, result.answers) for result in report.question_results if not result.correct
    ]


def test_instrument_to_instrument_link_is_not_process_topology(tmp_path) -> None:
    from agentcad.models import (
        ConnectorElement,
        ConnectorEndpoint,
        Document,
        Point,
        SymbolElement,
    )

    symbols = SymbolRegistry()

    def symbol(element_id, symbol_key, x, tag):
        definition = symbols.get(symbol_key)
        return SymbolElement(
            id=element_id,
            symbol_key=symbol_key,
            position=Point(x=x, y=100),
            width=definition.width,
            height=definition.height,
            label=tag,
            properties={"tag": tag},
        )

    def port_point(element, port_id):
        definition = symbols.get(element.symbol_key)
        port = next(item for item in definition.ports if item.id == port_id)
        return Point(
            x=element.position.x + port.x * element.width / definition.width,
            y=element.position.y + port.y * element.height / definition.height,
        )

    pump = symbol("pump", "centrifugal_pump", 0, "P-101")
    first = symbol("pi1", "pressure_indicator", 250, "PI-101")
    second = symbol("pi2", "pressure_indicator", 500, "PI-102")
    process_point = port_point(pump, "discharge")
    first_point = port_point(first, "process")
    second_point = port_point(second, "process")
    process = ConnectorElement(
        id="process",
        points=[process_point, first_point],
        source=ConnectorEndpoint(element_id="pump", port_id="discharge", point=process_point),
        target=ConnectorEndpoint(element_id="pi1", port_id="process", point=first_point),
        medium="process",
        flow_direction="forward",
    )
    signal = ConnectorElement(
        id="instrument_link",
        points=[first_point, second_point],
        source=ConnectorEndpoint(element_id="pi1", port_id="process", point=first_point),
        target=ConnectorEndpoint(element_id="pi2", port_id="process", point=second_point),
        flow_direction="forward",
    )
    document = Document(
        id="instrument-link",
        name="Instrument link",
        revision=1,
        elements=[pump, first, second, process, signal],
    )
    artifacts = _artifacts(tmp_path, document)

    report = verify_rendered_readback(**artifacts)

    target = next(
        question
        for question in artifacts["quiz"].questions
        if question.query.get("subject") == "degree"
        and question.query.get("element_id") == "pi1"
    )
    assert target.ground_truth_json == "1"
    result = next(item for item in report.question_results if item.question_id == target.question_id)
    assert result.correct, result.answers
