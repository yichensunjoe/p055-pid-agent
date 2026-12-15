from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from collections import defaultdict, deque
from dataclasses import dataclass, field
from io import BytesIO, StringIO
from math import cos, radians, sin
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from .annotation_layout import annotation_text_width
from .engineering_ir import signal_type_for_medium
from .models import StrictModel
from .pidqa_verifier import PidqaQuestion, PidqaQuiz
from .visual_readback_judge import VisualClarityFinding


class ReadbackError(ValueError):
    def __init__(self, message: str, *, code: str):
        super().__init__(message)
        self.code = code


class ReadbackIssue(StrictModel):
    code: str
    format: str
    message: str
    element_ids: list[str] = Field(default_factory=list)
    page: int | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class ReadbackAnswer(StrictModel):
    format: str
    status: str
    actual_answer_json: str = ""
    correct: bool = False


class ReadbackQuestionResult(StrictModel):
    question_id: str
    category: str
    correct: bool
    answers: dict[str, ReadbackAnswer]


class ReadbackReport(StrictModel):
    schema_name: Literal["pid-agent.readback-report"] = Field(
        default="pid-agent.readback-report", alias="schema"
    )
    version: Literal[1] = 1
    formats: dict[str, dict[str, Any]]
    total_questions: int
    correct_questions: int
    readback_qa_accuracy: float
    question_results: list[ReadbackQuestionResult]
    issues: list[ReadbackIssue]
    findings: list[VisualClarityFinding]
    skipped_checks: list[str]


@dataclass
class _Connector:
    source: str = ""
    target: str = ""
    process_tag: str = ""
    nominal_diameter: str = ""
    medium: str = ""
    flow_direction: str = "none"
    crossing_style: str = "none"
    points: list[tuple[float, float]] = field(default_factory=list)


@dataclass
class _Text:
    element_id: str
    lines: list[str]
    bounds: tuple[float, float, float, float] | None = None


@dataclass
class _Observation:
    symbols: dict[str, str] = field(default_factory=dict)
    symbol_kinds: dict[str, str] = field(default_factory=dict)
    labels: dict[str, list[str]] = field(default_factory=dict)
    connectors: dict[str, _Connector] = field(default_factory=dict)
    texts: list[_Text] = field(default_factory=list)
    pages: list[list[str]] = field(default_factory=list)
    junctions: list[tuple[float, float]] = field(default_factory=list)
    jump_geometries: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    gap_bridges: list[tuple[float, float, float, float]] = field(default_factory=list)
    pdf_variants: list[list[str]] = field(default_factory=list)


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


_IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _multiply(left: tuple[float, ...], right: tuple[float, ...]) -> tuple[float, ...]:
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


def _transform(value: str) -> tuple[float, ...]:
    matrix = _IDENTITY
    for operation, raw in re.findall(r"(translate|rotate|scale|matrix)\(([^)]*)\)", value):
        numbers = [float(item) for item in re.findall(r"[-+]?(?:\d*\.)?\d+(?:[eE][-+]?\d+)?", raw)]
        if operation == "matrix" and len(numbers) == 6:
            current = tuple(numbers)
        elif operation == "translate" and numbers:
            x = numbers[0]
            y = numbers[1] if len(numbers) > 1 else 0.0
            current = (1.0, 0.0, 0.0, 1.0, x, y)
        elif operation == "scale" and numbers:
            x = numbers[0]
            y = numbers[1] if len(numbers) > 1 else x
            current = (x, 0.0, 0.0, y, 0.0, 0.0)
        elif operation == "rotate" and numbers:
            angle = radians(numbers[0])
            rotation = (cos(angle), sin(angle), -sin(angle), cos(angle), 0.0, 0.0)
            if len(numbers) >= 3:
                x, y = numbers[1], numbers[2]
                current = _multiply(
                    _multiply((1.0, 0.0, 0.0, 1.0, x, y), rotation),
                    (1.0, 0.0, 0.0, 1.0, -x, -y),
                )
            else:
                current = rotation
        else:
            continue
        matrix = _multiply(matrix, current)
    return matrix


def _apply(matrix: tuple[float, ...], point: tuple[float, float]) -> tuple[float, float]:
    a, b, c, d, e, f = matrix
    x, y = point
    return a * x + c * y + e, b * x + d * y + f


