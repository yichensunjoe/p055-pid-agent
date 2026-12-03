"""Clean-room DEXPI export: byte parity, object fidelity and fallback mapping."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

from test_layout_bands import _parallel_spec

from agentcad.api_semantic_agent import _finalize_spec_layout
from agentcad.dexpi_export import export_dexpi_xml, verify_dexpi_xml
from agentcad.dexpi_mapping import component_for
from agentcad.engineering_ir import build_engineering_graph
from agentcad.m7_layout_materialization import (
    apply_materialized_layout,
    materialize_canonical_layout,
)
from agentcad.models import CreateDocumentRequest
from agentcad.service import DocumentService
from agentcad.store import SQLiteDocumentStore
from agentcad.symbols import SymbolRegistry


def _document(tmp_path):
    service = DocumentService(SQLiteDocumentStore(tmp_path / "dexpi.db"), SymbolRegistry())
    document = service.create_document(CreateDocumentRequest(name="DEXPI parity"))
    layout = materialize_canonical_layout(
        _finalize_spec_layout(_parallel_spec()), document_id=document.id
    )
    return apply_materialized_layout(service, layout, expected_revision=document.revision).document


def test_dexpi_export_is_deterministic_and_lossless(tmp_path) -> None:
    service = DocumentService(SQLiteDocumentStore(tmp_path / "dexpi.db"), SymbolRegistry())
    document = _document(tmp_path)
    graph = build_engineering_graph(document, service.symbols)
    first = export_dexpi_xml(document, service.symbols)
    second = export_dexpi_xml(document, service.symbols)
    assert first == second
    report = verify_dexpi_xml(first, graph)
    assert report["verified"] is True
    assert report["object_count"] == 4
    assert report["edge_count"] == 4
    assert report["sha256"] == hashlib.sha256(first).hexdigest()


def test_dexpi_export_is_byte_identical_in_two_fresh_processes(tmp_path) -> None:
    service = DocumentService(SQLiteDocumentStore(tmp_path / "dexpi.db"), SymbolRegistry())
    document = _document(tmp_path)
    payload = document.model_dump_json()
    root = Path(__file__).parents[2]
    script = (
        "import sys; from agentcad.models import Document; "
        "from agentcad.dexpi_export import export_dexpi_xml; "
        "from agentcad.symbols import SymbolRegistry; "
        "d=Document.model_validate_json(sys.stdin.read()); "
        "sys.stdout.buffer.write(export_dexpi_xml(d, SymbolRegistry()))"
    )
    env = {**os.environ, "PYTHONPATH": str(root / "backend")}
    outputs = [
        subprocess.run(
            [sys.executable, "-c", script],
            input=payload.encode(),
            capture_output=True,
            check=True,
            cwd=root,
            env=env,
        ).stdout
        for _ in range(2)
    ]
    assert outputs[0] == outputs[1] == export_dexpi_xml(document, service.symbols)


def test_unknown_equipment_is_explicit_custom_not_silently_dropped() -> None:
    component_class, uri, name = component_for("new_vendor_package", "equipment")
    assert component_class == "CustomEquipment"
    assert name == "CustomEquipment"
    assert uri.endswith("CustomEquipment")


def test_dexpi_rest_and_mcp_export_are_identical_and_read_only(tmp_path) -> None:
    import base64

    from fastapi.testclient import TestClient

    from agentcad.config import Settings
    from agentcad.export_surface_models import DexpiDocumentExportRequest
    from agentcad.main import create_app
    from agentcad.mcp_server import build_mcp_server

    database = tmp_path / "dexpi.db"
    document = _document(tmp_path)
    before_revision = document.revision
    app = create_app(Settings(database_path=database, frontend_dist=tmp_path, cors_origins=[]))
    with TestClient(app) as client:
        response = client.get(f"/api/v2/documents/{document.id}/export.dexpi.xml")
        assert response.status_code == 200, response.text
        assert response.headers["x-pid-agent-revision"] == str(before_revision)
        assert response.headers["x-pid-agent-export-sha256"] == hashlib.sha256(response.content).hexdigest()
        assert client.app.state.service.get_document(document.id).revision == before_revision
    settings = Settings(database_path=database, frontend_dist=tmp_path, cors_origins=[])
    server, _transport = build_mcp_server(settings)
    result = server._tool_manager.get_tool("export_document").fn(
        document_id=document.id, request=DexpiDocumentExportRequest()
    )
    assert base64.b64decode(result["content_base64"]) == response.content
    assert result["format"] == "dexpi_xml"
    assert result["revision"] == before_revision


def test_reverse_mapping_does_not_guess_between_multiple_agentcad_equipment_keys() -> None:
    from agentcad.dexpi_mapping import symbol_key_for

    assert symbol_key_for("CentrifugalPump") == "centrifugal_pump"
    assert symbol_key_for("Tank") is None
    assert symbol_key_for("Vessel") is None
    assert symbol_key_for("ProcessColumn") is None
