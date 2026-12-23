"""Deterministic DTTN engineering sheet composition for governed Agent drawings.

The legacy DSH path keeps its original geometry when ``paper_size`` is unset.
When ``paper_size`` is specified (``"A0" | "A1" | "A2" | "A3" | "A4"``), drawings use
the SPIC / DTTN (国家电投 SPIC · 电投钍能 DTTN) standard engineering frame, reverse
coordinate zone ring, rotated left counter-signature bar, 5-layer closed title block
with upward-growing revision table, prose-free pipe-hugging line designations, 5-tier
monochrome line weights, narrow zone-GPS OPC flags, and golden-occupancy viewport
centering. Dedicated deterministic composers are also provided for the A4 portrait
Drawing Index sheet and the A1/A2 Symbol & Line-Type Legend sheet.
"""

from __future__ import annotations

import os
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from math import cos, floor, hypot, pi, sin
from typing import Any, Literal

from .agent_drawing import AgentDrawingRequest
from .annotation_layout import (
    Rect,
    _connector_intersects_rect,
    _parent_candidates,
    _rects_overlap,
    _segment_intersects_rect,
    annotation_text_width,
    symbol_bounds,
    text_bounds,
    wrap_annotation_lines,
)
from .diagram_quality import _box_fits_symbol_contour, _glyph_ink_box, port_outward_normal
from .m7_diagram_spec import DiagramConnection, DiagramSpec
from .m7_layout_materialization import MaterializedLayout
from .models import (
    AddElementOperation,
    CircleElement,
    ConnectorElement,
    ConnectorEndpoint,
    Document,
    Element,
    JunctionElement,
    LineElement,
    Operation,
    Point,
    PolylineElement,
    RectangleElement,
    Style,
    SymbolElement,
    TextElement,
    new_id,
)
from .symbols import SymbolRegistry

# Legacy DSH unframed constants (untouched when request.paper_size is None)
MARGIN = 36.0
HEADER = 64.0
BODY_FONT = 12.0
MEASUREMENT_STYLE = Style(stroke="#38566e", dash=[5.0, 4.0])

# DTTN physical millimeter-to-pixel conversion (@96 DPI: 1 mm = 3.779528 px)
MM_TO_PX = 3.779528
PURE_BLACK = "#000000"
PURE_WHITE = "#FFFFFF"

# DTTN Brand Constants
DTTN_GROUP_BRAND = "国家电投 SPIC"
DTTN_INSTITUTE_CN = "电投钍能"
DTTN_INSTITUTE_EN = "DTTN"
DTTN_INSTITUTE_BRAND = "电投钍能 DTTN"
DTTN_IP_DECLARATION_CN = "本文件的知识产权属于电投钍能（DTTN），未经许可，不得以任何方式外传和扩展使用。"
DTTN_IP_DECLARATION_EN = (
    "This document is the property of DTTN. No disclosure or copy of this document "
    "is permitted without the written permission of DTTN."
)
DTTN_IP_DECLARATION = f"{DTTN_IP_DECLARATION_CN} / {DTTN_IP_DECLARATION_EN}"

# 5-tier DTTN monochrome CAD line widths (@96 DPI)
STROKE_INNER_FRAME = 2.83   # 0.75 mm
STROKE_PRIMARY_PIPE = 2.08  # 0.55 mm
STROKE_SECONDARY = 1.32     # 0.35 mm (secondary pipe, table grid, OPC flag border)
STROKE_THIN_FRAME = 0.95    # 0.25 mm (outer frame, zone ticks, counter-sig grid, skid dash-dot)
STROKE_FINE = 0.76          # 0.20 mm (instrument signal/tap dashed line, leader line)

PRIMARY_PIPE_STYLE = Style(stroke=PURE_BLACK, stroke_width=STROKE_PRIMARY_PIPE)
SECONDARY_PIPE_STYLE = Style(stroke=PURE_BLACK, stroke_width=STROKE_SECONDARY)
INSTRUMENT_LINE_STYLE = Style(stroke=PURE_BLACK, stroke_width=STROKE_FINE, dash=[9.3, 6.6])

# Standard DTTN paper family (@96 DPI)
PAPER_SIZES: dict[str, tuple[float, float]] = {
    "A0": (4494.0, 3179.0),  # 1189 × 841 mm landscape
    "A1": (3179.0, 2245.0),  # 841 × 594 mm landscape
    "A2": (2245.0, 1587.0),  # 594 × 420 mm landscape
    "A3": (1587.0, 1123.0),  # 420 × 297 mm landscape
    "A4": (794.0, 1123.0),   # 210 × 297 mm portrait (Drawing Index cover sheet)
}

# Zone counts (horizontal cols right->left 1..N, vertical rows bottom->top A..M skipping I)
ZONE_COUNTS: dict[str, tuple[int, int]] = {
    "A0": (16, 12),
    "A1": (12, 8),
    "A2": (8, 6),
    "A3": (6, 4),
}
ZONE_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ"  # Strictly skips 'I'
ZONE_BAND_PX = round(5.0 * MM_TO_PX, 3)     # 18.898 px (5 mm)
LEFT_BINDING_A_PX = round(25.0 * MM_TO_PX, 1)  # 94.5 px (25 mm = 5 mm zone + 20 mm binding)
COUNTER_SIG_W_PX = round(20.0 * MM_TO_PX, 1)   # 75.6 px (20 mm)
COUNTER_SIG_H_PX = round(301.0 * MM_TO_PX, 1)  # 1137.6 px (301 mm)

# DTTN 180 × 76 mm 5-layer title block + 9 mm/row upward revision table
TITLE_BLOCK_WIDTH = round(180.0 * MM_TO_PX, 2)   # 680.32 px (180 mm)
TITLE_BLOCK_HEIGHT = round(76.0 * MM_TO_PX, 2)   # 287.24 px (76 mm)
REV_ROW_HEIGHT = round(9.0 * MM_TO_PX, 2)        # 34.02 px (9 mm)
REV_COL_RATIOS_MM = (12.0, 22.0, 17.0, 28.0, 72.0, 29.0)  # sum = 180 mm

# Narrow DTTN OPC pentagon flag (51 × 10 mm = 193 × 38 px)
OPC_FLAG_WIDTH = 193.0
OPC_FLAG_HEIGHT = 38.0
OPC_NOSE_WIDTH = 22.0
OPC_OUT_ANCHOR_WIDTH = 18.0
OPC_ANCHOR_W = 8.0
OPC_ANCHOR_H = 6.0
OPC_TOP_FONT_SIZE = 11.4
OPC_TOP_MIN_FONT_SIZE = 10.5
OPC_GPS_FONT_SIZE = 10.4

# Intra-sheet zone continuation & P&ID micro-primitive standard dimensions (@96 DPI)
INTRA_CONTINUATION_STUB_PX = 52.0
NOZZLE_FLANGE_SPAN_MM = 6.0
NOZZLE_FLANGE_GAP_MM = 1.8
REDUCER_SIZE_MM = 6.0
INTERLOCK_BOX_WIDTH = 227.0
INTERLOCK_BOX_ROW_HEIGHT = 38.0

_INTERNAL_ARTIFACT_RE = re.compile(
    r"(?:\b(?:JT|OPC)-[0-9a-fA-F]{4,}[A-Za-z0-9_-]*|\.[Cc]onnection_[A-Za-z0-9_]+)"
)
_WHITESPACE_RE = re.compile(r"\s+")
_NUMBERED_PREFIX_RE = re.compile(r"^\d+[.、)]")
_TAIL_DIGITS_RE = re.compile(r"(\d{1,3})$")
_ASCII_TOKEN_RE = re.compile(r"[A-Za-z0-9\"×/-]{2,18}")
_JT_OPC_HEX_HEAD_RE = re.compile(r"^(?:JT|OPC)-[0-9a-fA-F]{4,}")
_NC_TOKEN_RE = re.compile(r"\bNC\b")
_ISA_TAG_RE = re.compile(r"^([A-Z]{2,5})[-_ ]?([0-9]{2,4}[A-Z]?)$")
_PAREN_STRIP_RE = re.compile(r"[（(].*?[)）]")
_SENTENCE_SPLIT_RE = re.compile(r"[。；;]")
_DOT_FIELD_RE = re.compile(r"[A-Za-z_]+\.[A-Za-z_]+")
_REDUCER_HINT_RE = re.compile(
    r"(?:\bDN\s*(\d{2,4})\s*[×xX/]\s*(?:DN\s*)?(\d{2,4})\b|\b(\d{2,3})\s*×\s*(\d{2,3})\b)",
    re.IGNORECASE,
)
_VALVE_FAIL_RE = re.compile(r"\b(FO|FC|FL)\b")
_ALARM_HINT_RE = re.compile(r"\b(HH|LL|HL|PAH|PAL|PAHH|PALL|FAH|FAL|TAH|TAL|AAH|AAHH)\b")

_GENERIC_EDGE_ID_RE = re.compile(
    r"^(?:conn|connection|edge|link|line|pipe|route|seg|tap|branch)[-_]?\d*$",
    re.IGNORECASE,
)
_DN_RE = re.compile(
    r"\b(DN\s*\d{1,4}(?:\s*[×xX]\s*(?:DN\s*)?\d{1,4})?|(?:\d+/\d+|\d+)\s*\")",
    re.IGNORECASE,
)
_LINE_CODE_RE = re.compile(r"\b([A-Z]{1,5}\d{0,3}-[A-Z0-9-]{1,14}|[A-Z]{2,5}\d{3}[A-Z]?)\b")
_EXPLICIT_GPS_RE = re.compile(r"/(\d{3}|本图)\.(\d{1,2}[A-HJ-Z])")
_SHEET_NUM_HINT_RE = re.compile(r"(?:/(\d{2,3})\b|第\s*(\d{1,2})\s*[张幅页]|-(\d{3})\b)")


@lru_cache(maxsize=4)
def _cached_symbol_registry_for_env(symbol_paths_env: str) -> SymbolRegistry:
    del symbol_paths_env
    return SymbolRegistry()


def _get_cached_symbol_registry() -> SymbolRegistry:
    return _cached_symbol_registry_for_env(os.environ.get("PID_AGENT_SYMBOL_PATHS", ""))


class _SpatialRectGrid:
    """Fast 2D bucketed AABB spatial index eliminating O(N^2) linear obstacle scans."""

    __slots__ = ("_cell_size", "_cells", "_rects")

    def __init__(self, cell_size: float = 160.0) -> None:
        self._cell_size = cell_size
        self._cells: dict[tuple[int, int], list[Rect]] = defaultdict(list)
        self._rects: list[Rect] = []

    @property
    def rects(self) -> list[Rect]:
        return self._rects

    def add(self, rect: Rect) -> None:
        self._rects.append(rect)
        cs = self._cell_size
        cx1 = floor(rect.x1 / cs)
        cx2 = floor(rect.x2 / cs)
        cy1 = floor(rect.y1 / cs)
        cy2 = floor(rect.y2 / cs)
        cells = self._cells
        for gx in range(cx1, cx2 + 1):
            for gy in range(cy1, cy2 + 1):
                cells[(gx, gy)].append(rect)

    def extend(self, rects: Sequence[Rect]) -> None:
        for rect in rects:
            self.add(rect)

    def overlaps_any(self, query: Rect) -> bool:
        cs = self._cell_size
        cx1 = floor(query.x1 / cs)
        cx2 = floor(query.x2 / cs)
        cy1 = floor(query.y1 / cs)
        cy2 = floor(query.y2 / cs)
        cells = self._cells
        for gx in range(cx1, cx2 + 1):
            for gy in range(cy1, cy2 + 1):
                bucket = cells.get((gx, gy))
                if not bucket:
                    continue
                for obs in bucket:
                    if _rects_overlap(query, obs):
                        return True
        return False


class _ConnectorSegmentGrid:
    """Fast 2D bucketed segment index accelerating connector-vs-rect collision checks."""

    __slots__ = ("_cell_size", "_cells")

    def __init__(self, cell_size: float = 160.0) -> None:
        self._cell_size = cell_size
        self._cells: dict[tuple[int, int], list[tuple[Point, Point]]] = defaultdict(list)

    def add_points(self, points: Sequence[Point]) -> None:
        cs = self._cell_size
        cells = self._cells
        for p1, p2 in zip(points, points[1:], strict=False):
            if abs(p1.x - p2.x) <= 1e-9 and abs(p1.y - p2.y) <= 1e-9:
                continue
            cx1 = floor(min(p1.x, p2.x) / cs)
            cx2 = floor(max(p1.x, p2.x) / cs)
            cy1 = floor(min(p1.y, p2.y) / cs)
            cy2 = floor(max(p1.y, p2.y) / cs)
            seg = (p1, p2)
            for gx in range(cx1, cx2 + 1):
                for gy in range(cy1, cy2 + 1):
                    cells[(gx, gy)].append(seg)

    def add_connector(self, connector: ConnectorElement) -> None:
        self.add_points(connector.points)

    def intersects_rect(self, rect: Rect, *, expand: float = 2.0) -> bool:
        expanded = rect.expanded(expand) if expand != 0.0 else rect
        cs = self._cell_size
        cx1 = floor(expanded.x1 / cs)
        cx2 = floor(expanded.x2 / cs)
        cy1 = floor(expanded.y1 / cs)
        cy2 = floor(expanded.y2 / cs)
        cells = self._cells
        for gx in range(cx1, cx2 + 1):
            for gy in range(cy1, cy2 + 1):
                bucket = cells.get((gx, gy))
                if not bucket:
                    continue
                for p1, p2 in bucket:
                    if _segment_intersects_rect(p1, p2, expanded):
                        return True
        return False

_SECONDARY_KEYWORDS = (
    "回流",
    "排凝",
    "排污",
    "泄放",
    "放空",
    "旁路",
    "吹扫",
    "取样",
    "补水",
    "辅助",
    "支管",
    "支线",
    "支路",
    "次物料",
    "drain",
    "vent",
    "relief",
    "bypass",
    "recycle",
    "purge",
    "sample",
    "utility",
    "branch",
)
_DOUBLE_WALLED_RE = re.compile(r"(?:双层套管|套管|\bE-1\b)", re.IGNORECASE)
_HEAT_TRACED_RE = re.compile(r"(?:电伴热|伴热|\bH-?1\b)", re.IGNORECASE)


@dataclass(frozen=True)
class DttnFrameGeometry:
    paper_size: str
    width: float
    height: float
    outer_left: float
    outer_top: float
    outer_right: float
    outer_bottom: float
    inner_left: float
    inner_top: float
    inner_right: float
    inner_bottom: float
    left_zone_x1: float
    left_zone_x2: float
    zones: tuple[int, int] | None
    has_counter_signature: bool


@dataclass(frozen=True)
class DttnIndexEntry:
    drawing_number: str
    drawing_name: str
    paper_size: str = "A0"
    quantity: str = "1"
    revision: str = "A"
    remark: str = ""
    no: str = ""


@dataclass(frozen=True)
class AgentDrawingSheet:
    operations: list[Operation]
    width: float
    height: float
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_document(self, *, name: str = "Untitled P&ID", document_id: str | None = None) -> Document:
        from .models import AddLayerOperation, AddSystemOperation, Layer, SystemGroup

        layers = [Layer(id="layer_default", name="Default")]
        systems = [SystemGroup(id="system_default", name="Default")]
        elements: list[Element] = []
        for op in self.operations:
            if isinstance(op, AddLayerOperation) and all(item.id != op.layer.id for item in layers):
                layers.append(op.layer)
            elif isinstance(op, AddSystemOperation) and all(item.id != op.system.id for item in systems):
                systems.append(op.system)
            elif isinstance(op, AddElementOperation):
                elements.append(op.element)
        return Document(
            id=document_id or new_id("doc"),
            name=name,
            revision=1,
            canvas={"width": self.width, "height": self.height, "grid_size": 20.0, "background": "#ffffff"},
            layers=layers,
            systems=systems,
            elements=elements,
            metadata=dict(self.metadata),
        )


def dttn_frame_geometry(paper_size: str) -> DttnFrameGeometry:
    if paper_size not in PAPER_SIZES:
        raise ValueError(f"unsupported engineering paper size: {paper_size}")
    width, height = PAPER_SIZES[paper_size]
    inner_left = LEFT_BINDING_A_PX
    if paper_size == "A4":
        inner_right = round(inner_left + TITLE_BLOCK_WIDTH, 3)
        c_margin = round(10.0 * MM_TO_PX, 3)  # 37.8 px top/bottom
        return DttnFrameGeometry(
            paper_size="A4",
            width=width,
            height=height,
            outer_left=5.0,
            outer_top=18.9,
            outer_right=round(width - 5.0, 3),
            outer_bottom=round(height - 18.9, 3),
            inner_left=inner_left,
            inner_top=c_margin,
            inner_right=inner_right,
            inner_bottom=round(height - c_margin, 3),
            left_zone_x1=5.0,
            left_zone_x2=18.9,
            zones=None,
            has_counter_signature=False,
        )
    if paper_size == "A0":
        c_margin = 18.9  # 5 mm
        outer_inset = 0.6
        return DttnFrameGeometry(
            paper_size="A0",
            width=width,
            height=height,
            outer_left=outer_inset,
            outer_top=outer_inset,
            outer_right=round(width - outer_inset, 3),
            outer_bottom=round(height - outer_inset, 3),
            inner_left=inner_left,
            inner_top=c_margin,
            inner_right=round(width - c_margin, 3),
            inner_bottom=round(height - c_margin, 3),
            left_zone_x1=outer_inset,
            left_zone_x2=18.9,
            zones=ZONE_COUNTS["A0"],
            has_counter_signature=True,
        )
    # A1 / A2 / A3: c = 10 mm = 37.8 px, 5 mm (18.9 px) zone band sits outside inner frame
    c_margin = 37.8
    band_outer = round(c_margin - 18.9, 3)  # 18.9 px
    return DttnFrameGeometry(
        paper_size=paper_size,
        width=width,
        height=height,
        outer_left=0.6,
        outer_top=band_outer,
        outer_right=round(width - band_outer, 3),
        outer_bottom=round(height - band_outer, 3),
        inner_left=inner_left,
        inner_top=c_margin,
        inner_right=round(width - c_margin, 3),
        inner_bottom=round(height - c_margin, 3),
        left_zone_x1=0.6,
        left_zone_x2=18.9,
        zones=ZONE_COUNTS[paper_size],
        has_counter_signature=paper_size in {"A1", "A2"},
    )


def dttn_zone_for_point(paper_size: str, x: float, y: float) -> str:
    """Return the DTTN reverse zone grid address (e.g. ``'15K'``) for a sheet point.

    Horizontal columns count ``1 -> N`` from the right inner border toward the left;
    vertical rows count ``A -> M`` (skipping ``I``) from the bottom inner border upward.
    """

    geom = dttn_frame_geometry(paper_size)
    if geom.zones is None:
        return "1A"
    cols, rows = geom.zones
    inner_w = max(1.0, geom.inner_right - geom.inner_left)
    inner_h = max(1.0, geom.inner_bottom - geom.inner_top)
    clamped_x = min(max(x, geom.inner_left), geom.inner_right - 1e-6)
    clamped_y = min(max(y, geom.inner_top), geom.inner_bottom - 1e-6)
    col = min(cols, max(1, int((geom.inner_right - clamped_x) / (inner_w / cols)) + 1))
    row_idx = min(rows - 1, max(0, int((geom.inner_bottom - clamped_y) / (inner_h / rows))))
    return f"{col}{ZONE_LETTERS[row_idx]}"


def _width(value: str, font: float) -> float:
    return annotation_text_width(value, font)


def _bounds(text: TextElement) -> Rect:
    return text_bounds(text)


def _visual_text_rect(text: TextElement) -> Rect:
    """Visual bounding box accounting for optional metadata ``rotation`` (e.g. ±90 deg)."""

    unrotated = text_bounds(text)
    rot = text.metadata.get("rotation")
    if not isinstance(rot, (int, float)) or isinstance(rot, bool):
        return unrotated
    norm_rot = float(rot) % 360.0
    if norm_rot < 1e-6 or abs(norm_rot - 360.0) < 1e-6:
        return unrotated
    px, py = text.position.x, text.position.y
    dx1 = unrotated.x1 - px
    dx2 = unrotated.x2 - px
    dy1 = unrotated.y1 - py
    dy2 = unrotated.y2 - py
    if abs(norm_rot - 270.0) <= 1e-3:
        # (dx, dy) rotated -90 deg around (px, py) -> (px + dy, py - dx)
        return Rect(
            x1=px + min(dy1, dy2),
            y1=py - max(dx1, dx2),
            x2=px + max(dy1, dy2),
            y2=py - min(dx1, dx2),
            element_id=text.id,
        )
    if abs(norm_rot - 90.0) <= 1e-3:
        # (dx, dy) rotated +90 deg around (px, py) -> (px - dy, py + dx)
        return Rect(
            x1=px - max(dy1, dy2),
            y1=py + min(dx1, dx2),
            x2=px - min(dy1, dy2),
            y2=py + max(dx1, dx2),
            element_id=text.id,
        )
    return unrotated


def _move(point: Point) -> Point:
    return Point(x=round(point.x + MARGIN, 6), y=round(point.y + HEADER, 6))


def _one_line(value: str) -> str:
    return " ".join(value[:1024].split())


def _sanitize_engineering_text(value: str) -> str:
    cleaned = _INTERNAL_ARTIFACT_RE.sub("", value[:1024])
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip(" -_/·,，;；")
    return cleaned


def _wrap(value: str, limit: float) -> list[str]:
    lines: list[str] = []
    start = ""
    for char in value:
        if start and _width(start + char, BODY_FONT) > limit:
            lines.append(start)
            start = ""
        start += char
    return [*lines, start]


def _line_captions(line: ConnectorElement, text: str):
    segments = list(zip(line.points, line.points[1:], strict=False))
    for start, end in sorted(
        segments,
        key=lambda pair: -hypot(pair[1].x - pair[0].x, pair[1].y - pair[0].y),
    ):
        for fraction in (0.5, 0.3, 0.7):
            x = start.x + (end.x - start.x) * fraction
            y = start.y + (end.y - start.y) * fraction
            if start.y == end.y:
                positions = [(x, y - 15, "middle"), (x, y + 26, "middle")]
            else:
                positions = [(x + 12, y, "start"), (x - 12, y, "end")]
            for x1, y1, anchor in positions:
                yield TextElement(
                    id=f"{line.id}__caption",
                    position=Point(x=x1, y=y1),
                    font_size=BODY_FONT,
                    text=text,
                    anchor=anchor,
                    metadata={"subject_element_id": line.id},
                )


def _build_legacy_unframed_sheet(
    layout: MaterializedLayout, spec: DiagramSpec, request: AgentDrawingRequest
) -> AgentDrawingSheet:
    """Exact legacy DSH composition when ``request.paper_size is None``."""

    nodes = {node.engineering_id: node for node in spec.entities}
    connections = {edge.engineering_id: edge for edge in spec.connections}
    operations: list[Operation] = []
    symbols: list[SymbolElement] = []
    lines: list[ConnectorElement] = []
    notes: list[TextElement] = []
    obstacles: list[Rect] = []
    has_instruments = False

    for op in layout.operations:
        if not isinstance(op, AddElementOperation):
            operations.append(op)
            continue
        item = op.element
        if isinstance(item, SymbolElement):
            fact = nodes[item.metadata["engineering_id"]]
            moved = item.model_copy(update={"position": _move(item.position), "name": fact.name})
            symbols.append(moved)
            rect = symbol_bounds(moved)
            assert rect is not None
            obstacles.append(rect.expanded(4))
        elif isinstance(item, ConnectorElement):
            edge = connections[item.metadata["engineering_id"]]
            measurement = any(
                nodes[node].kind == "instrument"
                for node in (edge.source_engineering_id, edge.target_engineering_id)
            )
            has_instruments |= measurement
            points = [_move(point) for point in item.points]
            assert item.source is not None and item.target is not None
            lines.append(
                item.model_copy(
                    update={
                        "points": points,
                        "source": item.source.model_copy(update={"point": points[0]}),
                        "target": item.target.model_copy(update={"point": points[-1]}),
                        "style": MEASUREMENT_STYLE if measurement else item.style,
                    }
                )
            )

    def clear(text: TextElement) -> bool:
        rect = _bounds(text).expanded(3)
        return (
            rect.x1 >= MARGIN / 2
            and rect.y1 >= HEADER
            and not any(_rects_overlap(rect, obstacle) for obstacle in obstacles)
            and not any(_connector_intersects_rect(line, rect) for line in lines)
        )

    def place(text: TextElement) -> None:
        notes.append(text)
        obstacles.append(_bounds(text).expanded(3))

    for symbol in symbols:
        node = nodes[symbol.metadata["engineering_id"]]
        label = TextElement(
            id=f"{symbol.id}__caption",
            position=symbol.position,
            font_size=BODY_FONT,
            text=f"{node.tag.strip()}  {_one_line(node.name)}",
            metadata={"subject_element_id": symbol.id},
        )
        candidates = (candidate for candidate, _far in _parent_candidates(label, symbol))
        available = next((candidate for candidate in candidates if clear(candidate)), None)
        if available is None:
            raise ValueError(f"「{node.tag}」附近没有足够空间显示设备名，请缩短名称或分幅。")
        place(available)

    def reading_position(line: ConnectorElement) -> tuple[bool, float, float, str]:
        source = line.points[0]
        x, y = source.x, source.y
        if spec.layout_intent.primary_flow_direction == "top_to_bottom":
            x, y = y, x
        return bool(line.style.dash), x, y, line.metadata["engineering_id"]

    descriptions = []
    for index, line in enumerate(sorted(lines, key=reading_position), 1):
        edge = connections[line.metadata["engineering_id"]]
        ref = f"L{index:02d}"
        original_tag = f"（{edge.tag.strip()}）" if edge.tag.strip() else ""
        start = nodes[edge.source_engineering_id].tag.strip()
        end = nodes[edge.target_engineering_id].tag.strip()
        descriptions.append(
            f"{ref}{original_tag}  {start} → {end}　{_one_line(request.pipe_notes[edge.engineering_id])}"
        )
        candidates = _line_captions(line, ref)
        available = next((candidate for candidate in candidates if clear(candidate)), None)
        if available is None:
            raise ValueError(f"「{start} → {end}」附近没有足够空间显示管线编号，请分幅。")
        place(available)

    route_points = [point for line in lines for point in line.points]
    title = _one_line(request.name)
    width = max(
        540,
        _width(title, 20) + MARGIN * 2,
        max((point.x for point in route_points), default=0) + MARGIN,
        max((box.x2 for box in obstacles), default=0) + MARGIN,
    )
    baseline = (
        max(
            max((point.y for point in route_points), default=0),
            max((box.y2 for box in obstacles), default=0),
        )
        + 49
    )
    notes.append(
        TextElement(
            id="agent_sheet_title",
            position=Point(x=MARGIN, y=MARGIN),
            text=title,
            font_size=20,
        )
    )

    def section(key: str, section_title: str, captions: list[str]) -> None:
        nonlocal baseline
        notes.append(
            TextElement(
                id=f"agent_sheet_{key}",
                position=Point(x=MARGIN, y=baseline),
                text=section_title,
                font_size=15,
            )
        )
        baseline += 32
        for number, caption in enumerate(captions):
            wrap_width = width - 2 * MARGIN
            for row, text in enumerate(_wrap(caption, wrap_width)):
                notes.append(
                    TextElement(
                        id=f"agent_sheet_{key}_{number}_{row}",
                        position=Point(x=MARGIN, y=baseline),
                        text=text,
                        font_size=BODY_FONT,
                    )
                )
                baseline += 29
        baseline += 14

    items = ["实线箭头表示工艺管线流向，L 编号对应下方管线说明。"]
    if has_instruments:
        items.append("蓝色虚线表示与仪表之间的测点或信号连接。")
    if request.interfaces:
        items.append("OPC IN 表示进入本图，OPC OUT 表示离开本图。")
    section("legend", "图例", items)
    if request.interfaces:
        section(
            "interfaces",
            "接口去向",
            [
                f"{nodes[item.entity_id].tag.strip()}　"
                f"{'来自' if item.direction == 'in' else '去往'} {_one_line(item.destination)}"
                for item in sorted(request.interfaces, key=lambda item: item.entity_id)
            ],
        )
    section("routes", "管线说明", descriptions)
    operations.extend(AddElementOperation(element=item) for item in [*symbols, *lines, *notes])
    return _finish_sheet(operations, width, baseline, request)


# --------------------------------------------------------------------------- #
# DTTN Framed Mode Helpers
# --------------------------------------------------------------------------- #


def _frame_line(
    element_id: str,
    start: Point,
    end: Point,
    *,
    stroke_width: float = STROKE_SECONDARY,
    dash: list[float] | None = None,
    role: str = "engineering_frame",
) -> LineElement:
    return LineElement(
        id=element_id,
        start=Point(x=round(start.x, 4), y=round(start.y, 4)),
        end=Point(x=round(end.x, 4), y=round(end.y, 4)),
        style=Style(
            stroke=PURE_BLACK,
            stroke_width=stroke_width,
            dash=list(dash) if dash else [],
        ),
        metadata={"annotation_role": role},
    )


def _frame_poly(
    element_id: str,
    points: Sequence[Point],
    *,
    closed: bool = True,
    stroke_width: float = STROKE_SECONDARY,
    fill: str = "none",
    dash: list[float] | None = None,
    role: str = "engineering_frame",
) -> PolylineElement:
    return PolylineElement(
        id=element_id,
        points=[Point(x=round(p.x, 4), y=round(p.y, 4)) for p in points],
        closed=closed,
        style=Style(
            stroke=PURE_BLACK,
            fill=fill,
            stroke_width=stroke_width,
            dash=list(dash) if dash else [],
        ),
        metadata={"annotation_role": role},
    )


def _frame_text(
    element_id: str,
    text: str,
    position: Point,
    *,
    font_size: float = 10.0,
    anchor: Literal["start", "middle", "end"] = "start",
    rotation: float | None = None,
    font_weight: str | int | None = None,
    role: str = "engineering_text",
) -> TextElement:
    meta: dict[str, Any] = {
        "annotation_role": role,
        "keep_duplicate": True,
    }
    if rotation is not None:
        meta["rotation"] = float(rotation)
    if font_weight is not None:
        meta["font_weight"] = str(font_weight)
    return TextElement(
        id=element_id,
        position=Point(x=round(position.x, 4), y=round(position.y, 4)),
        text=text,
        font_size=font_size,
        anchor=anchor,
        style=Style(stroke=PURE_BLACK),
        metadata=meta,
    )