def _visible(node: ET.Element) -> bool:
    declarations = {}
    for item in node.get("style", "").split(";"):
        if ":" in item:
            key, value = item.split(":", 1)
            declarations[key.strip().casefold()] = value.strip().casefold()

    def value(name: str, default: str = "") -> str:
        return declarations.get(name, node.get(name, default)).strip().casefold()

    if value("display") == "none" or value("visibility") in {"hidden", "collapse"}:
        return False
    try:
        if float(value("opacity", "1")) <= 0:
            return False
    except ValueError:
        return False
    if _local(node.tag) == "text":
        try:
            fill_visible = value("fill", "black") not in {"none", "transparent"} and float(
                value("fill-opacity", "1")
            ) > 0
            stroke_visible = value("stroke", "none") not in {"none", "transparent"} and float(
                value("stroke-opacity", "1")
            ) > 0
        except ValueError:
            return False
        return fill_visible or stroke_visible
    return True


def _points(value: str) -> list[tuple[float, float]]:
    numbers = [float(item) for item in re.findall(r"[-+]?(?:\d*\.)?\d+(?:[eE][-+]?\d+)?", value)]
    return list(zip(numbers[::2], numbers[1::2], strict=False))


def _svg_observation(payload: bytes) -> tuple[_Observation, list[VisualClarityFinding]]:
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ReadbackError(str(exc), code="svg_invalid") from exc
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.IGNORECASE):
        raise ReadbackError("DTD and external entities are not allowed", code="xxe_not_allowed")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ReadbackError(str(exc), code="svg_invalid") from exc
    viewbox = [float(item) for item in root.get("viewBox", "0 0 0 0").replace(",", " ").split()]
    if len(viewbox) != 4:
        raise ReadbackError("SVG viewBox is invalid", code="svg_invalid")
    observation = _Observation()
    texts: list[_Text] = []
    last_jump = ""

    def visit(
        node: ET.Element,
        symbol_parent: str = "",
        matrix: tuple[float, ...] = _IDENTITY,
    ) -> None:
        nonlocal last_jump
        if not _visible(node):
            return
        matrix = _multiply(matrix, _transform(node.get("transform", "")))
        kind = _local(node.tag)
        if kind == "g" and node.get("data-symbol-key"):
            symbol_parent = node.get("id", "")
            observation.symbols[symbol_parent] = node.get("data-symbol-key", "")
            observation.symbol_kinds[symbol_parent] = node.get("data-engineering-kind", "")
        if kind == "g" and node.get("data-element-type") == "junction":
            for child in node:
                if _local(child.tag) == "circle":
                    observation.junctions.append(
                        (float(child.get("cx", "0")), float(child.get("cy", "0")))
                    )
        if kind == "text":
            tspans = [child for child in node if _local(child.tag) == "tspan"]
            lines = [child.text or "" for child in tspans] if tspans else [node.text or ""]
            explicit_parent = node.get("data-parent-element-id", "")
            symbol_label = node.get("data-symbol-label") == "true"
            if explicit_parent:
                observation.labels.setdefault(explicit_parent, []).extend(lines)
            elif symbol_parent and symbol_label:
                observation.labels.setdefault(symbol_parent, []).extend(lines)
            bounds = None
            try:
                x = float(node.get("x", "0"))
                y = float(node.get("y", "0"))
                size = float(node.get("font-size", "12"))
                width = max(annotation_text_width(line, size) for line in lines)
                anchor = node.get("text-anchor", "start")
                offset = width / 2 if anchor == "middle" else width if anchor == "end" else 0.0
                height = size * (1.3 + (len(lines) - 1) * 1.35)
                local = (x - offset, y - size, x - offset + width, y - size + height)
                corners = [
                    _apply(matrix, point)
                    for point in (
                        (local[0], local[1]),
                        (local[2], local[1]),
                        (local[2], local[3]),
                        (local[0], local[3]),
                    )
                ]
                bounds = (
                    min(point[0] for point in corners),
                    min(point[1] for point in corners),
                    max(point[0] for point in corners),
                    max(point[1] for point in corners),
                )
            except ValueError:
                bounds = None
            text_id = node.get("id", "") or f"svg_text_{len(texts)}"
            texts.append(_Text(element_id=text_id, lines=lines, bounds=bounds))
        if node.get("data-crossing-bridge") == "gap":
            gap_pts: list[tuple[float, float]] = []
            if kind == "path":
                gap_pts = [_apply(matrix, pt) for pt in _points(node.get("d", ""))]
            elif kind == "line":
                try:
                    gap_pts = [
                        _apply(matrix, (float(node.get("x1", "0")), float(node.get("y1", "0")))),
                        _apply(matrix, (float(node.get("x2", "0")), float(node.get("y2", "0")))),
                    ]
                except ValueError:
                    gap_pts = []
            elif kind == "rect":
                try:
                    rx = float(node.get("x", "0"))
                    ry = float(node.get("y", "0"))
                    rw = float(node.get("width", "0"))
                    rh = float(node.get("height", "0"))
                    gap_pts = [
                        _apply(matrix, (rx, ry)),
                        _apply(matrix, (rx + rw, ry + rh)),
                    ]
                except ValueError:
                    gap_pts = []
            if gap_pts:
                observation.gap_bridges.append(
                    (
                        min(pt[0] for pt in gap_pts),
                        min(pt[1] for pt in gap_pts),
                        max(pt[0] for pt in gap_pts),
                        max(pt[1] for pt in gap_pts),
                    )
                )
        if kind == "path":
            if node.get("data-crossing-bridge") == "gap" or node.get("data-crossing-restore") == "gap":
                last_jump = ""
            else:
                jump_for = node.get("data-jump-for", "")
                if jump_for:
                    observation.jump_geometries[jump_for].append(node.get("d", ""))
                    last_jump = jump_for
                elif last_jump:
                    observation.jump_geometries[last_jump].append(node.get("d", ""))
                    last_jump = ""
        if kind == "polyline" and node.get("data-flow-direction") is not None:
            observation.connectors[node.get("id", "")] = _Connector(
                source=node.get("data-source-element-id", ""),
                target=node.get("data-target-element-id", ""),
                process_tag=node.get("data-process-tag", ""),
                nominal_diameter=node.get("data-nominal-diameter", ""),
                medium=node.get("data-medium", ""),
                flow_direction=node.get("data-flow-direction", "none"),
                crossing_style=node.get("data-crossing-style", "none"),
                points=_points(node.get("points", "")),
            )
        for child in node:
            visit(child, symbol_parent, matrix)

    visit(root)
    observation.texts = texts
    findings = _svg_text_findings(texts, viewbox)
    findings.extend(_svg_crossing_findings(observation))
    return observation, findings


