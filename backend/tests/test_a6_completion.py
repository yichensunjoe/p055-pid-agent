from __future__ import annotations

from agentcad.a6_completion import scenario_completion, summarize_completion


def scenario(step_count: int = 1) -> dict:
    return {
        "id": "S-test",
        "steps": [{"kind": "plan" if index == 0 else "edit"} for index in range(step_count)],
        "expected": {
            "tags": ["V-101", "P-101"],
            "connections": [{"source": "V-101", "target": "P-101"}],
        },
    }


def requirement(text: str, status: str = "fulfilled") -> dict:
    return {"source_requirement": text, "status": status}


def step(
    *,
    outcome: str = "committed",
    completeness: str = "complete",
    requirements: list[dict] | None = None,
    quality_passed: bool = True,
    quality_score: float = 99.0,
) -> dict:
    return {
        "outcome": outcome,
        "completeness": completeness,
        "requirements": requirements if requirements is not None else [
            requirement("添加 V-101"),
            requirement("添加 P-101"),
            requirement("把 V-101 接到 P-101"),
        ],
        "quality": {"passed": quality_passed, "score": quality_score},
    }


def semantic(*, tags_ok: bool = True, connections_ok: bool = True) -> dict:
    return {
        "tags_ok": tags_ok,
        "connections_ok": connections_ok,
        "tags_missing": [] if tags_ok else ["P-101"],
        "connections_missing": [] if connections_ok else ["V-101->P-101"],
    }


def test_full_coverage_and_success_are_based_on_semantics_and_quality() -> None:
    result = scenario_completion(
        scenario(),
        {
            "steps": [step()],
            "semantic_check": semantic(),
            "repair": {"evaluated": True, "success": True},
            "manual_correction_count": 0,
        },
    )
    assert result["requirements"] == {"covered": 3, "total": 3, "coverage_ratio": 1.0}
    assert result["false_complete"] is False
    assert result["silent_omissions"] == []
    assert result["first_pass_success"] is True
    assert result["repair_success"] is True


def test_missing_expected_units_may_be_covered_by_an_explicit_receipt() -> None:
    result = scenario_completion(
        scenario(),
        {
            "steps": [step(
                outcome="422:port_ambiguity",
                completeness=None,
                requirements=[
                    requirement("添加 V-101", "undelivered"),
                    requirement("添加 P-101", "needs_confirmation"),
                    requirement("把 V-101 接到 P-101", "rejected"),
                ],
            )],
            "semantic_check": {
                "reason": "no committed step",
                "tags_ok": False,
                "connections_ok": False,
            },
        },
    )
    assert result["requirements"]["coverage_ratio"] == 1.0
    assert result["silent_omissions"] == []
    assert result["false_complete"] is False
    assert result["first_pass_success"] is False


def test_unaccounted_missing_units_are_silent_omissions() -> None:
    result = scenario_completion(
        scenario(),
        {
            "steps": [step(completeness="partial", requirements=[requirement("添加 V-101")])],
            "semantic_check": semantic(tags_ok=False, connections_ok=False),
        },
    )
    assert result["requirements"] == {"covered": 1, "total": 3, "coverage_ratio": 1 / 3}
    assert result["silent_omissions"] == ["tag:P-101", "connection:V-101->P-101"]


def test_complete_with_an_unfulfilled_requirement_is_false_complete() -> None:
    result = scenario_completion(
        scenario(),
        {
            "steps": [step(requirements=[requirement("添加 V-101", "undelivered")])],
            "semantic_check": semantic(),
        },
    )
    assert result["false_complete"] is True
    assert result["first_pass_success"] is False


def test_committed_complete_contradicting_semantics_is_false_complete() -> None:
    result = scenario_completion(
        scenario(),
        {"steps": [step()], "semantic_check": semantic(connections_ok=False)},
    )
    assert result["false_complete"] is True
    assert result["first_pass_success"] is False


def test_summary_excludes_multi_step_and_absent_repair_evidence() -> None:
    entries = [
        {
            "scenario": scenario(2),
            "entry": {"steps": [step(), step()], "semantic_check": semantic()},
        }
    ]
    result = summarize_completion(entries)
    assert result["first_pass"] == {
        "evaluated": 0,
        "succeeded": 0,
        "success_rate": None,
    }
    assert result["repair"] == {
        "evaluated": 0,
        "succeeded": 0,
        "success_rate": None,
        "scope": "deterministic_annotation_overlap",
    }
    assert result["manual_correction_count"] == 0