def _fit_single_line(
    text: str,
    font_size: float,
    max_width: float,
    *,
    min_font_size: float = 7.0,
) -> tuple[str, float]:
    clean = _one_line(text)[:512]
    if not clean:
        return "", font_size
    fs = font_size
    while fs > min_font_size and _width(clean, fs) > max_width:
        fs = round(max(min_font_size, fs - 0.5), 2)
    if _width(clean, fs) <= max_width:
        return clean, fs
    low = 1
    high = len(clean)
    best = 1
    while low <= high:
        mid = (low + high) // 2
        if _width(clean[:mid] + "…", fs) <= max_width:
            best = mid
            low = mid + 1
        else:
            high = mid - 1
    trimmed = clean[:best]
    return (trimmed + "…" if len(trimmed) < len(clean) else trimmed), fs


def _revision_rows_for_frame(
    metadata: Mapping[str, str],
    revisions: Sequence[Mapping[str, str]] | None,
) -> list[dict[str, str]]:
    if revisions:
        rows: list[dict[str, str]] = []
        for item in revisions:
            rows.append(
                {
                    "rev": str(item.get("rev", item.get("revision", ""))).strip(),
                    "date": str(item.get("date", "")).strip(),
                    "status": str(item.get("status", "")).strip(),
                    "qc": str(item.get("qc", item.get("qc_review", ""))).strip(),
                    "description": str(
                        item.get("description", item.get("note", ""))
                    ).strip(),
                    "approved_by": str(item.get("approved_by", "")).strip(),
                }
            )
        return rows
    rev_code = str(metadata.get("revision", "")).strip()
    approved_val = str(metadata.get("approved_by", "")).strip()
    first_row = {
        "rev": rev_code,
        "date": str(metadata.get("drawing_date", "")).strip(),
        "status": str(metadata.get("status", "PRE" if rev_code else "")).strip(),
        "qc": str(metadata.get("qc_review", "")).strip(),
        "description": str(
            metadata.get("revision_note", "首次出版" if rev_code else "")
        ).strip(),
        "approved_by": approved_val,
    }
    blank_row = {
        "rev": "",
        "date": "",
        "status": "",
        "qc": "",
        "description": "",
        "approved_by": "",
    }
    return [first_row, blank_row]


def _dttn_general_notes_layout(
    general_notes: Sequence[str] | None,
    *,
    max_width: float,
    font_size: float = 9.5,
) -> list[str]:
    if not general_notes:
        return []
    lines: list[str] = ["技术说明："]
    for idx, raw_note in enumerate(general_notes, 1):
        cleaned = _sanitize_engineering_text(_one_line(raw_note))
        if not cleaned:
            continue
        prefix = f"{idx}. " if not _NUMBERED_PREFIX_RE.match(cleaned) else ""
        wrapped = wrap_annotation_lines(f"{prefix}{cleaned}", font_size, max_width)
        lines.extend(wrapped)
    return lines if len(lines) > 1 else []


def dttn_right_stack_top_y(
    paper_size: str,
    *,
    title_block: Mapping[str, str] | None = None,
    revisions: Sequence[Mapping[str, str]] | None = None,
    general_notes: Sequence[str] | None = None,
) -> float:
    """Return the top Y coordinate of the bottom-right DTTN title block + revision + notes stack."""

    geom = dttn_frame_geometry(paper_size)
    meta = title_block or {}
    rev_rows = _revision_rows_for_frame(meta, revisions)
    rev_total_h = (1 + len(rev_rows)) * REV_ROW_HEIGHT
    top_y = geom.inner_bottom - TITLE_BLOCK_HEIGHT - rev_total_h
    note_lines = _dttn_general_notes_layout(
        general_notes, max_width=TITLE_BLOCK_WIDTH - 16.0, font_size=9.5
    )
    if note_lines:
        notes_h = len(note_lines) * 16.5 + 16.0
        top_y -= notes_h
    return round(top_y, 3)


def _ellipse_orbit_points(
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    angle_deg: float,
    *,
    steps: int = 24,
) -> list[Point]:
    rad = angle_deg * pi / 180.0
    ca, sa = cos(rad), sin(rad)
    pts: list[Point] = []
    for i in range(steps):
        theta = 2.0 * pi * i / steps
        lx = rx * cos(theta)
        ly = ry * sin(theta)
        pts.append(
            Point(
                x=round(cx + lx * ca - ly * sa, 4),
                y=round(cy + lx * sa + ly * ca, 4),
            )
        )
    return pts


def _dttn_emblem_operations(prefix: str, cx: float, cy: float) -> list[Operation]:
    """Crisp pure-black vector double-ring & elliptical-orbit DTTN/SPIC nuclear emblem."""

    ops: list[Operation] = [
        AddElementOperation(
            element=CircleElement(
                id=f"{prefix}_emblem_outer",
                center=Point(x=round(cx, 4), y=round(cy, 4)),
                radius=15.0,
                style=Style(stroke=PURE_BLACK, fill="none", stroke_width=STROKE_PRIMARY_PIPE),
                metadata={"annotation_role": "engineering_frame"},
            )
        ),
        AddElementOperation(
            element=CircleElement(
                id=f"{prefix}_emblem_inner_ring",
                center=Point(x=round(cx, 4), y=round(cy, 4)),
                radius=11.6,
                style=Style(stroke=PURE_BLACK, fill="none", stroke_width=STROKE_FINE),
                metadata={"annotation_role": "engineering_frame"},
            )
        ),
        AddElementOperation(
            element=CircleElement(
                id=f"{prefix}_emblem_core",
                center=Point(x=round(cx, 4), y=round(cy, 4)),
                radius=3.4,
                style=Style(stroke=PURE_BLACK, fill=PURE_BLACK, stroke_width=STROKE_THIN_FRAME),
                metadata={"annotation_role": "engineering_frame"},
            )
        ),
        AddElementOperation(
            element=_frame_poly(
                f"{prefix}_emblem_orbit_h",
                _ellipse_orbit_points(cx, cy, 13.4, 4.8, -32.0),
                closed=True,
                stroke_width=STROKE_THIN_FRAME,
            )
        ),
        AddElementOperation(
            element=_frame_poly(
                f"{prefix}_emblem_orbit_v",
                _ellipse_orbit_points(cx, cy, 13.4, 4.8, 32.0),
                closed=True,
                stroke_width=STROKE_THIN_FRAME,
            )
        ),
    ]
    return ops


def engineering_frame(
    paper_size: str,
    *,
    drawing_name: str,
    title_block: Mapping[str, str] | None = None,
    revisions: Sequence[Mapping[str, str]] | None = None,
    general_notes: Sequence[str] | None = None,
) -> list[Operation]:
    """Build a DTTN standard engineering frame (A0..A4), reverse zones, counter-signature
    bar, 5-layer closed title block, upward-growing revision table, and anchored notes.

    All formal signature fields stay strictly blank unless explicitly supplied by a
    governed human approval record (Charter P0-10).
    """

    geom = dttn_frame_geometry(paper_size)
    metadata = dict(title_block or {})
    operations: list[Operation] = []

    # 1. Outer thin frame (0.95 px / 0.25 mm) + Inner thick frame (2.83 px / 0.75 mm)
    ox1, oy1, ox2, oy2 = geom.outer_left, geom.outer_top, geom.outer_right, geom.outer_bottom
    ix1, iy1, ix2, iy2 = geom.inner_left, geom.inner_top, geom.inner_right, geom.inner_bottom

    for name, start, end in (
        ("top", Point(x=ox1, y=oy1), Point(x=ox2, y=oy1)),
        ("right", Point(x=ox2, y=oy1), Point(x=ox2, y=oy2)),
        ("bottom", Point(x=ox1, y=oy2), Point(x=ox2, y=oy2)),
        ("left", Point(x=ox1, y=oy1), Point(x=ox1, y=oy2)),
    ):
        operations.append(
            AddElementOperation(
                element=_frame_line(f"frame_{name}", start, end, stroke_width=STROKE_THIN_FRAME)
            )
        )

    for name, start, end in (
        ("inner_top", Point(x=ix1, y=iy1), Point(x=ix2, y=iy1)),
        ("inner_right", Point(x=ix2, y=iy1), Point(x=ix2, y=iy2)),
        ("inner_bottom", Point(x=ix1, y=iy2), Point(x=ix2, y=iy2)),
        ("inner_left", Point(x=ix1, y=iy1), Point(x=ix1, y=iy2)),
    ):
        operations.append(
            AddElementOperation(
                element=_frame_line(f"frame_{name}", start, end, stroke_width=STROKE_INNER_FRAME)
            )
        )

    # Left outer 5 mm zone-strip divider on zoned sheets
    if geom.zones is not None:
        operations.append(
            AddElementOperation(
                element=_frame_line(
                    "frame_left_zone_divider",
                    Point(x=geom.left_zone_x2, y=oy1),
                    Point(x=geom.left_zone_x2, y=oy2),
                    stroke_width=STROKE_THIN_FRAME,
                )
            )
        )

    # 2. Four-side midpoint solid black centering triangles pointing inward (对中标)
    if geom.zones is not None:
        mid_x = (ix1 + ix2) / 2
        mid_y = (iy1 + iy2) / 2
        tri_half = 5.5
        top_depth = min(11.0, max(6.0, (iy1 - oy1) * 0.62))
        bot_depth = min(11.0, max(6.0, (oy2 - iy2) * 0.62))
        left_depth = min(11.0, max(6.0, (ix1 - geom.left_zone_x2) * 0.35))
        right_depth = min(11.0, max(6.0, (ox2 - ix2) * 0.62))
        for side, pts in (
            (
                "top",
                [
                    Point(x=mid_x - tri_half, y=iy1 - top_depth),
                    Point(x=mid_x + tri_half, y=iy1 - top_depth),
                    Point(x=mid_x, y=iy1),
                ],
            ),
            (
                "bottom",
                [
                    Point(x=mid_x - tri_half, y=iy2 + bot_depth),
                    Point(x=mid_x + tri_half, y=iy2 + bot_depth),
                    Point(x=mid_x, y=iy2),
                ],
            ),
            (
                "left",
                [
                    Point(x=ix1 - left_depth, y=mid_y - tri_half),
                    Point(x=ix1 - left_depth, y=mid_y + tri_half),
                    Point(x=ix1, y=mid_y),
                ],
            ),
            (
                "right",
                [
                    Point(x=ix2 + right_depth, y=mid_y - tri_half),
                    Point(x=ix2 + right_depth, y=mid_y + tri_half),
                    Point(x=ix2, y=mid_y),
                ],
            ),
        ):
            operations.append(
                AddElementOperation(
                    element=_frame_poly(
                        f"center_mark_{side}",
                        pts,
                        closed=True,
                        stroke_width=STROKE_THIN_FRAME,
                        fill=PURE_BLACK,
                    )
                )
            )
    else:
        # A4 portrait binding strip dual bullseye punching/alignment targets (双十字对中靶标)
        punch_x = (ox1 + ix1) / 2
        for idx, punch_y in enumerate((geom.height * 0.37, geom.height * 0.63), 1):
            operations.append(
                AddElementOperation(
                    element=CircleElement(
                        id=f"a4_target_circle_{idx}",
                        center=Point(x=round(punch_x, 4), y=round(punch_y, 4)),
                        radius=10.5,
                        style=Style(stroke=PURE_BLACK, fill="none", stroke_width=STROKE_THIN_FRAME),
                        metadata={"annotation_role": "engineering_frame"},
                    )
                )
            )
            operations.append(
                AddElementOperation(
                    element=_frame_line(
                        f"a4_target_cross_h_{idx}",
                        Point(x=punch_x - 16.5, y=punch_y),
                        Point(x=punch_x + 16.5, y=punch_y),
                        stroke_width=STROKE_THIN_FRAME,
                    )
                )
            )
            operations.append(
                AddElementOperation(
                    element=_frame_line(
                        f"a4_target_cross_v_{idx}",
                        Point(x=punch_x, y=punch_y - 16.5),
                        Point(x=punch_x, y=punch_y + 16.5),
                        stroke_width=STROKE_THIN_FRAME,
                    )
                )
            )

    # 3. Reverse coordinate zone ring (1 -> N right-to-left; A -> M bottom-to-top skipping I)
    if geom.zones is not None:
        cols, rows = geom.zones
        zone_fs = 16.0  # 4.25 mm standard zone glyph height
        inner_w = ix2 - ix1
        inner_h = iy2 - iy1

        # Exact vertical centering in top/bottom zone bands while keeping text_bounds strictly inside [0, H]
        top_mid_y = (oy1 + iy1) / 2
        top_text_y = max(zone_fs + 0.2, min(iy1 - 2.6, top_mid_y + zone_fs * 0.35))
        bot_mid_y = (iy2 + oy2) / 2
        bot_text_y = min(geom.height - zone_fs * 0.32, max(iy2 + zone_fs - 2.1, bot_mid_y + zone_fs * 0.40))

        for col_num in range(1, cols + 1):
            col_right = ix2 - (col_num - 1) * (inner_w / cols)
            col_left = ix2 - col_num * (inner_w / cols)
            cx = (col_left + col_right) / 2
            # Shift slightly away from the exact center mark triangle if cols is even and near midpoint
            operations.append(
                AddElementOperation(
                    element=_frame_text(
                        f"zone_col_top_{col_num}",
                        str(col_num),
                        Point(x=cx, y=top_text_y),
                        font_size=zone_fs,
                        anchor="middle",
                    )
                )
            )
            operations.append(
                AddElementOperation(
                    element=_frame_text(
                        f"zone_col_bottom_{col_num}",
                        str(col_num),
                        Point(x=cx, y=bot_text_y),
                        font_size=zone_fs,
                        anchor="middle",
                    )
                )
            )
            if col_num < cols:
                operations.append(
                    AddElementOperation(
                        element=_frame_line(
                            f"zone_line_col_{col_num}_top",
                            Point(x=col_left, y=oy1),
                            Point(x=col_left, y=iy1),
                            stroke_width=STROKE_THIN_FRAME,
                        )
                    )
                )
                operations.append(
                    AddElementOperation(
                        element=_frame_line(
                            f"zone_line_col_{col_num}_bottom",
                            Point(x=col_left, y=iy2),
                            Point(x=col_left, y=oy2),
                            stroke_width=STROKE_THIN_FRAME,
                        )
                    )
                )

        left_text_x = (geom.left_zone_x1 + geom.left_zone_x2) / 2
        right_text_x = (ix2 + ox2) / 2
        for row_idx in range(rows):
            letter = ZONE_LETTERS[row_idx]
            row_bottom = iy2 - row_idx * (inner_h / rows)
            row_top = iy2 - (row_idx + 1) * (inner_h / rows)
            ry = (row_top + row_bottom) / 2 + zone_fs * 0.35
            operations.append(
                AddElementOperation(
                    element=_frame_text(
                        f"zone_row_left_{letter}",
                        letter,
                        Point(x=left_text_x, y=ry),
                        font_size=zone_fs,
                        anchor="middle",
                    )
                )
            )
            operations.append(
                AddElementOperation(
                    element=_frame_text(
                        f"zone_row_right_{letter}",
                        letter,
                        Point(x=right_text_x, y=ry),
                        font_size=zone_fs,
                        anchor="middle",
                    )
                )
            )
            if row_idx > 0:
                operations.append(
                    AddElementOperation(
                        element=_frame_line(
                            f"zone_line_row_{letter}_left",
                            Point(x=geom.left_zone_x1, y=row_bottom),
                            Point(x=geom.left_zone_x2, y=row_bottom),
                            stroke_width=STROKE_THIN_FRAME,
                        )
                    )
                )
                operations.append(
                    AddElementOperation(
                        element=_frame_line(
                            f"zone_line_row_{letter}_right",
                            Point(x=ix2, y=row_bottom),
                            Point(x=ox2, y=row_bottom),
                            stroke_width=STROKE_THIN_FRAME,
                        )
                    )
                )

    # 4. Left Rotated -90 deg Counter-Signature Bar (20 × 301 mm = 75.6 × 1137.6 px on A0/A1/A2)
    if geom.has_counter_signature:
        cs_x2 = ix1
        cs_x1 = round(ix1 - COUNTER_SIG_W_PX, 3)  # 18.9 px
        cs_y1 = iy1
        cs_y2 = round(iy1 + COUNTER_SIG_H_PX, 3)
        cs_split_x = round(cs_x1 + 8.0 * MM_TO_PX, 3)  # 8 mm header col + 12 mm blank signature col
        operations.extend(
            [
                AddElementOperation(
                    element=_frame_line(
                        "countersig_top",
                        Point(x=cs_x1, y=cs_y1),
                        Point(x=cs_x2, y=cs_y1),
                        stroke_width=STROKE_THIN_FRAME,
                    )
                ),
                AddElementOperation(
                    element=_frame_line(
                        "countersig_bottom",
                        Point(x=cs_x1, y=cs_y2),
                        Point(x=cs_x2, y=cs_y2),
                        stroke_width=STROKE_THIN_FRAME,
                    )
                ),
                AddElementOperation(
                    element=_frame_line(
                        "countersig_left",
                        Point(x=cs_x1, y=cs_y1),
                        Point(x=cs_x1, y=cs_y2),
                        stroke_width=STROKE_THIN_FRAME,
                    )
                ),
                AddElementOperation(
                    element=_frame_line(
                        "countersig_mid_v",
                        Point(x=cs_split_x, y=cs_y1),
                        Point(x=cs_split_x, y=cs_y2),
                        stroke_width=STROKE_THIN_FRAME,
                    )
                ),
            ]
        )
        group_h = COUNTER_SIG_H_PX / 3.0
        cell_specs = (("专业/工种", 0.42), ("签字", 0.30), ("日期", 0.28))
        cs_fs = 10.0
        # anchor="start" with rotation=-90 deg around (px, py) places visual caps in [px - fs, px]
        # and centers text vertically when py = cell_mid_y + text_w / 2, while keeping unrotated
        # text_bounds in [px, px + text_w] <= 86 < ix1 (94.5).
        cs_text_x = round((cs_x1 + cs_split_x) / 2 + cs_fs * 0.36, 3)
        cursor_y = cs_y1
        for grp in range(1, 4):
            for cell_idx, (cell_label, ratio) in enumerate(cell_specs):
                next_y = (
                    cs_y1 + grp * group_h
                    if cell_idx == len(cell_specs) - 1
                    else cursor_y + group_h * ratio
                )
                cell_mid_y = (cursor_y + next_y) / 2
                lbl_w = _width(cell_label, cs_fs)
                operations.append(
                    AddElementOperation(
                        element=_frame_text(
                            f"countersig_g{grp}_{cell_idx}",
                            cell_label,
                            Point(x=cs_text_x, y=cell_mid_y + lbl_w / 2),
                            font_size=cs_fs,
                            anchor="start",
                            rotation=-90.0,
                        )
                    )
                )
                if not (grp == 3 and cell_idx == len(cell_specs) - 1):
                    operations.append(
                        AddElementOperation(
                            element=_frame_line(
                                f"countersig_div_g{grp}_{cell_idx}",
                                Point(x=cs_x1, y=next_y),
                                Point(x=cs_x2, y=next_y),
                                stroke_width=STROKE_THIN_FRAME,
                            )
                        )
                    )
                cursor_y = next_y

    # 5. Bottom-Right 180 × 76 mm (680.32 × 287.24 px) 5-Layer Closed DTTN Title Block
    tb_x2 = ix2
    tb_x1 = round(ix2 - TITLE_BLOCK_WIDTH, 3)
    tb_y2 = iy2
    tb_y1 = round(iy2 - TITLE_BLOCK_HEIGHT, 3)

    h_top = round(9.0 * MM_TO_PX, 3)      # 34.016 px (Project full name)
    h_brand = round(13.0 * MM_TO_PX, 3)   # 49.134 px (SPIC | DTTN emblem & brand)
    h_index = round(9.0 * MM_TO_PX, 3)    # 34.016 px (工程号 | 子项号 | 专业 | 阶段 | 图纸编号)
    h_main = round(36.0 * MM_TO_PX, 3)    # 136.063 px (4 × 9 mm signature + title + sheet info)

    y_l5_top = tb_y1
    y_l4_brand = round(y_l5_top + h_top, 3)
    y_l3_index = round(y_l4_brand + h_brand, 3)
    y_l2_main = round(y_l3_index + h_index, 3)
    y_l1_ip = round(y_l2_main + h_main, 3)

    # Outer boundary of title block + 4 full-width horizontal layer dividers (all closed 1.32 px)
    for lid, sx, sy, ex, ey in (
        ("title_block_top", tb_x1, tb_y1, tb_x2, tb_y1),
        ("title_block_left", tb_x1, tb_y1, tb_x1, tb_y2),
        ("title_block_right", tb_x2, tb_y1, tb_x2, tb_y2),
        ("title_block_bottom", tb_x1, tb_y2, tb_x2, tb_y2),
        ("tb_div_brand", tb_x1, y_l4_brand, tb_x2, y_l4_brand),
        ("tb_div_index", tb_x1, y_l3_index, tb_x2, y_l3_index),
        ("tb_div_main", tb_x1, y_l2_main, tb_x2, y_l2_main),
        ("tb_div_ip", tb_x1, y_l1_ip, tb_x2, y_l1_ip),
    ):
        operations.append(
            AddElementOperation(
                element=_frame_line(
                    lid,
                    Point(x=sx, y=sy),
                    Point(x=ex, y=ey),
                    stroke_width=STROKE_SECONDARY,
                )
            )
        )

    # Layer 5 (Top 9 mm): Project Full Name Banner
    project_name = str(metadata.get("project_name", "")).strip()
    if project_name:
        proj_txt, proj_fs = _fit_single_line(project_name, 13.5, TITLE_BLOCK_WIDTH - 28.0)
        operations.append(
            AddElementOperation(
                element=_frame_text(
                    "title_project",
                    proj_txt,
                    Point(x=(tb_x1 + tb_x2) / 2, y=(y_l5_top + y_l4_brand) / 2 + proj_fs * 0.34),
                    font_size=proj_fs,
                    anchor="middle",
                    font_weight="600",
                )
            )
        )

    # Layer 4 (13 mm): Vector Emblem + 国家电投 SPIC | 电投钍能 DTTN (sculpted weight contrast & optical balance)
    brand_split_x = round(tb_x1 + 80.0 * MM_TO_PX, 3)
    brand_mid_y = (y_l4_brand + y_l3_index) / 2
    operations.append(
        AddElementOperation(
            element=_frame_line(
                "tb_brand_split",
                Point(x=brand_split_x, y=y_l4_brand),
                Point(x=brand_split_x, y=y_l3_index),
                stroke_width=STROKE_SECONDARY,
            )
        )
    )
    grp_fs = 14.2
    grp_w = _width(DTTN_GROUP_BRAND, grp_fs)
    unit_total_w = 30.0 + 11.0 + grp_w
    unit_left = tb_x1 + max(14.0, ((brand_split_x - tb_x1) - unit_total_w) / 2)
    emblem_cx = unit_left + 15.0
    operations.extend(_dttn_emblem_operations("tb", emblem_cx, brand_mid_y))
    operations.append(
        AddElementOperation(
            element=_frame_text(
                "tb_brand_group",
                DTTN_GROUP_BRAND,
                Point(x=emblem_cx + 26.0, y=brand_mid_y + grp_fs * 0.34),
                font_size=grp_fs,
                anchor="start",
                font_weight="600",
            )
        )
    )
    inst_fs = 16.8
    operations.append(
        AddElementOperation(
            element=_frame_text(
                "tb_brand_institute",
                DTTN_INSTITUTE_BRAND,
                Point(x=(brand_split_x + tb_x2) / 2, y=brand_mid_y + inst_fs * 0.34),
                font_size=inst_fs,
                anchor="middle",
                font_weight="700",
            )
        )
    )

    # Layer 3 (9 mm): 工程号 | 子项号 | 专业 | 阶段 | 图纸编号 (34 + 31 + 34 + 26 + 55 = 180 mm)
    drawing_number = str(metadata.get("drawing_number", "")).strip()
    project_code = str(metadata.get("project_code", "")).strip()
    sub_item_code = str(metadata.get("sub_item_code", "")).strip()
    specialty = str(metadata.get("specialty", "工艺/仪表")).strip()
    stage = str(metadata.get("stage", "初步")).strip()
    index_cells = (
        ("index_project_code", "工程号", project_code, 34.0),
        ("index_sub_item", "子项号", sub_item_code, 31.0),
        ("index_specialty", "专业", specialty, 34.0),
        ("index_stage", "阶段", stage, 26.0),
        ("title_number", "图纸编号", drawing_number, 55.0),
    )
    idx_x = tb_x1
    idx_mid_y = (y_l3_index + y_l2_main) / 2
    for cell_i, (cid, hdr, val, w_mm) in enumerate(index_cells):
        cell_w = round(w_mm * MM_TO_PX, 3)
        next_x = tb_x2 if cell_i == len(index_cells) - 1 else round(idx_x + cell_w, 3)
        if cell_i < len(index_cells) - 1:
            operations.append(
                AddElementOperation(
                    element=_frame_line(
                        f"tb_{cid}_div",
                        Point(x=next_x, y=y_l3_index),
                        Point(x=next_x, y=y_l2_main),
                        stroke_width=STROKE_SECONDARY,
                    )
                )
            )
        hdr_fs = 8.5
        operations.append(
            AddElementOperation(
                element=_frame_text(
                    f"tb_{cid}_hdr",
                    hdr,
                    Point(x=idx_x + 5.0, y=idx_mid_y + hdr_fs * 0.35),
                    font_size=hdr_fs,
                    anchor="start",
                )
            )
        )
        if val:
            hdr_end = idx_x + 5.0 + _width(hdr, hdr_fs) + 7.0
            avail_val_w = max(24.0, (next_x - 5.0) - hdr_end)
            fitted_val, val_fs = _fit_single_line(val, 9.0, avail_val_w)
            operations.append(
                AddElementOperation(
                    element=_frame_text(
                        f"tb_{cid}_val",
                        fitted_val,
                        Point(x=next_x - 5.0, y=idx_mid_y + val_fs * 0.35),
                        font_size=val_fs,
                        anchor="end",
                    )
                )
            )
        idx_x = next_x

    # Layer 2 (Main 36 mm = 4 × 9 mm): Left 65 mm signature grid + Center 80 mm title + Right 35 mm sheet grid
    sig_x2 = round(tb_x1 + 65.0 * MM_TO_PX, 3)
    title_x2 = round(sig_x2 + 80.0 * MM_TO_PX, 3)
    for vid, vx in (("tb_main_v_sig", sig_x2), ("tb_main_v_title", title_x2)):
        operations.append(
            AddElementOperation(
                element=_frame_line(
                    vid,
                    Point(x=vx, y=y_l2_main),
                    Point(x=vx, y=y_l1_ip),
                    stroke_width=STROKE_SECONDARY,
                )
            )
        )

    # Left 65 mm signature grid: Role (19 mm) | Signature (26 mm) | Date (20 mm), 4 rows × 9 mm
    sig_col1_x = round(tb_x1 + 19.0 * MM_TO_PX, 3)
    sig_col2_x = round(sig_col1_x + 26.0 * MM_TO_PX, 3)
    for vid, vx in (("tb_sig_v1", sig_col1_x), ("tb_sig_v2", sig_col2_x)):
        operations.append(
            AddElementOperation(
                element=_frame_line(
                    vid,
                    Point(x=vx, y=y_l2_main),
                    Point(x=vx, y=y_l1_ip),
                    stroke_width=STROKE_SECONDARY,
                )
            )
        )
    sig_rows = (
        ("approved", "审定", str(metadata.get("approved_by", "")).strip(), str(metadata.get("approved_date", "")).strip()),
        ("reviewed", "审核", str(metadata.get("reviewed_by", "")).strip(), str(metadata.get("reviewed_date", "")).strip()),
        ("checked", "校核", str(metadata.get("checked_by", "")).strip(), str(metadata.get("checked_date", "")).strip()),
        ("prepared", "设计", str(metadata.get("prepared_by", metadata.get("designed_by", ""))).strip(), str(metadata.get("prepared_date", "")).strip()),
    )
    main_row_h = h_main / 4.0
    for r_i, (r_key, r_label, r_person, r_date) in enumerate(sig_rows):
        ry1 = y_l2_main + r_i * main_row_h
        ry2 = y_l1_ip if r_i == 3 else y_l2_main + (r_i + 1) * main_row_h
        rmid = (ry1 + ry2) / 2
        if r_i < 3:
            operations.append(
                AddElementOperation(
                    element=_frame_line(
                        f"tb_sig_h_{r_i}",
                        Point(x=tb_x1, y=ry2),
                        Point(x=sig_x2, y=ry2),
                        stroke_width=STROKE_SECONDARY,
                    )
                )
            )
        operations.append(
            AddElementOperation(
                element=_frame_text(
                    f"title_{r_key}_hdr",
                    r_label,
                    Point(x=(tb_x1 + sig_col1_x) / 2, y=rmid + 9.5 * 0.35),
                    font_size=9.5,
                    anchor="middle",
                )
            )
        )
        if r_person:
            p_txt, p_fs = _fit_single_line(r_person, 9.5, (sig_col2_x - sig_col1_x) - 8.0)
            operations.append(
                AddElementOperation(
                    element=_frame_text(
                        f"title_{r_key}_val",
                        p_txt,
                        Point(x=(sig_col1_x + sig_col2_x) / 2, y=rmid + p_fs * 0.35),
                        font_size=p_fs,
                        anchor="middle",
                    )
                )
            )
        if r_date:
            d_txt, d_fs = _fit_single_line(r_date, 8.0, (sig_x2 - sig_col2_x) - 6.0)
            operations.append(
                AddElementOperation(
                    element=_frame_text(
                        f"title_{r_key}_date",
                        d_txt,
                        Point(x=(sig_col2_x + sig_x2) / 2, y=rmid + d_fs * 0.35),
                        font_size=d_fs,
                        anchor="middle",
                    )
                )
            )

    # Center 80 × 36 mm Drawing Title Spanning Cell (auto-wrapped & centered, one <text> per line)
    def _wrap_title_clean(raw_t: str, fs: float, max_w: float) -> list[str]:
        # Prefer clean semantic split before full-width parenthetical qualifiers (e.g. （P&ID...）)
        # so tokens like 'P&ID' or '300MWe' are never cleaved across line breaks.
        if "（" in raw_t and _width(raw_t, fs) > max_w:
            head, tail = raw_t.split("（", 1)
            tail = "（" + tail
            if head and _width(head, fs) <= max_w and _width(tail, fs) <= max_w:
                return [head, tail]
        safe_t = raw_t.replace("P&ID", "P\u00a0&\u00a0ID").replace("300 MWe", "300MWe")
        wrapped = [
            ln.replace("P\u00a0&\u00a0ID", "P&ID")
            for ln in wrap_annotation_lines(safe_t, fs, max_w)
        ]
        # Repair if 'P&' was still split from 'ID'
        for idx_l in range(len(wrapped) - 1):
            if wrapped[idx_l].endswith("P&") and wrapped[idx_l + 1].startswith("ID"):
                wrapped[idx_l] = wrapped[idx_l][:-2].rstrip("（(")
                prefix_p = "（P&ID" if "（" in raw_t and not wrapped[idx_l + 1].startswith("（") else "P&ID"
                wrapped[idx_l + 1] = prefix_p + wrapped[idx_l + 1][2:]
        return [ln for ln in wrapped if ln]

    clean_title = _one_line(drawing_name)
    title_max_w = (title_x2 - sig_x2) - 22.0
    title_fs = 14.5
    wrapped_title = _wrap_title_clean(clean_title, title_fs, title_max_w)
    if len(wrapped_title) >= 3:
        title_fs = 12.0
        wrapped_title = _wrap_title_clean(clean_title, title_fs, title_max_w)
    if len(wrapped_title) > 4:
        wrapped_title = wrapped_title[:4]
    line_step = title_fs * 1.68  # >= 4 px gap between lines so text_bounds.expanded(2) never overlaps
    total_block_h = title_fs + (len(wrapped_title) - 1) * line_step
    first_baseline = (y_l2_main + y_l1_ip) / 2 - total_block_h / 2 + title_fs * 0.85
    for t_idx, t_line in enumerate(wrapped_title):
        operations.append(
            AddElementOperation(
                element=_frame_text(
                    "title_name" if t_idx == 0 else f"title_name_{t_idx}",
                    t_line,
                    Point(x=(sig_x2 + title_x2) / 2, y=first_baseline + t_idx * line_step),
                    font_size=title_fs,
                    anchor="middle",
                    font_weight="700",
                )
            )
        )

    # Right 35 mm Sheet Grid: 4 rows × 9 mm (第x张共y张 | 比例 | 图幅 | 密级)
    meta_split_x = round(title_x2 + 15.0 * MM_TO_PX, 3)
    sheet_no = str(metadata.get("sheet_number", "1")).strip() or "1"
    sheet_total = str(metadata.get("sheet_total", "1")).strip() or "1"
    scale_val = str(metadata.get("scale", "N/A")).strip() or "N/A"
    conf_val = str(metadata.get("confidentiality", "无")).strip() or "无"

    for r_i in range(3):
        ry_div = y_l2_main + (r_i + 1) * main_row_h
        operations.append(
            AddElementOperation(
                element=_frame_line(
                    f"tb_meta_h_{r_i}",
                    Point(x=title_x2, y=ry_div),
                    Point(x=tb_x2, y=ry_div),
                    stroke_width=STROKE_SECONDARY,
                )
            )
        )
    # Vertical split only on rows 2..4 (比例 / 图幅 / 密级)
    operations.append(
        AddElementOperation(
            element=_frame_line(
                "tb_meta_v",
                Point(x=meta_split_x, y=y_l2_main + main_row_h),
                Point(x=meta_split_x, y=y_l1_ip),
                stroke_width=STROKE_SECONDARY,
            )
        )
    )
    row0_mid = y_l2_main + main_row_h * 0.5
    operations.append(
        AddElementOperation(
            element=_frame_text(
                "tb_sheet_page",
                f"第 {sheet_no} 张 共 {sheet_total} 张",
                Point(x=(title_x2 + tb_x2) / 2, y=row0_mid + 9.0 * 0.35),
                font_size=9.0,
                anchor="middle",
            )
        )
    )
    right_rows = (
        ("scale", "比例", scale_val),
        ("paper_size", "图幅", paper_size),
        ("confidentiality", "密级", conf_val),
    )
    for r_offset, (m_key, m_hdr, m_val) in enumerate(right_rows, start=1):
        rmid = y_l2_main + (r_offset + 0.5) * main_row_h
        operations.append(
            AddElementOperation(
                element=_frame_text(
                    f"tb_{m_key}_hdr",
                    m_hdr,
                    Point(x=(title_x2 + meta_split_x) / 2, y=rmid + 9.0 * 0.35),
                    font_size=9.0,
                    anchor="middle",
                )
            )
        )
        operations.append(
            AddElementOperation(
                element=_frame_text(
                    f"tb_{m_key}_val",
                    m_val,
                    Point(x=(meta_split_x + tb_x2) / 2, y=rmid + 9.5 * 0.35),
                    font_size=9.5,
                    anchor="middle",
                )
            )
        )

    # Layer 1 (Bottom 9 mm): DTTN Bilingual IP Declaration Banner (optically centered 2 lines with >=6.5px zone clearance)
    operations.append(
        AddElementOperation(
            element=_frame_text(
                "tb_ip_cn",
                DTTN_IP_DECLARATION_CN,
                Point(x=(tb_x1 + tb_x2) / 2, y=tb_y2 - 22.4),
                font_size=7.5,
                anchor="middle",
            )
        )
    )
    operations.append(
        AddElementOperation(
            element=_frame_text(
                "tb_ip_en",
                DTTN_IP_DECLARATION_EN,
                Point(x=(tb_x1 + tb_x2) / 2, y=tb_y2 - 8.8),
                font_size=6.5,
                anchor="middle",
            )
        )
    )

    # 6. Upward-Growing 6-Column Revision Table (12:22:17:28:72:29 = 180 mm, 9 mm/row)
    rev_rows = _revision_rows_for_frame(metadata, revisions)
    total_rev_rows = 1 + len(rev_rows)
    rev_top_y = round(tb_y1 - total_rev_rows * REV_ROW_HEIGHT, 3)

    rev_col_xs = [tb_x1]
    acc_mm = 0.0
    for idx_c, w_mm in enumerate(REV_COL_RATIOS_MM):
        acc_mm += w_mm
        rev_col_xs.append(tb_x2 if idx_c == len(REV_COL_RATIOS_MM) - 1 else round(tb_x1 + acc_mm * MM_TO_PX, 3))

    for r_idx in range(total_rev_rows):
        ry = round(rev_top_y + r_idx * REV_ROW_HEIGHT, 3)
        operations.append(
            AddElementOperation(
                element=_frame_line(
                    f"rev_table_h_{r_idx}",
                    Point(x=tb_x1, y=ry),
                    Point(x=tb_x2, y=ry),
                    stroke_width=STROKE_SECONDARY,
                )
            )
        )
    for c_idx, cx_line in enumerate(rev_col_xs):
        operations.append(
            AddElementOperation(
                element=_frame_line(
                    f"rev_table_v_{c_idx}",
                    Point(x=cx_line, y=rev_top_y),
                    Point(x=cx_line, y=tb_y1),
                    stroke_width=STROKE_SECONDARY,
                )
            )
        )

    # Header row is at the bottom of the revision table (directly above tb_y1)
    hdr_mid_y = tb_y1 - REV_ROW_HEIGHT * 0.5
    rev_headers = ("版次", "日期", "状态", "QC审查", "修改说明", "批准")
    for c_idx, hdr_txt in enumerate(rev_headers):
        cx_mid = (rev_col_xs[c_idx] + rev_col_xs[c_idx + 1]) / 2
        operations.append(
            AddElementOperation(
                element=_frame_text(
                    f"rev_hdr_{c_idx}",
                    hdr_txt,
                    Point(x=cx_mid, y=hdr_mid_y + 9.0 * 0.35),
                    font_size=9.0,
                    anchor="middle",
                )
            )
        )

    # Data rows grow UPWARD above the header row (row 0 directly above header, row 1 above row 0...)
    rev_keys = ("rev", "date", "status", "qc", "description", "approved_by")
    for data_idx, row_dict in enumerate(rev_rows):
        row_bottom_y = tb_y1 - (data_idx + 1) * REV_ROW_HEIGHT
        row_mid_y = row_bottom_y - REV_ROW_HEIGHT * 0.5
        for c_idx, r_field in enumerate(rev_keys):
            raw_val = row_dict.get(r_field, "").strip()
            if not raw_val:
                continue
            col_w = rev_col_xs[c_idx + 1] - rev_col_xs[c_idx] - 8.0
            fitted, fs = _fit_single_line(raw_val, 8.8, max(16.0, col_w))
            operations.append(
                AddElementOperation(
                    element=_frame_text(
                        f"rev_cell_{data_idx}_{c_idx}",
                        fitted,
                        Point(
                            x=(rev_col_xs[c_idx] + rev_col_xs[c_idx + 1]) / 2,
                            y=row_mid_y + fs * 0.35,
                        ),
                        font_size=fs,
                        anchor="middle",
                    )
                )
            )

    # 7. Optional System-Level Technical Notes (注 1..N) Anchored Directly Above Revision Table (180 mm max width)
    note_lines = _dttn_general_notes_layout(
        general_notes, max_width=TITLE_BLOCK_WIDTH - 16.0, font_size=9.5
    )
    if note_lines:
        note_step = 16.5  # > 9.5*1.3 + 4.0 = 16.35 -> zero text_bounds.expanded(2) overlap
        bottom_note_y = rev_top_y - 12.0
        start_note_y = bottom_note_y - (len(note_lines) - 1) * note_step
        for n_idx, n_line in enumerate(note_lines):
            operations.append(
                AddElementOperation(
                    element=_frame_text(
                        f"dttn_general_note_{n_idx}",
                        n_line,
                        Point(x=tb_x1 + 6.0, y=start_note_y + n_idx * note_step),
                        font_size=9.5,
                        anchor="start",
                    )
                )
            )

    return operations


