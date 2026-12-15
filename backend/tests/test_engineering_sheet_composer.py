"""DTTN A3/A2/A1/A0 engineering frame governance and real SVG/PDF/DXF readback."""

from __future__ import annotations

from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from agentcad.annotation_layout import measure_annotation_quality
from agentcad.config import Settings
from agentcad.main import create_app


@pytest.fixture()
def client(tmp_path):
    app = create_app(
        Settings(database_path=tmp_path / "sheets.sqlite", frontend_dist=tmp_path, cors_origins=[])
    )
    with TestClient(app) as http:
        yield http


def _drawing():
    return {
        "name": "合成接口图",
        "task_id": "job-sheet-a3",
        "interfaces": [{"entity_id": "entry", "direction": "in", "destination": "前幅图给料区"}],
        "pipe_notes": {"link": "样例输送主管"},
        "spec": {
            "systems": [{"system_id": "s", "name": "合成系统"}],
            "entities": [
                {
                    "engineering_id": "entry",
                    "kind": "equipment",
                    "system_id": "s",
                    "tag": "IN-1",
                    "name": "上游来料口",
                    "symbol_key": "off_page_connector_in",
                },
                {
                    "engineering_id": "vessel",
                    "kind": "equipment",
                    "system_id": "s",
                    "tag": "V-1",
                    "name": "样例缓冲罐",
                    "symbol_key": "buffer_tank",
                },
            ],
            "connections": [
                {
                    "engineering_id": "link",
                    "source_engineering_id": "entry",
                    "source_port_id": "process",
                    "target_engineering_id": "vessel",
                    "target_port_id": "in",
                }
            ],
            "layout_intent": {"primary_flow_direction": "left_to_right"},
        },
    }


def _visible_svg_text(content: bytes) -> str:
    from xml.etree import ElementTree

    pieces: list[str] = []
    for node in ElementTree.fromstring(content).iter("{http://www.w3.org/2000/svg}text"):
        if node.text:
            pieces.append(node.text)
        for child in node:
            if child.text:
                pieces.append(child.text)
    return " ".join(pieces)


def test_a3_frame_has_zones_title_block_and_no_fabricated_signatures(client):
    payload = _drawing()
    payload["paper_size"] = "A3"
    result = client.post("/api/v2/agent/draw-spec", json=payload)
    assert result.status_code == 201, result.text
    receipt = result.json()
    assert receipt["canvas"] == {"width": 1587.0, "height": 1123.0}

    document = client.app.state.service.get_document(receipt["document_id"])
    text = _visible_svg_text(
        client.get(
            f"/api/v2/documents/{document.id}/agent/verified.svg?revision={document.revision}"
        ).content
    )
    for value in (
        "国家电投 SPIC",
        "电投钍能 DTTN",
        "合成接口图",
        "工程号",
        "图纸编号",
        "版次",
        "设计",
        "校核",
        "审核",
        "审定",
        "批准",
    ):
        assert value in text
    for zone in ("A", "B", "C", "D", "1", "2", "3", "4", "5", "6"):
        assert zone in text
    assert "签审" not in text
    element_ids = {el.id for el in document.elements}
    for sig_val_id in (
        "title_prepared_val",
        "title_checked_val",
        "title_reviewed_val",
        "title_approved_val",
    ):
        assert sig_val_id not in element_ids
    quality = measure_annotation_quality(document, client.app.state.service.symbols)
    assert quality.text_text_overlaps == 0
    assert quality.text_symbol_overlaps == 0
    assert quality.out_of_bounds_annotation_count == 0


def test_a2_title_block_uses_only_supplied_real_approval_values(client):
    from agentcad.harness import AgentHarnessService
    from agentcad.harness_models import (
        AgentSessionCreateRequest,
        ToolApprovalCreateRequest,
        ToolApprovalResolveRequest,
    )
    from agentcad.models import CreateDocumentRequest
    from agentcad.tool_registry import get_default_tool_registry

    service = client.app.state.service
    target = service.create_document(CreateDocumentRequest(name="title block target"))
    harness = AgentHarnessService(
        service=service, store=service.store, registry=get_default_tool_registry()
    )
    session = harness.create_session(
        AgentSessionCreateRequest(document_id=target.id, actor="human-reviewer")
    )
    approval = harness.request_approval(
        session.id,
        ToolApprovalCreateRequest(
            tool_name="draw_diagram_spec", document_id=target.id, intent={}
        ),
    )
    harness.resolve_approval(
        approval.id, ToolApprovalResolveRequest(approved=True, actor="人工批准者")
    )

    payload = _drawing()
    payload["paper_size"] = "A2"
    payload["title_block"] = {
        "project_name": "真实项目",
        "drawing_number": "PID-001",
        "revision": "A",
        "prepared_by": "人工编制者",
        "approved_by": "人工批准者",
        "approval_record_id": approval.id,
    }
    result = client.post("/api/v2/agent/draw-spec", json=payload)
    assert result.status_code == 201, result.text
    receipt = result.json()
    assert receipt["canvas"] == {"width": 2245.0, "height": 1587.0}
    document = client.app.state.service.get_document(receipt["document_id"])
    text = _visible_svg_text(
        client.get(
            f"/api/v2/documents/{document.id}/agent/verified.svg?revision={document.revision}"
        ).content
    )
    assert "真实项目" in text
    assert "PID-001" in text
    assert "A" in text
    assert "人工编制者" in text
    assert "人工批准者" in text
    assert "校核" in text
    assert "审核" in text
    element_ids = {el.id for el in document.elements}
    assert "title_checked_val" not in element_ids
    assert "title_reviewed_val" not in element_ids


