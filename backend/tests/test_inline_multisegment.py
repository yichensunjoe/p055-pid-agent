"""B4: inline insertion on orthogonal multi-segment routes."""

from __future__ import annotations

from pathlib import Path

import pytest

from agentcad.agent_semantic_models import SemanticTransaction
from agentcad.models import (
    AddElementOperation,
    ConnectorElement,
    CreateDocumentRequest,
    Point,
    SymbolElement,
    TransactionRequest,
)
from agentcad.semantic_compiler_engine import SemanticTransactionCompiler
from agentcad.service import DocumentService
from agentcad.store import SQLiteDocumentStore
from agentcad.symbols import SymbolRegistry


def _service(tmp_path: Path) -> DocumentService:
    return DocumentService(SQLiteDocumentStore(tmp_path / "inline-multi.db"), SymbolRegistry())


def _seed(service: DocumentService, points: list[Point], obstacles: list[SymbolElement] | None = None, *, locked: bool = False):
    document = service.create_document(CreateDocumentRequest(name="Inline multi segment"))
    connector = ConnectorElement(
        id="main",
        points=points,
        routing="manual",
        process_tag="DN50-PG-1001-CS",
        medium="water",
        nominal_diameter="DN50",
        flow_direction="forward",
        system_id="system_default",
        layer_id="layer_default",
        metadata={"main_route_id": "main", "drafting_lock": locked},
    )
    operations = [AddElementOperation(element=connector)]
    operations.extend(AddElementOperation(element=item) for item in obstacles or [])
    result = service.apply_transaction(
        document.id,
        TransactionRequest(expected_revision=0, operations=operations, source="system"),
    )
    return result.document


def _transaction(document, *, tag="GV-MULTI"):
    return SemanticTransaction.model_validate(
        {
            "expected_revision": document.revision,
            "operations": [
                {
                    "op": "insert_inline_symbol",
                    "connector_id": "main",
                    "symbol_key": "gate_valve",
                    "tag": tag,
                    "element_id": "gate",
                    "upstream_connector_id": "line_before",
                    "downstream_connector_id": "line_after",
                }
            ],
        }
    )


def _obstacle(element_id: str, x: float, y: float) -> SymbolElement:
    return SymbolElement(
        id=element_id,
        symbol_key="ball_valve",
        position=Point(x=x - 30, y=y - 25),
        width=60,
        height=50,
        label="OTHER",
    )


@pytest.mark.parametrize(
    ("points", "selected"),
    [
        (
            [Point(x=100, y=300), Point(x=250, y=300), Point(x=250, y=500), Point(x=500, y=500)],
            2,
        ),
        (
            [
                Point(x=100, y=300),
                Point(x=250, y=300),
                Point(x=250, y=520),
                Point(x=500, y=520),
                Point(x=700, y=520),
            ],
            2,
        ),
        (
            [
                Point(x=100, y=300),
                Point(x=300, y=300),
                Point(x=300, y=540),
                Point(x=520, y=540),
                Point(x=520, y=300),
            ],
            1,
        ),
    ],
    ids=["L", "Z", "U"],
)
def test_inline_multisegment_inserts_on_the_longest_clear_segment(
    tmp_path: Path, points: list[Point], selected: int
) -> None:
    service = _service(tmp_path)
    seeded = _seed(service, points)
    compiled = SemanticTransactionCompiler(service).compile(seeded.id, _transaction(seeded))
    assert compiled.assessment.valid is True, compiled.assessment.issues
    result = service.apply_transaction(seeded.id, compiled.transaction, source="system")
    document = result.document

    gate = next(item for item in document.elements if item.id == "gate")
    start, end = points[selected], points[selected + 1]
    before = next(item for item in document.elements if item.id == "line_before")
    after = next(item for item in document.elements if item.id == "line_after")
    upstream_port = before.points[-1]
    downstream_port = after.points[0]
    assert (upstream_port.x + downstream_port.x) / 2 == pytest.approx((start.x + end.x) / 2)
    assert (upstream_port.y + downstream_port.y) / 2 == pytest.approx((start.y + end.y) / 2)
    assert gate.symbol_key == "gate_valve"
    assert before.points[:-1] == points[: selected + 1]
    assert after.points[1:] == points[selected + 1 :]
    assert before.flow_direction == "forward"
    assert after.flow_direction == "forward"
    assert before.medium == after.medium == "water"
    assert before.nominal_diameter == after.nominal_diameter == "DN50"
    assert before.system_id == after.system_id == "system_default"
    assert before.layer_id == after.layer_id == "layer_default"
    assert before.metadata["main_route_id"] == after.metadata["main_route_id"] == "main"

    undone = service.undo(document.id)
    assert "gate" not in {item.id for item in undone.elements}
    assert "main" in {item.id for item in undone.elements}
    redone = service.redo(document.id)
    assert "gate" in {item.id for item in redone.elements}
    assert "main" not in {item.id for item in redone.elements}
    assert service.audit.verify_chain().ok is True


