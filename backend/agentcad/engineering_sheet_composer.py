"""Deterministic engineering sheet composition for governed Agent drawings.

The legacy DSH path keeps its original geometry when ``paper_size`` is unset. A3/A2
requests additionally receive a bordered, zoned engineering frame and a real title
block. All text measurement is delegated to :func:`annotation_text_width`.
"""

from dataclasses import dataclass
from math import hypot

from .agent_drawing import AgentDrawingRequest
from .annotation_layout import (
    Rect,
    _connector_intersects_rect,
    _parent_candidates,
    _rects_overlap,
    annotation_text_width,
    symbol_bounds,
)
from .m7_diagram_spec import DiagramSpec
from .m7_layout_materialization import MaterializedLayout
from .models import (
    AddElementOperation,
    ConnectorElement,
    LineElement,
    Operation,
    Point,
    Style,
    SymbolElement,
    TextElement,
)

MARGIN = 36.0
HEADER = 64.0
BODY_FONT = 12.0
MEASUREMENT_STYLE = Style(stroke="#38566e", dash=[5.0, 4.0])


@dataclass(frozen=True)
class AgentDrawingSheet:
    operations: list[Operation]
    width: float
    height: float


def _width(value: str, font: float) -> float:
    return annotation_text_width(value, font)


def _bounds(text: TextElement) -> Rect:
    width = _width(text.text, text.font_size)
    offset = width / 2 if text.anchor == "middle" else width if text.anchor == "end" else 0
    point = text.position
    return Rect(point.x - offset, point.y - text.font_size, point.x - offset + width,
                point.y + text.font_size * 0.35)


def _move(point: Point) -> Point:
    return Point(x=round(point.x + MARGIN, 6), y=round(point.y + HEADER, 6))


def _one_line(value: str) -> str:
    return " ".join(value.split())


def _wrap(value: str, limit: float) -> list[str]:
    lines: list[str] = []
    start = ""
    for char in value:
        if start and _width(start + char, BODY_FONT) > limit:
            lines.append(start)
            start = ""
        start += char
    return [*lines, start]


def build_agent_drawing_sheet(
    layout: MaterializedLayout, spec: DiagramSpec, request: AgentDrawingRequest
) -> AgentDrawingSheet:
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
            measurement = any(nodes[node].kind == "instrument" for node in
                              (edge.source_engineering_id, edge.target_engineering_id))
            has_instruments |= measurement
            points = [_move(point) for point in item.points]
            assert item.source is not None and item.target is not None
            lines.append(item.model_copy(update={
                "points": points, "source": item.source.model_copy(update={"point": points[0]}),
                "target": item.target.model_copy(update={"point": points[-1]}),
                "style": MEASUREMENT_STYLE if measurement else item.style,
            }))

    def clear(text: TextElement) -> bool:
        rect = _bounds(text).expanded(3)
        return rect.x1 >= MARGIN / 2 and rect.y1 >= HEADER and not any(
            _rects_overlap(rect, obstacle) for obstacle in obstacles
        ) and not any(_connector_intersects_rect(line, rect) for line in lines)

    def place(text: TextElement) -> None:
        notes.append(text)
        obstacles.append(_bounds(text).expanded(3))

    # Attach each name and tag to its own symbol. Geometry comes exclusively from the engine.
    for symbol in symbols:
        node = nodes[symbol.metadata["engineering_id"]]
        label = TextElement(id=f"{symbol.id}__caption", position=symbol.position,
                            font_size=BODY_FONT, text=f"{node.tag.strip()}  {_one_line(node.name)}",
                            metadata={"subject_element_id": symbol.id})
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
        descriptions.append(f"{ref}{original_tag}  {start} → {end}　{_one_line(request.pipe_notes[edge.engineering_id])}")
        candidates = _line_captions(line, ref)
        available = next((candidate for candidate in candidates if clear(candidate)), None)
        if available is None:
            raise ValueError(f"「{start} → {end}」附近没有足够空间显示管线编号，请分幅。")
        place(available)

    route_points = [point for line in lines for point in line.points]
    title = _one_line(request.name)
    width = max(
        540, _width(title, 20) + MARGIN * 2,
        max((point.x for point in route_points), default=0) + MARGIN,
        max((box.x2 for box in obstacles), default=0) + MARGIN,
    )
    baseline = max(max((point.y for point in route_points), default=0),
                   max((box.y2 for box in obstacles), default=0)) + 49
    notes.append(TextElement(id="agent_sheet_title", position=Point(x=MARGIN, y=MARGIN),
                             text=title, font_size=20))

    def section(key: str, title: str, captions: list[str]) -> None:
        nonlocal baseline
        notes.append(TextElement(id=f"agent_sheet_{key}", position=Point(x=MARGIN, y=baseline),
                                 text=title, font_size=15))
        baseline += 32
        for number, caption in enumerate(captions):
            wrap_width = (
                PAPER_SIZES[request.paper_size][0] - 56
                if request.paper_size is not None
                else width - 2 * MARGIN
            )
            for row, text in enumerate(_wrap(caption, wrap_width)):
                notes.append(TextElement(id=f"agent_sheet_{key}_{number}_{row}",
                                         position=Point(x=MARGIN, y=baseline),
                                         text=text, font_size=BODY_FONT))
                baseline += 29
        baseline += 14

    items = ["实线箭头表示工艺管线流向，L 编号对应下方管线说明。"]
    if has_instruments:
        items.append("蓝色虚线表示与仪表之间的测点或信号连接。")
    if request.interfaces:
        items.append("OPC IN 表示进入本图，OPC OUT 表示离开本图。")
    section("legend", "图例", items)
    if request.interfaces:
        section("interfaces", "接口去向", [
            f"{nodes[item.entity_id].tag.strip()}　"
            f"{'来自' if item.direction == 'in' else '去往'} {_one_line(item.destination)}"
            for item in sorted(request.interfaces, key=lambda item: item.entity_id)
        ])
    section("routes", "管线说明", descriptions)
    operations.extend(AddElementOperation(element=item) for item in [*symbols, *lines, *notes])
    return _finish_sheet(operations, width, baseline, request)


