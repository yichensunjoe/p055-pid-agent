#!/usr/bin/env python3
"""Render all visible builtin P&ID symbols into 4 @96DPI DTTN contact sheets.

Partitions the entire visible SymbolRegistry (all 4 JSON catalogs, 143 visible symbols)
into 4 high-resolution white-background PNG contact sheets at true 1:1 @96DPI
physical proportions (`cad_profile="dttn"`):
  1. dttn_symbol_gallery_01_vessels_exchangers.png  (Towers, vessels, tanks, reactors, heat exchangers)
  2. dttn_symbol_gallery_02_pumps_gas_units.png     (Pumps, fans, compressors, filters, DWG gas units)
  3. dttn_symbol_gallery_03_valves_fittings_opc.png (Valves, actuators, fittings, piping items, OPCs)
  4. dttn_symbol_gallery_04_instruments_aux.png     (Instruments, transmitters, switches, schematic shapes)

Each cell includes subtle background crosshairs behind the symbol so missing
`#FFFFFF` opaque body masks ("see-through belly" defects) are immediately
visible, plus red port anchor dots, Chinese name, `symbol_key`, and `W×H`.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from agentcad.models import (
    CanvasSettings,
    CircleElement,
    Document,
    Element,
    LineElement,
    Point,
    RectangleElement,
    Style,
    SymbolDefinition,
    SymbolElement,
    TextElement,
)
from agentcad.svg import render_png
from agentcad.symbols import SymbolRegistry

M7_FROZEN_KEYS: frozenset[str] = frozenset(
    {
        "buffer_tank",
        "cylinder_vessel",
        "fractionation_column",
        "positive_displacement_pump",
    }
)

PUMP_CAPSULE_KEYS: frozenset[str] = frozenset(
    {
        "dwg_gas_coolant_salt_pump_capsule",
        "dwg_gas_fertile_salt_pump_capsule",
        "dwg_gas_fuel_salt_pump_capsule",
    }
)

SHEET1_CATEGORIES: frozenset[str] = frozenset(
    {
        "容器",
        "容器与储罐",
        "塔器与分离",
        "换热设备",
        "换热与盘管",
    }
)

SHEET2_CATEGORIES: frozenset[str] = frozenset(
    {
        "泵",
        "风机",
        "压缩与风机",
        "过滤设备",
        "过滤与吸附",
        "尾气处理设备",
        "混合设备",
        "工艺设备",
    }
)

SHEET3_CATEGORIES: frozenset[str] = frozenset(
    {
        "阀门",
        "阀门附件",
        "安全附件",
        "管件",
        "管道附件",
        "边界与跨图连接",
        "排放与边界",
    }
)

SHEET4_CATEGORIES: frozenset[str] = frozenset(
    {
        "仪表",
        "基础图元",
    }
)


@dataclass(frozen=True)
class SheetSpec:
    slug: str
    filename: str
    title: str
    subtitle: str
    columns: int


SHEET_SPECS: tuple[SheetSpec, ...] = (
    SheetSpec(
        slug="sheet1",
        filename="dttn_symbol_gallery_01_vessels_exchangers.png",
        title="国家电投 SPIC · 电投钍能 DTTN 图例总览 (1/4) — 塔器 / 容器 / 储罐 / 反应器 / 换热器",
        subtitle="@96DPI 1:1 真实物理比例 ｜ 外框 1.32px + 内构件 0.76px ｜ 白底遮罩检验十字线 + 红色端口锚点",
        columns=7,
    ),
    SheetSpec(
        slug="sheet2",
        filename="dttn_symbol_gallery_02_pumps_gas_units.png",
        title="国家电投 SPIC · 电投钍能 DTTN 图例总览 (2/4) — 泵 / 风机 / 压缩机 / 过滤吸附与专用气路主机",
        subtitle="@96DPI 1:1 真实物理比例 ｜ 外框 1.32px + 内构件 0.76px ｜ 白底遮罩检验十字线 + 红色端口锚点",
        columns=6,
    ),
    SheetSpec(
        slug="sheet3",
        filename="dttn_symbol_gallery_03_valves_fittings_opc.png",
        title="国家电投 SPIC · 电投钍能 DTTN 图例总览 (3/4) — 阀门 / 执行机构 / 三通管件 / 管道附件 / OPC 跨页符",
        subtitle="@96DPI 1:1 真实物理比例 ｜ 外框 1.32px + 内构件 0.76px ｜ 白底遮罩检验十字线 + 红色端口锚点",
        columns=8,
    ),
    SheetSpec(
        slug="sheet4",
        filename="dttn_symbol_gallery_04_instruments_aux.png",
        title="国家电投 SPIC · 电投钍能 DTTN 图例总览 (4/4) — 仪表 / 变送器 / 检测元件 / 辅助示意框图元",
        subtitle="@96DPI 1:1 真实物理比例 ｜ 外框 1.32px + 内构件 0.76px ｜ 白底遮罩检验十字线 + 红色端口锚点",
        columns=5,
    ),
)


def classify_symbol_sheet(symbol: SymbolDefinition) -> str:
    """Assign every visible symbol deterministically to one of the 4 contact sheets."""
    if symbol.key in PUMP_CAPSULE_KEYS:
        return "sheet2"
    if symbol.category in SHEET1_CATEGORIES:
        return "sheet1"
    if symbol.category in SHEET2_CATEGORIES:
        return "sheet2"
    if symbol.category in SHEET3_CATEGORIES:
        return "sheet3"
    if symbol.category in SHEET4_CATEGORIES:
        return "sheet4"
    return "sheet4"


def partition_gallery_symbols(
    registry: SymbolRegistry,
) -> dict[str, list[SymbolDefinition]]:
    buckets: dict[str, list[SymbolDefinition]] = {spec.slug: [] for spec in SHEET_SPECS}
    for symbol in sorted(registry.list(), key=lambda item: (item.category, item.key)):
        buckets[classify_symbol_sheet(symbol)].append(symbol)
    return buckets


def _fmt_dim(val: float) -> str:
    rounded = round(val, 1)
    return str(int(rounded)) if abs(val - round(val)) < 1e-3 else f"{rounded:g}"


def _truncate_key(key: str, max_chars: int = 30) -> tuple[str, str]:
    if len(key) <= max_chars:
        return key, ""
    split_at = key.rfind("_", 0, max_chars)
    if split_at <= 8:
        split_at = max_chars
    return key[:split_at], key[split_at:]


def build_sheet_document(
    spec: SheetSpec,
    symbols: list[SymbolDefinition],
) -> Document:
    cols = spec.columns
    rows = max(1, (len(symbols) + cols - 1) // cols)

    margin_x = 28.0
    header_h = 74.0
    cell_w = 216.0
    cell_h = 244.0
    gap_x = 14.0
    gap_y = 14.0
    stage_pad_top = 12.0
    stage_w = 192.0
    stage_h = 166.0

    canvas_w = int(round(margin_x * 2 + cols * cell_w + (cols - 1) * gap_x))
    canvas_h = int(round(header_h + rows * cell_h + (rows - 1) * gap_y + 28.0))

    elements: list[Element] = [
        RectangleElement(
            id="sheet_border",
            x=12.0,
            y=10.0,
            width=canvas_w - 24.0,
            height=canvas_h - 20.0,
            style=Style(stroke="#0F172A", fill="#FFFFFF", stroke_width=1.5),
        ),
        TextElement(
            id="sheet_title",
            position=Point(x=margin_x, y=34.0),
            text=f"{spec.title}（共 {len(symbols)} 项）",
            font_size=16.0,
            anchor="start",
            style=Style(stroke="#0F172A", stroke_width=1.0),
        ),
        TextElement(
            id="sheet_subtitle",
            position=Point(x=margin_x, y=55.0),
            text=spec.subtitle,
            font_size=11.0,
            anchor="start",
            style=Style(stroke="#475569", stroke_width=1.0),
        ),
    ]

    for idx, symbol in enumerate(symbols):
        col = idx % cols
        row = idx // cols
        cx0 = margin_x + col * (cell_w + gap_x)
        cy0 = header_h + row * (cell_h + gap_y)
        sx0 = cx0 + (cell_w - stage_w) / 2.0
        sy0 = cy0 + stage_pad_top
        scx = sx0 + stage_w / 2.0
        scy = sy0 + stage_h / 2.0

        is_frozen = symbol.key in M7_FROZEN_KEYS
        card_border = "#2563EB" if is_frozen else "#CBD5E1"
        elements.append(
            RectangleElement(
                id=f"card_{idx}",
                x=cx0,
                y=cy0,
                width=cell_w,
                height=cell_h,
                corner_radius=4.0,
                style=Style(stroke=card_border, fill="#FFFFFF", stroke_width=0.9),
            )
        )
        elements.append(
            RectangleElement(
                id=f"stage_{idx}",
                x=sx0,
                y=sy0,
                width=stage_w,
                height=stage_h,
                style=Style(stroke="#E2E8F0", fill="#F8FAFC", stroke_width=0.75),
            )
        )
        # Subtle crosshairs behind the symbol to expose any missing #FFFFFF mask
        elements.append(
            LineElement(
                id=f"xh_{idx}",
                start=Point(x=sx0 + 6.0, y=scy),
                end=Point(x=sx0 + stage_w - 6.0, y=scy),
                style=Style(stroke="#CBD5E1", stroke_width=0.75, dash=[4.0, 3.0]),
            )
        )
        elements.append(
            LineElement(
                id=f"xv_{idx}",
                start=Point(x=scx, y=sy0 + 6.0),
                end=Point(x=scx, y=sy0 + stage_h - 6.0),
                style=Style(stroke="#CBD5E1", stroke_width=0.75, dash=[4.0, 3.0]),
            )
        )

        # True 1:1 @96DPI physical dimensions (only downscale if a giant cabinet exceeds stage)
        scale = min(1.0, (stage_w - 16.0) / symbol.width, (stage_h - 16.0) / symbol.height)
        draw_w = round(symbol.width * scale, 3)
        draw_h = round(symbol.height * scale, 3)
        sym_x = round(scx - draw_w / 2.0, 3)
        sym_y = round(scy - draw_h / 2.0, 3)

        elements.append(
            SymbolElement(
                id=f"sym_{idx}_{symbol.key}",
                symbol_key=symbol.key,
                position=Point(x=sym_x, y=sym_y),
                width=draw_w,
                height=draw_h,
                style=Style(stroke="#000000", fill="none", stroke_width=1.32),
            )
        )

        for p_idx, port in enumerate(symbol.ports):
            px = round(sym_x + (port.x / symbol.width) * draw_w, 3)
            py = round(sym_y + (port.y / symbol.height) * draw_h, 3)
            elements.append(
                CircleElement(
                    id=f"port_{idx}_{p_idx}",
                    center=Point(x=px, y=py),
                    radius=2.3,
                    style=Style(stroke="#FFFFFF", fill="#DC2626", stroke_width=0.7),
                )
            )

        badge = " [M7冻结]" if is_frozen else ""
        elements.append(
            TextElement(
                id=f"name_{idx}",
                position=Point(x=cx0 + cell_w / 2.0, y=sy0 + stage_h + 18.0),
                text=f"{symbol.name}{badge}",
                font_size=11.0,
                anchor="middle",
                style=Style(stroke="#0F172A", stroke_width=1.0),
            )
        )
        k1, k2 = _truncate_key(symbol.key, 31)
        elements.append(
            TextElement(
                id=f"key1_{idx}",
                position=Point(x=cx0 + cell_w / 2.0, y=sy0 + stage_h + 33.0),
                text=k1,
                font_size=9.2,
                anchor="middle",
                style=Style(stroke="#334155", stroke_width=1.0),
            )
        )
        if k2:
            elements.append(
                TextElement(
                    id=f"key2_{idx}",
                    position=Point(x=cx0 + cell_w / 2.0, y=sy0 + stage_h + 44.0),
                    text=k2,
                    font_size=9.2,
                    anchor="middle",
                    style=Style(stroke="#334155", stroke_width=1.0),
                )
            )
        meta_y = sy0 + stage_h + (57.0 if k2 else 49.0)
        elements.append(
            TextElement(
                id=f"meta_{idx}",
                position=Point(x=cx0 + cell_w / 2.0, y=meta_y),
                text=(
                    f"{symbol.category} ｜ {_fmt_dim(symbol.width)}×{_fmt_dim(symbol.height)} "
                    f"｜ n={len(symbol.shapes)} p={len(symbol.ports)}"
                ),
                font_size=8.8,
                anchor="middle",
                style=Style(stroke="#64748B", stroke_width=1.0),
            )
        )

    return Document(
        name=spec.title,
        canvas=CanvasSettings(
            width=canvas_w,
            height=canvas_h,
            background="#FFFFFF",
        ),
        metadata={"cad_profile": "dttn"},
        elements=elements,
    )


def render_symbol_gallery(
    output_dir: Path,
    *,
    prefix: str = "",
    raster_scale: float = 1.75,
) -> list[Path]:
    """Render all 4 @96DPI symbol gallery PNGs into ``output_dir``."""
    output_dir.mkdir(parents=True, exist_ok=True)
    registry = SymbolRegistry()
    buckets = partition_gallery_symbols(registry)

    total_partitioned = sum(len(items) for items in buckets.values())
    visible_total = len(registry.list())
    if total_partitioned != visible_total:
        raise RuntimeError(
            f"Gallery partition mismatch: {total_partitioned} != {visible_total}"
        )

    written: list[Path] = []
    for spec in SHEET_SPECS:
        symbols = buckets[spec.slug]
        doc = build_sheet_document(spec, symbols)
        out_w = int(round(doc.canvas.width * raster_scale))
        out_h = int(round(doc.canvas.height * raster_scale))
        png_bytes = render_png(
            doc,
            registry,
            output_width=out_w,
            output_height=out_h,
        )
        out_path = output_dir / f"{prefix}{spec.filename}"
        out_path.write_bytes(png_bytes)
        written.append(out_path)
    return written


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Render 4 DTTN @96DPI symbol contact sheets for visual audit."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        required=True,
        help="Target directory for the 4 contact sheet PNGs.",
    )
    parser.add_argument(
        "--prefix",
        type=str,
        default="",
        help="Optional filename prefix (e.g. 'before_' or 'v3_').",
    )
    parser.add_argument(
        "--scale",
        type=float,
        default=1.75,
        help="Raster supersampling factor over @96DPI canvas coordinates (default: 1.75).",
    )
    args = parser.parse_args()
    paths = render_symbol_gallery(args.output_dir, prefix=args.prefix, raster_scale=args.scale)
    for path in paths:
        print(f"Rendered: {path} ({path.stat().st_size // 1024} KiB)")


if __name__ == "__main__":
    main()