def _visual_finding(code: str, reason: str, element_ids: list[str], details: dict | None = None):
    finding_details = {"reason": reason, **(details or {})}
    return VisualClarityFinding(
        finding_id="visual_" + hashlib.sha256(
            _canonical({"reason": reason, "elements": element_ids, "details": finding_details}).encode()
        ).hexdigest()[:32],
        code=code,
        layer="layer1_deterministic",
        message=reason,
        element_ids=element_ids,
        details=finding_details,
    )


def _svg_text_findings(texts: list[_Text], viewbox: list[float]) -> list[VisualClarityFinding]:
    findings: list[VisualClarityFinding] = []
    x, y, width, height = viewbox
    for text in texts:
        if text.bounds is None:
            continue
        x1, y1, x2, y2 = text.bounds
        if x1 < x or y1 < y or x2 > x + width or y2 > y + height:
            findings.append(
                _visual_finding("VISUAL_TAG_AMBIGUOUS", "TEXT_CLIPPED", [text.element_id])
            )
    for index, left in enumerate(texts):
        if left.bounds is None:
            continue
        for right in texts[index + 1 :]:
            if right.bounds is None:
                continue
            if (
                left.bounds[0] < right.bounds[2]
                and right.bounds[0] < left.bounds[2]
                and left.bounds[1] < right.bounds[3]
                and right.bounds[1] < left.bounds[3]
            ):
                findings.append(
                    _visual_finding(
                        "VISUAL_TAG_AMBIGUOUS",
                        "TEXT_OVERLAP",
                        sorted([left.element_id, right.element_id]),
                    )
                )
    return findings


def _cross(a: tuple[float, float], b: tuple[float, float]) -> float:
    return a[0] * b[1] - a[1] * b[0]


