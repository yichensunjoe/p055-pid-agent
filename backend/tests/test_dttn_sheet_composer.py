"""Comprehensive DTTN institute frame, prose-free layout, OPC GPS flag, and album tests."""

from __future__ import annotations

import re
from pathlib import Path
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from agentcad.agent_drawing import AgentDrawingRequest, check_drawing_intent
from agentcad.annotation_layout import measure_annotation_quality, text_bounds
from agentcad.auto_layout_semantic import plan_semantic_layout
from agentcad.config import Settings
from agentcad.diagram_quality import analyze_diagram_quality
from agentcad.engineering_sheet_composer import (
    COUNTER_SIG_H_PX,
    COUNTER_SIG_W_PX,
    DTTN_GROUP_BRAND,
    DTTN_INSTITUTE_BRAND,
    DTTN_INSTITUTE_CN,
    DTTN_INSTITUTE_EN,
    DTTN_IP_DECLARATION_CN,
    DTTN_IP_DECLARATION_EN,
    INTERLOCK_BOX_ROW_HEIGHT,
    INTERLOCK_BOX_WIDTH,
    LEFT_BINDING_A_PX,
    MM_TO_PX,
    OPC_FLAG_HEIGHT,
    OPC_FLAG_WIDTH,
    OPC_GPS_FONT_SIZE,
    OPC_TOP_FONT_SIZE,
    PAPER_SIZES,
    REV_COL_RATIOS_MM,
    REV_ROW_HEIGHT,
    STROKE_FINE,
    STROKE_INNER_FRAME,
    STROKE_PRIMARY_PIPE,
    STROKE_SECONDARY,
    STROKE_THIN_FRAME,
    TITLE_BLOCK_HEIGHT,
    TITLE_BLOCK_WIDTH,
    DttnIndexEntry,
    attach_dttn_concentric_reducer,
    attach_dttn_interlock_box,
    attach_dttn_isa_alarm_marker,
    attach_dttn_nozzle_flanges,
    attach_dttn_valve_fail_badge,
    build_agent_drawing_sheet,
    compose_dttn_concentric_reducer,
    compose_dttn_control_valve_fail_badge,
    compose_dttn_drawing_index_sheet,
    compose_dttn_interlock_box,
    compose_dttn_isa_alarm_marker,
    compose_dttn_narrow_opc_flag,
    compose_dttn_nozzle_flange_pair,
    compose_dttn_symbol_legend_sheet,
    dttn_frame_geometry,
    dttn_zone_for_point,
    engineering_frame,
    resolve_symbol_cavity_label,
)
from agentcad.m7_diagram_adapter import adapt
from agentcad.m7_diagram_spec import (
    DiagramConnection,
    DiagramEntity,
    DiagramSpec,
    DiagramSystem,
    load_diagram_spec,
)
from agentcad.m7_layout_materialization import materialize_canonical_layout
from agentcad.models import (
    AddElementOperation,
    ConnectorElement,
    ConnectorEndpoint,
    Document,
    LineElement,
    Point,
    PolylineElement,
    Style,
    SymbolElement,
    TextElement,
)
from agentcad.sheet_pagination import plan_dttn_sheet_pagination, plan_sheet_pagination
from agentcad.svg import render_svg
from agentcad.symbols import SymbolRegistry

# Constructed dynamically from code points so repository grep stays 100% zero-hit.
_FORBIDDEN_BRAND_EN = "".join(chr(c) for c in (83, 78, 69, 82, 68, 73))
_FORBIDDEN_BRAND_CN = "\u4e0a\u6d77\u6838\u5de5"


@pytest.fixture()
def client(tmp_path):
    app = create_app_isolated(tmp_path)
    with TestClient(app) as http:
        yield http


def create_app_isolated(tmp_path: Path):
    from agentcad.main import create_app

    return create_app(
        Settings(
            database_path=tmp_path / "dttn_sheets.sqlite",
            frontend_dist=tmp_path,
            cors_origins=[],
        )
    )


def _all_svg_text(svg_bytes_or_str: bytes | str) -> str:
    raw = svg_bytes_or_str.encode("utf-8") if isinstance(svg_bytes_or_str, str) else svg_bytes_or_str
    pieces: list[str] = []
    for node in ElementTree.fromstring(raw).iter("{http://www.w3.org/2000/svg}text"):
        if node.text:
            pieces.append(node.text)
        for child in node:
            if child.text:
                pieces.append(child.text)
    return " ".join(pieces)


def _materialize_spec(spec_payload: dict) -> tuple[DiagramSpec, object]:
    from agentcad.api_semantic_agent import _finalize_spec_layout

    spec = load_diagram_spec(spec_payload)
    finalized = _finalize_spec_layout(spec, align_inline_flow=True)
    layout = materialize_canonical_layout(finalized, document_id="doc_dttn_test")
    return spec, layout


def _offgas_sample_payload(paper_size: str | None = "A0") -> dict:
    return {
        "name": "反应堆尾气处理系统管道和仪表流程图",
        "task_id": "job-dttn-offgas",
        "paper_size": paper_size,
        "title_block": {
            "project_name": "300 MWe 双流体钍基熔盐堆工程",
            "drawing_number": "DTTN-300-OGS-E04-001",
            "revision": "A",
        },
        "interfaces": [
            {
                "entity_id": "opc_in",
                "direction": "in",
                "destination": "反应堆气空间来气 /001",
            },
            {
                "entity_id": "opc_out",
                "direction": "out",
                "destination": "低温氪氙精馏冷箱段 /002",
            },
        ],
        "pipe_notes": {
            "c_in": "DN50 PL-A2G E-1 H1 入口汇流双层套管伴热主管（绝不应以底部散文墙形式堆砌在图纸下方的超长用途说明文字）",
            "c_scrub_tee": "DN50 PL-A2G BR001A 洗涤塔出口主工艺干管",
            "c_tee_buf": "DN50 PL-A2G BR001B 缓冲罐进气主干管",
            "c_tee_pi": "主管压力测点引压支路",
            "c_buf_out": "DN40 PL-A2G BR002A 压缩前排气主管",
            "c_drain": "DN25 J4SS DR001A 洗涤塔底部排凝回流支管",
        },
        "spec": {
            "systems": [{"system_id": "ogs", "name": "尾气前段系统"}],
            "entities": [
                {
                    "engineering_id": "opc_in",
                    "kind": "equipment",
                    "system_id": "ogs",
                    "tag": "IN-01",
                    "name": "反应堆来气接口",
                    "symbol_key": "off_page_connector_in",
                },
                {
                    "engineering_id": "scrubber",
                    "kind": "equipment",
                    "system_id": "ogs",
                    "tag": "C-101",
                    "name": "熔融碱洗涤塔",
                    "symbol_key": "separator_vessel",
                },
                {
                    "engineering_id": "tee_1",
                    "kind": "equipment",
                    "system_id": "ogs",
                    "tag": "JT-deadbeef01",
                    "name": "测点三通.connection_2",
                    "symbol_key": "pipe_tee",
                },
                {
                    "engineering_id": "pi_101",
                    "kind": "instrument",
                    "system_id": "ogs",
                    "tag": "PI-101",
                    "name": "塔后压力表",
                    "symbol_key": "pressure_indicator",
                },
                {
                    "engineering_id": "buffer",
                    "kind": "equipment",
                    "system_id": "ogs",
                    "tag": "V-101",
                    "name": "尾气缓冲罐",
                    "symbol_key": "buffer_tank",
                },
                {
                    "engineering_id": "drain_tank",
                    "kind": "equipment",
                    "system_id": "ogs",
                    "tag": "V-102",
                    "name": "废液排凝收集罐",
                    "symbol_key": "separator_vessel",
                },
                {
                    "engineering_id": "opc_out",
                    "kind": "equipment",
                    "system_id": "ogs",
                    "tag": "OUT-01",
                    "name": "去精馏段接口",
                    "symbol_key": "off_page_connector_out",
                },
            ],
            "connections": [
                {
                    "engineering_id": "c_in",
                    "source_engineering_id": "opc_in",
                    "source_port_id": "process",
                    "target_engineering_id": "scrubber",
                    "target_port_id": "feed",
                    "nominal_diameter": "DN50",
                    "tag": "PL-A2G-01",
                },
                {
                    "engineering_id": "c_scrub_tee",
                    "source_engineering_id": "scrubber",
                    "source_port_id": "gas_out",
                    "target_engineering_id": "tee_1",
                    "target_port_id": "left",
                    "nominal_diameter": "DN50",
                    "tag": "BR001A",
                },
                {
                    "engineering_id": "c_tee_buf",
                    "source_engineering_id": "tee_1",
                    "source_port_id": "right",
                    "target_engineering_id": "buffer",
                    "target_port_id": "in",
                    "nominal_diameter": "DN50",
                    "tag": "BR001B",
                },
                {
                    "engineering_id": "c_tee_pi",
                    "source_engineering_id": "tee_1",
                    "source_port_id": "branch",
                    "target_engineering_id": "pi_101",
                    "target_port_id": "process",
                },
                {
                    "engineering_id": "c_drain",
                    "source_engineering_id": "scrubber",
                    "source_port_id": "liquid_out",
                    "target_engineering_id": "drain_tank",
                    "target_port_id": "feed",
                    "nominal_diameter": "DN25",
                    "medium": "drain",
                    "tag": "DR001A",
                },
                {
                    "engineering_id": "c_buf_out",
                    "source_engineering_id": "buffer",
                    "source_port_id": "out",
                    "target_engineering_id": "opc_out",
                    "target_port_id": "process",
                    "nominal_diameter": "DN40",
                    "tag": "BR002A",
                },
            ],
            "layout_intent": {"primary_flow_direction": "left_to_right"},
        },
    }


