"""Safe, deterministic SVG observations for governed ingestion."""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from .annotation_layout import annotation_text_width
from .symbol_paths import SymbolPathError, sample_symbol_path

NumberPoint = tuple[float, float]
Bounds = tuple[float, float, float, float]
Matrix = tuple[float, float, float, float, float, float]

SVG_VECTOR_VERSION = "0.1.0"
SVG_MAX_SOURCE_BYTES = 25 * 1024 * 1024
SVG_MAX_XML_NODES = 100_000
SVG_MAX_XML_DEPTH = 128
SVG_MAX_USE_EXPANSIONS = 10_000
SVG_MAX_USE_DEPTH = 128
SVG_MAX_EXPANDED_GEOMETRY = 10_000
SVG_NAMESPACE = "http://www.w3.org/2000/svg"
XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)

_NUMBER = re.compile(r"[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?")
_NUMBER_GAP = re.compile(r"(?:\s*,\s*|\s+)?")
_SINGLE_NUMBER = re.compile(rf"\s*({_NUMBER.pattern})(?:px)?\s*")
_TRANSFORM = re.compile(r"([A-Za-z]+)\s*\(([^)]*)\)")
_PATH_TOKEN = re.compile(rf"([MmLlHhVvCcSsQqTtAaZz])|({_NUMBER.pattern})")
_PATH_MOVE = re.compile(r"[Mm]")
_PATH_CLOSE = re.compile(r"[Zz]")
_GEOMETRY_KINDS = {"path", "line", "polyline", "polygon", "circle", "ellipse", "rect"}
_SKIPPED_KINDS = {"defs", "metadata", "title", "desc", "namedview", "rdf", "RDF"}
_STYLE_ATTRIBUTES = {
    "display",
    "visibility",
    "opacity",
    "fill",
    "fill-opacity",
    "stroke",
    "stroke-opacity",
    "font-size",
    "text-anchor",
}


