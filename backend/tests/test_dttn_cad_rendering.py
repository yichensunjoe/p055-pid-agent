from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from io import BytesIO
from math import hypot
from pathlib import Path

import pytest
from PIL import Image
from pypdf import PdfReader

from agentcad.dxf_export import render_dxf
from agentcad.engineering_ir import build_engineering_graph
from agentcad.exporting import ExportBounds
from agentcad.models import (
    ConnectorElement,
    Document,
    LineElement,
    Point,
    Style,
    SymbolDefinition,
    SymbolElement,
    SymbolPort,
    TextElement,
)
from agentcad.pdf_export import (
    PdfExportOptions,
    build_pdf_export_plan,
    render_pdf_bytes,
)
from agentcad.pidqa_verifier import generate_pidqa_quiz
from agentcad.project_io import ProjectSettings
from agentcad.readback_verifier import _svg_observation, verify_rendered_readback
from agentcad.svg import prepare_svg_for_cairo, render_png, render_svg
from agentcad.symbols import SymbolRegistry


def _gray_image(png_bytes: bytes) -> Image.Image:
    return Image.open(BytesIO(png_bytes)).convert("L")


def _crop_pixels(img: Image.Image, x1: int, y1: int, x2: int, y2: int) -> list[int]:
    return list(img.crop((x1, y1, x2, y2)).tobytes())


def test_dttn_cad_profile_omits_non_scaling_stroke_while_legacy_preserves_it() -> None:
    registry = SymbolRegistry()
    weights = [2.83, 2.08, 1.32, 0.95, 0.76]
    lines = [
        LineElement(
            id=f"tier_{idx}",
            start=Point(x=20, y=20 + idx * 15),
            end=Point(x=180, y=20 + idx * 15),
            style=Style(stroke="#000000", stroke_width=w),
        )
        for idx, w in enumerate(weights)
    ]

    dttn_doc = Document(
        id="doc_dttn_weights",
        name="DTTN Lineweights",
        metadata={"cad_profile": "dttn"},
        elements=lines,
    )
    dttn_svg = render_svg(dttn_doc, registry)
    assert 'vector-effect="non-scaling-stroke"' not in dttn_svg
    for w in weights:
        assert f'stroke-width="{w}"' in dttn_svg

    legacy_doc = Document(
        id="doc_legacy_weights",
        name="Legacy Lineweights",
        elements=lines,
    )
    legacy_svg = render_svg(legacy_doc, registry)
    assert 'vector-effect="non-scaling-stroke"' in legacy_svg


def test_symbol_subshapes_support_stroke_stroke_width_fill_and_chain_dot_dash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    custom_path = tmp_path / "dttn_test_symbols.json"
    custom_symbol = SymbolDefinition(
        key="dttn_nc_valve_probe",
        name="电投钍能测试阀门组件",
        category="阀门",
        width=60,
        height=40,
        ports=[
            SymbolPort(id="in", name="进", x=0, y=20, direction="in"),
            SymbolPort(id="out", name="出", x=60, y=20, direction="out"),
        ],
        shapes=[
            {
                "type": "rect",
                "x": 2,
                "y": 2,
                "width": 56,
                "height": 36,
                "fill": "#FFFFFF",
                "stroke": "#000000",
                "stroke_width": 0.76,
                "dash": [12.0, 3.0, 2.0, 3.0],
            },
            {
                "type": "polyline",
                "closed": True,
                "points": [[10, 10], [30, 20], [10, 30]],
                "fill": "#000000",
                "stroke": "#000000",
                "stroke_width": 1.32,
            },
            {
                "type": "polyline",
                "closed": True,
                "points": [[50, 10], [30, 20], [50, 30]],
                "fill": "#FFFFFF",
                "stroke": "#000000",
                "stroke_width": 1.32,
            },
            {
                "type": "circle",
                "cx": 30,
                "cy": 20,
                "r": 4,
                "fill": "#FFFFFF",
                "stroke": "#000000",
                "stroke_width": 0.95,
            },
            {
                "type": "line",
                "x1": 30,
                "y1": 4,
                "x2": 30,
                "y2": 16,
                "stroke": "#000000",
                "stroke_width": 0.95,
                "dash": [4.0, 2.0],
            },
            {
                "type": "path",
                "d": "M 22 4 L 38 4",
                "fill": "none",
                "stroke": "#000000",
                "stroke_width": 2.08,
            },
            {
                "type": "text",
                "x": 30,
                "y": 36,
                "text": "NC",
                "font_size": 8,
                "anchor": "middle",
                "fill": "#000000",
            },
        ],
    )
    custom_path.write_text(
        json.dumps({"symbols": [custom_symbol.model_dump(mode="json")]}, ensure_ascii=False),
        encoding="utf-8",
    )
    monkeypatch.setenv("PID_AGENT_SYMBOL_PATHS", str(custom_path))
    registry = SymbolRegistry()

    doc = Document(
        id="doc_subshapes",
        name="DTTN Subshape Styling",
        metadata={"cad_profile": "dttn"},
        elements=[
            LineElement(
                id="bg_pipe",
                start=Point(x=0, y=50),
                end=Point(x=120, y=50),
                style=Style(stroke="#000000", stroke_width=2.08),
            ),
            SymbolElement(
                id="sym_nc",
                symbol_key="dttn_nc_valve_probe",
                position=Point(x=30, y=30),
                width=60,
                height=40,
                style=Style(stroke="#000000", stroke_width=1.32),
            ),
        ],
    )
    svg = render_svg(doc, registry, ExportBounds(0, 0, 120, 100))
    assert 'stroke-dasharray="12.0,3.0,2.0,3.0"' in svg
    assert 'fill="#FFFFFF"' in svg
    assert 'fill="#000000"' in svg
    assert 'stroke-width="0.95"' in svg
    assert 'stroke-width="2.08"' in svg

    png = render_png(
        doc,
        registry,
        output_width=120,
        output_height=100,
        bounds=ExportBounds(0, 0, 120, 100),
    )
    gray = _gray_image(png)
    # Left triangle (x=46, y=50 in world coords) is solid black (#000000)
    assert gray.getpixel((46, 50)) < 30
    # Right triangle (x=74, y=50 in world coords) has #FFFFFF fill masking bg_pipe!
    assert gray.getpixel((74, 50)) > 240


