import asyncio
import base64
import hashlib
import json
from io import BytesIO
from pathlib import Path
from typing import get_type_hints
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from mcp.shared.memory import create_connected_server_and_client_session
from pypdf import PdfReader

from agentcad import __version__
from agentcad.api_semantic_agent import TextEditRequest, TextPlanRequest, TextPlanResult
from agentcad.config import Settings
from agentcad.diagnostics import DiagnosticLogger
from agentcad.mcp_server import (
    _server_info,
    _validate_transaction,
    build_mcp_server,
    build_service,
)
from agentcad.models import CreateDocumentRequest, TransactionRequest
from agentcad.service import InvalidOperationError
from agentcad.tool_registry import get_default_tool_registry
from agentcad.typesafe import TypesafeClient

_DRAW_SENTENCE = "添加一个缓冲罐 V-101，添加一台燃料盐泵 P-101，把 V-101 接到 P-101"
_EDIT_SENTENCE = "再添加一个缓冲罐 V-102，把 V-102 接到 V-101"


class _JudgeStub:
    def __call__(self, state: dict, questions: dict) -> dict:
        return {
            "model": "mcp-judge-stub",
            "latency_ms": 1.0,
            "answers": {
                question: {
                    "choice": sorted(definition["criteria"])[0],
                    "confidence": 0.9,
                }
                for question, definition in questions.items()
            },
        }


def _nl_settings(tmp_path: Path) -> Settings:
    return Settings(
        database_path=tmp_path / "mcp-nl.db",
        cors_origins=[],
        frontend_dist=tmp_path / "dist",
        diagnostics_path=tmp_path / "mcp-nl.diagnostics.jsonl",
    )


def _call_mcp(server, name: str, **arguments):
    return server._tool_manager.get_tool(name).fn(**arguments)


def _approve_mcp(server, pending: dict) -> None:
    resolved = _call_mcp(
        server,
        "resolve_agent_tool_approval",
        approval_id=pending["approval_id"],
        approved=True,
        actor="human-reviewer",
    )
    assert resolved["status"] == "approved"


def _draw_request(sentence: str = _DRAW_SENTENCE, **overrides) -> TextPlanRequest:
    return TextPlanRequest.model_validate(
        {"sentence": sentence, "api_key": "test-key", **overrides}
    )


def _commit_mcp_draw(server, document_id: str) -> dict:
    pending = _call_mcp(
        server,
        "draw_text_plan",
        document_id=document_id,
        request=_draw_request(),
    )
    _approve_mcp(server, pending)
    return _call_mcp(
        server,
        "draw_text_plan",
        document_id=document_id,
        request=_draw_request(
            approval_id=pending["approval_id"],
            approval_intent=pending["approval_intent"],
        ),
    )


def test_mcp_create_document_uses_the_shared_request_schema(tmp_path: Path):
    settings = _nl_settings(tmp_path)
    service = build_service(settings)
    server, _transport = build_mcp_server(settings)
    definition = get_default_tool_registry().require("create_document")
    assert definition.input_schema == CreateDocumentRequest.model_json_schema()

    created = server._tool_manager.get_tool("create_document").fn(
        name="Shared create",
        width=1800,
        height=1000,
        metadata={"origin": "mcp-test"},
    )
    stored = service.get_document(created["id"])
    assert stored.name == "Shared create"
    assert stored.canvas.width == 1800
    assert stored.canvas.height == 1000
    assert stored.metadata["origin"] == "mcp-test"
    assert stored.revision == 0


def test_mcp_server_info_and_structured_validation(tmp_path: Path):
    settings = Settings(
        database_path=tmp_path / "shared.db",
        cors_origins=["http://localhost:5173"],
        frontend_dist=tmp_path / "dist",
        diagnostics_path=tmp_path / "diagnostics.jsonl",
    )
    service = build_service(settings)
    document = service.create_document(CreateDocumentRequest(name="MCP"))

    diagnostics = DiagnosticLogger(settings.diagnostics_path, service_version=__version__)
    info = _server_info(settings, service, "stdio", diagnostics)
    assert info["service"] == "P&ID-Agent"
    assert info["transport"] == "stdio"
    assert info["database_path"] == str((tmp_path / "shared.db").resolve())
    assert info["document_count"] == 1
    assert info["symbol_count"] > 0

    transaction = TransactionRequest.model_validate(
        {
            "expected_revision": 0,
            "operations": [
                {
                    "op": "add_element",
                    "element": {
                        "type": "text",
                        "position": {"x": 20, "y": 30},
                        "text": "validated only",
                    },
                }
            ],
        }
    )
    result = _validate_transaction(service, document.id, transaction)
    assert result["valid"] is True
    assert result["next_revision"] == 1
    assert result["resulting_element_count"] == 1
    assert service.get_document(document.id).revision == 0
    assert service.get_document(document.id).elements == []


def test_mcp_validation_reports_operation_index(tmp_path: Path):
    settings = Settings(
        database_path=tmp_path / "shared.db",
        cors_origins=[],
        frontend_dist=tmp_path / "dist",
    )
    service = build_service(settings)
    document = service.create_document(CreateDocumentRequest(name="MCP"))
    transaction = TransactionRequest.model_validate(
        {
            "operations": [
                {
                    "op": "add_element",
                    "element": {
                        "type": "symbol",
                        "symbol_key": "not-real",
                        "position": {"x": 0, "y": 0},
                        "width": 20,
                        "height": 20,
                    },
                }
            ]
        }
    )

    with pytest.raises(InvalidOperationError, match=r"operations\[0\].*unknown symbol"):
        _validate_transaction(service, document.id, transaction)


