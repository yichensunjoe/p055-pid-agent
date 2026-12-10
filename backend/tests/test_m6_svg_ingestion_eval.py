from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "eval_wikimedia_svg_ingestion.py"
VALID_SVG = b'''<svg viewBox="0 0 100 100">
  <g id="pump" data-symbol-key="centrifugal_pump"><circle id="body" cx="30" cy="30" r="20" /><text id="tag" x="20" y="30">P001</text></g>
</svg>'''


def _run(corpus: Path, output: Path, labels: Path | None = None) -> dict:
    command = [sys.executable, str(SCRIPT), "--corpus", str(corpus), "--output", str(output)]
    if labels is not None:
        command.extend(["--labels", str(labels)])
    environment = dict(os.environ)
    environment["PYTHONPATH"] = "backend"
    completed = subprocess.run(command, cwd=SCRIPT.parents[1], env=environment, capture_output=True, text=True, timeout=60)
    assert completed.returncode == 0, completed.stderr or completed.stdout
    return json.loads(output.read_text(encoding="utf-8"))


def test_eval_isolates_invalid_files_never_writes_target_and_replays_bytes(tmp_path) -> None:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "valid.svg").write_bytes(VALID_SVG)
    (corpus / "error.svg").write_bytes(b"<html>Wikimedia Error</html>")
    (corpus / "malformed.svg").write_bytes(b"<svg><broken></svg>")
    first_output = tmp_path / "first.json"
    second_output = tmp_path / "second.json"

    first = _run(corpus, first_output)
    second = _run(corpus, second_output)

    assert first_output.read_bytes() == second_output.read_bytes()
    assert first == second
    assert first["sample_count"] == 3
    assert first["valid_svg_count"] == 1
    assert first["invalid_source_count"] == 2
    assert first["parse_success_rate"] == 1 / 3
    valid = next(row for row in first["results"] if row["file"] == "valid.svg")
    assert valid["target_revision"] == 0
    assert valid["engineering_write_performed"] is False
    assert valid["counts"]["symbol_class"] == 1
    assert all(row["target_revision"] == 0 for row in first["results"])
    assert first["reviewed"]["cluster_precision"]["value"] is None
    assert first["reviewed"]["text_binding_precision"]["status"] == "not_measured"


def test_reviewed_micro_labels_have_explicit_precision_denominators(tmp_path) -> None:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "valid.svg").write_bytes(VALID_SVG)
    labels = tmp_path / "labels.json"
    labels.write_text(
        json.dumps(
            {
                "schema": "pid-agent.m6-svg-ingestion-labels",
                "version": 1,
                "samples": [
                    {
                        "file": "valid.svg",
                        "sha256": hashlib.sha256(VALID_SVG).hexdigest(),
                        "clusters": [
                            {
                                "cluster_id": "pump",
                                "required_element_refs": ["body"],
                                "forbidden_element_refs": [],
                            }
                        ],
                        "text_bindings": [
                            {"text_ref": "tag", "text": "P001", "cluster_id": "pump"}
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    report = _run(corpus, tmp_path / "report.json", labels)

    reviewed = report["reviewed"]
    assert reviewed["label_file_count"] == 1
    assert reviewed["label_errors"] == []
    assert reviewed["cluster_precision"] == {
        "value": 1.0,
        "coverage": 1.0,
        "correct": 1,
        "predicted": 1,
        "expected": 1,
        "status": "reviewed_micro_labels",
    }
    assert reviewed["text_binding_precision"] == {
        "value": 1.0,
        "coverage": 1.0,
        "correct": 1,
        "predicted": 1,
        "expected": 1,
        "status": "reviewed_micro_labels",
    }


def test_eval_records_read_errors_and_continues_with_other_files(tmp_path) -> None:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "valid.svg").write_bytes(VALID_SVG)
    (corpus / "broken.svg").symlink_to(tmp_path / "missing-source.svg")

    report = _run(corpus, tmp_path / "report.json")

    assert report["sample_count"] == 2
    assert report["valid_svg_count"] == 1
    broken = next(row for row in report["results"] if row["file"] == "broken.svg")
    assert broken["status"] == "read_error"
    assert broken["error_code"] == "read_error"
    assert broken["sha256"] is None
    valid = next(row for row in report["results"] if row["file"] == "valid.svg")
    assert valid["status"] == "ingested"
