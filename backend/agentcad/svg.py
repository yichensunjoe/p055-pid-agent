from __future__ import annotations

import copy
import os
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from html import escape
from math import atan2, cos, floor, hypot, radians, sin
from typing import Any

from .engineering_ir import engineering_kind_for_symbol
from .exporting import ExportBounds, elements_in_bounds, visible_elements
from .models import ConnectorElement, Document, Element, Point, Style
from .symbols import SymbolRegistry

SVG_NAMESPACE = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NAMESPACE)

MM_TO_PX_96DPI = 96.0 / 25.4
DTTN_GAP_HALF_PX = 4.7
DTTN_ARROW_LENGTH_PX = 14.0
DTTN_ARROW_WIDTH_PX = 9.4
DTTN_HEAT_TRACE_OFFSET_PX = 3.6
DTTN_HEAT_TRACE_WIDTH_PX = 0.76
DTTN_HEAT_TRACE_DASH = (6.0, 4.0)
DTTN_HEAT_TRACE_DASH_STR = "6.0,4.0"

# Note: CairoSVG selects ONLY the first font family before the first comma
# (`font_family.split(',')[0]`), while browsers walk the full CSS fallback list.
# On macOS, `Heiti SC` natively covers Simplified Chinese (`钍`, `电投钍能`) AND
# all engineering symbols (`→`, `℃`, `×`, `³`, `²`, `±`, `Φ`, `｜`, `°`), whereas
# `PingFang SC` renders `.notdef` tofu boxes for engineering symbols in Cairo.
SVG_FONT_FAMILY = (
    (
        "Heiti SC, STHeiti, Hiragino Sans, Hiragino Sans GB, Arial Unicode MS, "
        "Apple Symbols, PingFang SC, "
        if sys.platform == "darwin"
        else ""
    )
    + ("Microsoft YaHei, Arial Unicode MS, " if os.name == "nt" else "")
    + "Noto Sans CJK SC, Noto Sans CJK, Heiti SC, STHeiti, Hiragino Sans, "
    "Hiragino Sans GB, Arial Unicode MS, Apple Symbols, PingFang SC, "
    "Microsoft YaHei, DejaVu Sans, sans-serif"
)

_ENGINEERING_PROBE_CHARS = ("→", "℃", "×", "³", "²", "±", "Φ", "｜", "钍")
_FALLBACK_CHAR_MAP = {
    "℃": "°C",
    "｜": " | ",
    "→": "->",
    "×": "x",
    "±": "+/-",
    "³": "3",
    "²": "2",
    "Φ": "DN",
}


def load_cairosvg():
    """Import cairosvg, with a macOS Homebrew fallback for cairo discovery.

    Homebrew installs cairo under /opt/homebrew/lib (Apple Silicon) or
    /usr/local/lib (Intel). cairocffi resolves the library through
    ctypes.util.find_library, which re-reads DYLD_LIBRARY_PATH on every call
    (pure-Python macholib), so adding the Homebrew lib dir to the environment
    and retrying the import works without touching the system.
    """
    try:
        import cairosvg

        return cairosvg
    except OSError:
        for candidate in (
            "/opt/homebrew/lib",
            "/usr/local/lib",
        ):
            if os.path.isdir(candidate) and os.path.exists(
                os.path.join(candidate, "libcairo.2.dylib")
            ):
                existing = os.environ.get("DYLD_LIBRARY_PATH", "")
                os.environ["DYLD_LIBRARY_PATH"] = (
                    f"{candidate}:{existing}" if existing else candidate
                )
                import cairosvg

                return cairosvg
        raise


def is_dttn_profile(document: Document) -> bool:
    return str(document.metadata.get("cad_profile", "")).strip().lower() == "dttn"


@dataclass(frozen=True)
class _SegmentRecord:
    connector: ConnectorElement
    index: int
    first: Point
    second: Point


def _attrs(
    style: Style,
    *,
    scale_strokes: bool = False,
    stroke_width_override: float | None = None,
) -> str:
    dash = ""
    if style.dash:
        dash = f' stroke-dasharray="{",".join(str(value) for value in style.dash)}"'
    vector_effect = "" if scale_strokes else ' vector-effect="non-scaling-stroke"'
    sw = style.stroke_width if stroke_width_override is None else stroke_width_override
    return (
        f' stroke="{escape(style.stroke, quote=True)}"'
        f' fill="{escape(style.fill, quote=True)}"'
        f' stroke-width="{sw}"'
        f' opacity="{style.opacity}"{dash}'
        f"{vector_effect}"
    )


def _points(points: list[Any]) -> str:
    return " ".join(f"{point.x},{point.y}" for point in points)


def _render_symbol_shape(
    shape: dict[str, Any],
    *,
    counter_rotation: float = 0,
    text_fill: str | None = None,
    scale_strokes: bool = False,
) -> str:
    kind = shape.get("type")
    dash = ""
    raw_dash = shape.get("dash")
    if (
        isinstance(raw_dash, (list, tuple))
        and raw_dash
        and all(
            isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0
            for value in raw_dash
        )
    ):
        dash = f' stroke-dasharray="{",".join(str(value) for value in raw_dash)}"'

    raw_stroke = shape.get("stroke")
    stroke_attr = (
        f' stroke="{escape(str(raw_stroke), quote=True)}"'
        if isinstance(raw_stroke, str) and raw_stroke.strip()
        else ""
    )
    raw_sw = shape.get("stroke_width")
    stroke_width_attr = (
        f' stroke-width="{raw_sw}"'
        if isinstance(raw_sw, (int, float)) and not isinstance(raw_sw, bool) and raw_sw > 0
        else ""
    )

    if kind in {"line", "polyline", "rect", "circle", "path"}:
        raw_fill = shape.get("fill", "none")
        fill_value = "none" if raw_fill is None else str(raw_fill)
        fill_attr = f' fill="{escape(fill_value, quote=True)}"'
        style_overrides = f"{stroke_attr}{stroke_width_attr}{fill_attr}{dash}"
        if kind == "line":
            return (
                f'<line x1="{shape["x1"]}" y1="{shape["y1"]}" '
                f'x2="{shape["x2"]}" y2="{shape["y2"]}"{style_overrides} />'
            )
        if kind == "polyline":
            points = " ".join(f"{x},{y}" for x, y in shape["points"])
            tag = "polygon" if shape.get("closed") else "polyline"
            return f'<{tag} points="{points}"{style_overrides} />'
        if kind == "rect":
            return (
                f'<rect x="{shape["x"]}" y="{shape["y"]}" '
                f'width="{shape["width"]}" height="{shape["height"]}" '
                f'rx="{shape.get("rx", 0)}"{style_overrides} />'
            )
        if kind == "circle":
            return (
                f'<circle cx="{shape["cx"]}" cy="{shape["cy"]}" '
                f'r="{shape["r"]}"{style_overrides} />'
            )
        return f'<path d="{escape(str(shape["d"]), quote=True)}"{style_overrides} />'

    if kind == "text":
        transform = (
            f' transform="rotate({-counter_rotation} {shape["x"]} {shape["y"]})"'
            if counter_rotation
            else ""
        )
        if "fill" in shape and shape["fill"] is not None:
            text_fill_attr = f' fill="{escape(str(shape["fill"]), quote=True)}"'
        elif text_fill is not None and scale_strokes:
            text_fill_attr = f' fill="{escape(text_fill, quote=True)}"'
        else:
            text_fill_attr = ""
        text_stroke_attr = (
            stroke_attr
            if stroke_attr
            else (' stroke="none"' if scale_strokes else "")
        )
        return (
            f'<text x="{shape["x"]}" y="{shape["y"]}" '
            f'font-size="{shape.get("font_size", 12)}" '
            f'text-anchor="{shape.get("anchor", "middle")}"'
            f"{text_fill_attr}{text_stroke_attr}{stroke_width_attr}{dash}{transform}>"
            f"{escape(str(shape.get('text', '')))}</text>"
        )
    return ""