def test_mcp_nl_tools_publish_the_shared_request_and_result_contract(tmp_path: Path):
    server, _transport = build_mcp_server(_nl_settings(tmp_path))
    registry = get_default_tool_registry()

    for name, request_type in (
        ("draw_text_plan", TextPlanRequest),
        ("edit_text_plan", TextEditRequest),
    ):
        definition = registry.require(name)
        assert "mcp" in definition.surfaces
        assert "request" in definition.input_schema["properties"]
        assert definition.output_schema == TextPlanResult.model_json_schema()
        tool = server._tool_manager.get_tool(name)
        for key in ("$defs", "properties", "required"):
            assert tool.parameters[key] == definition.input_schema[key]
        assert get_type_hints(tool.fn)["request"] == request_type


def test_mcp_draw_dry_run_returns_the_real_plan_without_engineering_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(TypesafeClient, "judge", _JudgeStub())
    settings = _nl_settings(tmp_path)
    service = build_service(settings)
    document = service.create_document(CreateDocumentRequest(name="MCP NL dry-run"))
    server, _transport = build_mcp_server(settings)

    result = _call_mcp(
        server,
        "draw_text_plan",
        document_id=document.id,
        request=_draw_request(dry_run=True),
    )

    parsed = TextPlanResult.model_validate(result)
    assert parsed.committed is False
    assert parsed.revision is None
    assert parsed.approval_required is False
    assert parsed.approval_id == ""
    assert parsed.approval_intent == {}
    assert parsed.completeness == "complete"
    assert parsed.semantic_diff is not None
    assert {entity["tag"] for entity in parsed.spec["entities"]} == {"V-101", "P-101"}
    stored = service.get_document(document.id)
    assert (stored.revision, stored.elements) == (0, [])
    assert service.store.latest_semantic_spec(document.id) is None
    session = service.store.get_agent_session(parsed.session_id)
    assert session.status == "completed"
    assert session.end_revision == 0
    assert session.metadata["surface"] == "mcp"
    assert service.store.list_tool_approvals(session.id) == []
    assert service.store.list_tool_calls(session.id) == []
    assert not [
        record
        for record in service.store.list_audit_records(
            document_id=document.id, event_type="revision.created"
        )
    ]


def test_mcp_draw_prepare_human_apply_and_replay_use_the_existing_governance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(TypesafeClient, "judge", _JudgeStub())
    settings = _nl_settings(tmp_path)
    service = build_service(settings)
    document = service.create_document(CreateDocumentRequest(name="MCP NL draw"))
    server, _transport = build_mcp_server(settings)

    pending = _call_mcp(
        server,
        "draw_text_plan",
        document_id=document.id,
        request=_draw_request(),
    )
    assert pending["committed"] is False
    assert pending["approval_required"] is True
    assert pending["approval_intent"]["schema"] == "m7-nl-write-intent/1"
    assert service.get_document(document.id).revision == 0
    assert service.store.list_tool_calls(pending["session_id"]) == []
    _approve_mcp(server, pending)

    def forbidden_model_call(*_args, **_kwargs):
        raise AssertionError("approved MCP apply must rebuild the exact intent without a model")

    monkeypatch.setattr(TypesafeClient, "judge", forbidden_model_call)
    request = _draw_request(
        approval_id=pending["approval_id"],
        approval_intent=pending["approval_intent"],
    )
    applied = _call_mcp(
        server,
        "draw_text_plan",
        document_id=document.id,
        request=request,
    )
    assert applied["committed"] is True
    assert applied["revision"] == 1
    assert applied["approval_required"] is False
    assert applied["approval_intent"] == pending["approval_intent"]
    assert applied["requirements"] == pending["requirements"]
    assert service.get_document(document.id).elements
    source = service.store.latest_semantic_spec(document.id)
    assert source is not None and source.revision == 1
    assert source.spec_digest == applied["spec_digest"]
    calls = service.store.list_tool_calls(pending["session_id"])
    assert len(calls) == 1 and calls[0].status == "completed"
    assert service.store.get_tool_approval(pending["approval_id"]).status == "consumed"
    assert service.store.get_agent_session(pending["session_id"]).status == "completed"

    with pytest.raises(InvalidOperationError, match="agent_session_not_active"):
        _call_mcp(
            server,
            "draw_text_plan",
            document_id=document.id,
            request=request,
        )
    assert service.get_document(document.id).revision == 1
    assert service.store.latest_semantic_spec(document.id) == source
    assert len(service.store.list_tool_calls(pending["session_id"])) == 1


def test_mcp_edit_reuses_source_revision_guards_and_exact_intent_apply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(TypesafeClient, "judge", _JudgeStub())
    settings = _nl_settings(tmp_path)
    service = build_service(settings)
    document = service.create_document(CreateDocumentRequest(name="MCP NL edit"))
    server, _transport = build_mcp_server(settings)
    drawn = _commit_mcp_draw(server, document.id)
    assert drawn["revision"] == 1

    def edit_request(**overrides) -> TextEditRequest:
        return TextEditRequest.model_validate(
            {
                "sentence": _EDIT_SENTENCE,
                "expected_revision": 1,
                "base_spec_digest": drawn["spec_digest"],
                "api_key": "test-key",
                **overrides,
            }
        )

    preview = _call_mcp(
        server,
        "edit_text_plan",
        document_id=document.id,
        request=edit_request(dry_run=True),
    )
    assert preview["committed"] is False
    assert preview["approval_required"] is False
    assert {entity["tag"] for entity in preview["spec"]["entities"]} == {
        "V-101",
        "P-101",
        "V-102",
    }
    assert service.get_document(document.id).revision == 1

    pending = _call_mcp(
        server,
        "edit_text_plan",
        document_id=document.id,
        request=edit_request(),
    )
    assert pending["approval_required"] is True
    assert pending["approval_intent"]["workflow"] == "nl-text-edit"
    assert service.get_document(document.id).revision == 1
    _approve_mcp(server, pending)
    applied = _call_mcp(
        server,
        "edit_text_plan",
        document_id=document.id,
        request=edit_request(
            approval_id=pending["approval_id"],
            approval_intent=pending["approval_intent"],
        ),
    )
    assert applied["committed"] is True
    assert applied["revision"] == 2
    assert applied["edited_from_revision"] == 1
    assert applied["edited_from_spec_digest"] == drawn["spec_digest"]
    source = service.store.latest_semantic_spec(document.id)
    assert source is not None and source.revision == 2
    assert source.spec_digest == applied["spec_digest"]
    assert len(service.store.list_tool_calls(pending["session_id"])) == 1

    with pytest.raises(InvalidOperationError, match="semantic_source_stale"):
        _call_mcp(
            server,
            "edit_text_plan",
            document_id=document.id,
            request=edit_request(),
        )
    assert service.get_document(document.id).revision == 2
    assert service.store.latest_semantic_spec(document.id) == source