# --------------------------------------------------------------------------- #
# Framed DTTN Process Diagram Composition (Prose-Free, 5-Tier, GPS OPC)
# --------------------------------------------------------------------------- #


def _classify_connector_tier(
    edge: DiagramConnection,
    note: str,
    *,
    is_instrument: bool,
) -> tuple[Literal["primary", "secondary", "instrument"], Style, dict[str, Any]]:
    meta: dict[str, Any] = {"crossing_mode": "gap"}
    combined = f"{edge.tag} {edge.medium} {edge.nominal_diameter} {note}".strip()
    if is_instrument:
        meta["line_service_tier"] = "instrument"
        return "instrument", INSTRUMENT_LINE_STYLE, meta

    if _DOUBLE_WALLED_RE.search(combined):
        meta["double_walled"] = True
    if _HEAT_TRACED_RE.search(combined):
        meta["heat_traced"] = True

    lowered = combined.casefold()
    if any(kw in lowered for kw in _SECONDARY_KEYWORDS):
        meta["line_service_tier"] = "secondary"
        return "secondary", SECONDARY_PIPE_STYLE, meta

    meta["line_service_tier"] = "primary"
    return "primary", PRIMARY_PIPE_STYLE, meta


def _extract_engineering_line_tag(
    edge: DiagramConnection,
    note: str,
    index: int,
    *,
    tier: Literal["primary", "secondary", "instrument"],
) -> str:
    """Extract a concise CAD pipe tag (e.g. ``DN50 PL-A2G L-01``) without prose or hex leaks."""

    raw_tag = _sanitize_engineering_text(edge.tag.strip())
    raw_dn = _sanitize_engineering_text(edge.nominal_diameter.strip())
    clean_note = _sanitize_engineering_text(note)

    if tier == "instrument":
        if raw_tag and not _GENERIC_EDGE_ID_RE.match(raw_tag) and len(raw_tag) <= 18:
            return f"{raw_dn} {raw_tag}".strip() if raw_dn else raw_tag
        return ""

    tokens: list[str] = []
    if raw_dn:
        tokens.append(raw_dn.upper().replace(" ", ""))
    else:
        dn_match = _DN_RE.search(f"{raw_tag} {clean_note}")
        if dn_match:
            tokens.append(dn_match.group(1).upper().replace(" ", ""))

    if raw_tag and not _GENERIC_EDGE_ID_RE.match(raw_tag):
        # Keep only compact alphanumeric/hyphen engineering tokens, never long Chinese sentences
        ascii_parts = _ASCII_TOKEN_RE.findall(raw_tag)
        if ascii_parts:
            for part in ascii_parts[:2]:
                if part.upper() not in {t.upper() for t in tokens}:
                    tokens.append(part.upper())
        elif len(raw_tag) <= 14:
            tokens.append(raw_tag)

    for match in _LINE_CODE_RE.finditer(clean_note):
        code = match.group(1).upper()
        if code not in {t.upper() for t in tokens} and len(tokens) < 3:
            tokens.append(code)

    ref_code = f"L-{index:02d}"
    has_line_id = any(any(ch.isdigit() for ch in tok) and not tok.startswith("DN") for tok in tokens)
    if not has_line_id:
        tokens.append(ref_code)

    label = " ".join(tokens[:3]).strip()
    return label[:26] if label else ref_code


def _rect_distance(left: Rect, right: Rect) -> float:
    dx = max(0.0, left.x1 - right.x2, right.x1 - left.x2)
    dy = max(0.0, left.y1 - right.y2, right.y1 - left.y2)
    return hypot(dx, dy)


def _nearest_point_on_rect(rect: Rect, target: Point) -> Point:
    return Point(
        x=round(min(max(target.x, rect.x1), rect.x2), 4),
        y=round(min(max(target.y, rect.y1), rect.y2), 4),
    )


def _resolve_opc_gps_lines(
    *,
    paper_size: str,
    direction: str,
    destination: str,
    opc_center: Point,
    drawing_number: str,
) -> tuple[str, str]:
    clean_dest = _sanitize_engineering_text(destination)
    explicit = _EXPLICIT_GPS_RE.search(clean_dest)
    if explicit:
        sheet_code, zone_code = explicit.group(1), explicit.group(2)
        short_dest = _EXPLICIT_GPS_RE.sub("", clean_dest).strip(" -_/·,，")
    else:
        zone_code = dttn_zone_for_point(paper_size, opc_center.x, opc_center.y)
        hint = _SHEET_NUM_HINT_RE.search(clean_dest)
        if hint:
            digits = next(g for g in hint.groups() if g is not None)
            sheet_code = f"{int(digits):03d}"
            short_dest = _SHEET_NUM_HINT_RE.sub("", clean_dest).strip(" -_/·,，")
        else:
            tail_match = _TAIL_DIGITS_RE.search(drawing_number.strip())
            if tail_match:
                curr_num = int(tail_match.group(1))
                peer_num = (
                    max(1, curr_num - 1)
                    if direction == "in" and curr_num > 1
                    else (curr_num + 1 if direction == "out" else curr_num)
                )
                sheet_code = f"{peer_num:03d}"
            else:
                sheet_code = "001" if direction == "in" else "002"
            short_dest = clean_dest

    if not short_dest:
        short_dest = "上游来料" if direction == "in" else "下游接续"
    return short_dest, f"/{sheet_code}.{zone_code}"


def compose_dttn_narrow_opc_flag(
    opc_symbol: SymbolElement,
    *,
    paper_size: str,
    direction: Literal["in", "out"],
    destination: str = "",
    drawing_number: str = "",
    explicit_line1: str | None = None,
    explicit_line2: str | None = None,
    port_point: Point | None = None,
) -> tuple[SymbolElement, PolylineElement, TextElement, Rect]:
    """Build a DTTN 51×10 mm (193×38 px) narrow OPC pentagon flag in 0°/180°/±90° orientations.

    Supports horizontal edge flags and ±90° vertical edge-hugging flags for top/bottom
    off-page branches. Dual-line typography uses 10.5~11.0 px for the top service/destination
    line and 9.5~10.0 px monospace-spaced coordinates for the bottom ``/002.15L`` GPS line,
    strictly contained inside the rectangular body of the pentagon with zero symbol overlap.
    """

    geom = dttn_frame_geometry(paper_size)
    norm_rot = float(opc_symbol.rotation) % 360.0
    pos = opc_symbol.position
    sw = opc_symbol.width
    sh = opc_symbol.height

    is_rot_90 = abs(norm_rot - 90.0) <= 1e-3
    is_rot_270 = abs(norm_rot - 270.0) <= 1e-3
    is_rot_180 = abs(norm_rot - 180.0) <= 1e-3

    if is_rot_90 or is_rot_270:
        # Vertical 38 × 193 px (10 × 51 mm) narrow pentagon flag
        half_w = OPC_FLAG_HEIGHT / 2.0
        if port_point is not None:
            px_port, py_port = port_point.x, port_point.y
        else:
            cx_raw = pos.x + sw / 2.0
            cy_raw = pos.y + sh / 2.0
            half_span = sw / 2.0
            if (is_rot_90 and direction == "in") or (is_rot_270 and direction == "out"):
                px_port, py_port = cx_raw, cy_raw + half_span
            else:
                px_port, py_port = cx_raw, cy_raw - half_span

        x_left = px_port - half_w
        x_right = px_port + half_w

        if is_rot_90 and direction == "in":
            # Enters from top pointing downward (+Y) to tip at (px_port, py_port)
            y_tip = py_port
            y_top = max(geom.inner_top + 6.0, y_tip - OPC_FLAG_WIDTH)
            y_shoulder = y_tip - OPC_NOSE_WIDTH
            sym_pos = Point(x=px_port - OPC_ANCHOR_W / 2.0, y=y_tip - (OPC_ANCHOR_H + OPC_ANCHOR_W) / 2.0)
            flag_pts = [
                Point(x=x_left, y=y_top),
                Point(x=x_right, y=y_top),
                Point(x=x_right, y=y_shoulder),
                Point(x=px_port, y=y_tip),
                Point(x=x_left, y=y_shoulder),
            ]
            box_y1 = y_top + 5.0
            box_y2 = y_shoulder - 4.0
            flag_rect = Rect(x_left, y_top, x_right, y_tip, opc_symbol.id)
        elif is_rot_90 and direction == "out":
            # Receives pipe from top at flat edge (px_port, py_port), nose points downward (+Y)
            y_port = py_port
            y_bot = min(geom.inner_bottom - 6.0, y_port + OPC_FLAG_WIDTH)
            y_shoulder = y_bot - OPC_NOSE_WIDTH
            sym_pos = Point(x=px_port - OPC_ANCHOR_W / 2.0, y=y_port + (OPC_ANCHOR_W - OPC_ANCHOR_H) / 2.0)
            flag_pts = [
                Point(x=x_left, y=y_port),
                Point(x=x_right, y=y_port),
                Point(x=x_right, y=y_shoulder),
                Point(x=px_port, y=y_bot),
                Point(x=x_left, y=y_shoulder),
            ]
            box_y1 = y_port + OPC_ANCHOR_W + 4.0
            box_y2 = y_shoulder - 4.0
            flag_rect = Rect(x_left, y_port, x_right, y_bot, opc_symbol.id)
        elif is_rot_270 and direction == "in":
            # Enters from bottom pointing upward (-Y) to tip at (px_port, py_port)
            y_tip = py_port
            y_bot = min(geom.inner_bottom - 6.0, y_tip + OPC_FLAG_WIDTH)
            y_shoulder = y_tip + OPC_NOSE_WIDTH
            sym_pos = Point(x=px_port - OPC_ANCHOR_W / 2.0, y=y_tip + (OPC_ANCHOR_W - OPC_ANCHOR_H) / 2.0)
            flag_pts = [
                Point(x=x_left, y=y_bot),
                Point(x=x_left, y=y_shoulder),
                Point(x=px_port, y=y_tip),
                Point(x=x_right, y=y_shoulder),
                Point(x=x_right, y=y_bot),
            ]
            box_y1 = y_shoulder + 4.0
            box_y2 = y_bot - 5.0
            flag_rect = Rect(x_left, y_tip, x_right, y_bot, opc_symbol.id)
        else:
            # is_rot_270 and direction == "out": receives pipe from bottom at flat edge, nose points upward (-Y)
            y_port = py_port
            y_top = max(geom.inner_top + 6.0, y_port - OPC_FLAG_WIDTH)
            y_shoulder = y_top + OPC_NOSE_WIDTH
            sym_pos = Point(x=px_port - OPC_ANCHOR_W / 2.0, y=y_port - (OPC_ANCHOR_H + OPC_ANCHOR_W) / 2.0)
            flag_pts = [
                Point(x=x_left, y=y_port),
                Point(x=x_left, y=y_shoulder),
                Point(x=px_port, y=y_top),
                Point(x=x_right, y=y_shoulder),
                Point(x=x_right, y=y_port),
            ]
            box_y1 = y_shoulder + 4.0
            box_y2 = y_port - OPC_ANCHOR_W - 4.0
            flag_rect = Rect(x_left, y_top, x_right, y_port, opc_symbol.id)

        moved_opc = opc_symbol.model_copy(
            update={
                "position": sym_pos,
                "width": OPC_ANCHOR_W,
                "height": OPC_ANCHOR_H,
                "label": "",
                "style": Style(stroke=PURE_BLACK, stroke_width=STROKE_SECONDARY),
                "metadata": {**opc_symbol.metadata, "embedded_off_page_label": " "},
            }
        )
        if explicit_line1 is not None and explicit_line2 is not None:
            line1_raw, line2_gps = explicit_line1, explicit_line2
        else:
            line1_raw, line2_gps = _resolve_opc_gps_lines(
                paper_size=paper_size,
                direction=direction,
                destination=destination,
                opc_center=flag_rect.center,
                drawing_number=drawing_number,
            )
            if explicit_line1 is not None:
                line1_raw = explicit_line1
            if explicit_line2 is not None:
                line2_gps = explicit_line2

        avail_text_w = max(48.0, box_y2 - box_y1 - 4.0)
        line1_fit, fs1 = _fit_single_line(
            line1_raw, OPC_TOP_FONT_SIZE, avail_text_w, min_font_size=OPC_TOP_MIN_FONT_SIZE
        )
        line2_fit, fs2 = _fit_single_line(
            line2_gps, OPC_GPS_FONT_SIZE, avail_text_w, min_font_size=9.5
        )
        mid_box_y = round((box_y1 + box_y2) / 2.0, 4)
        text_x = round(px_port - 0.325 * fs1, 4)
        opc_text = TextElement(
            id=f"{moved_opc.id}__opc_label",
            position=Point(x=text_x, y=mid_box_y),
            text=f"{line1_fit}\n{line2_fit}",
            font_size=fs1,
            anchor="middle",
            style=Style(stroke=PURE_BLACK),
            metadata={
                "subject_element_id": moved_opc.id,
                "parent_element_id": moved_opc.id,
                "annotation_role": "opc_flag_label",
                "keep_duplicate": True,
                "rotation": -90.0,
                "line_font_sizes": [fs1, fs2],
                "monospace_lines": [1],
            },
        )
    elif is_rot_180:
        # Reverse horizontal 193 × 38 px flag pointing LEFT (-X)
        if direction == "in":
            x_tip = port_point.x if port_point is not None else pos.x
            y_tip = port_point.y if port_point is not None else pos.y + sh / 2.0
            x_right = min(geom.inner_right - 6.0, x_tip + OPC_FLAG_WIDTH)
            x_shoulder = x_tip + OPC_NOSE_WIDTH
            y_top = y_tip - OPC_FLAG_HEIGHT / 2.0
            y_bot = y_tip + OPC_FLAG_HEIGHT / 2.0
            moved_opc = opc_symbol.model_copy(
                update={
                    "position": Point(x=x_tip, y=y_tip - OPC_ANCHOR_H / 2.0),
                    "width": OPC_ANCHOR_W,
                    "height": OPC_ANCHOR_H,
                    "label": "",
                    "style": Style(stroke=PURE_BLACK, stroke_width=STROKE_SECONDARY),
                    "metadata": {**opc_symbol.metadata, "embedded_off_page_label": " "},
                }
            )
            flag_pts = [
                Point(x=x_right, y=y_top),
                Point(x=x_shoulder, y=y_top),
                Point(x=x_tip, y=y_tip),
                Point(x=x_shoulder, y=y_bot),
                Point(x=x_right, y=y_bot),
            ]
            box_x1 = x_shoulder + 4.2
            box_x2 = x_right - 4.8
            flag_rect = Rect(x_tip, y_top, x_right, y_bot, moved_opc.id)
        else:
            x_port = port_point.x if port_point is not None else pos.x + sw
            y_port = port_point.y if port_point is not None else pos.y + sh / 2.0
            x_left = max(geom.inner_left + 6.0, x_port - OPC_FLAG_WIDTH)
            x_shoulder = x_left + OPC_NOSE_WIDTH
            y_top = y_port - OPC_FLAG_HEIGHT / 2.0
            y_bot = y_port + OPC_FLAG_HEIGHT / 2.0
            moved_opc = opc_symbol.model_copy(
                update={
                    "position": Point(x=x_port - OPC_ANCHOR_W, y=y_port - OPC_ANCHOR_H / 2.0),
                    "width": OPC_ANCHOR_W,
                    "height": OPC_ANCHOR_H,
                    "label": "",
                    "style": Style(stroke=PURE_BLACK, stroke_width=STROKE_SECONDARY),
                    "metadata": {**opc_symbol.metadata, "embedded_off_page_label": " "},
                }
            )
            flag_pts = [
                Point(x=x_port, y=y_top),
                Point(x=x_shoulder, y=y_top),
                Point(x=x_left, y=y_port),
                Point(x=x_shoulder, y=y_bot),
                Point(x=x_port, y=y_bot),
            ]
            box_x1 = x_shoulder + 4.2
            box_x2 = x_port - OPC_ANCHOR_W - 4.0
            flag_rect = Rect(x_left, y_top, x_port, y_bot, moved_opc.id)

        if explicit_line1 is not None and explicit_line2 is not None:
            line1_raw, line2_gps = explicit_line1, explicit_line2
        else:
            line1_raw, line2_gps = _resolve_opc_gps_lines(
                paper_size=paper_size,
                direction=direction,
                destination=destination,
                opc_center=flag_rect.center,
                drawing_number=drawing_number,
            )
            if explicit_line1 is not None:
                line1_raw = explicit_line1
            if explicit_line2 is not None:
                line2_gps = explicit_line2
        avail_text_w = max(48.0, box_x2 - box_x1 - 2.4)
        line1_fit, fs1 = _fit_single_line(
            line1_raw, OPC_TOP_FONT_SIZE, avail_text_w, min_font_size=OPC_TOP_MIN_FONT_SIZE
        )
        line2_fit, fs2 = _fit_single_line(
            line2_gps, OPC_GPS_FONT_SIZE, avail_text_w, min_font_size=9.5
        )
        block_h = fs1 * 2.65
        text_y = round(y_top + (OPC_FLAG_HEIGHT - block_h) / 2.0 + fs1, 4)
        opc_text = TextElement(
            id=f"{moved_opc.id}__opc_label",
            position=Point(x=round((box_x1 + box_x2) / 2.0, 4), y=text_y),
            text=f"{line1_fit}\n{line2_fit}",
            font_size=fs1,
            anchor="middle",
            style=Style(stroke=PURE_BLACK),
            metadata={
                "subject_element_id": moved_opc.id,
                "parent_element_id": moved_opc.id,
                "annotation_role": "opc_flag_label",
                "keep_duplicate": True,
                "line_font_sizes": [fs1, fs2],
                "monospace_lines": [1],
            },
        )
    else:
        # Standard 0 deg horizontal 193 × 38 px flag pointing RIGHT (+X)
        if direction == "in":
            x_tip = port_point.x if port_point is not None else pos.x + sw
            y_tip = port_point.y if port_point is not None else pos.y + sh / 2.0
            x_left = max(geom.inner_left + 6.0, x_tip - OPC_FLAG_WIDTH)
            x_shoulder = x_tip - OPC_NOSE_WIDTH
            y_top = y_tip - OPC_FLAG_HEIGHT / 2.0
            y_bot = y_tip + OPC_FLAG_HEIGHT / 2.0

            moved_opc = opc_symbol.model_copy(
                update={
                    "position": Point(x=x_tip - OPC_ANCHOR_W, y=y_tip - OPC_ANCHOR_H / 2.0),
                    "width": OPC_ANCHOR_W,
                    "height": OPC_ANCHOR_H,
                    "label": "",
                    "style": Style(stroke=PURE_BLACK, stroke_width=STROKE_SECONDARY),
                    "metadata": {**opc_symbol.metadata, "embedded_off_page_label": " "},
                }
            )
            flag_pts = [
                Point(x=x_left, y=y_top),
                Point(x=x_shoulder, y=y_top),
                Point(x=x_tip, y=y_tip),
                Point(x=x_shoulder, y=y_bot),
                Point(x=x_left, y=y_bot),
            ]
            box_x1 = x_left + 4.8
            box_x2 = x_shoulder - 4.2
            flag_rect = Rect(x_left, y_top, x_tip, y_bot, moved_opc.id)
        else:
            x_port = port_point.x if port_point is not None else pos.x
            y_port = port_point.y if port_point is not None else pos.y + sh / 2.0
            x_right = min(geom.inner_right - 6.0, x_port + OPC_FLAG_WIDTH)
            x_shoulder = x_right - OPC_NOSE_WIDTH
            y_top = y_port - OPC_FLAG_HEIGHT / 2.0
            y_bot = y_port + OPC_FLAG_HEIGHT / 2.0

            moved_opc = opc_symbol.model_copy(
                update={
                    "position": Point(x=x_port, y=y_port - OPC_ANCHOR_H / 2.0),
                    "width": OPC_ANCHOR_W,
                    "height": OPC_ANCHOR_H,
                    "label": "",
                    "style": Style(stroke=PURE_BLACK, stroke_width=STROKE_SECONDARY),
                    "metadata": {**opc_symbol.metadata, "embedded_off_page_label": " "},
                }
            )
            flag_pts = [
                Point(x=x_port, y=y_top),
                Point(x=x_shoulder, y=y_top),
                Point(x=x_right, y=y_port),
                Point(x=x_shoulder, y=y_bot),
                Point(x=x_port, y=y_bot),
            ]
            box_x1 = x_port + OPC_ANCHOR_W + 4.0
            box_x2 = x_shoulder - 4.2
            flag_rect = Rect(x_port, y_top, x_right, y_bot, moved_opc.id)

        if explicit_line1 is not None and explicit_line2 is not None:
            line1_raw, line2_gps = explicit_line1, explicit_line2
        else:
            line1_raw, line2_gps = _resolve_opc_gps_lines(
                paper_size=paper_size,
                direction=direction,
                destination=destination,
                opc_center=flag_rect.center,
                drawing_number=drawing_number,
            )
            if explicit_line1 is not None:
                line1_raw = explicit_line1
            if explicit_line2 is not None:
                line2_gps = explicit_line2

        avail_text_w = max(48.0, box_x2 - box_x1 - 2.4)
        line1_fit, fs1 = _fit_single_line(
            line1_raw, OPC_TOP_FONT_SIZE, avail_text_w, min_font_size=OPC_TOP_MIN_FONT_SIZE
        )
        line2_fit, fs2 = _fit_single_line(
            line2_gps, OPC_GPS_FONT_SIZE, avail_text_w, min_font_size=9.5
        )
        block_h = fs1 * 2.65
        text_y = round(y_top + (OPC_FLAG_HEIGHT - block_h) / 2.0 + fs1, 4)
        opc_text = TextElement(
            id=f"{moved_opc.id}__opc_label",
            position=Point(x=round((box_x1 + box_x2) / 2.0, 4), y=text_y),
            text=f"{line1_fit}\n{line2_fit}",
            font_size=fs1,
            anchor="middle",
            style=Style(stroke=PURE_BLACK),
            metadata={
                "subject_element_id": moved_opc.id,
                "parent_element_id": moved_opc.id,
                "annotation_role": "opc_flag_label",
                "keep_duplicate": True,
                "line_font_sizes": [fs1, fs2],
                "monospace_lines": [1],
            },
        )

    flag_poly = PolylineElement(
        id=f"{moved_opc.id}__opc_flag",
        points=flag_pts,
        closed=True,
        style=Style(
            stroke=PURE_BLACK,
            fill=PURE_WHITE,
            stroke_width=STROKE_SECONDARY,
        ),
        metadata={
            "annotation_role": "opc_flag_frame",
            "subject_element_id": moved_opc.id,
        },
    )
    return moved_opc, flag_poly, opc_text, flag_rect