def _dedupe_polyline_points(points: list[Point]) -> list[Point]:
    cleaned: list[Point] = []
    for pt in points:
        if not cleaned or hypot(pt.x - cleaned[-1].x, pt.y - cleaned[-1].y) > 1e-6:
            cleaned.append(pt)
    return cleaned


def _offset_polyline(points: list[Point], offset: float) -> list[Point]:
    cleaned = _dedupe_polyline_points(points)
    if len(cleaned) < 2:
        return cleaned
    normals: list[tuple[float, float]] = []
    tangents: list[tuple[float, float]] = []
    for first, second in zip(cleaned, cleaned[1:], strict=False):
        dx = second.x - first.x
        dy = second.y - first.y
        seg_len = hypot(dx, dy)
        if seg_len <= 1e-6:
            continue
        tx, ty = dx / seg_len, dy / seg_len
        tangents.append((tx, ty))
        # Right-hand normal (-ty, tx): places horizontal left->right trace at +Y (below pipe,
        # opposite above-pipe line labels) and preserves non-crossing inner/outer miters at bends.
        normals.append((-ty, tx))
    if not normals:
        return []

    result: list[Point] = [
        Point(
            x=round(cleaned[0].x + offset * normals[0][0], 4),
            y=round(cleaned[0].y + offset * normals[0][1], 4),
        )
    ]
    for idx in range(1, len(cleaned) - 1):
        vertex = cleaned[idx]
        t1x, t1y = tangents[idx - 1]
        t2x, t2y = tangents[idx]
        n1x, n1y = normals[idx - 1]
        n2x, n2y = normals[idx]
        denom = t1x * t2y - t1y * t2x
        if abs(denom) > 1e-6:
            dnx, dny = n2x - n1x, n2y - n1y
            s = offset * (dnx * t2y - dny * t2x) / denom
            max_miter = abs(offset) * 2.0
            s = max(-max_miter, min(max_miter, s))
            mx = vertex.x + offset * n1x + s * t1x
            my = vertex.y + offset * n1y + s * t1y
        else:
            mx = vertex.x + offset * n2x
            my = vertex.y + offset * n2y
        result.append(Point(x=round(mx, 4), y=round(my, 4)))

    result.append(
        Point(
            x=round(cleaned[-1].x + offset * normals[-1][0], 4),
            y=round(cleaned[-1].y + offset * normals[-1][1], 4),
        )
    )
    return result


def _double_walled_widths(stroke_width: float) -> tuple[float, float]:
    outer_width = round(max(4.4, stroke_width * 2.3), 2)
    wall_width = max(1.1, stroke_width * 0.62)
    core_width = round(max(2.0, outer_width - 2.0 * wall_width), 2)
    return outer_width, core_width


