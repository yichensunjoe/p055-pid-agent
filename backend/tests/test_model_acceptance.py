from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agentcad.agent_semantic_models import (
    ConnectPortsOperation,
    ReconnectConnectorOperation,
    ReplaceSymbolOperation,
    SafeDeleteElementOperation,
    SemanticAgentPlan,
    SemanticTransaction,
)
from agentcad.config import Settings
from agentcad.llm import OpenAICompatiblePlanner, ProviderConnectionError
from agentcad.main import create_app
from agentcad.model_acceptance import ModelMatrixRequest, run_model_matrix
from agentcad.models import (
    AddElementOperation,
    Point,
    ProviderConfig,
    SymbolElement,
    UpdateElementOperation,
)
from agentcad.semantic_planner import SemanticAgentPlanner
from agentcad.symbols import SymbolRegistry


def provider():
    return ProviderConfig(base_url="http://model.test/v1", model="matrix-model", api_key="secret")


def valid_plan(self, document_id, request):
    revision = self.service.get_document(document_id).revision
    prompt = request.prompt
    if "added_valve" in prompt:
        definition = self.symbols.get("ball_valve")
        operations = [
            AddElementOperation(
                element=SymbolElement(
                    id="added_valve",
                    symbol_key="ball_valve",
                    position=Point(x=850, y=120),
                    width=definition.width,
                    height=definition.height,
                    label="ADDED",
                )
            ),
            ConnectPortsOperation(
                connector_id="added_pipe",
                source_element_id="target",
                source_port_id="out",
                target_element_id="added_valve",
                target_port_id="in",
            ),
        ]
    elif "向右移动" in prompt:
        operations = [
            UpdateElementOperation(
                element_id="target",
                patch={"position": {"x": 400, "y": 120}},
            )
        ]
    elif "替换为" in prompt:
        symbol_key = prompt.split("替换为", 1)[1].split("，", 1)[0].strip()
        operations = [ReplaceSymbolOperation(element_id="target", symbol_key=symbol_key)]
    elif "重新连接" in prompt:
        operations = [
            ReconnectConnectorOperation(
                connector_id="pipe_main",
                endpoint="target",
                element_id="spare",
                port_id="in",
            )
        ]
    else:
        operations = [
            SafeDeleteElementOperation(
                element_id="target",
                connection_policy="delete_connectors",
            )
        ]
    return SemanticAgentPlan(
        explanation="deterministic acceptance plan",
        transaction=SemanticTransaction(
            expected_revision=revision,
            label="Acceptance scenario",
            operations=operations,
        ),
    )


@pytest.fixture(autouse=True)
def _stub_minimum_completion(monkeypatch):
    monkeypatch.setattr(
        OpenAICompatiblePlanner,
        "test_provider",
        lambda self, override: {
            "ok": True,
            "method": "chat_completion",
            "model_available": True,
            "available_model_count": 1,
            "latency_ms": 1.0,
            "message": "local minimum completion fixture",
        },
    )


def test_matrix_binds_minimum_completion_to_each_candidate(monkeypatch):
    monkeypatch.setattr(SemanticAgentPlanner, "plan", valid_plan)
    calls = []

    def check(self, override):
        calls.append(override.model)
        return {
            "ok": True,
            "method": "chat_completion",
            "model_available": True,
            "available_model_count": 1,
            "latency_ms": 1.0,
            "message": "minimum completion verified",
        }

    monkeypatch.setattr(OpenAICompatiblePlanner, "test_provider", check)
    reports = []
    for model in ("candidate-a", "candidate-b"):
        reports.append(
            run_model_matrix(
                ModelMatrixRequest(
                    provider=ProviderConfig(base_url="http://model.test/v1", model=model),
                    repetitions=1,
                    max_replans=0,
                ),
                SymbolRegistry(),
            )
        )

    assert calls == ["candidate-a", "candidate-b"]
    assert all(report.minimum_completion.ok for report in reports)
    assert all(report.minimum_completion.method == "chat_completion" for report in reports)
    assert all(report.total_cases == 5 for report in reports)
    assert {case.scenario for case in reports[0].cases} == {
        case.scenario for case in reports[1].cases
    }