def _line_captions(line: ConnectorElement, text: str):
    segments = list(zip(line.points, line.points[1:], strict=False))
    for start, end in sorted(segments, key=lambda pair: -hypot(
        pair[1].x - pair[0].x, pair[1].y - pair[0].y
    )):
        for fraction in (0.5, 0.3, 0.7):
            x = start.x + (end.x - start.x) * fraction
            y = start.y + (end.y - start.y) * fraction
            if start.y == end.y:
                positions = [(x, y - 15, "middle"), (x, y + 26, "middle")]
            else:
                positions = [(x + 12, y, "start"), (x - 12, y, "end")]
            for x1, y1, anchor in positions:
                yield TextElement(id=f"{line.id}__caption", position=Point(x=x1, y=y1),
                                  font_size=BODY_FONT, text=text, anchor=anchor,
                                  metadata={"subject_element_id": line.id})


PAPER_SIZES = {
    "A3": (1587.0, 1123.0),
    "A2": (2245.0, 1587.0),
}
TITLE_BLOCK_WIDTH = 620.0
TITLE_BLOCK_HEIGHT = 220.0


def _frame_line(element_id: str, start: Point, end: Point) -> LineElement:
    return LineElement(
        id=element_id,
        start=start,
        end=end,
        style=Style(stroke="#111827", stroke_width=1.2),
        metadata={"annotation_role": "engineering_frame"},
    )


def _frame_text(
    element_id: str,
    text: str,
    position: Point,
    *,
    font_size: float = BODY_FONT,
    anchor: str = "start",
) -> TextElement:
    return TextElement(
        id=element_id,
        position=position,
        text=text,
        font_size=font_size,
        anchor=anchor,
        metadata={"annotation_role": "engineering_text"},
    )


