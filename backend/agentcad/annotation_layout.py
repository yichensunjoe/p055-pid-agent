from __future__ import annotations

import re
from dataclasses import dataclass
from math import hypot
from unicodedata import east_asian_width

from .agent_semantic_models import AnnotationLayoutMetrics, AnnotationQuality
from .models import (
    AddElementOperation,
    ConnectorElement,
    DeleteElementOperation,
    Document,
    Element,
    LineElement,
    Operation,
    Point,
    Style,
    TextElement,
    TransactionRequest,
    UpdateElementOperation,
)
from .service import DocumentService
from .symbols import SymbolRegistry

TEXT_MARGIN = 6.0
DUPLICATE_RADIUS = 220.0
ANNOTATION_LABEL_MAX_WIDTH = 180.0
ANNOTATION_FREE_MAX_WIDTH = 360.0


@dataclass(frozen=True)
class Rect:
    x1: float
    y1: float
    x2: float
    y2: float
    element_id: str = ""

    @property
    def center(self) -> Point:
        return Point(x=(self.x1 + self.x2) / 2, y=(self.y1 + self.y2) / 2)

    def expanded(self, margin: float) -> Rect:
        return Rect(
            x1=self.x1 - margin,
            y1=self.y1 - margin,
            x2=self.x2 + margin,
            y2=self.y2 + margin,
            element_id=self.element_id,
        )


def normalize_annotation_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().casefold()


def annotation_text_width(value: str, font_size: float) -> float:
    width = sum(
        font_size if east_asian_width(character) in {"W", "F"} else font_size * 0.6
        for character in value
    )
    return max(font_size, width)


def wrap_annotation_lines(value: str, font_size: float, max_width: float) -> list[str]:
    max_width = max(font_size, max_width)
    result: list[str] = []
    for raw_line in re.split(r"\r\n?|\n", value):
        remaining = re.sub(r"[^\S\r\n]+", " ", raw_line).strip()
        if not remaining:
            result.append("")
            continue
        while annotation_text_width(remaining, font_size) > max_width:
            split = 0
            last_space: int | None = None
            for index, character in enumerate(remaining):
                if annotation_text_width(remaining[: index + 1], font_size) > max_width:
                    break
                split = index + 1
                if character == " ":
                    last_space = index
            if last_space is not None and last_space > 0:
                split = last_space
            split = max(1, split)
            result.append(remaining[:split].strip())
            remaining = remaining[split:].strip()
        if remaining:
            result.append(remaining)
    return result or [""]


def text_bounds(text: TextElement) -> Rect:
    lines = text.text.split("\n")
    width = max(annotation_text_width(line, text.font_size) for line in lines)
    height = text.font_size * (1.3 + (len(lines) - 1) * 1.35)
    offset = width / 2 if text.anchor == "middle" else width if text.anchor == "end" else 0
    return Rect(
        x1=text.position.x - offset,
        y1=text.position.y - text.font_size,
        x2=text.position.x - offset + width,
        y2=text.position.y - text.font_size + height,
        element_id=text.id,
    )


def symbol_bounds(element: Element) -> Rect | None:
    if element.type == "symbol":
        return Rect(
            element.position.x,
            element.position.y,
            element.position.x + element.width,
            element.position.y + element.height,
            element.id,
        )
    if element.type == "junction":
        return Rect(
            element.position.x - element.radius,
            element.position.y - element.radius,
            element.position.x + element.radius,
            element.position.y + element.radius,
            element.id,
        )
    return None