def test_mcp_nl_source_resumes_editing_after_reconnect_without_read_side_effects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(TypesafeClient, "judge", _JudgeStub())
    settings = _nl_settings(tmp_path)
    service = build_service(settings)
    document = service.create_document(CreateDocumentRequest(name="MCP source reconnect"))
    first_server, _transport = build_mcp_server(settings)
    assert first_server._tool_manager.get_tool("get_nl_source") is not None

    empty = _call_mcp(first_server, "get_nl_source", document_id=document.id)
    assert empty == {
        "document_id": document.id,
        "available": False,
        "revision": None,
        "spec_digest": "",
    }
    drawn = _commit_mcp_draw(first_server, document.id)
    before_document = service.get_document(document.id).model_dump(mode="json")
    before_history = [entry.model_dump(mode="json") for entry in service.get_history(document.id)]
    before_audits = [record.record_id for record in service.store.all_audit_records()]

    reconnected_server, _transport = build_mcp_server(settings)

    async def read_source():
        async with create_connected_server_and_client_session(reconnected_server) as session:
            result = await session.call_tool(
                "get_nl_source",
                {"document_id": document.id},
            )
            assert not result.isError, result.content
            return result.structuredContent

    source = asyncio.run(read_source())
    assert source == {
        "document_id": document.id,
        "available": True,
        "revision": drawn["revision"],
        "spec_digest": drawn["spec_digest"],
    }
    assert service.get_document(document.id).model_dump(mode="json") == before_document
    assert [entry.model_dump(mode="json") for entry in service.get_history(document.id)] == before_history
    assert [record.record_id for record in service.store.all_audit_records()] == before_audits

    resumed_edit = _call_mcp(
        reconnected_server,
        "edit_text_plan",
        document_id=document.id,
        request=TextEditRequest.model_validate(
            {
                "sentence": _EDIT_SENTENCE,
                "expected_revision": source["revision"],
                "base_spec_digest": source["spec_digest"],
                "api_key": "test-key",
                "dry_run": True,
            }
        ),
    )
    assert resumed_edit["committed"] is False
    assert {entity["tag"] for entity in resumed_edit["spec"]["entities"]} == {
        "V-101",
        "P-101",
        "V-102",
    }
    assert service.get_document(document.id).model_dump(mode="json") == before_document

    definition = get_default_tool_registry().require("get_nl_source")
    assert definition.permission == "allow"
    assert definition.risk == "read"
    assert definition.has_side_effect is False
    assert set(definition.input_schema["properties"]) == {"document_id"}
    assert set(definition.output_schema["properties"]) == {
        "document_id",
        "available",
        "revision",
        "spec_digest",
    }


def test_inline_symbol_insertion_preserves_every_unrelated_object(tmp_path: Path):
    from agentcad.agent_semantic_models import SemanticTransaction
    from agentcad.diagram_quality import infer_flow_direction

    settings = _nl_settings(tmp_path)
    service = build_service(settings)
    document = service.create_document(CreateDocumentRequest(name="Inline gate valve"))
    seeded = service.apply_transaction(
        document.id,
        TransactionRequest.model_validate(
            {
                "expected_revision": 0,
                "operations": [
                    {
                        "op": "add_element",
                        "element": {
                            "id": "pump",
                            "type": "symbol",
                            "symbol_key": "centrifugal_pump",
                            "position": {"x": 100, "y": 300},
                            "width": 80,
                            "height": 70,
                            "label": "P-101A",
                            "properties": {"tag": "P-101A"},
                        },
                    },
                    {
                        "op": "add_element",
                        "element": {
                            "id": "tank",
                            "type": "symbol",
                            "symbol_key": "buffer_tank",
                            "position": {"x": 500, "y": 250},
                            "width": 70,
                            "height": 100,
                            "label": "V-102",
                            "properties": {"tag": "V-102"},
                        },
                    },
                    {
                        "op": "add_element",
                        "element": {
                            "id": "main_line",
                            "type": "connector",
                            "points": [{"x": 148, "y": 300}, {"x": 500, "y": 300}],
                            "source": {
                                "element_id": "pump",
                                "port_id": "discharge",
                                "point": {"x": 148, "y": 300},
                            },
                            "target": {
                                "element_id": "tank",
                                "port_id": "in",
                                "point": {"x": 500, "y": 300},
                            },
                            "routing": "manual",
                            "medium": "process",
                            "flow_direction": "forward",
                        },
                    },
                    {
                        "op": "add_element",
                        "element": {
                            "id": "operator_note",
                            "type": "text",
                            "position": {"x": 60, "y": 60},
                            "text": "保留人工备注",
                            "metadata": {"author": "engineer"},
                        },
                    },
                ],
            }
        ),
    ).document
    untouched_before = {
        element.id: element.model_dump(mode="json")
        for element in seeded.elements
        if element.id not in {"main_line", "gate", "line_before", "line_after"}
    }
    server, _transport = build_mcp_server(settings)
    assert "InlineSymbolOperation" in SemanticTransaction.model_json_schema()["$defs"]
    transaction = SemanticTransaction.model_validate(
        {
            "expected_revision": seeded.revision,
            "operations": [
                {
                    "op": "insert_inline_symbol",
                    "connector_id": "main_line",
                    "symbol_key": "gate_valve",
                    "tag": "GV-101",
                    "element_id": "gate",
                    "upstream_connector_id": "line_before",
                    "downstream_connector_id": "line_after",
                }
            ],
        }
    )
    session = _call_mcp(server, "start_agent_session", document_id=document.id)
    pending = _call_mcp(
        server,
        "request_agent_tool_approval",
        session_id=session["id"],
        document_id=document.id,
        tool_name="apply_agent_transaction",
        intent={"transaction": transaction.model_dump(mode="json")},
    )
    resolved = _call_mcp(
        server,
        "resolve_agent_tool_approval",
        approval_id=pending["id"],
        approved=True,
        actor="human-reviewer",
    )
    assert resolved["status"] == "approved"
    applied = _call_mcp(
        server,
        "apply_agent_transaction",
        document_id=document.id,
        transaction=transaction,
        session_id=session["id"],
        approval_id=pending["id"],
    )
    assert applied["applied"] is True
    final = service.get_document(document.id)
    assert final.revision == seeded.revision + 1
    gate = next(element for element in final.elements if element.id == "gate")
    assert gate.symbol_key == "gate_valve"
    assert gate.label == "GV-101"
    assert gate.properties["tag"] == "GV-101"
    assert gate.position.x == 294
    assert gate.position.y == 270
    before = next(element for element in final.elements if element.id == "line_before")
    after = next(element for element in final.elements if element.id == "line_after")
    assert [(point.x, point.y) for point in before.points] == [(148, 300), (294, 300)]
    assert [(point.x, point.y) for point in after.points] == [(354, 300), (500, 300)]
    assert infer_flow_direction(final, before, service.symbols) == "forward"
    assert infer_flow_direction(final, after, service.symbols) == "forward"
    assert {
        element.id: element.model_dump(mode="json")
        for element in final.elements
        if element.id not in {"main_line", "gate", "line_before", "line_after"}
    } == untouched_before
    assert service.store.get_tool_approval(pending["id"]).status == "consumed"
    assert service.store.get_agent_session(session["id"]).status == "completed"
    assert service.audit.verify_chain().ok is True