class SvgImportError(ValueError):
    def __init__(self, message: str, *, code: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class SvgIssue:
    code: str
    message: str
    ref: str = ""


@dataclass(frozen=True)
class SvgGeometry:
    ref: str
    kind: str
    group_ref: str
    bounds: Bounds
    points: tuple[NumberPoint, ...]
    closed: bool = False
    traceable: bool = False
    decorative: bool = False
    symbol_hint: str = ""
    source_element_id: str = ""
    target_element_id: str = ""
    flow_direction: str = "none"


@dataclass(frozen=True)
class SvgText:
    ref: str
    group_ref: str
    text: str
    anchor: NumberPoint
    bounds: Bounds
    font_size: float
    text_anchor: str = "start"
    parent_element_id: str = ""


@dataclass(frozen=True)
class SvgGroup:
    ref: str
    symbol_hint: str = ""
    label: str = ""
    geometry_refs: tuple[str, ...] = ()
    semantic: bool = False
    is_layer: bool = False


@dataclass(frozen=True)
class SvgDocument:
    view_box: Bounds
    geometry: tuple[SvgGeometry, ...] = ()
    texts: tuple[SvgText, ...] = ()
    groups: tuple[SvgGroup, ...] = ()
    issues: tuple[SvgIssue, ...] = ()


@dataclass
class _Reader:
    ids: dict[str, ET.Element]
    use_expansions: int = 0
    geometry: list[SvgGeometry] = field(default_factory=list)
    texts: list[SvgText] = field(default_factory=list)
    groups: list[SvgGroup] = field(default_factory=list)
    issues: list[SvgIssue] = field(default_factory=list)

    def issue(self, code: str, message: str, ref: str = "") -> None:
        self.issues.append(SvgIssue(code=code, message=message, ref=ref))

    def visit(
        self,
        node: ET.Element,
        *,
        matrix: Matrix,
        inherited_style: dict[str, str],
        group_ref: str,
        path: str,
        ref_prefix: str = "",
        use_origin: str = "",
        use_stack: tuple[str, ...] = (),
    ) -> None:
        kind = _local(node.tag)
        namespace = _namespace(node.tag)
        if namespace not in {"", SVG_NAMESPACE} and kind not in _SKIPPED_KINDS:
            self.issue(
                "svg_namespace_unsupported",
                f"element namespace {namespace!r} is not SVG",
                _node_ref(node, path, ref_prefix),
            )
            return
        if kind == "style":
            self.issue(
                "svg_stylesheet_unsupported",
                "CSS stylesheets are not interpreted",
                _node_ref(node, path, ref_prefix),
            )
            return
        if kind in _SKIPPED_KINDS:
            return
        ref = _node_ref(node, path, ref_prefix)
        style = _merged_style(node, inherited_style)
        if not _visible(style):
            return
        try:
            matrix = _multiply(matrix, _transform(node.get("transform", "")))
        except ValueError as exc:
            self.issue("svg_transform_invalid", str(exc), ref)
            return
        if kind == "use":
            self._use(
                node,
                ref=ref,
                matrix=matrix,
                style=style,
                group_ref=group_ref,
                path=path,
                use_origin=use_origin or ref,
                use_stack=use_stack,
            )
            return
        if kind == "g":
            start = len(self.geometry)
            child_group = ref
            for index, child in enumerate(node):
                self.visit(
                    child,
                    matrix=matrix,
                    inherited_style=style,
                    group_ref=child_group,
                    path=f"{path}/{_local(child.tag)}[{index}]",
                    ref_prefix=ref_prefix,
                    use_origin=use_origin,
                    use_stack=use_stack,
                )
            self.groups.append(
                SvgGroup(
                    ref=ref,
                    symbol_hint=_symbol_hint(node),
                    label=node.get("label", "") or node.get("{http://www.inkscape.org/namespaces/inkscape}label", ""),
                    geometry_refs=tuple(item.ref for item in self.geometry[start:]),
                    semantic=bool(node.get("data-symbol-key") or node.get("data-cad-block")),
                    is_layer=node.get("{http://www.inkscape.org/namespaces/inkscape}groupmode") == "layer",
                )
            )
            return
        if kind == "text":
            parsed = _text(node, ref=ref, group_ref=group_ref, matrix=matrix, style=style)
            if parsed is not None:
                self.texts.append(parsed)
            return
        if kind in _GEOMETRY_KINDS:
            try:
                parsed = _geometry(node, kind=kind, ref=ref, group_ref=group_ref, matrix=matrix)
            except (ValueError, SymbolPathError) as exc:
                code = "svg_path_invalid" if kind == "path" else "svg_geometry_invalid"
                self.issue(code, str(exc), ref)
                return
            if parsed is not None:
                if len(self.geometry) >= SVG_MAX_EXPANDED_GEOMETRY:
                    raise SvgImportError(
                        "expanded SVG geometry exceeds the configured limit",
                        code="svg_geometry_limit",
                    )
                self.geometry.append(parsed)
            return
        if kind in {"svg", "symbol", "marker", "clipPath", "mask", "pattern"}:
            for index, child in enumerate(node):
                self.visit(
                    child,
                    matrix=matrix,
                    inherited_style=style,
                    group_ref=group_ref,
                    path=f"{path}/{_local(child.tag)}[{index}]",
                    ref_prefix=ref_prefix,
                    use_origin=use_origin,
                    use_stack=use_stack,
                )
            return
        self.issue("svg_element_unsupported", f"visible <{kind}> is not supported", ref)

    def _use(
        self,
        node: ET.Element,
        *,
        ref: str,
        matrix: Matrix,
        style: dict[str, str],
        group_ref: str,
        path: str,
        use_origin: str,
        use_stack: tuple[str, ...],
    ) -> None:
        href = node.get("href", "") or node.get(XLINK_HREF, "")
        if not href.startswith("#"):
            self.issue("svg_use_external", "only local #id <use> references are supported", ref)
            return
        target_id = href[1:]
        target = self.ids.get(target_id)
        if target is None:
            self.issue("svg_use_missing", f"missing <use> target {target_id!r}", ref)
            return
        if len(use_stack) >= SVG_MAX_USE_DEPTH:
            raise SvgImportError("<use> nesting depth exceeds the limit", code="svg_use_depth_limit")
        self.use_expansions += 1
        if self.use_expansions > SVG_MAX_USE_EXPANSIONS:
            raise SvgImportError(
                "<use> expansion exceeds the configured limit",
                code="svg_use_expansion_limit",
            )
        if target_id in use_stack:
            self.issue("svg_use_cycle", f"cyclic <use> reference through {target_id!r}", use_origin)
            return
        target_kind = _local(target.tag)
        if target_kind in {"symbol", "svg"} and (
            target.get("viewBox") or node.get("width") or node.get("height")
        ):
            self.issue(
                "svg_use_viewport_unsupported",
                "<use> of symbol/svg with viewport scaling is not supported",
                ref,
            )
            return
        try:
            x = _attribute_float(node, "x", 0.0)
            y = _attribute_float(node, "y", 0.0)
        except ValueError as exc:
            self.issue("svg_geometry_invalid", str(exc), ref)
            return
        matrix = _multiply(matrix, (1.0, 0.0, 0.0, 1.0, x, y))
        self.visit(
            target,
            matrix=matrix,
            inherited_style=style,
            group_ref=group_ref,
            path=f"{path}/use[{target_id}]",
            ref_prefix=ref,
            use_origin=use_origin,
            use_stack=(*use_stack, target_id),
        )


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _namespace(tag: str) -> str:
    return tag[1:].split("}", 1)[0] if tag.startswith("{") else ""


def _node_ref(node: ET.Element, path: str, prefix: str) -> str:
    own = node.get("id", "") or path
    return f"{prefix}/{own}" if prefix else own


def _symbol_hint(node: ET.Element) -> str:
    return (
        node.get("data-symbol-key", "")
        or node.get("data-cad-block", "")
        or node.get("label", "")
        or node.get("{http://www.inkscape.org/namespaces/inkscape}label", "")
        or node.get("id", "")
    ).strip()


def _style_value(value: str) -> str:
    return re.sub(r"\s*!important\s*$", "", value.strip(), flags=re.IGNORECASE).strip()


def _merged_style(node: ET.Element, inherited: dict[str, str]) -> dict[str, str]:
    merged = dict(inherited)
    for name in _STYLE_ATTRIBUTES:
        value = node.get(name)
        if value is not None:
            merged[name] = _style_value(value)
    for declaration in node.get("style", "").split(";"):
        if ":" not in declaration:
            continue
        name, value = declaration.split(":", 1)
        name = name.strip().casefold()
        if name in _STYLE_ATTRIBUTES:
            merged[name] = _style_value(value)
    return merged


def _visible(style: dict[str, str]) -> bool:
    if style.get("display", "").casefold() == "none":
        return False
    if style.get("visibility", "").casefold() in {"hidden", "collapse"}:
        return False
    try:
        return float(style.get("opacity", "1")) > 0
    except ValueError:
        return False


def _numbers(value: str) -> list[float]:
    result: list[float] = []
    position = 0
    for match in _NUMBER.finditer(value):
        if _NUMBER_GAP.fullmatch(value[position : match.start()]) is None:
            raise ValueError(f"invalid SVG numeric list {value!r}")
        result.append(float(match.group(0)))
        position = match.end()
    if _NUMBER_GAP.fullmatch(value[position:]) is None or (not result and value.strip()):
        raise ValueError(f"invalid SVG numeric list {value!r}")
    if not all(math.isfinite(item) for item in result):
        raise ValueError("SVG numbers must be finite")
    return result


def _attribute_float(node: ET.Element, name: str, default: float) -> float:
    raw = node.get(name)
    if raw is None:
        return default
    match = _SINGLE_NUMBER.fullmatch(raw)
    if match is None:
        raise ValueError(f"{name}={raw!r} is not a single SVG number")
    value = float(match.group(1))
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    return value


def _multiply(left: Matrix, right: Matrix) -> Matrix:
    a1, b1, c1, d1, e1, f1 = left
    a2, b2, c2, d2, e2, f2 = right
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def _transform(value: str) -> Matrix:
    matrix = IDENTITY
    position = 0
    for match in _TRANSFORM.finditer(value):
        if value[position : match.start()].strip(" \t\r\n,"):
            raise ValueError(f"unsupported SVG transform {value!r}")
        operation = match.group(1)
        numbers = _numbers(match.group(2))
        if operation == "matrix" and len(numbers) == 6:
            current = tuple(numbers)
        elif operation == "translate" and len(numbers) in {1, 2}:
            current = (1.0, 0.0, 0.0, 1.0, numbers[0], numbers[1] if len(numbers) == 2 else 0.0)
        elif operation == "scale" and len(numbers) in {1, 2}:
            current = (numbers[0], 0.0, 0.0, numbers[1] if len(numbers) == 2 else numbers[0], 0.0, 0.0)
        elif operation == "rotate" and len(numbers) in {1, 3}:
            angle = math.radians(numbers[0])
            rotation = (math.cos(angle), math.sin(angle), -math.sin(angle), math.cos(angle), 0.0, 0.0)
            if len(numbers) == 3:
                x, y = numbers[1:]
                current = _multiply(
                    _multiply((1.0, 0.0, 0.0, 1.0, x, y), rotation),
                    (1.0, 0.0, 0.0, 1.0, -x, -y),
                )
            else:
                current = rotation
        elif operation == "skewX" and len(numbers) == 1:
            current = (1.0, 0.0, math.tan(math.radians(numbers[0])), 1.0, 0.0, 0.0)
        elif operation == "skewY" and len(numbers) == 1:
            current = (1.0, math.tan(math.radians(numbers[0])), 0.0, 1.0, 0.0, 0.0)
        else:
            raise ValueError(f"unsupported SVG transform {match.group(0)!r}")
        matrix = _multiply(matrix, current)
        position = match.end()
    if value[position:].strip(" \t\r\n,"):
        raise ValueError(f"unsupported SVG transform {value!r}")
    return matrix


def _apply(matrix: Matrix, point: NumberPoint) -> NumberPoint:
    a, b, c, d, e, f = matrix
    x, y = point
    return a * x + c * y + e, b * x + d * y + f


def _bounds(points: tuple[NumberPoint, ...]) -> Bounds:
    if not points:
        raise ValueError("SVG geometry has no points")
    return (
        min(point[0] for point in points),
        min(point[1] for point in points),
        max(point[0] for point in points),
        max(point[1] for point in points),
    )


def _validate_path_lexicon(described: str) -> None:
    position = 0
    for match in _PATH_TOKEN.finditer(described):
        if _NUMBER_GAP.fullmatch(described[position : match.start()]) is None:
            raise SymbolPathError(f"path {described!r} contains an invalid token")
        position = match.end()
    if _NUMBER_GAP.fullmatch(described[position:]) is None:
        raise SymbolPathError(f"path {described!r} contains an invalid token")


def _geometry(
    node: ET.Element,
    *,
    kind: str,
    ref: str,
    group_ref: str,
    matrix: Matrix,
) -> SvgGeometry | None:
    closed = kind in {"rect", "circle", "ellipse", "polygon"}
    traceable = kind in {"line", "polyline"}
    if kind == "line":
        local = [
            (_attribute_float(node, "x1", 0.0), _attribute_float(node, "y1", 0.0)),
            (_attribute_float(node, "x2", 0.0), _attribute_float(node, "y2", 0.0)),
        ]
    elif kind in {"polyline", "polygon"}:
        numbers = _numbers(node.get("points", ""))
        if len(numbers) < 4 or len(numbers) % 2:
            raise ValueError("polyline/polygon needs complete coordinate pairs")
        local = list(zip(numbers[::2], numbers[1::2], strict=True))
    elif kind == "rect":
        x = _attribute_float(node, "x", 0.0)
        y = _attribute_float(node, "y", 0.0)
        width = _attribute_float(node, "width", 0.0)
        height = _attribute_float(node, "height", 0.0)
        if width <= 0 or height <= 0:
            return None
        local = [(x, y), (x + width, y), (x + width, y + height), (x, y + height), (x, y)]
    elif kind in {"circle", "ellipse"}:
        cx = _attribute_float(node, "cx", 0.0)
        cy = _attribute_float(node, "cy", 0.0)
        rx = _attribute_float(node, "r" if kind == "circle" else "rx", 0.0)
        ry = rx if kind == "circle" else _attribute_float(node, "ry", 0.0)
        if rx <= 0 or ry <= 0:
            return None
        local = [
            (cx + rx * math.cos(index * math.tau / 32), cy + ry * math.sin(index * math.tau / 32))
            for index in range(33)
        ]
    else:
        described = node.get("d", "")
        _validate_path_lexicon(described)
        local = sample_symbol_path(described)
        closed = closed or bool(_PATH_CLOSE.search(described))
        traceable = len(_PATH_MOVE.findall(described)) == 1 and not _PATH_CLOSE.search(described)
    decorative = bool(node.get("data-arrow-for") or node.get("data-jump-for"))
    traceable = traceable and not decorative and not closed and len(local) >= 2
    points = tuple(_apply(matrix, point) for point in local)
    return SvgGeometry(
        ref=ref,
        kind=kind,
        group_ref=group_ref,
        bounds=_bounds(points),
        points=points,
        closed=closed,
        traceable=traceable,
        decorative=decorative,
        symbol_hint=node.get("data-symbol-key", "").strip(),
        source_element_id=node.get("data-source-element-id", ""),
        target_element_id=node.get("data-target-element-id", ""),
        flow_direction=node.get("data-flow-direction", "none"),
    )


def _text(
    node: ET.Element,
    *,
    ref: str,
    group_ref: str,
    matrix: Matrix,
    style: dict[str, str],
) -> SvgText | None:
    base_x = _attribute_float(node, "x", 0.0)
    base_y = _attribute_float(node, "y", 0.0)
    font_size = _font_size(style.get("font-size", "12"))
    text_anchor = style.get("text-anchor", "start")
    tspans = [child for child in node if _local(child.tag) == "tspan"]
    lines: list[tuple[str, float, float, float, str]] = []
    if not tspans:
        content = " ".join("".join(node.itertext()).split())
        if content:
            lines.append((content, base_x, base_y, font_size, text_anchor))
    else:
        current = [node.text or "", base_x, base_y, font_size, text_anchor]

        def flush() -> None:
            content = " ".join(current[0].split())
            if content:
                lines.append((content, current[1], current[2], current[3], current[4]))

        for tspan in tspans:
            child_style = _merged_style(tspan, style)
            child_font_size = _font_size(child_style.get("font-size", str(font_size)))
            positioned = any(name in tspan.attrib for name in ("x", "y", "dx", "dy"))
            if positioned:
                flush()
                current[0] = ""
                current[1] = _attribute_float(tspan, "x", current[1]) + _attribute_float(tspan, "dx", 0.0)
                current[2] = _attribute_float(tspan, "y", current[2]) + _attribute_float(tspan, "dy", 0.0)
                current[3] = child_font_size
                current[4] = child_style.get("text-anchor", text_anchor)
            else:
                current[3] = max(current[3], child_font_size)
            if _visible(child_style):
                current[0] += "".join(tspan.itertext())
            current[0] += tspan.tail or ""
        flush()
    if not lines:
        return None
    boxes: list[Bounds] = []
    for content, x, y, line_font_size, line_anchor in lines:
        width = annotation_text_width(content, line_font_size)
        offset = width / 2 if line_anchor == "middle" else width if line_anchor == "end" else 0.0
        corners = [
            _apply(matrix, point)
            for point in (
                (x - offset, y - line_font_size),
                (x - offset + width, y - line_font_size),
                (x - offset + width, y + line_font_size * 0.3),
                (x - offset, y + line_font_size * 0.3),
            )
        ]
        boxes.append(_bounds(tuple(corners)))
    return SvgText(
        ref=ref,
        group_ref=group_ref,
        text=" ".join(line[0] for line in lines),
        anchor=_apply(matrix, (lines[0][1], lines[0][2])),
        bounds=(
            min(box[0] for box in boxes),
            min(box[1] for box in boxes),
            max(box[2] for box in boxes),
            max(box[3] for box in boxes),
        ),
        font_size=lines[0][3],
        text_anchor=lines[0][4],
        parent_element_id=node.get("data-parent-element-id", ""),
    )


def _font_size(value: str) -> float:
    match = _SINGLE_NUMBER.fullmatch(value)
    if match is None:
        raise ValueError(f"font-size {value!r} is invalid")
    size = float(match.group(1))
    if not math.isfinite(size) or size <= 0:
        raise ValueError("font-size must be positive and finite")
    return size


def _decode(payload: bytes) -> str:
    try:
        if payload.startswith((b"\xff\xfe", b"\xfe\xff")) or b"\x00<\x00" in payload[:32] or payload.startswith(b"\x00<"):
            return payload.decode("utf-16")
        return payload.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SvgImportError(str(exc), code="svg_decode_invalid") from exc


def _view_box(root: ET.Element) -> Bounds:
    raw = root.get("viewBox", "")
    try:
        if raw:
            values = _numbers(raw)
        else:
            values = [0.0, 0.0, _attribute_float(root, "width", 0.0), _attribute_float(root, "height", 0.0)]
    except ValueError as exc:
        raise SvgImportError(str(exc), code="svg_viewbox_invalid") from exc
    if len(values) != 4 or values[2] <= 0 or values[3] <= 0:
        raise SvgImportError("SVG viewBox must have positive finite dimensions", code="svg_viewbox_invalid")
    return tuple(values)


def _check_xml_limits(root: ET.Element) -> None:
    count = 0
    stack = [(root, 1)]
    while stack:
        node, depth = stack.pop()
        count += 1
        if count > SVG_MAX_XML_NODES:
            raise SvgImportError("SVG XML node count exceeds the limit", code="svg_xml_node_limit")
        if depth > SVG_MAX_XML_DEPTH:
            raise SvgImportError("SVG XML depth exceeds the limit", code="svg_xml_depth_limit")
        stack.extend((child, depth + 1) for child in node)


def parse_svg_document(payload: bytes) -> SvgDocument:
    if len(payload) > SVG_MAX_SOURCE_BYTES:
        raise SvgImportError("SVG payload exceeds the byte limit", code="svg_payload_too_large")
    text = _decode(payload)
    if re.search(r"<html\b", text[:8192], re.IGNORECASE):
        raise SvgImportError("expected an SVG root, not an HTML document", code="svg_schema_invalid")
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.IGNORECASE):
        raise SvgImportError("DTD and external entities are not allowed", code="xxe_not_allowed")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise SvgImportError(str(exc), code="svg_xml_invalid") from exc
    if _local(root.tag) != "svg":
        raise SvgImportError("expected an SVG root", code="svg_schema_invalid")
    if _namespace(root.tag) not in {"", SVG_NAMESPACE}:
        raise SvgImportError("SVG root uses a foreign namespace", code="svg_namespace_invalid")
    _check_xml_limits(root)
    ids = {node.get("id", ""): node for node in root.iter() if node.get("id")}
    reader = _Reader(ids=ids)
    reader.visit(
        root,
        matrix=IDENTITY,
        inherited_style={"font-size": "12", "text-anchor": "start"},
        group_ref="",
        path="/svg",
    )
    reader.geometry.sort(key=lambda item: item.ref)
    reader.texts.sort(key=lambda item: item.ref)
    reader.groups.sort(key=lambda item: item.ref)
    reader.issues.sort(key=lambda item: (item.code, item.ref, item.message))
    return SvgDocument(
        view_box=_view_box(root),
        geometry=tuple(reader.geometry),
        texts=tuple(reader.texts),
        groups=tuple(reader.groups),
        issues=tuple(reader.issues),
    )


__all__ = [
    "SVG_VECTOR_VERSION",
    "Bounds",
    "SvgDocument",
    "SvgGeometry",
    "SvgGroup",
    "SvgImportError",
    "SvgIssue",
    "SvgText",
    "parse_svg_document",
]
