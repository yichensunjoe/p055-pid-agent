"""Read-only symbol-proportion audit; no catalogue or live-document mutation."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from agentcad.m7_symbol_geometry import freeze_symbol_geometry
from agentcad.symbol_proportion_audit import audit_symbol_proportions


def _catalog_digests() -> dict[str, str]:
    root = Path(__file__).parents[1] / "agentcad" / "data"
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in (root / "standard_symbols.json", root / "gas_system_symbols.json")
    }


def test_audit_is_deterministic_and_never_moves_geometry_or_catalog_digest() -> None:
    before_files = _catalog_digests()
    before_digest = freeze_symbol_geometry([]).digest
    first = audit_symbol_proportions()
    second = audit_symbol_proportions()
    assert first == second
    assert first["read_only"] is True
    assert freeze_symbol_geometry([]).digest == before_digest
    assert _catalog_digests() == before_files


def test_gas_system_keeps_the_reviewed_compact_proportions() -> None:
    report = audit_symbol_proportions()
    gas = next(catalog for catalog in report["catalogs"] if catalog["catalog"] == "gas_system_symbols.json")
    assert gas["dimensions"]["main"]["max"] == pytest.approx(120.002)
    assert gas["by_category"]["阀门"]["max"] == pytest.approx(60.002)
    assert gas["by_category"]["仪表"]["max"] == pytest.approx(40.0)
    assert gas["outliers"] == []


def test_every_proportion_outlier_requires_an_explicit_migration() -> None:
    report = audit_symbol_proportions()
    for candidate in report["migration_candidates"]:
        assert candidate["migration_required"] is True
        assert candidate["reason"]
        assert candidate["symbol_key"]


def test_live_document_store_is_untouched_by_the_audit() -> None:
    database = Path(__file__).parents[2] / "data" / "pid-agent.db"
    if not database.exists():
        pytest.skip("live document database is not present in this checkout")
    before = sqlite3.connect(database).execute("SELECT COUNT(*) FROM documents").fetchone()[0]
    audit_symbol_proportions()
    after = sqlite3.connect(database).execute("SELECT COUNT(*) FROM documents").fetchone()[0]
    assert before == after == 147