def test_summary_reports_literal_rates_and_failure_counts() -> None:
    successful = scenario_completion(
        scenario(),
        {
            "steps": [step()],
            "semantic_check": semantic(),
            "repair": {"evaluated": True, "success": True},
        },
    )
    failed = scenario_completion(
        scenario(),
        {
            "steps": [step(
                quality_passed=False,
                requirements=[requirement("把 V-101 接到 P-101", "undelivered")],
            )],
            "semantic_check": semantic(connections_ok=False),
            "repair": {"evaluated": True, "success": False},
            "manual_correction_count": 1,
        },
    )
    result = summarize_completion([
        {"scenario": scenario(), "completion": successful},
        {"scenario": scenario(), "completion": failed},
    ])
    assert result["requirements"] == {"covered": 6, "total": 6, "coverage_ratio": 1.0}
    assert result["false_complete_count"] == 1
    assert result["silent_omission_count"] == 0
    assert result["first_pass"] == {"evaluated": 2, "succeeded": 1, "success_rate": 0.5}
    assert result["repair"]["success_rate"] == 0.5
    assert result["manual_correction_count"] == 1


def test_zero_touch_requires_real_readback_quality_and_no_manual_ops() -> None:
    entry = {
        "steps": [step(quality_score=98)],
        "semantic_check": semantic(),
        "readback": {
            "passed": True,
            "engineering_error_count": 0,
            "total_questions": 10,
            "correct_questions": 10,
            "qa_accuracy": 1.0,
            "manual_adjustment_ops": 0,
        },
    }

    result = scenario_completion(scenario(), entry)

    assert result["zero_touch_passed"] is True
    assert result["readback_qa_accuracy"] == 1.0
    assert result["manual_adjustment_ops"] == 0
    entry["steps"] = [step(quality_score=96)]
    assert scenario_completion(scenario(), entry)["zero_touch_passed"] is False
    entry["steps"] = [step(quality_score=98)]
    entry["readback"]["engineering_error_count"] = 1
    assert scenario_completion(scenario(), entry)["zero_touch_passed"] is False
    entry["readback"]["engineering_error_count"] = 0
    entry["manual_correction_count"] = 2
    corrected = scenario_completion(scenario(), entry)
    assert corrected["zero_touch_passed"] is False
    assert corrected["manual_adjustment_ops"] == 2


def test_zero_touch_rejects_explicitly_rejected_required_semantics() -> None:
    sc = scenario()
    sc["expected"] = {"tags": ["P-101"], "connections": []}
    entry = {
        "steps": [step(
            completeness="partial",
            requirements=[requirement("添加 P-101", "rejected")],
        )],
        "semantic_check": {
            "tags_ok": False,
            "connections_ok": True,
            "tags_missing": ["P-101"],
            "connections_missing": [],
        },
        "readback": {
            "passed": True,
            "engineering_error_count": 0,
            "total_questions": 1,
            "correct_questions": 1,
            "qa_accuracy": 1.0,
            "manual_adjustment_ops": 0,
        },
    }

    result = scenario_completion(sc, entry)

    assert result["requirements"]["coverage_ratio"] == 1.0
    assert result["zero_touch_passed"] is False


def test_summary_weights_readback_by_question_count_and_reports_new_metrics() -> None:
    good = scenario_completion(
        scenario(),
        {
            "steps": [step()],
            "semantic_check": semantic(),
            "readback": {
                "passed": True,
                "engineering_error_count": 0,
                "total_questions": 10,
                "correct_questions": 10,
                "qa_accuracy": 1.0,
                "manual_adjustment_ops": 0,
            },
        },
    )
    poor = scenario_completion(
        scenario(),
        {
            "steps": [step()],
            "semantic_check": semantic(),
            "manual_correction_count": 1,
            "readback": {
                "passed": False,
                "engineering_error_count": 0,
                "total_questions": 10,
                "correct_questions": 4,
                "qa_accuracy": 0.4,
                "manual_adjustment_ops": 1,
            },
        },
    )

    result = summarize_completion([
        {"scenario": scenario(), "completion": good},
        {"scenario": scenario(), "completion": poor},
    ])

    assert result["zero_touch_pass_rate"] == 0.5
    assert result["readback_qa_accuracy"] == 0.7
    assert result["readback_question_count"] == 20
    assert result["manual_adjustment_ops"] == 1
    assert result["manual_correction_count"] == 1


def test_readback_negative_benchmark_proves_detection_and_local_repair() -> None:
    import sys
    from pathlib import Path

    reports = Path(__file__).resolve().parents[2] / "reports"
    sys.path.insert(0, str(reports))
    from a6_completion_benchmark import _negative_readback_cases

    cases = _negative_readback_cases()

    assert {case["case"] for case in cases} == {"text_clipping", "text_overlap", "crossing"}
    for case in cases:
        assert case["before_finding_count"] > 0
        assert case["after_finding_count"] == 0
        assert case["semantic_digest_equal"] is True
        assert case["repaired"] is True
        assert case["manual_adjustment_ops"] == 0


def baseline_helpers():
    import sys
    from pathlib import Path

    reports = Path(__file__).resolve().parents[2] / "reports"
    sys.path.insert(0, str(reports))
    from di1_baseline_runner import _start_server, _summarize

    return _start_server, _summarize