def engineering_frame(
    paper_size: str,
    *,
    drawing_name: str,
    title_block: dict[str, str] | None = None,
) -> list[Operation]:
    """Build an A3/A2 border, A-D/1-6 zones and a blank-by-default title block."""

    if paper_size not in PAPER_SIZES:
        raise ValueError(f"unsupported engineering paper size: {paper_size}")
    width, height = PAPER_SIZES[paper_size]
    metadata = title_block or {}
    operations: list[Operation] = []
    outer = 12.0
    inner = 28.0
    for name, start, end in (
        ("top", Point(x=outer, y=outer), Point(x=width - outer, y=outer)),
        ("right", Point(x=width - outer, y=outer), Point(x=width - outer, y=height - outer)),
        ("bottom", Point(x=outer, y=height - outer), Point(x=width - outer, y=height - outer)),
        ("left", Point(x=outer, y=outer), Point(x=outer, y=height - outer)),
        ("inner_top", Point(x=inner, y=inner), Point(x=width - inner, y=inner)),
        ("inner_right", Point(x=width - inner, y=inner), Point(x=width - inner, y=height - inner)),
        ("inner_bottom", Point(x=inner, y=height - inner), Point(x=width - inner, y=height - inner)),
        ("inner_left", Point(x=inner, y=inner), Point(x=inner, y=height - inner)),
    ):
        operations.append(AddElementOperation(element=_frame_line(f"frame_{name}", start, end)))
    for index, zone in enumerate("ABCD"):
        x = inner + (width - 2 * inner) * (index + 0.5) / 4
        operations.append(
            AddElementOperation(
                element=_frame_text(
                    f"zone_{zone}", zone, Point(x=x, y=outer + 3), anchor="middle", font_size=10
                )
            )
        )
        if index:
            boundary = inner + (width - 2 * inner) * index / 4
            for side, start_y, end_y in (
                ("top", outer, inner),
                ("bottom", height - inner, height - outer),
            ):
                operations.append(
                    AddElementOperation(
                        element=_frame_line(
                            f"zone_line_{zone}_{side}",
                            Point(x=boundary, y=start_y),
                            Point(x=boundary, y=end_y),
                        )
                    )
                )
    for index in range(1, 7):
        y = inner + (height - 2 * inner) * (index - 0.5) / 6
        operations.append(
            AddElementOperation(
                element=_frame_text(
                    f"zone_{index}", str(index), Point(x=outer + 3, y=y), font_size=10
                )
            )
        )
        if index > 1:
            boundary = inner + (height - 2 * inner) * (index - 1) / 6
            for side, start_x, end_x in (
                ("left", outer, inner),
                ("right", width - inner, width - outer),
            ):
                operations.append(
                    AddElementOperation(
                        element=_frame_line(
                            f"zone_line_{index}_{side}",
                            Point(x=start_x, y=boundary),
                            Point(x=end_x, y=boundary),
                        )
                    )
                )

    block_x = width - inner - TITLE_BLOCK_WIDTH
    block_y = height - inner - TITLE_BLOCK_HEIGHT
    operations.extend(
        [
            AddElementOperation(
                element=_frame_line(
                    "title_block_top",
                    Point(x=block_x, y=block_y),
                    Point(x=block_x + TITLE_BLOCK_WIDTH, y=block_y),
                )
            ),
            AddElementOperation(
                element=_frame_line(
                    "title_block_left",
                    Point(x=block_x, y=block_y),
                    Point(x=block_x, y=block_y + TITLE_BLOCK_HEIGHT),
                )
            ),
            AddElementOperation(
                element=_frame_text(
                    "title_project",
                    f"项目：{metadata.get('project_name', '')}",
                    Point(x=block_x + 16, y=block_y + 24),
                    font_size=14,
                )
            ),
            AddElementOperation(
                element=_frame_text(
                    "title_name",
                    f"图名：{drawing_name}",
                    Point(x=block_x + 16, y=block_y + 58),
                    font_size=14,
                )
            ),
            AddElementOperation(
                element=_frame_text(
                    "title_number",
                    f"图号：{metadata.get('drawing_number', '')}",
                    Point(x=block_x + 16, y=block_y + 92),
                    font_size=12,
                )
            ),
            AddElementOperation(
                element=_frame_text(
                    "title_revision",
                    f"版次：{metadata.get('revision', '')}",
                    Point(x=block_x + 16, y=block_y + 122),
                    font_size=12,
                )
            ),
            AddElementOperation(
                element=_frame_text(
                    "title_prepared",
                    f"编制：{metadata.get('prepared_by', '')}",
                    Point(x=block_x + 16, y=block_y + 154),
                    font_size=11,
                )
            ),
            AddElementOperation(
                element=_frame_text(
                    "title_checked",
                    f"校核：{metadata.get('checked_by', '')}",
                    Point(x=block_x + 16, y=block_y + 180),
                    font_size=11,
                )
            ),
            AddElementOperation(
                element=_frame_text(
                    "title_reviewed",
                    f"审核：{metadata.get('reviewed_by', '')}",
                    Point(x=block_x + 240, y=block_y + 154),
                    font_size=11,
                )
            ),
            AddElementOperation(
                element=_frame_text(
                    "title_approved",
                    f"批准：{metadata.get('approved_by', '')}",
                    Point(x=block_x + 240, y=block_y + 180),
                    font_size=11,
                )
            ),
        ]
    )
    return operations


def _finish_sheet(
    operations: list[Operation], width: float, baseline: float, request: AgentDrawingRequest
) -> AgentDrawingSheet:
    paper_size = request.paper_size
    if paper_size is None:
        return AgentDrawingSheet(operations, round(width, 6), round(baseline + MARGIN, 6))
    width, height = PAPER_SIZES[paper_size]
    title_bottom = height - TITLE_BLOCK_HEIGHT - 36
    if baseline + MARGIN > title_bottom:
        raise ValueError(f"{paper_size} 图幅容纳不下当前说明内容，请分幅或缩短说明。")
    content_right = 0.0
    for operation in operations:
        if not isinstance(operation, AddElementOperation):
            continue
        item = operation.element
        if item.type == "symbol":
            content_right = max(content_right, item.position.x + item.width)
        elif item.type == "connector":
            content_right = max(content_right, max(point.x for point in item.points))
        elif item.type == "text":
            content_right = max(content_right, _bounds(item).x2)
    if content_right > width - 28:
        raise ValueError(f"{paper_size} 图幅宽度容纳不下当前图纸内容，请分幅或缩短说明。")
    operations.extend(
        engineering_frame(
            paper_size,
            drawing_name=request.name,
            title_block=request.title_block,
        )
    )
    return AgentDrawingSheet(operations, width, height)
