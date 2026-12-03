"""M6 DEXPI ingestion: fail-closed parsing and human-governed apply."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from test_layout_bands import _parallel_spec

from agentcad.api_semantic_agent import _finalize_spec_layout
from agentcad.config import Settings
from agentcad.dexpi_export import export_dexpi_xml
from agentcad.m6_dexpi_adapter import DexpiImportError, import_dexpi_source, ingest_dexpi_xml
from agentcad.m7_layout_materialization import (
    apply_materialized_layout,
    materialize_canonical_layout,
)
from agentcad.main import create_app
from agentcad.models import CreateDocumentRequest
from agentcad.service import DocumentService
from agentcad.store import SQLiteDocumentStore
from agentcad.symbols import SymbolRegistry


def _seed_dexpi(service: DocumentService) -> tuple[object, bytes]:
    document = service.create_document(CreateDocumentRequest(name="DEXPI source drawing"))
    layout = materialize_canonical_layout(
        _finalize_spec_layout(_parallel_spec()), document_id=document.id
    )
    document = apply_materialized_layout(service, layout, expected_revision=document.revision).document
    return document, export_dexpi_xml(document, service.symbols)


def test_dexpi_xxe_is_refused_without_any_write(tmp_path) -> None:
    service = DocumentService(SQLiteDocumentStore(tmp_path / "xxe.db"), SymbolRegistry())
    payload = b'<?xml version="1.0"?><!DOCTYPE PlantModel [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><PlantModel />'
    with pytest.raises(DexpiImportError) as raised:
        import_dexpi_source(service, payload)
    assert raised.value.code == "xxe_not_allowed"
    assert service.list_documents() == []


def test_dexpi_ingestion_files_only_proposed_candidates_and_never_writes_target(tmp_path) -> None:
    service = DocumentService(SQLiteDocumentStore(tmp_path / "dexpi-m6.db"), SymbolRegistry())
    _, xml_bytes = _seed_dexpi(service)
    source = import_dexpi_source(service, xml_bytes, name="Pinned DEXPI evidence")
    target = service.create_document(CreateDocumentRequest(name="DEXPI target"))
    summary = ingest_dexpi_xml(service, source, xml_bytes, target_document_id=target.id)
    assert summary["engineering_write_performed"] is False
    assert summary["counts"]["symbol_class"] == 4
    assert summary["counts"]["connection_relationship"] == 4
    assert summary["counts"]["unresolved"] == 0
    assert service.get_document(target.id).revision == 0
    assert service.get_document(target.id).elements == []
    for candidate_id in summary["candidate_ids"]:
        assert service.store.get_semantic_candidate(candidate_id).review_status == "proposed"


def test_unknown_dexpi_class_becomes_unresolved_not_an_invented_symbol(tmp_path) -> None:
    service = DocumentService(SQLiteDocumentStore(tmp_path / "unknown.db"), SymbolRegistry())
    payload = b'<PlantModel><Equipment ID="mystery" TagName="X-1" ComponentClass="VendorSpecific" /></PlantModel>'
    source = import_dexpi_source(service, payload)
    target = service.create_document(CreateDocumentRequest(name="target"))
    summary = ingest_dexpi_xml(service, source, payload, target_document_id=target.id)
    assert summary["counts"]["unresolved"] == 1
    assert summary["unresolved_ids"] == ["mystery"]
    candidate = service.store.get_semantic_candidate(summary["candidate_ids"][0])
    assert candidate.candidate_type == "unresolved"
    assert candidate.proposed_semantics.unresolved_reason == "out_of_catalog"
    assert service.get_document(target.id).revision == 0


def test_confirmed_dexpi_candidate_applies_and_reverts_through_m6(tmp_path) -> None:
    database = tmp_path / "dexpi-governed.db"
    settings = Settings(database_path=database, frontend_dist=tmp_path, cors_origins=[])
    app = create_app(settings)
    with TestClient(app) as client:
        service = client.app.state.service
        _, xml_bytes = _seed_dexpi(service)
        source = import_dexpi_source(service, xml_bytes, name="Pinned DEXPI")
        target = service.create_document(CreateDocumentRequest(name="M6 DEXPI target"))
        summary = ingest_dexpi_xml(service, source, xml_bytes, target_document_id=target.id)
        candidate_id = next(
            candidate_id
            for candidate_id in summary["candidate_ids"]
            if service.store.get_semantic_candidate(candidate_id).candidate_type == "symbol_class"
        )
        confirmed = client.post(
            f"/api/v2/documents/{source.id}/m6/candidates/{candidate_id}/decisions",
            json={
                "action": "confirm",
                "reviewer_identity": "human-reviewer",
                "reviewer_action": "核对 DEXPI 设备类别与位号",
            },
        )
        assert confirmed.status_code == 200, confirmed.text
        finding_id = confirmed.json()["finding_id"]
        patch = client.post(
            f"/api/v2/documents/{target.id}/m6/patches", json={"finding_id": finding_id}
        )
        assert patch.status_code == 200, patch.text
        applied = client.post(
            f"/api/v2/documents/{target.id}/m6/patches/{patch.json()['patch_id']}/apply", json={}
        )
        assert applied.status_code == 200, applied.text
        assert service.get_document(target.id).revision == 1
        created_ids = {element.id for element in service.get_document(target.id).elements}
        reverted = client.post(
            f"/api/v2/documents/{target.id}/m6/apply-records/{applied.json()['apply_id']}/revert",
            json={},
        )
        assert reverted.status_code == 200, reverted.text
        assert not created_ids & {element.id for element in service.get_document(target.id).elements}
        assert service.audit.verify_chain().ok is True


def test_utf16_dtd_is_rejected_before_entity_expansion(tmp_path) -> None:
    service = DocumentService(SQLiteDocumentStore(tmp_path / "utf16.db"), SymbolRegistry())
    text = '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE PlantModel [<!ENTITY x "AAAA">]><PlantModel><Description>&x;&x;&x;</Description></PlantModel>'
    with pytest.raises(DexpiImportError) as raised:
        import_dexpi_source(service, text.encode("utf-16"))
    assert raised.value.code == "xxe_not_allowed"
    assert service.list_documents() == []


def test_ingest_payload_must_match_the_pinned_source_hash(tmp_path) -> None:
    service = DocumentService(SQLiteDocumentStore(tmp_path / "pin.db"), SymbolRegistry())
    source = import_dexpi_source(service, b"<PlantModel />")
    target = service.create_document(CreateDocumentRequest(name="target"))
    with pytest.raises(DexpiImportError) as raised:
        ingest_dexpi_xml(
            service,
            source,
            b'<PlantModel><Equipment ID="other" ComponentClass="Tank" /></PlantModel>',
            target_document_id=target.id,
        )
    assert raised.value.code == "source_payload_mismatch"
    assert service.get_document(target.id).revision == 0