def test_matrix_does_not_run_scenarios_when_minimum_completion_fails(monkeypatch):
    def fail(self, override):
        raise ProviderConnectionError("offline", provider=override)

    monkeypatch.setattr(OpenAICompatiblePlanner, "test_provider", fail)
    calls = []

    def plan(self, document_id, request):
        calls.append(document_id)
        return valid_plan(self, document_id, request)

    monkeypatch.setattr(SemanticAgentPlanner, "plan", plan)

    with pytest.raises(ProviderConnectionError):
        run_model_matrix(
            ModelMatrixRequest(provider=provider(), repetitions=1, max_replans=0),
            SymbolRegistry(),
        )

    assert calls == []


def test_model_matrix_passes_only_after_repeated_topology_assertions(monkeypatch):
    monkeypatch.setattr(SemanticAgentPlanner, "plan", valid_plan)
    report = run_model_matrix(
        ModelMatrixRequest(provider=provider(), repetitions=3, max_replans=2),
        SymbolRegistry(),
    )

    assert report.accepted is True
    assert report.total_cases == 15
    assert report.passed_cases == 15
    assert report.failed_cases == 0
    assert report.blocked_cases == 0
    assert report.pass_rate == 1


def test_single_repetition_is_a_trial_not_an_acceptance(monkeypatch):
    monkeypatch.setattr(SemanticAgentPlanner, "plan", valid_plan)
    report = run_model_matrix(
        ModelMatrixRequest(provider=provider(), repetitions=1, max_replans=2),
        SymbolRegistry(),
    )

    assert report.passed_cases == 5
    assert report.accepted is False
    assert report.minimum_acceptance_repetitions == 3


def test_model_matrix_uses_structured_replan_until_valid(monkeypatch):
    def invalid_initial(self, document_id, request):
        revision = self.service.get_document(document_id).revision
        return SemanticAgentPlan(
            explanation="invalid first attempt",
            transaction=SemanticTransaction(
                expected_revision=revision,
                label="Invalid first attempt",
                operations=[
                    UpdateElementOperation(
                        element_id="missing_element",
                        patch={"position": {"x": 10, "y": 10}},
                    )
                ],
            ),
        )

    def repaired(self, document_id, request, failure):
        assert failure.valid is False
        assert failure.issues[0].code == "element_not_found"
        generated = type("GenerateRequest", (), {"prompt": request.prompt})()
        return valid_plan(self, document_id, generated)

    monkeypatch.setattr(SemanticAgentPlanner, "plan", invalid_initial)
    monkeypatch.setattr(SemanticAgentPlanner, "replan", repaired)
    report = run_model_matrix(
        ModelMatrixRequest(provider=provider(), repetitions=1, max_replans=2),
        SymbolRegistry(),
    )

    assert report.passed_cases == 5
    assert all(case.attempts == 1 for case in report.cases)
    assert all("element_not_found" in case.issue_codes for case in report.cases)
    assert report.convergence_rate == 1
    assert report.accepted is False


def test_matrix_reports_real_zero_touch_and_weighted_readback_metrics(monkeypatch):
    monkeypatch.setattr(SemanticAgentPlanner, "plan", valid_plan)

    report = run_model_matrix(
        ModelMatrixRequest(provider=provider(), repetitions=1, max_replans=0),
        SymbolRegistry(),
    )

    assert report.readback_question_count > 0
    assert report.readback_correct_questions <= report.readback_question_count
    assert report.readback_qa_accuracy == pytest.approx(
        report.readback_correct_questions / report.readback_question_count, abs=1e-4
    )
    assert report.zero_touch_pass_rate == pytest.approx(
        sum(case.zero_touch_passed for case in report.cases) / len(report.cases), abs=1e-4
    )
    assert all(case.readback_question_count > 0 for case in report.cases if case.status == "passed")
    assert report.manual_adjustment_ops == sum(case.manual_adjustment_ops for case in report.cases)


def test_model_matrix_replans_after_applied_topology_assertion_fails():
    class IncompleteThenCompletePlanner(SemanticAgentPlanner):
        def plan(self, document_id, request):
            if "added_valve" not in request.prompt:
                return valid_plan(self, document_id, request)
            revision = self.service.get_document(document_id).revision
            definition = self.symbols.get("ball_valve")
            return SemanticAgentPlan(
                explanation="incomplete add_connect first attempt",
                transaction=SemanticTransaction(
                    expected_revision=revision,
                    label="Incomplete add_connect",
                    operations=[
                        AddElementOperation(
                            element=SymbolElement(
                                id="added_valve",
                                symbol_key="ball_valve",
                                position=Point(x=850, y=120),
                                width=definition.width,
                                height=definition.height,
                                label="ADDED",
                            )
                        )
                    ],
                ),
            )

        def replan(self, document_id, request, failure):
            assert failure.valid is False
            assert failure.issues[0].code == "topology_assertion_failed"
            generated = type("GenerateRequest", (), {"prompt": request.prompt})()
            return valid_plan(self, document_id, generated)

    report = run_model_matrix(
        ModelMatrixRequest(provider=provider(), repetitions=1, max_replans=1),
        SymbolRegistry(),
        planner_factory=IncompleteThenCompletePlanner,
    )

    add_connect = next(case for case in report.cases if case.scenario == "add_connect")
    assert add_connect.status == "passed"
    assert add_connect.attempts == 1
    assert "topology_assertion_failed" in add_connect.issue_codes
    assert add_connect.message == "topology assertion passed"