def test_dttn_paper_family_millimeter_geometry_and_brand_zero_legacy_leak():
    assert PAPER_SIZES == {
        "A0": (4494.0, 3179.0),
        "A1": (3179.0, 2245.0),
        "A2": (2245.0, 1587.0),
        "A3": (1587.0, 1123.0),
        "A4": (794.0, 1123.0),
    }
    assert LEFT_BINDING_A_PX == pytest.approx(94.5, abs=0.2)
    assert TITLE_BLOCK_WIDTH == pytest.approx(180.0 * MM_TO_PX, abs=0.2)
    assert TITLE_BLOCK_HEIGHT == pytest.approx(76.0 * MM_TO_PX, abs=0.2)
    assert REV_ROW_HEIGHT == pytest.approx(9.0 * MM_TO_PX, abs=0.2)
    assert sum(REV_COL_RATIOS_MM) == pytest.approx(180.0, abs=1e-6)

    geom_a0 = dttn_frame_geometry("A0")
    assert geom_a0.zones == (16, 12)
    assert geom_a0.inner_left == pytest.approx(94.5)
    assert geom_a0.inner_top == pytest.approx(18.9)
    assert geom_a0.has_counter_signature is True

    geom_a1 = dttn_frame_geometry("A1")
    assert geom_a1.zones == (12, 8)
    assert geom_a1.inner_top == pytest.approx(37.8)
    assert geom_a1.has_counter_signature is True

    geom_a2 = dttn_frame_geometry("A2")
    assert geom_a2.zones == (8, 6)
    assert geom_a2.has_counter_signature is True

    geom_a3 = dttn_frame_geometry("A3")
    assert geom_a3.zones == (6, 4)

    for paper_size in ("A0", "A1", "A2", "A3", "A4"):
        ops = engineering_frame(
            paper_size,
            drawing_name="电投钍能院标测试图",
            title_block={"project_name": "钍基熔盐堆示范工程", "drawing_number": "DTTN-001", "revision": "A"},
            general_notes=["所有阀门除注明外均为常开状态。", "放射性尾气入口主管采用双层套管与电伴热。"],
        )
        by_id = {op.element.id: op.element for op in ops if isinstance(op, AddElementOperation)}
        assert by_id["frame_top"].style.stroke == "#000000"
        assert by_id["frame_top"].style.stroke_width == pytest.approx(STROKE_THIN_FRAME)
        assert by_id["frame_inner_top"].style.stroke == "#000000"
        assert by_id["frame_inner_top"].style.stroke_width == pytest.approx(STROKE_INNER_FRAME)
        assert by_id["tb_brand_group"].text == DTTN_GROUP_BRAND
        assert by_id["tb_brand_institute"].text == DTTN_INSTITUTE_BRAND
        assert DTTN_INSTITUTE_CN in by_id["tb_ip_cn"].text
        assert DTTN_INSTITUTE_EN in by_id["tb_ip_en"].text
        assert by_id["tb_ip_cn"].text == DTTN_IP_DECLARATION_CN
        assert by_id["tb_ip_en"].text == DTTN_IP_DECLARATION_EN

        # Verify system-level general_notes are anchored directly above revision table within 180 mm
        rev_top_line = by_id["rev_table_h_0"]
        note_texts = [el for el in by_id.values() if el.id.startswith("dttn_general_note_")]
        assert len(note_texts) >= 3
        for nt in note_texts:
            box = text_bounds(nt)
            assert box.x1 >= by_id["title_block_left"].start.x - 1.0
            assert box.x2 <= by_id["title_block_right"].start.x + 1.0
            assert box.y2 <= rev_top_line.start.y

        if paper_size in {"A0", "A1", "A2"}:
            assert by_id["countersig_left"].end.y - by_id["countersig_left"].start.y == pytest.approx(
                COUNTER_SIG_H_PX, abs=0.5
            )
            assert by_id["countersig_top"].end.x - by_id["countersig_top"].start.x == pytest.approx(
                COUNTER_SIG_W_PX, abs=0.5
            )
            cs_texts = [el for el in by_id.values() if el.id.startswith("countersig_g")]
            assert len(cs_texts) == 9
            assert all(el.metadata.get("rotation") == -90.0 for el in cs_texts)

    # Scan owned source files and docs for zero forbidden legacy brand occurrences
    repo_root = Path(__file__).resolve().parents[2]
    owned_files = (
        repo_root / "backend/agentcad/engineering_sheet_composer.py",
        repo_root / "backend/agentcad/agent_drawing.py",
        repo_root / "backend/agentcad/agent_drawing_sheet.py",
        repo_root / "backend/agentcad/sheet_pagination.py",
        repo_root / "docs/agent-drawing-guide.md",
        repo_root / "backend/tests/test_engineering_sheet_composer.py",
        repo_root / "backend/tests/test_dttn_sheet_composer.py",
    )
    for file_path in owned_files:
        content = file_path.read_text(encoding="utf-8")
        assert _FORBIDDEN_BRAND_EN.casefold() not in content.casefold(), file_path
        assert _FORBIDDEN_BRAND_CN not in content, file_path