def _symbol_label_text(element: Element, registry: SymbolRegistry) -> TextElement | None:
    if element.type != "symbol" or not element.label.strip():
        return None
    try:
        definition = registry.get(element.symbol_key)
    except KeyError:
        # The drawing references a symbol the loaded catalog does not define. Its label
        # bounds cannot be derived, so it takes part in no annotation decision instead of
        # raising: a missing definition is a data problem the reports already flag.
        return None
    scale_x = element.width / definition.width
    scale_y = element.height / definition.height
    override = element.metadata.get("annotation_label_position")
    anchor = element.metadata.get("annotation_label_anchor", "middle")
    position = (
        Point.model_validate(override)
        if isinstance(override, dict)
        else Point(
            x=element.position.x + element.width / 2,
            y=element.position.y + element.height + 16 * scale_y,
        )
    )
    return TextElement(
        id=f"{element.id}::virtual-label",
        position=position,
        text=element.label,
        font_size=max(8.0, 12 * min(scale_x, scale_y)),
        anchor=anchor,
        style=Style(
            stroke=element.style.stroke,
            opacity=element.style.opacity,
        ),
        metadata={"parent_element_id": element.id, "virtual_symbol_label": True},
    )


def _rects_overlap(left: Rect, right: Rect) -> bool:
    return not (
        left.x2 <= right.x1
        or right.x2 <= left.x1
        or left.y2 <= right.y1
        or right.y2 <= left.y1
    )


def _segment_intersects_rect(start: Point, end: Point, rect: Rect) -> bool:
    if start.x == end.x:
        return rect.x1 <= start.x <= rect.x2 and max(min(start.y, end.y), rect.y1) <= min(
            max(start.y, end.y), rect.y2
        )
    if start.y == end.y:
        return rect.y1 <= start.y <= rect.y2 and max(min(start.x, end.x), rect.x1) <= min(
            max(start.x, end.x), rect.x2
        )
    return _rects_overlap(
        Rect(min(start.x, end.x), min(start.y, end.y), max(start.x, end.x), max(start.y, end.y)),
        rect,
    )


def _connector_intersects_rect(connector: ConnectorElement, rect: Rect) -> bool:
    expanded = rect.expanded(2)
    return any(
        _segment_intersects_rect(first, second, expanded)
        for first, second in zip(connector.points, connector.points[1:], strict=False)
    )


def _annotations(document: Document, registry: SymbolRegistry) -> list[TextElement]:
    result = [element for element in document.elements if element.type == "text"]
    result.extend(
        label
        for element in document.elements
        if (label := _symbol_label_text(element, registry)) is not None
    )
    return result


def _annotation_parent_id(text: TextElement) -> str | None:
    parent_id = text.metadata.get("parent_element_id")
    return parent_id if isinstance(parent_id, str) and parent_id else None


def _annotations_are_duplicates(left: TextElement, right: TextElement) -> bool:
    if left.metadata.get("keep_duplicate") is True or right.metadata.get("keep_duplicate") is True:
        return False
    if normalize_annotation_text(left.text) != normalize_annotation_text(right.text):
        return False
    left_parent = _annotation_parent_id(left)
    right_parent = _annotation_parent_id(right)
    return not (left_parent and right_parent and left_parent != right_parent)


def out_of_bounds_annotation_ids(document: Document, registry: SymbolRegistry) -> list[str]:
    """The visible annotation objects whose measured text extent crosses the canvas."""

    result: list[str] = []
    for text in _annotations(document, registry):
        if not text.text.strip():
            continue
        rect = text_bounds(text)
        if (
            rect.x1 < 0
            or rect.y1 < 0
            or rect.x2 > document.canvas.width
            or rect.y2 > document.canvas.height
        ):
            result.append(text.id)
    return result