def _render_element(
    element: Element,
    registry: SymbolRegistry,
    *,
    background: str = "#ffffff",
    scale_strokes: bool = False,
) -> str:
    attrs = _attrs(element.style, scale_strokes=scale_strokes)
    common = (
        f' data-layer-id="{escape(element.layer_id, quote=True)}"'
        f' data-system-id="{escape(element.system_id, quote=True)}"'
    )
    if element.type == "line":
        return (
            f'<line id="{escape(element.id, quote=True)}" x1="{element.start.x}" '
            f'y1="{element.start.y}" x2="{element.end.x}" y2="{element.end.y}"{attrs}{common} />'
        )
    if element.type == "polyline":
        tag = "polygon" if element.closed else "polyline"
        return f'<{tag} id="{escape(element.id, quote=True)}" points="{_points(element.points)}"{attrs}{common} />'
    if element.type == "rectangle":
        return (
            f'<rect id="{escape(element.id, quote=True)}" x="{element.x}" y="{element.y}" '
            f'width="{element.width}" height="{element.height}" rx="{element.corner_radius}"{attrs}{common} />'
        )
    if element.type == "circle":
        return (
            f'<circle id="{escape(element.id, quote=True)}" cx="{element.center.x}" '
            f'cy="{element.center.y}" r="{element.radius}"{attrs}{common} />'
        )
    if element.type == "text":
        parent_id = str(element.metadata.get("parent_element_id", ""))
        parent_attribute = (
            f' data-parent-element-id="{escape(parent_id, quote=True)}"' if parent_id else ""
        )
        raw_rotation = element.metadata.get("rotation")
        rotation = (
            float(raw_rotation)
            if isinstance(raw_rotation, (int, float)) and not isinstance(raw_rotation, bool)
            else 0.0
        )
        transform_attr = (
            f' transform="rotate({rotation} {element.position.x} {element.position.y})"'
            if abs(rotation) > 1e-9
            else ""
        )
        halo_attr = (
            ' paint-order="stroke fill" stroke="#FFFFFF" stroke-width="3.0" stroke-linejoin="round"'
            if element.metadata.get("halo") is True
            else ""
        )
        raw_fw = element.metadata.get("font_weight")
        fw_attr = (
            f' font-weight="{escape(str(raw_fw), quote=True)}"'
            if isinstance(raw_fw, (str, int)) and not isinstance(raw_fw, bool) and str(raw_fw).strip()
            else ""
        )
        content = escape(element.text)
        if "\n" in element.text:
            raw_line_sizes = element.metadata.get("line_font_sizes")
            line_sizes = (
                [float(v) for v in raw_line_sizes if isinstance(v, (int, float)) and not isinstance(v, bool)]
                if isinstance(raw_line_sizes, list)
                else []
            )
            raw_mono = element.metadata.get("monospace_lines")
            mono_set = (
                {int(i) for i in raw_mono if isinstance(i, int) and not isinstance(i, bool)}
                if isinstance(raw_mono, list)
                else set()
            )
            lines_split = element.text.split("\n")
            tspans: list[str] = []
            for index, line in enumerate(lines_split):
                line_fs = (
                    line_sizes[index]
                    if index < len(line_sizes) and line_sizes[index] > 0
                    else None
                )
                fs_span_attr = (
                    f' font-size="{line_fs:g}"'
                    if line_fs is not None and abs(line_fs - element.font_size) > 1e-3
                    else ""
                )
                ls_attr = ' letter-spacing="0.35"' if index in mono_set else ""
                dy_val = 0 if index == 0 else element.font_size * 1.35
                tspans.append(
                    f'<tspan x="{element.position.x}" dy="{dy_val:g}"{fs_span_attr}{ls_attr}>'
                    f"{escape(line)}</tspan>"
                )
            content = "".join(tspans)
        return (
            f'<text id="{escape(element.id, quote=True)}" x="{element.position.x}" '
            f'y="{element.position.y}" font-size="{element.font_size}" '
            f'text-anchor="{element.anchor}" fill="{escape(element.style.stroke, quote=True)}" '
            f'opacity="{element.style.opacity}"{fw_attr}{halo_attr}{transform_attr}{parent_attribute}{common}>{content}</text>'
        )
    if element.type == "junction":
        junction_stroke = (
            "#000000" if scale_strokes or element.style.stroke == "#111827" else element.style.stroke
        )
        label = ""
        if element.label:
            label = (
                f'<text x="{element.position.x + 8}" y="{element.position.y - 8}" '
                f'font-size="12" fill="{escape(junction_stroke, quote=True)}">'
                f"{escape(element.label)}</text>"
            )
        return (
            f'<g id="{escape(element.id, quote=True)}" data-element-type="junction"{common}>'
            f'<circle cx="{element.position.x}" cy="{element.position.y}" r="{element.radius}" '
            f'fill="{escape(junction_stroke, quote=True)}" '
            f'stroke="{escape(junction_stroke, quote=True)}" '
            f'opacity="{element.style.opacity}" />{label}</g>'
        )
    if element.type == "connector":
        source_id = element.source.element_id if element.source else None
        target_id = element.target.element_id if element.target else None
        source_port = element.source.port_id if element.source else None
        target_port = element.target.port_id if element.target else None
        ve_attr = "" if scale_strokes else ' vector-effect="non-scaling-stroke"'
        double_walled = element.metadata.get("double_walled") is True
        heat_traced = element.metadata.get("heat_traced") is True
        connector_attrs = attrs
        dw_attr = ""
        extra_pieces: list[str] = []
        pts_str = _points(element.points)
        if double_walled:
            outer_sw, core_sw = _double_walled_widths(element.style.stroke_width)
            connector_attrs = _attrs(
                element.style, scale_strokes=scale_strokes, stroke_width_override=outer_sw
            )
            dw_attr = ' data-double-walled="true"'
            extra_pieces.append(
                f'<polyline data-double-walled-core="{escape(element.id, quote=True)}" '
                f'points="{pts_str}" stroke="{escape(background, quote=True)}" '
                f'fill="none" stroke-width="{core_sw}" opacity="{element.style.opacity}"{ve_attr} />'
            )
        if heat_traced:
            traced_points = _offset_polyline(element.points, DTTN_HEAT_TRACE_OFFSET_PX)
            if len(traced_points) >= 2:
                extra_pieces.append(
                    f'<polyline data-heat-traced-for="{escape(element.id, quote=True)}" '
                    f'points="{_points(traced_points)}" '
                    f'stroke="{escape(element.style.stroke, quote=True)}" fill="none" '
                    f'stroke-width="{DTTN_HEAT_TRACE_WIDTH_PX}" opacity="{element.style.opacity}" '
                    f'stroke-dasharray="{DTTN_HEAT_TRACE_DASH_STR}"{ve_attr} />'
                )
        base_polyline = (
            f'<polyline id="{escape(element.id, quote=True)}" points="{pts_str}"'
            f'{connector_attrs}{common}{dw_attr} data-process-tag="{escape(element.process_tag, quote=True)}" '
            f'data-medium="{escape(element.medium, quote=True)}" '
            f'data-nominal-diameter="{escape(element.nominal_diameter, quote=True)}" '
            f'data-flow-direction="{element.flow_direction}" '
            f'data-crossing-style="{element.crossing_style}" '
            f'data-source-element-id="{escape(source_id or "", quote=True)}" '
            f'data-source-port-id="{escape(source_port or "", quote=True)}" '
            f'data-target-element-id="{escape(target_id or "", quote=True)}" '
            f'data-target-port-id="{escape(target_port or "", quote=True)}" '
            f'data-routing="{escape(element.routing, quote=True)}" />'
        )
        return base_polyline + "".join(extra_pieces)
    if element.type == "symbol":
        definition = registry.get(element.symbol_key)
        engineering_kind = engineering_kind_for_symbol(element, registry)
        sx = element.width / definition.width
        sy = element.height / definition.height
        embedded_off_page_label = element.metadata.get("embedded_off_page_label")
        has_embedded = isinstance(embedded_off_page_label, str) and bool(embedded_off_page_label)
        text_overrides = element.metadata.get("text_overrides")
        if not isinstance(text_overrides, dict):
            text_overrides = {}
        is_nc_valve = element.metadata.get("valve_normal_state") == "NC"
        isa_bubble = element.metadata.get("isa_bubble")
        isa_circle = (
            next((s for s in definition.shapes if s.get("type") == "circle"), None)
            if isinstance(isa_bubble, dict) and isa_bubble.get("func")
            else None
        )
        rendered_shapes: list[str] = []
        if isa_circle is not None and isinstance(isa_bubble, dict):
            cx = float(isa_circle["cx"])
            cy = float(isa_circle["cy"])
            r = float(isa_circle["r"])
            for shape in definition.shapes:
                if shape.get("type") == "line":
                    d1 = hypot(float(shape["x1"]) - cx, float(shape["y1"]) - cy)
                    d2 = hypot(float(shape["x2"]) - cx, float(shape["y2"]) - cy)
                    if max(d1, d2) > r + 1.0:
                        rendered_shapes.append(
                            _render_symbol_shape(
                                shape,
                                counter_rotation=element.rotation,
                                text_fill=element.style.stroke,
                                scale_strokes=scale_strokes,
                            )
                        )
            stroke_col = escape(element.style.stroke, quote=True)
            mount = str(isa_bubble.get("mount", "local"))
            func_txt = escape(str(isa_bubble.get("func", "")), quote=True)
            loop_txt = escape(str(isa_bubble.get("loop", "")), quote=True)
            txt_guard = ' stroke="none"' if scale_strokes else ""
            rot_attr = (
                f' transform="rotate({-element.rotation:g} {cx:g} {cy:g})"'
                if element.rotation
                else ""
            )
            if mount == "dcs":
                rendered_shapes.append(
                    f'<rect x="{cx - r:g}" y="{cy - r:g}" width="{2 * r:g}" height="{2 * r:g}" '
                    f'fill="#FFFFFF" stroke="{stroke_col}" stroke-width="0.95" />'
                )
                rendered_shapes.append(
                    f'<circle cx="{cx:g}" cy="{cy:g}" r="{r:g}" '
                    f'fill="none" stroke="{stroke_col}" stroke-width="0.85" />'
                )
            elif mount == "sis":
                rendered_shapes.append(
                    f'<rect x="{cx - r:g}" y="{cy - r:g}" width="{2 * r:g}" height="{2 * r:g}" '
                    f'fill="#FFFFFF" stroke="{stroke_col}" stroke-width="0.95" />'
                )
                rendered_shapes.append(
                    f'<polygon points="{cx:g},{cy - r:g} {cx + r:g},{cy:g} '
                    f'{cx:g},{cy + r:g} {cx - r:g},{cy:g}" '
                    f'fill="none" stroke="{stroke_col}" stroke-width="0.85" />'
                )
            else:
                rendered_shapes.append(
                    f'<circle cx="{cx:g}" cy="{cy:g}" r="{r:g}" '
                    f'fill="#FFFFFF" stroke="{stroke_col}" stroke-width="1.05" />'
                )
            if mount in {"panel", "dcs", "sis"}:
                rendered_shapes.append(
                    f'<line x1="{cx - r:g}" y1="{cy:g}" x2="{cx + r:g}" y2="{cy:g}" '
                    f'stroke="{stroke_col}" stroke-width="0.76"{rot_attr} />'
                )
            func_fs = round(r * (0.42 if len(str(isa_bubble.get("func", ""))) >= 4 else 0.50), 2)
            loop_fs = round(r * 0.46, 2)
            if loop_txt:
                rendered_shapes.append(
                    f'<text x="{cx:g}" y="{round(cy - r * 0.22, 2):g}" text-anchor="middle" '
                    f'font-size="{func_fs:g}" fill="{stroke_col}"{txt_guard}{rot_attr}>{func_txt}</text>'
                )
                rendered_shapes.append(
                    f'<text x="{cx:g}" y="{round(cy + r * 0.62, 2):g}" text-anchor="middle" '
                    f'font-size="{loop_fs:g}" fill="{stroke_col}"{txt_guard}{rot_attr}>{loop_txt}</text>'
                )
            else:
                rendered_shapes.append(
                    f'<text x="{cx:g}" y="{round(cy + func_fs * 0.35, 2):g}" text-anchor="middle" '
                    f'font-size="{func_fs:g}" fill="{stroke_col}"{txt_guard}{rot_attr}>{func_txt}</text>'
                )
        else:
            for index, shape in enumerate(definition.shapes):
                if has_embedded and shape.get("type") == "text":
                    continue
                if (
                    is_nc_valve
                    and shape.get("type") == "polyline"
                    and shape.get("closed")
                    and shape.get("fill") == "#FFFFFF"
                ):
                    shape = {**shape, "fill": "#000000"}
                if (
                    not has_embedded
                    and shape.get("type") == "text"
                    and str(index) in text_overrides
                ):
                    override = text_overrides[str(index)]
                    if isinstance(override, dict) and "x" in override and "y" in override:
                        shape = {**shape, "x": override["x"], "y": override["y"]}
                rendered_shapes.append(
                    _render_symbol_shape(
                        shape,
                        counter_rotation=element.rotation,
                        text_fill=element.style.stroke,
                        scale_strokes=scale_strokes,
                    )
                )
        shapes = "".join(rendered_shapes)
        label_stroke_guard = ' stroke="none"' if scale_strokes else ""
        cavity_meta = element.metadata.get("cavity_label")
        has_cavity_label = False
        if isinstance(cavity_meta, dict):
            raw_cav_lines = cavity_meta.get("lines")
            cav_lines = (
                [str(ln) for ln in raw_cav_lines if str(ln).strip()]
                if isinstance(raw_cav_lines, list)
                else [ln for ln in str(cavity_meta.get("text", "")).split("\n") if ln.strip()]
            )
            if cav_lines:
                has_cavity_label = True
                cav_x = round(float(cavity_meta.get("x", definition.width / 2)), 4)
                cav_y = round(float(cavity_meta.get("y", definition.height / 2)), 4)
                cav_fs = round(float(cavity_meta.get("font_size", 11.0)), 3)
                cav_anchor = str(cavity_meta.get("anchor", "middle"))
                fscale_min = max(0.25, min(sx, sy))
                world_fs = round(cav_fs * fscale_min, 3)
                inv_sx = round(1.0 / max(1e-4, sx), 6)
                inv_sy = round(1.0 / max(1e-4, sy), 6)
                rot_part = f" rotate({-element.rotation:g})" if element.rotation else ""
                cav_transform = (
                    f' transform="translate({cav_x:g} {cav_y:g}) scale({inv_sx:g} {inv_sy:g}){rot_part}"'
                )
                cav_fw_raw = cavity_meta.get("font_weight", "600")
                cav_fw = (
                    f' font-weight="{escape(str(cav_fw_raw), quote=True)}"'
                    if cav_fw_raw
                    else ""
                )
                if cavity_meta.get("halo", True) is True:
                    cav_stroke = (
                        ' paint-order="stroke fill" stroke="#FFFFFF" '
                        'stroke-width="3.2" stroke-linejoin="round"'
                    )
                else:
                    cav_stroke = ' stroke="none"'
                if len(cav_lines) == 1:
                    cav_content = escape(cav_lines[0])
                else:
                    cav_content = "".join(
                        f'<tspan x="0" dy="{0 if i == 0 else round(world_fs * 1.25, 3):g}">'
                        f"{escape(ln)}</tspan>"
                        for i, ln in enumerate(cav_lines)
                    )
                shapes += (
                    f'<text x="0" y="0" text-anchor="{escape(cav_anchor, quote=True)}" '
                    f'font-size="{world_fs:g}" data-symbol-label="true" data-cavity-label="true" '
                    f'fill="{escape(element.style.stroke, quote=True)}"'
                    f"{cav_fw}{cav_stroke}{cav_transform}>{cav_content}</text>"
                )
        if not has_cavity_label and isinstance(embedded_off_page_label, str) and embedded_off_page_label:
            label_font_size = max(
                7.0,
                min(13.0, 96.0 / max(1, len(embedded_off_page_label))),
            )
            label_x = definition.width / 2
            label_y = definition.height / 2
            label_transform = (
                f' transform="rotate({-element.rotation:g} {label_x} {label_y})"'
                if element.rotation
                else ""
            )
            shapes += (
                f'<text x="{label_x}" y="{label_y}" text-anchor="middle" '
                f'font-size="{label_font_size:g}" fill="{escape(element.style.stroke, quote=True)}"'
                f"{label_stroke_guard}{label_transform}>"
                f"{escape(embedded_off_page_label)}</text>"
            )
        label = ""
        if element.label:
            override = element.metadata.get("annotation_label_position")
            anchor = element.metadata.get("annotation_label_anchor", "middle")
            if isinstance(override, dict):
                dx = float(override["x"]) - element.position.x
                dy = float(override["y"]) - element.position.y
                angle = radians(element.rotation)
                label_x = (dx * cos(angle) + dy * sin(angle)) / sx
                label_y = (-dx * sin(angle) + dy * cos(angle)) / sy
            else:
                label_x = definition.width / 2
                label_y = definition.height + 16
            transform = (
                f' transform="rotate({-element.rotation} {label_x} {label_y})"'
                if element.rotation
                else ""
            )
            label = (
                f'<text x="{label_x:g}" y="{label_y:g}" text-anchor="{escape(anchor, quote=True)}" '
                f'font-size="12" data-symbol-label="true" fill="{escape(element.style.stroke, quote=True)}"'
                f"{label_stroke_guard}{transform}>"
                f"{escape(element.label)}</text>"
            )
        return (
            f'<g id="{escape(element.id, quote=True)}" '
            f'transform="translate({element.position.x} {element.position.y}) '
            f'rotate({element.rotation} {element.width / 2} {element.height / 2}) scale({sx} {sy})"'
            f'{attrs}{common} data-symbol-key="{escape(element.symbol_key, quote=True)}" '
            f'data-engineering-kind="{engineering_kind}">{shapes}{label}</g>'
        )
    return ""


