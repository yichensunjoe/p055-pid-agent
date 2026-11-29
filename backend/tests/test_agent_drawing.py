import hashlib
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from agentcad.config import Settings
from agentcad.main import create_app


@pytest.fixture()
def client(tmp_path):
    app = create_app(
        Settings(database_path=tmp_path / "drawings.sqlite", frontend_dist=tmp_path, cors_origins=[])
    )
    with TestClient(app) as http:
        yield http


def _drawing():
    return {
        "name": "合成接口图",
        "task_id": "job-synthetic",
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
                },
            ],
            "layout_intent": {"primary_flow_direction": "left_to_right"},
        },
    }


def test_guide_and_structured_drawing_bind_real_ports_and_export_verified_bytes(client):
    guide = client.get("/api/v2/agent/drawing-guide")
    assert guide.status_code == 200, guide.text
    assert "OPC" in guide.json()["instructions"]
    assert guide.json()["example"]["spec"]["connections"]

    result = client.post("/api/v2/agent/draw-spec", json=_drawing())
    assert result.status_code == 201, result.text
    receipt = result.json()
    doc_id, revision = receipt["document_id"], receipt["revision"]
    service = client.app.state.service
    document = service.get_document(doc_id)
    source = service.store.semantic_spec(doc_id, revision)
    assert source is not None
    system = client.get(f"/api/v2/documents/{doc_id}/scene-summary").json()
    assert len(system["connectors"]) == 1
    line = next(element for element in document.elements if element.type == "connector")
    assert line.source.port_id == "process"
    assert line.target.port_id == "in"
    assert line.source.element_id != line.target.element_id

    exported = client.get(f"/api/v2/documents/{doc_id}/agent/verified.svg?revision={revision}")
    assert exported.status_code == 200, exported.text
    assert exported.headers["x-pid-drawing-task"] == "job-synthetic"
    assert exported.headers["x-pid-drawing-guide"] == "e001-flow-drawing/2"
    assert exported.headers["x-pid-drawing-spec-sha256"] == source.spec_digest
    assert exported.headers["x-pid-drawing-sha256"] == hashlib.sha256(exported.content).hexdigest()
    assert b"IN-1" in exported.content
    visible = " ".join(
        node.text or "" for node in ElementTree.fromstring(exported.content)
        .iter("{http://www.w3.org/2000/svg}text")
    )
    for value in ("合成接口图", "样例缓冲罐", "IN-1", "前幅图给料区", "样例输送主管", "图例"):
        assert value in visible


def test_opc_and_equipment_align_on_the_actual_process_ports(client):
    payload = _drawing()
    payload["interfaces"].append({"entity_id": "exit", "direction": "out", "destination": "下幅图"})
    payload["pipe_notes"]["exit-link"] = "样例出口管线"
    payload["spec"]["entities"].append(
        {
            "engineering_id": "exit",
            "kind": "equipment",
            "system_id": "s",
            "tag": "OUT-1",
            "name": "下游交接口",
            "symbol_key": "off_page_connector_out",
        }
    )
    payload["spec"]["connections"].append(
        {
            "engineering_id": "exit-link",
            "source_engineering_id": "vessel",
            "source_port_id": "out",
            "target_engineering_id": "exit",
            "target_port_id": "process",
        }
    )
    result = client.post("/api/v2/agent/draw-spec", json=payload)
    assert result.status_code == 201, result.text
    service = client.app.state.service
    document = service.get_document(result.json()["document_id"])
    symbols = {element.id: element for element in document.elements if element.type == "symbol"}
    connectors = [element for element in document.elements if element.type == "connector"]
    assert len(connectors) == 2
    assert all(len(line.points) == 2 for line in connectors)
    assert len({point.y for line in connectors for point in line.points}) == 1
    for line in connectors:
        assert line.points[0] == service._symbol_port_point(
            symbols[line.source.element_id], line.source.port_id
        )
        assert line.points[-1] == service._symbol_port_point(
            symbols[line.target.element_id], line.target.port_id
        )