def measure_annotation_quality(document: Document, registry: SymbolRegistry) -> AnnotationQuality:
    annotations = _annotations(document, registry)
    text_rects = [(text, text_bounds(text)) for text in annotations if text.text.strip()]
    symbol_rects = [
        rect for element in document.elements if (rect := symbol_bounds(element)) is not None
    ]
    connectors = [element for element in document.elements if element.type == "connector"]

    duplicates = 0
    for index, (left, left_rect) in enumerate(text_rects):
        for right, right_rect in text_rects[index + 1 :]:
            if not _annotations_are_duplicates(left, right):
                continue
            if hypot(
                left_rect.center.x - right_rect.center.x,
                left_rect.center.y - right_rect.center.y,
            ) <= DUPLICATE_RADIUS:
                duplicates += 1

    text_text = sum(
        1
        for index, (_, left) in enumerate(text_rects)
        for _, right in text_rects[index + 1 :]
        if _rects_overlap(left.expanded(2), right.expanded(2))
    )
    text_symbol = sum(
        1
        for _, text_rect in text_rects
        for symbol_rect in symbol_rects
        if _rects_overlap(text_rect.expanded(2), symbol_rect.expanded(2))
    )
    text_connector = sum(
        1
        for _, text_rect in text_rects
        for connector in connectors
        if _connector_intersects_rect(connector, text_rect)
    )
    return AnnotationQuality(
        duplicate_label_count=duplicates,
        text_text_overlaps=text_text,
        text_symbol_overlaps=text_symbol,
        text_connector_intersections=text_connector,
        out_of_bounds_annotation_count=sum(
            rect.x1 < 0
            or rect.y1 < 0
            or rect.x2 > document.canvas.width
            or rect.y2 > document.canvas.height
            for _, rect in text_rects
        ),
    )


def _unique_id(document: Document, base: str) -> str:
    existing = {element.id for element in document.elements}
    if base not in existing:
        return base
    index = 2
    while f"{base}_{index}" in existing:
        index += 1
    return f"{base}_{index}"


def _apply(service: DocumentService, document: Document, operation: Operation) -> None:
    service._apply_operation(document, operation)


def _text_candidate(
    text: TextElement,
    x: float,
    y: float,
    anchor: str,
) -> TextElement:
    return text.model_copy(
        update={
            "position": Point(x=x, y=y),
            "anchor": anchor,
        },
        deep=True,
    )


def _parent_candidates(text: TextElement, parent: Element) -> list[tuple[TextElement, bool]]:
    rect = symbol_bounds(parent)
    if rect is None:
        return []
    font = text.font_size
    center_y = (rect.y1 + rect.y2) / 2 + font * 0.3
    close = 14.0
    far = 70.0
    above = _text_candidate(text, (rect.x1 + rect.x2) / 2, rect.y1 - close, "middle")
    below = _text_candidate(
        text,
        (rect.x1 + rect.x2) / 2,
        rect.y2 + font + close,
        "middle",
    )
    stacked_below = _text_candidate(
        text,
        (rect.x1 + rect.x2) / 2,
        rect.y2 + font + 38,
        "middle",
    )
    right = _text_candidate(text, rect.x2 + close, center_y, "start")
    left = _text_candidate(text, rect.x1 - close, center_y, "end")
    far_above = _text_candidate(text, (rect.x1 + rect.x2) / 2, rect.y1 - far, "middle")
    far_below = _text_candidate(
        text,
        (rect.x1 + rect.x2) / 2,
        rect.y2 + font + far,
        "middle",
    )
    far_right = _text_candidate(text, rect.x2 + far, center_y, "start")
    far_left = _text_candidate(text, rect.x1 - far, center_y, "end")
    very_far = 120.0
    very_far_candidates = [
        _text_candidate(text, (rect.x1 + rect.x2) / 2, rect.y1 - very_far, "middle"),
        _text_candidate(
            text,
            (rect.x1 + rect.x2) / 2,
            rect.y2 + font + very_far,
            "middle",
        ),
        _text_candidate(text, rect.x2 + very_far, center_y, "start"),
        _text_candidate(text, rect.x1 - very_far, center_y, "end"),
    ]
    search_candidates: list[TextElement] = []
    center_x = (rect.x1 + rect.x2) / 2
    for distance in (90.0, 120.0, 160.0, 200.0):
        search_candidates.extend(
            [
                _text_candidate(text, center_x - distance, rect.y1 - distance, "middle"),
                _text_candidate(text, center_x + distance, rect.y1 - distance, "middle"),
                _text_candidate(
                    text,
                    center_x - distance,
                    rect.y2 + font + distance,
                    "middle",
                ),
                _text_candidate(
                    text,
                    center_x + distance,
                    rect.y2 + font + distance,
                    "middle",
                ),
            ]
        )

    instrument = parent.metadata.get("assembly") == "instrument_tap" and parent.metadata.get(
        "role"
    ) == "instrument"
    close_candidates = (
        [above, right, left, below]
        if instrument
        else [below, stacked_below, above, right, left]
    )
    far_candidates = (
        [far_above, far_right, far_left, far_below]
        if instrument
        else [far_below, far_above, far_right, far_left]
    )
    return (
        [(candidate, False) for candidate in close_candidates]
        + [(candidate, True) for candidate in far_candidates]
        + [(candidate, True) for candidate in very_far_candidates]
        + [(candidate, True) for candidate in search_candidates]
    )


