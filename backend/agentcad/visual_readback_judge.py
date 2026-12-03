from __future__ import annotations

import hashlib
import json
from typing import Any, Literal, Protocol

from pydantic import Field

from .models import StrictModel
from .pidqa_verifier import PidqaQuestion, PidqaQuiz

VisualClarityCode = Literal[
    "VISUAL_TAG_AMBIGUOUS",
    "VISUAL_CROSSING_CONFUSED",
    "VISUAL_VALVE_CROWDED",
    "VISUAL_FLOW_DIRECTION_UNCLEAR",
    "VISUAL_SHEET_OVERDENSE",
]


class VisualClarityFinding(StrictModel):
    finding_id: str
    code: VisualClarityCode
    layer: Literal["layer1_deterministic", "layer2_blind_vlm"]
    severity: Literal["warning", "error"] = "warning"
    message: str = ""
    question_ids: list[str] = Field(default_factory=list)
    element_ids: list[str] = Field(default_factory=list)
    page: int = Field(default=1, ge=1)
    details: dict[str, Any] = Field(default_factory=dict)
    may_mutate_semantics: Literal[False] = False
    may_approve_release: Literal[False] = False
    engineering_write_authority: Literal["none"] = "none"
    approval_authority: Literal["none"] = "none"
    repair_scope: Literal["layout_only"] = "layout_only"


class VisualReadbackAnswer(StrictModel):
    question_id: str
    category: str
    actual_answer_json: str
    correct: bool


class VisualReadbackReport(StrictModel):
    schema_name: Literal["pid-agent.visual-readback-report"] = Field(
        default="pid-agent.visual-readback-report", alias="schema"
    )
    version: Literal[1] = 1
    total_questions: int
    correct_questions: int
    readback_qa_accuracy: float
    answers: list[VisualReadbackAnswer]
    findings: list[VisualClarityFinding]


class BlindVisionClient(Protocol):
    def read_png_questions(
        self, png_bytes: bytes, questions: list[dict]
    ) -> dict[str, str]: ...


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _answer_json(value: str) -> str:
    try:
        return _canonical(json.loads(value))
    except (json.JSONDecodeError, TypeError):
        return _canonical(value)


def _expected(question: PidqaQuestion) -> Any:
    return json.loads(question.ground_truth_json)


def _code(question: PidqaQuestion) -> VisualClarityCode:
    if question.query.get("subject") == "flow_direction":
        return "VISUAL_FLOW_DIRECTION_UNCLEAR"
    if question.category == "spatial_connections":
        return "VISUAL_CROSSING_CONFUSED"
    if question.category == "spatial_counting":
        return "VISUAL_VALVE_CROWDED"
    if question.category == "simple_counting":
        return "VISUAL_SHEET_OVERDENSE"
    return "VISUAL_TAG_AMBIGUOUS"


def _element_ids(questions: list[PidqaQuestion]) -> list[str]:
    ids = {
        value
        for question in questions
        for key, value in question.query.items()
        if key in {"element_id", "source_element_id", "target_element_id", "connector_id"}
        and value
    }
    return sorted(ids)


def judge_blind_visual_readback(
    *,
    png_bytes: bytes,
    quiz: PidqaQuiz,
    client: BlindVisionClient,
    layer1_passed: bool,
) -> VisualReadbackReport:
    public_questions = [question.public_payload() for question in quiz.questions]
    raw_answers = client.read_png_questions(png_bytes, public_questions)
    answers: list[VisualReadbackAnswer] = []
    wrong: list[PidqaQuestion] = []
    for question in quiz.questions:
        actual = _answer_json(raw_answers.get(question.question_id, ""))
        expected = _expected(question)
        actual_value = json.loads(actual)
        if (
            question.query.get("subject") == "direct_connections"
            and isinstance(actual_value, list)
            and isinstance(expected, list)
            and all(isinstance(item, str) for item in actual_value)
            and all(isinstance(item, str) for item in expected)
        ):
            correct = sorted(actual_value) == sorted(expected)
        else:
            correct = actual == _canonical(expected)
        answers.append(
            VisualReadbackAnswer(
                question_id=question.question_id,
                category=question.category,
                actual_answer_json=actual,
                correct=correct,
            )
        )
        if not correct:
            wrong.append(question)

    findings: list[VisualClarityFinding] = []
    if layer1_passed:
        by_code: dict[str, list[PidqaQuestion]] = {}
        for question in wrong:
            by_code.setdefault(_code(question), []).append(question)
        for code, questions in sorted(by_code.items()):
            question_ids = sorted(question.question_id for question in questions)
            findings.append(
                VisualClarityFinding(
                    finding_id="visual_" + hashlib.sha256(
                        _canonical({"code": code, "questions": question_ids}).encode("utf-8")
                    ).hexdigest()[:32],
                    code=code,
                    layer="layer2_blind_vlm",
                    message="Blind visual reading disagreed with deterministic readback.",
                    question_ids=question_ids,
                    element_ids=_element_ids(questions),
                    details={"source": "blind_visual_readback"},
                )
            )
    correct_count = sum(answer.correct for answer in answers)
    return VisualReadbackReport(
        total_questions=len(answers),
        correct_questions=correct_count,
        readback_qa_accuracy=round(correct_count / len(answers), 4) if answers else 0.0,
        answers=answers,
        findings=findings,
    )


__all__ = [
    "BlindVisionClient",
    "VisualClarityFinding",
    "VisualReadbackAnswer",
    "VisualReadbackReport",
    "judge_blind_visual_readback",
]
