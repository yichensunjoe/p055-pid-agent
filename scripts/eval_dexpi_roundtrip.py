"""Evaluate DEXPI ingestion against public sample XMLs without production writes."""

from __future__ import annotations

import hashlib
import json
import tempfile
from collections import Counter
from pathlib import Path

from agentcad.m6_dexpi_adapter import (
    import_dexpi_source,
    ingest_dexpi_xml,
    parse_dexpi_xml,
)
from agentcad.models import CreateDocumentRequest
from agentcad.service import DocumentService
from agentcad.store import SQLiteDocumentStore
from agentcad.symbols import SymbolRegistry


def _placed_element_counts(root) -> dict[str, int]:
    counts: Counter[str] = Counter()

    def visit(element) -> None:
        for child in element:
            if child.tag == "ShapeCatalogue":
                continue
            counts[child.tag] += 1
            visit(child)

    visit(root)
    return dict(sorted(counts.items()))


def _candidate_source_counts(service, candidate_ids: list[str]) -> dict[str, dict[str, int]]:
    counts: dict[str, Counter[str]] = {}
    for candidate_id in candidate_ids:
        candidate = service.store.get_semantic_candidate(candidate_id)
        source_tag = candidate.evidence[0].detail.split()[1]
        counts.setdefault(source_tag, Counter())[candidate.candidate_type] += 1
    return {
        source_tag: dict(sorted(source_counts.items()))
        for source_tag, source_counts in sorted(counts.items())
    }


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    corpus = root / "research_examples" / "external-pid-corpus" / "openpidl" / "examples" / "pidl_repo_xmls"
    samples = sorted(corpus.glob("*.xml")) if corpus.exists() else []
    results = []
    for path in samples:
        payload = path.read_bytes()
        with tempfile.TemporaryDirectory(prefix="dexpi-eval-") as directory:
            service = DocumentService(
                SQLiteDocumentStore(Path(directory) / "eval.db"), SymbolRegistry()
            )
            source = import_dexpi_source(service, payload, name=f"DEXPI eval {path.name}")
            target = service.create_document(CreateDocumentRequest(name="DEXPI eval target"))
            summary = ingest_dexpi_xml(
                service, source, payload, target_document_id=target.id
            )
            assert service.get_document(target.id).revision == 0
            assert service.get_document(target.id).elements == []
            file_sha256 = hashlib.sha256(payload).hexdigest()
            results.append(
                {
                    "file": path.name,
                    "sha256": file_sha256,
                    "counts": summary["counts"],
                    "extracted_element_counts": _placed_element_counts(parse_dexpi_xml(payload)),
                    "candidate_source_counts": _candidate_source_counts(
                        service, summary["candidate_ids"]
                    ),
                    "unresolved_ids": summary["unresolved_ids"][:30],
                    "extraction_digest": hashlib.sha256(
                        json.dumps(
                            {
                                "sha256": file_sha256,
                                "counts": summary["counts"],
                                "unresolved_ids": summary["unresolved_ids"],
                            },
                            sort_keys=True,
                            separators=(",", ":"),
                        ).encode("utf-8")
                    ).hexdigest(),
                    "target_revision": 0,
                    "engineering_write_performed": False,
                }
            )
    report = {
        "schema": "pid-agent.dexpi-roundtrip-eval",
        "version": 1,
        "status": "completed" if samples else "skipped_missing_local_corpus",
        "sample_directory": str(corpus.relative_to(root)),
        "sample_count": len(results),
        "results": results,
        "notes": [
            "All candidates remain proposed until human confirmation.",
            "Target documents stay at revision 0 during evaluation.",
            "Public DEXPI XMLs are research inputs only, never golden corpus material.",
        ],
    }
    output = root / "reports" / "dexpi-roundtrip-eval.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "samples": len(results), "output": str(output)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
