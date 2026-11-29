from __future__ import annotations

from agentcad.agent_semantic_models import (
    ConnectPortsOperation,
    SafeDeleteElementOperation,
    SemanticTransaction,
    UpdateElementOperation,
)
from agentcad.models import (
    AddElementOperation,
    ConnectorElement,
    ConnectorEndpoint,
    CreateDocumentRequest,
    SymbolElement,
    TransactionRequest,
)
from agentcad.semantic_compiler_engine import SemanticTransactionCompiler
from agentcad.service import DocumentService
from agentcad.store import SQLiteDocumentStore
from agentcad.symbols import SymbolRegistry


def _service(tmp_path) -> DocumentService:
    return DocumentService(SQLiteDocumentStore(tmp_path / "semantic-requirements.db"), SymbolRegistry())


def _seed_boundaries(service: DocumentService, *, with_peers: bool = True):
    registry = service.symbols
    peer = service.create_document(CreateDocumentRequest(name="OPC peer"))
    symbols = {}
    for element_id, symbol_key, x in (
        ("waste_in", "off_page_connector_in", 0),
        ("v101", "buffer_tank", 200),
        ("other", "buffer_tank", 400),
        ("waste_out", "off_page_connector_out", 600),
    ):
        definition = registry.get(symbol_key)
        symbols[element_id] = SymbolElement(
            id=element_id,
            symbol_key=symbol_key,
            position={"x": x, "y": 100},
            width=definition.width,
            height=definition.height,
            label=element_id.upper(),
            properties=(
                {"target_document_id": peer.id}
                if symbol_key.startswith("off_page_connector")
                else {}
            ),
        )

    def connector(connector_id, source_id, source_port, target_id, target_port):
        source_point = service._symbol_port_point(symbols[source_id], source_port)
        target_point = service._symbol_port_point(symbols[target_id], target_port)
        return ConnectorElement(
            id=connector_id,
            points=[source_point, target_point],
            source=ConnectorEndpoint(
                element_id=source_id,
                port_id=source_port,
                point=source_point,
            ),
            target=ConnectorEndpoint(
                element_id=target_id,
                port_id=target_port,
                point=target_point,
            ),
            routing="manual",
            medium="waste_gas",
            flow_direction="forward",
        )

    document = service.create_document(CreateDocumentRequest(name="Boundary requirements"))
    seeded = service.apply_transaction(
        document.id,
        TransactionRequest(
            expected_revision=0,
            operations=[
                *(AddElementOperation(element=symbol) for symbol in symbols.values()),
                AddElementOperation(
                    element=connector("process_inlet", "waste_in", "process", "v101", "in")
                ),
                AddElementOperation(
                    element=connector("process_outlet", "other", "out", "waste_out", "process")
                ),
            ],
        ),
    ).document
    if with_peers:
        _add_opc_peers(service, seeded)
    return seeded


def _bridge() -> ConnectPortsOperation:
    return ConnectPortsOperation(
        connector_id="process_bridge",
        source_element_id="v101",
        source_port_id="out",
        target_element_id="other",
        target_port_id="in",
        medium="waste_gas",
        flow_direction="forward",
    )