def compose_dttn_intra_sheet_continuation_pair(
    *,
    paper_size: str,
    connector: ConnectorElement,
    source_point: Point,
    target_point: Point,
    upper_label: str = "接本图下层",
    lower_label: str = "自本图上层",
    stub_length: float = INTRA_CONTINUATION_STUB_PX,
    out_dy: float = 0.0,
    in_dy: float = 0.0,
    target_system_id: str | None = None,
) -> tuple[
    SymbolElement,
    SymbolElement,
    ConnectorElement,
    ConnectorElement,
    list[PolylineElement],
    list[TextElement],
    Rect,
    Rect,
]:
    """Replace an inter-tier 3800px return pipe with paired intra-sheet zone continuation flags.

    Dynamically computes exact post-scaling reverse zone grid coordinates (e.g. ``/本图.15E``
    and ``/本图.2K``) for both flags so upper and lower process spines stay crisp and clean.
    """

    assert connector.source is not None and connector.target is not None
    p_out_port = Point(
        x=source_point.x + stub_length,
        y=source_point.y if abs(out_dy) <= 1e-9 else source_point.y + out_dy,
    )
    p_in_tip = Point(
        x=target_point.x - stub_length,
        y=target_point.y if abs(in_dy) <= 1e-9 else target_point.y + in_dy,
    )

    out_center = Point(x=p_out_port.x + OPC_FLAG_WIDTH / 2.0, y=p_out_port.y)
    in_center = Point(x=p_in_tip.x - OPC_FLAG_WIDTH / 2.0, y=p_in_tip.y)
    out_zone = dttn_zone_for_point(paper_size, out_center.x, out_center.y)
    in_zone = dttn_zone_for_point(paper_size, in_center.x, in_center.y)

    out_seed = SymbolElement(
        id=f"{connector.id}__intra_out",
        symbol_key="off_page_connector_out",
        position=Point(x=p_out_port.x, y=p_out_port.y - OPC_FLAG_HEIGHT / 2.0),
        width=OPC_OUT_ANCHOR_WIDTH,
        height=OPC_FLAG_HEIGHT,
        name=upper_label,
        label="",
        layer_id=connector.layer_id,
        system_id=connector.system_id,
        style=Style(stroke=PURE_BLACK, stroke_width=STROKE_SECONDARY),
        metadata={
            "annotation_role": "intra_sheet_opc",
            "intra_sheet_peer_zone": in_zone,
            "intra_sheet_continuation": True,
        },
    )
    in_seed = SymbolElement(
        id=f"{connector.id}__intra_in",
        symbol_key="off_page_connector_in",
        position=Point(
            x=p_in_tip.x - OPC_NOSE_WIDTH,
            y=p_in_tip.y - OPC_FLAG_HEIGHT / 2.0,
        ),
        width=OPC_NOSE_WIDTH,
        height=OPC_FLAG_HEIGHT,
        name=lower_label,
        label="",
        layer_id=connector.layer_id,
        system_id=target_system_id or connector.system_id,
        style=Style(stroke=PURE_BLACK, stroke_width=STROKE_SECONDARY),
        metadata={
            "annotation_role": "intra_sheet_opc",
            "intra_sheet_peer_zone": out_zone,
            "intra_sheet_continuation": True,
        },
    )

    out_opc, out_poly, out_text, out_rect = compose_dttn_narrow_opc_flag(
        out_seed,
        paper_size=paper_size,
        direction="out",
        explicit_line1=upper_label,
        explicit_line2=f"/本图.{in_zone}",
        port_point=p_out_port,
    )
    in_opc, in_poly, in_text, in_rect = compose_dttn_narrow_opc_flag(
        in_seed,
        paper_size=paper_size,
        direction="in",
        explicit_line1=lower_label,
        explicit_line2=f"/本图.{out_zone}",
        port_point=p_in_tip,
    )

    if abs(out_dy) <= 1e-6:
        upper_pts = [source_point, p_out_port]
    else:
        mid_ox = source_point.x + stub_length * 0.5
        upper_pts = [
            source_point,
            Point(x=mid_ox, y=source_point.y),
            Point(x=mid_ox, y=p_out_port.y),
            p_out_port,
        ]

    if abs(in_dy) <= 1e-6:
        lower_pts = [p_in_tip, target_point]
    else:
        mid_ix = target_point.x - stub_length * 0.5
        lower_pts = [
            p_in_tip,
            Point(x=mid_ix, y=p_in_tip.y),
            Point(x=mid_ix, y=target_point.y),
            target_point,
        ]

    base_meta = {
        **connector.metadata,
        "intra_sheet_continuation": True,
        "intra_sheet_out_zone": out_zone,
        "intra_sheet_in_zone": in_zone,
    }
    upper_conn = connector.model_copy(
        update={
            "points": upper_pts,
            "source": connector.source.model_copy(update={"point": upper_pts[0]}),
            "target": ConnectorEndpoint(
                element_id=out_opc.id, port_id="process", point=upper_pts[-1]
            ),
            "metadata": {**base_meta, "intra_sheet_role": "upper_exit"},
        }
    )
    lower_conn = connector.model_copy(
        update={
            "id": f"{connector.id}__cont_in",
            "system_id": target_system_id or connector.system_id,
            "points": lower_pts,
            "source": ConnectorEndpoint(
                element_id=in_opc.id, port_id="process", point=lower_pts[0]
            ),
            "target": connector.target.model_copy(update={"point": lower_pts[-1]}),
            "metadata": {
                **base_meta,
                "intra_sheet_role": "lower_entry",
                "intra_sheet_parent_connector_id": connector.id,
            },
        }
    )
    return (
        out_opc,
        in_opc,
        upper_conn,
        lower_conn,
        [out_poly, in_poly],
        [out_text, in_text],
        out_rect,
        in_rect,
    )


_CAVITY_EXCLUDED_KEY_TOKENS = (
    "valve",
    "pump",
    "compressor",
    "blower",
    "fan",
    "tee",
    "opc",
    "off_page",
    "reducer",
    "flange",
    "orifice",
    "flame",
    "rupture",
    "sight",
    "funnel",
    "trap_steam",
    "indicator",
    "transmitter",
    "controller",
    "sensor",
)


def _extract_symbol_interior_obstacles(
    symbol: SymbolElement,
    definition: Any,
) -> tuple[list[tuple[Point, Point]], list[Rect]]:
    """Extract scaled internal stroke segments and sub-boxes inside a symbol's shell."""

    sx = symbol.width / definition.width
    sy = symbol.height / definition.height
    w_s = symbol.width
    h_s = symbol.height
    edge_x = w_s * 0.16
    edge_y = h_s * 0.15

    segments: list[tuple[Point, Point]] = []
    boxes: list[Rect] = []

    def _is_perimeter_stub(x1: float, y1: float, x2: float, y2: float) -> bool:
        if max(x1, x2) <= edge_x or min(x1, x2) >= w_s - edge_x:
            return True
        if max(y1, y2) <= edge_y or min(y1, y2) >= h_s - edge_y:
            return True
        return False

    for shape in definition.shapes:
        kind = shape.get("type")
        if kind == "line":
            x1 = float(shape["x1"]) * sx
            y1 = float(shape["y1"]) * sy
            x2 = float(shape["x2"]) * sx
            y2 = float(shape["y2"]) * sy
            if _is_perimeter_stub(x1, y1, x2, y2):
                continue
            segments.append((Point(x=x1, y=y1), Point(x=x2, y=y2)))
        elif kind == "polyline":
            pts = [(float(p[0]) * sx, float(p[1]) * sy) for p in shape.get("points", ())]
            if len(pts) < 2:
                continue
            closed = bool(shape.get("closed")) or (
                len(pts) >= 3 and hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) <= 1e-2
            )
            span_w = max(p[0] for p in pts) - min(p[0] for p in pts)
            span_h = max(p[1] for p in pts) - min(p[1] for p in pts)
            # Outer vessel boundary or inner full-bed liner (>= 56% width & >= 48% height)
            if closed and span_w >= 0.56 * w_s and span_h >= 0.48 * h_s:
                continue
            iter_pts = [*pts, pts[0]] if closed else pts
            for (x1, y1), (x2, y2) in zip(iter_pts, iter_pts[1:], strict=False):
                if _is_perimeter_stub(x1, y1, x2, y2):
                    continue
                segments.append((Point(x=x1, y=y1), Point(x=x2, y=y2)))
        elif kind == "circle":
            cx = float(shape["cx"]) * sx
            cy = float(shape["cy"]) * sy
            rx = float(shape["r"]) * sx
            ry = float(shape["r"]) * sy
            if 2.0 * rx >= 0.68 * w_s and 2.0 * ry >= 0.62 * h_s:
                continue
            boxes.append(Rect(cx - rx, cy - ry, cx + rx, cy + ry))
        elif kind == "rect":
            rx1 = float(shape["x"]) * sx
            ry1 = float(shape["y"]) * sy
            rw = float(shape["width"]) * sx
            rh = float(shape["height"]) * sy
            if rw >= 0.68 * w_s and rh >= 0.62 * h_s:
                continue
            if _is_perimeter_stub(rx1, ry1, rx1 + rw, ry1 + rh):
                continue
            boxes.append(Rect(rx1, ry1, rx1 + rw, ry1 + rh))
    return segments, boxes


def resolve_symbol_cavity_label(
    symbol: SymbolElement,
    definition: Any,
    tag: str,
    name: str = "",
) -> tuple[dict[str, Any] | None, str]:
    """Place short equipment tag (or ``tag\\nshort_name``) centered inside a vessel's clear white cavity.

    Dynamically inspects ``definition.shapes`` and ``_box_fits_symbol_contour`` so internal
    coils, packing zig-zags, agitator shafts, or curved domes are never collided with or pierced.
    Returns ``(cavity_metadata_dict_or_None, remaining_external_caption_text)``.
    """

    clean_tag = tag.strip()
    clean_name = name.strip()
    if not clean_tag or len(clean_tag) > 12:
        return None, ""
    key_lower = symbol.symbol_key.casefold()
    if any(tok in key_lower for tok in _CAVITY_EXCLUDED_KEY_TOKENS):
        return None, ""
    if symbol.width < 68.0 or symbol.height < 52.0:
        return None, ""
    norm_rot = float(symbol.rotation) % 360.0
    if not (norm_rot < 1e-3 or abs(norm_rot - 180.0) < 1e-3 or abs(norm_rot - 360.0) < 1e-3):
        return None, ""
    if any(shape.get("type") == "text" for shape in definition.shapes):
        return None, ""

    sx = symbol.width / definition.width
    sy = symbol.height / definition.height
    fscale = min(sx, sy)
    if fscale <= 1e-4:
        return None, ""

    int_segments, int_boxes = _extract_symbol_interior_obstacles(symbol, definition)
    world_fs = round(min(12.8, max(9.8, min(symbol.width, symbol.height) * 0.132)), 2)
    local_fs = round(world_fs / fscale, 3)

    def _cavity_box_is_clean(
        cand_lines: list[str], y_frac: float, pad_px: float
    ) -> tuple[float, float] | None:
        cx_s = symbol.width * 0.5
        block_lines = len(cand_lines)
        # Baseline y of first line so visual ink box is vertically centered at symbol.height * y_frac
        cy_target = symbol.height * y_frac
        baseline_s = cy_target - ((block_lines - 1) * world_fs * 1.25 - world_fs * 0.64) * 0.5
        gx1, gy1, gx2, gy2 = _glyph_ink_box(
            cx_s,
            baseline_s,
            "\n".join(cand_lines),
            world_fs,
            "middle",
        )
        padded = (gx1 - pad_px, gy1 - pad_px, gx2 + pad_px, gy2 + pad_px)
        if (
            padded[0] < symbol.width * 0.11
            or padded[2] > symbol.width * 0.89
            or padded[1] < symbol.height * 0.13
            or padded[3] > symbol.height * 0.87
        ):
            return None
        if not _box_fits_symbol_contour(padded, symbol, definition, tolerance=0.5):
            return None
        probe_rect = Rect(padded[0], padded[1], padded[2], padded[3])
        if any(_rects_overlap(probe_rect, obox) for obox in int_boxes):
            return None
        if any(_segment_intersects_rect(p1, p2, probe_rect) for p1, p2 in int_segments):
            return None
        return (round(definition.width * 0.5, 4), round(baseline_s / sy, 4))

    has_distinct_name = bool(clean_name and clean_name.casefold() != clean_tag.casefold())
    y_candidates = (0.50, 0.57, 0.43, 0.63, 0.37)

    # 1. Try 2-line (tag + short name) inside generous large cavities
    if (
        has_distinct_name
        and len(clean_name) <= 5
        and symbol.width >= 108.0
        and symbol.height >= 80.0
    ):
        for yf in y_candidates:
            hit2 = _cavity_box_is_clean([clean_tag, clean_name], yf, pad_px=4.8)
            if hit2 is not None:
                return (
                    {
                        "lines": [clean_tag, clean_name],
                        "x": hit2[0],
                        "y": hit2[1],
                        "font_size": local_fs,
                        "anchor": "middle",
                        "halo": True,
                        "font_weight": "600",
                    },
                    "",
                )

    # 2. Try 1-line centered equipment tag inside white cavity (frees external space for compact name only)
    for yf in y_candidates:
        hit1 = _cavity_box_is_clean([clean_tag], yf, pad_px=4.5)
        if hit1 is not None:
            return (
                {
                    "lines": [clean_tag],
                    "x": hit1[0],
                    "y": hit1[1],
                    "font_size": local_fs,
                    "anchor": "middle",
                    "halo": True,
                    "font_weight": "600",
                    "centered_mid": abs(yf - 0.50) <= 0.04,
                },
                clean_name if has_distinct_name else "",
            )

    return None, ""


# --------------------------------------------------------------------------- #
# Design-Institute P&ID Micro-Primitives (Flange ||, Reducer, FO/FC, H/L, Interlock)
# --------------------------------------------------------------------------- #


def compose_dttn_nozzle_flange_pair(
    element_id_prefix: str,
    nozzle_point: Point,
    outward_normal: tuple[float, float],
    *,
    span_mm: float = NOZZLE_FLANGE_SPAN_MM,
    gap_mm: float = NOZZLE_FLANGE_GAP_MM,
    offset_px: float = 5.2,
    stroke_width: float = STROKE_THIN_FRAME,
) -> list[LineElement]:
    """Draw paired perpendicular nozzle flange ticks ``||`` (6 mm span, 1.8 mm gap, 0.95 px stroke)."""

    nx, ny = outward_normal
    norm_len = hypot(nx, ny)
    if norm_len <= 1e-6:
        return []
    ux, uy = nx / norm_len, ny / norm_len
    px, py = -uy, ux
    half_span = (span_mm * MM_TO_PX) * 0.5
    gap_px = gap_mm * MM_TO_PX

    bars: list[LineElement] = []
    for bar_idx, dist in enumerate((offset_px, offset_px + gap_px), start=1):
        cx = nozzle_point.x + ux * dist
        cy = nozzle_point.y + uy * dist
        bars.append(
            LineElement(
                id=f"{element_id_prefix}__flange_{bar_idx}",
                start=Point(x=round(cx - px * half_span, 4), y=round(cy - py * half_span, 4)),
                end=Point(x=round(cx + px * half_span, 4), y=round(cy + py * half_span, 4)),
                style=Style(stroke=PURE_BLACK, stroke_width=stroke_width),
                metadata={"annotation_role": "nozzle_flange"},
            )
        )
    return bars


def attach_dttn_nozzle_flanges(
    document: Document,
    *,
    registry: SymbolRegistry | None = None,
    symbol_ids: Sequence[str] | None = None,
    span_mm: float = NOZZLE_FLANGE_SPAN_MM,
    gap_mm: float = NOZZLE_FLANGE_GAP_MM,
) -> Document:
    """Attach paired ``||`` nozzle flanges onto major vessel/equipment nozzles in a Document."""

    sym_reg = registry or _get_cached_symbol_registry()
    allowed = set(symbol_ids) if symbol_ids is not None else None
    sym_map: dict[str, SymbolElement] = {}
    for el in document.elements:
        if isinstance(el, SymbolElement):
            if allowed is not None and el.id not in allowed:
                continue
            key_l = el.symbol_key.casefold()
            if any(
                t in key_l
                for t in ("valve", "tee", "off_page", "opc", "indicator", "transmitter", "controller")
            ):
                continue
            if el.width >= 56.0 and el.height >= 44.0:
                sym_map[el.id] = el

    existing_ids = {el.id for el in document.elements}
    added: list[Element] = []
    min_leg = 5.2 + gap_mm * MM_TO_PX + 7.5

    for el in document.elements:
        if not isinstance(el, ConnectorElement) or bool(el.style.dash) or len(el.points) < 2:
            continue
        if str(el.metadata.get("line_service_tier", "")).lower() == "instrument":
            continue
        endpoints = (
            ("src", el.source, el.points[0], el.points[1]),
            ("tgt", el.target, el.points[-1], el.points[-2]),
        )
        for tag_ep, ep, p_port, p_adj in endpoints:
            if ep is None or not ep.element_id or not ep.port_id or ep.element_id not in sym_map:
                continue
            seg_len = hypot(p_adj.x - p_port.x, p_adj.y - p_port.y)
            if seg_len < min_leg:
                continue
            host_sym = sym_map[ep.element_id]
            normal = port_outward_normal(host_sym, ep.port_id, sym_reg)
            if normal is None:
                normal = ((p_adj.x - p_port.x) / seg_len, (p_adj.y - p_port.y) / seg_len)
            prefix = f"{el.id}_{tag_ep}"
            if f"{prefix}__flange_1" in existing_ids:
                continue
            bars = compose_dttn_nozzle_flange_pair(
                prefix, p_port, normal, span_mm=span_mm, gap_mm=gap_mm
            )
            for bar in bars:
                existing_ids.add(bar.id)
                added.append(bar)

    if not added:
        return document
    return document.model_copy(update={"elements": [*document.elements, *added]})


def compose_dttn_concentric_reducer(
    element_id_prefix: str,
    center: Point,
    *,
    direction: Literal["right", "left", "down", "up"] = "right",
    size_label: str = "65×50",
    length_mm: float = REDUCER_SIZE_MM,
    large_end_mm: float = REDUCER_SIZE_MM,
    small_end_mm: float = 3.2,
    font_size: float = 9.6,
) -> list[Element]:
    """Build a 6×6 mm white-filled concentric reducer trapezoid + pipe size transition callout."""

    half_len = (length_mm * MM_TO_PX) * 0.5
    half_large = (large_end_mm * MM_TO_PX) * 0.5
    half_small = (small_end_mm * MM_TO_PX) * 0.5
    cx, cy = center.x, center.y

    if direction == "right":
        pts = [
            Point(x=round(cx - half_len, 4), y=round(cy - half_large, 4)),
            Point(x=round(cx + half_len, 4), y=round(cy - half_small, 4)),
            Point(x=round(cx + half_len, 4), y=round(cy + half_small, 4)),
            Point(x=round(cx - half_len, 4), y=round(cy + half_large, 4)),
        ]
        lbl_pos = Point(x=round(cx, 4), y=round(cy - half_large - 5.5, 4))
        lbl_rot: float | None = None
        lbl_anchor: Literal["start", "middle", "end"] = "middle"
    elif direction == "left":
        pts = [
            Point(x=round(cx + half_len, 4), y=round(cy - half_large, 4)),
            Point(x=round(cx - half_len, 4), y=round(cy - half_small, 4)),
            Point(x=round(cx - half_len, 4), y=round(cy + half_small, 4)),
            Point(x=round(cx + half_len, 4), y=round(cy + half_large, 4)),
        ]
        lbl_pos = Point(x=round(cx, 4), y=round(cy - half_large - 5.5, 4))
        lbl_rot = None
        lbl_anchor = "middle"
    elif direction == "down":
        pts = [
            Point(x=round(cx - half_large, 4), y=round(cy - half_len, 4)),
            Point(x=round(cx + half_large, 4), y=round(cy - half_len, 4)),
            Point(x=round(cx + half_small, 4), y=round(cy + half_len, 4)),
            Point(x=round(cx - half_small, 4), y=round(cy + half_len, 4)),
        ]
        lbl_pos = Point(x=round(cx + half_large + 5.5, 4), y=round(cy + font_size * 0.35, 4))
        lbl_rot = None
        lbl_anchor = "start"
    else:
        pts = [
            Point(x=round(cx - half_large, 4), y=round(cy + half_len, 4)),
            Point(x=round(cx + half_large, 4), y=round(cy + half_len, 4)),
            Point(x=round(cx + half_small, 4), y=round(cy - half_len, 4)),
            Point(x=round(cx - half_small, 4), y=round(cy - half_len, 4)),
        ]
        lbl_pos = Point(x=round(cx + half_large + 5.5, 4), y=round(cy + font_size * 0.35, 4))
        lbl_rot = None
        lbl_anchor = "start"

    trapezoid = PolylineElement(
        id=f"{element_id_prefix}__reducer_body",
        points=pts,
        closed=True,
        style=Style(stroke=PURE_BLACK, fill=PURE_WHITE, stroke_width=STROKE_SECONDARY),
        metadata={"annotation_role": "concentric_reducer"},
    )
    elements: list[Element] = [trapezoid]
    clean_lbl = _sanitize_engineering_text(size_label)
    if clean_lbl:
        meta: dict[str, Any] = {
            "annotation_role": "reducer_label",
            "halo": True,
            "keep_duplicate": True,
        }
        if lbl_rot is not None:
            meta["rotation"] = lbl_rot
        elements.append(
            TextElement(
                id=f"{element_id_prefix}__reducer_label",
                position=lbl_pos,
                text=clean_lbl,
                font_size=font_size,
                anchor=lbl_anchor,
                style=Style(stroke=PURE_BLACK),
                metadata=meta,
            )
        )
    return elements


def attach_dttn_concentric_reducer(
    document: Document,
    connector_id: str,
    *,
    size_label: str = "65×50",
    fraction: float = 0.5,
    narrowing: bool = True,
) -> Document:
    """Place a concentric reducer trapezoid + callout cleanly along a Document connector."""

    conn = next(
        (
            el
            for el in document.elements
            if isinstance(el, ConnectorElement)
            and (el.id == connector_id or el.metadata.get("engineering_id") == connector_id)
        ),
        None,
    )
    if conn is None or len(conn.points) < 2:
        raise ValueError(f"connector not found for reducer placement: {connector_id}")

    segs = sorted(
        zip(conn.points, conn.points[1:], strict=False),
        key=lambda pair: -hypot(pair[1].x - pair[0].x, pair[1].y - pair[0].y),
    )
    p1, p2 = segs[0]
    cx = p1.x + (p2.x - p1.x) * fraction
    cy = p1.y + (p2.y - p1.y) * fraction
    if abs(p1.y - p2.y) <= 1e-6:
        going_right = (p2.x >= p1.x) if conn.flow_direction != "reverse" else (p1.x > p2.x)
        if not narrowing:
            going_right = not going_right
        direction: Literal["right", "left", "down", "up"] = "right" if going_right else "left"
    else:
        going_down = (p2.y >= p1.y) if conn.flow_direction != "reverse" else (p1.y > p2.y)
        if not narrowing:
            going_down = not going_down
        direction = "down" if going_down else "up"

    raw_els = compose_dttn_concentric_reducer(
        f"{conn.id}_red",
        Point(x=cx, y=cy),
        direction=direction,
        size_label=size_label,
    )
    # Nudge label if needed so it never collides with existing texts, symbols, or pipes
    obs_grid = _SpatialRectGrid()
    seg_grid = _ConnectorSegmentGrid()
    for existing in document.elements:
        sb = symbol_bounds(existing)
        if sb is not None:
            obs_grid.add(sb.expanded(2.5))
        elif isinstance(existing, TextElement) and existing.text.strip():
            obs_grid.add(text_bounds(existing).expanded(2.5))
        elif isinstance(existing, ConnectorElement):
            seg_grid.add_connector(existing)

    final_els: list[Element] = []
    for item in raw_els:
        if isinstance(item, TextElement):
            placed_lbl = item
            for dy in (0.0, -10.0, 26.0, -18.0, 34.0):
                for dx in (0.0, 18.0, -18.0):
                    cand = item.model_copy(
                        update={"position": Point(x=round(item.position.x + dx, 4), y=round(item.position.y + dy, 4))}
                    )
                    tb = text_bounds(cand)
                    if not obs_grid.overlaps_any(tb.expanded(2.2)) and not seg_grid.intersects_rect(tb):
                        placed_lbl = cand
                        break
                else:
                    continue
                break
            final_els.append(placed_lbl)
        else:
            final_els.append(item)

    return document.model_copy(
        update={"elements": [*document.elements, *final_els]}
    )


def compose_dttn_control_valve_fail_badge(
    element_id_prefix: str,
    valve_symbol: SymbolElement,
    fail_mode: Literal["FO", "FC", "FL"] = "FC",
    *,
    side: Literal["top_right", "top_left", "bottom_right", "bottom_left"] = "top_right",
    font_size: float = 8.8,
) -> list[Element]:
    """Compose a control-valve fail-position corner badge (``FO`` / ``FC`` / ``FL``) + micro-arrow."""

    v_rect = symbol_bounds(valve_symbol)
    assert v_rect is not None
    # Keep text_bounds(badge).expanded(2) strictly > 2.5 px outside symbol_bounds(valve).expanded(2)
    if side == "top_right":
        tx = round(v_rect.x2 + 6.5, 4)
        ty = round(v_rect.y1 - 5.2, 4)
        anch: Literal["start", "middle", "end"] = "start"
        ax = round(v_rect.x2 + 3.0, 4)
    elif side == "top_left":
        tx = round(v_rect.x1 - 6.5, 4)
        ty = round(v_rect.y1 - 5.2, 4)
        anch = "end"
        ax = round(v_rect.x1 - 3.0, 4)
    elif side == "bottom_right":
        tx = round(v_rect.x2 + 6.5, 4)
        ty = round(v_rect.y2 + font_size + 5.5, 4)
        anch = "start"
        ax = round(v_rect.x2 + 3.0, 4)
    else:
        tx = round(v_rect.x1 - 6.5, 4)
        ty = round(v_rect.y2 + font_size + 5.5, 4)
        anch = "end"
        ax = round(v_rect.x1 - 3.0, 4)

    ay_mid = ty - font_size * 0.36
    points_up = fail_mode == "FO"
    stem = LineElement(
        id=f"{element_id_prefix}__fail_stem",
        start=Point(x=ax, y=round(ay_mid + (4.2 if points_up else -4.2), 4)),
        end=Point(x=ax, y=round(ay_mid + (-4.2 if points_up else 4.2), 4)),
        style=Style(stroke=PURE_BLACK, stroke_width=STROKE_FINE),
        metadata={"annotation_role": "valve_fail_arrow"},
    )
    tip_y = round(ay_mid + (-4.6 if points_up else 4.6), 4)
    base_y = round(ay_mid + (-1.2 if points_up else 1.2), 4)
    head = PolylineElement(
        id=f"{element_id_prefix}__fail_head",
        points=[
            Point(x=ax, y=tip_y),
            Point(x=round(ax - 1.9, 4), y=base_y),
            Point(x=round(ax + 1.9, 4), y=base_y),
        ],
        closed=True,
        style=Style(stroke=PURE_BLACK, fill=PURE_BLACK, stroke_width=STROKE_FINE),
        metadata={"annotation_role": "valve_fail_arrow"},
    )
    badge = TextElement(
        id=f"{element_id_prefix}__fail_label",
        position=Point(x=tx, y=ty),
        text=fail_mode,
        font_size=font_size,
        anchor=anch,
        style=Style(stroke=PURE_BLACK),
        metadata={
            "annotation_role": "valve_fail_badge",
            "halo": True,
            "keep_duplicate": True,
            "font_weight": "600",
        },
    )
    return [stem, head, badge]


def attach_dttn_valve_fail_badge(
    document: Document,
    valve_id: str,
    fail_mode: Literal["FO", "FC", "FL"] = "FC",
) -> Document:
    """Attach a collision-free ``FO``/``FC`` fail-position badge onto a control valve in a Document."""

    valve = next(
        (
            el
            for el in document.elements
            if isinstance(el, SymbolElement)
            and (el.id == valve_id or el.metadata.get("engineering_id") == valve_id)
        ),
        None,
    )
    if valve is None:
        raise ValueError(f"valve symbol not found: {valve_id}")

    obs_grid = _SpatialRectGrid()
    seg_grid = _ConnectorSegmentGrid()
    for existing in document.elements:
        sb = symbol_bounds(existing)
        if sb is not None:
            obs_grid.add(sb.expanded(2.2))
        elif isinstance(existing, TextElement) and existing.text.strip():
            obs_grid.add(text_bounds(existing).expanded(2.2))
        elif isinstance(existing, ConnectorElement):
            seg_grid.add_connector(existing)

    chosen_els: list[Element] | None = None
    for side in ("top_right", "top_left", "bottom_right", "bottom_left"):
        cand_els = compose_dttn_control_valve_fail_badge(
            valve.id, valve, fail_mode, side=side  # type: ignore[arg-type]
        )
        lbl = next(e for e in cand_els if isinstance(e, TextElement))
        tb = text_bounds(lbl)
        if not obs_grid.overlaps_any(tb.expanded(2.2)) and not seg_grid.intersects_rect(tb):
            chosen_els = cand_els
            break
    if chosen_els is None:
        chosen_els = compose_dttn_control_valve_fail_badge(valve.id, valve, fail_mode, side="top_right")
    return document.model_copy(update={"elements": [*document.elements, *chosen_els]})