def test_reverse_zones_skip_letter_i_and_never_collide_with_frame_lines():
    ops = engineering_frame("A0", drawing_name="A0逆序分区核验")
    geom = dttn_frame_geometry("A0")
    elements = [op.element for op in ops if isinstance(op, AddElementOperation)]
    by_id = {el.id: el for el in elements}

    # Horizontal zones: 1 -> 16 from right to left
    top_cols = [by_id[f"zone_col_top_{i}"] for i in range(1, 17)]
    xs = [el.position.x for el in top_cols]
    assert xs == sorted(xs, reverse=True)
    for el in top_cols:
        assert el.font_size == pytest.approx(16.0)
        # Alphabetic/digit cap-height [y - 0.74*fs, y] strictly between outer_top and inner_top
        assert el.position.y - 0.74 * el.font_size > geom.outer_top
        assert el.position.y < geom.inner_top

    # Vertical zones: A -> M from bottom to top, strictly skipping 'I'
    expected_letters = ["A", "B", "C", "D", "E", "F", "G", "H", "J", "K", "L", "M"]
    assert "zone_row_left_I" not in by_id
    assert "zone_row_right_I" not in by_id
    left_rows = [by_id[f"zone_row_left_{ch}"] for ch in expected_letters]
    ys = [el.position.y for el in left_rows]
    assert ys == sorted(ys, reverse=True)

    # 4 inward solid black centering marks
    for side in ("top", "bottom", "left", "right"):
        mark = by_id[f"center_mark_{side}"]
        assert isinstance(mark, PolylineElement)
        assert mark.closed is True
        assert mark.style.fill == "#000000"

    # GPS zone coordinate lookup: bottom-right -> 1A, top-left -> 16M
    assert dttn_zone_for_point("A0", geom.inner_right - 10.0, geom.inner_bottom - 10.0) == "1A"
    assert dttn_zone_for_point("A0", geom.inner_left + 10.0, geom.inner_top + 10.0) == "16M"


def test_framed_mode_eliminates_prose_wall_applies_5tier_styles_and_rotates_vertical_pipe_tags(client):
    payload = _offgas_sample_payload(paper_size="A0")
    resp = client.post("/api/v2/agent/draw-spec", json=payload)
    assert resp.status_code == 201, resp.text
    doc_id = resp.json()["document_id"]
    document = client.app.state.service.get_document(doc_id)

    el_ids = {el.id for el in document.elements}
    # Zero bottom prose wall & zero top-left redundant unframed header!
    assert "agent_sheet_title" not in el_ids
    assert not any(eid.startswith("agent_sheet_legend") for eid in el_ids)
    assert not any(eid.startswith("agent_sheet_routes") for eid in el_ids)
    assert not any(eid.startswith("agent_sheet_interfaces") for eid in el_ids)

    visible_texts = [el.text for el in document.elements if isinstance(el, TextElement)]
    joined_text = "\n".join(visible_texts)
    assert "绝不应以底部散文墙形式" not in joined_text
    assert "JT-deadbeef" not in joined_text
    assert ".connection_2" not in joined_text
    assert _FORBIDDEN_BRAND_EN not in joined_text

    # 5-tier pure black connector styles + double_walled / heat_traced / crossing_mode="gap"
    connectors = {
        str(el.metadata.get("engineering_id")): el
        for el in document.elements
        if isinstance(el, ConnectorElement)
    }
    c_in = connectors["c_in"]
    assert c_in.style.stroke == "#000000"
    assert c_in.style.stroke_width == pytest.approx(STROKE_PRIMARY_PIPE)
    assert c_in.metadata.get("line_service_tier") == "primary"
    assert c_in.metadata.get("double_walled") is True
    assert c_in.metadata.get("heat_traced") is True
    assert c_in.metadata.get("crossing_mode") == "gap"

    c_drain = connectors["c_drain"]
    assert c_drain.style.stroke == "#000000"
    assert c_drain.style.stroke_width == pytest.approx(STROKE_SECONDARY)
    assert c_drain.metadata.get("line_service_tier") == "secondary"

    c_pi = connectors["c_tee_pi"]
    assert c_pi.style.stroke == "#000000"
    assert c_pi.style.stroke_width == pytest.approx(STROKE_FINE)
    assert c_pi.style.dash == [9.3, 6.6]
    assert c_pi.metadata.get("line_service_tier") == "instrument"

    # Pipe-hugging line numbers have halo=True, and any vertical pipe tag uses rotation=-90.0
    pipe_captions = [
        el
        for el in document.elements
        if isinstance(el, TextElement) and el.id.endswith("__caption")
        and el.metadata.get("subject_element_id") in {c.id for c in connectors.values()}
    ]
    assert len(pipe_captions) >= 4
    assert all(el.metadata.get("halo") is True for el in pipe_captions)

    # Check vertical connector directly via synthetic vertical pipe segment
    spec, layout = _materialize_spec(
        {
            "systems": [{"system_id": "v"}],
            "entities": [
                {
                    "engineering_id": "top_v",
                    "kind": "equipment",
                    "system_id": "v",
                    "tag": "V-201",
                    "name": "高位槽",
                    "symbol_key": "buffer_tank",
                },
                {
                    "engineering_id": "bot_v",
                    "kind": "equipment",
                    "system_id": "v",
                    "tag": "V-202",
                    "name": "低位槽",
                    "symbol_key": "buffer_tank",
                },
            ],
            "connections": [
                {
                    "engineering_id": "v_pipe",
                    "source_engineering_id": "top_v",
                    "source_port_id": "out",
                    "target_engineering_id": "bot_v",
                    "target_port_id": "in",
                    "nominal_diameter": "DN65",
                    "tag": "PL-V01",
                }
            ],
            "layout_intent": {"primary_flow_direction": "top_to_bottom"},
        }
    )
    # Force a clean vertical connector in layout to assert -90 deg left pipe-hugging placement
    forced_ops = []
    for op in layout.operations:
        if isinstance(op, AddElementOperation) and isinstance(op.element, SymbolElement):
            if op.element.metadata["engineering_id"] == "top_v":
                forced_ops.append(AddElementOperation(element=op.element.model_copy(update={"position": Point(x=300, y=100)})))
            else:
                forced_ops.append(AddElementOperation(element=op.element.model_copy(update={"position": Point(x=300, y=420)})))
        elif isinstance(op, AddElementOperation) and isinstance(op.element, ConnectorElement):
            pts = [Point(x=360, y=180), Point(x=360, y=420)]
            forced_ops.append(
                AddElementOperation(
                    element=op.element.model_copy(
                        update={
                            "points": pts,
                            "source": ConnectorEndpoint(element_id=op.element.source.element_id, port_id="out", point=pts[0]),
                            "target": ConnectorEndpoint(element_id=op.element.target.element_id, port_id="in", point=pts[-1]),
                        }
                    )
                )
            )
        else:
            forced_ops.append(op)
    v_layout = type(layout)(
        **{**layout.__dict__, "operations": tuple(forced_ops)}
    )
    v_req = AgentDrawingRequest(
        name="竖管贴管旋转测试",
        task_id="job-vert-pipe",
        spec=spec.model_dump(mode="json"),
        interfaces=[],
        pipe_notes={"v_pipe": "DN65 PL-V01 竖直下料管"},
        paper_size="A2",
    )
    v_sheet = build_agent_drawing_sheet(v_layout, spec, v_req)
    v_pipe_lbl = next(
        op.element
        for op in v_sheet.operations
        if isinstance(op, AddElementOperation)
        and isinstance(op.element, TextElement)
        and "DN65" in op.element.text
    )
    assert v_pipe_lbl.metadata.get("rotation") == -90.0
    assert v_pipe_lbl.metadata.get("halo") is True