def _intersection(
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
    d: tuple[float, float],
) -> tuple[float, float] | None:
    r = (b[0] - a[0], b[1] - a[1])
    s = (d[0] - c[0], d[1] - c[1])
    denominator = _cross(r, s)
    if abs(denominator) < 1e-9:
        return None
    offset = (c[0] - a[0], c[1] - a[1])
    t = _cross(offset, s) / denominator
    u = _cross(offset, r) / denominator
    epsilon = 1e-6
    if not (epsilon < t < 1 - epsilon and epsilon < u < 1 - epsilon):
        return None
    return a[0] + t * r[0], a[1] + t * r[1]


def _has_jump_geometry(
    observation: _Observation, connector_id: str, point: tuple[float, float]
) -> bool:
    containing = 0
    for geometry in observation.jump_geometries.get(connector_id, []):
        points = _points(geometry)
        if not points:
            continue
        if (
            min(item[0] for item in points) - 1e-6 <= point[0] <= max(item[0] for item in points) + 1e-6
            and min(item[1] for item in points) - 1e-6 <= point[1] <= max(item[1] for item in points) + 1e-6
        ):
            containing += 1
    return containing >= 2


def _has_gap_bridge(observation: _Observation, point: tuple[float, float]) -> bool:
    return any(
        x1 - 1e-6 <= point[0] <= x2 + 1e-6 and y1 - 1e-6 <= point[1] <= y2 + 1e-6
        for x1, y1, x2, y2 in observation.gap_bridges
    )


def _svg_crossing_findings(observation: _Observation) -> list[VisualClarityFinding]:
    findings: list[VisualClarityFinding] = []
    seen: set[tuple[str, str, float, float]] = set()
    connectors = sorted(observation.connectors.items())
    for index, (left_id, left) in enumerate(connectors):
        for right_id, right in connectors[index + 1 :]:
            for a, b in zip(left.points, left.points[1:], strict=False):
                for c, d in zip(right.points, right.points[1:], strict=False):
                    point = _intersection(a, b, c, d)
                    if point is None or any(
                        abs(point[0] - junction[0]) < 1e-6
                        and abs(point[1] - junction[1]) < 1e-6
                        for junction in observation.junctions
                    ):
                        continue
                    if (
                        _has_gap_bridge(observation, point)
                        or (
                            left.crossing_style == "jump"
                            and _has_jump_geometry(observation, left_id, point)
                        )
                        or (
                            right.crossing_style == "jump"
                            and _has_jump_geometry(observation, right_id, point)
                        )
                    ):
                        continue
                    key = (left_id, right_id, round(point[0], 6), round(point[1], 6))
                    if key in seen:
                        continue
                    seen.add(key)
                    findings.append(
                        _visual_finding(
                            "VISUAL_CROSSING_CONFUSED",
                            "UNBRIDGED_CROSSING",
                            sorted([left_id, right_id]),
                            {"x": point[0], "y": point[1]},
                        )
                    )
    return findings


def _xdata(entity) -> dict[str, str]:
    import ezdxf

    try:
        rows = entity.get_xdata("PID_AGENT")
    except ezdxf.DXFValueError:
        return {}
    values = [str(value) for code, value in rows if code == 1000]
    result = {}
    for value in values:
        if "=" in value:
            key, item = value.split("=", 1)
            result[key] = item
    return result


def _dxf_observation(payload: bytes) -> tuple[_Observation, list[ReadbackIssue], int]:
    try:
        import ezdxf

        model = ezdxf.read(StringIO(payload.decode("utf-8")))
    except Exception as exc:
        raise ReadbackError(str(exc), code="dxf_invalid") from exc
    auditor = model.audit()
    issues = [
        ReadbackIssue(
            code="DXF_AUDIT_ERROR",
            format="dxf",
            message=str(error),
        )
        for error in auditor.errors
    ]
    observation = _Observation()
    entities = list(model.modelspace())
    for entity in entities:
        metadata = _xdata(entity)
        element_id = metadata.get("element_id", "")
        kind = metadata.get("element_type", "")
        if element_id and kind.startswith("symbol_") and metadata.get("symbol_key"):
            observation.symbols[element_id] = metadata["symbol_key"]
            observation.symbol_kinds[element_id] = metadata.get("engineering_kind", "")
        if entity.dxftype() == "TEXT":
            value = entity.dxf.text
            parent = metadata.get("parent_element_id", "")
            if not parent and kind == "symbol_label":
                parent = element_id
            if parent:
                observation.labels.setdefault(parent, []).append(value)
        if entity.dxftype() == "LWPOLYLINE" and kind == "connector":
            observation.connectors[element_id] = _Connector(
                source=metadata.get("source_element_id") or metadata.get("source", "").split(":", 1)[0],
                target=metadata.get("target_element_id") or metadata.get("target", "").split(":", 1)[0],
                process_tag=metadata.get("process_tag", ""),
                nominal_diameter=metadata.get("nominal_diameter", ""),
                medium=metadata.get("medium", ""),
                flow_direction=metadata.get("flow_direction", "none"),
                crossing_style=metadata.get("crossing_style", "none"),
                points=[(float(point[0]), float(point[1])) for point in entity.get_points("xy")],
            )
    return observation, issues, len(entities)


