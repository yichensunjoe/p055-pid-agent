from __future__ import annotations

import hashlib
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from agentcad.config import Settings
from agentcad.harness import AgentHarnessService
from agentcad.harness_models import (
    AgentSessionCreateRequest,
    ToolApprovalCreateRequest,
    ToolApprovalResolveRequest,
)
from agentcad.main import create_app
from agentcad.models import CreateDocumentRequest
from agentcad.tool_registry import get_default_tool_registry


@pytest.fixture()
def client(tmp_path):
    app = create_app(
        Settings(
            database_path=tmp_path / "plant_layout_api.sqlite",
            frontend_dist=tmp_path,
            cors_origins=[],
        )
    )
    with TestClient(app) as http:
        yield http


def _visible_svg_text(svg_bytes: bytes) -> str:
    root = ElementTree.fromstring(svg_bytes)
    return " ".join(node.text or "" for node in root.iter("{http://www.w3.org/2000/svg}text"))


def _minimal_valid_spec() -> dict:
    return {
        "x_bay_spacings_mm": [6600.0, 6600.0],
        "y_bay_spacings_mm": [8000.0],
        "exterior_wall_thickness_mm": 800.0,
        "walls": [
            {
                "wall_id": "w_s",
                "x1_mm": -400.0,
                "y1_mm": 0.0,
                "x2_mm": 13600.0,
                "y2_mm": 0.0,
                "thickness_mm": 800.0,
                "kind": "shield",
            },
            {
                "wall_id": "w_n",
                "x1_mm": -400.0,
                "y1_mm": 8000.0,
                "x2_mm": 13600.0,
                "y2_mm": 8000.0,
                "thickness_mm": 800.0,
                "kind": "shield",
            },
            {
                "wall_id": "w_w",
                "x1_mm": 0.0,
                "y1_mm": -400.0,
                "x2_mm": 0.0,
                "y2_mm": 8400.0,
                "thickness_mm": 800.0,
                "kind": "shield",
            },
            {
                "wall_id": "w_e",
                "x1_mm": 13200.0,
                "y1_mm": -400.0,
                "x2_mm": 13200.0,
                "y2_mm": 8400.0,
                "thickness_mm": 800.0,
                "kind": "shield",
            },
        ],
        "rooms": [
            {
                "room_id": "R1",
                "code": "E-1",
                "name": "工艺设备测试间",
                "x1_mm": 400.0,
                "y1_mm": 400.0,
                "x2_mm": 12800.0,
                "y2_mm": 7600.0,
            }
        ],
        "equipment_items": [
            {
                "item_id": "v1",
                "room_id": "R1",
                "tag": "V-101",
                "name": "缓冲罐",
                "shape": "vertical_cylinder",
                "center_x_mm": 3600.0,
                "center_y_mm": 4000.0,
                "diameter_mm": 1400.0,
            }
        ],
        "boundary_penetrations": [
            {
                "penetration_id": "p_in",
                "code": "BP-01",
                "side": "west",
                "coord_mm": 2200.0,
                "direction": "in",
                "line_tag": "DN50-OG01",
                "destination": "来自反应堆厂房",
            }
        ],
    }


def test_plant_layout_guide_returns_contract_and_no_legacy_names(client):
    resp = client.get("/api/v2/agent/plant-layout-guide")
    assert resp.status_code == 200, resp.text
    guide = resp.json()
    assert guide["version"] == "e001-plant-layout/1"
    assert guide["drawing_endpoint"] == "/api/v2/agent/draw-plant-layout"
    assert guide["verified_svg_endpoint"] == "/api/v2/documents/{document_id}/agent/verified.svg"
    assert guide["paper_sizes"] == ["A1", "A0"]
    assert guide["example_preset"] == "offgas_default"
    assert isinstance(guide["spec_schema"], dict)
    assert "properties" in guide["spec_schema"]
    assert len(guide["title_block_slots"]) == 19
    assert "approval_record_id" in guide["title_block_slots"]
    assert guide["rules"] and any("OPC" in rule for rule in guide["rules"])

    raw = resp.text.lower()
    assert "".join(("sn", "erdi")) not in raw
    assert "".join(("上海", "核工")) not in resp.text