def test_a3_svg_pdf_and_dxf_exports_read_back_without_clipping(client):
    payload = _drawing()
    payload["paper_size"] = "A3"
    result = client.post("/api/v2/agent/draw-spec", json=payload)
    assert result.status_code == 201, result.text
    document_id = result.json()["document_id"]

    svg = client.get(f"/api/v2/documents/{document_id}/export-v2.svg")
    assert svg.status_code == 200, svg.text
    assert "合成接口图" in _visible_svg_text(svg.content)

    pdf = client.get(f"/api/v2/documents/{document_id}/export-v2.pdf")
    assert pdf.status_code == 200, pdf.text
    reader = PdfReader(BytesIO(pdf.content))
    assert len(reader.pages) == 1
    assert float(reader.pages[0].mediabox.width) > 0
    pdf_text = reader.pages[0].extract_text()
    assert "DRAWINGTITLE" in "".join(pdf_text.split())
    assert "SHEET" in pdf_text

    dxf = client.get(f"/api/v2/documents/{document_id}/export-v2.dxf")
    assert dxf.status_code == 200, dxf.text
    from io import StringIO

    import ezdxf

    model = ezdxf.read(StringIO(dxf.text))
    auditor = model.audit()
    assert not auditor.errors
    text = " ".join(
        entity.dxf.text
        for entity in model.modelspace()
        if entity.dxftype() in {"TEXT", "MTEXT"}
    )
    assert "合成接口图" in text


def test_a3_rejects_content_that_overflows_the_paper_width() -> None:
    from agentcad.agent_drawing import AgentDrawingRequest
    from agentcad.engineering_sheet_composer import _finish_sheet
    from agentcad.models import AddElementOperation, Point, TextElement

    operations = [
        AddElementOperation(
            element=TextElement(id="too-wide", position=Point(x=1600, y=100), text="超宽内容")
        )
    ]
    request = AgentDrawingRequest(
        name="超宽测试",
        task_id="job-overflow",
        spec={},
        interfaces=[],
        paper_size="A3",
    )
    with pytest.raises(ValueError, match="宽度"):
        _finish_sheet(operations, 540, 100, request)


def test_signed_title_block_requires_a_real_human_approval_record(client) -> None:
    payload = _drawing()
    payload["title_block"] = {"approved_by": "伪造批准者"}
    result = client.post("/api/v2/agent/draw-spec", json=payload)
    assert result.status_code == 422
    assert client.get("/api/v2/documents").json() == []


def test_zone_ticks_never_enter_the_inner_drawing_area() -> None:
    from agentcad.engineering_sheet_composer import (
        PAPER_SIZES,
        dttn_frame_geometry,
        engineering_frame,
    )

    for paper_size in PAPER_SIZES:
        geom = dttn_frame_geometry(paper_size)
        operations = engineering_frame(paper_size, drawing_name="边框刻度")
        zone_lines = [
            operation.element
            for operation in operations
            if operation.element.id.startswith("zone_line_")
        ]
        if geom.zones is None:
            assert zone_lines == []
            continue
        cols, rows = geom.zones
        assert len(zone_lines) == 2 * (cols - 1) + 2 * (rows - 1)
        for line in zone_lines:
            assert min(line.start.x, line.end.x) >= geom.outer_left - 1e-6
            assert max(line.start.x, line.end.x) <= geom.outer_right + 1e-6
            assert min(line.start.y, line.end.y) >= geom.outer_top - 1e-6
            assert max(line.start.y, line.end.y) <= geom.outer_bottom + 1e-6
            enters_inner_x = (
                max(line.start.x, line.end.x) > geom.inner_left + 1e-6
                and min(line.start.x, line.end.x) < geom.inner_right - 1e-6
            )
            enters_inner_y = (
                max(line.start.y, line.end.y) > geom.inner_top + 1e-6
                and min(line.start.y, line.end.y) < geom.inner_bottom - 1e-6
            )
            assert not (enters_inner_x and enters_inner_y), (
                paper_size,
                line.id,
                line.start,
                line.end,
            )
