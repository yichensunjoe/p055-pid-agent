"""Evaluate frozen raster predictions against independent held-out PIDQA sources."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from agentcad.pidqa_reading_benchmark import evaluate_reading_benchmark


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mixed-root", type=Path, required=True)
    parser.add_argument("--digitize-root", type=Path, required=True)
    parser.add_argument("--synthetic-root", type=Path, required=True)
    parser.add_argument("--pidqa-root", type=Path, required=True)
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--expected-detector-manifest-sha256", required=True)
    parser.add_argument("--expected-synthetic-manifest-sha256", required=True)
    parser.add_argument("--json-report", type=Path, required=True)
    parser.add_argument("--markdown-report", type=Path, required=True)
    args = parser.parse_args()
    report = evaluate_reading_benchmark(
        mixed_root=args.mixed_root,
        digitize_root=args.digitize_root,
        synthetic_root=args.synthetic_root,
        pidqa_root=args.pidqa_root,
        predictions=args.predictions,
        expected_detector_manifest_sha256=args.expected_detector_manifest_sha256,
        expected_synthetic_manifest_sha256=args.expected_synthetic_manifest_sha256,
        json_report=args.json_report,
        markdown_report=args.markdown_report,
    )
    payload = {
        "schema": report.schema_,
        "json_report_sha256": hashlib.sha256(args.json_report.read_bytes()).hexdigest(),
        "markdown_report_sha256": hashlib.sha256(args.markdown_report.read_bytes()).hexdigest(),
        "selection": report.selection.model_dump(mode="json"),
    }
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
