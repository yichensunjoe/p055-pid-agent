#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from agentcad.engineering_priors import DEFAULT_PRIOR_LIBRARY_PATH  # noqa: E402
from agentcad.prior_distillation import (  # noqa: E402
    PriorDistillationError,
    distill_confirmed_documents,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Distill repeated P&ID chains into review-only candidate pattern drafts."
    )
    parser.add_argument("--database", required=True, help="SQLite database to open in mode=ro")
    parser.add_argument(
        "--document-id",
        nargs="+",
        required=True,
        help="Explicitly confirmed document IDs; duplicates are counted once",
    )
    parser.add_argument("--min-frequency", type=int, default=2)
    parser.add_argument("--out", default="candidate_patterns.draft.json")
    args = parser.parse_args(argv)
    output = Path(args.out)
    database = Path(args.database).resolve()
    if output.resolve() == database or (
        output.exists() and database.exists() and output.samefile(database)
    ):
        parser.error("the input SQLite database cannot be overwritten")
    if output.resolve() == DEFAULT_PRIOR_LIBRARY_PATH.resolve():
        parser.error("the production engineering-prior library cannot be overwritten")
    payload = distill_confirmed_documents(
        args.database,
        document_ids=args.document_id,
        min_frequency=args.min_frequency,
    )
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "out": str(output),
        "candidate_count": len(payload["patterns"]),
        "production_library_untouched": True,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except PriorDistillationError as exc:
        raise SystemExit(f"{exc.code}: {exc}") from exc