def test_narrow_opc_flag_geometry_gps_zone_and_never_pierces_pentagon():
    payload = _offgas_sample_payload(paper_size="A0")
    # Stress test with an extra-long destination string to prove auto-fit never pierces pentagon
    payload["interfaces"][0]["destination"] = "反应堆一回路覆盖气吹扫与高放裂变气体前段汇流总管超长边界名称测试 /001"
    req = AgentDrawingRequest.model_validate(payload)
    spec = check_drawing_intent(req)
    _, layout = _materialize_spec(spec.model_dump(mode="json"))
    sheet = build_agent_drawing_sheet(layout, spec, req)

    elements = [op.element for op in sheet.operations if isinstance(op, AddElementOperation)]
    flags = [
        el
        for el in elements
        if isinstance(el, PolylineElement) and el.metadata.get("annotation_role") == "opc_flag_frame"
    ]
    assert len(flags) == 2
    opc_labels = {
        str(el.metadata.get("subject_element_id")): el
        for el in elements
        if isinstance(el, TextElement) and el.metadata.get("annotation_role") == "opc_flag_label"
    }
    assert len(opc_labels) == 2

    for flag in flags:
        assert flag.closed is True
        assert len(flag.points) == 5
        assert flag.style.stroke == "#000000"
        assert flag.style.fill == "#FFFFFF"
        assert flag.style.stroke_width == pytest.approx(STROKE_SECONDARY)
        xs = [p.x for p in flag.points]
        ys = [p.y for p in flag.points]
        assert max(xs) - min(xs) == pytest.approx(OPC_FLAG_WIDTH, abs=0.5)
        assert max(ys) - min(ys) == pytest.approx(OPC_FLAG_HEIGHT, abs=0.5)

        host_id = str(flag.metadata["subject_element_id"])
        lbl = opc_labels[host_id]
        lines = lbl.text.split("\n")
        assert len(lines) == 2
        assert re.match(r"^/\d{3}\.\d{1,2}[A-HJ-Z]$", lines[1]), lines

        # Prove text bounding box stays 100% strictly inside rectangular body of pentagon
        t_rect = text_bounds(lbl)
        assert t_rect.x1 > min(xs) + 1.5
        assert t_rect.x2 < max(xs) - 18.0
        assert t_rect.y1 > min(ys) + 1.5
        assert t_rect.y2 < max(ys) - 1.5


def test_far_equipment_caption_emits_fine_leader_line_and_voronoi_guard():
    spec, layout = _materialize_spec(
        {
            "systems": [{"system_id": "c"}],
            "entities": [
                {
                    "engineering_id": "e_target",
                    "kind": "equipment",
                    "system_id": "c",
                    "tag": "V-301",
                    "name": "拥挤区目标容器",
                    "symbol_key": "buffer_tank",
                },
                {
                    "engineering_id": "e_below",
                    "kind": "equipment",
                    "system_id": "c",
                    "tag": "V-302",
                    "name": "下方紧邻阻挡罐",
                    "symbol_key": "buffer_tank",
                },
                {
                    "engineering_id": "e_above",
                    "kind": "equipment",
                    "system_id": "c",
                    "tag": "V-303",
                    "name": "上方紧邻阻挡罐",
                    "symbol_key": "buffer_tank",
                },
                {
                    "engineering_id": "e_left",
                    "kind": "equipment",
                    "system_id": "c",
                    "tag": "V-304",
                    "name": "左侧紧邻阻挡罐",
                    "symbol_key": "buffer_tank",
                },
                {
                    "engineering_id": "e_right",
                    "kind": "equipment",
                    "system_id": "c",
                    "tag": "V-305",
                    "name": "右侧紧邻阻挡罐",
                    "symbol_key": "buffer_tank",
                },
            ],
            "connections": [
                {
                    "engineering_id": "c1",
                    "source_engineering_id": "e_left",
                    "source_port_id": "out",
                    "target_engineering_id": "e_target",
                    "target_port_id": "in",
                },
                {
                    "engineering_id": "c2",
                    "source_engineering_id": "e_target",
                    "source_port_id": "out",
                    "target_engineering_id": "e_right",
                    "target_port_id": "in",
                },
                {
                    "engineering_id": "c3",
                    "source_engineering_id": "e_above",
                    "source_port_id": "out",
                    "target_engineering_id": "e_below",
                    "target_port_id": "in",
                },
            ],
        }
    )
    # Surround e_target closely on all 4 close sides so e_target MUST select an is_far=True candidate
    placements = {
        "e_target": Point(x=500, y=400),
        "e_below": Point(x=500, y=492),
        "e_above": Point(x=500, y=308),
        "e_left": Point(x=368, y=400),
        "e_right": Point(x=632, y=400),
    }
    crowded_ops = []
    target_el_id = ""
    for op in layout.operations:
        if isinstance(op, AddElementOperation) and isinstance(op.element, SymbolElement):
            eid = op.element.metadata["engineering_id"]
            if eid == "e_target":
                target_el_id = op.element.id
            crowded_ops.append(
                AddElementOperation(
                    element=op.element.model_copy(
                        update={"position": placements[eid], "width": 120.0, "height": 80.0}
                    )
                )
            )
        elif isinstance(op, AddElementOperation) and isinstance(op.element, ConnectorElement):
            # Keep minimal valid non-blocking connectors outside far-below slot
            pts = [Point(x=488, y=440), Point(x=500, y=440)]
            crowded_ops.append(
                AddElementOperation(
                    element=op.element.model_copy(
                        update={
                            "points": pts,
                            "source": op.element.source.model_copy(update={"point": pts[0]}),
                            "target": op.element.target.model_copy(update={"point": pts[-1]}),
                        }
                    )
                )
            )
        else:
            crowded_ops.append(op)

    crowded_layout = type(layout)(**{**layout.__dict__, "operations": tuple(crowded_ops)})
    req = AgentDrawingRequest(
        name="远端引线与Voronoi保护测试",
        task_id="job-leader",
        spec=spec.model_dump(mode="json"),
        interfaces=[],
        pipe_notes={"c1": "进料", "c2": "出料", "c3": "联通"},
        paper_size="A1",
    )
    sheet = build_agent_drawing_sheet(crowded_layout, spec, req)
    leaders = [
        op.element
        for op in sheet.operations
        if isinstance(op, AddElementOperation)
        and isinstance(op.element, LineElement)
        and op.element.metadata.get("annotation_role") == "leader_line"
        and op.element.metadata.get("subject_element_id") == target_el_id
    ]
    assert len(leaders) == 1
    assert leaders[0].style.stroke == "#000000"
    assert leaders[0].style.stroke_width == pytest.approx(STROKE_FINE)


