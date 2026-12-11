"""Build and verify an isolated research-only P&ID detector dataset."""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any

from agentcad.pid_detector_dataset import build_pid_detector_dataset


def _json_bytes(payload: dict[str, Any]) -> bytes:
    return (
        json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    ).encode("utf-8")


def _path_is_within(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def _validate_report_destination(
    report: Path | None,
    *,
    out: Path,
    digitize_root: Path,
    synthetic_root: Path,
    class_map_path: Path,
) -> None:
    if report is None:
        return
    resolved_report = report.resolve()
    protected_roots = {
        "output": out.resolve(),
        "Digitize source": digitize_root.resolve(),
        "synthetic source": synthetic_root.resolve(),
    }
    for description, root in protected_roots.items():
        if _path_is_within(resolved_report, root):
            raise ValueError(f"report destination must be outside the {description} tree")
    if resolved_report == class_map_path.resolve():
        raise ValueError("report destination must not replace the input class map")
    if os.path.lexists(report) and (report.is_symlink() or not report.is_file()):
        raise ValueError("existing report destination must be a regular non-symlink file")


def _write_report_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}-", suffix=".tmp", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(_json_bytes(payload))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--digitize-root", type=Path, required=True)
    parser.add_argument("--synthetic-root", type=Path, required=True)
    parser.add_argument("--class-map", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--expected-digitize-data-yaml-sha256")
    parser.add_argument("--expected-synthetic-manifest-sha256")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    _validate_report_destination(
        args.report,
        out=args.out,
        digitize_root=args.digitize_root,
        synthetic_root=args.synthetic_root,
        class_map_path=args.class_map,
    )

    report = build_pid_detector_dataset(
        digitize_root=args.digitize_root,
        synthetic_root=args.synthetic_root,
        class_map_path=args.class_map,
        out=args.out,
        expected_digitize_data_yaml_sha256=args.expected_digitize_data_yaml_sha256,
        expected_synthetic_manifest_sha256=args.expected_synthetic_manifest_sha256,
        overwrite=args.overwrite,
    )
    payload = {"usage_scope": "research_only", **asdict(report)}
    if args.report is not None:
        _write_report_atomic(args.report, payload)
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