def _is_no_arrow_connector(connector: ConnectorElement) -> bool:
    return (
        connector.flow_direction == "none"
        or bool(connector.style.dash)
        or str(connector.metadata.get("line_service_tier", "")).strip().lower() == "instrument"
    )


def _path_point(points: list[Point], fraction: float) -> tuple[Point, float]:
    segments = [
        (first, second, hypot(second.x - first.x, second.y - first.y))
        for first, second in zip(points, points[1:], strict=False)
    ]
    total = sum(length for _, _, length in segments)
    if total <= 0:
        return points[0], 0.0
    target = total * fraction
    walked = 0.0
    for first, second, length in segments:
        if walked + length >= target and length > 0:
            ratio = (target - walked) / length
            point = Point(
                x=first.x + (second.x - first.x) * ratio,
                y=first.y + (second.y - first.y) * ratio,
            )
            return point, atan2(second.y - first.y, second.x - first.x)
        walked += length
    first, second, _ = segments[-1]
    return second, atan2(second.y - first.y, second.x - first.x)


def _select_primary_forward_segment(connector: ConnectorElement) -> tuple[Point, Point, float]:
    ordered = (
        list(reversed(connector.points))
        if connector.flow_direction == "reverse"
        else list(connector.points)
    )
    segments = [
        (first, second, hypot(second.x - first.x, second.y - first.y))
        for first, second in zip(ordered, ordered[1:], strict=False)
        if hypot(second.x - first.x, second.y - first.y) > 1e-6
    ]
    if not segments:
        pt = ordered[0]
        return pt, pt, 0.0
    net_dx = ordered[-1].x - ordered[0].x
    net_dy = ordered[-1].y - ordered[0].y
    forward_segments = [
        seg
        for seg in segments
        if (seg[1].x - seg[0].x) * net_dx + (seg[1].y - seg[0].y) * net_dy >= -1e-9
    ]
    pool = forward_segments if forward_segments else segments
    return max(pool, key=lambda item: item[2])