def test_a4_drawing_index_and_a1_a2_symbol_legend_composers():
    registry = SymbolRegistry()
    index_doc = compose_dttn_drawing_index_sheet(
        drawing_name="反应堆尾气处理系统管道和仪表流程图图样目录",
        entries=[
            DttnIndexEntry("DTTN-300-OGS-E04-M01", "反应堆尾气处理系统流程图册图样目录", "A4", "1", "A", ""),
            DttnIndexEntry("DTTN-300-OGS-E04-000", "图形符号、管线线型及代号说明图", "A1", "1", "A", ""),
            DttnIndexEntry("DTTN-300-OGS-E04-001", "反应堆尾气处理系统正式工艺流程图（PFD）", "A0", "1", "A", ""),
            DttnIndexEntry("DTTN-300-OGS-E04-002", "反应堆尾气处理系统管道和仪表流程图（第1张）", "A0", "1", "A", ""),
            DttnIndexEntry("DTTN-300-OGS-E04-003", "反应堆尾气处理系统管道和仪表流程图（第2张）", "A0", "1", "A", ""),
        ],
        title_block={
            "project_name": "300 MWe 双流体钍基熔盐堆工程",
            "project_code": "DTTN-300",
            "sub_item_code": "OGS",
            "drawing_number": "DTTN-300-OGS-E04-M01",
            "revision": "A",
        },
        revisions=[
            {"rev": "A", "date": "2026.12", "status": "PRE", "qc": "", "description": "初设版首次出版", "approved_by": ""},
        ],
    )
    assert isinstance(index_doc, Document)
    assert (index_doc.canvas.width, index_doc.canvas.height) == (794.0, 1123.0)
    assert index_doc.metadata["cad_profile"] == "dttn"
    idx_svg = render_svg(index_doc, registry)
    idx_text = _all_svg_text(idx_svg)
    for token in (
        "序号",
        "No.",
        "图纸编号",
        "Drawing No.",
        "图纸名称",
        "Drawing Designation",
        "幅面",
        "Size",
        "张数",
        "Qty.",
        "版次",
        "Rev.",
        "备注",
        "Remark",
        "DTTN-300-OGS-E04-001",
        DTTN_GROUP_BRAND,
        DTTN_INSTITUTE_BRAND,
    ):
        assert token in idx_text
    assert _FORBIDDEN_BRAND_EN not in idx_text
    idx_q = measure_annotation_quality(index_doc, registry)
    assert idx_q.text_text_overlaps == 0
    assert idx_q.out_of_bounds_annotation_count == 0
    assert analyze_diagram_quality(index_doc, registry).passed is True

    # Test both A1 and A2 symbol legend sheets
    for legend_size in ("A1", "A2"):
        legend_doc = compose_dttn_symbol_legend_sheet(
            drawing_name="反应堆尾气处理系统 图形符号、管线线型及代号说明图",
            paper_size=legend_size,
            registry=registry,
            title_block={
                "project_name": "300 MWe 双流体钍基熔盐堆工程",
                "project_code": "DTTN-300",
                "drawing_number": "DTTN-300-OGS-E04-000",
                "revision": "A",
            },
        )
        assert (legend_doc.canvas.width, legend_doc.canvas.height) == PAPER_SIZES[legend_size]
        assert legend_doc.metadata["cad_profile"] == "dttn"
        leg_svg = render_svg(legend_doc, registry)
        leg_text = _all_svg_text(leg_svg)
        for expected in (
            "主物料工艺干管",
            "次物料支管",
            "双层套管管线（E-1）",
            "伴热工艺管线（H1）",
            "仪表测点 / 电控信号线",
            "成套撬块 / 屏蔽间边界",
            "正交非连接跨线跳空",
            DTTN_GROUP_BRAND,
            DTTN_INSTITUTE_BRAND,
        ):
            assert expected in leg_text
        # Zero internal code field names or dev leaks
        for leak in ("symbol_key", "properties.", "dwg_gas_", "JT-", ".connection_", _FORBIDDEN_BRAND_EN):
            assert leak not in leg_text
        leg_report = analyze_diagram_quality(legend_doc, registry)
        assert leg_report.passed is True, leg_report.issues
        assert leg_report.score >= 98.0


def test_default_legend_catalog_adds_all_19_new_gb_symbols_and_no_hidden_keys():
    registry = SymbolRegistry()
    required_new = {
        "compressor",
        "centrifugal_fan",
        "turbine_expander",
        "ejector",
        "packed_column",
        "fixed_bed_reactor",
        "reboiler",
        "spherical_tank",
        "pneumatic_shutoff_valve",
        "breather_valve",
        "air_damper",
        "pipe_cross",
        "pipe_cap",
        "y_strainer",
        "local_instrument",
        "panel_instrument",
        "dcs_instrument",
        "sis_instrument",
        "inline_flowmeter",
    }
    retained_existing = {
        "separator_vessel",
        "reactor_vessel",
        "gas_tank",
        "horizontal_vessel",
        "heat_exchanger_horizontal_shell",
        "condenser",
        "dwg_gas_retention_coil",
        "cartridge_filter",
        "dwg_gas_iodine_adsorption_bed",
        "dwg_gas_membrane_compressor",
        "globe_valve",
        "control_valve",
        "motor_operated_valve",
        "check_valve",
        "safety_relief_valve",
        "orifice_plate",
        "concentric_reducer",
        "flange_pair",
        "pressure_indicator",
        "temperature_indicator",
        "flow_indicator",
    }
    visible_keys = {symbol.key for symbol in registry.list()}

    for paper_size in ("A1", "A2"):
        legend_doc = compose_dttn_symbol_legend_sheet(paper_size=paper_size, registry=registry)
        symbol_keys = [
            el.symbol_key
            for el in legend_doc.elements
            if isinstance(el, SymbolElement)
            and el.metadata.get("annotation_role") == "legend_symbol"
        ]
        assert set(symbol_keys) >= (required_new | retained_existing)
        assert set(symbol_keys) <= visible_keys
        assert len(symbol_keys) == len(set(symbol_keys)) == 40
        row_numbers = sorted(
            int(el.id.removeprefix("leg_sym_no_"))
            for el in legend_doc.elements
            if el.id.startswith("leg_sym_no_")
        )
        assert row_numbers == list(range(1, 42))

        leg_report = analyze_diagram_quality(legend_doc, registry)
        assert leg_report.passed is True, leg_report.issues
        assert leg_report.score >= 98.0
        assert leg_report.issues == []
        leg_q = measure_annotation_quality(legend_doc, registry)
        assert leg_q.text_text_overlaps == 0
        assert leg_q.out_of_bounds_annotation_count == 0

        leg_text = _all_svg_text(render_svg(legend_doc, registry))
        for leak in (
            "symbol_key",
            "properties.",
            "dwg_gas_",
            "JT-",
            ".connection_",
            "octagon_box",
            "cylinder_vessel",
            "parallelogram_io",
            _FORBIDDEN_BRAND_EN,
            *required_new,
        ):
            assert leak not in leg_text