def test_draw_plant_layout_preset_dry_run_and_commit_verified_svg_round_trip(client):
    base_payload = {
        "name": "300 MWe反应堆尾气处理系统一层工艺设备平面布置图",
        "task_id": "task-offgas-pld-01",
        "preset": "offgas_default",
        "title_block": {
            "project_name": "300 MWe 钍基熔盐堆示范工程",
            "drawing_number": "DTTN-300-OGS-PLD-101",
            "revision": "B",
        },
        "general_notes": [
            "本图按 1:100 真实物理毫米比例绘制，严禁管道硬穿屏蔽墙。",
        ],
        "dry_run": True,
    }
    dry = client.post("/api/v2/agent/draw-plant-layout", json=base_payload)
    assert dry.status_code == 200, dry.text
    dry_body = dry.json()
    assert dry_body["committed"] is False
    assert "document_id" not in dry_body
    assert dry_body["canvas"] == {"width": 3179.0, "height": 2245.0}
    assert dry_body["element_count"] > 1000
    assert dry_body["validation"]["passed"] is True
    assert dry_body["validation"]["error_count"] == 0
    assert dry_body["validation"]["warning_count"] == 0
    assert dry_body["validation"]["declared_equipment_units"] == 28
    assert dry_body["validation"]["rendered_equipment_units"] == 28
    assert client.get("/api/v2/documents").json() == []

    # A0 paper_size override in dry_run produces A0 canvas without DB writes
    a0_dry = client.post(
        "/api/v2/agent/draw-plant-layout", json={**base_payload, "paper_size": "A0"}
    )
    assert a0_dry.status_code == 200, a0_dry.text
    assert a0_dry.json()["canvas"] == {"width": 4494.0, "height": 3179.0}
    assert a0_dry.json()["validation"]["passed"] is True
    assert client.get("/api/v2/documents").json() == []

    # Commit (dry_run=False) produces 201 and identical spec_digest
    commit_resp = client.post(
        "/api/v2/agent/draw-plant-layout", json={**base_payload, "dry_run": False}
    )
    assert commit_resp.status_code == 201, commit_resp.text
    committed = commit_resp.json()
    assert committed["committed"] is True
    assert committed["revision"] == 1
    assert committed["spec_digest"] == dry_body["spec_digest"]
    assert committed["canvas"] == dry_body["canvas"]
    assert committed["element_count"] == dry_body["element_count"]
    doc_id = committed["document_id"]
    rev = committed["revision"]

    # Audit record captures tool_name and spec metadata
    audit = client.app.state.service.store.get_audit_record_for_revision(doc_id, rev)
    assert audit is not None
    assert audit.tool_name == "agent_draw_plant_layout"

    # Fetch verified.svg twice -> deterministic SHA-256 and exact canonical headers
    svg1 = client.get(f"/api/v2/documents/{doc_id}/agent/verified.svg?revision={rev}")
    svg2 = client.get(f"/api/v2/documents/{doc_id}/agent/verified.svg?revision={rev}")
    assert svg1.status_code == 200, svg1.text
    assert svg2.status_code == 200, svg2.text
    assert "image/svg+xml" in svg1.headers["content-type"]
    assert svg1.content == svg2.content
    expected_sha = hashlib.sha256(svg1.content).hexdigest()
    assert svg1.headers["x-pid-drawing-task"] == "task-offgas-pld-01"
    assert svg1.headers["x-pid-drawing-revision"] == "1"
    assert svg1.headers["x-pid-drawing-guide"] == "e001-plant-layout/1"
    assert svg1.headers["x-pid-drawing-spec-sha256"] == committed["spec_digest"]
    assert svg1.headers["x-pid-drawing-sha256"] == expected_sha
    assert svg1.headers["x-pid-drawing-score"] == "100"
    assert svg1.headers["x-pid-drawing-connections"] == "0"

    visible = _visible_svg_text(svg1.content)
    for token in (
        "国家电投 SPIC",
        "电投钍能 DTTN",
        "1:100",
        "DTTN-300-OGS-PLD-101",
        "300 MWe 钍基熔盐堆示范工程",
        "严禁管道硬穿屏蔽墙",
    ):
        assert token in visible
    assert "".join(("sn", "erdi")) not in svg1.text.lower()
    assert "".join(("上海", "核工")) not in svg1.text

    # PNG export route also works cleanly on committed plant layout
    png = client.get(f"/api/v2/documents/{doc_id}/export-v2.png?width=800")
    assert png.status_code == 200, png.text
    assert png.content[:8] == b"\x89PNG\r\n\x1a\n"