def test_dttn_line_gap_break_masks_secondary_vertical_and_keeps_primary_horizontal_unbroken() -> None:
    registry = SymbolRegistry()
    h_main = ConnectorElement(
        id="h_primary",
        points=[Point(x=20, y=100), Point(x=180, y=100)],
        flow_direction="none",
        style=Style(stroke="#000000", stroke_width=2.08),
        metadata={"line_service_tier": "primary", "crossing_mode": "gap"},
    )
    v_sec = ConnectorElement(
        id="v_secondary",
        points=[Point(x=100, y=20), Point(x=100, y=180)],
        flow_direction="none",
        crossing_style="jump",
        style=Style(stroke="#000000", stroke_width=1.32),
        metadata={"line_service_tier": "secondary", "crossing_mode": "gap"},
    )
    doc = Document(
        id="doc_gap_crossing",
        name="DTTN Gap Crossing",
        metadata={"cad_profile": "dttn"},
        elements=[h_main, v_sec],
    )
    bounds = ExportBounds(0, 0, 200, 200)
    svg = render_svg(doc, registry, bounds)
    assert 'data-crossing-bridge="gap"' in svg
    assert " Q " not in svg

    png = render_png(doc, registry, output_width=200, output_height=200, bounds=bounds)
    gray = _gray_image(png)
    # Main horizontal pipe at y=100 stays completely unbroken right through x=100
    assert gray.getpixel((100, 100)) < 40
    assert gray.getpixel((96, 100)) < 40
    assert gray.getpixel((104, 100)) < 40
    # Secondary vertical pipe at x=100 is masked white within ±4.7 px (e.g. y=97 and y=103)
    assert gray.getpixel((100, 97)) > 245
    assert gray.getpixel((100, 103)) > 245
    # Secondary vertical pipe resumes outside ±4.7 px (e.g. y=91 and y=109; 1.32px stroke spans pixels 99..100)
    assert min(gray.getpixel((99, 91)), gray.getpixel((100, 91))) < 100
    assert min(gray.getpixel((99, 109)), gray.getpixel((100, 109))) < 100

    # Readback verifier must recognize gap crossing bridge with 0 UNBRIDGED_CROSSING findings
    observation, findings = _svg_observation(svg.encode("utf-8"))
    assert len(observation.connectors) == 2
    assert [f for f in findings if f.details.get("reason") == "UNBRIDGED_CROSSING"] == []

    # Legacy document without cad_profile="dttn" or crossing_mode="gap" keeps arc bridge
    legacy_v = v_sec.model_copy(update={"metadata": {}})
    legacy_h = h_main.model_copy(update={"metadata": {}})
    legacy_doc = Document(id="doc_arc_legacy", elements=[legacy_h, legacy_v])
    legacy_svg = render_svg(legacy_doc, registry, bounds)
    assert " Q " in legacy_svg
    _, legacy_findings = _svg_observation(legacy_svg.encode("utf-8"))
    assert [f for f in legacy_findings if f.details.get("reason") == "UNBRIDGED_CROSSING"] == []


