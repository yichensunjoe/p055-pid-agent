from __future__ import annotations

import subprocess

import pytest
from test_model_acceptance import valid_plan

from agentcad.cli import main
from agentcad.kimi_cli_provider import KimiCliPlanner, KimiCliSemanticPlanner
from agentcad.model_acceptance import ModelMatrixRequest, run_model_matrix
from agentcad.models import ProviderConfig
from agentcad.store import SQLiteDocumentStore
from agentcad.symbols import SymbolRegistry


@pytest.fixture(autouse=True)
def managed_kimi_executable(monkeypatch):
    monkeypatch.setattr(
        "agentcad.kimi_cli_provider.shutil.which",
        lambda name: "/usr/local/bin/kimi" if name == "kimi" else None,
    )


def provider():
    return ProviderConfig(
        base_url="https://api.kimi.com/coding/v1",
        model="kimi-for-coding",
        thinking_level="max",
        timeout_seconds=30,
    )


def service(tmp_path):
    from agentcad.service import DocumentService

    return DocumentService(SQLiteDocumentStore(tmp_path / "kimi-cli.db"), SymbolRegistry())


def test_managed_kimi_completion_uses_k28_and_max(monkeypatch, tmp_path):
    calls = []

    def run(*args, **kwargs):
        calls.append((args, kwargs))
        return subprocess.CompletedProcess(args[0], 0, stdout='{"role":"assistant","content":"OK"}\n')

    monkeypatch.setattr(subprocess, "run", run)
    result = KimiCliPlanner(service(tmp_path), SymbolRegistry()).test_provider(provider())

    assert result["ok"] is True
    assert result["method"] == "chat_completion"
    command, kwargs = calls[0]
    assert command[0][1:5] == ["--model", "kimi-code/kimi-for-coding", "--output-format", "stream-json"]
    assert kwargs["env"]["KIMI_MODEL_THINKING_EFFORT"] == "max"
    assert kwargs["timeout"] == 30


def test_kimi_semantic_planner_returns_the_real_json_content(monkeypatch, tmp_path):
    content = '{"role":"assistant","content":"{\\"explanation\\":\\"ok\\",\\"transaction\\":{\\"operations\\":[]}}"}'

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args[0], 0, stdout=content),
    )
    planner = KimiCliSemanticPlanner(service(tmp_path), SymbolRegistry())

    result = planner._request_model_json(
        provider(), system_prompt="return JSON", user_prompt="draw", temperature=0.1
    )

    assert result["transaction"]["operations"] == []


def test_report_records_kimi_backend_and_max(monkeypatch, tmp_path):
    class Probe:
        def __init__(self, *args, **kwargs):
            pass

        def test_provider(self, provider):
            return {
                "ok": True,
                "method": "chat_completion",
                "model_available": True,
                "latency_ms": 1,
                "message": "verified",
            }

    monkeypatch.setattr(
        "agentcad.model_acceptance.SemanticAgentPlanner",
        lambda service, symbols: type("Planner", (), {"plan": valid_plan})(),
    )
    report = run_model_matrix(
        ModelMatrixRequest(
            provider=provider(),
            provider_backend="kimi_cli",
            repetitions=1,
            max_replans=0,
        ),
        SymbolRegistry(),
        probe_factory=Probe,
    )

    assert report.provider_backend == "kimi_cli"
    assert report.thinking_level == "max"


def test_model_matrix_cli_wires_backend_and_effort(monkeypatch):
    captured = {}

    class Report:
        accepted = True

        def model_dump(self, **kwargs):
            return {}

    def run(request, symbols, **kwargs):
        captured["request"] = request
        captured.update(kwargs)
        return Report()

    monkeypatch.setattr("agentcad.model_acceptance.run_model_matrix", run)
    with pytest.raises(SystemExit) as raised:
        main([
            "model-matrix",
            "--base-url", "https://api.kimi.com/coding/v1",
            "--model", "kimi-for-coding",
            "--backend", "kimi-cli",
            "--thinking-level", "max",
            "--repetitions", "1",
        ])

    assert raised.value.code == 0
    assert captured["request"].provider_backend == "kimi_cli"
    assert captured["request"].provider.thinking_level == "max"
    assert captured["planner_factory"] is KimiCliSemanticPlanner
    assert captured["probe_factory"] is KimiCliPlanner


def test_kimi_cli_failure_does_not_fabricate_completion(monkeypatch, tmp_path):
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args[0], 1, stderr="unauthorized"),
    )
    from agentcad.llm import ProviderAuthenticationError

    with pytest.raises(ProviderAuthenticationError):
        KimiCliPlanner(service(tmp_path), SymbolRegistry()).test_provider(provider())