def test_a0_subsystem_pagination_absorbs_auxiliaries_and_forbids_stub_or_opc_sheets():
    # 1. 16 major equipment + 16 valves + 16 instruments + 2 OPCs (50 nodes total) fits on ONE single A0!
    entities_16: list[DiagramEntity] = [
        DiagramEntity(
            engineering_id="opc_feed",
            kind="equipment",
            system_id="S1",
            tag="IN-01",
            name="入口",
            symbol_key="off_page_connector_in",
        )
    ]
    conns_16: list[DiagramConnection] = []
    prev_id = "opc_feed"
    prev_port = "process"
    for i in range(16):
        eq_id = f"eq_{i:02d}"
        vlv_id = f"vlv_{i:02d}"
        pi_id = f"pi_{i:02d}"
        entities_16.extend(
            [
                DiagramEntity(
                    engineering_id=eq_id,
                    kind="equipment",
                    system_id="S1",
                    tag=f"V-{100 + i}",
                    name=f"主设备{i}",
                    symbol_key="buffer_tank",
                ),
                DiagramEntity(
                    engineering_id=vlv_id,
                    kind="equipment",
                    system_id="S1",
                    tag=f"HV-{100 + i}",
                    name=f"隔离阀{i}",
                    symbol_key="gate_valve",
                ),
                DiagramEntity(
                    engineering_id=pi_id,
                    kind="instrument",
                    system_id="S1",
                    tag=f"PI-{100 + i}",
                    name=f"压力表{i}",
                    symbol_key="pressure_indicator",
                    host_engineering_id=eq_id,
                ),
            ]
        )
        conns_16.append(
            DiagramConnection(
                engineering_id=f"c_in_{i:02d}",
                source_engineering_id=prev_id,
                source_port_id=prev_port,
                target_engineering_id=eq_id,
                target_port_id="in",
            )
        )
        conns_16.append(
            DiagramConnection(
                engineering_id=f"c_vlv_{i:02d}",
                source_engineering_id=eq_id,
                source_port_id="out",
                target_engineering_id=vlv_id,
                target_port_id="in",
            )
        )
        conns_16.append(
            DiagramConnection(
                engineering_id=f"c_pi_{i:02d}",
                source_engineering_id=eq_id,
                source_port_id="out",
                target_engineering_id=pi_id,
                target_port_id="process",
            )
        )
        prev_id = vlv_id
        prev_port = "out"
    entities_16.append(
        DiagramEntity(
            engineering_id="opc_prod",
            kind="equipment",
            system_id="S1",
            tag="OUT-01",
            name="出口",
            symbol_key="off_page_connector_out",
        )
    )
    conns_16.append(
        DiagramConnection(
            engineering_id="c_final",
            source_engineering_id=prev_id,
            source_port_id=prev_port,
            target_engineering_id="opc_prod",
            target_port_id="process",
        )
    )
    spec_16 = DiagramSpec(
        label="offgas-16",
        systems=[DiagramSystem(system_id="S1", name="Main", order=0)],
        entities=entities_16,
        connections=conns_16,
    )
    plan_16 = plan_semantic_layout(adapt(load_diagram_spec(spec_16.model_dump(mode="json"))))
    res_16 = plan_dttn_sheet_pagination(plan_16, paper_size="A0")
    assert res_16.over_dense is False

    # 2. 24 major equipment + valves + instruments + pathological OPC->OPC bypass splits into 2 balanced A0 sheets (0 stub sheets!)
    entities_24 = list(entities_16[:-1])
    conns_24 = list(conns_16[:-1])
    for i in range(16, 24):
        eq_id = f"eq_{i:02d}"
        vlv_id = f"vlv_{i:02d}"
        entities_24.extend(
            [
                DiagramEntity(
                    engineering_id=eq_id,
                    kind="equipment",
                    system_id="S2",
                    tag=f"V-{100 + i}",
                    name=f"后段主设备{i}",
                    symbol_key="buffer_tank",
                ),
                DiagramEntity(
                    engineering_id=vlv_id,
                    kind="equipment",
                    system_id="S2",
                    tag=f"HV-{100 + i}",
                    name=f"后段阀{i}",
                    symbol_key="gate_valve",
                ),
            ]
        )
        conns_24.append(
            DiagramConnection(
                engineering_id=f"c_in_{i:02d}",
                source_engineering_id=prev_id,
                source_port_id=prev_port,
                target_engineering_id=eq_id,
                target_port_id="in",
            )
        )
        conns_24.append(
            DiagramConnection(
                engineering_id=f"c_vlv_{i:02d}",
                source_engineering_id=eq_id,
                source_port_id="out",
                target_engineering_id=vlv_id,
                target_port_id="in",
            )
        )
        prev_id = vlv_id
        prev_port = "out"
    entities_24.extend(
        [
            DiagramEntity(
                engineering_id="opc_prod",
                kind="equipment",
                system_id="S2",
                tag="OUT-01",
                name="出口",
                symbol_key="off_page_connector_out",
            ),
            DiagramEntity(
                engineering_id="opc_bypass_in",
                kind="equipment",
                system_id="S2",
                tag="BYP-IN",
                name="旁路入口",
                symbol_key="off_page_connector_in",
            ),
            DiagramEntity(
                engineering_id="opc_bypass_out",
                kind="equipment",
                system_id="S2",
                tag="BYP-OUT",
                name="旁路出口",
                symbol_key="off_page_connector_out",
            ),
        ]
    )
    conns_24.extend(
        [
            DiagramConnection(
                engineering_id="c_final_24",
                source_engineering_id=prev_id,
                source_port_id=prev_port,
                target_engineering_id="opc_prod",
                target_port_id="process",
            ),
            DiagramConnection(
                engineering_id="c_opc_passthrough",
                source_engineering_id="opc_bypass_in",
                source_port_id="process",
                target_engineering_id="opc_bypass_out",
                target_port_id="process",
            ),
        ]
    )
    spec_24 = DiagramSpec(
        label="offgas-24",
        systems=[
            DiagramSystem(system_id="S1", name="前段净化", order=0),
            DiagramSystem(system_id="S2", name="后段精馏", order=1),
        ],
        entities=entities_24,
        connections=conns_24,
    )
    plan_24 = plan_semantic_layout(adapt(load_diagram_spec(spec_24.model_dump(mode="json"))))
    res_24 = plan_sheet_pagination(plan_24, paper_size="A0")
    assert res_24.over_dense is True
    assert len(res_24.sheets) == 2
    symbol_by_id = dict(plan_24.node_symbols)
    for sheet in res_24.sheets:
        assert sheet.major_equipment_count > 2
        assert not all(
            symbol_by_id[nid].startswith("off_page_connector") for nid in sheet.node_ids
        )


def test_a0_viewport_auto_fit_achieves_golden_occupancy_and_avoids_title_stack():
    payload = _offgas_sample_payload(paper_size="A0")
    # Expand to an 8-symbol flowsheet so golden occupancy scaling activates
    payload["spec"]["entities"].extend(
        [
            {
                "engineering_id": "trap_a",
                "kind": "equipment",
                "system_id": "ogs",
                "tag": "A-101A",
                "name": "水氧捕集床A",
                "symbol_key": "buffer_tank",
            },
            {
                "engineering_id": "trap_b",
                "kind": "equipment",
                "system_id": "ogs",
                "tag": "A-102A",
                "name": "碘吸附床A",
                "symbol_key": "buffer_tank",
            },
        ]
    )
    payload["spec"]["connections"] = [
        c for c in payload["spec"]["connections"] if c["engineering_id"] != "c_buf_out"
    ] + [
        {
            "engineering_id": "c_buf_trap1",
            "source_engineering_id": "buffer",
            "source_port_id": "out",
            "target_engineering_id": "trap_a",
            "target_port_id": "in",
            "nominal_diameter": "DN50",
            "tag": "BR002A",
        },
        {
            "engineering_id": "c_trap1_trap2",
            "source_engineering_id": "trap_a",
            "source_port_id": "out",
            "target_engineering_id": "trap_b",
            "target_port_id": "in",
            "nominal_diameter": "DN50",
            "tag": "BR003A",
        },
        {
            "engineering_id": "c_trap2_out",
            "source_engineering_id": "trap_b",
            "source_port_id": "out",
            "target_engineering_id": "opc_out",
            "target_port_id": "process",
            "nominal_diameter": "DN40",
            "tag": "BR004A",
        },
    ]
    payload["pipe_notes"].pop("c_buf_out", None)
    payload["pipe_notes"].update(
        {
            "c_buf_trap1": "DN50 BR002A 捕集进气主管",
            "c_trap1_trap2": "DN50 BR003A 串联吸附主管",
            "c_trap2_out": "DN40 BR004A 净化尾气出图主管",
        }
    )

    req = AgentDrawingRequest.model_validate(payload)
    spec = check_drawing_intent(req)
    _, layout = _materialize_spec(spec.model_dump(mode="json"))
    sheet = build_agent_drawing_sheet(layout, spec, req)
    doc = sheet.to_document(name=req.name)
    assert doc.metadata["cad_profile"] == "dttn"

    geom = dttn_frame_geometry("A0")
    process_xs: list[float] = []
    for el in doc.elements:
        if isinstance(el, SymbolElement):
            process_xs.extend((el.position.x, el.position.x + el.width))
        elif isinstance(el, PolylineElement) and el.metadata.get("annotation_role") == "opc_flag_frame":
            process_xs.extend(p.x for p in el.points)

    span_w = max(process_xs) - min(process_xs)
    inner_w = geom.inner_right - geom.inner_left
    occupancy_ratio = span_w / inner_w
    assert 0.68 <= occupancy_ratio <= 0.86, occupancy_ratio
    report = analyze_diagram_quality(doc, SymbolRegistry())
    assert report.passed is True, report.issues


