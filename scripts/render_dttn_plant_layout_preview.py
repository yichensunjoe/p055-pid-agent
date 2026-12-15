#!/usr/bin/env python3
"""Render and benchmark the 1:100 A1 DTTN 300 MWe Off-Gas Plant Equipment Layout Sheet.

Never touches live data/pid-agent.db or port 8000. Renders high-resolution white-background
PNG (and optional SVG) for direct visual inspection.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

from agentcad.plant_layout_composer import (
    build_dttn_offgas_plant_layout_spec,
    compose_dttn_plant_layout_sheet,
    validate_plant_layout,
)
from agentcad.svg import render_png, render_svg
from agentcad.symbols import SymbolRegistry


def main() -> None:
    parser = argparse.ArgumentParser(description="Render DTTN 1:100 A1 plant equipment layout preview")
    parser.add_argument(
        "--out-png",
        type=Path,
        required=True,
        help="Destination PNG file path",
    )
    parser.add_argument(
        "--out-svg",
        type=Path,
        default=None,
        help="Optional destination SVG file path",
    )
    parser.add_argument(
        "--scale",
        type=float,
        default=1.4,
        help="PNG rasterization scale multiplier over A1 3179x2245 px (default 1.4 -> ~4450x3143 px)",
    )
    args = parser.parse_args()

    spec = build_dttn_offgas_plant_layout_spec(document_id="doc_dttn_offgas_pld_001")

    # Warm-up + timed composition benchmark (<80 ms requirement)
    _ = compose_dttn_plant_layout_sheet(spec)
    t0 = time.perf_counter()
    doc = compose_dttn_plant_layout_sheet(spec)
    compose_ms = (time.perf_counter() - t0) * 1000.0

    report = validate_plant_layout(spec, doc)
    if not report.ok:
        raise SystemExit(f"Validation failed: {report.issues}")

    registry = SymbolRegistry()
    t1 = time.perf_counter()
    svg_text = render_svg(doc, registry)
    svg_ms = (time.perf_counter() - t1) * 1000.0

    args.out_png.parent.mkdir(parents=True, exist_ok=True)
    if args.out_svg is not None:
        args.out_svg.parent.mkdir(parents=True, exist_ok=True)
        args.out_svg.write_text(svg_text, encoding="utf-8")

    out_w = max(1, round(doc.canvas.width * args.scale))
    out_h = max(1, round(doc.canvas.height * args.scale))
    png_bytes = render_png(doc, registry, output_width=out_w, output_height=out_h)
    args.out_png.write_bytes(png_bytes)

    print(
        f"OK: units={report.rendered_equipment_units}/{report.declared_equipment_units}, "
        f"elements={len(doc.elements)}, compose={compose_ms:.2f}ms, svg={svg_ms:.2f}ms, "
        f"png={args.out_png} ({len(png_bytes)} bytes)"
    )


if __name__ == "__main__":
    main()