def _render_arrow(
    connector: ConnectorElement,
    *,
    dttn_profile: bool = False,
    crossing_points: list[Point] | None = None,
) -> str:
    if _is_no_arrow_connector(connector):
        return ""
    if dttn_profile:
        seg_start, seg_end, seg_len = _select_primary_forward_segment(connector)
        if seg_len <= 1e-6:
            return ""
        angle = atan2(seg_end.y - seg_start.y, seg_end.x - seg_start.x)
        ux, uy = cos(angle), sin(angle)
        vx, vy = -uy, ux
        arrow_len = (
            DTTN_ARROW_LENGTH_PX
            if seg_len >= DTTN_ARROW_LENGTH_PX + 0.5
            else max(5.0, seg_len * 0.85)
        )
        arrow_width = arrow_len * (DTTN_ARROW_WIDTH_PX / DTTN_ARROW_LENGTH_PX)
        half_len = arrow_len / 2.0
        half_width = arrow_width / 2.0
        fraction = {"start": 0.18, "middle": 0.5, "end": 0.82}[connector.arrow_position]
        if seg_len > arrow_len:
            center_dist = min(seg_len - half_len, max(half_len, seg_len * fraction))
            if crossing_points and seg_len >= arrow_len + 24.0:
                seg_cross_dists: list[float] = []
                for cpt in crossing_points:
                    dx_c = cpt.x - seg_start.x
                    dy_c = cpt.y - seg_start.y
                    perp = abs(dx_c * vx + dy_c * vy)
                    proj = dx_c * ux + dy_c * uy
                    if perp <= 1.5 and 0.0 < proj < seg_len:
                        seg_cross_dists.append(proj)
                if seg_cross_dists and any(
                    abs(center_dist - cd) < arrow_len + 5.0 for cd in seg_cross_dists
                ):
                    stops = [0.0, *sorted(seg_cross_dists), seg_len]
                    best_span = max(
                        zip(stops, stops[1:], strict=False),
                        key=lambda pair: pair[1] - pair[0],
                    )
                    if best_span[1] - best_span[0] >= arrow_len + 4.0:
                        center_dist = (best_span[0] + best_span[1]) * 0.5
                        center_dist = min(seg_len - half_len, max(half_len, center_dist))
        else:
            center_dist = seg_len * 0.5
        cx = seg_start.x + ux * center_dist
        cy = seg_start.y + uy * center_dist
        tip = (cx + ux * half_len, cy + uy * half_len)
        bx = cx - ux * half_len
        by = cy - uy * half_len
        left = (bx + vx * half_width, by + vy * half_width)
        right = (bx - vx * half_width, by - vy * half_width)
        return (
            f'<polygon data-arrow-for="{escape(connector.id, quote=True)}" '
            f'points="{tip[0]},{tip[1]} {left[0]},{left[1]} {right[0]},{right[1]}" '
            f'fill="{escape(connector.style.stroke, quote=True)}" opacity="{connector.style.opacity}" />'
        )

    fraction = {"start": 0.15, "middle": 0.5, "end": 0.85}[connector.arrow_position]
    point, angle = _path_point(connector.points, fraction)
    if connector.flow_direction == "reverse":
        angle += 3.141592653589793
    size = max(6.0, connector.style.stroke_width * 3.2)
    tip = (point.x + cos(angle) * size, point.y + sin(angle) * size)
    left = (
        point.x + cos(angle + 2.45) * size,
        point.y + sin(angle + 2.45) * size,
    )
    right = (
        point.x + cos(angle - 2.45) * size,
        point.y + sin(angle - 2.45) * size,
    )
    return (
        f'<polygon data-arrow-for="{escape(connector.id, quote=True)}" '
        f'points="{tip[0]},{tip[1]} {left[0]},{left[1]} {right[0]},{right[1]}" '
        f'fill="{escape(connector.style.stroke, quote=True)}" opacity="{connector.style.opacity}" />'
    )


def _arrow_connectors(connectors: list[ConnectorElement]) -> list[ConnectorElement]:
    """Render one arrow for each logical route and declared direction.

    Instrument taps split a logical pipe into multiple connector elements. Flow
    semantics stay on every segment, while the drawing should not expose those
    internal splits as a row of repeated arrowheads. Dashed and instrument-tier
    signal/tap lines never carry process flow arrowheads.
    """

    selected: dict[tuple[str, str], ConnectorElement] = {}
    lengths: dict[tuple[str, str], float] = {}
    for connector in connectors:
        if _is_no_arrow_connector(connector):
            continue
        route_value = connector.metadata.get("main_route_id")
        route_id = route_value if isinstance(route_value, str) and route_value else connector.id
        key = (route_id, connector.flow_direction)
        length = sum(
            abs(second.x - first.x) + abs(second.y - first.y)
            for first, second in zip(connector.points, connector.points[1:], strict=False)
        )
        current = selected.get(key)
        if current is None or length > lengths[key] or (
            length == lengths[key] and connector.id < current.id
        ):
            selected[key] = connector
            lengths[key] = length
    selected_ids = {connector.id for connector in selected.values()}
    return [connector for connector in connectors if connector.id in selected_ids]