def test_intra_sheet_zone_continuation_eliminates_3800px_return_pipe_and_passes_verified_svg(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "intra_sheet_verify.db"
    monkeypatch.setenv("PID_AGENT_DATABASE_PATH", str(db_path))

    entities = [
        {
            "engineering_id": "opc_in",
            "kind": "equipment",
            "system_id": "tier_top",
            "tag": "IN-01",
            "name": "前段来气",
            "symbol_key": "off_page_connector_in",
        }
    ]
    connections = []
    prev_id = "opc_in"
    prev_port = "process"
    for idx in range(1, 13):
        sys_id = "tier_top" if idx <= 6 else "tier_bot"
        eid = f"v_{idx:02d}"
        entities.append(
            {
                "engineering_id": eid,
                "kind": "equipment",
                "system_id": sys_id,
                "tag": f"V-{100 + idx}",
                "name": f"衰变储罐{idx}",
                "symbol_key": "gas_tank",
            }
        )
        connections.append(
            {
                "engineering_id": f"c_{idx:02d}",
                "source_engineering_id": prev_id,
                "source_port_id": prev_port,
                "target_engineering_id": eid,
                "target_port_id": "in",
                "nominal_diameter": "DN50",
                "tag": f"PL-{100 + idx}",
            }
        )
        prev_id = eid
        prev_port = "out"

    entities.append(
        {
            "engineering_id": "opc_out",
            "kind": "equipment",
            "system_id": "tier_bot",
            "tag": "OUT-01",
            "name": "去后段精制",
            "symbol_key": "off_page_connector_out",
        }
    )
    connections.append(
        {
            "engineering_id": "c_out",
            "source_engineering_id": prev_id,
            "source_port_id": "out",
            "target_engineering_id": "opc_out",
            "target_port_id": "process",
            "nominal_diameter": "DN50",
            "tag": "PL-199",
        }
    )

    payload = {
        "name": "双层折行跨层分区接续旗标验证图（消除3800px空回程横管）",
        "task_id": "dttn-intra-sheet-cont",
        "paper_size": "A0",
        "title_block": {
            "project_name": "300 MWe 双流体钍基熔盐堆核能示范工程",
            "project_code": "DTTN-300",
            "sub_item_code": "OGS",
            "specialty": "工艺",
            "stage": "初步设计",
            "drawing_number": "DTTN-300-OGS-PID-777",
            "revision": "A",
            "sheet_number": "1",
            "sheet_total": "1",
        },
        "interfaces": [
            {"entity_id": "opc_in", "direction": "in", "destination": "自覆盖气母管 /001.2D"},
            {"entity_id": "opc_out", "direction": "out", "destination": "去低温精馏段 /002.15L"},
        ],
        "pipe_notes": {
            c["engineering_id"]: f"{c['tag']} 尾气处理主工艺管"
            for c in connections
        },
        "skid_groups": [
            {
                "kind": "interlock_box",
                "box_id": "il_777",
                "instrument_id": "v_02",
                "rows": [["PAHH-102", "CLOSE", "HV-101"]],
            }
        ],
        "spec": {
            "systems": [
                {"system_id": "tier_top", "name": "上层前段衰变列", "order": 0},
                {"system_id": "tier_bot", "name": "下层后段衰变列", "order": 1},
            ],
            "entities": entities,
            "connections": connections,
        },
    }

    from agentcad.main import create_app

    client = TestClient(create_app())
    resp = client.post("/api/v2/agent/draw-spec", json=payload)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    doc_id = body["document_id"]
    vresp = client.get(
        f"/api/v2/documents/{doc_id}/agent/verified.svg",
        params={"revision": body["revision"]},
    )
    assert vresp.status_code == 200, vresp.text
    svg_text = vresp.text
    assert "接本图下层" in svg_text
    assert "自本图上层" in svg_text
    assert "/本图." in svg_text
    assert 'data-cavity-label="true"' in svg_text

    # Verify zero >1500px inter-tier horizontal return segments and exact reciprocal /本图.<zone> coordinates
    req = AgentDrawingRequest.model_validate(payload)
    spec = check_drawing_intent(req)
    _, layout = _materialize_spec(spec.model_dump(mode="json"))
    doc = build_agent_drawing_sheet(layout, spec, req).to_document(name=req.name)

    for el in doc.elements:
        if isinstance(el, ConnectorElement):
            for p_a, p_b in zip(el.points, el.points[1:], strict=False):
                if abs(p_a.y - p_b.y) < 1.0:
                    assert abs(p_b.x - p_a.x) < 1500.0, f"Long return pipe survived on {el.id}"

    intra_labels = [
        el
        for el in doc.elements
        if isinstance(el, TextElement)
        and el.metadata.get("annotation_role") == "opc_flag_label"
        and "/本图." in el.text
    ]
    assert len(intra_labels) == 2
    by_head = {lbl.text.splitlines()[0]: lbl for lbl in intra_labels}
    assert set(by_head) == {"接本图下层", "自本图上层"}

    flags_by_host = {
        str(el.metadata["subject_element_id"]): el
        for el in doc.elements
        if isinstance(el, PolylineElement) and el.metadata.get("annotation_role") == "opc_flag_frame"
    }
    upper_lbl = by_head["接本图下层"]
    lower_lbl = by_head["自本图上层"]
    upper_poly = flags_by_host[str(upper_lbl.metadata["subject_element_id"])]
    lower_poly = flags_by_host[str(lower_lbl.metadata["subject_element_id"])]
    upper_cx = sum(min_max for min_max in (min(p.x for p in upper_poly.points), max(p.x for p in upper_poly.points))) / 2.0
    upper_cy = sum(min_max for min_max in (min(p.y for p in upper_poly.points), max(p.y for p in upper_poly.points))) / 2.0
    lower_cx = sum(min_max for min_max in (min(p.x for p in lower_poly.points), max(p.x for p in lower_poly.points))) / 2.0
    lower_cy = sum(min_max for min_max in (min(p.y for p in lower_poly.points), max(p.y for p in lower_poly.points))) / 2.0
    assert upper_lbl.text.splitlines()[1] == f"/本图.{dttn_zone_for_point('A0', lower_cx, lower_cy)}"
    assert lower_lbl.text.splitlines()[1] == f"/本图.{dttn_zone_for_point('A0', upper_cx, upper_cy)}"


def test_vertical_narrow_opc_flags_cavity_tags_and_pid_micro_primitives() -> None:
    registry = SymbolRegistry()

    # 1. Vertical ±90° and 0°/180° narrow OPC flags + upgraded 11.4 / 10.4 px dual-line typography
    for rot, direc, expected_wh in (
        (0.0, "in", (OPC_FLAG_WIDTH, OPC_FLAG_HEIGHT)),
        (180.0, "out", (OPC_FLAG_WIDTH, OPC_FLAG_HEIGHT)),
        (90.0, "in", (OPC_FLAG_HEIGHT, OPC_FLAG_WIDTH)),
        (-90.0, "out", (OPC_FLAG_HEIGHT, OPC_FLAG_WIDTH)),
    ):
        seed = SymbolElement(
            id=f"opc_test_{int(rot)}_{direc}",
            symbol_key=f"off_page_connector_{direc}",
            position=Point(x=420.0, y=380.0),
            width=22.0,
            height=38.0,
            rotation=rot,
            style=Style(stroke="#000000", stroke_width=STROKE_SECONDARY),
        )
        _, poly, txt, f_rect = compose_dttn_narrow_opc_flag(
            seed,
            paper_size="A0",
            direction=direc,  # type: ignore[arg-type]
            explicit_line1="接高纯氦气总管",
            explicit_line2="/002.15L",
            port_point=Point(x=420.0, y=380.0),
        )
        assert (f_rect.x2 - f_rect.x1) == pytest.approx(expected_wh[0], abs=0.5)
        assert (f_rect.y2 - f_rect.y1) == pytest.approx(expected_wh[1], abs=0.5)
        assert len(poly.points) == 5
        lfs = txt.metadata.get("line_font_sizes")
        assert isinstance(lfs, list) and len(lfs) == 2
        assert 10.5 <= float(lfs[0]) <= 11.5
        assert 9.5 <= float(lfs[1]) <= 10.5
        assert float(lfs[0]) == pytest.approx(OPC_TOP_FONT_SIZE)
        assert float(lfs[1]) == pytest.approx(OPC_GPS_FONT_SIZE)
        assert txt.metadata.get("monospace_lines") == [1]

    # 2. Cavity-centered equipment tag placement & SYMBOL_TEXT_OVERFLOW guard
    vessel = SymbolElement(
        id="sym_vessel_cav",
        symbol_key="gas_tank",
        position=Point(x=160.0, y=140.0),
        width=96.0,
        height=116.0,
        style=Style(stroke="#000000", stroke_width=STROKE_SECONDARY),
    )
    cav_meta, rem_caption = resolve_symbol_cavity_label(
        vessel, registry.get("gas_tank"), "V-301A", "加压衰变缓冲储罐"
    )
    assert cav_meta is not None
    assert cav_meta["lines"] == ["V-301A"]
    assert cav_meta["halo"] is True
    assert rem_caption == "加压衰变缓冲储罐"

    # Negative check: deliberately oversized cavity label triggers SYMBOL_TEXT_OVERFLOW
    overflow_vessel = vessel.model_copy(
        update={
            "metadata": {
                "cavity_label": {
                    "lines": ["EXTREMELY-OVERSIZED-CAVITY-TAG-999999"],
                    "x": 40.0,
                    "y": 50.0,
                    "font_size": 24.0,
                    "anchor": "middle",
                    "halo": True,
                }
            }
        }
    )
    bad_report = analyze_diagram_quality(
        Document(id="doc_cav_overflow", elements=[overflow_vessel]), registry
    )
    assert any(issue.code == "SYMBOL_TEXT_OVERFLOW" for issue in bad_report.issues)

    # 3. Design-institute P&ID micro-primitives & Document attachers
    c_valve = SymbolElement(
        id="sym_fv301",
        symbol_key="control_valve",
        position=Point(x=340.0, y=182.0),
        width=56.0,
        height=36.0,
        style=Style(stroke="#000000", stroke_width=STROKE_SECONDARY),
    )
    dcs_pica = SymbolElement(
        id="sym_pica301",
        symbol_key="pressure_indicator",
        position=Point(x=520.0, y=160.0),
        width=46.0,
        height=46.0,
        label="PICA\n301",
        style=Style(stroke="#000000", stroke_width=STROKE_SECONDARY),
        metadata={"dcs": True, "engineering_id": "pica_301"},
    )
    main_pipe = ConnectorElement(
        id="conn_v301_fv301",
        points=[Point(x=256.0, y=198.0), Point(x=340.0, y=198.0)],
        source=ConnectorEndpoint(element_id=vessel.id, port_id="out", point=Point(x=256.0, y=198.0)),
        target=ConnectorEndpoint(element_id=c_valve.id, port_id="in", point=Point(x=340.0, y=198.0)),
        flow_direction="forward",
        style=Style(stroke="#000000", stroke_width=STROKE_PRIMARY_PIPE),
    )
    doc = Document(
        id="doc_micro_primitives",
        name="DTTN Micro-Primitives",
        canvas={"width": 1200, "height": 800},
        metadata={"cad_profile": "dttn", "paper_size": "A2"},
        elements=[
            vessel.model_copy(update={"metadata": {"cavity_label": cav_meta}}),
            c_valve,
            dcs_pica,
            main_pipe,
        ],
    )
    doc = attach_dttn_nozzle_flanges(doc, registry=registry)
    doc = attach_dttn_concentric_reducer(doc, "conn_v301_fv301", size_label="65×50", fraction=0.45)
    doc = attach_dttn_valve_fail_badge(doc, "sym_fv301", "FC")
    doc = attach_dttn_isa_alarm_marker(doc, "sym_pica301", "HH")
    doc = attach_dttn_interlock_box(
        doc,
        box_id="isz_301",
        dcs_element_id="pica_301",
        rows=[
            ("PAHH-301", "CLOSE", "FV-301"),
            ("PAL-301", "ALARM", "DCS"),
        ],
    )

    flanges = [
        el
        for el in doc.elements
        if isinstance(el, LineElement) and el.metadata.get("annotation_role") == "nozzle_flange"
    ]
    assert len(flanges) == 2
    assert flanges[0].style.stroke_width == pytest.approx(STROKE_THIN_FRAME)
    assert abs(flanges[0].end.y - flanges[0].start.y) == pytest.approx(6.0 * MM_TO_PX, abs=0.2)
    assert abs(flanges[1].start.x - flanges[0].start.x) == pytest.approx(1.8 * MM_TO_PX, abs=0.2)

    reducers = [
        el
        for el in doc.elements
        if isinstance(el, PolylineElement) and el.metadata.get("annotation_role") == "concentric_reducer"
    ]
    assert len(reducers) == 1
    assert reducers[0].style.fill == "#FFFFFF"
    assert any(isinstance(el, TextElement) and el.text == "65×50" for el in doc.elements)
    assert any(isinstance(el, TextElement) and el.text == "FC" for el in doc.elements)
    assert any(isinstance(el, TextElement) and el.text == "HH" for el in doc.elements)

    il_boxes = [
        el
        for el in doc.elements
        if el.type == "rectangle" and el.metadata.get("annotation_role") == "interlock_table"
    ]
    assert len(il_boxes) == 1
    assert il_boxes[0].width == pytest.approx(INTERLOCK_BOX_WIDTH)
    assert il_boxes[0].height == pytest.approx(3 * INTERLOCK_BOX_ROW_HEIGHT)
    il_leads = [
        el
        for el in doc.elements
        if isinstance(el, PolylineElement) and el.metadata.get("annotation_role") == "interlock_signal_line"
    ]
    assert len(il_leads) == 1
    assert il_leads[0].style.stroke_width == pytest.approx(STROKE_FINE)
    assert len(il_leads[0].style.dash) >= 2

    # Direct constructor sanity checks
    assert len(compose_dttn_nozzle_flange_pair("f0", Point(x=0, y=0), (0.0, 0.0))) == 0
    assert len(compose_dttn_concentric_reducer("r0", Point(x=50, y=50), direction="down")) == 2
    assert len(compose_dttn_control_valve_fail_badge("v0", c_valve, "FO")) == 3
    assert len(compose_dttn_isa_alarm_marker("a0", dcs_pica, "L", side="left")) == 3
    assert len(compose_dttn_interlock_box("b0", [("S1", "OPEN", "XV-1")], position=Point(x=40, y=40))) >= 7