def test_inline_multisegment_rejects_when_every_segment_is_too_short(tmp_path: Path) -> None:
    service = _service(tmp_path)
    seeded = _seed(service, [Point(x=100, y=100), Point(x=120, y=100), Point(x=120, y=140)])
    compiled = SemanticTransactionCompiler(service).compile(seeded.id, _transaction(seeded))
    assert compiled.assessment.valid is False
    assert any(issue.code == "inline_no_clear_route" for issue in compiled.assessment.issues)
    assert service.get_document(seeded.id).revision == seeded.revision


def test_inline_multisegment_rejects_any_diagonal_segment(tmp_path: Path) -> None:
    service = _service(tmp_path)
    from agentcad.models import Document
    from agentcad.store import StoredDocument

    seeded = Document(
        id="doc_diagonal",
        name="diagonal",
        revision=0,
        elements=[
            ConnectorElement(
                id="main",
                points=[Point(x=100, y=100), Point(x=300, y=100), Point(x=500, y=140)],
                routing="manual",
                flow_direction="forward",
            )
        ],
    )
    service.store.save(StoredDocument(document=seeded, undo_stack=[], redo_stack=[]))
    compiled = SemanticTransactionCompiler(service).compile(seeded.id, _transaction(seeded))
    assert compiled.assessment.valid is False
    assert any(issue.code == "inline_route_not_supported" for issue in compiled.assessment.issues)
    assert service.get_document(seeded.id).revision == seeded.revision


def test_inline_multisegment_refuses_a_locked_route(tmp_path: Path) -> None:
    service = _service(tmp_path)
    seeded = _seed(service, [Point(x=100, y=300), Point(x=250, y=300), Point(x=250, y=500)], locked=True)
    compiled = SemanticTransactionCompiler(service).compile(seeded.id, _transaction(seeded))
    assert compiled.assessment.valid is False
    assert any(issue.code == "inline_connector_locked" for issue in compiled.assessment.issues)
    assert service.get_document(seeded.id).revision == seeded.revision


def test_inline_multisegment_rejects_when_the_longest_segment_is_obstructed(tmp_path: Path) -> None:
    service = _service(tmp_path)
    points = [Point(x=100, y=300), Point(x=250, y=300), Point(x=250, y=500)]
    seeded = _seed(service, points, obstacles=[_obstacle("obstacle", 250, 400), _obstacle("obstacle2", 175, 300)])
    compiled = SemanticTransactionCompiler(service).compile(seeded.id, _transaction(seeded))
    assert compiled.assessment.valid is False
    assert any(issue.code == "inline_no_clear_route" for issue in compiled.assessment.issues)
    assert service.get_document(seeded.id).revision == seeded.revision
    assert {item.id for item in service.get_document(seeded.id).elements} == {"main", "obstacle", "obstacle2"}