def _crossing(first: Point, second: Point, third: Point, fourth: Point) -> Point | None:
    first_horizontal = first.y == second.y
    third_horizontal = third.y == fourth.y
    if first_horizontal == third_horizontal:
        return None
    horizontal_start, horizontal_end = (first, second) if first_horizontal else (third, fourth)
    vertical_start, vertical_end = (third, fourth) if first_horizontal else (first, second)
    x = vertical_start.x
    y = horizontal_start.y
    if not (
        min(horizontal_start.x, horizontal_end.x) < x < max(horizontal_start.x, horizontal_end.x)
        and min(vertical_start.y, vertical_end.y) < y < max(vertical_start.y, vertical_end.y)
    ):
        return None
    return Point(x=x, y=y)


def _segment_cells(record: _SegmentRecord, cell_size: float) -> set[tuple[int, int]]:
    x1 = floor(min(record.first.x, record.second.x) / cell_size)
    x2 = floor(max(record.first.x, record.second.x) / cell_size)
    y1 = floor(min(record.first.y, record.second.y) / cell_size)
    y2 = floor(max(record.first.y, record.second.y) / cell_size)
    return {(x, y) for x in range(x1, x2 + 1) for y in range(y1, y2 + 1)}


def _connector_crossing_mode(connector: ConnectorElement, *, dttn_profile: bool) -> str:
    explicit = (
        getattr(connector, "jump_style", None)
        or connector.metadata.get("jump_style")
        or connector.metadata.get("crossing_mode")
    )
    if isinstance(explicit, str) and explicit.strip().lower() in {"gap", "arc"}:
        return explicit.strip().lower()
    return "gap" if dttn_profile else "arc"


def _pipe_priority(connector: ConnectorElement) -> tuple[int, float]:
    tier = str(connector.metadata.get("line_service_tier", "")).strip().lower()
    if tier == "primary":
        rank = 3
    elif _is_no_arrow_connector(connector) and connector.flow_direction != "none" or bool(
        connector.style.dash
    ) or tier == "instrument":
        rank = 1
    else:
        rank = 2
    return rank, round(connector.style.stroke_width, 4)


def _render_gap_break(
    continuous_rec: _SegmentRecord,
    broken_rec: _SegmentRecord,
    point: Point,
    background: str,
    *,
    scale_strokes: bool,
) -> str:
    broken_conn = broken_rec.connector
    cont_conn = continuous_rec.connector
    ve_attr = "" if scale_strokes else ' vector-effect="non-scaling-stroke"'
    if broken_conn.metadata.get("double_walled") is True:
        base_broken_width, _ = _double_walled_widths(broken_conn.style.stroke_width)
    else:
        base_broken_width = broken_conn.style.stroke_width
    mask_width = base_broken_width + (
        9.0 if broken_conn.metadata.get("heat_traced") is True else 3.2
    )

    gap_half = DTTN_GAP_HALF_PX
    if cont_conn.metadata.get("double_walled") is True:
        cont_outer, _ = _double_walled_widths(cont_conn.style.stroke_width)
        gap_half += max(0.0, (cont_outer - cont_conn.style.stroke_width) * 0.5)
    if cont_conn.metadata.get("heat_traced") is True:
        gap_half = max(gap_half, DTTN_GAP_HALF_PX + DTTN_HEAT_TRACE_OFFSET_PX)

    if broken_rec.first.y == broken_rec.second.y:
        seg_min = min(broken_rec.first.x, broken_rec.second.x)
        seg_max = max(broken_rec.first.x, broken_rec.second.x)
        x1 = max(seg_min, point.x - gap_half)
        x2 = min(seg_max, point.x + gap_half)
        mask_d = f"M {x1} {point.y} L {x2} {point.y}"
    else:
        seg_min = min(broken_rec.first.y, broken_rec.second.y)
        seg_max = max(broken_rec.first.y, broken_rec.second.y)
        y1 = max(seg_min, point.y - gap_half)
        y2 = min(seg_max, point.y + gap_half)
        mask_d = f"M {point.x} {y1} L {point.x} {y2}"

    restore_half = mask_width / 2.0 + 1.5
    if continuous_rec.first.y == continuous_rec.second.y:
        c_min = min(continuous_rec.first.x, continuous_rec.second.x)
        c_max = max(continuous_rec.first.x, continuous_rec.second.x)
        rx1 = max(c_min, point.x - restore_half)
        rx2 = min(c_max, point.x + restore_half)
        restore_d = f"M {rx1} {point.y} L {rx2} {point.y}"
    else:
        c_min = min(continuous_rec.first.y, continuous_rec.second.y)
        c_max = max(continuous_rec.first.y, continuous_rec.second.y)
        ry1 = max(c_min, point.y - restore_half)
        ry2 = min(c_max, point.y + restore_half)
        restore_d = f"M {point.x} {ry1} L {point.x} {ry2}"

    dash_attr = (
        f' stroke-dasharray="{",".join(str(v) for v in cont_conn.style.dash)}"'
        if cont_conn.style.dash
        else ""
    )
    pieces = [
        f'<path data-crossing-bridge="gap" data-jump-for="{escape(broken_conn.id, quote=True)}" '
        f'data-segment="{broken_rec.index}" d="{mask_d}" '
        f'stroke="{escape(background, quote=True)}" stroke-width="{mask_width}" '
        f'stroke-linecap="butt" fill="none" />'
    ]
    if cont_conn.metadata.get("double_walled") is True:
        outer_sw, core_sw = _double_walled_widths(cont_conn.style.stroke_width)
        pieces.append(
            f'<path data-crossing-restore="gap" data-jump-for="{escape(broken_conn.id, quote=True)}" '
            f'd="{restore_d}" stroke="{escape(cont_conn.style.stroke, quote=True)}" '
            f'stroke-width="{outer_sw}" opacity="{cont_conn.style.opacity}" '
            f'stroke-linecap="butt" fill="none"{dash_attr}{ve_attr} />'
        )
        pieces.append(
            f'<path data-crossing-restore="gap" data-jump-for="{escape(broken_conn.id, quote=True)}" '
            f'd="{restore_d}" stroke="{escape(background, quote=True)}" '
            f'stroke-width="{core_sw}" opacity="{cont_conn.style.opacity}" '
            f'stroke-linecap="butt" fill="none"{ve_attr} />'
        )
    else:
        pieces.append(
            f'<path data-crossing-restore="gap" data-jump-for="{escape(broken_conn.id, quote=True)}" '
            f'd="{restore_d}" stroke="{escape(cont_conn.style.stroke, quote=True)}" '
            f'stroke-width="{cont_conn.style.stroke_width}" opacity="{cont_conn.style.opacity}" '
            f'stroke-linecap="butt" fill="none"{dash_attr}{ve_attr} />'
        )
    if cont_conn.metadata.get("heat_traced") is True:
        cdx = continuous_rec.second.x - continuous_rec.first.x
        cdy = continuous_rec.second.y - continuous_rec.first.y
        clen = hypot(cdx, cdy)
        if clen > 1e-6:
            nx = -cdy / clen * DTTN_HEAT_TRACE_OFFSET_PX
            ny = cdx / clen * DTTN_HEAT_TRACE_OFFSET_PX
            if continuous_rec.first.y == continuous_rec.second.y:
                ht_d = f"M {rx1} {round(point.y + ny, 4)} L {rx2} {round(point.y + ny, 4)}"
            else:
                ht_d = f"M {round(point.x + nx, 4)} {ry1} L {round(point.x + nx, 4)} {ry2}"
            pieces.append(
                f'<path data-crossing-restore="gap" data-jump-for="{escape(broken_conn.id, quote=True)}" '
                f'd="{ht_d}" stroke="{escape(cont_conn.style.stroke, quote=True)}" '
                f'stroke-width="{DTTN_HEAT_TRACE_WIDTH_PX}" opacity="{cont_conn.style.opacity}" '
                f'stroke-dasharray="{DTTN_HEAT_TRACE_DASH_STR}" stroke-linecap="butt" fill="none"{ve_attr} />'
            )
    return "".join(pieces)