def compose_dttn_isa_alarm_marker(
    element_id_prefix: str,
    instrument_symbol: SymbolElement,
    alarm_code: Literal["H", "L", "HH", "LL", "HL"] = "H",
    *,
    side: Literal["right", "left"] = "right",
    font_size: float = 8.5,
) -> list[Element]:
    """Compose an ISA-5.1 bent-corner alarm micro-arrow + ``H``/``L``/``HH``/``LL`` callout."""

    i_rect = symbol_bounds(instrument_symbol)
    assert i_rect is not None
    is_high = not alarm_code.startswith("L")
    dx_sign = 1.0 if side == "right" else -1.0
    edge_x = i_rect.x2 if side == "right" else i_rect.x1
    elbow_x = round(edge_x + dx_sign * 5.2, 4)
    knee_y = round(i_rect.y1 + 5.0 if is_high else i_rect.y2 - 5.0, 4)
    tip_y = round(i_rect.y1 - 3.5 if is_high else i_rect.y2 + 3.5, 4)

    bent_arrow = PolylineElement(
        id=f"{element_id_prefix}__alarm_arrow_{alarm_code}",
        points=[
            Point(x=round(edge_x + dx_sign * 1.4, 4), y=knee_y),
            Point(x=elbow_x, y=knee_y),
            Point(x=elbow_x, y=tip_y),
        ],
        closed=False,
        style=Style(stroke=PURE_BLACK, stroke_width=STROKE_FINE),
        metadata={"annotation_role": "isa_alarm_arrow"},
    )
    head_base_y = round(tip_y + (2.8 if is_high else -2.8), 4)
    arrow_head = PolylineElement(
        id=f"{element_id_prefix}__alarm_head_{alarm_code}",
        points=[
            Point(x=elbow_x, y=tip_y),
            Point(x=round(elbow_x - 1.7, 4), y=head_base_y),
            Point(x=round(elbow_x + 1.7, 4), y=head_base_y),
        ],
        closed=True,
        style=Style(stroke=PURE_BLACK, fill=PURE_BLACK, stroke_width=STROKE_FINE),
        metadata={"annotation_role": "isa_alarm_arrow"},
    )
    tx = round(edge_x + dx_sign * 8.2, 4)
    ty = round(i_rect.y1 - 4.8 if is_high else i_rect.y2 + font_size + 4.8, 4)
    anch: Literal["start", "middle", "end"] = "start" if side == "right" else "end"
    lbl = TextElement(
        id=f"{element_id_prefix}__alarm_label_{alarm_code}",
        position=Point(x=tx, y=ty),
        text=alarm_code,
        font_size=font_size,
        anchor=anch,
        style=Style(stroke=PURE_BLACK),
        metadata={
            "annotation_role": "isa_alarm_label",
            "halo": True,
            "keep_duplicate": True,
            "font_weight": "600",
        },
    )
    return [bent_arrow, arrow_head, lbl]


def attach_dttn_isa_alarm_marker(
    document: Document,
    instrument_id: str,
    alarm_code: Literal["H", "L", "HH", "LL", "HL"] = "H",
) -> Document:
    """Attach a collision-free ISA alarm bent-corner micro-arrow (``H``/``L``/``HH``) to an instrument."""

    inst = next(
        (
            el
            for el in document.elements
            if isinstance(el, SymbolElement)
            and (el.id == instrument_id or el.metadata.get("engineering_id") == instrument_id)
        ),
        None,
    )
    if inst is None:
        raise ValueError(f"instrument symbol not found: {instrument_id}")

    obs_grid = _SpatialRectGrid()
    seg_grid = _ConnectorSegmentGrid()
    for existing in document.elements:
        sb = symbol_bounds(existing)
        if sb is not None:
            obs_grid.add(sb.expanded(2.2))
        elif isinstance(existing, TextElement) and existing.text.strip():
            obs_grid.add(text_bounds(existing).expanded(2.2))
        elif isinstance(existing, ConnectorElement):
            seg_grid.add_connector(existing)

    chosen_els: list[Element] | None = None
    for side in ("right", "left"):
        cand_els = compose_dttn_isa_alarm_marker(
            inst.id, inst, alarm_code, side=side  # type: ignore[arg-type]
        )
        lbl = next(e for e in cand_els if isinstance(e, TextElement))
        tb = text_bounds(lbl)
        if not obs_grid.overlaps_any(tb.expanded(2.2)) and not seg_grid.intersects_rect(tb):
            chosen_els = cand_els
            break
    if chosen_els is None:
        chosen_els = compose_dttn_isa_alarm_marker(inst.id, inst, alarm_code, side="right")
    return document.model_copy(update={"elements": [*document.elements, *chosen_els]})


def _find_free_interlock_box_position(
    box_w: float,
    box_h: float,
    *,
    geom: DttnFrameGeometry,
    right_stack_top: float,
    obs_grid: _SpatialRectGrid,
    seg_grid: _ConnectorSegmentGrid,
    anchor_rect: Rect | None = None,
) -> Point:
    """Deterministically find the closest unobstructed white-space slot for an interlock micro-table."""

    min_x = geom.inner_left + 18.0
    max_x = geom.inner_right - box_w - 18.0
    min_y = geom.inner_top + 22.0
    max_y = geom.inner_bottom - box_h - 18.0
    tb_x1 = geom.inner_right - TITLE_BLOCK_WIDTH - 14.0

    candidates: list[tuple[float, float]] = []
    if anchor_rect is not None:
        acx = (anchor_rect.x1 + anchor_rect.x2) * 0.5
        acy = (anchor_rect.y1 + anchor_rect.y2) * 0.5
        near_pts: list[tuple[float, float]] = []
        for dy in (
            -box_h - 32.0,
            -box_h - 68.0,
            -box_h - 112.0,
            anchor_rect.y2 - acy + 32.0,
            anchor_rect.y2 - acy + 76.0,
            anchor_rect.y2 - acy + 124.0,
            -box_h * 0.5,
        ):
            for dx in (
                -box_w * 0.5,
                -box_w * 0.25,
                -box_w * 0.75,
                28.0,
                -box_w - 28.0,
                84.0,
                -box_w - 84.0,
                156.0,
                -box_w - 156.0,
            ):
                near_pts.append((acx + dx, acy + dy))
        near_pts.sort(key=lambda pair: hypot(pair[0] + box_w * 0.5 - acx, pair[1] + box_h * 0.5 - acy))
        candidates.extend(near_pts)
    else:
        acx = (min_x + max_x) * 0.5
        acy = (min_y + max_y) * 0.5

    # Add systematic grid scan across open sheet corridors & margins
    step_x = 140.0
    step_y = 95.0
    gy = min_y
    grid_pts: list[tuple[float, float]] = []
    while gy <= max_y + 1e-3:
        gx = min_x
        while gx <= max_x + 1e-3:
            grid_pts.append((gx, gy))
            gx += step_x
        gy += step_y
    grid_pts.sort(key=lambda pair: hypot(pair[0] + box_w * 0.5 - acx, pair[1] + box_h * 0.5 - acy))
    candidates.extend(grid_pts)

    for raw_x, raw_y in candidates:
        cx = round(min(max(raw_x, min_x), max_x), 3)
        cy = round(min(max(raw_y, min_y), max_y), 3)
        probe = Rect(cx, cy, cx + box_w, cy + box_h)
        if probe.x2 > tb_x1 and probe.y2 > right_stack_top - 12.0:
            continue
        if obs_grid.overlaps_any(probe.expanded(10.0)):
            continue
        if seg_grid.intersects_rect(probe, expand=8.0):
            continue
        return Point(x=cx, y=cy)

    return Point(x=round(min_x, 3), y=round(min_y, 3))


def compose_dttn_interlock_box(
    box_id: str,
    rows: Sequence[tuple[str, str, str] | Mapping[str, str]],
    *,
    position: Point | None = None,
    dcs_symbol: SymbolElement | None = None,
    document: Document | None = None,
    paper_size: str | None = None,
    include_header: bool = True,
    width: float = INTERLOCK_BOX_WIDTH,
    row_height: float = INTERLOCK_BOX_ROW_HEIGHT,
) -> list[Operation]:
    """Compose an embedded 3-column DTTN interlock action micro-table (227 px × 38 px/row).

    Columns: ``信号 | 动作 | 联锁对象``, drawn with 0.95 px fine grid lines over a clean white
    backing rectangle, and wired by a 0.76 px fine dashed signal polyline into the target DCS
    instrument bubble. Automatically locates an unobstructed white-space slot near ``dcs_symbol``
    when ``position`` is omitted and ``document`` is supplied.
    """

    normalized_rows: list[tuple[str, str, str]] = []
    for item in rows:
        if isinstance(item, Mapping):
            sig = str(item.get("signal", item.get("信号", ""))).strip()
            act = str(item.get("action", item.get("动作", ""))).strip()
            tgt = str(item.get("target", item.get("object", item.get("联锁对象", "")))).strip()
            normalized_rows.append((sig, act, tgt))
        else:
            s0, s1, s2 = item
            normalized_rows.append((str(s0).strip(), str(s1).strip(), str(s2).strip()))

    if not normalized_rows:
        normalized_rows = [("PICA-101 HH", "联锁关阀", "XV-101")]

    all_rows: list[tuple[tuple[str, str, str], bool]] = []
    if include_header:
        all_rows.append((("信号", "动作", "联锁对象"), True))
    for r_tuple in normalized_rows:
        all_rows.append((r_tuple, False))

    total_h = round(len(all_rows) * row_height, 3)

    if position is None:
        if document is not None:
            ps = paper_size or str(document.metadata.get("paper_size", "A0"))
            if ps not in PAPER_SIZES:
                ps = "A0"
            geom = dttn_frame_geometry(ps)
            obs_grid = _SpatialRectGrid()
            seg_grid = _ConnectorSegmentGrid()
            for existing in document.elements:
                if existing.id.startswith(("frame_", "zone_", "center_mark_", "tb_", "title_", "rev_", "countersig_")):
                    continue
                sb = symbol_bounds(existing)
                if sb is not None:
                    obs_grid.add(sb.expanded(4.0))
                elif isinstance(existing, TextElement) and existing.text.strip():
                    obs_grid.add(text_bounds(existing).expanded(3.0))
                    vb = _visual_text_rect(existing)
                    if vb != text_bounds(existing):
                        obs_grid.add(vb.expanded(3.0))
                elif isinstance(existing, ConnectorElement):
                    seg_grid.add_connector(existing)
                elif isinstance(existing, PolylineElement) and existing.metadata.get("annotation_role") == "opc_flag_frame":
                    pxs = [p.x for p in existing.points]
                    pys = [p.y for p in existing.points]
                    obs_grid.add(Rect(min(pxs), min(pys), max(pxs), max(pys)))
                elif isinstance(existing, RectangleElement) and existing.metadata.get("annotation_role") == "interlock_table":
                    obs_grid.add(Rect(existing.x, existing.y, existing.x + existing.width, existing.y + existing.height))
            dcs_rect = symbol_bounds(dcs_symbol) if dcs_symbol is not None else None
            # Estimate right-stack top from any rev_table_h_0 or title_block_top present in document
            rev_ys = [
                el.start.y
                for el in document.elements
                if isinstance(el, LineElement) and (el.id == "rev_table_h_0" or el.id == "title_block_top")
            ]
            note_ys = [
                el.position.y - el.font_size
                for el in document.elements
                if isinstance(el, TextElement) and el.id.startswith("dttn_general_note_")
            ]
            rs_top = min([*rev_ys, *note_ys], default=geom.inner_bottom - TITLE_BLOCK_HEIGHT - 120.0)
            position = _find_free_interlock_box_position(
                width,
                total_h,
                geom=geom,
                right_stack_top=rs_top,
                obs_grid=obs_grid,
                seg_grid=seg_grid,
                anchor_rect=dcs_rect,
            )
        elif dcs_symbol is not None:
            position = Point(
                x=round(max(110.0, dcs_symbol.position.x - width * 0.4), 3),
                y=round(max(40.0, dcs_symbol.position.y - total_h - 36.0), 3),
            )
        else:
            position = Point(x=140.0, y=80.0)

    x1 = round(position.x, 3)
    y1 = round(position.y, 3)
    x2 = round(x1 + width, 3)
    y2 = round(y1 + total_h, 3)

    # 3 column ratios summing to width (74 : 61 : 92 for 227 px)
    c1_x = round(x1 + width * (74.0 / 227.0), 3)
    c2_x = round(x1 + width * (135.0 / 227.0), 3)
    col_bounds = ((x1, c1_x), (c1_x, c2_x), (c2_x, x2))

    ops: list[Operation] = [
        AddElementOperation(
            element=RectangleElement(
                id=f"dttn_interlock_box_{box_id}",
                x=x1,
                y=y1,
                width=round(width, 3),
                height=total_h,
                style=Style(
                    stroke=PURE_BLACK,
                    fill=PURE_WHITE,
                    stroke_width=STROKE_THIN_FRAME,
                ),
                metadata={"annotation_role": "interlock_table", "interlock_id": box_id},
            )
        ),
        AddElementOperation(
            element=_frame_line(
                f"dttn_interlock_v1_{box_id}",
                Point(x=c1_x, y=y1),
                Point(x=c1_x, y=y2),
                stroke_width=STROKE_THIN_FRAME,
                role="interlock_table",
            )
        ),
        AddElementOperation(
            element=_frame_line(
                f"dttn_interlock_v2_{box_id}",
                Point(x=c2_x, y=y1),
                Point(x=c2_x, y=y2),
                stroke_width=STROKE_THIN_FRAME,
                role="interlock_table",
            )
        ),
    ]

    for r_idx, (cells_3, is_hdr) in enumerate(all_rows):
        ry_top = round(y1 + r_idx * row_height, 3)
        ry_bot = y2 if r_idx == len(all_rows) - 1 else round(ry_top + row_height, 3)
        if r_idx > 0:
            ops.append(
                AddElementOperation(
                    element=_frame_line(
                        f"dttn_interlock_h_{box_id}_{r_idx}",
                        Point(x=x1, y=ry_top),
                        Point(x=x2, y=ry_top),
                        stroke_width=STROKE_THIN_FRAME,
                        role="interlock_table",
                    )
                )
            )
        rmid_y = (ry_top + ry_bot) * 0.5
        target_fs = 9.2 if is_hdr else 8.8
        for c_idx, raw_cell in enumerate(cells_3):
            clean_cell = _sanitize_engineering_text(_one_line(raw_cell))
            if not clean_cell:
                continue
            cx_l, cx_r = col_bounds[c_idx]
            avail_cw = max(22.0, (cx_r - cx_l) - 8.0)
            fitted_cell, used_fs = _fit_single_line(
                clean_cell, target_fs, avail_cw, min_font_size=7.4
            )
            ops.append(
                AddElementOperation(
                    element=_frame_text(
                        f"dttn_interlock_cell_{box_id}_{r_idx}_{c_idx}",
                        fitted_cell,
                        Point(x=round((cx_l + cx_r) * 0.5, 4), y=round(rmid_y + used_fs * 0.34, 4)),
                        font_size=used_fs,
                        anchor="middle",
                        font_weight="600" if (is_hdr or c_idx == 0) else None,
                        role="interlock_table_text",
                    )
                )
            )

    if dcs_symbol is not None:
        box_rect = Rect(x1, y1, x2, y2, f"dttn_interlock_box_{box_id}")
        dcs_rect = symbol_bounds(dcs_symbol)
        if dcs_rect is not None and not _rects_overlap(box_rect, dcs_rect):
            bcx, bcy = (x1 + x2) * 0.5, (y1 + y2) * 0.5
            dcx, dcy = (dcs_rect.x1 + dcs_rect.x2) * 0.5, (dcs_rect.y1 + dcs_rect.y2) * 0.5
            dx = dcx - bcx
            dy = dcy - bcy
            if abs(dy) >= abs(dx):
                p_start = Point(x=round(bcx, 4), y=y2 if dy > 0 else y1)
                p_end = Point(x=round(dcx, 4), y=dcs_rect.y1 if dy > 0 else dcs_rect.y2)
                if abs(p_start.x - p_end.x) <= 1.0:
                    sig_pts = [p_start, p_end]
                else:
                    mid_y = round((p_start.y + p_end.y) * 0.5, 4)
                    sig_pts = [
                        p_start,
                        Point(x=p_start.x, y=mid_y),
                        Point(x=p_end.x, y=mid_y),
                        p_end,
                    ]
            else:
                p_start = Point(x=x2 if dx > 0 else x1, y=round(bcy, 4))
                p_end = Point(x=dcs_rect.x1 if dx > 0 else dcs_rect.x2, y=round(dcy, 4))
                if abs(p_start.y - p_end.y) <= 1.0:
                    sig_pts = [p_start, p_end]
                else:
                    mid_x = round((p_start.x + p_end.x) * 0.5, 4)
                    sig_pts = [
                        p_start,
                        Point(x=mid_x, y=p_start.y),
                        Point(x=mid_x, y=p_end.y),
                        p_end,
                    ]
            ops.append(
                AddElementOperation(
                    element=PolylineElement(
                        id=f"dttn_interlock_sig_{box_id}",
                        points=sig_pts,
                        closed=False,
                        style=INSTRUMENT_LINE_STYLE,
                        metadata={
                            "annotation_role": "interlock_signal_line",
                            "interlock_id": box_id,
                            "target_dcs_id": dcs_symbol.id,
                        },
                    )
                )
            )

    return ops


def attach_dttn_interlock_box(
    document: Document,
    *,
    box_id: str,
    rows: Sequence[tuple[str, str, str] | Mapping[str, str]],
    dcs_element_id: str | None = None,
    position: Point | None = None,
    include_header: bool = True,
) -> Document:
    """Attach a 3-column DTTN interlock action micro-table + 0.76 px dashed signal lead onto a Document."""

    dcs_sym: SymbolElement | None = None
    if dcs_element_id:
        ref_cf = dcs_element_id.strip().casefold()
        dcs_sym = next(
            (
                el
                for el in document.elements
                if isinstance(el, SymbolElement)
                and (
                    el.id == dcs_element_id
                    or str(el.metadata.get("engineering_id", "")).casefold() == ref_cf
                    or str(el.properties.get("tag", "")).casefold() == ref_cf
                    or el.label.strip().casefold() == ref_cf
                    or el.name.strip().casefold() == ref_cf
                )
            ),
            None,
        )
    ops = compose_dttn_interlock_box(
        box_id,
        rows,
        position=position,
        dcs_symbol=dcs_sym,
        document=document,
        include_header=include_header,
    )
    new_els = [op.element for op in ops if isinstance(op, AddElementOperation)]
    return document.model_copy(update={"elements": [*document.elements, *new_els]})


def _dttn_line_caption_candidates(
    line: ConnectorElement,
    label_text: str,
    *,
    font_size: float = 11.5,
):
    """Yield horizontal pipe-top and vertical -90 deg pipe-left/right parallel candidates."""

    text_w = _width(label_text, font_size)
    segments = list(zip(line.points, line.points[1:], strict=False))
    ordered_segments = sorted(
        segments,
        key=lambda pair: -hypot(pair[1].x - pair[0].x, pair[1].y - pair[0].y),
    )
    base_meta = {
        "subject_element_id": line.id,
        "halo": True,
        "keep_duplicate": True,
    }
    for start, end in ordered_segments:
        seg_len = hypot(end.x - start.x, end.y - start.y)
        if seg_len < 24.0:
            continue
        is_horiz = abs(start.y - end.y) <= 1e-6
        is_vert = abs(start.x - end.x) <= 1e-6
        for fraction in (0.5, 0.36, 0.64, 0.24, 0.76):
            mx = start.x + (end.x - start.x) * fraction
            my = start.y + (end.y - start.y) * fraction
            if is_horiz:
                # Primary: directly above horizontal pipe (dy = -6.5..-9.5 px), fallback below
                for dy in (-6.8, -9.5, font_size + 5.8, font_size + 9.0):
                    yield TextElement(
                        id=f"{line.id}__caption",
                        position=Point(x=round(mx, 4), y=round(my + dy, 4)),
                        font_size=font_size,
                        text=label_text,
                        anchor="middle",
                        style=Style(stroke=PURE_BLACK),
                        metadata=dict(base_meta),
                    )
            elif is_vert:
                # Primary: parallel on LEFT of vertical pipe with rotation=-90 deg and anchor="end"
                # (keeps BOTH unrotated text_bounds AND rotated -90 visual box strictly left of pipe_x!)
                for dx in (-6.2, -9.0):
                    yield TextElement(
                        id=f"{line.id}__caption",
                        position=Point(x=round(mx + dx, 4), y=round(my - text_w / 2, 4)),
                        font_size=font_size,
                        text=label_text,
                        anchor="end",
                        style=Style(stroke=PURE_BLACK),
                        metadata={**base_meta, "rotation": -90.0},
                    )
                # Fallback: parallel on RIGHT of vertical pipe with rotation=-90 deg and anchor="start"
                for dx_right in (font_size + 6.2, font_size + 9.0):
                    yield TextElement(
                        id=f"{line.id}__caption",
                        position=Point(x=round(mx + dx_right, 4), y=round(my + text_w / 2, 4)),
                        font_size=font_size,
                        text=label_text,
                        anchor="start",
                        style=Style(stroke=PURE_BLACK),
                        metadata={**base_meta, "rotation": -90.0},
                    )


def _should_suppress_entity_caption(symbol: SymbolElement, tag: str, name: str) -> bool:
    if symbol.symbol_key in {"off_page_connector_in", "off_page_connector_out"}:
        return True
    if symbol.symbol_key == "pipe_tee":
        return True
    if isinstance(symbol.metadata.get("isa_bubble"), dict) and symbol.metadata["isa_bubble"].get("func"):
        return True
    if _JT_OPC_HEX_HEAD_RE.match(tag.strip()):
        return True
    if ".connection_" in tag or ".connection_" in name:
        return True
    return False