def test_inline_symbol_insertion_refuses_locked_connector_without_write(tmp_path: Path):
    from agentcad.agent_semantic_models import SemanticTransaction
    from agentcad.semantic_compiler_engine import SemanticTransactionCompiler

    settings = _nl_settings(tmp_path)
    service = build_service(settings)
    document = service.create_document(CreateDocumentRequest(name="Locked inline insertion"))
    seeded = service.apply_transaction(
        document.id,
        TransactionRequest.model_validate(
            {
                "expected_revision": 0,
                "operations": [
                    {
                        "op": "add_element",
                        "element": {
                            "id": "source",
                            "type": "symbol",
                            "symbol_key": "ball_valve",
                            "position": {"x": 100, "y": 300},
                            "width": 60,
                            "height": 50,
                        },
                    },
                    {
                        "op": "add_element",
                        "element": {
                            "id": "target",
                            "type": "symbol",
                            "symbol_key": "ball_valve",
                            "position": {"x": 500, "y": 300},
                            "width": 60,
                            "height": 50,
                        },
                    },
                    {
                        "op": "add_element",
                        "element": {
                            "id": "locked_main",
                            "type": "connector",
                            "points": [{"x": 160, "y": 325}, {"x": 500, "y": 325}],
                            "source": {
                                "element_id": "source",
                                "port_id": "out",
                                "point": {"x": 160, "y": 325},
                            },
                            "target": {
                                "element_id": "target",
                                "port_id": "in",
                                "point": {"x": 500, "y": 325},
                            },
                            "routing": "manual",
                            "metadata": {"drafting_lock": True},
                        },
                    },
                ],
            }
        ),
    ).document
    transaction = SemanticTransaction.model_validate(
        {
            "expected_revision": seeded.revision,
            "operations": [
                {
                    "op": "insert_inline_symbol",
                    "connector_id": "locked_main",
                    "symbol_key": "gate_valve",
                    "tag": "GV-LOCKED",
                    "element_id": "gate_locked",
                    "upstream_connector_id": "line_before_locked",
                    "downstream_connector_id": "line_after_locked",
                }
            ],
        }
    )
    compiled = SemanticTransactionCompiler(service).compile(document.id, transaction)
    assert compiled.assessment.valid is False
    assert compiled.transaction is None
    assert any(issue.code == "inline_connector_locked" for issue in compiled.assessment.issues)
    assert service.get_document(document.id).revision == seeded.revision


@pytest.mark.parametrize(
    ("points", "expected_code"),
    [
        ([{"x": 100, "y": 100}, {"x": 500, "y": 120}], "inline_route_not_supported"),
        ([{"x": 100, "y": 100}, {"x": 140, "y": 100}], "inline_no_clear_route"),
    ],
    ids=["diagonal", "too_short"],
)
def test_inline_symbol_insertion_rejects_unsupported_route_without_write(
    tmp_path: Path, points: list[dict[str, int]], expected_code: str
):
    from agentcad.agent_semantic_models import SemanticTransaction
    from agentcad.semantic_compiler_engine import SemanticTransactionCompiler

    settings = _nl_settings(tmp_path)
    service = build_service(settings)
    document = service.create_document(CreateDocumentRequest(name="Rejected inline insertion"))
    seeded = service.apply_transaction(
        document.id,
        TransactionRequest.model_validate(
            {
                "expected_revision": 0,
                "operations": [
                    {
                        "op": "add_element",
                        "element": {
                            "id": "unsupported_main",
                            "type": "connector",
                            "points": points,
                            "routing": "manual",
                        },
                    }
                ],
            }
        ),
    ).document
    transaction = SemanticTransaction.model_validate(
        {
            "expected_revision": seeded.revision,
            "operations": [
                {
                    "op": "insert_inline_symbol",
                    "connector_id": "unsupported_main",
                    "symbol_key": "gate_valve",
                    "tag": "GV-REJECTED",
                    "element_id": "gate_rejected",
                    "upstream_connector_id": "line_before_rejected",
                    "downstream_connector_id": "line_after_rejected",
                }
            ],
        }
    )

    compiled = SemanticTransactionCompiler(service).compile(document.id, transaction)

    assert compiled.assessment.valid is False
    assert compiled.transaction is None
    assert [issue.code for issue in compiled.assessment.issues] == [expected_code]
    assert service.get_document(document.id).model_dump(mode="json") == seeded.model_dump(mode="json")