def _free_candidates(text: TextElement) -> list[tuple[TextElement, bool]]:
    x = text.position.x
    y = text.position.y
    offsets = [
        (0, 0),
        (0, -28),
        (0, 28),
        (40, 0),
        (-40, 0),
        (60, -36),
        (-60, -36),
    ]
    for distance in (60, 90, 120, 160):
        offsets.extend(
            [
                (0, -distance),
                (0, distance),
                (distance, 0),
                (-distance, 0),
                (distance, -distance),
                (-distance, -distance),
                (distance, distance),
                (-distance, distance),
            ]
        )
    return [(_text_candidate(text, x + dx, y + dy, text.anchor), False) for dx, dy in offsets]


def _candidate_score(
    text: TextElement,
    document: Document,
    symbol_rects: list[Rect],
    placed_text_rects: list[Rect],
    connectors: list[ConnectorElement],
) -> int:
    rect = text_bounds(text)
    score = 0
    if rect.x1 < 0 or rect.y1 < 0 or rect.x2 > document.canvas.width or rect.y2 > document.canvas.height:
        score += 1_000_000
    score += 20 * sum(
        1 for symbol_rect in symbol_rects if _rects_overlap(rect.expanded(TEXT_MARGIN), symbol_rect)
    )
    score += 30 * sum(
        1 for placed in placed_text_rects if _rects_overlap(rect.expanded(2), placed.expanded(2))
    )
    score += 10 * sum(
        1 for connector in connectors if _connector_intersects_rect(connector, rect)
    )
    return score


def _leader_points(parent: Element, text: TextElement) -> tuple[Point, Point] | None:
    parent_rect = symbol_bounds(parent)
    if parent_rect is None:
        return None
    target = text_bounds(text).center
    center = parent_rect.center
    dx = target.x - center.x
    dy = target.y - center.y
    if abs(dx) >= abs(dy):
        start = Point(
            x=parent_rect.x2 if dx >= 0 else parent_rect.x1,
            y=max(parent_rect.y1, min(target.y, parent_rect.y2)),
        )
    else:
        start = Point(
            x=max(parent_rect.x1, min(target.x, parent_rect.x2)),
            y=parent_rect.y2 if dy >= 0 else parent_rect.y1,
        )
    return start, target


def _wrap_width(text: TextElement, parent: Element | None, document: Document) -> float:
    saved = text.metadata.get("annotation_wrap_width")
    if type(saved) in (int, float) and saved > 0:
        return float(saved)
    if parent is not None and parent.type == "symbol":
        return min(
            ANNOTATION_LABEL_MAX_WIDTH,
            max(text.font_size, document.canvas.width - 24.0),
        )
    if text.anchor == "start":
        available = document.canvas.width - text.position.x - 12.0
    elif text.anchor == "end":
        available = text.position.x - 12.0
    else:
        available = 2 * min(text.position.x, document.canvas.width - text.position.x) - 24.0
    return max(text.font_size, min(ANNOTATION_FREE_MAX_WIDTH, available))


def wrap_annotation(
    text: TextElement,
    parent: Element | None,
    document: Document,
) -> TextElement:
    width = _wrap_width(text, parent, document)
    lines = wrap_annotation_lines(text.text, text.font_size, width)
    return text.model_copy(
        update={
            "text": "\n".join(lines),
            "metadata": {
                **text.metadata,
                "annotation_wrapped": len(lines) > 1,
                "annotation_line_count": len(lines),
                "annotation_wrap_width": width,
            },
        },
        deep=True,
    )


