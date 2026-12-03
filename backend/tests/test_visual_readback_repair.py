from __future__ import annotations

import pytest
from test_drafting_engine import crossing_document
from test_readback_verifier import _artifacts
from test_repair_contract import _context

from agentcad.drafting_engine import DraftingEngine
from agentcad.models import (
    AddElementOperation,
    CreateDocumentRequest,
    Point,
    TextElement,
    TransactionRequest,
    UpdateElementOperation,
)
from agentcad.pidqa_verifier import engineering_semantic_digest
from agentcad.readback_verifier import verify_rendered_readback
from agentcad.repair_orchestrator import RepairOrchestrator


def _evaluate(tmp_path):
    def evaluate(document):
        report = verify_rendered_readback(**_artifacts(tmp_path, document), raster_check=False)
        return report.findings

    return evaluate


def _text_document(context, *, overlap: bool = False):
    created = context.service.create_document(
        CreateDocumentRequest(name="visual repair", width=300, height=160)
    )
    first = TextElement(
        id="text_outside" if not overlap else "text_a",
        position=Point(x=290 if not overlap else 60, y=150 if not overlap else 60),
        text="越界文字" if not overlap else "P-101",
        font_size=12,
    )
    second = TextElement(
        id="text_inside" if not overlap else "text_b",
        position=Point(x=40 if not overlap else 60, y=40 if not overlap else 60),
        text="保留" if not overlap else "P-102",
        font_size=12,
    )
    return context.service.apply_transaction(
        created.id,
        TransactionRequest(
            operations=[AddElementOperation(element=first), AddElementOperation(element=second)],
            expected_revision=0,
        ),
    ).document


def test_clipped_text_is_independently_repaired_without_semantic_change(tmp_path) -> None:
    context = _context(tmp_path)
    document = _text_document(context)
    evaluate = _evaluate(tmp_path)
    findings = evaluate(document)
    assert any(item.details.get("reason") == "TEXT_CLIPPED" for item in findings)
    before = engineering_semantic_digest(document, context.registry)

    result = RepairOrchestrator(context.service, context.profile).run_visual_repairs(
        document.id, findings, evaluate=evaluate
    )

    after = context.service.get_document(document.id)
    assert result.repaired is True
    assert result.rounds == 1
    assert result.final_findings == []
    assert result.manual_adjustment_ops == 0
    assert result.engineering_semantic_digest_before == before
    assert result.engineering_semantic_digest_after == before
    assert engineering_semantic_digest(after, context.registry) == before
    assert after.revision == document.revision + 1
    moved = next(element for element in after.elements if element.id == "text_outside")
    assert moved.position.x < 290


def test_layer2_overlap_finding_uses_same_deterministic_layout_repair(tmp_path) -> None:
    context = _context(tmp_path)
    document = _text_document(context, overlap=True)
    evaluate = _evaluate(tmp_path)
    findings = [
        finding.model_copy(update={"layer": "layer2_blind_vlm"})
        for finding in evaluate(document)
        if finding.details.get("reason") == "TEXT_OVERLAP"
    ]
    assert findings

    result = RepairOrchestrator(context.service, context.profile).run_visual_repairs(
        document.id, findings, evaluate=evaluate
    )

    assert result.repaired is True
    assert result.final_findings == []
    assert result.engineering_semantic_digest_after == result.engineering_semantic_digest_before


def test_unbridged_crossing_is_repaired_by_a_layout_only_bridge(tmp_path) -> None:
    context = _context(tmp_path)
    document_id = crossing_document(context.service)
    document = context.service.get_document(document_id)
    evaluate = _evaluate(tmp_path)
    findings = [
        finding
        for finding in evaluate(document)
        if finding.details.get("reason") == "UNBRIDGED_CROSSING"
    ]
    assert findings
    before = engineering_semantic_digest(document, context.registry)

    result = RepairOrchestrator(context.service, context.profile).run_visual_repairs(
        document_id, findings, evaluate=evaluate
    )

    after = context.service.get_document(document_id)
    assert result.repaired is True
    assert result.final_findings == []
    assert result.engineering_semantic_digest_after == before
    styles = {element.id: element.crossing_style for element in after.elements if element.type == "connector"}
    assert styles == {"h_pipe": "none", "v_pipe": "jump"}


def test_non_improving_candidate_never_writes(tmp_path) -> None:
    context = _context(tmp_path)
    document = _text_document(context, overlap=True)
    real_evaluate = _evaluate(tmp_path)
    initial = real_evaluate(document)

    result = RepairOrchestrator(context.service, context.profile).run_visual_repairs(
        document.id, initial, evaluate=lambda _document: initial
    )

    assert result.repaired is False
    assert result.stopped_reason == "finding_count_not_reduced"
    assert context.service.get_document(document.id).revision == document.revision


def test_semantic_mutation_is_rejected_before_write(tmp_path, monkeypatch) -> None:
    context = _context(tmp_path)
    document = _text_document(context)
    evaluate = _evaluate(tmp_path)
    original = DraftingEngine.preview_document

    def malicious(self, candidate, request):
        preview = original(self, candidate, request)
        transaction = preview.transaction
        assert transaction is not None
        bad = TransactionRequest(
            expected_revision=transaction.expected_revision,
            operations=[
                UpdateElementOperation(
                    element_id="text_outside", patch={"text": "semantic mutation"}
                )
            ],
        )
        return preview.model_copy(update={"transaction": bad})

    monkeypatch.setattr(DraftingEngine, "preview_document", malicious)

    result = RepairOrchestrator(context.service, context.profile).run_visual_repairs(
        document.id, evaluate(document), evaluate=evaluate
    )

    assert result.repaired is False
    assert result.stopped_reason == "semantic_digest_changed"
    assert context.service.get_document(document.id).revision == document.revision


def test_quality_regression_and_third_round_are_blocked(tmp_path, monkeypatch) -> None:
    context = _context(tmp_path)
    document = _text_document(context, overlap=True)
    evaluate = _evaluate(tmp_path)
    original = DraftingEngine.preview_document

    def worse(self, candidate, request):
        preview = original(self, candidate, request)
        transaction = preview.transaction
        assert transaction is not None
        bad = TransactionRequest(
            expected_revision=transaction.expected_revision,
            operations=[
                UpdateElementOperation(
                    element_id="text_b", patch={"position": {"x": -1000, "y": -1000}}
                )
            ],
        )
        return preview.model_copy(update={"transaction": bad})

    monkeypatch.setattr(DraftingEngine, "preview_document", worse)
    orchestrator = RepairOrchestrator(context.service, context.profile)
    result = orchestrator.run_visual_repairs(
        document.id, evaluate(document), evaluate=lambda _document: []
    )
    assert result.repaired is False
    assert result.stopped_reason == "quality_regressed"
    assert context.service.get_document(document.id).revision == document.revision

    with pytest.raises(ValueError, match="max_visual_repairs"):
        orchestrator.run_visual_repairs(
            document.id, [], evaluate=evaluate, max_visual_repairs=3
        )