def test_local_repair_preserves_manual_changes_that_redraw_must_not_destroy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from agentcad.diagram_quality import analyze_diagram_quality
    from agentcad.m7_redraw import (
        RedrawTargetDriftError,
        apply_redraw,
        rebuild_expected_materialization,
    )

    monkeypatch.setattr(TypesafeClient, "judge", _JudgeStub())
    settings = _nl_settings(tmp_path)
    service = build_service(settings)
    document = service.create_document(CreateDocumentRequest(name="repair versus redraw"))
    server, _transport = build_mcp_server(settings)
    _commit_mcp_draw(server, document.id)
    base = service.store.latest_semantic_spec(document.id)
    assert base is not None
    prior = rebuild_expected_materialization(base)
    replacement = rebuild_expected_materialization(base)
    target_id = "el_label_el_V_101"
    injected = service.apply_transaction(
        document.id,
        TransactionRequest.model_validate(
            {
                "expected_revision": 1,
                "operations": [
                    {
                        "op": "update_element",
                        "element_id": target_id,
                        "patch": {"position": {"x": 1590, "y": 80}},
                    }
                ],
            }
        ),
    ).document
    untouched_before = {
        element.id: element.model_dump(mode="json")
        for element in injected.elements
        if element.id != target_id
    }

    with pytest.raises(RedrawTargetDriftError):
        apply_redraw(
            service,
            document_id=document.id,
            expected_revision=injected.revision,
            prior=prior,
            new=replacement,
            new_spec=base.spec,
            base_record=base,
        )
    assert service.get_document(document.id).revision == injected.revision

    session = _call_mcp(server, "start_agent_session", document_id=document.id)
    request = {
        "code": "ANNOTATION_OUT_OF_BOUNDS",
        "validator_id": "diagram-quality",
        "element_ids": [target_id],
        "hop": 1,
        "permits_creation": False,
        "as_of": "",
    }
    pending = _call_mcp(
        server,
        "request_agent_tool_approval",
        session_id=session["id"],
        document_id=document.id,
        tool_name="repair_finding",
        intent=request,
    )
    resolved = _call_mcp(
        server,
        "resolve_agent_tool_approval",
        approval_id=pending["id"],
        approved=True,
        actor="human-reviewer",
    )
    assert resolved["status"] == "approved"
    repaired = _call_mcp(
        server,
        "repair_finding",
        document_id=document.id,
        **request,
        session_id=session["id"],
        approval_id=pending["id"],
    )
    assert repaired["status"] == "repaired"
    final = service.get_document(document.id)
    assert final.revision == injected.revision + 3
    assert {
        element.id: element.model_dump(mode="json")
        for element in final.elements
        if element.id != target_id
    } == untouched_before
    codes = {issue.code for issue in analyze_diagram_quality(final, service.symbols).issues}
    assert "ANNOTATION_OUT_OF_BOUNDS" not in codes
    assert service.store.get_tool_approval(pending["id"]).status == "consumed"
    assert service.store.get_agent_session(session["id"]).status == "completed"
    assert service.audit.verify_chain().ok is True


def test_mcp_repair_requires_exact_approval_before_governed_write(tmp_path: Path):
    from agentcad.diagram_quality import analyze_diagram_quality
    from agentcad.harness import ToolApprovalRequiredError

    settings = _nl_settings(tmp_path)
    service = build_service(settings)
    document = service.create_document(CreateDocumentRequest(name="MCP repair approval"))
    seeded = service.apply_transaction(
        document.id,
        TransactionRequest.model_validate(
            {
                "expected_revision": 0,
                "operations": [
                    {
                        "op": "add_element",
                        "element": {
                            "id": "note_out",
                            "type": "text",
                            "position": {"x": 1590, "y": 80},
                            "text": "OUT",
                        },
                    }
                ],
            }
        ),
    ).document
    server, _transport = build_mcp_server(settings)
    definition = get_default_tool_registry().require("repair_finding")
    assert set(definition.input_schema["properties"]) == {
        "document_id",
        "code",
        "validator_id",
        "element_ids",
        "hop",
        "permits_creation",
        "as_of",
        "session_id",
        "approval_id",
    }
    assert {"session_id", "approval_id"} <= set(definition.input_schema["required"])
    tool = server._tool_manager.get_tool("repair_finding")
    assert {"session_id", "approval_id"} <= set(tool.parameters["required"])

    session = _call_mcp(server, "start_agent_session", document_id=document.id)
    request = {
        "code": "ANNOTATION_OUT_OF_BOUNDS",
        "validator_id": "diagram-quality",
        "element_ids": ["note_out"],
        "hop": 1,
        "permits_creation": False,
        "as_of": "",
    }
    with pytest.raises(ToolApprovalRequiredError):
        _call_mcp(
            server,
            "repair_finding",
            document_id=document.id,
            **request,
            session_id=session["id"],
            approval_id="",
        )
    assert service.get_document(document.id).revision == seeded.revision

    pending = _call_mcp(
        server,
        "request_agent_tool_approval",
        session_id=session["id"],
        document_id=document.id,
        tool_name="repair_finding",
        intent=request,
    )
    resolved = _call_mcp(
        server,
        "resolve_agent_tool_approval",
        approval_id=pending["id"],
        approved=True,
        actor="human-reviewer",
    )
    assert resolved["status"] == "approved"
    repaired = _call_mcp(
        server,
        "repair_finding",
        document_id=document.id,
        **request,
        session_id=session["id"],
        approval_id=pending["id"],
    )
    assert repaired["status"] == "repaired"
    assert repaired["applied"]["applied"] is True
    assert repaired["applied"]["result_revision"] == seeded.revision + 3
    assert service.store.get_tool_approval(pending["id"]).status == "consumed"
    assert service.store.get_agent_session(session["id"]).status == "completed"
    calls = [
        call
        for call in service.store.list_tool_calls(session["id"])
        if call.status == "completed"
    ]
    assert len(calls) == 1
    assert calls[0].result_revision == seeded.revision + 1
    final = service.get_document(document.id)
    assert final.revision == seeded.revision + 3
    codes = {issue.code for issue in analyze_diagram_quality(final, service.symbols).issues}
    assert "ANNOTATION_OUT_OF_BOUNDS" not in codes
    assert service.audit.verify_chain().ok is True