def _contained_candidate(text: TextElement, document: Document) -> TextElement:
    bounds = text_bounds(text)
    width = bounds.x2 - bounds.x1
    height = bounds.y2 - bounds.y1
    x = min(max(0.0, bounds.x1), max(0.0, document.canvas.width - width))
    y = min(max(0.0, bounds.y1), max(0.0, document.canvas.height - height))
    return _text_candidate(
        text,
        text.position.x + x - bounds.x1,
        text.position.y + y - bounds.y1,
        text.anchor,
    )


def polish_full_diagram_transaction(
    service: DocumentService,
    document_id: str,
    transaction: TransactionRequest,
) -> tuple[TransactionRequest, AnnotationLayoutMetrics]:
    current = service.get_document(document_id)
    working = Document.model_validate(current.model_dump(mode="python"))
    for operation in transaction.operations:
        _apply(service, working, operation)
    before = measure_annotation_quality(working, service.symbols)
    operations: list[Operation] = list(transaction.operations)
    generated_text_ids: list[str] = []
    moved_text_ids: list[str] = []
    deleted_text_ids: list[str] = []
    leader_line_ids: list[str] = []

    # Convert fixed symbol labels into normal, editable text annotations.
    for symbol in sorted(
        (element for element in list(working.elements) if element.type == "symbol" and element.label.strip()),
        key=lambda element: element.id,
    ):
        label_id = _unique_id(working, f"{symbol.id}__label")
        text = TextElement(
            id=label_id,
            position=Point(
                x=symbol.position.x + symbol.width / 2,
                y=symbol.position.y + symbol.height + 18,
            ),
            text=symbol.label.strip(),
            font_size=12,
            anchor="middle",
            layer_id=symbol.layer_id,
            system_id=symbol.system_id,
            style=Style(stroke=symbol.style.stroke, opacity=symbol.style.opacity),
            metadata={
                "parent_element_id": symbol.id,
                "annotation_role": "symbol_label",
                "generated_by": "annotation_layout",
            },
        )
        update = UpdateElementOperation(element_id=symbol.id, patch={"label": ""})
        add = AddElementOperation(element=text)
        _apply(service, working, update)
        _apply(service, working, add)
        operations.extend([update, add])
        generated_text_ids.append(text.id)

    # Keep one nearby instance of the same annotation for the same subject.
    kept: list[TextElement] = []
    texts = sorted(
        (element for element in list(working.elements) if element.type == "text" and element.text.strip()),
        key=lambda element: (
            0 if element.metadata.get("parent_element_id") else 1,
            element.id,
        ),
    )
    for text in texts:
        rect = text_bounds(text)
        duplicate = next(
            (
                other
                for other in kept
                if _annotations_are_duplicates(other, text)
                and hypot(
                    text_bounds(other).center.x - rect.center.x,
                    text_bounds(other).center.y - rect.center.y,
                )
                <= DUPLICATE_RADIUS
            ),
            None,
        )
        if duplicate is None:
            kept.append(text)
            continue
        delete = DeleteElementOperation(element_id=text.id)
        _apply(service, working, delete)
        operations.append(delete)
        deleted_text_ids.append(text.id)

    for text in sorted(
        (element for element in list(working.elements) if element.type == "text" and element.text.strip()),
        key=lambda element: element.id,
    ):
        parent_id = text.metadata.get("parent_element_id")
        parent = next(
            (element for element in working.elements if element.id == parent_id),
            None,
        )
        wrapped = wrap_annotation(text, parent, working)
        if wrapped == text:
            continue
        update = UpdateElementOperation(
            element_id=text.id,
            patch={"text": wrapped.text, "metadata": wrapped.metadata},
        )
        _apply(service, working, update)
        operations.append(update)

    element_map = {element.id: element for element in working.elements}
    symbol_rects = [
        rect.expanded(4)
        for element in working.elements
        if (rect := symbol_bounds(element)) is not None
    ]
    connectors = [element for element in working.elements if element.type == "connector"]
    placed: list[Rect] = []

    for text in sorted(
        (element for element in list(working.elements) if element.type == "text" and element.text.strip()),
        key=lambda element: (
            0 if element.metadata.get("parent_element_id") else 1,
            element.id,
        ),
    ):
        parent_id = text.metadata.get("parent_element_id")
        parent = element_map.get(parent_id) if isinstance(parent_id, str) else None
        candidates = _parent_candidates(text, parent) if parent is not None else _free_candidates(text)
        if not candidates:
            candidates = _free_candidates(text)
        contained = _contained_candidate(text, working)
        if contained != text:
            candidates.append((contained, parent is not None))
        scored = [
            (
                _candidate_score(candidate, working, symbol_rects, placed, connectors),
                index,
                candidate,
                remote,
            )
            for index, (candidate, remote) in enumerate(candidates)
        ]
        _, _, selected, remote = min(scored, key=lambda item: (item[0], item[1]))
        if selected.position != text.position or selected.anchor != text.anchor:
            update = UpdateElementOperation(
                element_id=text.id,
                patch={
                    "position": selected.position.model_dump(mode="json"),
                    "anchor": selected.anchor,
                },
            )
            _apply(service, working, update)
            operations.append(update)
            moved_text_ids.append(text.id)
            text = next(
                element
                for element in working.elements
                if element.id == text.id and element.type == "text"
            )
        placed.append(text_bounds(text))

        leader_points = _leader_points(parent, text) if remote and parent is not None else None
        existing_leaders = sorted(
            (
                element
                for element in working.elements
                if element.type == "line"
                and element.metadata.get("generated_by") == "annotation_layout"
                and element.metadata.get("text_element_id") == text.id
            ),
            key=lambda element: element.id,
        )
        if leader_points is not None and parent is not None:
            if existing_leaders:
                leader = existing_leaders.pop(0)
                if leader.start != leader_points[0] or leader.end != leader_points[1]:
                    update = UpdateElementOperation(
                        element_id=leader.id,
                        patch={
                            "start": leader_points[0].model_dump(mode="json"),
                            "end": leader_points[1].model_dump(mode="json"),
                        },
                    )
                    _apply(service, working, update)
                    operations.append(update)
            else:
                leader = LineElement(
                    id=_unique_id(working, f"{text.id}__leader"),
                    start=leader_points[0],
                    end=leader_points[1],
                    layer_id=text.layer_id,
                    system_id=text.system_id,
                    style=Style(
                        stroke=text.style.stroke,
                        stroke_width=0.8,
                        opacity=0.8,
                        dash=[4, 3],
                    ),
                    metadata={
                        "annotation_role": "leader_line",
                        "parent_element_id": parent.id,
                        "text_element_id": text.id,
                        "generated_by": "annotation_layout",
                    },
                )
                add = AddElementOperation(element=leader)
                _apply(service, working, add)
                operations.append(add)
            leader_line_ids.append(leader.id)
        for stale in existing_leaders:
            delete = DeleteElementOperation(element_id=stale.id)
            _apply(service, working, delete)
            operations.append(delete)
            leader_line_ids.append(stale.id)

    working = Document.model_validate(working.model_dump(mode="python"))
    after = measure_annotation_quality(working, service.symbols)
    polished = TransactionRequest(
        operations=operations,
        expected_revision=transaction.expected_revision,
        label=transaction.label,
        source=transaction.source,
    )
    metrics = AnnotationLayoutMetrics(
        before=before,
        after=after,
        generated_text_ids=generated_text_ids,
        moved_text_ids=sorted(set(moved_text_ids)),
        deleted_text_ids=sorted(set(deleted_text_ids)),
        leader_line_ids=leader_line_ids,
    )
    return polished, metrics