def test_system_boundary_requires_a_real_process_path_between_opcs(tmp_path):
    service = _service(tmp_path)
    document = _seed_boundaries(service)
    transaction = SemanticTransaction(expected_revision=1, operations=[_bridge()])

    compiled = SemanticTransactionCompiler(service).compile(document.id, transaction)

    assert compiled.assessment.valid is True
    (requirement,) = compiled.assessment.requirements
    assert requirement.kind == "system_boundary"
    assert requirement.status == "fulfilled"
    assert requirement.reason_code == "system_boundary_connected"
    assert requirement.object_ids == [
        "waste_in",
        "waste_out",
        "process_bridge",
        "process_inlet",
        "process_outlet",
    ]
    assert requirement.evidence["input_boundary_ids"] == ["waste_in"]
    assert requirement.evidence["output_boundary_ids"] == ["waste_out"]
    assert requirement.evidence["missing_outbound_input_ids"] == []
    assert requirement.evidence["missing_inbound_output_ids"] == []
    assert requirement.evidence["unreachable_input_ids"] == []
    assert requirement.evidence["unreachable_output_ids"] == []
    assert requirement.evidence["paths"] == [
        {
            "source_boundary_id": "waste_in",
            "target_boundary_ids": ["waste_out"],
            "connection_ids": ["process_bridge", "process_inlet", "process_outlet"],
        }
    ]

    from agentcad.config import Settings
    from agentcad.mcp_server import build_mcp_server

    server, _transport = build_mcp_server(
        Settings(
            database_path=tmp_path / "semantic-requirements.db",
            cors_origins=[],
            frontend_dist=tmp_path / "dist",
            diagnostics_path=tmp_path / "diagnostics.jsonl",
        )
    )
    response = server._tool_manager.get_tool("compile_agent_transaction").fn(
        document_id=document.id,
        transaction=transaction,
    )
    assert response["assessment"]["valid"] is True
    assert response["assessment"]["requirements"][0]["kind"] == "system_boundary"
    assert response["assessment"]["requirements"][0]["reason_code"] == "system_boundary_connected"


def test_system_boundary_rejects_disconnected_process_chains(tmp_path):
    service = _service(tmp_path)
    document = _seed_boundaries(service)
    transaction = SemanticTransaction(
        expected_revision=1,
        operations=[UpdateElementOperation(element_id="v101", patch={"label": "V-101"})],
    )

    compiled = SemanticTransactionCompiler(service).compile(document.id, transaction)

    assert compiled.assessment.valid is False
    assert compiled.transaction is None
    (requirement,) = compiled.assessment.requirements
    assert requirement.kind == "system_boundary"
    assert requirement.status == "undelivered"
    assert requirement.reason_code == "system_boundary_incomplete"
    assert requirement.evidence["missing_outbound_input_ids"] == []
    assert requirement.evidence["missing_inbound_output_ids"] == []
    assert requirement.evidence["unreachable_input_ids"] == ["waste_in"]
    assert requirement.evidence["unreachable_output_ids"] == ["waste_out"]
    assert requirement.evidence["paths"] == [
        {"source_boundary_id": "waste_in", "target_boundary_ids": [], "connection_ids": ["process_inlet"]}
    ]
    assert service.get_document(document.id).revision == document.revision


def test_system_boundary_rejects_a_deleted_direct_boundary_link(tmp_path):
    service = _service(tmp_path)
    document = _seed_boundaries(service)
    transaction = SemanticTransaction(
        expected_revision=1,
        operations=[
            SafeDeleteElementOperation(
                element_id="process_outlet",
                connection_policy="delete_connectors",
            )
        ],
    )

    compiled = SemanticTransactionCompiler(service).compile(document.id, transaction)

    assert compiled.assessment.valid is False
    assert compiled.transaction is None
    (requirement,) = compiled.assessment.requirements
    assert requirement.reason_code == "system_boundary_invalid"
    assert requirement.evidence["missing_inbound_output_ids"] == ["waste_out"]
    assert service.get_document(document.id).revision == document.revision