def test_mcp_compiled_apply_exposes_approval_inputs_and_real_transaction_result(tmp_path: Path):
    from agentcad.models import TransactionResult

    settings = _nl_settings(tmp_path)
    service = build_service(settings)
    document = service.create_document(CreateDocumentRequest(name="MCP compiled apply"))
    server, _transport = build_mcp_server(settings)
    definition = get_default_tool_registry().require("apply_compiled_agent_transaction")
    assert set(definition.input_schema["properties"]) == {
        "document_id",
        "transaction",
        "session_id",
        "approval_id",
    }
    assert definition.output_schema == TransactionResult.model_json_schema()

    session = _call_mcp(server, "start_agent_session", document_id=document.id)
    transaction = TransactionRequest.model_validate(
        {
            "expected_revision": 0,
            "operations": [
                {
                    "op": "add_element",
                    "element": {
                        "id": "note_v101",
                        "type": "text",
                        "position": {"x": 80, "y": 80},
                        "text": "V-101",
                    },
                }
            ],
        }
    )
    pending = _call_mcp(
        server,
        "request_agent_tool_approval",
        session_id=session["id"],
        document_id=document.id,
        tool_name="apply_compiled_agent_transaction",
        intent={"transaction": transaction.model_dump(mode="json")},
    )
    resolved = _call_mcp(
        server,
        "resolve_agent_tool_approval",
        approval_id=pending["id"],
        approved=True,
        actor="human-reviewer",
    )
    assert resolved["status"] == "approved"
    applied = _call_mcp(
        server,
        "apply_transaction_v2",
        document_id=document.id,
        transaction=transaction,
        session_id=session["id"],
        approval_id=pending["id"],
    )
    parsed = TransactionResult.model_validate(applied)
    assert parsed.document.revision == 1
    assert parsed.applied_operations == 1
    assert parsed.document.elements[0].id == "note_v101"
    assert service.get_document(document.id).revision == 1
    assert service.store.get_tool_approval(pending["id"]).status == "consumed"
    assert service.store.get_agent_session(session["id"]).status == "completed"


def test_mcp_semantic_apply_exposes_approval_inputs_and_typed_transaction_result(tmp_path: Path):
    import agentcad.agent_semantic_models as semantic_models
    from agentcad.agent_semantic_models import ConnectPortsOperation, SemanticTransaction

    settings = _nl_settings(tmp_path)
    service = build_service(settings)
    document = service.create_document(CreateDocumentRequest(name="MCP semantic apply"))
    seeded = service.apply_transaction(
        document.id,
        TransactionRequest.model_validate(
            {
                "expected_revision": 0,
                "operations": [
                    {
                        "op": "add_element",
                        "element": {
                            "id": "tank",
                            "type": "symbol",
                            "symbol_key": "buffer_tank",
                            "position": {"x": 100, "y": 200},
                            "width": 70,
                            "height": 100,
                        },
                    },
                    {
                        "op": "add_element",
                        "element": {
                            "id": "pump",
                            "type": "symbol",
                            "symbol_key": "centrifugal_pump",
                            "position": {"x": 400, "y": 200},
                            "width": 80,
                            "height": 70,
                        },
                    },
                ],
            }
        ),
    ).document
    server, _transport = build_mcp_server(settings)
    definition = get_default_tool_registry().require("apply_agent_transaction")
    assert set(definition.input_schema["properties"]) == {
        "document_id",
        "transaction",
        "session_id",
        "approval_id",
    }
    assert set(definition.output_schema["properties"]) == {"applied", "assessment", "result"}

    session = _call_mcp(server, "start_agent_session", document_id=document.id)
    transaction = SemanticTransaction(
        expected_revision=seeded.revision,
        operations=[
            ConnectPortsOperation(
                connector_id="process_line",
                source_element_id="tank",
                source_port_id="out",
                target_element_id="pump",
                target_port_id="suction",
                flow_direction="forward",
            )
        ],
    )
    pending = _call_mcp(
        server,
        "request_agent_tool_approval",
        session_id=session["id"],
        document_id=document.id,
        tool_name="apply_agent_transaction",
        intent={"transaction": transaction.model_dump(mode="json")},
    )
    resolved = _call_mcp(
        server,
        "resolve_agent_tool_approval",
        approval_id=pending["id"],
        approved=True,
        actor="human-reviewer",
    )
    assert resolved["status"] == "approved"
    applied = _call_mcp(
        server,
        "apply_agent_transaction",
        document_id=document.id,
        transaction=transaction,
        session_id=session["id"],
        approval_id=pending["id"],
    )
    result_type = getattr(semantic_models, "AgentTransactionApplyResult", None)
    assert result_type is not None
    parsed = result_type.model_validate(applied)
    assert parsed.applied is True
    assert parsed.assessment.valid is True
    assert parsed.result is not None
    assert parsed.result.document.revision == seeded.revision + 1
    assert parsed.result.applied_operations > 0
    connector = next(
        element for element in parsed.result.document.elements if element.id == "process_line"
    )
    assert connector.source is not None and connector.source.port_id == "out"
    assert connector.target is not None and connector.target.port_id == "suction"
    assert service.get_document(document.id).revision == seeded.revision + 1


