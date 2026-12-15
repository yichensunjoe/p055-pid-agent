"""Cross-module integration tests for DTTN draw-spec, verified.svg, NC valves, ISA bubbles, and skids."""

from __future__ import annotations

from pathlib import Path
from xml.etree import ElementTree

from fastapi.testclient import TestClient

from agentcad.config import Settings
from agentcad.main import create_app


def test_dttn_draw_spec_verified_svg_nc_valves_isa_bubbles_and_skid_roundtrip(tmp_path: Path) -> None:
    app = create_app(
        Settings(
            database_path=tmp_path / "dttn_integration.sqlite",
            frontend_dist=tmp_path,
            cors_origins=[],
        )
    )
    payload = {
        "name": "反应堆尾气处理系统管道和仪表流程图（P&ID，初设版）",
        "task_id": "dttn-int-001",
        "paper_size": "A0",
        "title_block": {
            "project_name": "300 MWe 双流体钍基熔盐堆核能示范工程",
            "project_code": "DTTN-300",
            "sub_item_code": "OGS",
            "specialty": "工艺/仪表",
            "stage": "初步设计",
            "drawing_number": "DTTN-300-OGS-PID-001",
            "revision": "A",
            "sheet_number": "1",
            "sheet_total": "2",
            "scale": "N/A",
            "confidentiality": "无",
        },
        "revisions": [
            {
                "rev": "A",
                "date": "2026.12",
                "status": "PRE",
                "qc": "—",
                "description": "初设版发布",
                "approved_by": "—",
            }
        ],
        "general_notes": [
            "空心白阀为常开（NO），实心黑阀为常闭排凝阀（NC）。",
        ],
        "skid_groups": [
            {
                "group_id": "pk_comp",
                "title": "PK-101 膜压增压撬块",
                "member_ids": ["hv_no", "comp"],
            }
        ],
        "interfaces": [
            {"entity_id": "opc_in", "direction": "in", "destination": "气空间来气 /000.16K"},
            {"entity_id": "opc_out", "direction": "out", "destination": "去衰变箱组 /002.15K"},
        ],
        "pipe_notes": {
            "c_in": "双层套管（E-1）电伴热（H1）进气管",
            "c_v_scb": "洗涤塔进气主管",
            "c_scb_pica": "洗涤塔DCS压力控制测点",
            "c_scb_dv": "洗涤塔底常闭排凝支管",
            "c_scb_comp": "膜压机进气主管",
            "c_comp_out": "膜压机高压送气总管",
        },
        "spec": {
            "systems": [{"system_id": "ogs", "name": "尾气前段"}],
            "entities": [
                {"engineering_id": "opc_in", "kind": "equipment", "system_id": "ogs", "tag": "IN-01", "name": "来气口", "symbol_key": "off_page_connector_in"},
                {"engineering_id": "hv_no", "kind": "equipment", "system_id": "ogs", "tag": "HV-101", "name": "常开进口阀", "symbol_key": "globe_valve"},
                {"engineering_id": "scb", "kind": "equipment", "system_id": "ogs", "tag": "C-101", "name": "熔融碱洗涤塔", "symbol_key": "separator_vessel"},
                {"engineering_id": "pica", "kind": "instrument", "system_id": "ogs", "tag": "PICA-101", "name": "塔顶压力调节", "symbol_key": "pressure_indicator"},
                {"engineering_id": "dv_nc", "kind": "equipment", "system_id": "ogs", "tag": "DV-101", "name": "常闭排凝阀NC", "symbol_key": "globe_valve"},
                {"engineering_id": "comp", "kind": "equipment", "system_id": "ogs", "tag": "K-101", "name": "无油膜式压缩机", "symbol_key": "dwg_gas_membrane_compressor"},
                {"engineering_id": "opc_out", "kind": "equipment", "system_id": "ogs", "tag": "OUT-01", "name": "出气口", "symbol_key": "off_page_connector_out"},
            ],
            "connections": [
                {"engineering_id": "c_in", "source_engineering_id": "opc_in", "source_port_id": "process", "target_engineering_id": "hv_no", "target_port_id": "in", "nominal_diameter": "DN50", "tag": "PL-101 E-1 H1"},
                {"engineering_id": "c_v_scb", "source_engineering_id": "hv_no", "source_port_id": "out", "target_engineering_id": "scb", "target_port_id": "feed", "tag": "PL-101A"},
                {"engineering_id": "c_scb_pica", "source_engineering_id": "scb", "source_port_id": "gas_out", "target_engineering_id": "pica", "target_port_id": "process"},
                {"engineering_id": "c_scb_dv", "source_engineering_id": "scb", "source_port_id": "liquid_out", "target_engineering_id": "dv_nc", "target_port_id": "in", "medium": "drain", "tag": "DR-101"},
                {"engineering_id": "c_scb_comp", "source_engineering_id": "scb", "source_port_id": "side_out", "target_engineering_id": "comp", "target_port_id": "connection_1", "nominal_diameter": "DN50", "tag": "PL-102"},
                {"engineering_id": "c_comp_out", "source_engineering_id": "comp", "source_port_id": "connection_2", "target_engineering_id": "opc_out", "target_port_id": "process", "nominal_diameter": "DN50", "tag": "PL-103"},
            ],
            "layout_intent": {"primary_flow_direction": "left_to_right"},
        },
    }

    with TestClient(app) as client:
        resp = client.post("/api/v2/agent/draw-spec", json=payload)
        assert resp.status_code == 201, resp.text
        body = resp.json()
        doc_id = body["document_id"]
        rev = body["revision"]

        doc = client.app.state.service.get_document(doc_id)
        assert doc.metadata.get("cad_profile") == "dttn"
        assert doc.metadata.get("paper_size") == "A0"

        verified = client.get(f"/api/v2/documents/{doc_id}/agent/verified.svg?revision={rev}")
        assert verified.status_code == 200, verified.text
        root = ElementTree.fromstring(verified.content)

        # Verify NC valve bowtie polygons filled #000000 while NO valve stays #FFFFFF
        dv_group = root.find(".//*[@id='el_symbol_dv_nc']")
        hv_group = root.find(".//*[@id='el_symbol_hv_no']")
        assert dv_group is not None and hv_group is not None
        dv_polys = [p.attrib.get("fill") for p in dv_group.findall("{http://www.w3.org/2000/svg}polygon")]
        hv_polys = [p.attrib.get("fill") for p in hv_group.findall("{http://www.w3.org/2000/svg}polygon")]
        assert "#000000" in dv_polys
        assert "#FFFFFF" in hv_polys

        # Verify DCS ISA bubble has outer square <rect> + <circle> + PICA / 101 texts
        pica_group = root.find(".//*[@id='el_symbol_pica']")
        assert pica_group is not None
        assert pica_group.find("{http://www.w3.org/2000/svg}rect") is not None
        assert pica_group.find("{http://www.w3.org/2000/svg}circle") is not None
        pica_texts = [t.text for t in pica_group.findall("{http://www.w3.org/2000/svg}text")]
        assert "PICA" in pica_texts and "101" in pica_texts

        # Verify dash-dot skid box exists
        skid_box = root.find(".//*[@id='dttn_skid_box_pk_comp']")
        assert skid_box is not None
        assert "14" in skid_box.attrib.get("stroke-dasharray", "")