def test_double_walled_and_heat_traced_connectors_render_distinct_parallel_geometry() -> None:
    registry = SymbolRegistry()
    conn = ConnectorElement(
        id="offgas_inlet_e1_h1",
        points=[Point(x=20, y=60), Point(x=160, y=60), Point(x=160, y=150)],
        flow_direction="none",
        style=Style(stroke="#000000", stroke_width=2.08),
        metadata={"double_walled": True, "heat_traced": True},
    )
    doc = Document(
        id="doc_double_heat",
        name="DTTN Double-Walled & Heat-Traced",
        metadata={"cad_profile": "dttn"},
        elements=[conn],
    )
    bounds = ExportBounds(0, 0, 220, 180)
    svg = render_svg(doc, registry, bounds)
    assert 'data-double-walled="true"' in svg
    assert 'data-heat-traced-for="offgas_inlet_e1_h1"' in svg
    assert 'stroke-dasharray="6.0,4.0"' in svg
    assert 'stroke-width="0.76"' in svg

    # Verify readback_verifier still sees exactly 1 semantic connector
    obs, _ = _svg_observation(svg.encode("utf-8"))
    assert list(obs.connectors.keys()) == ["offgas_inlet_e1_h1"]

    # Pixel cross-section at 2x scale (440x360) to verify double walls + white core + offset trace
    png = render_png(doc, registry, output_width=440, output_height=360, bounds=bounds)
    gray = _gray_image(png)
    # Along horizontal section x=80 -> 2x px = 160; centerline y=60 -> 2x py = 120
    assert gray.getpixel((160, 120)) > 235
    assert min(_crop_pixels(gray, 160, 115, 161, 119)) < 80
    assert min(_crop_pixels(gray, 160, 122, 161, 126)) < 80
    # Heat-traced dashed line at y = 60 + 3.6 = 63.6 -> 2x py = 127..128 must have dark dashes
    heat_band = _crop_pixels(gray, 60, 126, 280, 130)
    assert sum(1 for p in heat_band if p < 120) > 30
    assert sum(1 for p in heat_band if p > 240) > 30


def test_sharp_narrow_flow_arrow_and_no_arrow_on_dashed_or_instrument_lines() -> None:
    registry = SymbolRegistry()
    dashed_conn = ConnectorElement(
        id="inst_dashed",
        points=[Point(x=20, y=30), Point(x=180, y=30)],
        flow_direction="forward",
        style=Style(stroke="#000000", stroke_width=0.76, dash=[9.3, 6.6]),
    )
    tier_inst_conn = ConnectorElement(
        id="inst_tier",
        points=[Point(x=20, y=50), Point(x=180, y=50)],
        flow_direction="forward",
        style=Style(stroke="#000000", stroke_width=0.76),
        metadata={"line_service_tier": "instrument"},
    )
    process_conn = ConnectorElement(
        id="proc_dogleg",
        points=[
            Point(x=20, y=100),
            Point(x=115, y=100),
            Point(x=115, y=110),
            Point(x=95, y=110),
            Point(x=95, y=120),
            Point(x=160, y=120),
        ],
        flow_direction="forward",
        style=Style(stroke="#000000", stroke_width=2.08),
        metadata={"line_service_tier": "primary"},
    )
    doc = Document(
        id="doc_arrows",
        name="DTTN Arrow Rules",
        metadata={"cad_profile": "dttn"},
        elements=[dashed_conn, tier_inst_conn, process_conn],
    )
    svg = render_svg(doc, registry, ExportBounds(0, 0, 220, 160))
    assert 'data-arrow-for="inst_dashed"' not in svg
    assert 'data-arrow-for="inst_tier"' not in svg
    assert 'data-arrow-for="proc_dogleg"' in svg

    root = ET.fromstring(svg)
    arrow = next(
        node for node in root.iter() if node.get("data-arrow-for") == "proc_dogleg"
    )
    pts = [
        tuple(float(v) for v in pair.split(","))
        for pair in (arrow.get("points") or "").strip().split()
    ]
    assert len(pts) == 3
    tip, left, right = pts
    base_mid = ((left[0] + right[0]) / 2.0, (left[1] + right[1]) / 2.0)
    arrow_length = hypot(tip[0] - base_mid[0], tip[1] - base_mid[1])
    arrow_width = hypot(left[0] - right[0], left[1] - right[1])
    assert arrow_length == pytest.approx(14.0, abs=0.05)
    assert arrow_width == pytest.approx(9.4, abs=0.05)
    assert tip[1] == pytest.approx(100.0, abs=1e-4)
    assert tip[0] > base_mid[0]