@pytest.mark.parametrize("problem", [
    "shape", "port", "coordinate", "missing_link", "missing_device_name",
    "missing_pipe_note", "missing_opc_destination", "instrument_without_connection", "probe_title",
    "missing_port",
])
def test_bad_intent_refuses_to_create_a_document(client, problem):
    payload = _drawing()
    if problem == "shape":
        payload["spec"]["entities"][0]["symbol_key"] = "buffer_tank"
    elif problem == "port":
        payload["spec"]["connections"][0]["source_port_id"] = "invented"
    elif problem == "coordinate":
        payload["spec"]["entities"][0]["x"] = 50
    elif problem == "missing_link":
        payload["spec"]["connections"] = []
    elif problem == "missing_device_name":
        payload["spec"]["entities"][1]["name"] = ""
    elif problem == "missing_pipe_note":
        payload["pipe_notes"] = {}
    elif problem == "missing_port":
        payload["spec"]["connections"][0]["target_port_id"] = ""
    elif problem == "missing_opc_destination":
        payload["interfaces"][0]["destination"] = "  "
    elif problem == "instrument_without_connection":
        payload["spec"]["entities"].append(
            {"engineering_id": "pi", "kind": "instrument", "system_id": "s",
             "tag": "PI-1", "name": "压力指示仪", "symbol_key": "pressure_indicator"}
        )
    else:
        payload["name"] = "样例试画（丢弃）"
    resp = client.post("/api/v2/agent/draw-spec", json=payload)
    assert resp.status_code == 422, resp.text
    assert client.get("/api/v2/documents").json() == []


def test_dry_run_checks_the_composed_sheet_without_creating_a_document(client):
    payload = _drawing()
    payload["dry_run"] = True
    payload["name"] = "试画用合成图"
    resp = client.post("/api/v2/agent/draw-spec", json=payload)
    assert resp.status_code == 200, resp.text
    assert resp.json()["committed"] is False
    assert resp.json()["quality"]["passed"] is True
    assert "document_id" not in resp.json()
    assert client.get("/api/v2/documents").json() == []


def test_process_tap_connects_instrument_to_the_actual_catalog_ports(client):
    payload = _drawing()
    payload["spec"]["entities"] += [
        {"engineering_id": "tap", "kind": "equipment", "system_id": "s",
         "tag": "T-1", "name": "样例测点三通", "symbol_key": "pipe_tee"},
        {"engineering_id": "pi", "kind": "instrument", "system_id": "s",
         "tag": "PI-1", "name": "压力指示仪", "symbol_key": "pressure_indicator"},
    ]
    payload["spec"]["connections"][0].update(
        target_engineering_id="tap", target_port_id="left"
    )
    payload["spec"]["connections"] += [
        {"engineering_id": "to-vessel", "source_engineering_id": "tap", "source_port_id": "right",
         "target_engineering_id": "vessel", "target_port_id": "in"},
        {"engineering_id": "to-pi", "source_engineering_id": "tap", "source_port_id": "branch",
         "target_engineering_id": "pi", "target_port_id": "process"},
    ]
    payload["pipe_notes"].update({"to-vessel": "样例主线后段", "to-pi": "主管压力测点支线"})
    result = client.post("/api/v2/agent/draw-spec", json=payload)
    assert result.status_code == 201, result.text
    receipt = result.json()
    document = client.app.state.service.get_document(receipt["document_id"])
    instrument = next(item for item in document.elements if item.name == "压力指示仪")
    branch = next(item for item in document.elements if item.type == "connector"
                  and item.target.element_id == instrument.id)
    assert branch.source.port_id == "branch"
    assert branch.target.port_id == "process"
    assert branch.style.dash
    svg = client.get(f"/api/v2/documents/{document.id}/agent/verified.svg?revision={document.revision}")
    assert svg.status_code == 200, svg.text
    for caption in ("压力指示仪", "主管压力测点支线", "蓝色虚线"):
        assert caption in svg.text


def test_verified_export_refuses_a_raw_or_superseded_revision(client):
    raw = client.post("/api/v2/documents", json={"name": "普通画布"}).json()
    raw_check = client.get(f"/api/v2/documents/{raw['id']}/agent/verified.svg?revision=0")
    assert raw_check.status_code == 422, raw_check.text

    drawing = client.post("/api/v2/agent/draw-spec", json=_drawing())
    assert drawing.status_code == 201, drawing.text
    doc = drawing.json()["document_id"]
    revision = drawing.json()["revision"]
    changed = client.post(
        f"/api/v2/documents/{doc}/transactions",
        json={
            "expected_revision": revision,
            "operations": [
                {
                    "op": "add_element",
                    "element": {"type": "text", "position": {"x": 40, "y": 40}, "text": "新标注"},
                }
            ],
        },
    )
    assert changed.status_code == 200, changed.text
    assert client.get(f"/api/v2/documents/{doc}/agent/verified.svg?revision={revision}").status_code == 409
    assert client.get(f"/api/v2/documents/{doc}/agent/verified.svg?revision={revision + 1}").status_code == 422


def test_sheet_text_measurement_uses_shared_annotation_width() -> None:
    from agentcad.agent_drawing_sheet import _width
    from agentcad.annotation_layout import annotation_text_width

    for value in ("IA", "滞留盘管", "P-101 A/B", "尾气处理系统流程简图 第3幅"):
        assert _width(value, 12.0) == annotation_text_width(value, 12.0)