def test_draw_plant_layout_custom_spec_and_collision_fail_closed(client):
    # Valid custom spec commits cleanly
    ok_payload = {
        "name": "单室工艺设备平面布置图",
        "task_id": "task-custom-01",
        "spec": _minimal_valid_spec(),
        "paper_size": "A1",
        "dry_run": False,
    }
    resp = client.post("/api/v2/agent/draw-plant-layout", json=ok_payload)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["validation"]["passed"] is True
    assert body["validation"]["declared_equipment_units"] == 1
    assert body["validation"]["rendered_equipment_units"] == 1

    verified = client.get(
        f"/api/v2/documents/{body['document_id']}/agent/verified.svg?revision={body['revision']}"
    )
    assert verified.status_code == 200, verified.text
    assert "V-101" in _visible_svg_text(verified.content)

    # Geometric collision: equipment hits south wall -> dry_run returns 200 passed=False, commit returns 422
    bad_spec = _minimal_valid_spec()
    bad_spec["equipment_items"][0]["center_y_mm"] = 600.0  # radius 700 hits south wall y<=400
    bad_payload = {
        "name": "撞墙设备布置图",
        "task_id": "task-collision-01",
        "spec": bad_spec,
        "dry_run": True,
    }
    dry_bad = client.post("/api/v2/agent/draw-plant-layout", json=bad_payload)
    assert dry_bad.status_code == 200, dry_bad.text
    dry_val = dry_bad.json()["validation"]
    assert dry_bad.json()["committed"] is False
    assert dry_val["passed"] is False
    assert dry_val["error_count"] >= 1
    assert any(item["code"] == "EQUIPMENT_WALL_COLLISION" for item in dry_val["issues"])

    commit_bad = client.post(
        "/api/v2/agent/draw-plant-layout", json={**bad_payload, "dry_run": False}
    )
    assert commit_bad.status_code == 422, commit_bad.text
    detail = commit_bad.json()["detail"]
    assert detail["code"] == "plant_layout_validation_failed"
    assert detail["validation"]["passed"] is False
    assert any(item["code"] == "EQUIPMENT_WALL_COLLISION" for item in detail["validation"]["issues"])
    assert len(client.get("/api/v2/documents").json()) == 1


