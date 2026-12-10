"""Evaluate governed SVG ingestion without mutating the research corpus or a live library."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from agentcad.m6_svg_adapter import SvgImportError, import_svg_source, ingest_svg
from agentcad.models import CreateDocumentRequest
from agentcad.service import DocumentService
from agentcad.store import SQLiteDocumentStore
from agentcad.symbols import SymbolRegistry

SCHEMA = "pid-agent.m6-svg-ingestion-eval"
LABEL_SCHEMA = "pid-agent.m6-svg-ingestion-labels"
EMPTY_COUNTS = {
    "candidates": 0,
    "symbol_class": 0,
    "equipment_tag": 0,
    "annotation_role": 0,
    "connection_relationship": 0,
    "unresolved": 0,
}


def _digest(payload: Any) -> str:
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _metric(*, correct: int, predicted: int, expected: int) -> dict[str, Any]:
    if not expected:
        return {
            "value": None,
            "coverage": None,
            "correct": 0,
            "predicted": 0,
            "expected": 0,
            "status": "not_measured",
        }
    return {
        "value": correct / predicted if predicted else None,
        "coverage": correct / expected,
        "correct": correct,
        "predicted": predicted,
        "expected": expected,
        "status": "reviewed_micro_labels",
    }


def _cluster_candidate(candidate) -> bool:
    return any(
        evidence.kind == "geometry" and evidence.detail.startswith("SVG cluster ")
        for evidence in candidate.evidence
    )


def _matches_cluster_label(candidate, label: dict[str, Any]) -> bool:
    refs = set(candidate.region.element_refs)
    return set(label["required_element_refs"]).issubset(refs) and not set(
        label.get("forbidden_element_refs", [])
    ).intersection(refs)


def _review(candidates, label_sample: dict[str, Any], totals: Counter) -> None:
    cluster_labels = {item["cluster_id"]: item for item in label_sample["clusters"]}
    for label in label_sample["clusters"]:
        required = set(label["required_element_refs"])
        predictions = [
            candidate
            for candidate in candidates
            if _cluster_candidate(candidate) and required.intersection(candidate.region.element_refs)
        ]
        totals["cluster_predicted"] += bool(predictions)
        totals["cluster_expected"] += 1
        if len(predictions) == 1 and _matches_cluster_label(predictions[0], label):
            totals["cluster_correct"] += 1
    for binding in label_sample["text_bindings"]:
        predictions = [
            candidate
            for candidate in candidates
            if _cluster_candidate(candidate)
            and binding["text_ref"] in candidate.region.element_refs
            and any(span.text == binding["text"] for span in candidate.region.text_spans)
        ]
        totals["text_predicted"] += bool(predictions)
        totals["text_expected"] += 1
        if len(predictions) != 1:
            continue
        expected_cluster = cluster_labels[binding["cluster_id"]]
        if _matches_cluster_label(predictions[0], expected_cluster):
            totals["text_correct"] += 1


def _load_labels(path: Path | None) -> list[dict[str, Any]]:
    if path is None or not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema") != LABEL_SCHEMA or payload.get("version") != 1:
        raise ValueError("unsupported reviewed-label schema")
    samples = payload.get("samples")
    if not isinstance(samples, list):
        raise ValueError("reviewed labels must contain a samples list")
    return samples


def _evaluate_file(path: Path) -> tuple[dict[str, Any], list, Counter]:
    base = {
        "file": path.name,
        "sha256": None,
        "status": "invalid_source",
        "error_code": "",
        "counts": dict(EMPTY_COUNTS),
        "cluster_count": 0,
        "tag_text_count": 0,
        "bound_text_count": 0,
        "unresolved_reasons": {},
        "unresolved_ids": [],
        "parser_issues": [],
        "target_revision": 0,
        "engineering_write_performed": False,
    }
    reasons: Counter = Counter()
    try:
        payload = path.read_bytes()
    except OSError:
        base.update(
            status="read_error",
            error_code="read_error",
            target_revision=None,
            engineering_write_performed=None,
        )
        base["extraction_digest"] = _digest(
            {"sha256": None, "status": "read_error", "error_code": "read_error"}
        )
        return base, [], reasons
    sha256 = hashlib.sha256(payload).hexdigest()
    base["sha256"] = sha256
    with tempfile.TemporaryDirectory(prefix="m6-svg-eval-") as directory:
        service = DocumentService(SQLiteDocumentStore(Path(directory) / "eval.db"), SymbolRegistry())
        try:
            source = import_svg_source(service, payload, name=f"SVG eval {path.name}")
            target = service.create_document(CreateDocumentRequest(name="SVG eval target"))
            summary = ingest_svg(service, source, payload, target_document_id=target.id)
            assert service.get_document(target.id).revision == 0
            assert service.get_document(target.id).elements == []
            candidates = [service.store.get_semantic_candidate(item) for item in summary["candidate_ids"]]
            reasons.update(
                candidate.proposed_semantics.unresolved_reason
                for candidate in candidates
                if candidate.candidate_type == "unresolved"
            )
            base.update(
                status="ingested",
                counts=summary["counts"],
                cluster_count=summary["cluster_count"],
                tag_text_count=summary["tag_text_count"],
                bound_text_count=summary["bound_text_count"],
                unresolved_reasons=dict(sorted(reasons.items())),
                unresolved_ids=summary["unresolved_ids"],
                parser_issues=summary["parser_issues"],
            )
        except SvgImportError as exc:
            base.update(status="invalid_source", error_code=exc.code)
            candidates = []
        except Exception as exc:
            base.update(status="ingestion_error", error_code=type(exc).__name__)
            candidates = []
    base["extraction_digest"] = _digest(
        {
            "sha256": sha256,
            "status": base["status"],
            "error_code": base["error_code"],
            "counts": base["counts"],
            "unresolved_reasons": base["unresolved_reasons"],
            "unresolved_ids": base["unresolved_ids"],
            "cluster_count": base["cluster_count"],
            "tag_text_count": base["tag_text_count"],
            "bound_text_count": base["bound_text_count"],
        }
    )
    return base, candidates, reasons


def evaluate(corpus: Path, labels_path: Path | None = None) -> dict[str, Any]:
    root = Path(__file__).resolve().parents[1]
    samples = sorted(corpus.glob("*.svg")) if corpus.exists() else []
    labels = _load_labels(labels_path)
    labels_by_file = {item["file"]: item for item in labels}
    results = []
    unresolved: Counter = Counter()
    review_totals: Counter = Counter()
    label_errors: list[str] = []
    label_file_count = 0
    for path in samples:
        result, candidates, reasons = _evaluate_file(path)
        unresolved.update(reasons)
        results.append(result)
        label = labels_by_file.get(path.name)
        if label is None:
            continue
        if label.get("sha256") != result["sha256"]:
            label_errors.append(f"{path.name}: reviewed label SHA-256 does not match the source")
            continue
        label_file_count += 1
        if result["status"] == "ingested":
            _review(candidates, label, review_totals)
    valid = sum(row["status"] == "ingested" for row in results)
    invalid = sum(row["status"] == "invalid_source" for row in results)
    tag_texts = sum(row["tag_text_count"] for row in results)
    bound_texts = sum(row["bound_text_count"] for row in results)
    try:
        sample_directory = str(corpus.relative_to(root))
    except ValueError:
        sample_directory = str(corpus)
    return {
        "schema": SCHEMA,
        "version": 1,
        "status": "completed" if samples else "skipped_missing_local_corpus",
        "sample_directory": sample_directory,
        "sample_count": len(results),
        "valid_svg_count": valid,
        "invalid_source_count": invalid,
        "ingestion_error_count": sum(row["status"] == "ingestion_error" for row in results),
        "parse_success_rate": valid / len(results) if results else None,
        "cluster_count": sum(row["cluster_count"] for row in results),
        "tag_text_count": tag_texts,
        "bound_text_count": bound_texts,
        "text_binding_coverage": bound_texts / tag_texts if tag_texts else None,
        "unresolved_distribution": dict(sorted(unresolved.items())),
        "reviewed": {
            "label_file_count": label_file_count,
            "label_errors": label_errors,
            "cluster_precision": _metric(
                correct=review_totals["cluster_correct"],
                predicted=review_totals["cluster_predicted"],
                expected=review_totals["cluster_expected"],
            ),
            "text_binding_precision": _metric(
                correct=review_totals["text_correct"],
                predicted=review_totals["text_predicted"],
                expected=review_totals["text_expected"],
            ),
        },
        "results": results,
        "notes": [
            "All candidates remain proposed until human confirmation; every evaluation target stays at revision 0.",
            "Invalid downloads and non-P&ID SVGs remain explicit per-file inputs, never silent exclusions.",
            "Reviewed precision is limited to the named micro-label denominators and is not corpus-wide calibrated accuracy.",
            "Research inputs are never promoted to golden corpus material.",
        ],
    }


def main(argv: list[str] | None = None) -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=root / "research_examples" / "external-pid-corpus" / "wikimedia-commons")
    parser.add_argument("--labels", type=Path, default=root / "reports" / "m6-svg-ingestion-labels.json")
    parser.add_argument("--output", type=Path, default=root / "reports" / "m6-svg-ingestion-eval.json")
    arguments = parser.parse_args(argv)
    report = evaluate(arguments.corpus, arguments.labels)
    arguments.output.parent.mkdir(parents=True, exist_ok=True)
    arguments.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({"status": report["status"], "samples": report["sample_count"], "valid": report["valid_svg_count"], "output": str(arguments.output)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