def _build_dttn_framed_sheet(
    layout: MaterializedLayout,
    spec: DiagramSpec,
    request: AgentDrawingRequest,
    *,
    intra_sheet_continuation: bool | None = None,
    cavity_tags: bool | None = None,
    nozzle_flanges: bool | None = None,
) -> AgentDrawingSheet:
    assert request.paper_size is not None
    paper_size = request.paper_size
    geom = dttn_frame_geometry(paper_size)
    sym_reg = _get_cached_symbol_registry()
    nodes = {node.engineering_id: node for node in spec.entities}
    connections = {edge.engineering_id: edge for edge in spec.connections}
    interface_map = {item.entity_id: item for item in request.interfaces}

    # Inspect optional layout/micro directives carried in request.skid_groups
    opt_intra = intra_sheet_continuation
    opt_cavity = True if cavity_tags is None else cavity_tags
    opt_flanges = nozzle_flanges
    regular_skids: list[Mapping[str, Any]] = []
    interlock_specs: list[Mapping[str, Any]] = []
    reducer_specs: list[Mapping[str, Any]] = []
    valve_fail_specs: dict[str, str] = {}
    alarm_specs: dict[str, str] = {}

    for entry in request.skid_groups:
        entry_kind = str(entry.get("kind", "")).strip().lower()
        if entry_kind == "layout_options":
            if opt_intra is None and "intra_sheet_continuation" in entry:
                opt_intra = bool(entry["intra_sheet_continuation"])
            if cavity_tags is None and "cavity_tags" in entry:
                opt_cavity = bool(entry["cavity_tags"])
            if opt_flanges is None and "nozzle_flanges" in entry:
                opt_flanges = bool(entry["nozzle_flanges"])
        elif entry_kind == "interlock_box":
            interlock_specs.append(entry)
        elif entry_kind == "reducer":
            reducer_specs.append(entry)
        elif entry_kind == "valve_fail":
            vid = str(entry.get("entity_id", entry.get("valve_id", ""))).strip()
            fmode = str(entry.get("mode", entry.get("fail_mode", "FC"))).strip().upper()
            if vid and fmode in {"FO", "FC", "FL"}:
                valve_fail_specs[vid] = fmode
        elif entry_kind == "isa_alarm":
            iid = str(entry.get("entity_id", entry.get("instrument_id", ""))).strip()
            acode = str(entry.get("code", entry.get("alarm_code", "H"))).strip().upper()
            if iid and acode in {"H", "L", "HH", "LL", "HL"}:
                alarm_specs[iid] = acode
        else:
            regular_skids.append(entry)

    enable_intra_cont = (geom.zones is not None) if opt_intra is None else (opt_intra and geom.zones is not None)
    enable_flanges = (paper_size in {"A0", "A1"}) if opt_flanges is None else opt_flanges

    passthrough_ops: list[Operation] = []
    raw_symbols: list[SymbolElement] = []
    raw_junctions: list[JunctionElement] = []
    raw_connectors: list[ConnectorElement] = []

    for op in layout.operations:
        if not isinstance(op, AddElementOperation):
            passthrough_ops.append(op)
            continue
        item = op.element
        if isinstance(item, SymbolElement):
            raw_symbols.append(item)
        elif isinstance(item, JunctionElement):
            raw_junctions.append(item)
        elif isinstance(item, ConnectorElement):
            raw_connectors.append(item)
        elif isinstance(item, TextElement):
            # Drop unshifted materialized labels; composer emits positioned DTTN captions
            continue
        else:
            passthrough_ops.append(op)

    # 1. Compute raw symbol/junction bounding box & pre-detect inter-tier carriage-return pipes
    sym_xs: list[float] = []
    sym_ys: list[float] = []
    has_left_opc = False
    has_right_opc = False
    for sym in raw_symbols:
        sym_xs.extend((sym.position.x, sym.position.x + sym.width))
        sym_ys.extend((sym.position.y, sym.position.y + sym.height))
        if sym.symbol_key == "off_page_connector_in":
            has_left_opc = True
        elif sym.symbol_key == "off_page_connector_out":
            has_right_opc = True
    for junc in raw_junctions:
        sym_xs.extend((junc.position.x - junc.radius, junc.position.x + junc.radius))
        sym_ys.extend((junc.position.y - junc.radius, junc.position.y + junc.radius))

    sym_span_w = max(80.0, max(sym_xs, default=200.0) - min(sym_xs, default=0.0))
    pre_intra_conn_ids: set[str] = set()
    if enable_intra_cont:
        for conn in raw_connectors:
            if len(conn.points) < 2:
                continue
            eng_id = str(conn.metadata.get("engineering_id", ""))
            edge = connections.get(eng_id)
            if edge is None:
                continue
            if any(
                nodes[nid].kind == "instrument"
                for nid in (edge.source_engineering_id, edge.target_engineering_id)
            ):
                continue
            p0, p_end = conn.points[0], conn.points[-1]
            if (p0.x - p_end.x) >= max(420.0, sym_span_w * 0.38) and (p_end.y - p0.y) >= 80.0:
                pre_intra_conn_ids.add(conn.id)

    raw_xs = list(sym_xs)
    raw_ys = list(sym_ys)
    min_seg_len = 9999.0
    for conn in raw_connectors:
        pts_for_bbox = (
            (conn.points[0], conn.points[-1])
            if conn.id in pre_intra_conn_ids and len(conn.points) >= 2
            else conn.points
        )
        for pt in pts_for_bbox:
            raw_xs.append(pt.x)
            raw_ys.append(pt.y)
        if conn.id not in pre_intra_conn_ids:
            for p1, p2 in zip(conn.points, conn.points[1:], strict=False):
                seg_d = abs(p2.x - p1.x) + abs(p2.y - p1.y)
                if seg_d > 1e-4:
                    min_seg_len = min(min_seg_len, seg_d)

    raw_x1 = min(raw_xs, default=0.0)
    raw_x2 = max(raw_xs, default=200.0)
    raw_y1 = min(raw_ys, default=0.0)
    raw_y2 = max(raw_ys, default=120.0)
    core_w = max(80.0, raw_x2 - raw_x1)
    core_h = max(60.0, raw_y2 - raw_y1)

    # 2. Compute safe main drawing viewport avoiding title-block + rev-table + notes
    right_stack_top = dttn_right_stack_top_y(
        paper_size,
        title_block=request.title_block,
        revisions=request.revisions,
        general_notes=request.general_notes,
    )
    tb_x1 = geom.inner_right - TITLE_BLOCK_WIDTH

    pad_x = 30.0
    pad_y = 44.0
    vp_left = geom.inner_left + pad_x
    vp_right = geom.inner_right - pad_x
    vp_top = geom.inner_top + pad_y
    vp_bottom = max(vp_top + 180.0, right_stack_top - 26.0)

    extra_left = (OPC_FLAG_WIDTH + 12.0) if has_left_opc else 24.0
    extra_right = (OPC_FLAG_WIDTH + 12.0) if has_right_opc else 24.0
    if pre_intra_conn_ids:
        intra_margin = INTRA_CONTINUATION_STUB_PX + OPC_FLAG_WIDTH + 16.0
        extra_left = max(extra_left, intra_margin)
        extra_right = max(extra_right, intra_margin)

    avail_w = max(140.0, (vp_right - vp_left) - extra_left - extra_right)
    avail_h = max(100.0, (vp_bottom - vp_top) - 56.0)

    s_fit = min(avail_w / core_w, avail_h / core_h)
    inner_w_span = geom.inner_right - geom.inner_left
    n_sym = len(raw_symbols)
    if paper_size == "A0" and n_sym >= 15:
        target_w_core = max(120.0, avail_w * 0.91)
    else:
        target_w_core = max(120.0, inner_w_span * 0.79 - extra_left - extra_right)
    s_golden = min(target_w_core / core_w, (avail_h * 0.94) / core_h)
    if n_sym <= 3:
        s_cap = 1.20
    elif n_sym <= 6:
        s_cap = 1.55
    elif paper_size == "A0" and n_sym >= 15:
        s_cap = 1.55
    else:
        s_cap = 2.35

    scale = min(s_fit, max(min(1.0, s_fit), min(s_golden, s_cap)))
    if scale < 1.0 and min_seg_len < 9000.0 and min_seg_len * scale < 20.5:
        safe_floor = 20.5 / min_seg_len
        if safe_floor <= s_fit:
            scale = safe_floor
    scale = round(max(0.25, scale), 4)

    scaled_w = core_w * scale
    scaled_h = core_h * scale

    # Expand strictly symbol-free inter-system horizontal corridors on multi-tier A0/A1 sheets
    corridors: list[tuple[float, float, float]] = []
    total_extra_y = 0.0
    if paper_size in {"A0", "A1"} and n_sym >= 15 and len(spec.systems) >= 2:
        ordered_sys = sorted(spec.systems, key=lambda s: s.order)
        sys_bands: list[tuple[float, float]] = []
        all_occ_y: list[tuple[float, float]] = [
            (sym.position.y, sym.position.y + sym.height) for sym in raw_symbols
        ] + [
            (j.position.y - j.radius, j.position.y + j.radius) for j in raw_junctions
        ]
        for sys_obj in ordered_sys:
            s_syms = [
                sym
                for sym in raw_symbols
                if nodes[str(sym.metadata.get("engineering_id", ""))].system_id == sys_obj.system_id
            ]
            if not s_syms:
                continue
            sys_bands.append(
                (
                    min(sym.position.y for sym in s_syms),
                    max(sym.position.y + sym.height for sym in s_syms),
                )
            )
        raw_gaps: list[tuple[float, float]] = []
        for idx_b in range(len(sys_bands) - 1):
            g1 = sys_bands[idx_b][1] + 4.0
            g2 = sys_bands[idx_b + 1][0] - 4.0
            if g2 - g1 < 16.0:
                continue
            if any(not (oy2 <= g1 or oy1 >= g2) for oy1, oy2 in all_occ_y):
                continue
            raw_gaps.append((g1, g2))
        target_total_h = avail_h * 0.85
        if raw_gaps and scaled_h < target_total_h - 24.0:
            max_per_gap = 480.0 if paper_size == "A0" else 260.0
            total_extra_y = min(max_per_gap * len(raw_gaps), target_total_h - scaled_h)
            per_gap_add = round(total_extra_y / len(raw_gaps), 4)
            total_extra_y = per_gap_add * len(raw_gaps)
            corridors = [(g1, g2, per_gap_add) for g1, g2 in raw_gaps]

    total_scaled_h = scaled_h + total_extra_y
    total_env_w = extra_left + scaled_w + extra_right
    tx = vp_left + max(0.0, (vp_right - vp_left - total_env_w) / 2) + extra_left - raw_x1 * scale
    ty = vp_top + max(0.0, (vp_bottom - vp_top - total_scaled_h) / 2) - raw_y1 * scale

    def xform(pt: Point) -> Point:
        y_extra = 0.0
        for g_y1, g_y2, g_add in corridors:
            if pt.y <= g_y1:
                break
            if pt.y >= g_y2:
                y_extra += g_add
            else:
                y_extra += g_add * ((pt.y - g_y1) / (g_y2 - g_y1))
                break
        return Point(
            x=round(pt.x * scale + tx, 6),
            y=round(pt.y * scale + ty + y_extra, 6),
        )

    # 3. Transform symbols, junctions, connectors + apply 5-tier styles, narrow OPC flags & cavity tags
    symbols: list[SymbolElement] = []
    junctions: list[JunctionElement] = []
    lines: list[ConnectorElement] = []
    extra_graphics: list[Element] = []
    notes: list[TextElement] = []
    obstacle_grid = _SpatialRectGrid(cell_size=160.0)
    placed_texts: list[TextElement] = []
    host_rects: dict[str, Rect] = {}
    cavity_remaining_captions: dict[str, str] = {}

    excl_rect = Rect(
        x1=tb_x1 - 12.0,
        y1=right_stack_top - 12.0,
        x2=geom.inner_right,
        y2=geom.inner_bottom,
        element_id="__dttn_title_stack",
    )
    obstacle_grid.add(excl_rect)

    drawing_no = str(request.title_block.get("drawing_number", "")).strip()

    for item in raw_symbols:
        eng_id = str(item.metadata.get("engineering_id", ""))
        fact = nodes[eng_id]
        pos = xform(item.position)
        sw = round(item.width * scale, 6)
        sh = round(item.height * scale, 6)

        norm_rot = float(item.rotation) % 360.0
        is_ortho_opc = item.symbol_key in {"off_page_connector_in", "off_page_connector_out"} and any(
            abs(norm_rot - ang) <= 1e-3 for ang in (0.0, 90.0, 180.0, 270.0, 360.0)
        )
        if is_ortho_opc:
            iface = interface_map.get(eng_id)
            direction: Literal["in", "out"] = (
                "in" if item.symbol_key == "off_page_connector_in" else "out"
            )
            dest_raw = iface.destination if iface is not None else fact.name
            scaled_opc = item.model_copy(
                update={"position": pos, "width": sw, "height": sh, "name": fact.name}
            )
            moved_opc, flag_poly, opc_text, flag_rect = compose_dttn_narrow_opc_flag(
                scaled_opc,
                paper_size=paper_size,
                direction=direction,
                destination=dest_raw,
                drawing_number=drawing_no,
            )
            symbols.append(moved_opc)
            host_rects[moved_opc.id] = symbol_bounds(moved_opc) or flag_rect
            obstacle_grid.add(flag_rect.expanded(4.0))
            extra_graphics.append(flag_poly)
            notes.append(opc_text)
            placed_texts.append(opc_text)
            obstacle_grid.add(_bounds(opc_text).expanded(2.5))
            v_opc = _visual_text_rect(opc_text)
            if v_opc != _bounds(opc_text):
                obstacle_grid.add(v_opc.expanded(2.5))
            continue

        moved_meta = dict(item.metadata)
        if "valve" in item.symbol_key.casefold():
            combined_v = f"{fact.tag} {fact.name}"
            if (
                moved_meta.get("valve_normal_state") == "NC"
                or _NC_TOKEN_RE.search(combined_v)
                or any(tok in combined_v for tok in ("常闭", "排凝", "排污", "旁路"))
            ):
                moved_meta["valve_normal_state"] = "NC"
        if fact.kind == "instrument":
            isa_match = _ISA_TAG_RE.match(fact.tag.strip())
            if isa_match:
                func_code, loop_code = isa_match.group(1), isa_match.group(2)
                mount_kind = "dcs" if ("C" in func_code[1:] or func_code.endswith(("CA", "CS", "C"))) else "local"
                moved_meta["isa_bubble"] = {
                    "func": func_code,
                    "loop": loop_code,
                    "mount": mount_kind,
                }

        moved = item.model_copy(
            update={
                "position": pos,
                "width": sw,
                "height": sh,
                "name": fact.name,
                "label": "",
                "style": Style(stroke=PURE_BLACK, fill=item.style.fill, stroke_width=STROKE_SECONDARY),
                "metadata": moved_meta,
            }
        )

        # Cavity-centered tag placement for major vessels/tanks/scrubbers/columns/adsorption beds
        if opt_cavity and fact.kind == "equipment":
            clean_t = _sanitize_engineering_text(fact.tag.strip())
            clean_n = _sanitize_engineering_text(_one_line(fact.name))
            if not _should_suppress_entity_caption(moved, clean_t, clean_n):
                defn_try = sym_reg.get(moved.symbol_key)
                cav_meta, rem_ext = resolve_symbol_cavity_label(moved, defn_try, clean_t, clean_n)
                if cav_meta is not None:
                    upd_meta = {**moved.metadata, "cavity_label": cav_meta}
                    if cav_meta.get("centered_mid") and len(cav_meta.get("lines", ())) == 1:
                        upd_meta["embedded_off_page_label"] = clean_t
                    moved = moved.model_copy(update={"metadata": upd_meta})
                    cavity_remaining_captions[moved.id] = rem_ext

        symbols.append(moved)
        rect = symbol_bounds(moved)
        assert rect is not None
        host_rects[moved.id] = rect
        obstacle_grid.add(rect.expanded(4.0))

    for junc in raw_junctions:
        moved_j = junc.model_copy(
            update={
                "position": xform(junc.position),
                "label": "",
                "style": Style(stroke=PURE_BLACK, stroke_width=STROKE_SECONDARY),
            }
        )
        junctions.append(moved_j)
        jrect = symbol_bounds(moved_j)
        if jrect is not None:
            obstacle_grid.add(jrect.expanded(3.0))

    # Eliminate sub-micrometer IEEE-754 rounding drift after viewport scaling
    from .drafting_geometry import symbol_port_point

    sym_idx_by_id = {sym.id: idx for idx, sym in enumerate(symbols)}
    junc_by_id = {junc.id: junc for junc in junctions}

    def _exact_endpoint(el_id: str | None, port_id: str | None) -> Point | None:
        if not el_id or not port_id:
            return None
        if el_id in sym_idx_by_id:
            sym = symbols[sym_idx_by_id[el_id]]
            defn = sym_reg.get(sym.symbol_key)
            port = next((p for p in defn.ports if p.id == port_id), None)
            if port is not None:
                return symbol_port_point(sym, port, defn)
        if el_id in junc_by_id and port_id == "node":
            return junc_by_id[el_id].position
        return None

    ordered_2pt = sorted(
        (
            item
            for item in raw_connectors
            if len(item.points) == 2 and item.source is not None and item.target is not None
        ),
        key=lambda c: (min(c.points[0].x, c.points[1].x), min(c.points[0].y, c.points[1].y), c.id),
    )
    for _pass in range(3):
        changed_bit = False
        locked_y: set[str] = set()
        locked_x: set[str] = set()
        for item in ordered_2pt:
            assert item.source is not None and item.target is not None
            src_id = item.source.element_id
            tgt_id = item.target.element_id
            p_src = _exact_endpoint(src_id, item.source.port_id)
            p_tgt = _exact_endpoint(tgt_id, item.target.port_id)
            if p_src is None or p_tgt is None:
                continue
            if abs(item.points[0].y - item.points[1].y) <= 1e-6 and 0.0 < abs(p_src.y - p_tgt.y) < 5e-3:
                if tgt_id and tgt_id in sym_idx_by_id and tgt_id not in locked_y:
                    move_id, dy_bit = tgt_id, p_src.y - p_tgt.y
                elif src_id and src_id in sym_idx_by_id and src_id not in locked_y:
                    move_id, dy_bit = src_id, p_tgt.y - p_src.y
                else:
                    continue
                m_sym = symbols[sym_idx_by_id[move_id]]
                symbols[sym_idx_by_id[move_id]] = m_sym.model_copy(
                    update={"position": Point(x=m_sym.position.x, y=m_sym.position.y + dy_bit)}
                )
                p_src2 = _exact_endpoint(src_id, item.source.port_id)
                p_tgt2 = _exact_endpoint(tgt_id, item.target.port_id)
                if p_src2 is not None and p_tgt2 is not None and p_src2.y != p_tgt2.y:
                    m_sym2 = symbols[sym_idx_by_id[move_id]]
                    rem_dy = (p_src2.y - p_tgt2.y) if move_id == tgt_id else (p_tgt2.y - p_src2.y)
                    symbols[sym_idx_by_id[move_id]] = m_sym2.model_copy(
                        update={"position": Point(x=m_sym2.position.x, y=m_sym2.position.y + rem_dy)}
                    )
                host_rects[move_id] = symbol_bounds(symbols[sym_idx_by_id[move_id]]) or host_rects[move_id]
                if src_id:
                    locked_y.add(src_id)
                if tgt_id:
                    locked_y.add(tgt_id)
                changed_bit = True
            elif abs(item.points[0].x - item.points[1].x) <= 1e-6 and 0.0 < abs(p_src.x - p_tgt.x) < 5e-3:
                if tgt_id and tgt_id in sym_idx_by_id and tgt_id not in locked_x:
                    move_id, dx_bit = tgt_id, p_src.x - p_tgt.x
                elif src_id and src_id in sym_idx_by_id and src_id not in locked_x:
                    move_id, dx_bit = src_id, p_tgt.x - p_src.x
                else:
                    continue
                m_sym = symbols[sym_idx_by_id[move_id]]
                symbols[sym_idx_by_id[move_id]] = m_sym.model_copy(
                    update={"position": Point(x=m_sym.position.x + dx_bit, y=m_sym.position.y)}
                )
                host_rects[move_id] = symbol_bounds(symbols[sym_idx_by_id[move_id]]) or host_rects[move_id]
                if src_id:
                    locked_x.add(src_id)
                if tgt_id:
                    locked_x.add(tgt_id)
                changed_bit = True
        if not changed_bit:
            break

    line_tiers: dict[str, Literal["primary", "secondary", "instrument"]] = {}
    staged_lines: list[ConnectorElement] = []
    for item in raw_connectors:
        eng_id = str(item.metadata.get("engineering_id", ""))
        edge = connections[eng_id]
        is_inst = any(
            nodes[nid].kind == "instrument"
            for nid in (edge.source_engineering_id, edge.target_engineering_id)
        )
        note_str = request.pipe_notes.get(eng_id, "")
        tier, pipe_style, extra_meta = _classify_connector_tier(
            edge, note_str, is_instrument=is_inst
        )
        line_tiers[item.id] = tier
        pts = [xform(point) for point in item.points]
        assert item.source is not None and item.target is not None
        p_src = _exact_endpoint(item.source.element_id, item.source.port_id)
        p_tgt = _exact_endpoint(item.target.element_id, item.target.port_id)
        if p_src is not None:
            if len(pts) >= 2:
                if abs(pts[0].y - pts[1].y) < 5e-3:
                    pts[1] = Point(x=pts[1].x, y=p_src.y)
                elif abs(pts[0].x - pts[1].x) < 5e-3:
                    pts[1] = Point(x=p_src.x, y=pts[1].y)
            pts[0] = p_src
        if p_tgt is not None:
            if len(pts) >= 2:
                if abs(pts[-1].y - pts[-2].y) < 5e-3:
                    pts[-2] = Point(x=pts[-2].x, y=p_tgt.y)
                elif abs(pts[-1].x - pts[-2].x) < 5e-3:
                    pts[-2] = Point(x=p_tgt.x, y=pts[-2].y)
            pts[-1] = p_tgt
        if len(pts) == 2 and pts[0].x != pts[1].x and pts[0].y != pts[1].y:
            mid_x = round((pts[0].x + pts[1].x) / 2.0, 4)
            pts = [pts[0], Point(x=mid_x, y=pts[0].y), Point(x=mid_x, y=pts[1].y), pts[1]]
        staged_lines.append(
            item.model_copy(
                update={
                    "points": pts,
                    "source": item.source.model_copy(update={"point": pts[0]}),
                    "target": item.target.model_copy(update={"point": pts[-1]}),
                    "style": pipe_style,
                    "metadata": {**item.metadata, **extra_meta},
                }
            )
        )

    # 3a. Replace multi-tier 3800px carriage-return pipes with Intra-Sheet Zone Continuation Flags
    min_return_span_x = max(760.0, (geom.inner_right - geom.inner_left) * 0.38)
    for conn in staged_lines:
        tier = line_tiers.get(conn.id, "primary")
        if (
            not enable_intra_cont
            or tier == "instrument"
            or conn.source is None
            or conn.target is None
            or not conn.source.element_id
            or not conn.target.element_id
        ):
            lines.append(conn)
            continue

        p_s, p_t = conn.points[0], conn.points[-1]
        if (p_s.x - p_t.x) < min_return_span_x or (p_t.y - p_s.y) < 110.0:
            lines.append(conn)
            continue

        src_sym = symbols[sym_idx_by_id[conn.source.element_id]] if conn.source.element_id in sym_idx_by_id else None
        tgt_sym = symbols[sym_idx_by_id[conn.target.element_id]] if conn.target.element_id in sym_idx_by_id else None
        if src_sym is None or tgt_sym is None:
            lines.append(conn)
            continue

        s_norm = port_outward_normal(src_sym, conn.source.port_id or "", sym_reg)
        t_norm = port_outward_normal(tgt_sym, conn.target.port_id or "", sym_reg)
        if s_norm != (1, 0) or t_norm != (-1, 0):
            lines.append(conn)
            continue

        # Search collision-free stub & dy offsets for both upper-right and lower-left narrow flags
        other_conns = [c for c in staged_lines if c.id != conn.id] + [
            c for c in lines if c.id != conn.id
        ]
        temp_seg_grid = _ConnectorSegmentGrid(cell_size=160.0)
        for oc in other_conns:
            temp_seg_grid.add_connector(oc)

        split_result = None
        for stub_try in (INTRA_CONTINUATION_STUB_PX, 46.0, 62.0):
            for out_dy in (0.0, -48.0, 48.0):
                p_out_cand = Point(x=p_s.x + stub_try, y=p_s.y + out_dy)
                out_box = Rect(
                    p_out_cand.x,
                    p_out_cand.y - OPC_FLAG_HEIGHT / 2.0,
                    p_out_cand.x + OPC_FLAG_WIDTH,
                    p_out_cand.y + OPC_FLAG_HEIGHT / 2.0,
                )
                if (
                    out_box.x2 > geom.inner_right - 6.0
                    or out_box.y1 < geom.inner_top + 6.0
                    or out_box.y2 > geom.inner_bottom - 6.0
                    or obstacle_grid.overlaps_any(out_box.expanded(5.0))
                    or temp_seg_grid.intersects_rect(out_box, expand=3.0)
                ):
                    continue
                out_stub_rect = Rect(
                    min(p_s.x, p_out_cand.x) + 2.0,
                    min(p_s.y, p_out_cand.y) - 3.0,
                    max(p_s.x, p_out_cand.x) - 2.0,
                    max(p_s.y, p_out_cand.y) + 3.0,
                )
                if any(
                    hid != src_sym.id and _rects_overlap(out_stub_rect, hrect.expanded(4.0))
                    for hid, hrect in host_rects.items()
                ):
                    continue

                for in_dy in (0.0, -48.0, 48.0):
                    p_in_cand = Point(x=p_t.x - stub_try, y=p_t.y + in_dy)
                    in_box = Rect(
                        p_in_cand.x - OPC_FLAG_WIDTH,
                        p_in_cand.y - OPC_FLAG_HEIGHT / 2.0,
                        p_in_cand.x,
                        p_in_cand.y + OPC_FLAG_HEIGHT / 2.0,
                    )
                    if (
                        in_box.x1 < geom.inner_left + 6.0
                        or in_box.y1 < geom.inner_top + 6.0
                        or in_box.y2 > geom.inner_bottom - 6.0
                        or _rects_overlap(out_box.expanded(8.0), in_box.expanded(8.0))
                        or obstacle_grid.overlaps_any(in_box.expanded(5.0))
                        or temp_seg_grid.intersects_rect(in_box, expand=3.0)
                    ):
                        continue
                    in_stub_rect = Rect(
                        min(p_in_cand.x, p_t.x) + 2.0,
                        min(p_in_cand.y, p_t.y) - 3.0,
                        max(p_in_cand.x, p_t.x) - 2.0,
                        max(p_in_cand.y, p_t.y) + 3.0,
                    )
                    if any(
                        hid != tgt_sym.id and _rects_overlap(in_stub_rect, hrect.expanded(4.0))
                        for hid, hrect in host_rects.items()
                    ):
                        continue

                    split_result = compose_dttn_intra_sheet_continuation_pair(
                        paper_size=paper_size,
                        connector=conn,
                        source_point=p_s,
                        target_point=p_t,
                        stub_length=stub_try,
                        out_dy=out_dy,
                        in_dy=in_dy,
                        target_system_id=tgt_sym.system_id,
                    )
                    break
                if split_result is not None:
                    break
            if split_result is not None:
                break

        if split_result is None:
            lines.append(conn)
            continue

        (
            out_opc,
            in_opc,
            upper_conn,
            lower_conn,
            cont_polys,
            cont_texts,
            out_rect,
            in_rect,
        ) = split_result
        for new_opc, f_rect in ((out_opc, out_rect), (in_opc, in_rect)):
            sym_idx_by_id[new_opc.id] = len(symbols)
            symbols.append(new_opc)
            host_rects[new_opc.id] = symbol_bounds(new_opc) or f_rect
            obstacle_grid.add(f_rect.expanded(4.0))
        extra_graphics.extend(cont_polys)
        for ct in cont_texts:
            notes.append(ct)
            placed_texts.append(ct)
            obstacle_grid.add(_bounds(ct).expanded(2.5))
        line_tiers[upper_conn.id] = tier
        line_tiers[lower_conn.id] = tier
        lines.append(upper_conn)
        lines.append(lower_conn)

    connector_grid = _ConnectorSegmentGrid(cell_size=160.0)
    for line in lines:
        connector_grid.add_connector(line)

    def clear_dttn(text: TextElement) -> bool:
        b_unrot = _bounds(text)
        b_vis = _visual_text_rect(text)
        boxes = (b_unrot,) if b_vis == b_unrot else (b_unrot, b_vis)
        for box in boxes:
            exp = box.expanded(2.5)
            if (
                exp.x1 < geom.inner_left + 4.0
                or exp.y1 < geom.inner_top + 4.0
                or exp.x2 > geom.inner_right - 4.0
                or exp.y2 > geom.inner_bottom - 4.0
            ):
                return False
            if obstacle_grid.overlaps_any(exp):
                return False
            if connector_grid.intersects_rect(box, expand=2.0):
                return False
        return True

    def voronoi_belongs_to_host(text: TextElement, host_id: str) -> bool:
        own = host_rects.get(host_id)
        if own is None:
            return True
        tbox = _visual_text_rect(text)
        own_dist = _rect_distance(tbox, own)
        for other_id, other_rect in host_rects.items():
            if other_id == host_id:
                continue
            if _rect_distance(tbox, other_rect) + 2.0 < own_dist:
                return False
        return True

    def place_dttn(text: TextElement) -> None:
        notes.append(text)
        placed_texts.append(text)
        b_unrot = _bounds(text)
        obstacle_grid.add(b_unrot.expanded(2.5))
        vbox = _visual_text_rect(text)
        if vbox != b_unrot:
            obstacle_grid.add(vbox.expanded(2.5))

    # 3b. Optional dash-dot skid / package / shielded-cell envelopes
    sym_by_eng_id = {
        str(s.metadata.get("engineering_id", "")): s
        for s in symbols
        if s.metadata.get("engineering_id")
    }
    for s_idx, skid in enumerate(regular_skids):
        member_ids = [str(m) for m in skid.get("member_ids", ()) if str(m) in sym_by_eng_id]
        if not member_ids:
            continue
        m_rects = [host_rects[sym_by_eng_id[mid].id] for mid in member_ids if sym_by_eng_id[mid].id in host_rects]
        if not m_rects:
            continue
        pad_skid = float(skid.get("padding", 26.0))
        sx1 = max(geom.inner_left + 12.0, round(min(r.x1 for r in m_rects) - pad_skid, 3))
        sy1 = max(geom.inner_top + 22.0, round(min(r.y1 for r in m_rects) - pad_skid, 3))
        sx2 = min(geom.inner_right - 12.0, round(max(r.x2 for r in m_rects) + pad_skid, 3))
        sy2 = min(geom.inner_bottom - 12.0, round(max(r.y2 for r in m_rects) + pad_skid + 26.0, 3))
        skid_id = str(skid.get("group_id", f"skid_{s_idx + 1}"))
        extra_graphics.append(
            RectangleElement(
                id=f"dttn_skid_box_{skid_id}",
                x=sx1,
                y=sy1,
                width=round(sx2 - sx1, 3),
                height=round(sy2 - sy1, 3),
                style=Style(
                    stroke=PURE_BLACK,
                    fill="none",
                    stroke_width=STROKE_THIN_FRAME,
                    dash=[14.0, 4.0, 2.5, 4.0],
                ),
                metadata={"annotation_role": "engineering_frame", "skid_id": skid_id},
            )
        )
        obstacle_grid.extend(
            (
                Rect(sx1 - 2.0, sy1 - 2.0, sx2 + 2.0, sy1 + 2.0, f"__skid_top_{skid_id}"),
                Rect(sx1 - 2.0, sy2 - 2.0, sx2 + 2.0, sy2 + 2.0, f"__skid_bot_{skid_id}"),
                Rect(sx1 - 2.0, sy1 - 2.0, sx1 + 2.0, sy2 + 2.0, f"__skid_l_{skid_id}"),
                Rect(sx2 - 2.0, sy1 - 2.0, sx2 + 2.0, sy2 + 2.0, f"__skid_r_{skid_id}"),
            )
        )
        skid_title = _sanitize_engineering_text(_one_line(str(skid.get("title", ""))))
        if skid_title:
            skid_slots = [
                (round(sx1 + 6.0, 3), round(sy1 - 10.0, 3), "start"),
                (round(sx2 - 6.0, 3), round(sy1 - 10.0, 3), "end"),
                (round((sx1 + sx2) / 2.0, 3), round(sy1 - 10.0, 3), "middle"),
                (round(sx1 + 8.0, 3), round(sy1 + 17.0, 3), "start"),
                (round(sx1 + 6.0, 3), round(sy2 + 17.0, 3), "start"),
                (round(sx2 - 6.0, 3), round(sy2 + 17.0, 3), "end"),
                (round((sx1 + sx2) / 2.0, 3), round(sy2 + 17.0, 3), "middle"),
            ]
            for dy_extra in (14.0, 28.0):
                skid_slots.append((round(sx1 + 6.0, 3), round(sy1 - 10.0 - dy_extra, 3), "start"))
                skid_slots.append((round(sx1 + 6.0, 3), round(sy2 + 17.0 + dy_extra, 3), "start"))
            for px, py, anch in skid_slots:
                cand_skid = TextElement(
                    id=f"dttn_skid_title_{skid_id}",
                    position=Point(x=px, y=py),
                    text=skid_title,
                    font_size=12.4 if paper_size == "A0" else 11.0,
                    anchor=anch,  # type: ignore[arg-type]
                    style=Style(stroke=PURE_BLACK),
                    metadata={"annotation_role": "engineering_frame", "halo": True},
                )
                if clear_dttn(cand_skid):
                    place_dttn(cand_skid)
                    break

    # 3c. Paired Nozzle Flanges || on major equipment nozzles (6 mm span, 1.8 mm gap, 0.95 px)
    if enable_flanges:
        flange_eligible: set[str] = set()
        for sym in symbols:
            kl = sym.symbol_key.casefold()
            if any(
                t in kl
                for t in ("valve", "tee", "off_page", "opc", "indicator", "transmitter", "controller")
            ):
                continue
            if sym.width >= 56.0 and sym.height >= 44.0:
                flange_eligible.add(sym.id)
        min_flange_leg = 5.2 + NOZZLE_FLANGE_GAP_MM * MM_TO_PX + 7.5
        seen_flange_ports: set[tuple[str, str]] = set()
        for line in lines:
            if line_tiers.get(line.id) == "instrument" or len(line.points) < 2:
                continue
            for ep_tag, ep, p_port, p_adj in (
                ("src", line.source, line.points[0], line.points[1]),
                ("tgt", line.target, line.points[-1], line.points[-2]),
            ):
                if (
                    ep is None
                    or not ep.element_id
                    or not ep.port_id
                    or ep.element_id not in flange_eligible
                    or (ep.element_id, ep.port_id) in seen_flange_ports
                ):
                    continue
                seg_len = hypot(p_adj.x - p_port.x, p_adj.y - p_port.y)
                if seg_len < min_flange_leg:
                    continue
                host_sym = symbols[sym_idx_by_id[ep.element_id]]
                normal = port_outward_normal(host_sym, ep.port_id, sym_reg)
                if normal is None:
                    normal = ((p_adj.x - p_port.x) / seg_len, (p_adj.y - p_port.y) / seg_len)
                bars = compose_dttn_nozzle_flange_pair(f"{line.id}_{ep_tag}", p_port, normal)
                if bars:
                    seen_flange_ports.add((ep.element_id, ep.port_id))
                    extra_graphics.extend(bars)
                    fx1 = min(min(b.start.x, b.end.x) for b in bars)
                    fy1 = min(min(b.start.y, b.end.y) for b in bars)
                    fx2 = max(max(b.start.x, b.end.x) for b in bars)
                    fy2 = max(max(b.start.y, b.end.y) for b in bars)
                    obstacle_grid.add(Rect(fx1 - 1.5, fy1 - 1.5, fx2 + 1.5, fy2 + 1.5))

    # 3d. Concentric Reducers (6×6 mm trapezoid + 65×50 callout) from pipe tags/notes or reducer_specs
    line_by_eng: dict[str, ConnectorElement] = {}
    for line in lines:
        eid = str(line.metadata.get("engineering_id", ""))
        if eid and eid not in line_by_eng:
            line_by_eng[eid] = line
    reducer_targets: list[tuple[ConnectorElement, str, float]] = []
    seen_red_conns: set[str] = set()
    for r_spec in reducer_specs:
        cid = str(r_spec.get("connection_id", r_spec.get("connector_id", ""))).strip()
        target_conn = line_by_eng.get(cid) or next((ln for ln in lines if ln.id == cid), None)
        if target_conn is not None and target_conn.id not in seen_red_conns:
            seen_red_conns.add(target_conn.id)
            reducer_targets.append(
                (
                    target_conn,
                    str(r_spec.get("label", r_spec.get("size_label", "65×50"))).strip(),
                    float(r_spec.get("fraction", 0.5)),
                )
            )
    for line in lines:
        if line.id in seen_red_conns or line_tiers.get(line.id) == "instrument":
            continue
        eid = str(line.metadata.get("engineering_id", ""))
        edge = connections.get(eid)
        if edge is None:
            continue
        combined_pipe = f"{edge.nominal_diameter} {edge.tag} {request.pipe_notes.get(eid, '')}"
        m_red = _REDUCER_HINT_RE.search(combined_pipe)
        if m_red:
            d1 = m_red.group(1) or m_red.group(3)
            d2 = m_red.group(2) or m_red.group(4)
            if d1 and d2 and d1 != d2:
                seen_red_conns.add(line.id)
                reducer_targets.append((line, f"{d1}×{d2}", 0.34))

    for target_conn, sz_lbl, frac in reducer_targets:
        segs = sorted(
            zip(target_conn.points, target_conn.points[1:], strict=False),
            key=lambda pair: -hypot(pair[1].x - pair[0].x, pair[1].y - pair[0].y),
        )
        if not segs:
            continue
        p1, p2 = segs[0]
        if hypot(p2.x - p1.x, p2.y - p1.y) < 36.0:
            continue
        rcx = p1.x + (p2.x - p1.x) * frac
        rcy = p1.y + (p2.y - p1.y) * frac
        if abs(p1.y - p2.y) <= 1e-6:
            r_dir: Literal["right", "left", "down", "up"] = "right" if p2.x >= p1.x else "left"
        else:
            r_dir = "down" if p2.y >= p1.y else "up"
        red_els = compose_dttn_concentric_reducer(
            f"{target_conn.id}_red", Point(x=rcx, y=rcy), direction=r_dir, size_label=sz_lbl
        )
        for rel in red_els:
            if isinstance(rel, PolylineElement):
                extra_graphics.append(rel)
                rxs = [p.x for p in rel.points]
                rys = [p.y for p in rel.points]
                obstacle_grid.add(Rect(min(rxs) - 2.0, min(rys) - 2.0, max(rxs) + 2.0, max(rys) + 2.0))
            elif isinstance(rel, TextElement):
                for dy_try in (0.0, -8.0, 26.0, -16.0):
                    cand_rl = rel.model_copy(
                        update={"position": Point(x=rel.position.x, y=round(rel.position.y + dy_try, 4))}
                    )
                    if clear_dttn(cand_rl):
                        place_dttn(cand_rl)
                        break

    # 3e. Control Valve Fail Badges (FO/FC) & ISA Instrument Alarm Arrows (H/L/HH/LL)
    for symbol in symbols:
        eng_id = str(symbol.metadata.get("engineering_id", ""))
        if not eng_id or eng_id not in nodes:
            continue
        fact = nodes[eng_id]
        combined_ent = f"{fact.tag} {fact.name}"
        if "control_valve" in symbol.symbol_key.casefold():
            fmode = valve_fail_specs.get(eng_id) or valve_fail_specs.get(fact.tag.strip())
            if not fmode:
                m_vf = _VALVE_FAIL_RE.search(combined_ent)
                if m_vf:
                    fmode = m_vf.group(1).upper()
                elif "故障开" in combined_ent or "气关" in combined_ent:
                    fmode = "FO"
                elif "故障关" in combined_ent or "气开" in combined_ent:
                    fmode = "FC"
            if fmode in {"FO", "FC", "FL"}:
                for side_try in ("top_right", "top_left", "bottom_right", "bottom_left"):
                    vf_els = compose_dttn_control_valve_fail_badge(
                        symbol.id, symbol, fmode, side=side_try  # type: ignore[arg-type]
                    )
                    vf_txt = next(e for e in vf_els if isinstance(e, TextElement))
                    if clear_dttn(vf_txt):
                        for e in vf_els:
                            if isinstance(e, TextElement):
                                place_dttn(e)
                            else:
                                extra_graphics.append(e)
                        break
        elif fact.kind == "instrument":
            acode = alarm_specs.get(eng_id) or alarm_specs.get(fact.tag.strip())
            if not acode:
                m_al = _ALARM_HINT_RE.search(combined_ent)
                if m_al:
                    tok_a = m_al.group(1).upper()
                    acode = (
                        "HH"
                        if tok_a.endswith("HH")
                        else ("LL" if tok_a.endswith("LL") else ("HL" if tok_a == "HL" else ("L" if tok_a.endswith("L") else "H")))
                    )
                elif "高压联锁" in combined_ent or "高高" in combined_ent:
                    acode = "HH"
                elif "高报" in combined_ent or "超限" in combined_ent:
                    acode = "H"
                elif "低报" in combined_ent:
                    acode = "L"
            if acode in {"H", "L", "HH", "LL", "HL"}:
                for side_try in ("right", "left"):
                    al_els = compose_dttn_isa_alarm_marker(
                        symbol.id, symbol, acode, side=side_try  # type: ignore[arg-type]
                    )
                    al_txt = next(e for e in al_els if isinstance(e, TextElement))
                    if clear_dttn(al_txt):
                        for e in al_els:
                            if isinstance(e, TextElement):
                                place_dttn(e)
                            else:
                                extra_graphics.append(e)
                        break

    # 4. Equipment & Instrument Captions (preserving (candidate, is_far) + 0.76 px leader + Voronoi guard)
    base_caption_fs = (
        14.2
        if paper_size == "A0"
        else (13.2 if paper_size == "A1" else (11.5 if paper_size == "A2" else 10.5))
    )
    pipe_caption_fs = (
        12.6
        if paper_size == "A0"
        else (12.0 if paper_size == "A1" else (10.5 if paper_size == "A2" else 9.5))
    )

    for symbol in symbols:
        eng_id = str(symbol.metadata.get("engineering_id", ""))
        if not eng_id or eng_id not in nodes:
            continue
        node = nodes[eng_id]
        clean_tag = _sanitize_engineering_text(node.tag.strip())
        clean_name = _sanitize_engineering_text(_one_line(node.name))
        if _should_suppress_entity_caption(symbol, clean_tag, clean_name):
            continue

        is_compact_valve = "valve" in symbol.symbol_key.casefold() and symbol.width <= 96.0
        caption_fs = round(base_caption_fs * 0.86, 2) if is_compact_valve else base_caption_fs

        if symbol.id in cavity_remaining_captions:
            rem_name = cavity_remaining_captions[symbol.id]
            if not rem_name:
                continue
            caption_text = "\n".join(wrap_annotation_lines(rem_name, caption_fs, 180.0)[:2])
        elif not clean_name or clean_name.casefold() == clean_tag.casefold():
            caption_text = clean_tag
        elif is_compact_valve and clean_tag:
            caption_text = clean_tag
        elif is_compact_valve and len(clean_name) > 8:
            caption_text = clean_name[:8]
        else:
            wrapped_name = wrap_annotation_lines(clean_name, caption_fs, 180.0)[:2]
            caption_text = "\n".join([clean_tag, *wrapped_name]) if clean_tag else "\n".join(wrapped_name)

        seed_label = TextElement(
            id=f"{symbol.id}__caption",
            position=symbol.position,
            font_size=caption_fs,
            text=caption_text,
            style=Style(stroke=PURE_BLACK),
            metadata={
                "subject_element_id": symbol.id,
                "parent_element_id": symbol.id,
                "annotation_role": "symbol_label",
            },
        )

        selected: tuple[TextElement, bool] | None = None
        for candidate, is_far in _parent_candidates(seed_label, symbol):
            if not clear_dttn(candidate):
                continue
            if not is_far and not voronoi_belongs_to_host(candidate, symbol.id):
                continue
            selected = (candidate, is_far)
            break

        if selected is None:
            compact_seed = seed_label.model_copy(update={"font_size": 8.8})
            for candidate, is_far in _parent_candidates(compact_seed, symbol):
                if not clear_dttn(candidate):
                    continue
                force_leader = is_far or not voronoi_belongs_to_host(candidate, symbol.id)
                selected = (candidate, force_leader)
                break

        if selected is None:
            raise ValueError(f"「{node.tag}」附近没有足够空间显示设备名，请缩短名称或分幅。")

        chosen_text, needs_leader = selected
        place_dttn(chosen_text)
        if needs_leader:
            t_rect = _visual_text_rect(chosen_text)
            h_rect = host_rects[symbol.id]
            p_host = _nearest_point_on_rect(h_rect, t_rect.center)
            p_text = _nearest_point_on_rect(t_rect, p_host)
            if hypot(p_host.x - p_text.x, p_host.y - p_text.y) > 2.0:
                extra_graphics.append(
                    LineElement(
                        id=f"{symbol.id}__leader",
                        start=p_text,
                        end=p_host,
                        style=Style(stroke=PURE_BLACK, stroke_width=STROKE_FINE),
                        metadata={
                            "annotation_role": "leader_line",
                            "subject_element_id": symbol.id,
                            "parent_element_id": symbol.id,
                        },
                    )
                )

    # 5. Pipe-Hugging Parallel Engineering Line Designations (Zero bottom prose wall!)
    def reading_order(line: ConnectorElement) -> tuple[bool, float, float, str]:
        src = line.points[0]
        x, y = src.x, src.y
        if spec.layout_intent.primary_flow_direction == "top_to_bottom":
            x, y = y, x
        return bool(line.style.dash), x, y, str(line.metadata.get("engineering_id", line.id))

    proc_idx = 0
    seen_proc_eng: set[str] = set()
    for line in sorted(lines, key=reading_order):
        eng_id = str(line.metadata.get("engineering_id", ""))
        edge = connections[eng_id]
        tier = line_tiers.get(line.id, "primary")
        if tier != "instrument" and eng_id not in seen_proc_eng:
            proc_idx += 1
            seen_proc_eng.add(eng_id)
        if line.metadata.get("intra_sheet_role") == "lower_entry":
            # Avoid duplicate line tag on both stubs when upper stub already carries it
            continue
        line_tag = _extract_engineering_line_tag(
            edge,
            request.pipe_notes.get(eng_id, ""),
            max(1, proc_idx),
            tier=tier,
        )
        if line.id in seen_red_conns and " " in line_tag:
            non_red_parts = [p for p in line_tag.split() if "×" not in p]
            if non_red_parts:
                line_tag = " ".join(non_red_parts)
        if not line_tag:
            continue
        chosen_pipe_lbl = next(
            (
                cand
                for cand in _dttn_line_caption_candidates(
                    line, line_tag, font_size=pipe_caption_fs
                )
                if clear_dttn(cand)
            ),
            None,
        )
        if chosen_pipe_lbl is None and " " in line_tag:
            short_tag = line_tag.split()[-1]
            chosen_pipe_lbl = next(
                (
                    cand
                    for cand in _dttn_line_caption_candidates(
                        line, short_tag, font_size=max(9.5, pipe_caption_fs - 1.5)
                    )
                    if clear_dttn(cand)
                ),
                None,
            )
        if chosen_pipe_lbl is not None:
            place_dttn(chosen_pipe_lbl)

    # 6. Optional Declarative Embedded 3-Column Interlock Micro-Tables (from skid_groups)
    for il_idx, il_spec in enumerate(interlock_specs, start=1):
        box_id = str(il_spec.get("box_id", il_spec.get("group_id", f"il_{il_idx}"))).strip()
        dcs_ref = str(
            il_spec.get(
                "instrument_id",
                il_spec.get("dcs_entity_id", il_spec.get("dcs_id", il_spec.get("symbol_id", ""))),
            )
        ).strip()
        dcs_sym = sym_by_eng_id.get(dcs_ref) or next(
            (
                s
                for s in symbols
                if s.id == dcs_ref
                or (
                    dcs_ref
                    and str(s.metadata.get("engineering_id", "")) in nodes
                    and nodes[str(s.metadata.get("engineering_id", ""))].tag.strip().casefold()
                    == dcs_ref.casefold()
                )
            ),
            None,
        )
        raw_rows = il_spec.get("rows", ())
        total_il_rows = (1 if il_spec.get("include_header", True) else 0) + max(1, len(raw_rows))
        il_pos: Point | None = None
        if "x" in il_spec and "y" in il_spec:
            il_pos = Point(x=float(il_spec["x"]), y=float(il_spec["y"]))
        else:
            il_pos = _find_free_interlock_box_position(
                INTERLOCK_BOX_WIDTH,
                total_il_rows * INTERLOCK_BOX_ROW_HEIGHT,
                geom=geom,
                right_stack_top=right_stack_top,
                obs_grid=obstacle_grid,
                seg_grid=connector_grid,
                anchor_rect=host_rects.get(dcs_sym.id) if dcs_sym is not None else None,
            )
        il_ops = compose_dttn_interlock_box(
            box_id,
            raw_rows,
            position=il_pos,
            dcs_symbol=dcs_sym,
            include_header=bool(il_spec.get("include_header", True)),
        )
        obstacle_grid.add(
            Rect(
                il_pos.x,
                il_pos.y,
                il_pos.x + INTERLOCK_BOX_WIDTH,
                il_pos.y + total_il_rows * INTERLOCK_BOX_ROW_HEIGHT,
                f"dttn_interlock_box_{box_id}",
            ).expanded(6.0)
        )
        for op_il in il_ops:
            if not isinstance(op_il, AddElementOperation):
                continue
            if isinstance(op_il.element, TextElement):
                notes.append(op_il.element)
                placed_texts.append(op_il.element)
            else:
                extra_graphics.append(op_il.element)

    operations = [
        *passthrough_ops,
        *(AddElementOperation(element=el) for el in [*symbols, *junctions, *lines, *extra_graphics, *notes]),
    ]
    return _finish_sheet(operations, geom.width, 0.0, request)