def test_rotated_text_and_white_halo_render_in_svg_png_pdf_and_readback() -> None:
    registry = SymbolRegistry()
    guide_line = LineElement(
        id="guide_line",
        start=Point(x=94, y=20),
        end=Point(x=94, y=240),
        style=Style(stroke="#666666", stroke_width=2.0),
    )
    rotated_text = TextElement(
        id="rot_pipe_tag",
        position=Point(x=100, y=130),
        text="DN50 J4SS\nBR001A",
        font_size=14,
        anchor="middle",
        style=Style(stroke="#000000"),
        metadata={"rotation": -90.0, "halo": True},
    )
    nearby_horizontal_text = TextElement(
        id="horiz_neighbor",
        position=Point(x=145, y=130),
        text="P-101A",
        font_size=12,
        anchor="start",
        style=Style(stroke="#000000"),
    )
    doc = Document(
        id="doc_rot_halo",
        name="DTTN Rotated Halo Text",
        canvas={"width": 260, "height": 260},
        metadata={"cad_profile": "dttn"},
        elements=[guide_line, rotated_text, nearby_horizontal_text],
    )
    bounds = ExportBounds(0, 0, 260, 260)
    svg = render_svg(doc, registry, bounds)
    assert 'transform="rotate(-90.0 100.0 130.0)"' in svg
    assert 'paint-order="stroke fill"' in svg
    assert 'stroke="#FFFFFF"' in svg
    assert svg.count("<tspan") == 2

    png = render_png(doc, registry, output_width=260, output_height=260, bounds=bounds)
    gray = _gray_image(png)
    region = _crop_pixels(gray, 85, 80, 125, 180)
    assert sum(1 for p in region if p < 50) > 40, "Halo stroke must not erase black foreground text"
    line_strip = _crop_pixels(gray, 94, 95, 95, 165)
    assert sum(1 for p in line_strip if p > 245) > 5

    obs, findings = _svg_observation(svg.encode("utf-8"))
    rot_obs = next(t for t in obs.texts if t.element_id == "rot_pipe_tag")
    assert rot_obs.bounds is not None
    x1, y1, x2, y2 = rot_obs.bounds
    assert (y2 - y1) > (x2 - x1)
    assert x2 < 145.0
    assert findings == []

    quiz = generate_pidqa_quiz(doc, build_engineering_graph(doc, registry))
    plan = build_pdf_export_plan(
        doc, bounds, ProjectSettings(name="电投钍能 DTTN"), PdfExportOptions()
    )
    pdf_bytes = render_pdf_bytes(doc, registry, plan)
    dxf_bytes = render_dxf(doc, registry, bounds).payload.encode("utf-8")
    report = verify_rendered_readback(
        quiz=quiz,
        svg_bytes=svg.encode("utf-8"),
        pdf_bytes=pdf_bytes,
        dxf_bytes=dxf_bytes,
    )
    assert report.issues == []
    assert report.findings == []
    extracted_pdf = PdfReader(BytesIO(pdf_bytes)).pages[0].extract_text()
    assert "DN50" in extracted_pdf
    assert "BR001A" in extracted_pdf