def relocate_replaced_symbol_annotations(
    service: DocumentService,
    working: Document,
    symbol_id: str,
) -> list[Operation]:
    """Relocate only annotations attached to one replaced symbol.

    The replacement has already been staged in ``working``. Close candidates are tried
    before remote candidates, and every unrelated symbol, text and connector keeps its
    identity and geometry. A remote label gets the existing deterministic leader-line
    treatment; no full-document relayout is allowed here.
    """

    parent = next((item for item in working.elements if item.id == symbol_id), None)
    if parent is None or parent.type != "symbol":
        return []
    attached = sorted(
        (
            item
            for item in working.elements
            if item.type == "text" and item.metadata.get("parent_element_id") == symbol_id
        ),
        key=lambda item: item.id,
    )
    virtual = _symbol_label_text(parent, service.symbols)
    attached_ids = {item.id for item in attached}
    if virtual is not None and not attached:
        attached = [virtual]
    if not attached:
        return []

    symbol_rects = [
        rect.expanded(4)
        for item in working.elements
        if (rect := symbol_bounds(item)) is not None
    ]
    placed = [
        text_bounds(item)
        for item in working.elements
        if item.type == "text" and item.id not in attached_ids
    ]
    connectors = [item for item in working.elements if item.type == "connector"]
    operations: list[Operation] = []

    for text in attached:
        if _candidate_score(text, working, symbol_rects, placed, connectors) == 0:
            placed.append(text_bounds(text))
            continue
        candidates = _parent_candidates(text, parent)
        if not candidates:
            continue
        scored = [
            (
                _candidate_score(candidate, working, symbol_rects, placed, connectors),
                index,
                candidate,
                remote,
            )
            for index, (candidate, remote) in enumerate(candidates)
        ]
        _, _, selected, remote = min(scored, key=lambda item: (item[0], item[1]))
        moved = selected.position != text.position or selected.anchor != text.anchor
        if not moved:
            placed.append(text_bounds(text))
            continue
        leader_points = _leader_points(parent, selected) if remote else None
        if text.metadata.get("virtual_symbol_label"):
            update = UpdateElementOperation(
                element_id=parent.id,
                patch={
                    "metadata": {
                        **parent.metadata,
                        "annotation_label_position": selected.position.model_dump(mode="json"),
                        "annotation_label_anchor": selected.anchor,
                    }
                },
            )
            _apply(service, working, update)
            operations.append(update)
        else:
            update = UpdateElementOperation(
                element_id=text.id,
                patch={
                    "position": selected.position.model_dump(mode="json"),
                    "anchor": selected.anchor,
                },
            )
            _apply(service, working, update)
            operations.append(update)
        if leader_points is not None:
            existing = sorted(
                (
                    item
                    for item in working.elements
                    if item.type == "line"
                    and item.metadata.get("generated_by") == "annotation_layout"
                    and item.metadata.get("text_element_id") == text.id
                ),
                key=lambda item: item.id,
            )
            if existing:
                leader = existing[0]
                update = UpdateElementOperation(
                    element_id=leader.id,
                    patch={
                        "start": leader_points[0].model_dump(mode="json"),
                        "end": leader_points[1].model_dump(mode="json"),
                    },
                )
                _apply(service, working, update)
                operations.append(update)
            else:
                leader = LineElement(
                    id=_unique_id(working, f"{text.id}__leader"),
                    start=leader_points[0],
                    end=leader_points[1],
                    layer_id=text.layer_id,
                    system_id=text.system_id,
                    style=Style(
                        stroke=text.style.stroke,
                        stroke_width=0.8,
                        opacity=0.8,
                        dash=[4, 3],
                    ),
                    metadata={
                        "annotation_role": "leader_line",
                        "parent_element_id": parent.id,
                        "text_element_id": text.id,
                        "generated_by": "annotation_layout",
                    },
                )
                add = AddElementOperation(element=leader)
                _apply(service, working, add)
                operations.append(add)
        placed.append(text_bounds(selected))

    return operations