def _pdf_observation(payload: bytes) -> _Observation:
    from pypdf import PdfReader

    try:
        reader = PdfReader(BytesIO(payload))
        pages = []
        variants = []
        for page in reader.pages:
            chunks = []
            positions = []
            pending_text = []
            operation_counter = 0
            last_operation = None

            def before(operator, operands, *_args, pending_text=pending_text):
                nonlocal operation_counter
                if operator not in {b"Tj", b"TJ"}:
                    return
                operation_counter += 1
                fragments = None
                if operator == b"TJ":
                    array = operands[0] if operands else []
                    if any(
                        isinstance(item, (int, float)) and item >= 1000 for item in array
                    ):
                        fragments = [
                            item.decode("latin-1").strip() if isinstance(item, bytes) else item.strip()
                            for item in array
                            if isinstance(item, (str, bytes)) and item.strip()
                        ]
                pending_text.append((operation_counter, fragments))

            def collect(
                text,
                *_args,
                pending_text=pending_text,
                chunks=chunks,
                positions=positions,
            ):
                nonlocal last_operation
                if not text.strip():
                    return
                operation, fragments = pending_text.pop(0) if pending_text else (None, None)
                position = tuple(_args[1]) if len(_args) > 1 else ()
                if fragments is not None:
                    chunks.extend(fragments)
                    positions.extend(position for _fragment in fragments)
                    last_operation = None
                    return
                normalized = text.strip().replace("\n", "")
                if not normalized:
                    return
                if operation is not None and operation == last_operation and chunks:
                    chunks[-1] += normalized
                else:
                    chunks.append(normalized)
                    positions.append(position)
                last_operation = operation

            page.extract_text(visitor_operand_before=before, visitor_text=collect)
            merged = []
            index = 0
            while index < len(chunks):
                value = chunks[index]
                position = positions[index]
                index += 1
                while index < len(chunks) and positions[index] == position:
                    value += chunks[index]
                    index += 1
                merged.append(value)
            pages.append(chunks)
            variants.extend((chunks, merged))
    except Exception as exc:
        raise ReadbackError(str(exc), code="pdf_invalid") from exc
    return _Observation(pages=pages, pdf_variants=variants)


def _ppm_metrics(payload: bytes) -> tuple[int, int, float, float]:
    try:
        magic, dimensions, maximum, pixels = payload.split(b"\n", 3)
        width, height = (int(value) for value in dimensions.split())
        if magic != b"P6" or int(maximum) != 255 or width <= 0 or height <= 0:
            raise ValueError("unsupported PPM")
        nonwhite = sum(
            1
            for index in range(0, len(pixels) - 2, 3)
            if min(pixels[index : index + 3]) < 245
        )
        border = {
            *range(width),
            *range(width * (height - 1), width * height),
            *(row * width for row in range(height)),
            *(row * width + width - 1 for row in range(height)),
        }
        border_nonwhite = sum(
            min(pixels[index * 3 : index * 3 + 3]) < 245 for index in border
        )
        return width, height, nonwhite / (width * height), border_nonwhite / len(border)
    except (ValueError, IndexError) as exc:
        raise ReadbackError(str(exc), code="pdf_raster_invalid") from exc