def test_cairosvg_png_and_pdf_eliminate_tofu_for_engineering_symbols_and_cjk() -> None:
    registry = SymbolRegistry()
    required_symbols = ["→", "℃", "×", "³", "²", "±", "Φ", "｜", "钍"]

    def render_single_glyph_mask(ch: str) -> list[bool]:
        glyph_doc = Document(
            id="doc_glyph",
            canvas={"width": 90, "height": 90},
            metadata={"cad_profile": "dttn"},
            elements=[
                TextElement(
                    id="g",
                    position=Point(x=45, y=58),
                    text=ch,
                    font_size=36,
                    anchor="middle",
                    style=Style(stroke="#000000"),
                )
            ],
        )
        png = render_png(
            glyph_doc,
            registry,
            output_width=90,
            output_height=90,
            bounds=ExportBounds(0, 0, 90, 90),
        )
        return [p < 200 for p in _gray_image(png).tobytes()]

    tofu_mask = render_single_glyph_mask("\u0378")

    for symbol in required_symbols:
        mask = render_single_glyph_mask(symbol)
        assert sum(mask) > 20, f"Glyph {symbol!r} rendered blank in PNG"
        assert mask != tofu_mask, f"Glyph {symbol!r} rendered as .notdef tofu box!"

    showcase_line = "国家电投 SPIC ｜ 电投钍能 DTTN → 450℃ × Φ89×4 ±0.5MPa 120m³/h 25m²"
    full_doc = Document(
        id="doc_dttn_glyph_showcase",
        name="电投钍能尾气处理系统",
        canvas={"width": 900, "height": 120},
        metadata={"cad_profile": "dttn", "drawing_number": "DTTN-OG-PFD-001"},
        elements=[
            TextElement(
                id="showcase_text",
                position=Point(x=30, y=68),
                text=showcase_line,
                font_size=22,
                anchor="start",
                style=Style(stroke="#000000"),
            )
        ],
    )
    bounds = ExportBounds(0, 0, 900, 120)
    png_bytes = render_png(full_doc, registry, output_width=900, output_height=120, bounds=bounds)
    assert sum(1 for p in _gray_image(png_bytes).tobytes() if p < 120) > 1500

    plan = build_pdf_export_plan(
        full_doc,
        bounds,
        ProjectSettings(name="国家电投 SPIC · 电投钍能 DTTN"),
        PdfExportOptions(paper_size="A4", orientation="landscape"),
    )
    pdf_bytes = render_pdf_bytes(full_doc, registry, plan)
    extracted = PdfReader(BytesIO(pdf_bytes)).pages[0].extract_text()
    assert "\ufffd" not in extracted
    assert "DTTN" in extracted
    assert "SPIC" in extracted

    forbidden = ("SNER" + "DI", "上海" + "核工")
    repo_root = Path(__file__).resolve().parents[2]
    for rel in (
        "backend/agentcad/svg.py",
        "backend/agentcad/pdf_export.py",
        "backend/agentcad/readback_verifier.py",
        "backend/tests/test_dttn_cad_rendering.py",
    ):
        source = (repo_root / rel).read_text(encoding="utf-8")
        for token in forbidden:
            assert token.lower() not in source.lower(), f"Forbidden token in {rel}"


def test_cavity_label_cairo_halo_prevents_stroke_bleed_and_opc_line_font_sizes_render() -> None:
    registry = SymbolRegistry()
    vessel = SymbolElement(
        id="cav_vessel",
        symbol_key="gas_tank",
        position=Point(x=24.0, y=20.0),
        width=110.0,
        height=130.0,
        style=Style(stroke="#000000", stroke_width=1.32),
        metadata={
            "cavity_label": {
                "lines": ["V-201A", "衰变箱"],
                "x": 40.0,
                "y": 46.0,
                "font_size": 9.0,
                "anchor": "middle",
                "halo": True,
                "font_weight": "600",
            }
        },
    )
    opc_lbl = TextElement(
        id="opc_dual_lbl",
        position=Point(x=210.0, y=72.0),
        text="接衰变缓冲系统\n/002.15L",
        font_size=11.4,
        anchor="middle",
        style=Style(stroke="#000000"),
        metadata={
            "line_font_sizes": [11.4, 10.4],
            "monospace_lines": [1],
            "font_weight": "600",
        },
    )
    doc = Document(
        id="doc_cav_and_opc_typo",
        name="DTTN Cavity & OPC Typography",
        canvas={"width": 320, "height": 180},
        metadata={"cad_profile": "dttn"},
        elements=[vessel, opc_lbl],
    )
    bounds = ExportBounds(0, 0, 320, 180)
    svg = render_svg(doc, registry, bounds)
    assert 'data-cavity-label="true"' in svg
    assert 'font-size="10.4"' in svg
    assert 'letter-spacing="0.35"' in svg

    cairo_root = ET.fromstring(prepare_svg_for_cairo(svg))
    cav_fg = next(
        node
        for node in cairo_root.iter()
        if node.get("data-cavity-label") == "true"
    )
    # Foreground cavity text inside stroked <g> must explicitly carry stroke="none" so Cairo never bloats glyphs
    assert cav_fg.get("stroke") == "none"
    for sub in cav_fg:
        assert sub.get("stroke") == "none"

    png = render_png(doc, registry, output_width=320, output_height=180, bounds=bounds)
    assert len(png) > 1200
