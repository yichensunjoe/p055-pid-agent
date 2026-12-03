from __future__ import annotations

import json

import pytest
from pydantic import ValidationError
from test_dexpi_export import _document

from agentcad.engineering_ir import build_engineering_graph
from agentcad.pidqa_verifier import generate_pidqa_quiz
from agentcad.symbols import SymbolRegistry
from agentcad.visual_readback_judge import (
    VisualClarityFinding,
    judge_blind_visual_readback,
)


class FakeVisionClient:
    def __init__(self, quiz, wrong_ids: set[str] | None = None):
        self.answers = {
            question.question_id: (
                "wrong" if question.question_id in (wrong_ids or set()) else question.ground_truth_json
            )
            for question in quiz.questions
        }
        self.png_bytes = b""
        self.questions = []

    def read_png_questions(self, png_bytes: bytes, questions: list[dict]) -> dict[str, str]:
        self.png_bytes = png_bytes
        self.questions = questions
        return {question["question_id"]: self.answers[question["question_id"]] for question in questions}


def _quiz(tmp_path):
    document = _document(tmp_path)
    return generate_pidqa_quiz(document, build_engineering_graph(document, SymbolRegistry()))


def test_blind_client_receives_only_png_and_public_question_fields(tmp_path) -> None:
    quiz = _quiz(tmp_path)
    client = FakeVisionClient(quiz)

    report = judge_blind_visual_readback(
        png_bytes=b"real-png-bytes",
        quiz=quiz,
        client=client,
        layer1_passed=True,
    )

    assert client.png_bytes == b"real-png-bytes"
    assert len(client.questions) == len(quiz.questions)
    assert all(
        set(question) == {"question_id", "category", "prompt", "answer_kind"}
        for question in client.questions
    )
    assert all("ground_truth" not in json.dumps(question) for question in client.questions)
    assert report.readback_qa_accuracy == 1.0
    assert report.findings == []


def test_visual_tag_error_is_diagnostic_only_when_layer1_passed(tmp_path) -> None:
    quiz = _quiz(tmp_path)
    target = next(
        question
        for question in quiz.questions
        if question.query.get("subject") == "object_value"
        and question.query.get("field") == "tag"
    )
    client = FakeVisionClient(quiz, {target.question_id})

    report = judge_blind_visual_readback(
        png_bytes=b"png", quiz=quiz, client=client, layer1_passed=True
    )

    assert report.readback_qa_accuracy < 1.0
    finding = next(item for item in report.findings if target.question_id in item.question_ids)
    assert finding.code == "VISUAL_TAG_AMBIGUOUS"
    assert finding.layer == "layer2_blind_vlm"
    assert finding.engineering_write_authority == "none"
    assert finding.approval_authority == "none"

    blocked_client = FakeVisionClient(quiz, {target.question_id})
    blocked = judge_blind_visual_readback(
        png_bytes=b"png", quiz=quiz, client=blocked_client, layer1_passed=False
    )
    assert blocked.readback_qa_accuracy < 1.0
    assert blocked.findings == []


def test_flow_error_has_a_specific_visual_clarity_code(tmp_path) -> None:
    quiz = _quiz(tmp_path)
    target = next(question for question in quiz.questions if question.query.get("subject") == "flow_direction")
    client = FakeVisionClient(quiz, {target.question_id})

    report = judge_blind_visual_readback(
        png_bytes=b"png", quiz=quiz, client=client, layer1_passed=True
    )

    finding = next(item for item in report.findings if target.question_id in item.question_ids)
    assert finding.code == "VISUAL_FLOW_DIRECTION_UNCLEAR"


def test_visual_finding_can_never_gain_engineering_or_release_authority() -> None:
    finding = VisualClarityFinding(
        finding_id="visual_test",
        code="VISUAL_TAG_AMBIGUOUS",
        layer="layer2_blind_vlm",
        message="diagnostic only",
        question_ids=["q1"],
        element_ids=["el1"],
    )

    assert finding.may_mutate_semantics is False
    assert finding.may_approve_release is False
    assert finding.engineering_write_authority == "none"
    assert finding.approval_authority == "none"
    assert finding.repair_scope == "layout_only"
    with pytest.raises(ValidationError):
        finding.may_mutate_semantics = True
    with pytest.raises(ValidationError):
        finding.may_approve_release = True
    with pytest.raises(ValidationError):
        finding.engineering_write_authority = "write"
    with pytest.raises(ValidationError):
        VisualClarityFinding(
            finding_id="visual_bad",
            code="VISUAL_TAG_AMBIGUOUS",
            layer="layer2_blind_vlm",
            message="not allowed",
            operations=[{"op": "delete_element"}],
        )


def test_unordered_peer_set_is_not_a_visual_defect(tmp_path) -> None:
    quiz = _quiz(tmp_path)
    target = next(
        question
        for question in quiz.questions
        if question.query.get("subject") == "direct_connections"
        and len(json.loads(question.ground_truth_json)) > 1
    )
    client = FakeVisionClient(quiz)
    client.answers[target.question_id] = json.dumps(
        list(reversed(json.loads(target.ground_truth_json)))
    )

    report = judge_blind_visual_readback(
        png_bytes=b"png", quiz=quiz, client=client, layer1_passed=True
    )

    answer = next(item for item in report.answers if item.question_id == target.question_id)
    assert answer.correct is True
    assert all(target.question_id not in finding.question_ids for finding in report.findings)


def test_malformed_peer_list_is_wrong_answer_not_an_exception(tmp_path) -> None:
    quiz = _quiz(tmp_path)
    target = next(
        question for question in quiz.questions if question.query.get("subject") == "direct_connections"
    )
    client = FakeVisionClient(quiz)
    client.answers[target.question_id] = json.dumps(["P-101A", 1])

    report = judge_blind_visual_readback(
        png_bytes=b"png", quiz=quiz, client=client, layer1_passed=True
    )

    answer = next(item for item in report.answers if item.question_id == target.question_id)
    assert answer.correct is False