def _pdf_raster_issues(payload: bytes, page_count: int) -> tuple[list[ReadbackIssue], list[str]]:
    executable = shutil.which("pdftoppm")
    if executable is None:
        return [], ["pdf_raster:pdftoppm_unavailable"]
    issues: list[ReadbackIssue] = []
    with tempfile.TemporaryDirectory(prefix="pid-readback-pdf-") as directory:
        source = Path(directory) / "drawing.pdf"
        source.write_bytes(payload)
        for page in range(1, page_count + 1):
            prefix = Path(directory) / f"page-{page}"
            result = subprocess.run(
                [executable, "-f", str(page), "-l", str(page), "-r", "72", "-singlefile", str(source), str(prefix)],
                capture_output=True,
                timeout=30,
            )
            if result.returncode != 0:
                issues.append(
                    ReadbackIssue(
                        code="PDF_RASTER_FAILED",
                        format="pdf",
                        page=page,
                        message=result.stderr.decode("utf-8", errors="replace"),
                    )
                )
                continue
            width, height, nonwhite, border_nonwhite = _ppm_metrics(
                prefix.with_suffix(".ppm").read_bytes()
            )
            if nonwhite < 0.0001:
                issues.append(
                    ReadbackIssue(
                        code="PDF_PAGE_BLANK",
                        format="pdf",
                        page=page,
                        message="PDF page raster is blank.",
                        details={"width": width, "height": height, "nonwhite_ratio": nonwhite},
                    )
                )
            if border_nonwhite > 0:
                issues.append(
                    ReadbackIssue(
                        code="PDF_PAGE_EDGE_CLIPPED",
                        format="pdf",
                        page=page,
                        message="PDF page has visible ink on its outer raster edge.",
                        details={"border_nonwhite_ratio": border_nonwhite},
                    )
                )
    return issues, []


def _tag(labels: dict[str, list[str]], element_id: str) -> str:
    lines = labels.get(element_id, [])
    return lines[-1] if lines else ""


def _name(labels: dict[str, list[str]], element_id: str) -> str:
    lines = labels.get(element_id, [])
    return "\n".join(lines[:-1]) if len(lines) > 1 else ""


def _path(start: str, target: str, connectors: dict[str, _Connector]) -> list[str] | None:
    adjacency: dict[str, list[str]] = defaultdict(list)
    for connector in connectors.values():
        if connector.flow_direction == "reverse":
            adjacency[connector.target].append(connector.source)
        elif connector.flow_direction == "none":
            adjacency[connector.source].append(connector.target)
            adjacency[connector.target].append(connector.source)
        else:
            adjacency[connector.source].append(connector.target)
    distance = {start: 0}
    counts = {start: 1}
    parents: dict[str, list[str]] = {}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        for neighbour in sorted(set(adjacency.get(node, []))):
            next_distance = distance[node] + 1
            if neighbour not in distance:
                distance[neighbour] = next_distance
                counts[neighbour] = counts[node]
                parents[neighbour] = [node]
                queue.append(neighbour)
            elif distance[neighbour] == next_distance:
                counts[neighbour] += counts[node]
                parents[neighbour].append(node)
    if counts.get(target) != 1:
        return None
    result = [target]
    while result[-1] != start:
        result.append(parents[result[-1]][0])
    return list(reversed(result))


def _pdf_value(question: PidqaQuestion, variants: list[list[str]]) -> Any:
    answers = []
    for lines in variants:
        if question.query.get("field") == "tag":
            subject = question.query.get("subject_name", "").splitlines()
            for index in range(len(lines) - len(subject) + 1):
                if lines[index : index + len(subject)] == subject:
                    answer_index = index + len(subject)
                    if answer_index < len(lines):
                        answers.append(lines[answer_index])
                    break
            continue
        subject = question.query.get("subject_tag", "")
        try:
            index = lines.index(subject)
            line_count = int(question.query.get("name_line_count", "1"))
            if index >= line_count:
                answers.append("\n".join(lines[index - line_count : index]))
        except (ValueError, IndexError):
            continue
    if question.query.get("field") == "name":
        expected_length = int(question.query.get("name_character_count", "-1"))
        for answer in answers:
            if len(answer) == expected_length:
                return answer
    return answers[0] if answers else None


def _process_connectors(observation: _Observation) -> dict[str, _Connector]:
    return {
        connector_id: connector
        for connector_id, connector in observation.connectors.items()
        if signal_type_for_medium(connector.medium) is None
        and not (
            observation.symbol_kinds.get(connector.source) == "instrument"
            and observation.symbol_kinds.get(connector.target) == "instrument"
        )
    }