def _render_jumps(
    connectors: list[ConnectorElement],
    background: str,
    *,
    junctions: list[Point] | None = None,
    dttn_profile: bool = False,
    scale_strokes: bool = False,
    cell_size: float = 240,
) -> tuple[str, dict[str, list[Point]]]:
    junction_points = junctions or []
    records: list[_SegmentRecord] = []
    record_cells: list[set[tuple[int, int]]] = []
    cells: dict[tuple[int, int], list[int]] = defaultdict(list)
    for connector in connectors:
        for index, (first, second) in enumerate(
            zip(connector.points, connector.points[1:], strict=False)
        ):
            if abs(first.x - second.x) <= 1e-9 and abs(first.y - second.y) <= 1e-9:
                continue
            record = _SegmentRecord(connector, index, first, second)
            record_index = len(records)
            records.append(record)
            seg_cells = _segment_cells(record, cell_size)
            record_cells.append(seg_cells)
            for cell in seg_cells:
                cells[cell].append(record_index)

    pieces: list[str] = []
    crossing_map: dict[str, list[Point]] = defaultdict(list)
    processed_gap_crossings: set[tuple[str, str, float, float]] = set()
    ve_attr = "" if scale_strokes else ' vector-effect="non-scaling-stroke"'

    for record_index, record in enumerate(records):
        connector = record.connector
        mode_self = _connector_crossing_mode(connector, dttn_profile=dttn_profile)
        candidates: set[int] = set()
        for cell in record_cells[record_index]:
            candidates.update(cells.get(cell, []))
        seen_points: set[tuple[float, float]] = set()
        for candidate_index in sorted(candidates):
            if candidate_index == record_index:
                continue
            other = records[candidate_index]
            if other.connector.id == connector.id:
                continue
            point = _crossing(record.first, record.second, other.first, other.second)
            if point is None:
                continue
            if any(
                abs(point.x - jpt.x) < 1e-6 and abs(point.y - jpt.y) < 1e-6
                for jpt in junction_points
            ):
                continue

            mode_other = _connector_crossing_mode(other.connector, dttn_profile=dttn_profile)
            use_gap = mode_self == "gap" or mode_other == "gap"
            if use_gap:
                pair_ids = sorted((connector.id, other.connector.id))
                gap_key = (pair_ids[0], pair_ids[1], round(point.x, 6), round(point.y, 6))
                if gap_key in processed_gap_crossings:
                    continue
                processed_gap_crossings.add(gap_key)
                crossing_map[connector.id].append(point)
                crossing_map[other.connector.id].append(point)
                prio_self = _pipe_priority(connector)
                prio_other = _pipe_priority(other.connector)
                if prio_self > prio_other:
                    continuous_rec, broken_rec = record, other
                elif prio_other > prio_self:
                    continuous_rec, broken_rec = other, record
                elif record.first.y == record.second.y:
                    continuous_rec, broken_rec = record, other
                else:
                    continuous_rec, broken_rec = other, record
                pieces.append(
                    _render_gap_break(
                        continuous_rec,
                        broken_rec,
                        point,
                        background,
                        scale_strokes=scale_strokes,
                    )
                )
                continue

            if connector.crossing_style != "jump" or (point.x, point.y) in seen_points:
                continue
            seen_points.add((point.x, point.y))
            radius = connector.jump_radius
            mask_width = connector.style.stroke_width + 4
            if record.first.y == record.second.y:
                mask = f"M {point.x - radius} {point.y} L {point.x + radius} {point.y}"
                arc = f"M {point.x - radius} {point.y} Q {point.x} {point.y - radius} {point.x + radius} {point.y}"
            else:
                mask = f"M {point.x} {point.y - radius} L {point.x} {point.y + radius}"
                arc = f"M {point.x} {point.y - radius} Q {point.x + radius} {point.y} {point.x} {point.y + radius}"
            pieces.append(
                f'<path data-jump-for="{escape(connector.id, quote=True)}" data-segment="{record.index}" '
                f'd="{mask}" stroke="{escape(background, quote=True)}" stroke-width="{mask_width}" fill="none" />'
                f'<path d="{arc}" stroke="{escape(connector.style.stroke, quote=True)}" '
                f'stroke-width="{connector.style.stroke_width}" opacity="{connector.style.opacity}" '
                f'fill="none"{ve_attr} />'
            )
    return "".join(pieces), crossing_map


def _render_svg_content(
    document: Document,
    registry: SymbolRegistry,
    export_bounds: ExportBounds,
) -> tuple[str, int]:
    dttn_profile = is_dttn_profile(document)
    visible = visible_elements(document)
    rendered_elements = elements_in_bounds(visible, registry, export_bounds)
    connectors = [element for element in rendered_elements if element.type == "connector"]
    junctions = [
        element.position for element in rendered_elements if element.type == "junction"
    ]
    body = "".join(
        _render_element(
            element,
            registry,
            background=document.canvas.background,
            scale_strokes=dttn_profile,
        )
        for element in rendered_elements
    )
    overlays, crossing_map = _render_jumps(
        connectors,
        document.canvas.background,
        junctions=junctions,
        dttn_profile=dttn_profile,
        scale_strokes=dttn_profile,
    )
    arrows = "".join(
        _render_arrow(
            connector,
            dttn_profile=dttn_profile,
            crossing_points=crossing_map.get(connector.id),
        )
        for connector in _arrow_connectors(connectors)
    )
    background = (
        f'<rect x="{export_bounds.x}" y="{export_bounds.y}" '
        f'width="{export_bounds.width}" height="{export_bounds.height}" '
        f'fill="{escape(document.canvas.background, quote=True)}" />'
    )
    return f"{background}{body}{overlays}{arrows}", len(rendered_elements)


def render_svg_fragment(
    document: Document,
    registry: SymbolRegistry,
    bounds: ExportBounds,
    *,
    x: float,
    y: float,
    width: float,
    height: float,
    preserve_aspect_ratio: str = "none",
) -> str:
    content, rendered_count = _render_svg_content(document, registry, bounds)
    return (
        f'<svg x="{x}" y="{y}" width="{width}" height="{height}" '
        f'viewBox="{bounds.x} {bounds.y} {bounds.width} {bounds.height}" '
        f'font-family="{SVG_FONT_FAMILY}" preserveAspectRatio="{escape(preserve_aspect_ratio, quote=True)}" overflow="hidden" '
        f'data-document-id="{escape(document.id, quote=True)}" '
        f'data-revision="{document.revision}" data-rendered-elements="{rendered_count}">'
        f"{content}</svg>"
    )