def test_mcp_auto_layout_apply_exposes_session_and_typed_transaction_result(tmp_path: Path):
    import agentcad.layout_models as layout_models
    from agentcad.layout_models import AutoLayoutRequest

    settings = _nl_settings(tmp_path)
    service = build_service(settings)
    document = service.create_document(CreateDocumentRequest(name="MCP auto-layout apply"))
    seeded = service.apply_transaction(
        document.id,
        TransactionRequest.model_validate(
            {
                "expected_revision": 0,
                "operations": [
                    {
                        "op": "add_element",
                        "element": {
                            "id": element_id,
                            "type": "symbol",
                            "symbol_key": "ball_valve",
                            "position": position,
                            "width": 60,
                            "height": 40,
                        },
                    }
                    for element_id, position in (
                        ("source", {"x": 100, "y": 100}),
                        ("target", {"x": 120, "y": 110}),
                    )
                ],
            }
        ),
    ).document
    server, _transport = build_mcp_server(settings)
    definition = get_default_tool_registry().require("apply_auto_layout")
    assert set(definition.input_schema["properties"]) == {
        "document_id",
        "options",
        "session_id",
    }
    assert set(definition.output_schema["properties"]) == {"applied", "preview", "result"}

    applied = _call_mcp(
        server,
        "apply_auto_layout",
        document_id=document.id,
        options=AutoLayoutRequest(expected_revision=seeded.revision),
    )
    result_type = getattr(layout_models, "AutoLayoutApplyResult", None)
    assert result_type is not None
    parsed = result_type.model_validate(applied)
    assert parsed.applied is True
    assert parsed.preview.transaction is not None
    assert parsed.preview.metrics.overlaps_after == 0
    assert parsed.result is not None
    assert parsed.result.document.revision == seeded.revision + 1
    assert parsed.result.applied_operations > 0
    assert service.get_document(document.id).revision == seeded.revision + 1


def test_mcp_drafting_apply_exposes_session_and_typed_transaction_result(tmp_path: Path):
    import agentcad.drafting_models as drafting_models
    from agentcad.drafting_models import DraftingRequest

    settings = _nl_settings(tmp_path)
    service = build_service(settings)
    document = service.create_document(CreateDocumentRequest(name="MCP drafting apply"))
    seeded = service.apply_transaction(
        document.id,
        TransactionRequest.model_validate(
            {
                "expected_revision": 0,
                "operations": [
                    {
                        "op": "add_element",
                        "element": {
                            "id": f"note_{index}",
                            "type": "text",
                            "position": {"x": 80, "y": 80},
                            "text": text,
                        },
                    }
                    for index, text in enumerate(("V-101", "P-101"), start=1)
                ],
            }
        ),
    ).document
    server, _transport = build_mcp_server(settings)
    definition = get_default_tool_registry().require("apply_deterministic_drafting")
    assert set(definition.input_schema["properties"]) == {
        "document_id",
        "request",
        "session_id",
    }
    assert set(definition.output_schema["properties"]) == {"applied", "preview", "result"}

    applied = _call_mcp(
        server,
        "apply_deterministic_drafting",
        document_id=document.id,
        request=DraftingRequest(
            expected_revision=seeded.revision,
            relayout=False,
            reroute_connectors=False,
            place_annotations=True,
            bridge_crossings=False,
            resolve_collisions=False,
        ),
    )
    result_type = getattr(drafting_models, "DraftingApplyResult", None)
    assert result_type is not None
    parsed = result_type.model_validate(applied)
    assert parsed.applied is True
    assert parsed.preview.transaction is not None
    assert parsed.result is not None
    assert parsed.result.document.revision == seeded.revision + 1
    assert parsed.result.applied_operations > 0
    assert service.get_document(document.id).revision == seeded.revision + 1