def test_requirement_receipts_survive_success_and_structured_errors() -> None:
    _start, summarize = baseline_helpers()
    entries = [requirement("把 V-101 接到 P-101", "needs_confirmation")]
    success = summarize(200, {"committed": True, "spec": {}, "requirements": entries}, 1.0)
    failure = summarize(
        422,
        {"detail": {"code": "port_ambiguity", "requirements": entries}},
        1.0,
    )
    assert success["requirements"] == entries
    assert failure["requirements"] == entries


def test_server_environment_explicitly_binds_the_local_provider(monkeypatch, tmp_path) -> None:
    start, _summarize = baseline_helpers()
    captured = {}

    class Process:
        pass

    def fake_popen(_command, *, cwd, env, stdout, stderr):
        captured.update(env=env, cwd=cwd)
        return Process()

    class Health:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    import di1_baseline_runner

    monkeypatch.setattr(di1_baseline_runner.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(di1_baseline_runner.urllib.request, "urlopen", lambda *_args, **_kwargs: Health())
    start(
        8123,
        tmp_path,
        environment={
            "TYPESAFE_BASE_URL": "http://127.0.0.1:8999",
            "TYPESAFE_API_KEY": "e2e-local-dummy",
        },
    )
    assert captured["env"]["TYPESAFE_BASE_URL"] == "http://127.0.0.1:8999"
    assert captured["env"]["TYPESAFE_API_KEY"] == "e2e-local-dummy"
    assert captured["env"]["PYTHONPATH"].endswith("/backend")


def test_annotation_repair_probe_uses_real_drafting_and_reports_not_evaluated(tmp_path) -> None:
    start, _summarize = baseline_helpers()
    import di1_baseline_runner as baseline
    from a6_completion_benchmark import _repair_annotation_overlap

    port = baseline._free_port()
    process = start(port, tmp_path, environment={"TYPESAFE_API_KEY": ""})
    base = f"http://127.0.0.1:{port}/api/v2"
    try:
        status, document, _ = baseline._call(base, "POST", "/documents", {"name": "A6 repair"})
        assert status in (200, 201)
        operations = [
            {
                "op": "add_element",
                "element": {
                    "id": element_id,
                    "type": "text",
                    "position": {"x": x, "y": 100},
                    "text": text,
                    "font_size": 12,
                    "anchor": "start",
                },
            }
            for element_id, x, text in (
                ("label-v", 100, "V-101"),
                ("label-p", 300, "P-101"),
            )
        ]
        status, applied, _ = baseline._call(
            base,
            "POST",
            f"/documents/{document['id']}/transactions",
            {"expected_revision": document["revision"], "operations": operations},
        )
        assert status == 200, applied

        result = _repair_annotation_overlap(base, document["id"])
        assert result["evaluated"] is True
        assert result["success"] is True
        assert result["injected"] is True

        status, empty, _ = baseline._call(base, "POST", "/documents", {"name": "A6 no text"})
        assert status in (200, 201)
        missing = _repair_annotation_overlap(base, empty["id"])
        assert missing["evaluated"] is False
        assert missing["success"] is None
        assert missing["reason"] == "insufficient_annotations"
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_governed_corpus_runner_resolves_and_resends_the_exact_intent(monkeypatch) -> None:
    _start, _summarize = baseline_helpers()
    import di1_baseline_runner as baseline

    calls = []
    intent = {"schema": "m7-nl-write-intent/1", "intent_hash": "intent-1"}
    responses = [
        (200, {"id": "doc-a6", "revision": 0}, 1.0),
        (202, {
            "committed": False,
            "approval_required": True,
            "approval_id": "approval-1",
            "approval_intent": intent,
            "requirements": [],
            "spec": {},
            "spec_digest": "digest-1",
        }, 1.0),
        (200, {"status": "approved"}, 1.0),
        (200, {
            "committed": True,
            "approval_required": False,
            "revision": 1,
            "spec": {},
            "spec_digest": "digest-1",
            "requirements": [],
        }, 1.0),
    ]

    def fake_call(base, method, path, payload=None):
        calls.append({"method": method, "path": path, "payload": payload})
        return responses.pop(0)

    monkeypatch.setattr(baseline, "_call", fake_call)
    corpus = {
        "scenarios": [{
            "id": "S1",
            "steps": [{"kind": "plan", "sentence": "添加 V-101"}],
            "expected": {"tags": ["V-101"], "connections": [], "completeness": "complete"},
        }],
    }
    result = baseline._run_corpus_once(
        "http://127.0.0.1:8012/api/v2",
        corpus,
        approval_actor="A6 local test approver",
    )
    assert result["S1"]["steps"][0]["outcome"] == "committed"
    assert calls[2]["path"] == "/agent/approvals/approval-1/resolve"
    assert calls[2]["payload"]["actor"] == "A6 local test approver"
    assert calls[3]["payload"]["approval_id"] == "approval-1"
    assert calls[3]["payload"]["approval_intent"] == intent