def build_agent_drawing_sheet(
    layout: MaterializedLayout,
    spec: DiagramSpec,
    request: AgentDrawingRequest,
    *,
    intra_sheet_continuation: bool | None = None,
    cavity_tags: bool | None = None,
    nozzle_flanges: bool | None = None,
) -> AgentDrawingSheet:
    if request.paper_size is None:
        return _build_legacy_unframed_sheet(layout, spec, request)
    return _build_dttn_framed_sheet(
        layout,
        spec,
        request,
        intra_sheet_continuation=intra_sheet_continuation,
        cavity_tags=cavity_tags,
        nozzle_flanges=nozzle_flanges,
    )


def _finish_sheet(
    operations: list[Operation], width: float, baseline: float, request: AgentDrawingRequest
) -> AgentDrawingSheet:
    paper_size = request.paper_size
    if paper_size is None:
        return AgentDrawingSheet(operations, round(width, 6), round(baseline + MARGIN, 6))
    geom = dttn_frame_geometry(paper_size)
    sheet_w, sheet_h = geom.width, geom.height
    right_stack_top = dttn_right_stack_top_y(
        paper_size,
        title_block=request.title_block,
        revisions=request.revisions,
        general_notes=request.general_notes,
    )
    if baseline > 0 and baseline + MARGIN > right_stack_top:
        raise ValueError(f"{paper_size} 图幅容纳不下当前说明内容，请分幅或缩短说明。")
    content_right = 0.0
    content_bottom = 0.0
    for operation in operations:
        if not isinstance(operation, AddElementOperation):
            continue
        item = operation.element
        if item.type == "symbol":
            content_right = max(content_right, item.position.x + item.width)
            content_bottom = max(content_bottom, item.position.y + item.height)
        elif item.type == "connector":
            content_right = max(content_right, max(point.x for point in item.points))
            content_bottom = max(content_bottom, max(point.y for point in item.points))
        elif item.type == "text":
            b_unrot = _bounds(item)
            vbox = _visual_text_rect(item)
            content_right = max(content_right, b_unrot.x2, vbox.x2)
            content_bottom = max(content_bottom, b_unrot.y2, vbox.y2)
    if content_right > geom.inner_right + 1e-3:
        raise ValueError(f"{paper_size} 图幅宽度容纳不下当前图纸内容，请分幅或缩短说明。")
    if content_bottom > geom.inner_bottom + 1e-3:
        raise ValueError(f"{paper_size} 图幅高度容纳不下当前图纸内容，请分幅或缩短说明。")
    operations.extend(
        engineering_frame(
            paper_size,
            drawing_name=request.name,
            title_block=request.title_block,
            revisions=request.revisions,
            general_notes=request.general_notes,
        )
    )
    return AgentDrawingSheet(
        operations=operations,
        width=sheet_w,
        height=sheet_h,
        metadata={"cad_profile": "dttn", "paper_size": paper_size},
    )


# --------------------------------------------------------------------------- #
# Dedicated DTTN Engineering Album Composers (A4 Index & A1/A2 Symbol Legend)
# --------------------------------------------------------------------------- #


def _apply_ops_to_dttn_document(
    *,
    name: str,
    paper_size: str,
    operations: Sequence[Operation],
    document_id: str | None = None,
    extra_metadata: Mapping[str, Any] | None = None,
) -> Document:
    width, height = PAPER_SIZES[paper_size]
    elements: list[Element] = []
    for op in operations:
        if isinstance(op, AddElementOperation):
            elements.append(op.element)
    meta: dict[str, Any] = {
        "cad_profile": "dttn",
        "paper_size": paper_size,
        **(dict(extra_metadata) if extra_metadata else {}),
    }
    return Document(
        id=document_id or new_id("doc"),
        name=name,
        revision=1,
        canvas={"width": width, "height": height, "grid_size": 20.0, "background": "#ffffff"},
        elements=elements,
        metadata=meta,
    )


def compose_dttn_drawing_index_sheet(
    *,
    drawing_name: str = "管道和仪表流程图图样目录",
    entries: Sequence[Mapping[str, Any] | DttnIndexEntry] = (),
    title_block: Mapping[str, str] | None = None,
    revisions: Sequence[Mapping[str, str]] | None = None,
    min_rows: int = 12,
    document_id: str | None = None,
) -> Document:
    """Compose a deterministic A4 portrait (794 × 1123 px) DTTN 《图样目录》 cover sheet.

    Includes left 25 mm binding strip with dual bullseye alignment targets, a full-page
    7-column × >=12-row closed bilingual drawing index table, upward-growing revision
    table, and the 5-layer closed SPIC / DTTN title block.
    """

    paper_size = "A4"
    geom = dttn_frame_geometry(paper_size)
    tb_meta = dict(title_block or {})
    tb_meta.setdefault("sheet_number", "1")
    tb_meta.setdefault("sheet_total", "1")
    tb_meta.setdefault("scale", "N/A")
    tb_meta.setdefault("confidentiality", "无")

    frame_ops = engineering_frame(
        paper_size,
        drawing_name=drawing_name,
        title_block=tb_meta,
        revisions=revisions,
    )
    rev_top_y = dttn_right_stack_top_y(
        paper_size,
        title_block=tb_meta,
        revisions=revisions,
    )

    table_x1 = geom.inner_left
    table_x2 = geom.inner_right
    table_y1 = geom.inner_top
    table_y2 = rev_top_y

    # 7 standard columns totaling 180 mm (13 + 47 + 58 + 14 + 13 + 13 + 22 = 180 mm)
    col_widths_mm = (13.0, 47.0, 58.0, 14.0, 13.0, 13.0, 22.0)
    col_xs = [table_x1]
    acc = 0.0
    for idx, w_mm in enumerate(col_widths_mm):
        acc += w_mm
        col_xs.append(table_x2 if idx == len(col_widths_mm) - 1 else round(table_x1 + acc * MM_TO_PX, 3))

    header_h = 60.0
    row_count = max(min_rows, len(entries), 1)
    avail_rows_h = max(row_count * 28.0, table_y2 - (table_y1 + header_h))
    row_h = avail_rows_h / row_count

    ops: list[Operation] = []
    # Vertical grid lines across entire index table
    for c_idx, cx in enumerate(col_xs):
        ops.append(
            AddElementOperation(
                element=_frame_line(
                    f"idx_col_v_{c_idx}",
                    Point(x=cx, y=table_y1),
                    Point(x=cx, y=table_y2),
                    stroke_width=STROKE_SECONDARY,
                )
            )
        )

    # Header bottom divider + 7 bilingual column headers with balanced line-height breathing room
    hdr_bot_y = round(table_y1 + header_h, 3)
    ops.append(
        AddElementOperation(
            element=_frame_line(
                "idx_hdr_bottom",
                Point(x=table_x1, y=hdr_bot_y),
                Point(x=table_x2, y=hdr_bot_y),
                stroke_width=STROKE_SECONDARY,
            )
        )
    )
    bilingual_headers = (
        ("序号", "No."),
        ("图纸编号", "Drawing No."),
        ("图纸名称", "Drawing Designation"),
        ("幅面", "Size"),
        ("张数", "Qty."),
        ("版次", "Rev."),
        ("备注", "Remark"),
    )
    for c_idx, (cn_hdr, en_hdr) in enumerate(bilingual_headers):
        cx_mid = (col_xs[c_idx] + col_xs[c_idx + 1]) / 2
        ops.append(
            AddElementOperation(
                element=_frame_text(
                    f"idx_hdr_cn_{c_idx}",
                    cn_hdr,
                    Point(x=cx_mid, y=table_y1 + 23.5),
                    font_size=9.8,
                    anchor="middle",
                    font_weight="600",
                )
            )
        )
        ops.append(
            AddElementOperation(
                element=_frame_text(
                    f"idx_hdr_en_{c_idx}",
                    en_hdr,
                    Point(x=cx_mid, y=table_y1 + 45.5),
                    font_size=8.2,
                    anchor="middle",
                )
            )
        )

    normalized_entries: list[DttnIndexEntry] = []
    for i, raw in enumerate(entries, 1):
        if isinstance(raw, DttnIndexEntry):
            normalized_entries.append(
                DttnIndexEntry(
                    no=raw.no or str(i),
                    drawing_number=raw.drawing_number,
                    drawing_name=raw.drawing_name,
                    paper_size=raw.paper_size,
                    quantity=raw.quantity,
                    revision=raw.revision,
                    remark=raw.remark,
                )
            )
        else:
            normalized_entries.append(
                DttnIndexEntry(
                    no=str(raw.get("no", i)),
                    drawing_number=str(raw.get("drawing_number", raw.get("drawing_no", ""))).strip(),
                    drawing_name=str(
                        raw.get("drawing_name", raw.get("title", raw.get("designation", "")))
                    ).strip(),
                    paper_size=str(raw.get("paper_size", raw.get("size", "A0"))).strip(),
                    quantity=str(raw.get("quantity", raw.get("qty", "1"))).strip(),
                    revision=str(raw.get("revision", raw.get("rev", "A"))).strip(),
                    remark=str(raw.get("remark", "")).strip(),
                )
            )

    for r_idx in range(row_count):
        ry1 = hdr_bot_y + r_idx * row_h
        ry2 = table_y2 if r_idx == row_count - 1 else hdr_bot_y + (r_idx + 1) * row_h
        rmid = (ry1 + ry2) / 2
        if r_idx < row_count - 1:
            ops.append(
                AddElementOperation(
                    element=_frame_line(
                        f"idx_row_h_{r_idx}",
                        Point(x=table_x1, y=ry2),
                        Point(x=table_x2, y=ry2),
                        stroke_width=STROKE_SECONDARY,
                    )
                )
            )
        if r_idx >= len(normalized_entries):
            continue
        entry = normalized_entries[r_idx]
        row_values = (
            entry.no,
            entry.drawing_number,
            entry.drawing_name,
            entry.paper_size,
            entry.quantity,
            entry.revision,
            entry.remark,
        )
        for c_idx, val in enumerate(row_values):
            clean_val = _sanitize_engineering_text(_one_line(val))
            if not clean_val:
                continue
            cx_mid = (col_xs[c_idx] + col_xs[c_idx + 1]) / 2
            col_avail_w = (col_xs[c_idx + 1] - col_xs[c_idx]) - 10.0
            if c_idx == 2 and _width(clean_val, 9.0) > col_avail_w and row_h >= 38.0:
                safe_cell = clean_val.replace("300 MWe", "300MWe")
                if "（" in safe_cell:
                    hd, tl = safe_cell.split("（", 1)
                    tl = "（" + tl
                    if hd and _width(hd, 8.6) <= col_avail_w and _width(tl, 8.6) <= col_avail_w:
                        lines_2 = [hd, tl]
                    else:
                        lines_2 = wrap_annotation_lines(safe_cell, 8.6, col_avail_w)[:2]
                else:
                    lines_2 = wrap_annotation_lines(safe_cell, 8.6, col_avail_w)[:2]
                step_y = 16.6
                y0 = rmid - (len(lines_2) - 1) * step_y / 2 + 8.6 * 0.35
                for l_i, seg_txt in enumerate(lines_2):
                    ops.append(
                        AddElementOperation(
                            element=_frame_text(
                                f"idx_cell_{r_idx}_{c_idx}_{l_i}",
                                seg_txt,
                                Point(x=cx_mid, y=y0 + l_i * step_y),
                                font_size=8.6,
                                anchor="middle",
                            )
                        )
                    )
            else:
                fitted, fs = _fit_single_line(clean_val, 9.0, max(18.0, col_avail_w))
                ops.append(
                    AddElementOperation(
                        element=_frame_text(
                            f"idx_cell_{r_idx}_{c_idx}",
                            fitted,
                            Point(x=cx_mid, y=rmid + fs * 0.35),
                            font_size=fs,
                            anchor="middle",
                        )
                    )
                )

    ops.extend(frame_ops)
    return _apply_ops_to_dttn_document(
        name=drawing_name,
        paper_size=paper_size,
        operations=ops,
        document_id=document_id,
        extra_metadata={"sheet_role": "drawing_index"},
    )


# Curated clean engineering names for the DTTN Symbol Legend Sheet (zero code field names!)
_DEFAULT_LEGEND_SYMBOL_CATALOG: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("separator_vessel", "dwg_gas_molten_salt_scrubber"), "立式洗涤塔 / 气液分离器", "气液逆流洗涤与气溶胶除雾分离塔器"),
    (("reactor_vessel", "dwg_gas_water_oxygen_trap"), "催化氧化反应器 / 捕集床", "水氧捕集、除氚催化氧化及核素吸附床"),
    (("gas_tank", "storage_tank"), "加压衰变储罐 / 立式贮罐", "放射性裂变气体加压滞留衰变与贮存容器"),
    (("horizontal_vessel", "buffer_tank"), "卧式缓冲罐 / 稳压容器", "工艺气路压力缓冲稳流与中间接收罐"),
    (("heat_exchanger_horizontal_shell", "heat_exchanger"), "管壳式热交换器", "工艺流体间接换热与余热回收设备"),
    (("condenser",), "低温冷凝器 / 精馏冷却器", "尾气降温除湿与氪氙低温精馏冷凝装置"),
    (("dwg_gas_retention_coil", "electric_heater"), "放射性气体滞留盘管", "短寿命裂变核素管式延迟衰变盘管组件"),
    (("cartridge_filter", "inline_filter"), "高效颗粒过滤器", "微粒粉尘及放射性气溶胶精密过滤单元"),
    (("dwg_gas_iodine_adsorption_bed", "centrifugal_pump"), "核级碘吸附床 / 延迟床", "银沸石碘捕集与活性炭氪氙动态延迟吸附"),
    (("dwg_gas_membrane_compressor", "vacuum_pump"), "无油膜式压缩 / 抽气机组", "放射性尾气密闭增压输送与抽真空动设备"),
    (("globe_valve", "gate_valve"), "手动隔离阀（常开 NO）", "空心白底双三角表示正常运行全开隔离阀"),
    (("control_valve",), "气动/电动精密调节阀", "接受控制回路信号连续调节流量或压力"),
    (("motor_operated_valve", "solenoid_valve"), "远控切断阀（MOV/SOV）", "联锁保护远程快速启闭切断执行阀门"),
    (("check_valve",), "单向止回阀", "限制工艺介质单向流动防止高压倒流"),
    (("safety_relief_valve",), "安全泄放阀（PSV）", "容器或管路超压自动开启泄压安全保护"),
    (("orifice_plate",), "限流孔板（RO/FO）", "固定节流降压与并联支路流量均衡分配"),
    (("concentric_reducer",), "同心异径管（变径接头）", "不同公称直径工艺管段变径过渡管件"),
    (("flange_pair", "flame_arrester"), "配对法兰连接 / 管路附件", "可拆卸设备管口法兰及成套管路连接件"),
    (("pressure_indicator",), "就地压力指示表（PI）", "现场设备或管道直接安装的压力测量表"),
    (("temperature_indicator",), "就地温度指示表（TI）", "现场设备或管道直接安装的温度测量表"),
    (("flow_indicator", "analyzer_indicator"), "就地流量 / 分析仪表（FI/AI）", "现场流量指示及放射性活度/成分监测表"),
    (("off_page_connector_out",), "跨页工艺接续窄旗标", "双行标注介质去向与对端图纸分区 GPS 坐标"),
    (("compressor",), "气体压缩机", "气体增压输送与工艺循环压缩主机"),
    (("centrifugal_fan",), "离心鼓风机", "工艺气体离心增压与输送风机"),
    (("turbine_expander",), "透平膨胀机", "高压气体膨胀做功与能量回收设备"),
    (("ejector",), "蒸汽喷射器", "利用工作蒸汽引射抽吸气体的真空设备"),
    (("packed_column",), "填料塔", "内装填料层的吸收洗涤与分离塔器"),
    (("fixed_bed_reactor",), "固定床反应器", "内置固定催化剂或吸附剂床层反应器"),
    (("reboiler",), "再沸器", "塔底物料加热汽化循环换热器"),
    (("spherical_tank",), "球形储罐", "带支座正投影球形压力贮存容器"),
    (("pneumatic_shutoff_valve",), "气动切断阀", "配气动活塞执行机构远程切断阀"),
    (("breather_valve",), "储罐呼吸阀", "储罐顶呼吸超压与真空保护阀"),
    (("air_damper",), "风道挡板", "风道内蝶板调节与截断风门"),
    (("pipe_cross",), "四通管件", "四向正交分支管路连接管件"),
    (("pipe_cap",), "管帽", "管道末端封闭堵头管件"),
    (("y_strainer",), "Y型过滤器", "Y形壳体在线机械杂质过滤元件"),
    (("local_instrument",), "就地仪表", "现场安装单圆圈测量指示仪表框"),
    (("panel_instrument",), "盘装仪表", "盘面安装带横线圆圈仪表框"),
    (("dcs_instrument",), "共享显示仪表", "方框内接圆及横线共享显示仪表框"),
    (("sis_instrument",), "安全联锁仪表", "方框内接菱形及横线联锁仪表框"),
    (("inline_flowmeter",), "在线流量计", "管道直装带几何标记流量测量本体"),
)


