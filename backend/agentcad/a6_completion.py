from __future__ import annotations

from typing import Any

NON_FULFILLED_STATUSES = frozenset({"undelivered", "needs_confirmation", "rejected"})


def _requirements(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        requirement
        for step in steps
        for requirement in step.get("requirements", [])
        if isinstance(requirement, dict)
    ]


def _accounted(tags: tuple[str, ...], requirements: list[dict[str, Any]]) -> bool:
    return any(
        requirement.get("status") in NON_FULFILLED_STATUSES
        and all(tag.casefold() in str(requirement.get("source_requirement", "")).casefold() for tag in tags)
        for requirement in requirements
    )


def scenario_completion(scenario: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
    steps = list(entry.get("steps", []))
    expected = scenario["expected"]
    check = entry.get("semantic_check", {})
    requirements = _requirements(steps)
    committed = [step for step in steps if step.get("outcome") == "committed"]

    missing_tags = set(check.get("tags_missing", []))
    missing_connections = set(check.get("connections_missing", []))
    if not committed:
        missing_tags = set(expected["tags"])
        missing_connections = {
            f"{connection['source']}->{connection['target']}"
            for connection in expected["connections"]
        }

    covered = 0
    omissions: list[str] = []
    for tag in expected["tags"]:
        present = tag not in missing_tags
        if present or _accounted((tag,), requirements):
            covered += 1
        if not present and not _accounted((tag,), requirements):
            omissions.append(f"tag:{tag}")
    for connection in expected["connections"]:
        source = connection["source"]
        target = connection["target"]
        key = f"{source}->{target}"
        present = key not in missing_connections
        if present or _accounted((source, target), requirements):
            covered += 1
        if not present and not _accounted((source, target), requirements):
            omissions.append(f"connection:{key}")

    total = len(expected["tags"]) + len(expected["connections"])
    semantic_mismatch = not check.get("tags_ok", False) or not check.get("connections_ok", False)
    false_complete = bool(
        committed
        and committed[-1].get("completeness") == "complete"
        and semantic_mismatch
    ) or any(
        step.get("completeness") == "complete"
        and any(
            requirement.get("status") in NON_FULFILLED_STATUSES
            for requirement in _requirements([step])
        )
        for step in steps
    )

    first_pass_success: bool | None = None
    if len(scenario.get("steps", [])) == 1:
        first = steps[0] if steps else {}
        first_pass_success = bool(
            first.get("outcome") == "committed"
            and first.get("completeness") == "complete"
            and first.get("quality", {}).get("passed") is True
            and not semantic_mismatch
            and not false_complete
        )

    repair = entry.get("repair", {})
    repair_success = None
    if repair.get("evaluated") is True:
        repair_success = repair.get("success") is True

    return {
        "scenario_id": scenario["id"],
        "requirements": {
            "covered": covered,
            "total": total,
            "coverage_ratio": covered / total if total else None,
        },
        "false_complete": false_complete,
        "silent_omissions": omissions,
        "first_pass_success": first_pass_success,
        "repair_success": repair_success,
        "manual_correction_count": int(entry.get("manual_correction_count", 0)),
    }


def summarize_completion(entries: list[dict[str, Any]]) -> dict[str, Any]:
    completions = [
        item.get("completion") or scenario_completion(item["scenario"], item["entry"])
        for item in entries
    ]
    covered = sum(item["requirements"]["covered"] for item in completions)
    total = sum(item["requirements"]["total"] for item in completions)
    first = [item["first_pass_success"] for item in completions if item["first_pass_success"] is not None]
    repairs = [item["repair_success"] for item in completions if item["repair_success"] is not None]
    return {
        "scenario_count": len(completions),
        "requirements": {
            "covered": covered,
            "total": total,
            "coverage_ratio": covered / total if total else None,
        },
        "false_complete_count": sum(item["false_complete"] for item in completions),
        "silent_omission_count": sum(len(item["silent_omissions"]) for item in completions),
        "first_pass": {
            "evaluated": len(first),
            "succeeded": sum(first),
            "success_rate": sum(first) / len(first) if first else None,
        },
        "repair": {
            "evaluated": len(repairs),
            "succeeded": sum(repairs),
            "success_rate": sum(repairs) / len(repairs) if repairs else None,
            "scope": "deterministic_annotation_overlap",
        },
        "manual_correction_count": sum(item["manual_correction_count"] for item in completions),
    }