def test_mcp_export_returns_real_verifiable_pdf_and_dxf_without_writes(tmp_path: Path):
    from agentcad.main import create_app

    settings = _nl_settings(tmp_path)
    service = build_service(settings)
    document = service.create_document(CreateDocumentRequest(name="MCP export"))
    service.apply_transaction(
        document.id,
        TransactionRequest.model_validate(
            {
                "expected_revision": 0,
                "operations": [
                    {
                        "op": "add_element",
                        "element": {
                            "id": "note_v101",
                            "type": "text",
                            "position": {"x": 80, "y": 80},
                            "text": "V-101",
                        },
                    }
                ],
            }
        ),
    )
    before = service.get_document(document.id)
    before_history = [entry.model_dump(mode="json") for entry in service.get_history(document.id)]
    before_audits = [record.record_id for record in service.store.all_audit_records()]
    server, _transport = build_mcp_server(settings)

    async def exercise():
        async with create_connected_server_and_client_session(server) as session:
            tools = {tool.name: tool for tool in (await session.list_tools()).tools}
            assert "export_document" in tools
            assert set(tools["export_document"].inputSchema["properties"]) == {
                "document_id",
                "request",
            }
            pdf_result = await session.call_tool(
                "export_document",
                {
                    "document_id": document.id,
                    "request": {
                        "format": "pdf",
                        "paper_size": "A3",
                        "orientation": "landscape",
                        "layout": "fit",
                    },
                },
            )
            dxf_result = await session.call_tool(
                "export_document",
                {
                    "document_id": document.id,
                    "request": {"format": "dxf", "units": "mm", "scale": 1},
                },
            )
            refused = await session.call_tool(
                "export_document",
                {
                    "document_id": document.id,
                    "request": {"format": "dxf", "export_range": "viewport"},
                },
            )
            return pdf_result, dxf_result, refused

    pdf_result, dxf_result, refused = asyncio.run(exercise())
    assert not pdf_result.isError, pdf_result.content
    assert not dxf_result.isError, dxf_result.content
    pdf = pdf_result.structuredContent
    dxf = dxf_result.structuredContent
    assert pdf is not None and dxf is not None

    pdf_bytes = base64.b64decode(pdf["content_base64"], validate=True)
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(PdfReader(BytesIO(pdf_bytes)).pages) == 1
    assert pdf["format"] == "pdf"
    assert pdf["media_type"] == "application/pdf"
    assert pdf["document_id"] == document.id
    assert pdf["revision"] == before.revision == 1
    assert pdf["size_bytes"] == len(pdf_bytes)
    assert pdf["sha256"] == hashlib.sha256(pdf_bytes).hexdigest()
    assert pdf["filename"].endswith(".pdf")
    assert pdf["page_count"] == 1

    dxf_bytes = base64.b64decode(dxf["content_base64"], validate=True)
    assert dxf_bytes.endswith(b"0\nEOF\n")
    assert b"V-101" in dxf_bytes
    assert dxf["format"] == "dxf"
    assert dxf["media_type"] == "application/dxf"
    assert dxf["revision"] == before.revision
    assert dxf["size_bytes"] == len(dxf_bytes)
    assert dxf["sha256"] == hashlib.sha256(dxf_bytes).hexdigest()
    assert dxf["filename"].endswith(".dxf")
    assert dxf["entity_count"] > 0
    assert dxf["layer_count"] > 0

    with TestClient(create_app(settings)) as client:
        rest = client.get(
            f"/api/v2/documents/{document.id}/export-v2.dxf",
            params={"range": "content", "units": "mm", "scale": 1},
        )
    assert rest.status_code == 200, rest.text
    assert rest.content == dxf_bytes

    assert refused.isError is True
    assert "invalid_export_bounds" in refused.content[0].text
    assert service.get_document(document.id).model_dump(mode="json") == before.model_dump(mode="json")
    assert [entry.model_dump(mode="json") for entry in service.get_history(document.id)] == before_history
    assert [record.record_id for record in service.store.all_audit_records()] == before_audits

    definition = get_default_tool_registry().require("export_document")
    assert definition.permission == "allow"
    assert definition.risk == "read"
    assert definition.has_side_effect is False
    assert definition.idempotency == "idempotent"
    assert "mcp" in definition.surfaces
    assert "content_base64" in definition.output_schema["properties"]


def test_mcp_project_package_matches_rest_verifies_and_rejects_stale_pins(tmp_path: Path):
    from test_m12_d5_package import AS_OF_ISO, DEFAULT_PROJECT, _current_pins, _seed_members

    from agentcad.main import create_app
    from agentcad.project_package import verify_project_package

    store, _service, _cable, pid_id, _cable_id = _seed_members(tmp_path)
    pins = _current_pins(store)
    settings = Settings(
        database_path=tmp_path / "d5.db",
        cors_origins=[],
        frontend_dist=tmp_path / "dist",
        diagnostics_path=tmp_path / "d5-diagnostics.jsonl",
    )
    before_audits = [record.record_id for record in store.all_audit_records()]
    server, _transport = build_mcp_server(settings)

    async def exercise(member_pins: dict[str, int]):
        async with create_connected_server_and_client_session(server) as session:
            return await session.call_tool(
                "export_project_package",
                {
                    "project_id": DEFAULT_PROJECT,
                    "request": {
                        "evaluation_as_of": AS_OF_ISO,
                        "member_pins": member_pins,
                    },
                },
            )

    result = asyncio.run(exercise(pins))
    assert not result.isError, result.content
    artifact = result.structuredContent
    assert artifact is not None
    payload = base64.b64decode(artifact["content_base64"], validate=True)
    verify_project_package(payload)
    assert payload.startswith(b"PK")
    assert artifact["project_id"] == DEFAULT_PROJECT
    assert artifact["evaluation_as_of"] == AS_OF_ISO
    assert artifact["member_pins"] == pins
    assert artifact["member_count"] == 2
    assert artifact["media_type"] == "application/zip"
    assert artifact["filename"] == f"{DEFAULT_PROJECT}-package.zip"
    assert artifact["size_bytes"] == len(payload)
    assert artifact["sha256"] == hashlib.sha256(payload).hexdigest()
    with ZipFile(BytesIO(payload)) as archive:
        assert "MANIFEST.json" in archive.namelist()
        assert f"domains/pid/{pid_id}-r{pins[pid_id]}.json" in archive.namelist()

    with TestClient(create_app(settings)) as client:
        rest = client.get(
            f"/api/v2/projects/{DEFAULT_PROJECT}/package.zip",
            params={"evaluation_as_of": AS_OF_ISO, "pins": json.dumps(pins)},
        )
    assert rest.status_code == 200, rest.text
    assert rest.content == payload

    stale = {**pins, pid_id: pins[pid_id] + 1}
    refused = asyncio.run(exercise(stale))
    assert refused.isError is True
    assert "member_revision_not_current" in refused.content[0].text
    assert [record.record_id for record in store.all_audit_records()] == before_audits

    definition = get_default_tool_registry().require("export_project_package")
    assert definition.permission == "allow"
    assert definition.risk == "read"
    assert definition.has_side_effect is False
    assert definition.idempotency == "idempotent"
    assert "mcp" in definition.surfaces