def test_utility_only_opcs_are_not_misclassified_as_main_process_boundary(tmp_path):
    service = _service(tmp_path)
    peer = service.create_document(CreateDocumentRequest(name="Utility OPC peer"))
    symbols = {}
    for element_id, symbol_key, x in (
        ("air_in", "off_page_connector_in", 0),
        ("e101", "condenser", 300),
        ("air_out", "off_page_connector_out", 600),
    ):
        definition = service.symbols.get(symbol_key)
        symbols[element_id] = SymbolElement(
            id=element_id,
            symbol_key=symbol_key,
            position={"x": x, "y": 100},
            width=definition.width,
            height=definition.height,
            label=element_id.upper(),
            properties=(
                {"target_document_id": peer.id}
                if symbol_key.startswith("off_page_connector")
                else {}
            ),
        )

    def utility_connector(connector_id, source_id, source_port, target_id, target_port):
        source_point = service._symbol_port_point(symbols[source_id], source_port)
        target_point = service._symbol_port_point(symbols[target_id], target_port)
        return ConnectorElement(
            id=connector_id,
            points=[source_point, target_point],
            source=ConnectorEndpoint(
                element_id=source_id,
                port_id=source_port,
                point=source_point,
            ),
            target=ConnectorEndpoint(
                element_id=target_id,
                port_id=target_port,
                point=target_point,
            ),
            routing="manual",
            medium="cooling_air",
            flow_direction="forward",
        )

    document = service.create_document(CreateDocumentRequest(name="Utility-only boundaries"))
    seeded = service.apply_transaction(
        document.id,
        TransactionRequest(
            expected_revision=0,
            operations=[
                *(AddElementOperation(element=symbol) for symbol in symbols.values()),
                AddElementOperation(
                    element=utility_connector("air_inlet", "air_in", "process", "e101", "utility_in")
                ),
                AddElementOperation(
                    element=utility_connector("air_outlet", "e101", "utility_out", "air_out", "process")
                ),
            ],
        ),
    ).document
    _add_opc_peers(service, seeded)
    transaction = SemanticTransaction(
        expected_revision=seeded.revision,
        operations=[UpdateElementOperation(element_id="e101", patch={"label": "E-101"})],
    )

    compiled = SemanticTransactionCompiler(service).compile(document.id, transaction)

    assert compiled.assessment.valid is True
    assert not any(entry.kind == "system_boundary" for entry in compiled.assessment.requirements)


def test_duplicate_engineering_tags_are_rejected_before_write(tmp_path):
    service = _service(tmp_path)
    definition = service.symbols.get("buffer_tank")
    symbols = [
        SymbolElement(
            id=element_id,
            symbol_key=definition.key,
            position={"x": x, "y": 100},
            width=definition.width,
            height=definition.height,
            label="V-101",
        )
        for element_id, x in (("tank_a", 100), ("tank_b", 400))
    ]
    document = service.create_document(CreateDocumentRequest(name="Duplicate tags"))
    seeded = service.apply_transaction(
        document.id,
        TransactionRequest(
            expected_revision=0,
            operations=[AddElementOperation(element=symbol) for symbol in symbols],
        ),
    ).document
    transaction = SemanticTransaction(
        expected_revision=seeded.revision,
        operations=[UpdateElementOperation(element_id="tank_a", patch={"label": "V-101"})],
    )

    compiled = SemanticTransactionCompiler(service).compile(document.id, transaction)

    assert compiled.assessment.valid is False
    assert compiled.transaction is None
    issue = next(issue for issue in compiled.assessment.issues if issue.code == "TAG_DUPLICATE")
    assert issue.element_id in {"tank_a", "tank_b"}
    assert issue.available_values["element_ids"] == ["tank_a", "tank_b"]

    from agentcad.config import Settings
    from agentcad.mcp_server import build_mcp_server

    server, _transport = build_mcp_server(
        Settings(
            database_path=tmp_path / "semantic-requirements.db",
            cors_origins=[],
            frontend_dist=tmp_path / "dist",
            diagnostics_path=tmp_path / "diagnostics.jsonl",
        )
    )
    response = server._tool_manager.get_tool("compile_agent_transaction").fn(
        document_id=document.id,
        transaction=transaction,
    )
    assert response["assessment"]["valid"] is False
    assert any(issue["code"] == "TAG_DUPLICATE" for issue in response["assessment"]["issues"])
    assert service.get_document(document.id).revision == seeded.revision


def test_missing_opc_target_documents_are_rejected_before_write(tmp_path):
    service = _service(tmp_path)
    document = _seed_boundaries(service)
    cleared = service.apply_transaction(
        document.id,
        TransactionRequest(
            expected_revision=document.revision,
            operations=[
                UpdateElementOperation(element_id="waste_in", patch={"properties": {}}),
                UpdateElementOperation(element_id="waste_out", patch={"properties": {}}),
            ],
        ),
    ).document
    transaction = SemanticTransaction(expected_revision=cleared.revision, operations=[_bridge()])

    compiled = SemanticTransactionCompiler(service).compile(document.id, transaction)

    assert compiled.assessment.valid is False
    assert compiled.transaction is None
    missing = [
        issue
        for issue in compiled.assessment.issues
        if issue.code == "IR_OPC_TARGET_MISSING"
    ]
    assert len(missing) == 2
    assert {
        element_id
        for issue in missing
        for element_id in issue.available_values["element_ids"]
    } == {"waste_in", "waste_out"}
    assert service.get_document(document.id).revision == cleared.revision