def render_svg(
    document: Document,
    registry: SymbolRegistry,
    bounds: ExportBounds | None = None,
    *,
    viewport_scale: float = 1,
) -> str:
    export_bounds = bounds or ExportBounds(0, 0, document.canvas.width, document.canvas.height)
    content, rendered_count = _render_svg_content(document, registry, export_bounds)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{export_bounds.width * viewport_scale}" '
        f'height="{export_bounds.height * viewport_scale}" '
        f'viewBox="{export_bounds.x} {export_bounds.y} {export_bounds.width} {export_bounds.height}" '
        f'font-family="{SVG_FONT_FAMILY}" data-document-id="{escape(document.id, quote=True)}" data-revision="{document.revision}" '
        f'data-rendered-elements="{rendered_count}">{content}</svg>'
    )


def _probe_glyph_png(cairosvg: Any, font: str, char: str) -> bytes:
    probe_svg = (
        f'<svg xmlns="{SVG_NAMESPACE}" width="36" height="36" viewBox="0 0 36 36" '
        f'font-family="{escape(font, quote=True)}">'
        '<rect width="36" height="36" fill="#ffffff" />'
        f'<text x="18" y="26" font-size="20" text-anchor="middle" fill="#000000">'
        f"{escape(char)}</text></svg>"
    )
    return cairosvg.svg2png(bytestring=probe_svg.encode("utf-8"), output_width=36, output_height=36)


@lru_cache(maxsize=1)
def _resolve_cairo_font_plan() -> tuple[str, tuple[tuple[str, str], ...]]:
    cairosvg = load_cairosvg()
    if sys.platform == "darwin":
        candidates = (
            "Heiti SC",
            "STHeiti",
            "Arial Unicode MS",
            "Hiragino Sans GB",
            "PingFang SC",
            "DejaVu Sans",
        )
    elif os.name == "nt":
        candidates = ("Microsoft YaHei", "Arial Unicode MS", "SimHei", "DejaVu Sans")
    else:
        candidates = (
            "Noto Sans CJK SC",
            "Noto Sans CJK",
            "WenQuanYi Micro Hei",
            "WenQuanYi Zen Hei",
            "Droid Sans Fallback",
            "Arial Unicode MS",
            "DejaVu Sans",
        )

    best_font = candidates[0]
    best_missing: set[str] | None = None
    for candidate in candidates:
        tofu_png = _probe_glyph_png(cairosvg, candidate, "\u0378")
        blank_png = _probe_glyph_png(cairosvg, candidate, " ")
        missing: set[str] = set()
        for ch in _ENGINEERING_PROBE_CHARS:
            glyph_png = _probe_glyph_png(cairosvg, candidate, ch)
            if glyph_png == tofu_png or glyph_png == blank_png:
                missing.add(ch)
        if not missing:
            return candidate, ()
        if best_missing is None or len(missing) < len(best_missing):
            best_font = candidate
            best_missing = missing

    replacements: list[tuple[str, str]] = []
    if best_missing:
        tofu_best = _probe_glyph_png(cairosvg, best_font, "\u0378")
        degree_ok = _probe_glyph_png(cairosvg, best_font, "°") != tofu_best
        for ch in sorted(best_missing):
            if ch == "℃":
                replacements.append(("℃", "°C" if degree_ok else " degC"))
            elif ch in _FALLBACK_CHAR_MAP:
                replacements.append((ch, _FALLBACK_CHAR_MAP[ch]))
    return best_font, tuple(replacements)


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _replace_missing_chars(node: ET.Element, replacements: tuple[tuple[str, str], ...]) -> None:
    if node.text:
        updated = node.text
        for src, dst in replacements:
            updated = updated.replace(src, dst)
        node.text = updated
    for child in node:
        _replace_missing_chars(child, replacements)
        if child.tail:
            updated_tail = child.tail
            for src, dst in replacements:
                updated_tail = updated_tail.replace(src, dst)
            child.tail = updated_tail


def prepare_svg_for_cairo(svg_markup: str) -> bytes:
    """Adapt canonical SVG2 markup for CairoSVG PNG/PDF rendering.

    1. Ensures Cairo's single-font selector (`font-family.split(',')[0]`) resolves
       to a verified installed CJK + engineering-symbol font, normalizing any glyph
       that would otherwise render as a `.notdef` tofu box on minimal systems.
    2. Expands SVG2 `paint-order="stroke fill"` text halos (unsupported by CairoSVG,
       which paints stroke *over* fill and erases foreground glyphs) into a stroked
       underlay `<text fill="none">` followed by a clean filled foreground `<text>`.
    """
    primary_font, replacements = _resolve_cairo_font_plan()
    default_first = SVG_FONT_FAMILY.split(",", 1)[0].strip()
    needs_font_swap = primary_font != default_first
    needs_halo_expand = "paint-order=" in svg_markup
    if not needs_font_swap and not replacements and not needs_halo_expand:
        return svg_markup.encode("utf-8")

    root = ET.fromstring(svg_markup)
    if needs_font_swap:
        cairo_family = f"{primary_font}, {SVG_FONT_FAMILY}"
        for elem in root.iter():
            if "font-family" in elem.attrib:
                elem.set("font-family", cairo_family)

    if replacements:
        for elem in root.iter():
            if _local_tag(elem.tag) == "text":
                _replace_missing_chars(elem, replacements)

    if needs_halo_expand:
        def expand_parent(parent: ET.Element) -> None:
            children = list(parent)
            inserted = 0
            for idx, child in enumerate(children):
                kind = _local_tag(child.tag)
                if (
                    kind == "text"
                    and child.get("paint-order", "").strip().startswith("stroke")
                    and child.get("stroke", "none") not in {"", "none"}
                ):
                    stroke_color = child.get("stroke", "#FFFFFF")
                    stroke_width = child.get("stroke-width", "3.0")
                    stroke_join = child.get("stroke-linejoin", "round")
                    underlay = copy.deepcopy(child)
                    for attr in (
                        "id",
                        "data-parent-element-id",
                        "data-symbol-label",
                        "data-cavity-label",
                        "paint-order",
                    ):
                        underlay.attrib.pop(attr, None)
                    underlay.set("fill", "none")
                    underlay.set("data-text-halo-underlay", "true")
                    for sub in underlay.iter():
                        if _local_tag(sub.tag) == "tspan":
                            sub.set("fill", "none")
                            sub.set("stroke", stroke_color)
                            sub.set("stroke-width", stroke_width)
                            sub.set("stroke-linejoin", stroke_join)

                    for attr in (
                        "paint-order",
                        "stroke-width",
                        "stroke-linejoin",
                        "stroke-linecap",
                    ):
                        child.attrib.pop(attr, None)
                    child.set("stroke", "none")
                    for sub in child.iter():
                        if _local_tag(sub.tag) == "tspan":
                            sub.set("stroke", "none")

                    parent.insert(idx + inserted, underlay)
                    inserted += 1
                else:
                    expand_parent(child)

        expand_parent(root)

    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def render_png(
    document: Document,
    registry: SymbolRegistry,
    *,
    output_width: int,
    output_height: int,
    bounds: ExportBounds | None = None,
) -> bytes:
    """Render the canonical SVG scene to PNG using one shared implementation."""
    cairosvg = load_cairosvg()
    svg_bytes = prepare_svg_for_cairo(render_svg(document, registry, bounds))
    return cairosvg.svg2png(
        bytestring=svg_bytes,
        output_width=output_width,
        output_height=output_height,
    )
