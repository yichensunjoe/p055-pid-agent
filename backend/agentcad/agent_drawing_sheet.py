"""Lay out the human-readable labels of a governed Agent drawing."""

from dataclasses import dataclass
from math import hypot
from unicodedata import east_asian_width

from .agent_drawing import AgentDrawingRequest
from .annotation_layout import (
    Rect,
    _connector_intersects_rect,
    _parent_candidates,
    _rects_overlap,
    symbol_bounds,
)
from .m7_diagram_spec import DiagramSpec
from .m7_layout_materialization import MaterializedLayout
from .models import (
    AddElementOperation,
    ConnectorElement,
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
    return max(font, sum(1.05 if east_asian_width(char) in {"W", "F"} else 0.75 for char in value) * font)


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
            for row, text in enumerate(_wrap(caption, width - 2 * MARGIN)):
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
    return AgentDrawingSheet(operations, round(width, 6), round(baseline + MARGIN, 6))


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