def test_model_matrix_retries_retryable_provider_failure_without_counting_replan():
    calls = 0

    class FlakyOncePlanner(SemanticAgentPlanner):
        def plan(self, document_id, request):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise ProviderConnectionError("temporary offline", provider=request.provider)
            return valid_plan(self, document_id, request)

    report = run_model_matrix(
        ModelMatrixRequest(
            provider=provider(),
            repetitions=1,
            max_replans=0,
            provider_retries=1,
        ),
        SymbolRegistry(),
        planner_factory=FlakyOncePlanner,
    )

    assert all(case.status == "passed" for case in report.cases)
    assert all(case.attempts == 0 for case in report.cases)
    assert report.blocked_cases == 0
    assert report.failed_cases == 0
    assert calls == 6  # one retry plus one successful plan for each of five scenarios


def test_model_matrix_marks_retryable_provider_failure_blocked(monkeypatch):
    def blocked(self, document_id, request):
        raise ProviderConnectionError("offline", provider=request.provider)

    monkeypatch.setattr(SemanticAgentPlanner, "plan", blocked)
    report = run_model_matrix(
        ModelMatrixRequest(provider=provider(), repetitions=1, max_replans=0),
        SymbolRegistry(),
    )

    assert report.accepted is False
    assert report.blocked_cases == 5
    assert report.failed_cases == 0


def settings(tmp_path: Path):
    return Settings(
        database_path=tmp_path / "acceptance.db",
        cors_origins=["http://localhost:5173"],
        frontend_dist=tmp_path / "missing",
        diagnostics_path=tmp_path / "diagnostics.jsonl",
    )


def test_acceptance_endpoint_never_echoes_api_key(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(SemanticAgentPlanner, "plan", valid_plan)
    client = TestClient(create_app(settings(tmp_path)))
    response = client.post(
        "/api/v2/acceptance/model-matrix",
        json={
            "provider": {
                "base_url": "http://model.test/v1",
                "model": "matrix-model",
                "api_key": "secret-provider-key",
                "timeout_seconds": 30,
            },
            "repetitions": 3,
            "max_replans": 2,
        },
    )

    assert response.status_code == 200
    assert response.json()["accepted"] is True
    assert "secret-provider-key" not in response.text


def test_acceptance_browser_ui_is_available(tmp_path: Path):
    client = TestClient(create_app(settings(tmp_path)))
    response = client.get("/api/v2/acceptance/model-matrix/ui")

    assert response.status_code == 200
    assert "真实模型验收矩阵" in response.text
    assert "localStorage" in response.text


def test_model_acceptance_replace_scenario_keeps_quality_above_98(tmp_path) -> None:
    from agentcad.agent_semantic import SemanticTransactionCompiler
    from agentcad.agent_semantic_models import ReplaceSymbolOperation
    from agentcad.annotation_layout import measure_annotation_quality
    from agentcad.drafting_engine import DraftingEngine
    from agentcad.model_acceptance import _seed
    from agentcad.service import DocumentService
    from agentcad.store import SQLiteDocumentStore
    from agentcad.symbols import SymbolRegistry

    service = DocumentService(SQLiteDocumentStore(tmp_path / "matrix-replace.db"), SymbolRegistry())
    document, _primary, _replacement = _seed(service, service.symbols)
    operations = SemanticTransactionCompiler(service)._replace_symbol(
        document,
        ReplaceSymbolOperation(
            element_id="target", symbol_key="horizontal_vessel", preserve_size=False
        ),
        0,
    )
    working = service._stage_mutation(document, operations)
    assert next(item for item in working.elements if item.id == "target").symbol_key == "horizontal_vessel"
    quality = measure_annotation_quality(working, service.symbols)
    assert quality.text_symbol_overlaps == 0
    assert quality.text_text_overlaps == 0
    assert DraftingEngine(service).report_document(working).score >= 98
