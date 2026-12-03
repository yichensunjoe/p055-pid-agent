"""Run the A6 completion baseline against the frozen DI-1 corpus using only a local mock."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "reports"))
sys.path.insert(0, str(REPO_ROOT / "backend"))

from di1_baseline_runner import (  # noqa: E402
    _call,
    _free_port,
    _run_corpus_once,
    _sh,
    _start_server,
)

from agentcad.a6_completion import (  # noqa: E402
    scenario_completion,
    summarize_completion,
)
from agentcad.dxf_export import render_dxf  # noqa: E402
from agentcad.engineering_ir import build_engineering_graph  # noqa: E402
from agentcad.exporting import ExportBounds  # noqa: E402
from agentcad.models import (  # noqa: E402
    AddElementOperation,
    ConnectorElement,
    ConnectorEndpoint,
    CreateDocumentRequest,
    Document,
    JunctionElement,
    Point,
    TextElement,
    TransactionRequest,
)
from agentcad.pdf_export import (  # noqa: E402
    PdfExportOptions,
    ProjectSettings,
    build_pdf_export_plan,
    render_pdf_bytes,
)
from agentcad.pidqa_verifier import engineering_semantic_digest, generate_pidqa_quiz  # noqa: E402
from agentcad.readback_verifier import verify_rendered_readback  # noqa: E402
from agentcad.repair_orchestrator import RepairOrchestrator  # noqa: E402
from agentcad.service import DocumentService  # noqa: E402
from agentcad.store import SQLiteDocumentStore  # noqa: E402
from agentcad.svg import render_svg  # noqa: E402
from agentcad.symbols import SymbolRegistry  # noqa: E402
from agentcad.validation_profile import built_in_profile, resolve_profile  # noqa: E402

CORPUS_PATH = REPO_ROOT / "backend" / "tests" / "di1_corpus" / "corpus.json"
OUT_PATH = REPO_ROOT / "reports" / "a6-completion-baseline.json"
READBACK_OUT_PATH = REPO_ROOT / "reports" / "readback-qa-baseline.json"
FROZEN_CORPUS_SHA256 = "5a2450d9946acf765bf9ed70acefb381c68f5495aba5d70b9742124351893742"
FROZEN_SCENARIO_IDS = ["S1", "S2", "S3", "S4", "S5", "S6"]


def _require(status: int, body: Any, _wall_ms: float | None = None) -> Any:
    if status != 200:
        raise RuntimeError(f"A6 benchmark HTTP {status}: {json.dumps(body, ensure_ascii=False)[:500]}")
    return body


def _rendered_report(document: Document, symbols: SymbolRegistry):
    graph = build_engineering_graph(document, symbols)
    quiz = generate_pidqa_quiz(document, graph)
    bounds = ExportBounds(0, 0, document.canvas.width, document.canvas.height)
    plan = build_pdf_export_plan(
        document, bounds, ProjectSettings(name="Readback baseline"), PdfExportOptions()
    )
    report = verify_rendered_readback(
        quiz=quiz,
        svg_bytes=render_svg(document, symbols).encode("utf-8"),
        pdf_bytes=render_pdf_bytes(document, symbols, plan),
        dxf_bytes=render_dxf(document, symbols, bounds).payload.encode("utf-8"),
        raster_check=False,
    )
    return graph, report


def _readback_receipt(document: dict[str, Any]) -> dict[str, Any]:
    parsed = Document.model_validate(document)
    graph, report = _rendered_report(parsed, SymbolRegistry())
    passed = report.readback_qa_accuracy == 1.0 and not report.issues and not report.findings
    quiz = generate_pidqa_quiz(parsed, graph)
    questions = {question.question_id: question for question in quiz.questions}
    incorrect = [
        {
            "question_id": result.question_id,
            "query": questions[result.question_id].query,
            "ground_truth_json": questions[result.question_id].ground_truth_json,
            "answers": {
                format: answer.actual_answer_json
                for format, answer in result.answers.items()
            },
        }
        for result in report.question_results
        if not result.correct
    ]
    manual_ops = len(report.issues) + len(report.findings)
    if report.readback_qa_accuracy < 1.0 and not manual_ops:
        manual_ops = 1
    return {
        "passed": passed,
        "engineering_error_count": sum(
            finding.severity == "error" for finding in graph.findings
        ),
        "total_questions": report.total_questions,
        "correct_questions": report.correct_questions,
        "qa_accuracy": report.readback_qa_accuracy,
        "manual_adjustment_ops": 0 if passed else manual_ops,
        "issue_codes": [issue.code for issue in report.issues],
        "finding_reasons": [str(finding.details.get("reason", finding.code)) for finding in report.findings],
        "incorrect_questions": incorrect,
    }


def _negative_readback_cases() -> list[dict[str, Any]]:
    with tempfile.TemporaryDirectory(prefix="readback-negative-baseline-") as directory:
        service = DocumentService(
            SQLiteDocumentStore(Path(directory) / "negative.db"), SymbolRegistry()
        )
        profile = resolve_profile(built_in_profile())

        def run_case(name: str, elements: list, width: float, height: float) -> dict[str, Any]:
            created = service.create_document(
                CreateDocumentRequest(name=name, width=width, height=height)
            )
            document = service.apply_transaction(
                created.id,
                TransactionRequest(
                    expected_revision=created.revision,
                    operations=[AddElementOperation(element=element) for element in elements],
                ),
            ).document

            def evaluate(candidate: Document):
                _graph, report = _rendered_report(candidate, service.symbols)
                return report.findings

            initial = evaluate(document)
            before = engineering_semantic_digest(document, service.symbols)
            result = RepairOrchestrator(service, profile).run_visual_repairs(
                document.id, initial, evaluate=evaluate
            )
            after = service.get_document(document.id)
            return {
                "case": name,
                "detected_reasons": sorted(
                    {str(finding.details.get("reason", finding.code)) for finding in initial}
                ),
                "before_finding_count": len(initial),
                "after_finding_count": len(result.final_findings),
                "repair_rounds": result.rounds,
                "repaired": result.repaired,
                "semantic_digest_equal": before
                == engineering_semantic_digest(after, service.symbols),
                "quality_before": result.quality_before,
                "quality_after": result.quality_after,
                "revision_before": document.revision,
                "revision_after": after.revision,
                "manual_adjustment_ops": result.manual_adjustment_ops,
            }

        clipping = run_case(
            "text_clipping",
            [
                TextElement(id="outside", position=Point(x=290, y=150), text="越界文字", font_size=12),
                TextElement(id="inside", position=Point(x=40, y=40), text="保留", font_size=12),
            ],
            300,
            160,
        )
        overlap = run_case(
            "text_overlap",
            [
                TextElement(id="text_a", position=Point(x=60, y=60), text="P-101", font_size=12),
                TextElement(id="text_b", position=Point(x=60, y=60), text="P-102", font_size=12),
            ],
            300,
            160,
        )
        junctions = [
            JunctionElement(id="ha", position=Point(x=50, y=150)),
            JunctionElement(id="hb", position=Point(x=250, y=150)),
            JunctionElement(id="va", position=Point(x=150, y=50)),
            JunctionElement(id="vb", position=Point(x=150, y=250)),
        ]
        horizontal = ConnectorElement(
            id="h_pipe",
            points=[junctions[0].position, junctions[1].position],
            source=ConnectorEndpoint(element_id="ha", port_id="node", point=junctions[0].position),
            target=ConnectorEndpoint(element_id="hb", port_id="node", point=junctions[1].position),
            process_tag="PL-1",
            flow_direction="forward",
        )
        vertical = ConnectorElement(
            id="v_pipe",
            points=[junctions[2].position, junctions[3].position],
            source=ConnectorEndpoint(element_id="va", port_id="node", point=junctions[2].position),
            target=ConnectorEndpoint(element_id="vb", port_id="node", point=junctions[3].position),
            process_tag="PL-2",
            flow_direction="forward",
        )
        crossing = run_case("crossing", [*junctions, horizontal, vertical], 300, 300)
        return [clipping, overlap, crossing]


def _drawing_error_codes(report: dict[str, Any]) -> set[str]:
    issues = [
        *report.get("findings", []),
        *report.get("gate", {}).get("drawing_issues", []),
    ]
    return {
        str(issue.get("code"))
        for issue in issues
        if issue.get("severity") == "error"
    }


def _topology(document: dict[str, Any]) -> list[tuple[Any, ...]]:
    return sorted(
        (
            element["id"],
            element.get("source", {}).get("element_id"),
            element.get("source", {}).get("port_id"),
            element.get("target", {}).get("element_id"),
            element.get("target", {}).get("port_id"),
        )
        for element in document.get("elements", [])
        if element.get("type") == "connector"
    )


def _readback_semantics(expected: dict[str, Any], document: dict[str, Any], committed: bool) -> dict[str, Any]:
    if not committed:
        return {"tags_ok": False, "connections_ok": False, "reason": "no committed step"}
    tags = {
        str(element.get("properties", {}).get("tag") or element.get("label") or "")
        for element in document.get("elements", [])
        if element.get("type") == "symbol"
    }
    by_id = {
        element["id"]: str(element.get("properties", {}).get("tag") or element.get("label") or "")
        for element in document.get("elements", [])
        if element.get("type") == "symbol"
    }
    pairs = {
        (by_id.get(element.get("source", {}).get("element_id"), ""),
         by_id.get(element.get("target", {}).get("element_id"), ""))
        for element in document.get("elements", [])
        if element.get("type") == "connector"
    }
    tags_missing = [tag for tag in expected["tags"] if tag not in tags]
    connections_missing = [
        f"{connection['source']}->{connection['target']}"
        for connection in expected["connections"]
        if (connection["source"], connection["target"]) not in pairs
    ]
    return {
        "tags_ok": not tags_missing,
        "connections_ok": not connections_missing,
        "tags_missing": tags_missing,
        "connections_missing": connections_missing,
        "source": "committed_document_readback",
    }


def _repair_annotation_overlap(base: str, document_id: str) -> dict[str, Any]:
    document = _require(*_call(base, "GET", f"/documents/{document_id}")[:2])
    texts = sorted(
        (
            element
            for element in document.get("elements", [])
            if element.get("type") == "text" and str(element.get("text", "")).strip()
        ),
        key=lambda element: element["id"],
    )
    if len(texts) < 2:
        return {
            "evaluated": False,
            "success": None,
            "reason": "insufficient_annotations",
        }
    first, second = texts[:2]
    topology = _topology(document)
    injected = _require(*_call(
        base,
        "POST",
        f"/documents/{document_id}/transactions",
        {
            "expected_revision": document["revision"],
            "label": "A6 controlled annotation-overlap injection",
            "operations": [{
                "op": "update_element",
                "element_id": second["id"],
                "patch": {
                    "position": first["position"],
                    "anchor": first.get("anchor", "start"),
                },
            }],
        },
    ))["document"]
    injected_report = _require(*_call(
        base,
        "POST",
        f"/documents/{document_id}/drafting/report",
        {"expected_revision": injected["revision"]},
    ))
    injected_codes = _drawing_error_codes(injected_report)
    if "ANNOTATION_OVERLAP" not in injected_codes:
        return {
            "evaluated": True,
            "success": False,
            "injected": False,
            "reason": "injection_not_observed",
        }
    preview = _require(*_call(
        base,
        "POST",
        f"/documents/{document_id}/drafting/preview",
        {
            "expected_revision": injected["revision"],
            "relayout": False,
            "reroute_connectors": False,
            "place_annotations": True,
            "bridge_crossings": False,
            "resolve_collisions": False,
        },
    ))
    if not preview.get("transaction"):
        return {
            "evaluated": True,
            "success": False,
            "injected": True,
            "reason": "no_repair_transaction",
        }
    transaction = preview["transaction"]
    repaired = _require(*_call(
        base,
        "POST",
        f"/documents/{document_id}/transactions",
        {
            "expected_revision": injected["revision"],
            "label": transaction.get("label", "A6 annotation repair"),
            "operations": transaction["operations"],
        },
    ))["document"]
    repaired_report = _require(*_call(
        base,
        "POST",
        f"/documents/{document_id}/drafting/report",
        {"expected_revision": repaired["revision"]},
    ))
    repaired_codes = _drawing_error_codes(repaired_report)
    new_errors = sorted(repaired_codes - injected_codes)
    success = "ANNOTATION_OVERLAP" not in repaired_codes and not new_errors and _topology(repaired) == topology
    return {
        "evaluated": True,
        "success": success,
        "injected": True,
        "new_error_codes": new_errors,
        "topology_unchanged": _topology(repaired) == topology,
        "reason": "" if success else "repair_incomplete",
    }


def _wait_for_mock(port: int, process: subprocess.Popen) -> None:
    deadline = time.time() + 20
    while time.time() < deadline:
        if process.poll() is not None:
            raise RuntimeError("local mock provider exited before becoming healthy")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.1)
    process.terminate()
    raise RuntimeError("local mock provider did not become healthy")


def _stop(process: subprocess.Popen) -> None:
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=10)


def main() -> None:
    corpus_bytes = CORPUS_PATH.read_bytes()
    corpus_hash = hashlib.sha256(corpus_bytes).hexdigest()
    if corpus_hash != FROZEN_CORPUS_SHA256:
        raise RuntimeError("A6 refuses to measure a drifted DI-1 corpus")
    corpus = json.loads(corpus_bytes)
    if [scenario["id"] for scenario in corpus["scenarios"]] != FROZEN_SCENARIO_IDS:
        raise RuntimeError("A6 requires the frozen S1-S6 scenario order")

    mock_port = _free_port()
    mock_environment = dict(os.environ)
    mock_environment["PID_AGENT_MOCK_PROVIDER_PORT"] = str(mock_port)
    mock = subprocess.Popen(
        ["node", str(REPO_ROOT / "frontend" / "e2e" / "mock-provider.mjs")],
        cwd=REPO_ROOT,
        env=mock_environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    runs: list[dict[str, Any]] = []
    try:
        _wait_for_mock(mock_port, mock)
        for run_index in (1, 2):
            with tempfile.TemporaryDirectory(prefix=f"a6-completion-{run_index}-") as directory:
                port = _free_port()
                server = _start_server(
                    port,
                    Path(directory),
                    environment={
                        "TYPESAFE_BASE_URL": f"http://127.0.0.1:{mock_port}",
                        "TYPESAFE_API_KEY": "e2e-local-dummy",
                        "TYPESAFE_MODEL": "mock-systemone",
                    },
                )
                base = f"http://127.0.0.1:{port}/api/v2"
                try:
                    scenarios = _run_corpus_once(
                        base, corpus, approval_actor="A6 local test approver"
                    )
                    if run_index == 1:
                        for scenario in corpus["scenarios"]:
                            entry = scenarios[scenario["id"]]
                            committed = any(
                                step.get("outcome") == "committed" for step in entry["steps"]
                            )
                            entry["manual_correction_count"] = 0
                            if committed:
                                entry["repair"] = _repair_annotation_overlap(base, entry["document_id"])
                            document = _require(*_call(base, "GET", f"/documents/{entry['document_id']}")[:2])
                            entry["semantic_check"] = _readback_semantics(
                                scenario["expected"], document, committed
                            )
                            entry["readback"] = _readback_receipt(document)
                    runs.append({"run": run_index, "scenarios": scenarios})
                finally:
                    _stop(server)
    finally:
        _stop(mock)

    records = []
    for scenario in corpus["scenarios"]:
        entry = runs[0]["scenarios"][scenario["id"]]
        replay = [
            [step.get("spec_digest", "") for step in run["scenarios"][scenario["id"]]["steps"]]
            for run in runs
        ]
        outcomes = [
            [step.get("outcome") for step in run["scenarios"][scenario["id"]]["steps"]]
            for run in runs
        ]
        completion = scenario_completion(scenario, entry)
        records.append({
            "scenario": scenario["id"],
            "title": scenario["title"],
            "steps": entry["steps"],
            "semantic_check": entry["semantic_check"],
            "readback": entry.get("readback", {
                "passed": False,
                "engineering_error_count": 0,
                "total_questions": 0,
                "correct_questions": 0,
                "qa_accuracy": 0.0,
                "manual_adjustment_ops": 0,
            }),
            "repair": entry.get("repair", {"evaluated": False, "success": None}),
            "manual_correction_count": entry["manual_correction_count"],
            "completion": completion,
            "replay": {
                "digest_match": replay[0] == replay[1],
                "outcome_match": outcomes[0] == outcomes[1],
            },
            "人工评价": {"status": "PENDING_OWNER"},
        })
    metrics = summarize_completion([
        {"scenario": scenario, "completion": record["completion"]}
        for scenario, record in zip(corpus["scenarios"], records, strict=True)
    ])
    result = {
        "schema": "pid-agent.a6-completion-baseline",
        "version": 1,
        "corpus": {
            "path": "backend/tests/di1_corpus/corpus.json",
            "sha256": corpus_hash,
            "scenarios": FROZEN_SCENARIO_IDS,
        },
        "provider": {
            "kind": "local_mock",
            "base_url": f"http://127.0.0.1:{mock_port}",
            "real_provider_called": False,
        },
        "metrics": metrics,
        "replay_summary": {
            "scenarios": len(records),
            "both_match": sum(
                record["replay"]["digest_match"] and record["replay"]["outcome_match"]
                for record in records
            ),
        },
        "scenarios": records,
        "provenance": {
            "git_rev_parse_HEAD": _sh("git rev-parse HEAD"),
            "git_status_porcelain_before_evidence": _sh("git status --porcelain"),
            "server_code_root": str(REPO_ROOT),
            "python_executable": sys.executable,
        },
    }
    OUT_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    readback_result = {
        "schema": "pid-agent.readback-qa-baseline",
        "version": 1,
        "corpus": {
            "sha256": corpus_hash,
            "scenarios": FROZEN_SCENARIO_IDS,
        },
        "provider": {"kind": "local_mock", "real_provider_called": False},
        "metrics": {
            key: metrics[key]
            for key in (
                "zero_touch_pass_rate",
                "readback_qa_accuracy",
                "readback_question_count",
                "readback_correct_questions",
                "manual_adjustment_ops",
            )
        },
        "scenarios": [
            {
                "scenario": record["scenario"],
                "zero_touch_passed": record["completion"]["zero_touch_passed"],
                "readback": record["readback"],
            }
            for record in records
        ],
        "negative_cases": _negative_readback_cases(),
        "replay_summary": result["replay_summary"],
        "layer2": {
            "status": "not_run_optional_provider",
            "real_provider_called": False,
        },
        "notes": [
            "Readback answers come only from real SVG/PDF/DXF artifacts.",
            "Negative cases require independent detection, local repair and unchanged semantic digest.",
            "No formal engineering approval or release is implied.",
        ],
    }
    READBACK_OUT_PATH.write_text(
        json.dumps(readback_result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(metrics, ensure_ascii=False, indent=2))
    print(f"saved {OUT_PATH}")
    print(f"saved {READBACK_OUT_PATH}")


if __name__ == "__main__":
    main()