@pytest.mark.parametrize("target", ["equipment_symbol", "room_name", "boundary_penetration"])
def test_fail_closed_opc_rejection_returns_422(client, target):
    spec = _minimal_valid_spec()
    if target == "equipment_symbol":
        spec["equipment_items"][0]["symbol_key"] = "off_page_connector_in"
    elif target == "room_name":
        spec["rooms"][0]["name"] = "含 off_page_connector 房间"
    else:
        spec["boundary_penetrations"][0]["line_tag"] = "off_page_connector_out"

    resp = client.post(
        "/api/v2/agent/draw-plant-layout",
        json={
            "name": "非法OPC平面布置图",
            "task_id": "task-opc-bad",
            "spec": spec,
            "dry_run": False,
        },
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "invalid_plant_layout_spec"
    assert "off_page_connector" in resp.json()["detail"]["message"]
    assert client.get("/api/v2/documents").json() == []


@pytest.mark.parametrize(
    "title_block",
    [
        {"approved_by": "伪造批准人"},
        {"prepared_by": "伪造编制人"},
        {"approved_by": "伪造批准人", "approval_record_id": "nonexistent-approval"},
        {"unregistered_slot": "非法槽位"},
    ],
)
def test_forged_title_block_rejected_with_422(client, title_block):
    resp = client.post(
        "/api/v2/agent/draw-plant-layout",
        json={
            "name": "伪造标题栏测试图",
            "task_id": "task-tb-forged",
            "preset": "offgas_default",
            "title_block": title_block,
            "dry_run": False,
        },
    )
    assert resp.status_code == 422, resp.text
    assert client.get("/api/v2/documents").json() == []


def test_forged_spec_title_block_also_rejected_with_422(client):
    spec = _minimal_valid_spec()
    spec["title_block"] = {"approved_by": "规格内伪造批准人"}
    resp = client.post(
        "/api/v2/agent/draw-plant-layout",
        json={
            "name": "规格伪造签审测试",
            "task_id": "task-spec-tb-forged",
            "spec": spec,
            "dry_run": False,
        },
    )
    assert resp.status_code == 422, resp.text
    assert client.get("/api/v2/documents").json() == []


def test_forged_revisions_approved_by_is_blanked_without_real_approval_and_preserved_with_approval(
    client,
):
    # 1. Without approval_record_id: forged revisions[].approved_by is strictly blanked
    unapproved = client.post(
        "/api/v2/agent/draw-plant-layout",
        json={
            "name": "版次防伪测试图",
            "task_id": "task-rev-guard-01",
            "spec": _minimal_valid_spec(),
            "revisions": [
                {
                    "rev": "A",
                    "date": "2026.12",
                    "status": "PRE",
                    "qc": "",
                    "description": "初设版",
                    "approved_by": "伪造版次批准者",
                }
            ],
            "dry_run": False,
        },
    )
    assert unapproved.status_code == 201, unapproved.text
    doc_id = unapproved.json()["document_id"]
    rev = unapproved.json()["revision"]
    audit = client.app.state.service.store.get_audit_record_for_revision(doc_id, rev)
    stored_revs = audit.evidence["metadata"]["external_agent_plant_layout"]["spec"]["revisions"]
    assert stored_revs[0]["approved_by"] == ""
    svg = client.get(f"/api/v2/documents/{doc_id}/agent/verified.svg?revision={rev}")
    assert svg.status_code == 200, svg.text
    assert "伪造版次批准者" not in svg.text

    # 2. With a real human-resolved ToolApproval: matching approver is allowed; mismatched is blanked
    service = client.app.state.service
    target = service.create_document(CreateDocumentRequest(name="plant approval target"))
    harness = AgentHarnessService(
        service=service, store=service.store, registry=get_default_tool_registry()
    )
    session = harness.create_session(
        AgentSessionCreateRequest(document_id=target.id, actor="human-reviewer")
    )
    approval = harness.request_approval(
        session.id,
        ToolApprovalCreateRequest(
            tool_name="agent_draw_plant_layout", document_id=target.id, intent={}
        ),
    )
    harness.resolve_approval(
        approval.id, ToolApprovalResolveRequest(approved=True, actor="人工批准者")
    )

    approved_resp = client.post(
        "/api/v2/agent/draw-plant-layout",
        json={
            "name": "人工审批签审布置图",
            "task_id": "task-rev-guard-02",
            "spec": _minimal_valid_spec(),
            "title_block": {
                "project_name": "真实审批工程",
                "prepared_by": "人工编制者",
                "approved_by": "人工批准者",
                "approval_record_id": approval.id,
            },
            "revisions": [
                {
                    "rev": "0",
                    "date": "2026.10",
                    "status": "CFC",
                    "qc": "",
                    "description": "历史版次",
                    "approved_by": "未绑定他人",
                },
                {
                    "rev": "A",
                    "date": "2026.12",
                    "status": "PRE",
                    "qc": "",
                    "description": "审批发布版",
                    "approved_by": "人工批准者",
                },
            ],
            "dry_run": False,
        },
    )
    assert approved_resp.status_code == 201, approved_resp.text
    doc2 = approved_resp.json()["document_id"]
    rev2 = approved_resp.json()["revision"]
    audit2 = service.store.get_audit_record_for_revision(doc2, rev2)
    stored_revs2 = audit2.evidence["metadata"]["external_agent_plant_layout"]["spec"]["revisions"]
    assert stored_revs2[0]["approved_by"] == ""
    assert stored_revs2[1]["approved_by"] == "人工批准者"

    svg2 = client.get(f"/api/v2/documents/{doc2}/agent/verified.svg?revision={rev2}")
    assert svg2.status_code == 200, svg2.text
    visible2 = _visible_svg_text(svg2.content)
    assert "人工批准者" in visible2
    assert "人工编制者" in visible2
    assert "未绑定他人" not in visible2


def test_request_validation_and_superseded_revision_refusal(client):
    # Neither spec nor preset -> 422
    no_spec = client.post(
        "/api/v2/agent/draw-plant-layout",
        json={"name": "缺规格图", "task_id": "task-missing-spec"},
    )
    assert no_spec.status_code == 422

    # Extra unregistered top-level key rejected by StrictModel -> 422
    extra_key = client.post(
        "/api/v2/agent/draw-plant-layout",
        json={
            "name": "多余字段图",
            "task_id": "task-extra",
            "preset": "offgas_default",
            "unexpected": True,
        },
    )
    assert extra_key.status_code == 422

    # Commit then mutate -> old revision 409, new revision 422
    created = client.post(
        "/api/v2/agent/draw-plant-layout",
        json={
            "name": "防篡改布置图",
            "task_id": "task-tamper-check",
            "spec": _minimal_valid_spec(),
            "dry_run": False,
        },
    )
    assert created.status_code == 201, created.text
    doc_id = created.json()["document_id"]
    rev = created.json()["revision"]

    mutated = client.post(
        f"/api/v2/documents/{doc_id}/transactions",
        json={
            "expected_revision": rev,
            "operations": [
                {
                    "op": "add_element",
                    "element": {
                        "type": "text",
                        "position": {"x": 80, "y": 80},
                        "text": "人工后加文字",
                    },
                }
            ],
        },
    )
    assert mutated.status_code == 200, mutated.text
    assert (
        client.get(f"/api/v2/documents/{doc_id}/agent/verified.svg?revision={rev}").status_code
        == 409
    )
    assert (
        client.get(
            f"/api/v2/documents/{doc_id}/agent/verified.svg?revision={rev + 1}"
        ).status_code
        == 422
    )