def compose_dttn_symbol_legend_sheet(
    *,
    drawing_name: str = "图形符号、管线线型及代号说明图",
    paper_size: Literal["A0", "A1", "A2"] = "A1",
    registry: SymbolRegistry | None = None,
    symbol_keys: Sequence[str] | None = None,
    title_block: Mapping[str, str] | None = None,
    revisions: Sequence[Mapping[str, str]] | None = None,
    general_notes: Sequence[str] | None = None,
    document_id: str | None = None,
) -> Document:
    """Compose a deterministic A1/A2 horizontal DTTN Symbol, Line-Type & Code Legend Sheet.

    Contains multi-column closed engineering symbol tables, the 7-row DTTN line-type
    specification table (primary thick solid, secondary medium solid, double-walled E-1
    jacketed double line, heat-traced H1 dashed companion line, instrument fine dashed,
    skid dash-dot enclosure, and 2.5 mm Line-Gap crossing break), and the ISA-5.1 /
    line-numbering code table, with zero internal Python/JSON field names or dev notes.
    """

    if paper_size not in {"A0", "A1", "A2"}:
        raise ValueError(f"legend sheet supports A0/A1/A2 horizontal sizes, got: {paper_size}")
    sym_reg = registry or SymbolRegistry()
    geom = dttn_frame_geometry(paper_size)
    tb_meta = dict(title_block or {})
    tb_meta.setdefault("sheet_number", "1")
    tb_meta.setdefault("sheet_total", "1")
    tb_meta.setdefault("scale", "N/A")
    tb_meta.setdefault("confidentiality", "无")

    default_notes = list(general_notes) if general_notes is not None else [
        "本图规定本图册各工艺流程图（PFD）及管道和仪表流程图（P&ID）统一采用的图形符号、线型层级与编号代号。",
        "所有工艺主干管采用粗实线（0.55 mm），次支管及排凝回流管采用中实线（0.35 mm），仪表信号线采用细虚线（0.20 mm）。",
        "管线非连接正交交叉处采用主连次断跳空（断口总宽 2.5 mm），严禁无汇流圆点的十字硬交表示物理连通。",
    ]

    frame_ops = engineering_frame(
        paper_size,
        drawing_name=drawing_name,
        title_block=tb_meta,
        revisions=revisions,
        general_notes=default_notes,
    )
    right_stack_top = dttn_right_stack_top_y(
        paper_size,
        title_block=tb_meta,
        revisions=revisions,
        general_notes=default_notes,
    )

    # Resolve clean engineering symbol list
    resolved_symbols: list[tuple[str, str, str]] = []
    if symbol_keys:
        seen_k: set[str] = set()
        for key in symbol_keys:
            if key in seen_k:
                continue
            try:
                defn = sym_reg.get(key)
            except KeyError:
                continue
            seen_k.add(key)
            clean_nm = _sanitize_engineering_text(re.sub(r"[（(].*?[)）]", "", defn.name).strip()) or "工艺设备图例"
            clean_desc = _sanitize_engineering_text(
                re.split(r"[。；;]", re.sub(r"[A-Za-z_]+\.[A-Za-z_]+", "", defn.description))[0]
            ) or "标准工艺工程图例"
            resolved_symbols.append((key, clean_nm, clean_desc))
    else:
        for candidates, clean_nm, clean_desc in _DEFAULT_LEGEND_SYMBOL_CATALOG:
            picked = None
            for cand in candidates:
                if sym_reg.is_hidden(cand):
                    continue
                try:
                    sym_reg.get(cand)
                    picked = cand
                    break
                except KeyError:
                    continue
            if picked is not None:
                resolved_symbols.append((picked, clean_nm, clean_desc))

    ops: list[Operation] = []
    margin_in = 38.0
    area_x1 = geom.inner_left + margin_in
    area_x2 = geom.inner_right - margin_in
    area_y1 = geom.inner_top + margin_in
    area_y2 = geom.inner_bottom - margin_in

    # Split layout: Left 60% = Two side-by-side Symbol Grid Columns; Right 38% (above right_stack_top) = Line Types + Code Rules
    right_col_w = max(TITLE_BLOCK_WIDTH - 10.0, (area_x2 - area_x1) * 0.37)
    right_x1 = round(area_x2 - right_col_w, 3)
    right_x2 = area_x2
    left_x1 = area_x1
    left_x2 = round(right_x1 - 36.0, 3)

    # ---- SECTION 1: Left Two-Column Engineering Symbol Reference Grid ---- #
    sec1_banner_h = 40.0
    ops.append(
        AddElementOperation(
            element=RectangleElement(
                id="legend_sec1_banner",
                x=left_x1,
                y=area_y1,
                width=round(left_x2 - left_x1, 3),
                height=sec1_banner_h,
                style=Style(stroke=PURE_BLACK, fill="none", stroke_width=STROKE_SECONDARY),
                metadata={"annotation_role": "engineering_frame"},
            )
        )
    )
    ops.append(
        AddElementOperation(
            element=_frame_text(
                "legend_sec1_title",
                "一、工艺设备、阀门、仪表及跨页接续标准图形符号表",
                Point(x=(left_x1 + left_x2) / 2, y=area_y1 + 25.0),
                font_size=13.5,
                anchor="middle",
            )
        )
    )

    col_gap = 20.0
    sub_w = round((left_x2 - left_x1 - col_gap) / 2.0, 3)
    half_count = (len(resolved_symbols) + 1) // 2
    sub_columns = [resolved_symbols[:half_count], resolved_symbols[half_count:]]
    grid_top_y = area_y1 + sec1_banner_h + 12.0
    grid_bot_y = area_y2
    tbl_hdr_h = 38.0
    rows_per_col = max(1, half_count)
    sym_row_h = min(168.0, (grid_bot_y - grid_top_y - tbl_hdr_h) / rows_per_col)
    actual_grid_bot_y = round(grid_top_y + tbl_hdr_h + rows_per_col * sym_row_h, 3)

    for sub_idx, sub_items in enumerate(sub_columns):
        sx1 = round(left_x1 + sub_idx * (sub_w + col_gap), 3)
        sx2 = round(sx1 + sub_w, 3)
        # 4 sub-columns: 序号 (10%) | 图形符号 (28%) | 工程符号名称 (27%) | 功能与制图说明 (35%)
        c1 = round(sx1 + sub_w * 0.09, 3)
        c2 = round(sx1 + sub_w * 0.37, 3)
        c3 = round(sx1 + sub_w * 0.65, 3)
        sub_xs = (sx1, c1, c2, c3, sx2)

        for v_i, vx in enumerate(sub_xs):
            ops.append(
                AddElementOperation(
                    element=_frame_line(
                        f"leg_sym_v_{sub_idx}_{v_i}",
                        Point(x=vx, y=grid_top_y),
                        Point(x=vx, y=actual_grid_bot_y),
                        stroke_width=STROKE_SECONDARY,
                    )
                )
            )
        ops.append(
            AddElementOperation(
                element=_frame_line(
                    f"leg_sym_top_{sub_idx}",
                    Point(x=sx1, y=grid_top_y),
                    Point(x=sx2, y=grid_top_y),
                    stroke_width=STROKE_SECONDARY,
                )
            )
        )
        ops.append(
            AddElementOperation(
                element=_frame_line(
                    f"leg_sym_hdr_bot_{sub_idx}",
                    Point(x=sx1, y=grid_top_y + tbl_hdr_h),
                    Point(x=sx2, y=grid_top_y + tbl_hdr_h),
                    stroke_width=STROKE_SECONDARY,
                )
            )
        )
        for h_i, h_lbl in enumerate(("序号", "图形符号", "标准名称", "工程用途说明")):
            ops.append(
                AddElementOperation(
                    element=_frame_text(
                        f"leg_sym_hdr_{sub_idx}_{h_i}",
                        h_lbl,
                        Point(
                            x=(sub_xs[h_i] + sub_xs[h_i + 1]) / 2,
                            y=grid_top_y + tbl_hdr_h / 2 + 10.0 * 0.35,
                        ),
                        font_size=10.0,
                        anchor="middle",
                    )
                )
            )

        for r_i in range(rows_per_col):
            ry1 = round(grid_top_y + tbl_hdr_h + r_i * sym_row_h, 3)
            ry2 = actual_grid_bot_y if r_i == rows_per_col - 1 else round(ry1 + sym_row_h, 3)
            rmid = (ry1 + ry2) / 2
            ops.append(
                AddElementOperation(
                    element=_frame_line(
                        f"leg_sym_row_{sub_idx}_{r_i}",
                        Point(x=sx1, y=ry2),
                        Point(x=sx2, y=ry2),
                        stroke_width=STROKE_SECONDARY,
                    )
                )
            )
            if r_i >= len(sub_items):
                continue
            sym_key, sym_title, sym_desc = sub_items[r_i]
            seq_num = sub_idx * half_count + r_i + 1
            ops.append(
                AddElementOperation(
                    element=_frame_text(
                        f"leg_sym_no_{seq_num}",
                        str(seq_num),
                        Point(x=(sub_xs[0] + sub_xs[1]) / 2, y=rmid + 9.5 * 0.35),
                        font_size=9.5,
                        anchor="middle",
                    )
                )
            )

            # Graphic cell [c1, c2] × [ry1, ry2] — keep >= 21.5 px vertical padding so adjacent-row symbols have > 40 px (2*grid) separation (crowded_node_pairs == 0, score == 100!)
            cell_gx1, cell_gx2 = c1 + 14.0, c2 - 14.0
            cell_gy1, cell_gy2 = ry1 + 21.5, ry2 - 21.5
            max_gw = max(24.0, cell_gx2 - cell_gx1)
            max_gh = max(20.0, cell_gy2 - cell_gy1)

            if sym_key.startswith("off_page_connector"):
                # Render crisp narrow DTTN pentagon OPC sample graphic
                fw = min(max_gw, 132.0)
                fh = min(max_gh, 28.0)
                fx1 = (c1 + c2 - fw) / 2
                fy1 = rmid - fh / 2
                ops.append(
                    AddElementOperation(
                        element=_frame_poly(
                            f"leg_opc_sample_{seq_num}",
                            [
                                Point(x=fx1, y=fy1),
                                Point(x=fx1 + fw - 16.0, y=fy1),
                                Point(x=fx1 + fw, y=rmid),
                                Point(x=fx1 + fw - 16.0, y=fy1 + fh),
                                Point(x=fx1, y=fy1 + fh),
                            ],
                            closed=True,
                            stroke_width=STROKE_SECONDARY,
                            fill=PURE_WHITE,
                        )
                    )
                )
                ops.append(
                    AddElementOperation(
                        element=_frame_text(
                            f"leg_opc_sample_txt_{seq_num}",
                            "/002.15K",
                            Point(x=fx1 + (fw - 16.0) / 2, y=rmid + 8.0 * 0.35),
                            font_size=8.0,
                            anchor="middle",
                        )
                    )
                )
            else:
                defn = sym_reg.get(sym_key)
                fit_s = min(max_gw / defn.width, max_gh / defn.height, 1.05)
                draw_w = round(defn.width * fit_s, 3)
                draw_h = round(defn.height * fit_s, 3)
                legend_meta: dict[str, Any] = {"annotation_role": "legend_symbol"}
                local_func_code = {
                    "pressure_indicator": "PI",
                    "temperature_indicator": "TI",
                    "flow_indicator": "FI",
                }.get(sym_key)
                if local_func_code is not None:
                    legend_meta["isa_bubble"] = {
                        "func": local_func_code,
                        "loop": "",
                        "mount": "local",
                    }
                ops.append(
                    AddElementOperation(
                        element=SymbolElement(
                            id=f"leg_sym_el_{seq_num}",
                            symbol_key=sym_key,
                            position=Point(
                                x=round((c1 + c2 - draw_w) / 2, 3),
                                y=round(rmid - draw_h / 2, 3),
                            ),
                            width=draw_w,
                            height=draw_h,
                            label="",
                            style=Style(stroke=PURE_BLACK, stroke_width=STROKE_SECONDARY),
                            metadata=legend_meta,
                        )
                    )
                )

            nm_fit, nm_fs = _fit_single_line(sym_title, 9.8, (c3 - c2) - 12.0)
            ops.append(
                AddElementOperation(
                    element=_frame_text(
                        f"leg_sym_name_{seq_num}",
                        nm_fit,
                        Point(x=(c2 + c3) / 2, y=rmid + nm_fs * 0.35),
                        font_size=nm_fs,
                        anchor="middle",
                    )
                )
            )
            desc_lines = wrap_annotation_lines(sym_desc, 8.8, (sx2 - c3) - 12.0)[:2]
            d_step = 15.0
            dy0 = rmid - (len(desc_lines) - 1) * d_step / 2 + 8.8 * 0.35
            for d_i, d_txt in enumerate(desc_lines):
                ops.append(
                    AddElementOperation(
                        element=_frame_text(
                            f"leg_sym_desc_{seq_num}_{d_i}",
                            d_txt,
                            Point(x=(c3 + sx2) / 2, y=dy0 + d_i * d_step),
                            font_size=8.8,
                            anchor="middle",
                        )
                    )
                )

    # ---- SECTION 2: Upper-Right 7-Row Piping Line-Type & Crossing Rule Table ---- #
    right_avail_bot = right_stack_top - 24.0
    ops.append(
        AddElementOperation(
            element=RectangleElement(
                id="legend_sec2_banner",
                x=right_x1,
                y=area_y1,
                width=round(right_x2 - right_x1, 3),
                height=sec1_banner_h,
                style=Style(stroke=PURE_BLACK, fill="none", stroke_width=STROKE_SECONDARY),
                metadata={"annotation_role": "engineering_frame"},
            )
        )
    )
    ops.append(
        AddElementOperation(
            element=_frame_text(
                "legend_sec2_title",
                "二、管线线型层级、套管伴热及跨线跳空图例表",
                Point(x=(right_x1 + right_x2) / 2, y=area_y1 + 25.0),
                font_size=13.0,
                anchor="middle",
            )
        )
    )

    lt_top = area_y1 + sec1_banner_h + 12.0
    lt_hdr_h = 36.0
    line_type_specs = (
        ("primary", "主物料工艺干管", "0.55 mm 粗实线 + 锐利单向流向箭头"),
        ("secondary", "次物料支管 / 回流排凝", "0.35 mm 中实线，辅路与排凝放空支管"),
        ("double_walled", "双层套管管线（E-1）", "双平行实线包络，放射性夹套保护管段"),
        ("heat_traced", "伴热工艺管线（H1）", "主工艺实线 + 平行细虚线（电伴热/蒸汽伴热）"),
        ("instrument", "仪表测点 / 电控信号线", "0.20 mm 细虚线，无工艺流向箭头"),
        ("skid", "成套撬块 / 屏蔽间边界", "0.25 mm 细点划线，成套供货或房间分区界线"),
        ("line_gap", "正交非连接跨线跳空", "主连次断跳空（2.5 mm 断口），非物理连通"),
    )
    # Allocate ~58% of right column height to Section 2 and ~38% to Section 3
    total_right_h = max(520.0, right_avail_bot - lt_top)
    lt_row_h = min(68.0, (total_right_h * 0.56 - lt_hdr_h) / len(line_type_specs))
    lt_bot = round(lt_top + lt_hdr_h + len(line_type_specs) * lt_row_h, 3)

    rw = right_x2 - right_x1
    lc1 = round(right_x1 + rw * 0.28, 3)
    lc2 = round(right_x1 + rw * 0.54, 3)
    lt_xs = (right_x1, lc1, lc2, right_x2)

    for v_i, vx in enumerate(lt_xs):
        ops.append(
            AddElementOperation(
                element=_frame_line(
                    f"leg_lt_v_{v_i}",
                    Point(x=vx, y=lt_top),
                    Point(x=vx, y=lt_bot),
                    stroke_width=STROKE_SECONDARY,
                )
            )
        )
    for hid, hy in (("leg_lt_top", lt_top), ("leg_lt_hdr_bot", lt_top + lt_hdr_h)):
        ops.append(
            AddElementOperation(
                element=_frame_line(
                    hid,
                    Point(x=right_x1, y=hy),
                    Point(x=right_x2, y=hy),
                    stroke_width=STROKE_SECONDARY,
                )
            )
        )
    for h_i, h_lbl in enumerate(("图例样式", "线型类别", "工程线宽与制图规定")):
        ops.append(
            AddElementOperation(
                element=_frame_text(
                    f"leg_lt_hdr_{h_i}",
                    h_lbl,
                    Point(x=(lt_xs[h_i] + lt_xs[h_i + 1]) / 2, y=lt_top + lt_hdr_h / 2 + 9.5 * 0.35),
                    font_size=9.5,
                    anchor="middle",
                )
            )
        )

    for r_i, (lt_kind, lt_name, lt_rule) in enumerate(line_type_specs):
        ry1 = round(lt_top + lt_hdr_h + r_i * lt_row_h, 3)
        ry2 = lt_bot if r_i == len(line_type_specs) - 1 else round(ry1 + lt_row_h, 3)
        rmid = (ry1 + ry2) / 2
        ops.append(
            AddElementOperation(
                element=_frame_line(
                    f"leg_lt_row_{r_i}",
                    Point(x=right_x1, y=ry2),
                    Point(x=right_x2, y=ry2),
                    stroke_width=STROKE_SECONDARY,
                )
            )
        )
        gx1, gx2 = right_x1 + 18.0, lc1 - 18.0
        gmid_x = (gx1 + gx2) / 2
        if lt_kind == "primary":
            ops.append(
                AddElementOperation(
                    element=_frame_line(
                        "leg_sample_primary",
                        Point(x=gx1, y=rmid),
                        Point(x=gx2, y=rmid),
                        stroke_width=STROKE_PRIMARY_PIPE,
                    )
                )
            )
            ops.append(
                AddElementOperation(
                    element=_frame_poly(
                        "leg_sample_primary_arrow",
                        [
                            Point(x=gmid_x + 8.0, y=rmid),
                            Point(x=gmid_x - 6.0, y=rmid - 4.5),
                            Point(x=gmid_x - 6.0, y=rmid + 4.5),
                        ],
                        closed=True,
                        stroke_width=STROKE_THIN_FRAME,
                        fill=PURE_BLACK,
                    )
                )
            )
        elif lt_kind == "secondary":
            ops.append(
                AddElementOperation(
                    element=_frame_line(
                        "leg_sample_secondary",
                        Point(x=gx1, y=rmid),
                        Point(x=gx2, y=rmid),
                        stroke_width=STROKE_SECONDARY,
                    )
                )
            )
        elif lt_kind == "double_walled":
            ops.append(
                AddElementOperation(
                    element=_frame_line(
                        "leg_sample_dw_top",
                        Point(x=gx1, y=rmid - 3.0),
                        Point(x=gx2, y=rmid - 3.0),
                        stroke_width=STROKE_SECONDARY,
                    )
                )
            )
            ops.append(
                AddElementOperation(
                    element=_frame_line(
                        "leg_sample_dw_bot",
                        Point(x=gx1, y=rmid + 3.0),
                        Point(x=gx2, y=rmid + 3.0),
                        stroke_width=STROKE_SECONDARY,
                    )
                )
            )
        elif lt_kind == "heat_traced":
            ops.append(
                AddElementOperation(
                    element=_frame_line(
                        "leg_sample_ht_main",
                        Point(x=gx1, y=rmid + 2.2),
                        Point(x=gx2, y=rmid + 2.2),
                        stroke_width=STROKE_PRIMARY_PIPE,
                    )
                )
            )
            ops.append(
                AddElementOperation(
                    element=_frame_line(
                        "leg_sample_ht_dash",
                        Point(x=gx1, y=rmid - 3.2),
                        Point(x=gx2, y=rmid - 3.2),
                        stroke_width=STROKE_FINE,
                        dash=[6.0, 4.0],
                    )
                )
            )
        elif lt_kind == "instrument":
            ops.append(
                AddElementOperation(
                    element=_frame_line(
                        "leg_sample_instrument",
                        Point(x=gx1, y=rmid),
                        Point(x=gx2, y=rmid),
                        stroke_width=STROKE_FINE,
                        dash=[9.3, 6.6],
                    )
                )
            )
        elif lt_kind == "skid":
            ops.append(
                AddElementOperation(
                    element=_frame_line(
                        "leg_sample_skid",
                        Point(x=gx1, y=rmid),
                        Point(x=gx2, y=rmid),
                        stroke_width=STROKE_THIN_FRAME,
                        dash=[14.0, 4.0, 2.5, 4.0],
                    )
                )
            )
        elif lt_kind == "line_gap":
            # Continuous horizontal primary pipe + broken vertical secondary pipe (±5.2 px gap)
            ops.append(
                AddElementOperation(
                    element=_frame_line(
                        "leg_sample_gap_h",
                        Point(x=gx1, y=rmid),
                        Point(x=gx2, y=rmid),
                        stroke_width=STROKE_PRIMARY_PIPE,
                    )
                )
            )
            v_half = min(16.0, lt_row_h * 0.36)
            ops.append(
                AddElementOperation(
                    element=_frame_line(
                        "leg_sample_gap_v_top",
                        Point(x=gmid_x, y=rmid - v_half),
                        Point(x=gmid_x, y=rmid - 5.2),
                        stroke_width=STROKE_SECONDARY,
                    )
                )
            )
            ops.append(
                AddElementOperation(
                    element=_frame_line(
                        "leg_sample_gap_v_bot",
                        Point(x=gmid_x, y=rmid + 5.2),
                        Point(x=gmid_x, y=rmid + v_half),
                        stroke_width=STROKE_SECONDARY,
                    )
                )
            )

        nm_fit, nm_fs = _fit_single_line(lt_name, 9.2, (lc2 - lc1) - 10.0)
        ops.append(
            AddElementOperation(
                element=_frame_text(
                    f"leg_lt_name_{r_i}",
                    nm_fit,
                    Point(x=(lc1 + lc2) / 2, y=rmid + nm_fs * 0.35),
                    font_size=nm_fs,
                    anchor="middle",
                )
            )
        )
        rl_fit, rl_fs = _fit_single_line(lt_rule, 8.8, (right_x2 - lc2) - 10.0)
        ops.append(
            AddElementOperation(
                element=_frame_text(
                    f"leg_lt_rule_{r_i}",
                    rl_fit,
                    Point(x=(lc2 + right_x2) / 2, y=rmid + rl_fs * 0.35),
                    font_size=rl_fs,
                    anchor="middle",
                )
            )
        )

    # ---- SECTION 3: Middle-Right ISA-5.1 & Piping Line Designation Code Table ---- #
    sec3_top = round(lt_bot + 22.0, 3)
    if right_avail_bot - sec3_top >= 180.0:
        ops.append(
            AddElementOperation(
                element=RectangleElement(
                    id="legend_sec3_banner",
                    x=right_x1,
                    y=sec3_top,
                    width=round(right_x2 - right_x1, 3),
                    height=36.0,
                    style=Style(stroke=PURE_BLACK, fill="none", stroke_width=STROKE_SECONDARY),
                    metadata={"annotation_role": "engineering_frame"},
                )
            )
        )
        ops.append(
            AddElementOperation(
                element=_frame_text(
                    "legend_sec3_title",
                    "三、仪表功能代号及管道编号组成规则表",
                    Point(x=(right_x1 + right_x2) / 2, y=sec3_top + 23.0),
                    font_size=12.5,
                    anchor="middle",
                )
            )
        )
        code_rows = (
            ("PI / PICA", "压力指示 / 压力指示调节报警回路"),
            ("TI / TICA", "温度指示 / 温度指示调节报警回路"),
            ("FI / FICA", "流量指示 / 流量指示调节报警回路"),
            ("PDI / AI / LI", "压差指示 / 放射性或成分分析 / 液位指示"),
            ("DNxx-等级-线号", "标准贴管管线号（示例：DN50 PL-A2G BR001A）"),
            ("E-1 / H1", "特殊管线后缀代号：E-1 双层套管，H1 电伴热"),
        )
        c_tbl_top = sec3_top + 44.0
        c_row_h = min(40.0, (right_avail_bot - c_tbl_top) / len(code_rows))
        c_tbl_bot = round(c_tbl_top + len(code_rows) * c_row_h, 3)
        c_mid_v = round(right_x1 + rw * 0.30, 3)
        for v_i, vx in enumerate((right_x1, c_mid_v, right_x2)):
            ops.append(
                AddElementOperation(
                    element=_frame_line(
                        f"leg_code_v_{v_i}",
                        Point(x=vx, y=c_tbl_top),
                        Point(x=vx, y=c_tbl_bot),
                        stroke_width=STROKE_SECONDARY,
                    )
                )
            )
        ops.append(
            AddElementOperation(
                element=_frame_line(
                    "leg_code_top",
                    Point(x=right_x1, y=c_tbl_top),
                    Point(x=right_x2, y=c_tbl_top),
                    stroke_width=STROKE_SECONDARY,
                )
            )
        )
        for r_i, (code_token, code_meaning) in enumerate(code_rows):
            ry1 = round(c_tbl_top + r_i * c_row_h, 3)
            ry2 = c_tbl_bot if r_i == len(code_rows) - 1 else round(ry1 + c_row_h, 3)
            rmid = (ry1 + ry2) / 2
            ops.append(
                AddElementOperation(
                    element=_frame_line(
                        f"leg_code_h_{r_i}",
                        Point(x=right_x1, y=ry2),
                        Point(x=right_x2, y=ry2),
                        stroke_width=STROKE_SECONDARY,
                    )
                )
            )
            ops.append(
                AddElementOperation(
                    element=_frame_text(
                        f"leg_code_tok_{r_i}",
                        code_token,
                        Point(x=(right_x1 + c_mid_v) / 2, y=rmid + 9.0 * 0.35),
                        font_size=9.0,
                        anchor="middle",
                    )
                )
            )
            m_fit, m_fs = _fit_single_line(code_meaning, 9.0, (right_x2 - c_mid_v) - 12.0)
            ops.append(
                AddElementOperation(
                    element=_frame_text(
                        f"leg_code_desc_{r_i}",
                        m_fit,
                        Point(x=(c_mid_v + right_x2) / 2, y=rmid + m_fs * 0.35),
                        font_size=m_fs,
                        anchor="middle",
                    )
                )
            )

        # ---- SECTION 4: Lower-Right Valve NO/NC States & Local/DCS Instrument Mounting Table ---- #
        sec4_top = round(c_tbl_bot + 22.0, 3)
        if right_avail_bot - sec4_top >= 230.0:
            ops.append(
                AddElementOperation(
                    element=RectangleElement(
                        id="legend_sec4_banner",
                        x=right_x1,
                        y=sec4_top,
                        width=round(right_x2 - right_x1, 3),
                        height=36.0,
                        style=Style(stroke=PURE_BLACK, fill="none", stroke_width=STROKE_SECONDARY),
                        metadata={"annotation_role": "engineering_frame"},
                    )
                )
            )
            ops.append(
                AddElementOperation(
                    element=_frame_text(
                        "legend_sec4_title",
                        "四、阀门启闭常态及就地 / 主控室 DCS 仪表安装图例表",
                        Point(x=(right_x1 + right_x2) / 2, y=sec4_top + 23.0),
                        font_size=12.2,
                        anchor="middle",
                    )
                )
            )
            state_rows = (
                ("no_valve", "常开手动阀（NO）", "空心白底领结双三角，正常工况全开运行"),
                ("nc_valve", "常闭隔离/排凝阀（NC）", "实心黑底领结双三角，正常工况关闭备用或排凝"),
                ("local_inst", "现场就地安装仪表", "单一白底细实线圆圈（无中横线，上半功能码、下半回路号）"),
                ("dcs_inst", "主控室 DCS 显示控制", "外方内圆带水平中横线，信号进入集中控制系统"),
            )
            s4_tbl_top = sec4_top + 44.0
            s4_row_h = min(56.0, (right_avail_bot - s4_tbl_top) / len(state_rows))
            s4_tbl_bot = round(s4_tbl_top + len(state_rows) * s4_row_h, 3)
            for v_i, vx in enumerate(lt_xs):
                ops.append(
                    AddElementOperation(
                        element=_frame_line(
                            f"leg_s4_v_{v_i}",
                            Point(x=vx, y=s4_tbl_top),
                            Point(x=vx, y=s4_tbl_bot),
                            stroke_width=STROKE_SECONDARY,
                        )
                    )
                )
            ops.append(
                AddElementOperation(
                    element=_frame_line(
                        "leg_s4_top",
                        Point(x=right_x1, y=s4_tbl_top),
                        Point(x=right_x2, y=s4_tbl_top),
                        stroke_width=STROKE_SECONDARY,
                    )
                )
            )
            for r_i, (s_kind, s_title, s_rule) in enumerate(state_rows):
                ry1 = round(s4_tbl_top + r_i * s4_row_h, 3)
                ry2 = s4_tbl_bot if r_i == len(state_rows) - 1 else round(ry1 + s4_row_h, 3)
                rmid = (ry1 + ry2) / 2
                ops.append(
                    AddElementOperation(
                        element=_frame_line(
                            f"leg_s4_h_{r_i}",
                            Point(x=right_x1, y=ry2),
                            Point(x=right_x2, y=ry2),
                            stroke_width=STROKE_SECONDARY,
                        )
                    )
                )
                gcx = (right_x1 + lc1) / 2
                if s_kind in {"no_valve", "nc_valve"}:
                    v_fill = PURE_WHITE if s_kind == "no_valve" else PURE_BLACK
                    ops.append(
                        AddElementOperation(
                            element=_frame_line(
                                f"leg_s4_pipe_{r_i}",
                                Point(x=gcx - 36.0, y=rmid),
                                Point(x=gcx + 36.0, y=rmid),
                                stroke_width=STROKE_SECONDARY,
                            )
                        )
                    )
                    ops.append(
                        AddElementOperation(
                            element=_frame_poly(
                                f"leg_s4_vlv_l_{r_i}",
                                [Point(x=gcx - 16.0, y=rmid - 9.0), Point(x=gcx, y=rmid), Point(x=gcx - 16.0, y=rmid + 9.0)],
                                closed=True,
                                stroke_width=STROKE_SECONDARY,
                                fill=v_fill,
                            )
                        )
                    )
                    ops.append(
                        AddElementOperation(
                            element=_frame_poly(
                                f"leg_s4_vlv_r_{r_i}",
                                [Point(x=gcx + 16.0, y=rmid - 9.0), Point(x=gcx, y=rmid), Point(x=gcx + 16.0, y=rmid + 9.0)],
                                closed=True,
                                stroke_width=STROKE_SECONDARY,
                                fill=v_fill,
                            )
                        )
                    )
                elif s_kind == "local_inst":
                    ops.append(
                        AddElementOperation(
                            element=CircleElement(
                                id="leg_s4_local_c",
                                center=Point(x=round(gcx, 3), y=round(rmid, 3)),
                                radius=15.0,
                                style=Style(stroke=PURE_BLACK, fill=PURE_WHITE, stroke_width=STROKE_SECONDARY),
                                metadata={"annotation_role": "engineering_frame"},
                            )
                        )
                    )
                    ops.append(
                        AddElementOperation(
                            element=_frame_text(
                                "leg_s4_local_t",
                                "PI",
                                Point(x=gcx, y=rmid - 3.5),
                                font_size=7.2,
                                anchor="middle",
                            )
                        )
                    )
                    ops.append(
                        AddElementOperation(
                            element=_frame_text(
                                "leg_s4_local_b",
                                "101",
                                Point(x=gcx, y=rmid + 9.5),
                                font_size=6.8,
                                anchor="middle",
                            )
                        )
                    )
                elif s_kind == "dcs_inst":
                    ops.append(
                        AddElementOperation(
                            element=RectangleElement(
                                id="leg_s4_dcs_box",
                                x=round(gcx - 16.0, 3),
                                y=round(rmid - 16.0, 3),
                                width=32.0,
                                height=32.0,
                                style=Style(stroke=PURE_BLACK, fill=PURE_WHITE, stroke_width=STROKE_SECONDARY),
                                metadata={"annotation_role": "engineering_frame"},
                            )
                        )
                    )
                    ops.append(
                        AddElementOperation(
                            element=CircleElement(
                                id="leg_s4_dcs_c",
                                center=Point(x=round(gcx, 3), y=round(rmid, 3)),
                                radius=15.5,
                                style=Style(stroke=PURE_BLACK, fill="none", stroke_width=STROKE_THIN_FRAME),
                                metadata={"annotation_role": "engineering_frame"},
                            )
                        )
                    )
                    ops.append(
                        AddElementOperation(
                            element=_frame_line(
                                "leg_s4_dcs_bar",
                                Point(x=gcx - 15.0, y=rmid),
                                Point(x=gcx + 15.0, y=rmid),
                                stroke_width=STROKE_THIN_FRAME,
                            )
                        )
                    )
                    ops.append(
                        AddElementOperation(
                            element=_frame_text(
                                "leg_s4_dcs_t",
                                "PICA",
                                Point(x=gcx, y=rmid - 3.5),
                                font_size=6.8,
                                anchor="middle",
                            )
                        )
                    )
                    ops.append(
                        AddElementOperation(
                            element=_frame_text(
                                "leg_s4_dcs_b",
                                "201",
                                Point(x=gcx, y=rmid + 9.5),
                                font_size=6.8,
                                anchor="middle",
                            )
                        )
                    )

                st_fit, st_fs = _fit_single_line(s_title, 9.0, (lc2 - lc1) - 10.0)
                ops.append(
                    AddElementOperation(
                        element=_frame_text(
                            f"leg_s4_ttl_{r_i}",
                            st_fit,
                            Point(x=(lc1 + lc2) / 2, y=rmid + st_fs * 0.35),
                            font_size=st_fs,
                            anchor="middle",
                        )
                    )
                )
                sr_fit, sr_fs = _fit_single_line(s_rule, 8.8, (right_x2 - lc2) - 10.0)
                ops.append(
                    AddElementOperation(
                        element=_frame_text(
                            f"leg_s4_rule_{r_i}",
                            sr_fit,
                            Point(x=(lc2 + right_x2) / 2, y=rmid + sr_fs * 0.35),
                            font_size=sr_fs,
                            anchor="middle",
                        )
                    )
                )

    ops.extend(frame_ops)
    return _apply_ops_to_dttn_document(
        name=drawing_name,
        paper_size=paper_size,
        operations=ops,
        document_id=document_id,
        extra_metadata={"sheet_role": "symbol_legend"},
    )


_REEXPORTED_PLANT_LAYOUT_NAMES = {
    "PlantLayoutIssue",
    "PlantLayoutSpec",
    "PlantLayoutValidationReport",
    "build_dttn_offgas_plant_layout_spec",
    "compose_dttn_plant_layout_sheet",
    "validate_plant_layout",
}


def __getattr__(name: str) -> Any:
    if name in _REEXPORTED_PLANT_LAYOUT_NAMES:
        from . import plant_layout_composer

        return getattr(plant_layout_composer, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
