"""Audit and regression tests for V3 DTTN 144+ symbol craftsmanship, caching, and gallery."""

from __future__ import annotations

import importlib.util
import json
import sys
import time
from io import StringIO
from pathlib import Path

import ezdxf
import pytest

from agentcad.diagram_quality import analyze_diagram_quality
from agentcad.dxf_export import render_dxf
from agentcad.exporting import ExportBounds
from agentcad.m7_symbol_geometry import (
    freeze_symbol_geometry,
    require_shapes_fit_the_intrinsic_box,
)
from agentcad.models import CanvasSettings, Document, Point, SymbolElement
from agentcad.svg import render_svg
from agentcad.symbol_proportion_audit import (
    audit_symbol_proportions,
    audit_symbol_visual_craftsmanship,
)
from agentcad.symbols import SymbolRegistry, port_side

REPO_ROOT = Path(__file__).resolve().parents[2]
GALLERY_SCRIPT = REPO_ROOT / "scripts" / "render_dttn_symbol_gallery.py"


def _load_gallery_module():
    spec = importlib.util.spec_from_file_location("render_dttn_symbol_gallery", GALLERY_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_all_148_builtin_symbols_pass_visual_craftsmanship_and_m7_freeze() -> None:
    registry = SymbolRegistry()
    frozen = freeze_symbol_geometry(
        ["buffer_tank", "cylinder_vessel", "fractionation_column", "positive_displacement_pump"],
        registry=registry,
    )
    assert frozen.digest == "166da50367b92acef08f336850518d1bab20760951790173af4e5bee4e6062f0"

    craft = audit_symbol_visual_craftsmanship()
    assert craft["read_only"] is True
    assert craft["total_symbols"] == 148
    assert craft["cluttered_symbols"] == []
    assert craft["missing_white_mask"] == []
    assert craft["missing_fine_stroke"] == []

    proportions = audit_symbol_proportions()
    assert proportions["migration_candidates"] == []

    # Specifically verify former high-clutter DWG symbols are clean, white-masked, and compact
    for key in (
        "dwg_gas_control_valve_6q1c15",
        "dwg_gas_control_valve_6q3c15",
        "dwg_gas_manual_t_handle_valve",
        "dwg_gas_angle_three_way_valve",
        "dwg_gas_vertical_diaphragm_valve",
        "dwg_gas_globe_valve",
        "dwg_gas_check_valve",
        "dwg_gas_tritium_storage_bed",
        "dwg_gas_tritium_separation_tower_t101",
        "dwg_gas_molten_alkali_scrubber",
        "dwg_gas_activated_carbon_delay_bed",
        "purifier",
        "booster_pump",
    ):
        sym = registry.get(key)
        require_shapes_fit_the_intrinsic_box(sym)
        assert 4 <= len(sym.shapes) <= 18, f"{key} has {len(sym.shapes)} shapes"
        assert any(s.get("fill") == "#FFFFFF" for s in sym.shapes), f"{key} missing #FFFFFF mask"


def test_all_144_visible_symbols_render_cleanly_across_svg_dxf_and_quality_gate() -> None:
    registry = SymbolRegistry()
    visible = registry.list()
    assert len(visible) == 144

    elements = []
    cols = 12
    for idx, sym in enumerate(visible):
        require_shapes_fit_the_intrinsic_box(sym)
        col = idx % cols
        row = idx // cols
        elements.append(
            SymbolElement(
                id=f"sym_{idx}",
                symbol_key=sym.key,
                position=Point(x=40.0 + col * 200.0, y=40.0 + row * 200.0),
                width=sym.width,
                height=sym.height,
            )
        )

    doc = Document(
        canvas=CanvasSettings(width=2600, height=2600),
        metadata={"cad_profile": "dttn"},
        elements=elements,
    )
    report = analyze_diagram_quality(doc, registry)
    assert "SYMBOL_TEXT_OVERFLOW" not in {issue.code for issue in report.issues}

    svg_text = render_svg(doc, registry)
    assert 'data-symbol-key="dwg_gas_control_valve_6q3c15"' in svg_text
    assert 'data-symbol-key="dwg_gas_tritium_storage_bed"' in svg_text

    dxf_result = render_dxf(doc, registry, ExportBounds(0, 0, 2600, 2600))
    drawing = ezdxf.read(StringIO(dxf_result.payload))
    assert not drawing.audit().errors


def test_symbol_registry_readonly_caches_and_reload_invalidation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PID_AGENT_SYMBOL_PATHS", raising=False)
    monkeypatch.delenv("AGENTCAD_SYMBOL_PATHS", raising=False)

    custom_file = tmp_path / "custom_cache_test.json"
    custom_file.write_text(
        json.dumps(
            {
                "symbols": [
                    {
                        "key": "custom_cached_valve",
                        "name": "缓存测试阀",
                        "category": "阀门",
                        "description": "验证只读缓存与热重载失效。",
                        "width": 40.0,
                        "height": 20.0,
                        "ports": [
                            {"id": "in", "name": "入", "x": 0.0, "y": 10.0, "direction": "in"},
                            {"id": "out", "name": "出", "x": 40.0, "y": 10.0, "direction": "out"},
                        ],
                        "shapes": [
                            {"type": "rect", "x": 4, "y": 4, "width": 32, "height": 12, "fill": "#FFFFFF"}
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    reg = SymbolRegistry(search_paths=[custom_file])
    fp1 = reg.fingerprint()
    assert reg.bounds("custom_cached_valve") == (40.0, 20.0)
    pmap = reg.port_map("custom_cached_valve")
    assert set(pmap) == {"in", "out"}
    assert reg.port("custom_cached_valve", "in") is not None
    assert reg.port("custom_cached_valve", "missing") is None
    assert dict(reg.port_sides("custom_cached_valve")) == {
        "in": port_side(40.0, 20.0, 0.0, 10.0),
        "out": port_side(40.0, 20.0, 40.0, 10.0),
    }
    assert dict(reg.normalized_ports("custom_cached_valve")) == {
        "in": (0.0, 0.5),
        "out": (1.0, 0.5),
    }

    with pytest.raises(TypeError):
        pmap["hack"] = pmap["in"]  # type: ignore[index]
    with pytest.raises(KeyError):
        reg.bounds("non_existent_symbol_xyz")

    # Sub-millisecond cached fingerprint & lookup benchmark
    t0 = time.perf_counter()
    for _ in range(500):
        assert reg.fingerprint() == fp1
        assert reg.bounds("dwg_gas_control_valve_6q3c15") == (60.002, 41.2539)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 25.0, f"500 cached registry lookups took {elapsed_ms:.2f}ms"

    # Mutate file on disk and reload -> cache invalidates deterministically
    custom_file.write_text(
        json.dumps(
            {
                "symbols": [
                    {
                        "key": "custom_cached_valve",
                        "name": "缓存测试阀V2",
                        "category": "阀门",
                        "description": "尺寸变更后重新计算缓存。",
                        "width": 50.0,
                        "height": 25.0,
                        "ports": [
                            {"id": "in", "name": "入", "x": 0.0, "y": 12.5, "direction": "in"},
                            {"id": "out", "name": "出", "x": 50.0, "y": 12.5, "direction": "out"},
                        ],
                        "shapes": [
                            {"type": "rect", "x": 5, "y": 5, "width": 40, "height": 15, "fill": "#FFFFFF"}
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    reg.reload()
    assert reg.fingerprint() != fp1
    assert reg.bounds("custom_cached_valve") == (50.0, 25.0)
    assert dict(reg.normalized_ports("custom_cached_valve")) == {
        "in": (0.0, 0.5),
        "out": (1.0, 0.5),
    }


def test_gallery_partition_and_4_contact_sheet_rendering(tmp_path: Path) -> None:
    gallery = _load_gallery_module()
    registry = SymbolRegistry()
    buckets = gallery.partition_gallery_symbols(registry)
    assert set(buckets) == {"sheet1", "sheet2", "sheet3", "sheet4"}
    all_keys = [sym.key for items in buckets.values() for sym in items]
    assert len(all_keys) == len(set(all_keys)) == len(registry.list()) == 144

    paths = gallery.render_symbol_gallery(tmp_path, raster_scale=1.0)
    assert len(paths) == 4
    for png_path in paths:
        assert png_path.exists()
        raw = png_path.read_bytes()
        assert raw[:8] == b"\x89PNG\r\n\x1a\n"
        assert len(raw) > 20_000

    # Brand hygiene check on new files
    banned_en = "".join(("sn", "er", "di"))
    banned_zh = "".join(("上海", "核工"))
    for check_path in (
        GALLERY_SCRIPT,
        REPO_ROOT / "backend" / "agentcad" / "symbols.py",
        REPO_ROOT / "backend" / "agentcad" / "symbol_proportion_audit.py",
        Path(__file__),
    ):
        txt = check_path.read_text(encoding="utf-8")
        assert banned_en not in txt.casefold()
        assert banned_zh not in txt