def _add_opc_peer(service, document, element_id, symbol_key):
    source = next(element for element in document.elements if element.id == element_id)
    definition = service.symbols.get(symbol_key)
    peer_id = source.properties["target_document_id"]
    service.apply_transaction(
        peer_id,
        TransactionRequest(
            expected_revision=service.get_document(peer_id).revision,
            operations=[
                AddElementOperation(
                    element=SymbolElement(
                        id=f"peer_{element_id}",
                        symbol_key=symbol_key,
                        position={"x": 100, "y": 100},
                        width=definition.width,
                        height=definition.height,
                        label=source.label,
                        properties={"target_document_id": document.id},
                    )
                )
            ],
        ),
    )


def _add_opc_peers(service, document):
    for element in document.elements:
        if element.type != "symbol" or not element.symbol_key.startswith("off_page_connector_"):
            continue
        direction = element.symbol_key.rsplit("_", 1)[-1]
        reverse = "out" if direction == "in" else "in"
        _add_opc_peer(service, document, element.id, f"off_page_connector_{reverse}")


def test_nonexistent_opc_target_document_is_rejected_before_write(tmp_path):
    service = _service(tmp_path)
    document = _seed_boundaries(service)
    edited = service.apply_transaction(
        document.id,
        TransactionRequest(
            expected_revision=document.revision,
            operations=[
                UpdateElementOperation(
                    element_id="waste_in",
                    patch={"properties": {"target_document_id": "missing-peer"}},
                )
            ],
        ),
    ).document

    compiled = SemanticTransactionCompiler(service).compile(
        document.id,
        SemanticTransaction(expected_revision=edited.revision, operations=[_bridge()]),
    )

    assert compiled.assessment.valid is False
    assert compiled.transaction is None
    issue = next(
        issue
        for issue in compiled.assessment.issues
        if issue.code == "IR_CROSS_DOC_TARGET_MISSING"
    )
    assert issue.element_id == "waste_in"
    assert issue.available_values["element_ids"] == ["waste_in"]
    assert issue.available_values["object_ids"]
    assert service.get_document(document.id).revision == edited.revision


def test_opc_without_a_reverse_peer_is_rejected_before_write(tmp_path):
    service = _service(tmp_path)
    document = _seed_boundaries(service, with_peers=False)

    compiled = SemanticTransactionCompiler(service).compile(
        document.id,
        SemanticTransaction(expected_revision=document.revision, operations=[_bridge()]),
    )

    assert compiled.assessment.valid is False
    assert compiled.transaction is None
    unresolved = [
        issue
        for issue in compiled.assessment.issues
        if issue.code == "IR_CROSS_DOC_UNRESOLVED"
    ]
    assert len(unresolved) == 2
    assert {issue.element_id for issue in unresolved} == {"waste_in", "waste_out"}
    assert service.get_document(document.id).revision == document.revision


def test_opc_with_the_same_direction_as_its_declared_peer_is_rejected(tmp_path):
    service = _service(tmp_path)
    document = _seed_boundaries(service, with_peers=False)
    _add_opc_peer(service, document, "waste_in", "off_page_connector_in")
    _add_opc_peer(service, document, "waste_out", "off_page_connector_in")

    compiled = SemanticTransactionCompiler(service).compile(
        document.id,
        SemanticTransaction(expected_revision=document.revision, operations=[_bridge()]),
    )

    assert compiled.assessment.valid is False
    assert compiled.transaction is None
    issue = next(
        issue
        for issue in compiled.assessment.issues
        if issue.code == "IR_CROSS_DOC_UNRESOLVED"
    )
    assert issue.element_id == "waste_in"
    assert issue.available_values["element_ids"] == ["waste_in"]
    assert service.get_document(document.id).revision == document.revision
