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

CORPUS_PATH = REPO_ROOT / "backend" / "tests" / "di1_corpus" / "corpus.json"
OUT_PATH = REPO_ROOT / "reports" / "a6-completion-baseline.json"
FROZEN_CORPUS_SHA256 = "5a2450d9946acf765bf9ed70acefb381c68f5495aba5d70b9742124351893742"
FROZEN_SCENARIO_IDS = ["S1", "S2", "S3", "S4", "S5", "S6"]


def _require(status: int, body: Any, _wall_ms: float | None = None) -> Any:
    if status != 200:
        raise RuntimeError(f"A6 benchmark HTTP {status}: {json.dumps(body, ensure_ascii=False)[:500]}")
    return body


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
    print(json.dumps(metrics, ensure_ascii=False, indent=2))
    print(f"saved {OUT_PATH}")


if __name__ == "__main__":
    main()