def _answer(question: PidqaQuestion, observation: _Observation, format: str) -> tuple[bool, Any]:
    query = question.query
    subject = query.get("subject", "")
    if format == "pdf":
        if subject != "object_value":
            return False, None
        return True, _pdf_value(question, observation.pdf_variants or observation.pages)
    if subject == "symbol_count":
        return True, sum(
            key == query.get("symbol_key") for key in observation.symbols.values()
        )
    if subject == "degree":
        element_id = query.get("element_id", "")
        return True, sum(
            element_id in {connector.source, connector.target}
            for connector in _process_connectors(observation).values()
        )
    if subject == "direct_connections":
        element_id = query.get("element_id", "")
        peers = {
            connector.target if connector.source == element_id else connector.source
            for connector in _process_connectors(observation).values()
            if element_id in {connector.source, connector.target}
        }
        return True, sorted(_tag(observation.labels, peer) for peer in peers)
    if subject == "directed_path":
        path = _path(
            query.get("source_element_id", ""),
            query.get("target_element_id", ""),
            _process_connectors(observation),
        )
        return True, [_tag(observation.labels, node) for node in path] if path else None
    if subject == "object_value":
        element_id = query.get("element_id", "")
        value = _tag(observation.labels, element_id) if query.get("field") == "tag" else _name(observation.labels, element_id)
        return True, value or None
    if subject == "line_value":
        connector = observation.connectors.get(query.get("connector_id", ""))
        if connector is None:
            return True, None
        values = {
            "line_number": connector.process_tag,
            "nominal_diameter": connector.nominal_diameter,
            "medium": connector.medium,
        }
        return True, values.get(query.get("field", "")) or None
    if subject == "flow_direction":
        connector = observation.connectors.get(query.get("connector_id", ""))
        return True, connector.flow_direction if connector else None
    return False, None


def verify_rendered_readback(
    *,
    quiz: PidqaQuiz,
    svg_bytes: bytes,
    pdf_bytes: bytes,
    dxf_bytes: bytes,
    raster_check: bool = True,
) -> ReadbackReport:
    svg, findings = _svg_observation(svg_bytes)
    dxf, issues, entity_count = _dxf_observation(dxf_bytes)
    pdf = _pdf_observation(pdf_bytes)
    skipped: list[str] = []
    if raster_check:
        raster_issues, skipped = _pdf_raster_issues(pdf_bytes, len(pdf.pages))
        issues.extend(raster_issues)
    else:
        skipped = ["pdf_raster:disabled"]
    observations = {"svg": svg, "pdf": pdf, "dxf": dxf}
    results: list[ReadbackQuestionResult] = []
    for question in quiz.questions:
        answers: dict[str, ReadbackAnswer] = {}
        for format, observation in observations.items():
            capable, actual = _answer(question, observation, format)
            if not capable:
                continue
            actual_json = _canonical(actual) if actual is not None else ""
            correct = actual is not None and actual_json == question.ground_truth_json
            answers[format] = ReadbackAnswer(
                format=format,
                status="answered" if actual is not None else "unanswered",
                actual_answer_json=actual_json,
                correct=correct,
            )
        results.append(
            ReadbackQuestionResult(
                question_id=question.question_id,
                category=question.category,
                correct=bool(answers) and all(answer.correct for answer in answers.values()),
                answers=answers,
            )
        )
    correct_count = sum(result.correct for result in results)
    return ReadbackReport(
        formats={
            "svg": {"valid": True, "symbol_count": len(svg.symbols), "connector_count": len(svg.connectors)},
            "pdf": {"valid": bool(pdf.pages), "page_count": len(pdf.pages)},
            "dxf": {"valid": True, "entity_count": entity_count, "connector_count": len(dxf.connectors)},
        },
        total_questions=len(results),
        correct_questions=correct_count,
        readback_qa_accuracy=round(correct_count / len(results), 4) if results else 0.0,
        question_results=results,
        issues=issues,
        findings=findings,
        skipped_checks=skipped,
    )


__all__ = [
    "ReadbackAnswer",
    "ReadbackError",
    "ReadbackIssue",
    "ReadbackQuestionResult",
    "ReadbackReport",
    "verify_rendered_readback",
]
