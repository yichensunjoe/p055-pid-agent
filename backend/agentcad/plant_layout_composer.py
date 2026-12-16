"""Deterministic 1:100 Architectural & Process Equipment Plant Layout Composer (DTTN).

Generates authentic Chinese Nuclear / Chemical Design Institute (国家电投 SPIC · 电投钍能 DTTN)
1:100 plant equipment & pipe-rack floor plan drawings (benchmarking K04-001 architectural
plan + F12-001 mechanical equipment layout) on A1/A0 standard frames in <80 ms with
deterministic fail-closed geometric validation:

1. SPIC / DTTN standard engineering frame (A1 841×594 mm default, or A0 1189×841 mm),
   reverse coordinate zone ring, rotated left counter-signature bar, 5-layer closed
   title block (scale 1:100), upward-growing revision table, general notes, optional
   right-hand equipment schedule & architectural legend, upper-right North Arrow (指北针),
   and centered bottom plan title (`一层工艺设备平面布置图` + double underline + `1:100`).
2. Closed architectural structural axis grid (`1..N` horizontal, `A..Z` skipping `I/O/Z`
   vertical) at exact `1:100` physical millimeter scale (`100 mm real = 1 mm sheet =
   3.779528 px`) + 4-side circle axis bubbles + 3-tier closed outer dimension chains
   (`0.72 px` / `0.19 mm` ultra-fine solid lines with `45°` thick architectural oblique
   tick marks and `-90°` rotated vertical dimension labels).
3. Solid pure-black RC structural frame columns (`600×600 mm`), true-scale double-line
   concrete radiation shield walls (`800~1000 mm` thick with concrete section hatching &
   labyrinth shield doors) and fire partition walls (`240 mm` thick with single/double
   `FM` fire-door swing arcs), underground drain trenches (fine dashed lines), and
   verified collision-free room triad labels (`编号+名称`, `面积 m²`, `标高三角形 ±0.000`).
4. Thick-black (`1.95~2.08 px` / `0.52~0.55 mm`) `1:100` true physical equipment plan
   projections with `#FFFFFF` opaque body masks, `0.76 px` fine mechanical internals,
   `+` dash-dot centerlines extending `15%` past cylindrical contours, native `rows×cols`
   matrix array expansion (e.g. `3×3 = 9` pressurized decay tanks + manifold branches),
   locator dimensions to nearest structural axes, double-line main process pipe racks,
   flanged shield-wall penetration sleeves (`穿墙套管`), exterior boundary penetration
   arrows (strict fail-closed rejection of `off_page_connector` inside rooms!), and
   `45°` bent fine leader callouts with horizontal landing shelves.
5. Deterministic geometric gate `validate_plant_layout(spec, doc)` verifying 0 wall/column
   collisions, 0 equipment overlaps, maintenance clearances, exact physical unit count,
   0 OPCs, and 0 text overlaps or thick-line collisions.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from math import cos, hypot, pi, sin
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from .annotation_layout import Rect, annotation_text_width, text_bounds
from .engineering_sheet_composer import (
    MM_TO_PX,
    PAPER_SIZES,
    PURE_BLACK,
    PURE_WHITE,
    STROKE_PRIMARY_PIPE,
    STROKE_SECONDARY,
    STROKE_THIN_FRAME,
    TITLE_BLOCK_WIDTH,
    dttn_frame_geometry,
    dttn_right_stack_top_y,
    engineering_frame,
)
from .models import (
    AddElementOperation,
    CircleElement,
    Document,
    Element,
    LineElement,
    Point,
    PolylineElement,
    RectangleElement,
    StrictModel,
    Style,
    SymbolElement,
    TextElement,
    new_id,
)

# 1:100 Blueprint Line-Weight Hierarchy (@96 DPI: 1 mm = 3.779528 px)
STROKE_ULTRA_FINE = 0.72      # 0.19 mm: axis grid, 3-tier dimensions, door arcs, hatch
STROKE_DETAIL_FINE = 0.76     # 0.20 mm: equipment internals, 45° leaders, centerlines
STROKE_PARTITION_WALL = 1.25  # 0.33 mm: 240 mm brick/partition wall double lines
STROKE_PIPE_RACK = 1.45       # 0.38 mm: double-line main process pipe rack rails
STROKE_SHIELD_WALL = 1.70     # 0.45 mm: 800-1000 mm concrete radiation shield wall cut lines
STROKE_ARCH_TICK = 1.95       # 0.52 mm: 45° architectural oblique dimension tick slash
STROKE_EQUIP_CONTOUR = 2.02   # 0.53 mm: 1:100 physical equipment outer contour

AXIS_DASH_DOT = [18.0, 4.5, 2.5, 4.5]
CENTERLINE_DASH_DOT = [10.0, 3.0, 2.2, 3.0]
TRENCH_DASH = [6.0, 4.0]

# Pre-built Style singletons to avoid ~1,200 redundant Pydantic Style validations per sheet (<50 ms!)
_STYLE_TEXT = Style(stroke=PURE_BLACK)
_STYLE_CACHE: dict[tuple[str, str, float, tuple[float, ...]], Style] = {}


def _cached_style(
    stroke: str = PURE_BLACK,
    fill: str = "none",
    sw: float = 1.0,
    dash: Sequence[float] | None = None,
) -> Style:
    d_key = tuple(float(v) for v in dash) if dash else ()
    key = (stroke, fill, float(sw), d_key)
    st = _STYLE_CACHE.get(key)
    if st is None:
        st = Style(stroke=stroke, fill=fill, stroke_width=sw, dash=list(d_key))
        _STYLE_CACHE[key] = st
    return st


def _pt(x: float, y: float) -> Point:
    return Point.model_construct(x=round(float(x), 4), y=round(float(y), 4))

# Standard Chinese architectural vertical axis letters (strictly skips I, O, Z per GB/T 50001)
ARCH_AXIS_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXY"

_FORBIDDEN_OPC_TOKENS = ("off_page_connector", "off-page-connector", "opc_flag", "opc_in", "opc_out")


def _contains_forbidden_opc(token: str) -> bool:
    norm = token.strip().lower()
    if not norm:
        return False
    if norm == "opc" or norm.startswith("opc_") or norm.startswith("opc-"):
        return True
    return any(bad in norm for bad in _FORBIDDEN_OPC_TOKENS)


# --------------------------------------------------------------------------- #
# Declarative Specification Models (StrictModel / Pydantic v2)
# --------------------------------------------------------------------------- #


class WallSpec(StrictModel):
    """True-thickness double-line architectural / radiation shield wall segment in mm."""

    wall_id: str
    x1_mm: float
    y1_mm: float
    x2_mm: float
    y2_mm: float
    thickness_mm: float = Field(default=800.0, gt=0, le=3000.0)
    kind: Literal["shield", "partition"] = "shield"

    @model_validator(mode="after")
    def _validate_orthogonal(self) -> WallSpec:
        dx = abs(self.x2_mm - self.x1_mm)
        dy = abs(self.y2_mm - self.y1_mm)
        if dx <= 1e-3 and dy <= 1e-3:
            raise ValueError(f"wall {self.wall_id} must have positive length")
        if dx > 1e-3 and dy > 1e-3:
            raise ValueError(f"wall {self.wall_id} must be orthogonal (horizontal or vertical)")
        return self


class DoorSpec(StrictModel):
    """Door / labyrinth opening cut into a host wall with single/double swing arcs."""

    door_id: str
    wall_id: str
    center_offset_mm: float = Field(
        description="Distance in mm from wall start (min x or min y) to door center"
    )
    width_mm: float = Field(default=1500.0, gt=300.0, le=5000.0)
    kind: Literal["shield_double", "fire_double", "fire_single", "labyrinth_opening"] = "shield_double"
    swing_dir: Literal[1, -1] = 1
    hinge_side: Literal["low", "high"] = "low"
    code: str = ""


class TrenchSpec(StrictModel):
    """Underground condensate / decontamination drain trench in mm."""

    trench_id: str
    points_mm: list[tuple[float, float]]
    width_mm: float = Field(default=350.0, gt=100.0, le=1500.0)
    slope_label: str = ""

    @field_validator("points_mm")
    @classmethod
    def _validate_pts(cls, value: list[tuple[float, float]]) -> list[tuple[float, float]]:
        if len(value) < 2:
            raise ValueError("trench requires at least 2 points")
        return value


class RoomSpec(StrictModel):
    """Architectural process room definition & verified triad label anchor."""

    room_id: str
    code: str
    name: str
    x1_mm: float
    y1_mm: float
    x2_mm: float
    y2_mm: float
    elevation: str = "±0.000"
    area_m2: float | None = None
    label_x_mm: float | None = None
    label_y_mm: float | None = None
    is_corridor: bool = False
    forbidden_entities: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_room(self) -> RoomSpec:
        if self.x2_mm <= self.x1_mm or self.y2_mm <= self.y1_mm:
            raise ValueError(f"room {self.room_id} must have x2_mm > x1_mm and y2_mm > y1_mm")
        for token in (self.room_id, self.code, self.name, *self.forbidden_entities):
            if _contains_forbidden_opc(token):
                raise ValueError(
                    f"off_page_connector is forbidden inside physical room {self.room_id}"
                )
        return self


EquipmentShapeKind = Literal[
    "vertical_cylinder",
    "horizontal_vessel",
    "compressor_skid",
    "retention_coil",
    "cold_box",
    "adsorption_skid",
    "bottle_rack",
]


class EquipmentItemSpec(StrictModel):
    """1:100 physical equipment item or rows×cols matrix array inside a room."""

    item_id: str
    room_id: str
    tag: str
    name: str
    shape: str = "vertical_cylinder"
    symbol_key: str = ""
    center_x_mm: float
    center_y_mm: float
    diameter_mm: float | None = Field(default=None, gt=0, le=15000.0)
    length_mm: float | None = Field(default=None, gt=0, le=25000.0)
    width_mm: float | None = Field(default=None, gt=0, le=15000.0)
    orientation: Literal["horizontal", "vertical"] = "horizontal"
    rows: int = Field(default=1, ge=1, le=20)
    cols: int = Field(default=1, ge=1, le=20)
    pitch_x_mm: float = Field(default=0.0, ge=0.0, le=20000.0)
    pitch_y_mm: float = Field(default=0.0, ge=0.0, le=20000.0)
    unit_tags: list[str] = Field(default_factory=list)
    standby_note: str = ""
    min_clearance_mm: float = Field(default=450.0, ge=0.0, le=5000.0)
    manifold_header_y_mm: float | None = None
    manifold_connect_x_mm: float | None = None
    leader_dx_mm: float = 1100.0
    leader_dy_mm: float = 1100.0
    locate_to_x_axis: int | None = Field(
        default=None,
        description="0-based X axis index to draw millimeter locator dimension from",
    )
    locate_to_y_axis: int | None = Field(
        default=None,
        description="0-based Y axis index to draw millimeter locator dimension from",
    )
    locate_offset_mm: float = 900.0

    @model_validator(mode="after")
    def _validate_equipment(self) -> EquipmentItemSpec:
        for field_val in (self.item_id, self.tag, self.name, self.shape, self.symbol_key):
            if _contains_forbidden_opc(field_val):
                raise ValueError(
                    f"off_page_connector is strictly forbidden inside physical room "
                    f"{self.room_id} (item={self.item_id})"
                )
        allowed_shapes = {
            "vertical_cylinder",
            "horizontal_vessel",
            "compressor_skid",
            "retention_coil",
            "cold_box",
            "adsorption_skid",
            "bottle_rack",
        }
        if self.shape not in allowed_shapes:
            raise ValueError(f"unsupported physical equipment shape: {self.shape}")
        if self.shape == "vertical_cylinder":
            if self.diameter_mm is None:
                raise ValueError(f"vertical_cylinder {self.item_id} requires diameter_mm")
        else:
            if self.length_mm is None or self.width_mm is None:
                raise ValueError(f"{self.shape} {self.item_id} requires length_mm and width_mm")
        total_units = self.rows * self.cols
        if self.cols > 1 and self.pitch_x_mm <= 0:
            raise ValueError(f"multi-column array {self.item_id} requires positive pitch_x_mm")
        if self.rows > 1 and self.pitch_y_mm <= 0:
            raise ValueError(f"multi-row array {self.item_id} requires positive pitch_y_mm")
        if self.unit_tags and len(self.unit_tags) != total_units:
            raise ValueError(
                f"{self.item_id} declared {len(self.unit_tags)} unit_tags for {total_units} units"
            )
        return self

    def unit_envelope_mm(self) -> tuple[float, float]:
        """Return (span_x_mm, span_y_mm) of a single unit in building plan coordinates."""
        if self.shape == "vertical_cylinder":
            d = float(self.diameter_mm or 1000.0)
            return (d, d)
        length = float(self.length_mm or 1000.0)
        width = float(self.width_mm or 1000.0)
        if self.orientation == "horizontal":
            return (length, width)
        return (width, length)

    def unit_centers_mm(self) -> list[tuple[int, int, str, float, float]]:
        """Expand rows×cols matrix around (center_x_mm, center_y_mm) top-to-bottom, left-to-right."""
        total = self.rows * self.cols
        x0 = self.center_x_mm - (self.cols - 1) * self.pitch_x_mm / 2.0
        y_top = self.center_y_mm + (self.rows - 1) * self.pitch_y_mm / 2.0
        units: list[tuple[int, int, str, float, float]] = []
        idx = 0
        for r in range(self.rows):
            for c in range(self.cols):
                idx += 1
                cx = round(x0 + c * self.pitch_x_mm, 3)
                cy = round(y_top - r * self.pitch_y_mm, 3)
                if self.unit_tags:
                    utag = self.unit_tags[idx - 1]
                elif total > 1:
                    utag = f"{self.tag}-{idx:02d}"
                else:
                    utag = self.tag
                units.append((r, c, utag, cx, cy))
        return units


class PipeRackSpec(StrictModel):
    """Double-line main process pipe rack corridor between/along rooms."""

    rack_id: str
    label: str
    points_mm: list[tuple[float, float]]
    width_mm: float = Field(default=750.0, gt=200.0, le=3000.0)
    flow_direction: Literal["forward", "reverse", "bidirectional"] = "forward"

    @field_validator("points_mm")
    @classmethod
    def _validate_rack_pts(cls, value: list[tuple[float, float]]) -> list[tuple[float, float]]:
        if len(value) < 2:
            raise ValueError("pipe rack requires at least 2 centerline points")
        return value


class WallSleeveSpec(StrictModel):
    """Shield-wall pipe penetration sleeve symbol (`穿墙套管`) + optional branch pipe path."""

    sleeve_id: str
    wall_id: str
    offset_mm: float = Field(description="Distance in mm from wall start (min x or min y)")
    diameter_mm: float = Field(default=360.0, gt=100.0, le=1200.0)
    code: str = ""
    location_label: str = ""
    label: str = ""
    branch_points_mm: list[tuple[float, float]] = Field(default_factory=list)


class BoundaryPenetrationSpec(StrictModel):
    """System process pipe entering/leaving building exterior wall (replaces abstract OPC!)."""

    penetration_id: str
    code: str = ""
    side: Literal["west", "east", "north", "south"]
    coord_mm: float = Field(
        description="Y_mm along west/east exterior wall, or X_mm along north/south exterior wall"
    )
    direction: Literal["in", "out"]
    line_tag: str
    destination: str
    stub_length_mm: float = Field(default=1350.0, gt=400.0, le=4000.0)
    connect_to_mm: tuple[float, float] | None = None

    @model_validator(mode="after")
    def _validate_penetration(self) -> BoundaryPenetrationSpec:
        for val in (self.penetration_id, self.line_tag, self.destination):
            if _contains_forbidden_opc(val):
                raise ValueError("boundary penetration must not reference off_page_connector")
        return self


class ColumnOverrideSpec(StrictModel):
    """Optional override to resize or omit a specific structural grid intersection column."""

    x_index: int = Field(ge=0)
    y_index: int = Field(ge=0)
    omit: bool = False
    width_mm: float | None = Field(default=None, gt=100.0, le=2500.0)
    depth_mm: float | None = Field(default=None, gt=100.0, le=2500.0)


class PlantLayoutSpec(StrictModel):
    """Complete declarative 1:100 architectural + mechanical plant layout specification."""

    drawing_name: str = "反应堆尾气处理系统一层工艺设备平面布置图"
    plan_subtitle: str = "一层工艺设备平面布置图"
    paper_size: Literal["A1", "A0"] = "A1"
    scale_denominator: int = Field(default=100, ge=20, le=500)
    x_bay_spacings_mm: list[float] = Field(
        default_factory=lambda: [6600.0, 6600.0, 6600.0, 6600.0, 6600.0, 6000.0]
    )
    y_bay_spacings_mm: list[float] = Field(
        default_factory=lambda: [7500.0, 7500.0, 8400.0]
    )
    x_axis_labels: list[str] = Field(default_factory=list)
    y_axis_labels: list[str] = Field(default_factory=list)
    column_size_mm: tuple[float, float] = (600.0, 600.0)
    column_overrides: list[ColumnOverrideSpec] = Field(default_factory=list)
    exterior_wall_thickness_mm: float = Field(default=1000.0, gt=100.0, le=2500.0)
    walls: list[WallSpec] = Field(default_factory=list)
    doors: list[DoorSpec] = Field(default_factory=list)
    trenches: list[TrenchSpec] = Field(default_factory=list)
    rooms: list[RoomSpec] = Field(default_factory=list)
    equipment_items: list[EquipmentItemSpec] = Field(default_factory=list)
    pipe_racks: list[PipeRackSpec] = Field(default_factory=list)
    wall_sleeves: list[WallSleeveSpec] = Field(default_factory=list)
    boundary_penetrations: list[BoundaryPenetrationSpec] = Field(default_factory=list)
    north_angle_deg: float = 0.0
    show_sidebar_schedule: bool = True
    title_block: dict[str, str] = Field(default_factory=dict)
    revisions: list[dict[str, str]] = Field(default_factory=list)
    general_notes: list[str] = Field(default_factory=list)
    document_id: str | None = None

    @model_validator(mode="after")
    def _validate_axes_and_refs(self) -> PlantLayoutSpec:
        if not self.x_bay_spacings_mm or any(v <= 0 for v in self.x_bay_spacings_mm):
            raise ValueError("x_bay_spacings_mm must be non-empty positive millimeter spacings")
        if not self.y_bay_spacings_mm or any(v <= 0 for v in self.y_bay_spacings_mm):
            raise ValueError("y_bay_spacings_mm must be non-empty positive millimeter spacings")
        nx = len(self.x_bay_spacings_mm) + 1
        ny = len(self.y_bay_spacings_mm) + 1
        if self.x_axis_labels and len(self.x_axis_labels) != nx:
            raise ValueError(f"x_axis_labels length must equal {nx}")
        if self.y_axis_labels:
            if len(self.y_axis_labels) != ny:
                raise ValueError(f"y_axis_labels length must equal {ny}")
            if any(lbl.strip().upper() == "I" for lbl in self.y_axis_labels):
                raise ValueError("architectural vertical axis labels must skip 'I'")
        room_ids = {r.room_id for r in self.rooms}
        if len(room_ids) != len(self.rooms):
            raise ValueError("room_id values must be unique")
        for eq in self.equipment_items:
            if self.rooms and eq.room_id not in room_ids:
                raise ValueError(f"equipment {eq.item_id} references unknown room_id {eq.room_id}")
        wall_ids = {w.wall_id for w in self.walls}
        for door in self.doors:
            if door.wall_id not in wall_ids:
                raise ValueError(f"door {door.door_id} references unknown wall_id {door.wall_id}")
        for slv in self.wall_sleeves:
            if slv.wall_id not in wall_ids:
                raise ValueError(f"sleeve {slv.sleeve_id} references unknown wall_id {slv.wall_id}")
        return self

    def resolved_x_coords_mm(self) -> list[float]:
        coords = [0.0]
        acc = 0.0
        for s in self.x_bay_spacings_mm:
            acc += float(s)
            coords.append(round(acc, 3))
        return coords

    def resolved_y_coords_mm(self) -> list[float]:
        coords = [0.0]
        acc = 0.0
        for s in self.y_bay_spacings_mm:
            acc += float(s)
            coords.append(round(acc, 3))
        return coords

    def resolved_x_labels(self) -> list[str]:
        if self.x_axis_labels:
            return list(self.x_axis_labels)
        return [str(i) for i in range(1, len(self.x_bay_spacings_mm) + 2)]

    def resolved_y_labels(self) -> list[str]:
        if self.y_axis_labels:
            return list(self.y_axis_labels)
        ny = len(self.y_bay_spacings_mm) + 1
        return [ARCH_AXIS_LETTERS[i] for i in range(ny)]


# --------------------------------------------------------------------------- #
# Validation Report Structures
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class PlantLayoutIssue:
    code: str
    severity: Literal["error", "warning"]
    message: str
    element_ids: tuple[str, ...] = ()
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PlantLayoutValidationReport:
    declared_equipment_units: int
    rendered_equipment_units: int
    issues: tuple[PlantLayoutIssue, ...] = ()

    @property
    def errors(self) -> tuple[PlantLayoutIssue, ...]:
        return tuple(item for item in self.issues if item.severity == "error")

    @property
    def ok(self) -> bool:
        return len(self.errors) == 0 and self.declared_equipment_units == self.rendered_equipment_units

    @property
    def passed(self) -> bool:
        return self.ok


# --------------------------------------------------------------------------- #
# Internal Coordinate & Geometry Helpers
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class _Box:
    x1: float
    y1: float
    x2: float
    y2: float
    tag: str = ""
    owner_id: str = ""

    def expanded(self, margin: float) -> _Box:
        return _Box(
            self.x1 - margin,
            self.y1 - margin,
            self.x2 + margin,
            self.y2 + margin,
            self.tag,
            self.owner_id,
        )

    def overlaps(self, other: _Box, *, eps: float = 1e-4) -> bool:
        return not (
            self.x2 <= other.x1 + eps
            or other.x2 <= self.x1 + eps
            or self.y2 <= other.y1 + eps
            or other.y2 <= self.y1 + eps
        )

    def clear_gap_to(self, other: _Box) -> float:
        dx = max(0.0, other.x1 - self.x2, self.x1 - other.x2)
        dy = max(0.0, other.y1 - self.y2, self.y1 - other.y2)
        return hypot(dx, dy)


@dataclass(frozen=True)
class _Transform100:
    origin_x_px: float
    origin_y_px: float
    scale: float  # px per real mm (0.03779528 for 1:100)

    def x(self, x_mm: float) -> float:
        return round(self.origin_x_px + x_mm * self.scale, 4)

    def y(self, y_mm: float) -> float:
        return round(self.origin_y_px - y_mm * self.scale, 4)

    def pt(self, x_mm: float, y_mm: float) -> Point:
        return _pt(self.x(x_mm), self.y(y_mm))

    def len_px(self, length_mm: float) -> float:
        return round(length_mm * self.scale, 4)

    def box_px(self, x1_mm: float, y1_mm: float, x2_mm: float, y2_mm: float, *, owner_id: str = "") -> _Box:
        px1 = self.x(min(x1_mm, x2_mm))
        px2 = self.x(max(x1_mm, x2_mm))
        # Note: y_mm increases upward, so max(y_mm) has smaller py!
        py1 = self.y(max(y1_mm, y2_mm))
        py2 = self.y(min(y1_mm, y2_mm))
        return _Box(px1, py1, px2, py2, owner_id=owner_id)


def _visual_rect_of_text(el: TextElement) -> _Box:
    base: Rect = text_bounds(el)
    rot = el.metadata.get("rotation")
    if not isinstance(rot, (int, float)) or abs(float(rot)) < 1e-6:
        return _Box(base.x1, base.y1, base.x2, base.y2, tag=el.text, owner_id=el.id)
    if abs(float(rot) + 90.0) <= 1e-3:
        px, py = el.position.x, el.position.y
        dx1, dx2 = base.x1 - px, base.x2 - px
        dy1, dy2 = base.y1 - py, base.y2 - py
        return _Box(
            px + min(dy1, dy2),
            py - max(dx1, dx2),
            px + max(dy1, dy2),
            py - min(dx1, dx2),
            tag=el.text,
            owner_id=el.id,
        )
    return _Box(base.x1, base.y1, base.x2, base.y2, tag=el.text, owner_id=el.id)


def _line(
    el_id: str,
    p1: Point,
    p2: Point,
    *,
    sw: float,
    dash: Sequence[float] | None = None,
    role: str = "plant_layout",
    extra_meta: Mapping[str, Any] | None = None,
) -> LineElement:
    meta: dict[str, Any] = {"annotation_role": role, "plant_role": role}
    if extra_meta:
        meta.update(extra_meta)
    return LineElement.model_construct(
        id=el_id,
        type="line",
        layer_id="layer_default",
        system_id="system_default",
        name="",
        start=_pt(p1.x, p1.y),
        end=_pt(p2.x, p2.y),
        style=_cached_style(PURE_BLACK, "none", sw, dash),
        metadata=meta,
    )


def _poly(
    el_id: str,
    pts: Sequence[Point],
    *,
    sw: float,
    closed: bool = False,
    fill: str = "none",
    dash: Sequence[float] | None = None,
    role: str = "plant_layout",
    extra_meta: Mapping[str, Any] | None = None,
) -> PolylineElement:
    meta: dict[str, Any] = {"annotation_role": role, "plant_role": role}
    if extra_meta:
        meta.update(extra_meta)
    return PolylineElement.model_construct(
        id=el_id,
        type="polyline",
        layer_id="layer_default",
        system_id="system_default",
        name="",
        points=[_pt(p.x, p.y) for p in pts],
        closed=closed,
        style=_cached_style(PURE_BLACK, fill, sw, dash),
        metadata=meta,
    )


def _rect(
    el_id: str,
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    sw: float,
    fill: str = "none",
    stroke: str = PURE_BLACK,
    rx: float = 0.0,
    role: str = "plant_layout",
    extra_meta: Mapping[str, Any] | None = None,
) -> RectangleElement:
    meta: dict[str, Any] = {"annotation_role": role, "plant_role": role}
    if extra_meta:
        meta.update(extra_meta)
    return RectangleElement.model_construct(
        id=el_id,
        type="rectangle",
        layer_id="layer_default",
        system_id="system_default",
        name="",
        x=round(float(x), 4),
        y=round(float(y), 4),
        width=round(max(0.2, float(w)), 4),
        height=round(max(0.2, float(h)), 4),
        corner_radius=round(float(rx), 4),
        style=_cached_style(stroke, fill, sw),
        metadata=meta,
    )


def _circle(
    el_id: str,
    cx: float,
    cy: float,
    r: float,
    *,
    sw: float,
    fill: str = "none",
    role: str = "plant_layout",
    extra_meta: Mapping[str, Any] | None = None,
) -> CircleElement:
    meta: dict[str, Any] = {"annotation_role": role, "plant_role": role}
    if extra_meta:
        meta.update(extra_meta)
    return CircleElement.model_construct(
        id=el_id,
        type="circle",
        layer_id="layer_default",
        system_id="system_default",
        name="",
        center=_pt(cx, cy),
        radius=round(max(0.2, float(r)), 4),
        style=_cached_style(PURE_BLACK, fill, sw),
        metadata=meta,
    )


def _text(
    el_id: str,
    content: str,
    pos: Point,
    *,
    fs: float = 9.5,
    anchor: Literal["start", "middle", "end"] = "middle",
    rotation: float | None = None,
    halo: bool = False,
    role: str = "plant_text",
    extra_meta: Mapping[str, Any] | None = None,
) -> TextElement:
    meta: dict[str, Any] = {
        "annotation_role": role,
        "plant_role": role,
        "keep_duplicate": True,
    }
    if rotation is not None:
        meta["rotation"] = float(rotation)
    if halo:
        meta["halo"] = True
    if extra_meta:
        meta.update(extra_meta)
    return TextElement.model_construct(
        id=el_id,
        type="text",
        layer_id="layer_default",
        system_id="system_default",
        name="",
        position=_pt(pos.x, pos.y),
        text=content,
        font_size=float(fs),
        anchor=anchor,
        style=_STYLE_TEXT,
        metadata=meta,
    )


def _arc_points(cx: float, cy: float, r: float, deg_start: float, deg_end: float, steps: int = 14) -> list[Point]:
    pts: list[Point] = []
    for i in range(steps + 1):
        ang = (deg_start + (deg_end - deg_start) * (i / steps)) * pi / 180.0
        pts.append(Point(x=cx + r * cos(ang), y=cy + r * sin(ang)))
    return pts


def _split_wall_segments_mm(
    wall: WallSpec,
    doors: Sequence[DoorSpec],
    sleeves: Sequence[WallSleeveSpec] = (),
) -> list[tuple[float, float, float, float]]:
    """Split an orthogonal wall into solid segments after punching out door openings."""
    is_horiz = abs(wall.y2_mm - wall.y1_mm) <= 1e-3
    if is_horiz:
        s0, s1 = min(wall.x1_mm, wall.x2_mm), max(wall.x1_mm, wall.x2_mm)
    else:
        s0, s1 = min(wall.y1_mm, wall.y2_mm), max(wall.y1_mm, wall.y2_mm)

    cuts: list[tuple[float, float]] = []
    for door in doors:
        if door.wall_id != wall.wall_id:
            continue
        c = s0 + door.center_offset_mm
        half = door.width_mm / 2.0
        cuts.append((max(s0, c - half), min(s1, c + half)))
    cuts.sort()

    merged: list[tuple[float, float]] = []
    for a, b in cuts:
        if b - a <= 1.0:
            continue
        if merged and a <= merged[-1][1] + 1.0:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))

    spans: list[tuple[float, float]] = []
    cursor = s0
    for a, b in merged:
        if a - cursor > 1.0:
            spans.append((cursor, a))
        cursor = max(cursor, b)
    if s1 - cursor > 1.0:
        spans.append((cursor, s1))

    half_t = wall.thickness_mm / 2.0
    rects: list[tuple[float, float, float, float]] = []
    for a, b in spans:
        if is_horiz:
            y_c = wall.y1_mm
            rects.append((a, y_c - half_t, b, y_c + half_t))
        else:
            x_c = wall.x1_mm
            rects.append((x_c - half_t, a, x_c + half_t, b))
    return rects


def _tier1_subdivisions_mm(
    total_mm: float,
    axis_coords_mm: Sequence[float],
    walls: Sequence[WallSpec],
    doors: Sequence[DoorSpec],
    *,
    horizontal: bool,
    target_coord_mm: float,
) -> list[tuple[float, float]]:
    """Derive Tier-1 closed architectural detail intervals (wall piers & door openings)."""
    wall_map = {w.wall_id: w for w in walls}
    stops: set[float] = {0.0, round(total_mm, 3)}
    for ac in axis_coords_mm:
        stops.add(round(ac, 3))

    for w in walls:
        is_h = abs(w.y2_mm - w.y1_mm) <= 1e-3
        if horizontal and is_h and abs(w.y1_mm - target_coord_mm) <= 600.0:
            s0 = min(w.x1_mm, w.x2_mm)
            for d in doors:
                if d.wall_id == w.wall_id:
                    c = s0 + d.center_offset_mm
                    stops.add(round(max(0.0, min(total_mm, c - d.width_mm / 2.0)), 3))
                    stops.add(round(max(0.0, min(total_mm, c + d.width_mm / 2.0)), 3))
        elif (not horizontal) and (not is_h) and abs(w.x1_mm - target_coord_mm) <= 600.0:
            s0 = min(w.y1_mm, w.y2_mm)
            for d in doors:
                if d.wall_id == w.wall_id:
                    c = s0 + d.center_offset_mm
                    stops.add(round(max(0.0, min(total_mm, c - d.width_mm / 2.0)), 3))
                    stops.add(round(max(0.0, min(total_mm, c + d.width_mm / 2.0)), 3))
        # Also include orthogonal intersecting shield wall faces meeting this facade
        elif horizontal and (not is_h):
            ylo, yhi = min(w.y1_mm, w.y2_mm), max(w.y1_mm, w.y2_mm)
            if ylo - 10.0 <= target_coord_mm <= yhi + 10.0 and 0.0 < w.x1_mm < total_mm:
                ht = w.thickness_mm / 2.0
                if w.x1_mm - ht > 900.0 and total_mm - (w.x1_mm + ht) > 900.0:
                    stops.add(round(w.x1_mm - ht, 3))
                    stops.add(round(w.x1_mm + ht, 3))
        elif (not horizontal) and is_h:
            xlo, xhi = min(w.x1_mm, w.x2_mm), max(w.x1_mm, w.x2_mm)
            if xlo - 10.0 <= target_coord_mm <= xhi + 10.0 and 0.0 < w.y1_mm < total_mm:
                ht = w.thickness_mm / 2.0
                if w.y1_mm - ht > 900.0 and total_mm - (w.y1_mm + ht) > 900.0:
                    stops.add(round(w.y1_mm - ht, 3))
                    stops.add(round(w.y1_mm + ht, 3))

    _ = wall_map
    ordered = sorted(stops)
    # Filter micro-intervals < 750 mm by merging into neighbor so Tier-1 labels stay legible
    cleaned = [ordered[0]]
    for pt in ordered[1:]:
        if pt - cleaned[-1] < 750.0 and pt < ordered[-1]:
            continue
        cleaned.append(pt)
    if cleaned[-1] != ordered[-1]:
        if ordered[-1] - cleaned[-1] < 750.0 and len(cleaned) > 1:
            cleaned[-1] = ordered[-1]
        else:
            cleaned.append(ordered[-1])
    return [(cleaned[i], cleaned[i + 1]) for i in range(len(cleaned) - 1)]


# --------------------------------------------------------------------------- #
# Equipment True 1:100 Mechanical Projection Builders
# --------------------------------------------------------------------------- #


def _draw_equipment_unit(
    prefix: str,
    item: EquipmentItemSpec,
    unit_tag: str,
    cx_mm: float,
    cy_mm: float,
    tf: _Transform100,
) -> tuple[list[Element], _Box]:
    """Render one 1:100 physical equipment unit with thick contour, white mask & fine internals."""
    els: list[Element] = []
    span_x_mm, span_y_mm = item.unit_envelope_mm()
    unit_box = tf.box_px(
        cx_mm - span_x_mm / 2.0,
        cy_mm - span_y_mm / 2.0,
        cx_mm + span_x_mm / 2.0,
        cy_mm + span_y_mm / 2.0,
        owner_id=prefix,
    )
    cx = tf.x(cx_mm)
    cy = tf.y(cy_mm)
    unit_meta = {
        "plant_role": "equipment_unit",
        "item_id": item.item_id,
        "room_id": item.room_id,
        "unit_tag": unit_tag,
        "bbox_px": [round(unit_box.x1, 3), round(unit_box.y1, 3), round(unit_box.x2, 3), round(unit_box.y2, 3)],
        "bbox_mm": [
            round(cx_mm - span_x_mm / 2.0, 2),
            round(cy_mm - span_y_mm / 2.0, 2),
            round(cx_mm + span_x_mm / 2.0, 2),
            round(cy_mm + span_y_mm / 2.0, 2),
        ],
        "min_clearance_mm": item.min_clearance_mm,
    }

    if item.shape == "vertical_cylinder":
        r = tf.len_px(float(item.diameter_mm or 1200.0) / 2.0)
        ext = max(7.0, round(2.0 * r * 0.15, 3))  # 15% beyond outer diameter!
        # Thick black outer shell with opaque white mask
        els.append(
            _circle(
                f"{prefix}_shell",
                cx,
                cy,
                r,
                sw=STROKE_EQUIP_CONTOUR,
                fill=PURE_WHITE,
                role="equipment_unit",
                extra_meta=unit_meta,
            )
        )
        # Fine inner top-head / manway ring + 4 orientation nozzle lugs
        if r >= 13.0:
            els.append(
                _circle(
                    f"{prefix}_manway",
                    cx,
                    cy,
                    round(r * 0.34, 3),
                    sw=STROKE_DETAIL_FINE,
                    fill="none",
                    role="equipment_detail",
                )
            )
            els.append(
                _circle(
                    f"{prefix}_inner_weld",
                    cx,
                    cy,
                    round(r * 0.78, 3),
                    sw=STROKE_ULTRA_FINE,
                    fill="none",
                    role="equipment_detail",
                )
            )
        # Dash-dot cross centerlines (+) protruding 15% outside outer circle
        els.append(
            _line(
                f"{prefix}_cl_h",
                Point(x=cx - r - ext, y=cy),
                Point(x=cx + r + ext, y=cy),
                sw=STROKE_ULTRA_FINE,
                dash=CENTERLINE_DASH_DOT,
                role="equipment_centerline",
            )
        )
        els.append(
            _line(
                f"{prefix}_cl_v",
                Point(x=cx, y=cy - r - ext),
                Point(x=cx, y=cy + r + ext),
                sw=STROKE_ULTRA_FINE,
                dash=CENTERLINE_DASH_DOT,
                role="equipment_centerline",
            )
        )
        return els, unit_box

    # Rectangular / Capsule physical equipment projections
    w_px = unit_box.x2 - unit_box.x1
    h_px = unit_box.y2 - unit_box.y1
    x1, y1, x2, y2 = unit_box.x1, unit_box.y1, unit_box.x2, unit_box.y2
    rx = round(min(w_px, h_px) * 0.24, 3) if item.shape == "horizontal_vessel" else 0.0

    els.append(
        _rect(
            f"{prefix}_shell",
            x1,
            y1,
            w_px,
            h_px,
            sw=STROKE_EQUIP_CONTOUR,
            fill=PURE_WHITE,
            rx=rx,
            role="equipment_unit",
            extra_meta=unit_meta,
        )
    )

    # Internal fine mechanical details (0.76 px) per equipment physical class
    if item.shape == "horizontal_vessel":
        if item.orientation == "horizontal":
            head_d = min(w_px * 0.16, h_px * 0.42)
            for idx, hx in enumerate((x1 + head_d, x2 - head_d)):
                els.append(
                    _line(
                        f"{prefix}_head_{idx}",
                        Point(x=hx, y=y1 + 1.2),
                        Point(x=hx, y=y2 - 1.2),
                        sw=STROKE_DETAIL_FINE,
                        role="equipment_detail",
                    )
                )
            for idx, sx in enumerate((x1 + w_px * 0.28, x2 - w_px * 0.28)):
                els.append(
                    _line(
                        f"{prefix}_saddle_{idx}",
                        Point(x=sx, y=y1 - 2.2),
                        Point(x=sx, y=y2 + 2.2),
                        sw=STROKE_DETAIL_FINE,
                        role="equipment_detail",
                    )
                )
            els.append(
                _circle(
                    f"{prefix}_manway",
                    cx,
                    cy,
                    min(9.0, h_px * 0.22),
                    sw=STROKE_DETAIL_FINE,
                    role="equipment_detail",
                )
            )
        else:
            head_d = min(h_px * 0.16, w_px * 0.42)
            for idx, hy in enumerate((y1 + head_d, y2 - head_d)):
                els.append(
                    _line(
                        f"{prefix}_head_{idx}",
                        Point(x=x1 + 1.2, y=hy),
                        Point(x=x2 - 1.2, y=hy),
                        sw=STROKE_DETAIL_FINE,
                        role="equipment_detail",
                    )
                )

    elif item.shape == "compressor_skid":
        # Diaphragm compressor circular head + shaft coupling + finned drive motor
        if item.orientation == "horizontal":
            head_r = min(h_px * 0.34, w_px * 0.20)
            head_cx = x1 + w_px * 0.27
            mot_x1 = x1 + w_px * 0.56
            mot_w = w_px * 0.34
            mot_h = h_px * 0.58
            els.append(
                _circle(
                    f"{prefix}_diaphragm",
                    head_cx,
                    cy,
                    head_r,
                    sw=STROKE_DETAIL_FINE,
                    role="equipment_detail",
                )
            )
            els.append(
                _circle(
                    f"{prefix}_diaphragm_hub",
                    head_cx,
                    cy,
                    head_r * 0.38,
                    sw=STROKE_ULTRA_FINE,
                    role="equipment_detail",
                )
            )
            els.append(
                _rect(
                    f"{prefix}_coupling",
                    head_cx + head_r,
                    cy - h_px * 0.12,
                    max(4.0, mot_x1 - (head_cx + head_r)),
                    h_px * 0.24,
                    sw=STROKE_DETAIL_FINE,
                    role="equipment_detail",
                )
            )
            els.append(
                _rect(
                    f"{prefix}_motor",
                    mot_x1,
                    cy - mot_h / 2.0,
                    mot_w,
                    mot_h,
                    sw=STROKE_DETAIL_FINE,
                    role="equipment_detail",
                )
            )
            for f_i in range(1, 4):
                fy = cy - mot_h / 2.0 + f_i * (mot_h / 4.0)
                els.append(
                    _line(
                        f"{prefix}_fin_{f_i}",
                        Point(x=mot_x1 + 3.0, y=fy),
                        Point(x=mot_x1 + mot_w - 3.0, y=fy),
                        sw=STROKE_ULTRA_FINE,
                        role="equipment_detail",
                    )
                )

    elif item.shape == "retention_coil":
        # Multi-pass serpentine retention coil tubes inside skid
        pad_x = max(6.0, w_px * 0.09)
        pad_y = max(5.0, h_px * 0.15)
        passes = 5
        pts: list[Point] = []
        for p_i in range(passes):
            ry = y1 + pad_y + p_i * ((h_px - 2 * pad_y) / max(1, passes - 1))
            if p_i % 2 == 0:
                pts.extend([Point(x=x1 + pad_x, y=ry), Point(x=x2 - pad_x, y=ry)])
            else:
                pts.extend([Point(x=x2 - pad_x, y=ry), Point(x=x1 + pad_x, y=ry)])
        els.append(
            _poly(
                f"{prefix}_serpentine",
                pts,
                sw=STROKE_DETAIL_FINE,
                closed=False,
                role="equipment_detail",
            )
        )

    elif item.shape == "cold_box":
        # Double insulated cold-box casing + internal LN2 precooler & Kr-85 distillation column
        ins = 4.5
        els.append(
            _rect(
                f"{prefix}_insulation",
                x1 + ins,
                y1 + ins,
                max(4.0, w_px - 2 * ins),
                max(4.0, h_px - 2 * ins),
                sw=STROKE_ULTRA_FINE,
                role="equipment_detail",
            )
        )
        r_col = min(h_px, w_px) * 0.25
        r_pre = min(h_px, w_px) * 0.19
        c1_x = x1 + w_px * 0.33
        c2_x = x1 + w_px * 0.69
        els.append(_circle(f"{prefix}_precooler", c1_x, cy, r_pre, sw=STROKE_DETAIL_FINE, role="equipment_detail"))
        els.append(_circle(f"{prefix}_column", c2_x, cy, r_col, sw=STROKE_DETAIL_FINE, role="equipment_detail"))
        els.append(
            _line(
                f"{prefix}_cold_link",
                Point(x=c1_x + r_pre, y=cy),
                Point(x=c2_x - r_col, y=cy),
                sw=STROKE_DETAIL_FINE,
                role="equipment_detail",
            )
        )

    elif item.shape == "adsorption_skid":
        # Dual catalytic / molecular-sieve vessels + control panel inside skid frame
        r_bed = min(w_px, h_px) * 0.24
        if w_px >= h_px:
            b1 = (x1 + w_px * 0.28, cy)
            b2 = (x1 + w_px * 0.66, cy)
        else:
            b1 = (cx, y1 + h_px * 0.30)
            b2 = (cx, y1 + h_px * 0.70)
        els.append(_circle(f"{prefix}_ch1", b1[0], b1[1], r_bed, sw=STROKE_DETAIL_FINE, role="equipment_detail"))
        els.append(_circle(f"{prefix}_ch2", b2[0], b2[1], r_bed, sw=STROKE_DETAIL_FINE, role="equipment_detail"))
        els.append(
            _line(
                f"{prefix}_ch_pipe",
                Point(x=b1[0], y=b1[1]),
                Point(x=b2[0], y=b2[1]),
                sw=STROKE_ULTRA_FINE,
                role="equipment_detail",
            )
        )

    elif item.shape == "bottle_rack":
        # 2×4 array of high-pressure Kr-85 gas cylinders + filling manifold header
        cols_b, rows_b = (4, 2) if w_px >= h_px else (2, 4)
        r_cyl = min(w_px / (cols_b * 2.7), h_px / (rows_b * 2.7))
        for br in range(rows_b):
            for bc in range(cols_b):
                bx = x1 + (bc + 0.5) * (w_px / cols_b)
                by = y1 + (br + 0.5) * (h_px / rows_b)
                els.append(
                    _circle(
                        f"{prefix}_cyl_{br}_{bc}",
                        bx,
                        by,
                        r_cyl,
                        sw=STROKE_DETAIL_FINE,
                        role="equipment_detail",
                    )
                )
        els.append(
            _line(
                f"{prefix}_manifold_bar",
                Point(x=x1 + 5.0, y=cy),
                Point(x=x2 - 5.0, y=cy),
                sw=STROKE_DETAIL_FINE,
                role="equipment_detail",
            )
        )

    # Centerlines protruding 12% past rectangular/vessel contour
    ext_x = max(6.0, round(w_px * 0.12, 3))
    ext_y = max(6.0, round(h_px * 0.12, 3))
    els.append(
        _line(
            f"{prefix}_cl_h",
            Point(x=x1 - ext_x, y=cy),
            Point(x=x2 + ext_x, y=cy),
            sw=STROKE_ULTRA_FINE,
            dash=CENTERLINE_DASH_DOT,
            role="equipment_centerline",
        )
    )
    els.append(
        _line(
            f"{prefix}_cl_v",
            Point(x=cx, y=y1 - ext_y),
            Point(x=cx, y=y2 + ext_y),
            sw=STROKE_ULTRA_FINE,
            dash=CENTERLINE_DASH_DOT,
            role="equipment_centerline",
        )
    )
    return els, unit_box


# --------------------------------------------------------------------------- #
# Architectural Tick, North Arrow, Elevation Symbol & Sidebar Helpers
# --------------------------------------------------------------------------- #


def _oblique_tick(el_id: str, x: float, y: float, half_span: float = 3.4) -> LineElement:
    """Standard GB/T 50001 45-degree thick architectural dimension tick mark."""
    return _line(
        el_id,
        Point(x=x - half_span, y=y + half_span),
        Point(x=x + half_span, y=y - half_span),
        sw=STROKE_ARCH_TICK,
        role="dimension_tick",
    )


def _draw_elevation_symbol(
    prefix: str,
    x: float,
    y: float,
    elevation_text: str,
) -> tuple[list[Element], TextElement]:
    """Standard GB/T 50001 floor elevation inverted triangle + shelf + value."""
    tri_h = 8.2
    tri_half_w = 5.2
    els: list[Element] = [
        _line(
            f"{prefix}_base",
            Point(x=x - 9.0, y=y),
            Point(x=x + 9.0, y=y),
            sw=STROKE_THIN_FRAME,
            role="elevation_symbol",
        ),
        _poly(
            f"{prefix}_tri",
            [
                Point(x=x, y=y),
                Point(x=x - tri_half_w, y=y - tri_h),
                Point(x=x + tri_half_w, y=y - tri_h),
            ],
            sw=STROKE_THIN_FRAME,
            closed=True,
            fill=PURE_WHITE,
            role="elevation_symbol",
        ),
        _line(
            f"{prefix}_shelf",
            Point(x=x + tri_half_w, y=y - tri_h),
            Point(x=x + 48.0, y=y - tri_h),
            sw=STROKE_THIN_FRAME,
            role="elevation_symbol",
        ),
    ]
    txt = _text(
        f"{prefix}_val",
        elevation_text,
        Point(x=x + 27.0, y=y - tri_h - 3.2),
        fs=8.5,
        anchor="middle",
        halo=True,
        role="room_elevation_text",
    )
    els.append(txt)
    return els, txt


def _draw_north_arrow(cx: float, cy: float, angle_deg: float = 0.0) -> list[Element]:
    """Authentic design-institute North Arrow (细圆 + 半涂黑锐利北向指针 + 北 / N)."""
    r = 25.0
    rad = angle_deg * pi / 180.0
    ux, uy = sin(rad), -cos(rad)  # (0, -1) for 0 deg (pointing straight up)
    vx, vy = -uy, ux              # (1, 0) perpendicular right

    tip = Point(x=cx + ux * (r * 0.92), y=cy + uy * (r * 0.92))
    tail_notch = Point(x=cx - ux * (r * 0.42), y=cy - uy * (r * 0.42))
    wing_l = Point(x=cx - ux * (r * 0.68) - vx * (r * 0.28), y=cy - uy * (r * 0.68) - vy * (r * 0.28))
    wing_r = Point(x=cx - ux * (r * 0.68) + vx * (r * 0.28), y=cy - uy * (r * 0.68) + vy * (r * 0.28))

    return [
        _circle("north_arrow_ring", cx, cy, r, sw=STROKE_THIN_FRAME, fill=PURE_WHITE, role="north_arrow"),
        _line(
            "north_arrow_cross_h",
            Point(x=cx - r * 0.80, y=cy),
            Point(x=cx + r * 0.80, y=cy),
            sw=STROKE_ULTRA_FINE,
            role="north_arrow",
        ),
        # Left half of pointer: crisp white fill with black stroke
        _poly(
            "north_arrow_ptr_left",
            [tip, wing_l, tail_notch],
            sw=STROKE_THIN_FRAME,
            closed=True,
            fill=PURE_WHITE,
            role="north_arrow",
        ),
        # Right half of pointer: solid pure-black fill
        _poly(
            "north_arrow_ptr_right",
            [tip, tail_notch, wing_r],
            sw=STROKE_THIN_FRAME,
            closed=True,
            fill=PURE_BLACK,
            role="north_arrow",
        ),
        _text(
            "north_arrow_label",
            "北  N",
            Point(x=cx + ux * (r + 13.0), y=cy + uy * (r + 10.0)),
            fs=11.0,
            anchor="middle",
            role="north_arrow_text",
        ),
    ]


# --------------------------------------------------------------------------- #
# Main Deterministic 1:100 Plant Layout Composer
# --------------------------------------------------------------------------- #


def compose_dttn_plant_layout_sheet(
    spec: PlantLayoutSpec,
    *,
    validate: bool = True,
) -> Document:
    """Compose a complete 1:100 DTTN A1/A0 plant equipment & pipe-rack layout sheet."""

    geom = dttn_frame_geometry(spec.paper_size)
    scale = MM_TO_PX / float(spec.scale_denominator)
    x_coords = spec.resolved_x_coords_mm()
    y_coords = spec.resolved_y_coords_mm()
    x_labels = spec.resolved_x_labels()
    y_labels = spec.resolved_y_labels()
    total_x_mm = x_coords[-1]
    total_y_mm = y_coords[-1]

    tb_meta = dict(spec.title_block)
    tb_meta.setdefault("sheet_number", "1")
    tb_meta.setdefault("sheet_total", "1")
    tb_meta["scale"] = f"1:{spec.scale_denominator}"
    tb_meta.setdefault("specialty", "工艺/设备")
    tb_meta.setdefault("stage", "初步设计")
    tb_meta.setdefault("confidentiality", "无")

    default_notes = list(spec.general_notes) if spec.general_notes else [
        f"本图按 1:{spec.scale_denominator} 真实物理毫米比例绘制，图中尺寸单位除标高及面积以 m / m² 计外，其余均以毫米（mm）计。",
        "±0.000 标高对应厂房一层主地面完成面；加压衰变箱重屏蔽间（E-3）地面降板至 -0.200 m 并设周圈放射性排凝地沟。",
        "重混凝土辐射屏蔽墙厚 800~1000 mm，所有穿过屏蔽墙的主工艺管道均设气密防辐射穿墙套管，严禁管道硬穿墙体。",
        "各房间检修主通道净宽 ≥1200 mm，并列动设备及吸附床四周预留规定检修吊装净距。",
    ]

    frame_ops = engineering_frame(
        spec.paper_size,
        drawing_name=spec.drawing_name,
        title_block=tb_meta,
        revisions=spec.revisions or None,
        general_notes=default_notes,
    )
    right_stack_top = dttn_right_stack_top_y(
        spec.paper_size,
        title_block=tb_meta,
        revisions=spec.revisions or None,
        general_notes=default_notes,
    )

    # Compute main plan viewport (strictly left of the 180 mm right-hand title/sidebar column)
    sidebar_x1 = round(geom.inner_right - TITLE_BLOCK_WIDTH, 3)
    plan_zone_x1 = geom.inner_left + 24.0
    plan_zone_x2 = sidebar_x1 - 24.0
    plan_zone_y1 = geom.inner_top + 30.0
    plan_zone_y2 = geom.inner_bottom - 30.0

    ext_half_px = (spec.exterior_wall_thickness_mm / 2.0) * scale
    # Outer dimension offsets from outer wall face (3 closed tiers + axis circle bubble)
    d1_off = 44.0
    d2_off = 80.0
    d3_off = 116.0
    bubble_r = 15.0
    bubble_off = 158.0
    subtitle_block_h = 74.0

    margin_left_px = ext_half_px + bubble_off + bubble_r + (
        118.0 if any(p.side == "west" for p in spec.boundary_penetrations) else 10.0
    )
    margin_right_px = ext_half_px + bubble_off + bubble_r + (
        118.0 if any(p.side == "east" for p in spec.boundary_penetrations) else 10.0
    )
    margin_top_px = ext_half_px + bubble_off + bubble_r + (
        58.0 if any(p.side == "north" for p in spec.boundary_penetrations) else 10.0
    )
    margin_bot_px = ext_half_px + bubble_off + bubble_r + subtitle_block_h + (
        50.0 if any(p.side == "south" for p in spec.boundary_penetrations) else 10.0
    )

    bldg_w_px = total_x_mm * scale
    bldg_h_px = total_y_mm * scale
    total_plan_w = bldg_w_px + margin_left_px + margin_right_px
    total_plan_h = bldg_h_px + margin_top_px + margin_bot_px

    avail_w = plan_zone_x2 - plan_zone_x1
    avail_h = plan_zone_y2 - plan_zone_y1
    if total_plan_w > avail_w + 1e-3 or total_plan_h > avail_h + 1e-3:
        raise ValueError(
            f"{spec.paper_size} 1:{spec.scale_denominator} 主图区（{avail_w:.0f}×{avail_h:.0f} px）"
            f"容纳不下当前建筑与三道尺寸链（{total_plan_w:.0f}×{total_plan_h:.0f} px），请改用 A0 图幅。"
        )

    origin_x_px = round(plan_zone_x1 + (avail_w - total_plan_w) / 2.0 + margin_left_px, 4)
    origin_y_px = round(plan_zone_y1 + (avail_h - total_plan_h) / 2.0 + margin_top_px + bldg_h_px, 4)
    tf = _Transform100(origin_x_px=origin_x_px, origin_y_px=origin_y_px, scale=scale)

    # Layered element buckets for authentic CAD z-ordering
    layer_grid_trench: list[Element] = []
    layer_walls_outer: list[Element] = []
    layer_walls_inner: list[Element] = []
    layer_columns: list[Element] = []
    layer_doors_sleeves: list[Element] = []
    layer_pipe_racks: list[Element] = []
    layer_equipment: list[Element] = []
    layer_annotations: list[Element] = []

    occupied_text_boxes: list[_Box] = []
    thick_obstacle_boxes: list[_Box] = []

    # ------------------------------------------------------------------ #
    # 1. Architectural Axis Grid + 4-Side Circle Bubbles + 3-Tier Dims
    # ------------------------------------------------------------------ #
    top_wall_y = tf.y(total_y_mm) - ext_half_px
    bot_wall_y = tf.y(0.0) + ext_half_px
    left_wall_x = tf.x(0.0) - ext_half_px
    right_wall_x = tf.x(total_x_mm) + ext_half_px

    top_b_cy = top_wall_y - bubble_off
    bot_b_cy = bot_wall_y + bubble_off
    left_b_cx = left_wall_x - bubble_off
    right_b_cx = right_wall_x + bubble_off

    # Vertical grid lines (Axes 1..N) + Top & Bottom Circle Bubbles
    for idx, (xm, lbl) in enumerate(zip(x_coords, x_labels, strict=True)):
        gx = tf.x(xm)
        layer_grid_trench.append(
            _line(
                f"axis_x_line_{idx}",
                Point(x=gx, y=top_b_cy + bubble_r),
                Point(x=gx, y=bot_b_cy - bubble_r),
                sw=STROKE_ULTRA_FINE,
                dash=AXIS_DASH_DOT,
                role="axis_grid",
            )
        )
        for side_tag, by in (("top", top_b_cy), ("bot", bot_b_cy)):
            layer_annotations.append(
                _circle(
                    f"axis_x_bub_{side_tag}_{idx}",
                    gx,
                    by,
                    bubble_r,
                    sw=1.05,
                    fill=PURE_WHITE,
                    role="axis_bubble",
                )
            )
            t_el = _text(
                f"axis_x_lbl_{side_tag}_{idx}",
                lbl,
                Point(x=gx, y=by + 12.5 * 0.35),
                fs=12.5,
                anchor="middle",
                role="axis_label",
            )
            layer_annotations.append(t_el)
            occupied_text_boxes.append(_visual_rect_of_text(t_el))

    # Horizontal grid lines (Axes A..D) + Left & Right Circle Bubbles
    for idx, (ym, lbl) in enumerate(zip(y_coords, y_labels, strict=True)):
        gy = tf.y(ym)
        layer_grid_trench.append(
            _line(
                f"axis_y_line_{idx}",
                Point(x=left_b_cx + bubble_r, y=gy),
                Point(x=right_b_cx - bubble_r, y=gy),
                sw=STROKE_ULTRA_FINE,
                dash=AXIS_DASH_DOT,
                role="axis_grid",
            )
        )
        for side_tag, bx in (("left", left_b_cx), ("right", right_b_cx)):
            layer_annotations.append(
                _circle(
                    f"axis_y_bub_{side_tag}_{idx}",
                    bx,
                    gy,
                    bubble_r,
                    sw=1.05,
                    fill=PURE_WHITE,
                    role="axis_bubble",
                )
            )
            t_el = _text(
                f"axis_y_lbl_{side_tag}_{idx}",
                lbl,
                Point(x=bx, y=gy + 12.5 * 0.35),
                fs=12.5,
                anchor="middle",
                role="axis_label",
            )
            layer_annotations.append(t_el)
            occupied_text_boxes.append(_visual_rect_of_text(t_el))

    # Helper to render a horizontal closed 3-tier dimension chain (Top or Bottom)
    def _add_horiz_dim_chain(side: Literal["top", "bot"]) -> None:
        sign = -1.0 if side == "top" else 1.0
        wall_y = top_wall_y if side == "top" else bot_wall_y
        target_y_mm = total_y_mm if side == "top" else 0.0
        t1_intervals = _tier1_subdivisions_mm(
            total_x_mm, x_coords, spec.walls, spec.doors, horizontal=True, target_coord_mm=target_y_mm
        )
        t2_intervals = [(x_coords[i], x_coords[i + 1]) for i in range(len(x_coords) - 1)]
        t3_intervals = [(0.0, total_x_mm)]

        for tier_idx, (off_px, intervals) in enumerate(
            ((d1_off, t1_intervals), (d2_off, t2_intervals), (d3_off, t3_intervals)), start=1
        ):
            yd = wall_y + sign * off_px
            layer_annotations.append(
                _line(
                    f"dim_{side}_t{tier_idx}_main",
                    Point(x=tf.x(0.0) - 4.0, y=yd),
                    Point(x=tf.x(total_x_mm) + 4.0, y=yd),
                    sw=STROKE_ULTRA_FINE,
                    role="dimension_line",
                )
            )
            tick_xs: set[float] = set()
            for seg_i, (m0, m1) in enumerate(intervals):
                tick_xs.add(round(m0, 3))
                tick_xs.add(round(m1, 3))
                val_mm = round(m1 - m0)
                seg_px = tf.x(m1) - tf.x(m0)
                fs = 8.8 if seg_px >= 34.0 else 7.4
                # Text always sits slightly above the horizontal dimension line
                ty = yd - 3.6
                t_el = _text(
                    f"dim_{side}_t{tier_idx}_txt_{seg_i}",
                    f"{val_mm}",
                    Point(x=(tf.x(m0) + tf.x(m1)) / 2.0, y=ty),
                    fs=fs,
                    anchor="middle",
                    halo=True,
                    role="dimension_text",
                )
                layer_annotations.append(t_el)
                occupied_text_boxes.append(_visual_rect_of_text(t_el))

            ext_start_y = wall_y + sign * (8.0 if tier_idx == 1 else (off_px - 36.0))
            ext_end_y = yd + sign * 5.5
            for t_i, xm in enumerate(sorted(tick_xs)):
                px = tf.x(xm)
                layer_annotations.append(
                    _line(
                        f"dim_{side}_t{tier_idx}_ext_{t_i}",
                        Point(x=px, y=ext_start_y),
                        Point(x=px, y=ext_end_y),
                        sw=STROKE_ULTRA_FINE,
                        role="dimension_extension",
                    )
                )
                layer_annotations.append(_oblique_tick(f"dim_{side}_t{tier_idx}_tk_{t_i}", px, yd))

    # Helper to render a vertical closed 3-tier dimension chain (Left or Right, text rotated -90°)
    def _add_vert_dim_chain(side: Literal["left", "right"]) -> None:
        sign = -1.0 if side == "left" else 1.0
        wall_x = left_wall_x if side == "left" else right_wall_x
        target_x_mm = 0.0 if side == "left" else total_x_mm
        t1_intervals = _tier1_subdivisions_mm(
            total_y_mm, y_coords, spec.walls, spec.doors, horizontal=False, target_coord_mm=target_x_mm
        )
        t2_intervals = [(y_coords[i], y_coords[i + 1]) for i in range(len(y_coords) - 1)]
        t3_intervals = [(0.0, total_y_mm)]

        for tier_idx, (off_px, intervals) in enumerate(
            ((d1_off, t1_intervals), (d2_off, t2_intervals), (d3_off, t3_intervals)), start=1
        ):
            xd = wall_x + sign * off_px
            layer_annotations.append(
                _line(
                    f"dim_{side}_t{tier_idx}_main",
                    Point(x=xd, y=tf.y(total_y_mm) - 4.0),
                    Point(x=xd, y=tf.y(0.0) + 4.0),
                    sw=STROKE_ULTRA_FINE,
                    role="dimension_line",
                )
            )
            tick_ys: set[float] = set()
            for seg_i, (m0, m1) in enumerate(intervals):
                tick_ys.add(round(m0, 3))
                tick_ys.add(round(m1, 3))
                val_mm = round(m1 - m0)
                seg_px = abs(tf.y(m0) - tf.y(m1))
                fs = 8.8 if seg_px >= 34.0 else 7.4
                # With rotation=-90 deg, placing baseline at xd - 3.6 puts rotated text cleanly left of xd
                t_el = _text(
                    f"dim_{side}_t{tier_idx}_txt_{seg_i}",
                    f"{val_mm}",
                    Point(x=xd - 3.6, y=(tf.y(m0) + tf.y(m1)) / 2.0),
                    fs=fs,
                    anchor="middle",
                    rotation=-90.0,
                    halo=True,
                    role="dimension_text",
                )
                layer_annotations.append(t_el)
                occupied_text_boxes.append(_visual_rect_of_text(t_el))

            ext_start_x = wall_x + sign * (8.0 if tier_idx == 1 else (off_px - 36.0))
            ext_end_x = xd + sign * 5.5
            for t_i, ym in enumerate(sorted(tick_ys)):
                py = tf.y(ym)
                layer_annotations.append(
                    _line(
                        f"dim_{side}_t{tier_idx}_ext_{t_i}",
                        Point(x=ext_start_x, y=py),
                        Point(x=ext_end_x, y=py),
                        sw=STROKE_ULTRA_FINE,
                        role="dimension_extension",
                    )
                )
                layer_annotations.append(_oblique_tick(f"dim_{side}_t{tier_idx}_tk_{t_i}", xd, py))

    _add_horiz_dim_chain("top")
    _add_horiz_dim_chain("bot")
    _add_vert_dim_chain("left")
    _add_vert_dim_chain("right")

    # ------------------------------------------------------------------ #
    # 2. Underground Condensate Drain Trenches (Fine Dashed Double Lines)
    # ------------------------------------------------------------------ #
    for trench in spec.trenches:
        hw = trench.width_mm / 2.0
        for seg_idx, ((ax, ay), (bx, by)) in enumerate(
            zip(trench.points_mm, trench.points_mm[1:], strict=False)
        ):
            if abs(ay - by) <= 1e-3:
                for side_i, dy in enumerate((-hw, hw)):
                    layer_grid_trench.append(
                        _line(
                            f"trench_{trench.trench_id}_{seg_idx}_{side_i}",
                            tf.pt(ax, ay + dy),
                            tf.pt(bx, by + dy),
                            sw=STROKE_ULTRA_FINE,
                            dash=TRENCH_DASH,
                            role="drain_trench",
                        )
                    )
            elif abs(ax - bx) <= 1e-3:
                for side_i, dx in enumerate((-hw, hw)):
                    layer_grid_trench.append(
                        _line(
                            f"trench_{trench.trench_id}_{seg_idx}_{side_i}",
                            tf.pt(ax + dx, ay),
                            tf.pt(bx + dx, by),
                            sw=STROKE_ULTRA_FINE,
                            dash=TRENCH_DASH,
                            role="drain_trench",
                        )
                    )

    # ------------------------------------------------------------------ #
    # 3. Double-Line True-Thickness Shield & Partition Walls + Concrete Hatch
    # ------------------------------------------------------------------ #
    wall_map = {w.wall_id: w for w in spec.walls}
    for wall in spec.walls:
        sw = STROKE_SHIELD_WALL if wall.kind == "shield" else STROKE_PARTITION_WALL
        seg_rects_mm = _split_wall_segments_mm(wall, spec.doors, spec.wall_sleeves)
        for s_idx, (wx1, wy1, wx2, wy2) in enumerate(seg_rects_mm):
            wbox = tf.box_px(wx1, wy1, wx2, wy2, owner_id=f"wall_{wall.wall_id}_{s_idx}")
            thick_obstacle_boxes.append(wbox)
            layer_walls_outer.append(
                _rect(
                    f"wall_{wall.wall_id}_{s_idx}_out",
                    wbox.x1,
                    wbox.y1,
                    wbox.x2 - wbox.x1,
                    wbox.y2 - wbox.y1,
                    sw=sw,
                    fill=PURE_WHITE,
                    role="wall_segment",
                    extra_meta={
                        "wall_id": wall.wall_id,
                        "wall_kind": wall.kind,
                        "thickness_mm": wall.thickness_mm,
                        "bbox_px": [wbox.x1, wbox.y1, wbox.x2, wbox.y2],
                        "bbox_mm": [wx1, wy1, wx2, wy2],
                    },
                )
            )
            # Seamless white cavity mask eliminating T/L junction crossing lines
            inset = sw * 0.56
            if (wbox.x2 - wbox.x1) > 2 * inset + 1.0 and (wbox.y2 - wbox.y1) > 2 * inset + 1.0:
                layer_walls_inner.append(
                    _rect(
                        f"wall_{wall.wall_id}_{s_idx}_cavity",
                        wbox.x1 + inset,
                        wbox.y1 + inset,
                        (wbox.x2 - wbox.x1) - 2 * inset,
                        (wbox.y2 - wbox.y1) - 2 * inset,
                        sw=0.2,
                        stroke=PURE_WHITE,
                        fill=PURE_WHITE,
                        role="wall_cavity",
                    )
                )
            # Subtle GB/T 50001 reinforced-concrete 45-degree double-slash hatch inside >=600mm shield walls
            if wall.kind == "shield" and wall.thickness_mm >= 600.0:
                ww = wbox.x2 - wbox.x1
                wh = wbox.y2 - wbox.y1
                step_px = 54.0
                if ww >= wh and ww >= 60.0:
                    n_ticks = int((ww - 36.0) // step_px)
                    for h_i in range(n_ticks):
                        hx = wbox.x1 + 24.0 + h_i * step_px
                        hy_c = (wbox.y1 + wbox.y2) / 2.0
                        hd = min(6.5, wh * 0.26)
                        for off_h in (-2.4, 2.4):
                            layer_walls_inner.append(
                                _line(
                                    f"wall_{wall.wall_id}_{s_idx}_h_{h_i}_{1 if off_h > 0 else 0}",
                                    Point(x=hx + off_h - hd, y=hy_c + hd),
                                    Point(x=hx + off_h + hd, y=hy_c - hd),
                                    sw=0.52,
                                    role="wall_hatch",
                                )
                            )
                elif wh > ww and wh >= 60.0:
                    n_ticks = int((wh - 36.0) // step_px)
                    for h_i in range(n_ticks):
                        hy = wbox.y1 + 24.0 + h_i * step_px
                        hx_c = (wbox.x1 + wbox.x2) / 2.0
                        hd = min(6.5, ww * 0.26)
                        for off_h in (-2.4, 2.4):
                            layer_walls_inner.append(
                                _line(
                                    f"wall_{wall.wall_id}_{s_idx}_h_{h_i}_{1 if off_h > 0 else 0}",
                                    Point(x=hx_c - hd, y=hy + off_h + hd),
                                    Point(x=hx_c + hd, y=hy + off_h - hd),
                                    sw=0.52,
                                    role="wall_hatch",
                                )
                            )

    # ------------------------------------------------------------------ #
    # 4. Solid Pure-Black RC Structural Frame Columns (600×600 mm default)
    # ------------------------------------------------------------------ #
    override_map = {(ov.x_index, ov.y_index): ov for ov in spec.column_overrides}
    def_cw, def_cd = spec.column_size_mm
    for xi, xm in enumerate(x_coords):
        for yi, ym in enumerate(y_coords):
            ov = override_map.get((xi, yi))
            if ov and ov.omit:
                continue
            cw = (ov.width_mm if ov and ov.width_mm else def_cw)
            cd = (ov.depth_mm if ov and ov.depth_mm else def_cd)
            cbox = tf.box_px(
                xm - cw / 2.0,
                ym - cd / 2.0,
                xm + cw / 2.0,
                ym + cd / 2.0,
                owner_id=f"col_{xi}_{yi}",
            )
            thick_obstacle_boxes.append(cbox)
            layer_columns.append(
                _rect(
                    f"col_{xi}_{yi}",
                    cbox.x1,
                    cbox.y1,
                    cbox.x2 - cbox.x1,
                    cbox.y2 - cbox.y1,
                    sw=STROKE_SECONDARY,
                    fill=PURE_BLACK,
                    role="structural_column",
                    extra_meta={
                        "grid_index": [xi, yi],
                        "bbox_px": [cbox.x1, cbox.y1, cbox.x2, cbox.y2],
                        "bbox_mm": [xm - cw / 2.0, ym - cd / 2.0, xm + cw / 2.0, ym + cd / 2.0],
                    },
                )
            )

    # ------------------------------------------------------------------ #
    # 5. Shield Doors, Labyrinth Openings, Fire Doors (FM) & Wall Sleeves
    # ------------------------------------------------------------------ #
    for door in spec.doors:
        w = wall_map[door.wall_id]
        is_h = abs(w.y2_mm - w.y1_mm) <= 1e-3
        if door.kind == "labyrinth_opening":
            continue
        is_double = door.kind in {"shield_double", "fire_double"}
        leaf_sw = 1.65 if door.kind == "shield_double" else 1.15
        if is_h:
            s0 = min(w.x1_mm, w.x2_mm)
            cx_m = s0 + door.center_offset_mm
            x_lo = tf.x(cx_m - door.width_mm / 2.0)
            x_hi = tf.x(cx_m + door.width_mm / 2.0)
            hinge_y = tf.y(w.y1_mm)
            # In SVG, +Y is south (down); swing_dir=+1 swings north (up, -Y in SVG), -1 swings south (+Y)
            dy_sign = -1.0 if door.swing_dir > 0 else 1.0
            if is_double:
                r = (x_hi - x_lo) / 2.0
                layer_doors_sleeves.append(
                    _line(
                        f"door_{door.door_id}_leaf_l",
                        Point(x=x_lo, y=hinge_y),
                        Point(x=x_lo, y=hinge_y + dy_sign * r),
                        sw=leaf_sw,
                        role="door_leaf",
                    )
                )
                layer_doors_sleeves.append(
                    _line(
                        f"door_{door.door_id}_leaf_r",
                        Point(x=x_hi, y=hinge_y),
                        Point(x=x_hi, y=hinge_y + dy_sign * r),
                        sw=leaf_sw,
                        role="door_leaf",
                    )
                )
                a1 = (-90.0, 0.0) if dy_sign < 0 else (0.0, 90.0)
                a2 = (-90.0, -180.0) if dy_sign < 0 else (90.0, 180.0)
                layer_doors_sleeves.append(
                    _poly(
                        f"door_{door.door_id}_arc_l",
                        _arc_points(x_lo, hinge_y, r, a1[0], a1[1]),
                        sw=STROKE_ULTRA_FINE,
                        role="door_arc",
                    )
                )
                layer_doors_sleeves.append(
                    _poly(
                        f"door_{door.door_id}_arc_r",
                        _arc_points(x_hi, hinge_y, r, a2[0], a2[1]),
                        sw=STROKE_ULTRA_FINE,
                        role="door_arc",
                    )
                )
            else:
                r = x_hi - x_lo
                hx = x_lo if door.hinge_side == "low" else x_hi
                layer_doors_sleeves.append(
                    _line(
                        f"door_{door.door_id}_leaf",
                        Point(x=hx, y=hinge_y),
                        Point(x=hx, y=hinge_y + dy_sign * r),
                        sw=leaf_sw,
                        role="door_leaf",
                    )
                )
                if door.hinge_side == "low":
                    ang = (-90.0, 0.0) if dy_sign < 0 else (0.0, 90.0)
                else:
                    ang = (-90.0, -180.0) if dy_sign < 0 else (90.0, 180.0)
                layer_doors_sleeves.append(
                    _poly(
                        f"door_{door.door_id}_arc",
                        _arc_points(hx, hinge_y, r, ang[0], ang[1]),
                        sw=STROKE_ULTRA_FINE,
                        role="door_arc",
                    )
                )
            if door.code:
                t_el = _text(
                    f"door_{door.door_id}_code",
                    door.code,
                    Point(x=(x_lo + x_hi) / 2.0, y=hinge_y + 2.8),
                    fs=7.4,
                    anchor="middle",
                    halo=True,
                    role="door_code",
                )
                layer_annotations.append(t_el)
                occupied_text_boxes.append(_visual_rect_of_text(t_el))
        else:
            s0 = min(w.y1_mm, w.y2_mm)
            cy_m = s0 + door.center_offset_mm
            # Remember: larger y_mm has smaller SVG y!
            y_top = tf.y(cy_m + door.width_mm / 2.0)
            y_bot = tf.y(cy_m - door.width_mm / 2.0)
            hinge_x = tf.x(w.x1_mm)
            dx_sign = 1.0 if door.swing_dir > 0 else -1.0
            if is_double:
                r = (y_bot - y_top) / 2.0
                layer_doors_sleeves.append(
                    _line(
                        f"door_{door.door_id}_leaf_t",
                        Point(x=hinge_x, y=y_top),
                        Point(x=hinge_x + dx_sign * r, y=y_top),
                        sw=leaf_sw,
                        role="door_leaf",
                    )
                )
                layer_doors_sleeves.append(
                    _line(
                        f"door_{door.door_id}_leaf_b",
                        Point(x=hinge_x, y=y_bot),
                        Point(x=hinge_x + dx_sign * r, y=y_bot),
                        sw=leaf_sw,
                        role="door_leaf",
                    )
                )
                at = (0.0, 90.0) if dx_sign > 0 else (180.0, 90.0)
                ab = (0.0, -90.0) if dx_sign > 0 else (-180.0, -90.0)
                layer_doors_sleeves.append(
                    _poly(
                        f"door_{door.door_id}_arc_t",
                        _arc_points(hinge_x, y_top, r, at[0], at[1]),
                        sw=STROKE_ULTRA_FINE,
                        role="door_arc",
                    )
                )
                layer_doors_sleeves.append(
                    _poly(
                        f"door_{door.door_id}_arc_b",
                        _arc_points(hinge_x, y_bot, r, ab[0], ab[1]),
                        sw=STROKE_ULTRA_FINE,
                        role="door_arc",
                    )
                )
            else:
                r = y_bot - y_top
                hy = y_bot if door.hinge_side == "low" else y_top
                layer_doors_sleeves.append(
                    _line(
                        f"door_{door.door_id}_leaf",
                        Point(x=hinge_x, y=hy),
                        Point(x=hinge_x + dx_sign * r, y=hy),
                        sw=leaf_sw,
                        role="door_leaf",
                    )
                )
                if door.hinge_side == "low":
                    ang = (0.0, -90.0) if dx_sign > 0 else (-180.0, -90.0)
                else:
                    ang = (0.0, 90.0) if dx_sign > 0 else (180.0, 90.0)
                layer_doors_sleeves.append(
                    _poly(
                        f"door_{door.door_id}_arc",
                        _arc_points(hinge_x, hy, r, ang[0], ang[1]),
                        sw=STROKE_ULTRA_FINE,
                        role="door_arc",
                    )
                )
            if door.code:
                t_el = _text(
                    f"door_{door.door_id}_code",
                    door.code,
                    Point(x=hinge_x - 3.0, y=(y_top + y_bot) / 2.0),
                    fs=7.4,
                    anchor="middle",
                    rotation=-90.0,
                    halo=True,
                    role="door_code",
                )
                layer_annotations.append(t_el)
                occupied_text_boxes.append(_visual_rect_of_text(t_el))

    # Shield Wall Penetration Sleeves (`穿墙套管`) + Branch Process Piping
    for slv in spec.wall_sleeves:
        w = wall_map[slv.wall_id]
        is_h = abs(w.y2_mm - w.y1_mm) <= 1e-3
        half_d = slv.diameter_mm / 2.0
        half_t = w.thickness_mm / 2.0 + 90.0
        if is_h:
            cx_m = min(w.x1_mm, w.x2_mm) + slv.offset_mm
            cy_m = w.y1_mm
            sbox = tf.box_px(cx_m - half_d, cy_m - half_t, cx_m + half_d, cy_m + half_t)
            flange_over = 3.2
            layer_doors_sleeves.extend(
                [
                    _rect(
                        f"slv_{slv.sleeve_id}_body",
                        sbox.x1,
                        sbox.y1,
                        sbox.x2 - sbox.x1,
                        sbox.y2 - sbox.y1,
                        sw=1.35,
                        fill=PURE_WHITE,
                        role="wall_sleeve",
                    ),
                    _line(
                        f"slv_{slv.sleeve_id}_fl1",
                        Point(x=sbox.x1 - flange_over, y=sbox.y1),
                        Point(x=sbox.x2 + flange_over, y=sbox.y1),
                        sw=1.55,
                        role="wall_sleeve",
                    ),
                    _line(
                        f"slv_{slv.sleeve_id}_fl2",
                        Point(x=sbox.x1 - flange_over, y=sbox.y2),
                        Point(x=sbox.x2 + flange_over, y=sbox.y2),
                        sw=1.55,
                        role="wall_sleeve",
                    ),
                    _line(
                        f"slv_{slv.sleeve_id}_diag",
                        Point(x=sbox.x1, y=sbox.y2),
                        Point(x=sbox.x2, y=sbox.y1),
                        sw=STROKE_ULTRA_FINE,
                        role="wall_sleeve",
                    ),
                ]
            )
        else:
            cx_m = w.x1_mm
            cy_m = min(w.y1_mm, w.y2_mm) + slv.offset_mm
            sbox = tf.box_px(cx_m - half_t, cy_m - half_d, cx_m + half_t, cy_m + half_d)
            flange_over = 3.2
            layer_doors_sleeves.extend(
                [
                    _rect(
                        f"slv_{slv.sleeve_id}_body",
                        sbox.x1,
                        sbox.y1,
                        sbox.x2 - sbox.x1,
                        sbox.y2 - sbox.y1,
                        sw=1.35,
                        fill=PURE_WHITE,
                        role="wall_sleeve",
                    ),
                    _line(
                        f"slv_{slv.sleeve_id}_fl1",
                        Point(x=sbox.x1, y=sbox.y1 - flange_over),
                        Point(x=sbox.x1, y=sbox.y2 + flange_over),
                        sw=1.55,
                        role="wall_sleeve",
                    ),
                    _line(
                        f"slv_{slv.sleeve_id}_fl2",
                        Point(x=sbox.x2, y=sbox.y1 - flange_over),
                        Point(x=sbox.x2, y=sbox.y2 + flange_over),
                        sw=1.55,
                        role="wall_sleeve",
                    ),
                    _line(
                        f"slv_{slv.sleeve_id}_diag",
                        Point(x=sbox.x1, y=sbox.y2),
                        Point(x=sbox.x2, y=sbox.y1),
                        sw=STROKE_ULTRA_FINE,
                        role="wall_sleeve",
                    ),
                ]
            )
        if len(slv.branch_points_mm) >= 2:
            layer_pipe_racks.append(
                _poly(
                    f"slv_{slv.sleeve_id}_branch",
                    [tf.pt(px_m, py_m) for px_m, py_m in slv.branch_points_mm],
                    sw=STROKE_SECONDARY,
                    closed=False,
                    role="process_branch_pipe",
                )
            )
        if slv.label:
            # Fine leader callout for representative wall sleeve
            sx_c = (sbox.x1 + sbox.x2) / 2.0
            sy_c = (sbox.y1 + sbox.y2) / 2.0
            knee = Point(x=sx_c + 16.0, y=sy_c + 16.0)
            lbl_w = annotation_text_width(slv.label, 7.6) + 6.0
            layer_annotations.append(
                _poly(
                    f"slv_{slv.sleeve_id}_ldr",
                    [Point(x=sx_c, y=sy_c), knee, Point(x=knee.x + lbl_w, y=knee.y)],
                    sw=STROKE_DETAIL_FINE,
                    role="leader_line",
                )
            )
            t_el = _text(
                f"slv_{slv.sleeve_id}_lbl",
                slv.label,
                Point(x=knee.x + lbl_w / 2.0, y=knee.y - 3.0),
                fs=7.6,
                anchor="middle",
                halo=True,
                role="sleeve_label",
            )
            layer_annotations.append(t_el)
            occupied_text_boxes.append(_visual_rect_of_text(t_el))

    # ------------------------------------------------------------------ #
    # 6. Double-Line Main Process Pipe Racks & Exterior Boundary Arrows
    # ------------------------------------------------------------------ #
    for rack in spec.pipe_racks:
        hw = rack.width_mm / 2.0
        for seg_i, ((ax, ay), (bx, by)) in enumerate(
            zip(rack.points_mm, rack.points_mm[1:], strict=False)
        ):
            if abs(ay - by) <= 1e-3:
                x_lo, x_hi = min(ax, bx), max(ax, bx)
                y_top_px = tf.y(ay + hw)
                y_bot_px = tf.y(ay - hw)
                y_mid_px = tf.y(ay)
                layer_pipe_racks.extend(
                    [
                        _rect(
                            f"rack_{rack.rack_id}_{seg_i}_mask",
                            tf.x(x_lo),
                            y_top_px,
                            tf.x(x_hi) - tf.x(x_lo),
                            y_bot_px - y_top_px,
                            sw=0.2,
                            stroke=PURE_WHITE,
                            fill=PURE_WHITE,
                            role="pipe_rack_mask",
                        ),
                        _line(
                            f"rack_{rack.rack_id}_{seg_i}_rail1",
                            Point(x=tf.x(x_lo), y=y_top_px),
                            Point(x=tf.x(x_hi), y=y_top_px),
                            sw=STROKE_PIPE_RACK,
                            role="pipe_rack",
                        ),
                        _line(
                            f"rack_{rack.rack_id}_{seg_i}_rail2",
                            Point(x=tf.x(x_lo), y=y_bot_px),
                            Point(x=tf.x(x_hi), y=y_bot_px),
                            sw=STROKE_PIPE_RACK,
                            role="pipe_rack",
                        ),
                    ]
                )
                # Periodic pipe-rack cross-ties + directional arrows
                span_px = tf.x(x_hi) - tf.x(x_lo)
                step_tie = 64.0
                n_ties = int((span_px - 24.0) // step_tie)
                for ti in range(n_ties + 1):
                    tx = tf.x(x_lo) + 16.0 + ti * step_tie
                    if tx <= tf.x(x_hi) - 12.0:
                        layer_pipe_racks.append(
                            _line(
                                f"rack_{rack.rack_id}_{seg_i}_tie_{ti}",
                                Point(x=tx, y=y_top_px),
                                Point(x=tx, y=y_bot_px),
                                sw=STROKE_ULTRA_FINE,
                                role="pipe_rack_tie",
                            )
                        )
                dir_sign = -1.0 if (bx < ax or rack.flow_direction == "reverse") else 1.0
                for a_frac in (0.22, 0.74):
                    ax_p = tf.x(x_lo) + span_px * a_frac
                    layer_pipe_racks.append(
                        _poly(
                            f"rack_{rack.rack_id}_{seg_i}_arr_{int(a_frac * 100)}",
                            [
                                Point(x=ax_p + dir_sign * 7.0, y=y_mid_px),
                                Point(x=ax_p - dir_sign * 5.0, y=y_mid_px - 3.6),
                                Point(x=ax_p - dir_sign * 5.0, y=y_mid_px + 3.6),
                            ],
                            sw=STROKE_ULTRA_FINE,
                            closed=True,
                            fill=PURE_BLACK,
                            role="pipe_rack_arrow",
                        )
                    )
                if seg_i == 0 and rack.label:
                    t_el = _text(
                        f"rack_{rack.rack_id}_lbl",
                        rack.label,
                        Point(x=tf.x(x_lo) + span_px * 0.48, y=y_top_px - 4.5),
                        fs=8.4,
                        anchor="middle",
                        halo=True,
                        role="pipe_rack_label",
                    )
                    layer_annotations.append(t_el)
                    occupied_text_boxes.append(_visual_rect_of_text(t_el))
            elif abs(ax - bx) <= 1e-3:
                y_lo, y_hi = min(ay, by), max(ay, by)
                x_l_px = tf.x(ax - hw)
                x_r_px = tf.x(ax + hw)
                layer_pipe_racks.extend(
                    [
                        _line(
                            f"rack_{rack.rack_id}_{seg_i}_rail1",
                            Point(x=x_l_px, y=tf.y(y_hi)),
                            Point(x=x_l_px, y=tf.y(y_lo)),
                            sw=STROKE_PIPE_RACK,
                            role="pipe_rack",
                        ),
                        _line(
                            f"rack_{rack.rack_id}_{seg_i}_rail2",
                            Point(x=x_r_px, y=tf.y(y_hi)),
                            Point(x=x_r_px, y=tf.y(y_lo)),
                            sw=STROKE_PIPE_RACK,
                            role="pipe_rack",
                        ),
                    ]
                )

    # Exterior Wall Boundary Penetration Arrows (strict replacement for abstract OPC!)
    for pen in spec.boundary_penetrations:
        if pen.side in {"west", "east"}:
            is_west = pen.side == "west"
            wall_axis_x = 0.0 if is_west else total_x_mm
            outer_face_px = left_wall_x if is_west else right_wall_x
            out_dir = -1.0 if is_west else 1.0
            py = tf.y(pen.coord_mm)
            # Extend outside past the 3rd dimension tier + axis bubble column into clear apron
            tip_outer_x = (left_b_cx - bubble_r - 12.0) if is_west else (right_b_cx + bubble_r + 12.0)
            far_outer_x = tip_outer_x + out_dir * 72.0
            inner_pt = tf.pt(*pen.connect_to_mm) if pen.connect_to_mm else Point(
                x=tf.x(wall_axis_x) - out_dir * ext_half_px, y=py
            )
            # Wall sleeve collar on exterior wall
            layer_doors_sleeves.append(
                _rect(
                    f"pen_{pen.penetration_id}_sleeve",
                    min(tf.x(wall_axis_x) - ext_half_px, tf.x(wall_axis_x) + ext_half_px),
                    py - 5.5,
                    2.0 * ext_half_px,
                    11.0,
                    sw=1.35,
                    fill=PURE_WHITE,
                    role="boundary_sleeve",
                )
            )
            # White line-gap halo underlay where thick boundary pipe crosses fine dimension lines
            layer_annotations.append(
                _line(
                    f"pen_{pen.penetration_id}_gap_mask",
                    Point(x=outer_face_px + out_dir * 4.0, y=py),
                    Point(x=far_outer_x, y=py),
                    sw=6.0,
                    role="boundary_pipe_mask",
                )
            )
            layer_annotations[-1].style = _cached_style(PURE_WHITE, "none", 6.0)
            layer_annotations.append(
                _line(
                    f"pen_{pen.penetration_id}_pipe_in",
                    Point(x=outer_face_px, y=py),
                    inner_pt,
                    sw=STROKE_PRIMARY_PIPE,
                    role="boundary_pipe",
                )
            )
            layer_annotations.append(
                _line(
                    f"pen_{pen.penetration_id}_pipe_out",
                    Point(x=outer_face_px, y=py),
                    Point(x=far_outer_x, y=py),
                    sw=STROKE_PRIMARY_PIPE,
                    role="boundary_pipe",
                )
            )
            # Directional flow arrow on outer apron
            arr_cx = (tip_outer_x + far_outer_x) / 2.0
            flow_dx = (-out_dir) if pen.direction == "in" else out_dir
            layer_annotations.append(
                _poly(
                    f"pen_{pen.penetration_id}_arrow",
                    [
                        Point(x=arr_cx + flow_dx * 8.5, y=py),
                        Point(x=arr_cx - flow_dx * 6.5, y=py - 4.6),
                        Point(x=arr_cx - flow_dx * 6.5, y=py + 4.6),
                    ],
                    sw=STROKE_THIN_FRAME,
                    closed=True,
                    fill=PURE_BLACK,
                    role="boundary_arrow",
                )
            )
            anchor_mode: Literal["start", "middle", "end"] = "end" if is_west else "start"
            tx = far_outer_x + (-8.0 if is_west else 8.0)
            t1 = _text(
                f"pen_{pen.penetration_id}_tag",
                pen.line_tag,
                Point(x=tx, y=py - 4.5),
                fs=8.0,
                anchor=anchor_mode,
                halo=True,
                role="boundary_label",
            )
            t2 = _text(
                f"pen_{pen.penetration_id}_dest",
                pen.destination,
                Point(x=tx, y=py + 12.0),
                fs=7.6,
                anchor=anchor_mode,
                halo=True,
                role="boundary_label",
            )
            layer_annotations.extend([t1, t2])
            occupied_text_boxes.extend([_visual_rect_of_text(t1), _visual_rect_of_text(t2)])
        else:
            is_north = pen.side == "north"
            wall_axis_y = total_y_mm if is_north else 0.0
            out_dy = -1.0 if is_north else 1.0
            px = tf.x(pen.coord_mm)
            far_outer_y = (top_b_cy - bubble_r - 36.0) if is_north else (bot_b_cy + bubble_r + 36.0)
            inner_pt = tf.pt(*pen.connect_to_mm) if pen.connect_to_mm else Point(
                x=px, y=tf.y(wall_axis_y) - out_dy * ext_half_px
            )
            layer_doors_sleeves.append(
                _rect(
                    f"pen_{pen.penetration_id}_sleeve",
                    px - 5.5,
                    min(tf.y(wall_axis_y) - ext_half_px, tf.y(wall_axis_y) + ext_half_px),
                    11.0,
                    2.0 * ext_half_px,
                    sw=1.35,
                    fill=PURE_WHITE,
                    role="boundary_sleeve",
                )
            )
            layer_pipe_racks.append(
                _line(
                    f"pen_{pen.penetration_id}_pipe",
                    inner_pt,
                    Point(x=px, y=far_outer_y),
                    sw=STROKE_PRIMARY_PIPE,
                    role="boundary_pipe",
                )
            )
            flow_dy = (-out_dy) if pen.direction == "in" else out_dy
            arr_cy = far_outer_y - out_dy * 14.0
            layer_pipe_racks.append(
                _poly(
                    f"pen_{pen.penetration_id}_arrow",
                    [
                        Point(x=px, y=arr_cy + flow_dy * 8.0),
                        Point(x=px - 4.5, y=arr_cy - flow_dy * 6.0),
                        Point(x=px + 4.5, y=arr_cy - flow_dy * 6.0),
                    ],
                    sw=STROKE_THIN_FRAME,
                    closed=True,
                    fill=PURE_BLACK,
                    role="boundary_arrow",
                )
            )
            t1 = _text(
                f"pen_{pen.penetration_id}_tag",
                f"{pen.line_tag} ({pen.destination})",
                Point(x=px + 8.0, y=far_outer_y + 3.0),
                fs=7.8,
                anchor="start",
                halo=True,
                role="boundary_label",
            )
            layer_annotations.append(t1)
            occupied_text_boxes.append(_visual_rect_of_text(t1))

    # ------------------------------------------------------------------ #
    # 7. Physical Equipment Projections, Matrix Arrays, Manifolds & Callouts
    # ------------------------------------------------------------------ #
    unit_boxes_all: list[_Box] = []
    for item in spec.equipment_items:
        units = item.unit_centers_mm()
        item_boxes: list[_Box] = []
        for r_i, c_i, utag, ucx, ucy in units:
            u_prefix = f"eq_{item.item_id}_{r_i}_{c_i}"
            u_els, u_box = _draw_equipment_unit(u_prefix, item, utag, ucx, ucy, tf)
            layer_equipment.extend(u_els)
            unit_boxes_all.append(u_box)
            item_boxes.append(u_box)
            thick_obstacle_boxes.append(u_box)

            # For multi-unit matrix arrays (e.g. 3×3=9 decay tanks), stamp individual unit index (-01..-09)
            if len(units) >= 4:
                short_idx = utag.rsplit("-", 1)[-1] if "-" in utag else str(r_i * item.cols + c_i + 1)
                idx_txt = _text(
                    f"{u_prefix}_idx",
                    f"#{short_idx}",
                    Point(x=tf.x(ucx), y=tf.y(ucy) - (u_box.y2 - u_box.y1) * 0.16),
                    fs=7.2,
                    anchor="middle",
                    halo=True,
                    role="unit_index_text",
                )
                layer_annotations.append(idx_txt)
                occupied_text_boxes.append(_visual_rect_of_text(idx_txt))

        # Matrix / Parallel Manifold Header & Branch Pipes (e.g. 3×3 decay tanks manifold)
        if item.manifold_header_y_mm is not None and len(units) > 1:
            hdr_y = tf.y(item.manifold_header_y_mm)
            col_xs_mm = sorted({u[3] for u in units})
            x_min_hdr = min(col_xs_mm[0], item.manifold_connect_x_mm or col_xs_mm[0])
            x_max_hdr = max(col_xs_mm[-1], item.manifold_connect_x_mm or col_xs_mm[-1])
            layer_pipe_racks.append(
                _line(
                    f"eq_{item.item_id}_manifold_hdr",
                    Point(x=tf.x(x_min_hdr), y=hdr_y),
                    Point(x=tf.x(x_max_hdr), y=hdr_y),
                    sw=STROKE_SECONDARY,
                    role="manifold_header",
                )
            )
            span_xm, span_ym = item.unit_envelope_mm()
            # Offset vertical column sub-header slightly beside tank centers so it connects cleanly to each tank rim
            sub_off_mm = span_xm / 2.0 + 220.0
            for c_idx, cx_col in enumerate(col_xs_mm):
                col_units = [u for u in units if abs(u[3] - cx_col) <= 1.0]
                sub_x_mm = cx_col - sub_off_mm
                furthest_y_mm = (
                    max(u[4] for u in col_units)
                    if max(u[4] for u in col_units) > item.manifold_header_y_mm
                    else min(u[4] for u in col_units)
                )
                layer_pipe_racks.append(
                    _line(
                        f"eq_{item.item_id}_manifold_col_{c_idx}",
                        Point(x=tf.x(sub_x_mm), y=hdr_y),
                        Point(x=tf.x(sub_x_mm), y=tf.y(furthest_y_mm)),
                        sw=1.10,
                        role="manifold_branch",
                    )
                )
                for u_r, _, _, u_cx, u_cy in col_units:
                    rim_x = tf.x(u_cx - span_xm / 2.0)
                    layer_pipe_racks.append(
                        _line(
                            f"eq_{item.item_id}_manifold_tap_{c_idx}_{u_r}",
                            Point(x=tf.x(sub_x_mm), y=tf.y(u_cy)),
                            Point(x=rim_x, y=tf.y(u_cy)),
                            sw=1.05,
                            role="manifold_branch",
                        )
                    )

        # Locator Dimensions from Nearest Structural Grid Axis (`1800`, `2200`, etc.)
        first_unit = units[0]
        _, _, _, u0_x, u0_y = first_unit
        u0_span_x, u0_span_y = item.unit_envelope_mm()
        if item.locate_to_x_axis is not None and 0 <= item.locate_to_x_axis < len(x_coords):
            ax_mm = x_coords[item.locate_to_x_axis]
            dist_mm = round(abs(u0_x - ax_mm))
            if dist_mm >= 400:
                # Place locator line on outer side of multi-row arrays (above top row if rows > 1, else below)
                loc_dir_y = -1.0 if item.rows > 1 else 1.0
                loc_y = tf.y(u0_y) + loc_dir_y * tf.len_px(u0_span_y / 2.0 + item.locate_offset_mm)
                x_a, x_b = tf.x(min(ax_mm, u0_x)), tf.x(max(ax_mm, u0_x))
                layer_annotations.extend(
                    [
                        _line(
                            f"eq_{item.item_id}_locx_line",
                            Point(x=x_a - 3.0, y=loc_y),
                            Point(x=x_b + 3.0, y=loc_y),
                            sw=0.68,
                            role="locator_dim",
                        ),
                        _line(
                            f"eq_{item.item_id}_locx_ext",
                            Point(x=tf.x(u0_x), y=tf.y(u0_y)),
                            Point(x=tf.x(u0_x), y=loc_y + loc_dir_y * 4.0),
                            sw=0.68,
                            role="locator_dim",
                        ),
                        _oblique_tick(f"eq_{item.item_id}_locx_tk1", x_a, loc_y, 2.5),
                        _oblique_tick(f"eq_{item.item_id}_locx_tk2", x_b, loc_y, 2.5),
                    ]
                )
                lt = _text(
                    f"eq_{item.item_id}_locx_txt",
                    f"{dist_mm}",
                    Point(x=(x_a + x_b) / 2.0, y=loc_y - 2.8),
                    fs=7.6,
                    anchor="middle",
                    halo=True,
                    role="locator_dim_text",
                )
                layer_annotations.append(lt)
                occupied_text_boxes.append(_visual_rect_of_text(lt))

        if item.locate_to_y_axis is not None and 0 <= item.locate_to_y_axis < len(y_coords):
            ay_mm = y_coords[item.locate_to_y_axis]
            dist_mm = round(abs(u0_y - ay_mm))
            if dist_mm >= 400:
                loc_x = tf.x(u0_x) - tf.len_px(u0_span_x / 2.0 + item.locate_offset_mm)
                y_a, y_b = min(tf.y(ay_mm), tf.y(u0_y)), max(tf.y(ay_mm), tf.y(u0_y))
                layer_annotations.extend(
                    [
                        _line(
                            f"eq_{item.item_id}_locy_line",
                            Point(x=loc_x, y=y_a - 3.0),
                            Point(x=loc_x, y=y_b + 3.0),
                            sw=0.68,
                            role="locator_dim",
                        ),
                        _line(
                            f"eq_{item.item_id}_locy_ext",
                            Point(x=tf.x(u0_x), y=tf.y(u0_y)),
                            Point(x=loc_x - 4.0, y=tf.y(u0_y)),
                            sw=0.68,
                            role="locator_dim",
                        ),
                        _oblique_tick(f"eq_{item.item_id}_locy_tk1", loc_x, y_a, 2.5),
                        _oblique_tick(f"eq_{item.item_id}_locy_tk2", loc_x, y_b, 2.5),
                    ]
                )
                lt = _text(
                    f"eq_{item.item_id}_locy_txt",
                    f"{dist_mm}",
                    Point(x=loc_x - 3.2, y=(y_a + y_b) / 2.0),
                    fs=7.6,
                    anchor="middle",
                    rotation=-90.0,
                    halo=True,
                    role="locator_dim_text",
                )
                layer_annotations.append(lt)
                occupied_text_boxes.append(_visual_rect_of_text(lt))

        # Non-occluding 45-degree bent fine leader line + horizontal landing shelf for Tag & Name
        group_x1 = min(b.x1 for b in item_boxes)
        group_y1 = min(b.y1 for b in item_boxes)
        group_x2 = max(b.x2 for b in item_boxes)
        group_y2 = max(b.y2 for b in item_boxes)
        group_cx = (group_x1 + group_x2) / 2.0

        total_u = item.rows * item.cols
        if total_u > 1 and not item.tag.endswith(("A/B", "A/B/C")):
            tag_line = f"{units[0][2]}~{units[-1][2].rsplit('-', 1)[-1]}"
        else:
            tag_line = item.tag
        sub_line = f"{item.name} ({item.standby_note})" if item.standby_note else item.name

        fs_tag = 8.4
        fs_sub = 7.8
        shelf_w = max(
            annotation_text_width(tag_line, fs_tag),
            annotation_text_width(sub_line, fs_sub),
        ) + 8.0

        # Search deterministic 45-degree leader candidates (both outward-cantilevered and bay-spanning)
        pref_sx = 1.0 if item.leader_dx_mm >= 0 else -1.0
        pref_sy = -1.0 if item.leader_dy_mm >= 0 else 1.0  # +dy_mm = North = -Y in SVG
        diag_base = max(13.0, min(32.0, tf.len_px(abs(item.leader_dx_mm) or 700.0)))

        # Each candidate is (anchor_mode, sx_dir, sy_dir, d_len)
        # anchor_mode="rim": starts on outer corner/rim & extends outward
        # anchor_mode="bay": starts on opposite upper/lower rim & sweeps 45° + shelf across unit's own bay X span!
        candidates_45: list[tuple[str, float, float, float]] = []
        for d_try in (diag_base, 14.0, 22.0, 32.0, 44.0):
            for sx_c, sy_c in (
                (pref_sx, pref_sy),
                (pref_sx, -pref_sy),
                (-pref_sx, pref_sy),
                (-pref_sx, -pref_sy),
            ):
                candidates_45.append(("rim", sx_c, sy_c, d_try))
                candidates_45.append(("bay", sx_c, sy_c, d_try))

        chosen_anchor = Point(x=group_x2, y=group_y1)
        chosen_knee = Point(x=group_x2 + 15.0, y=group_y1 - 15.0)
        chosen_shelf_end = Point(x=group_x2 + 15.0 + shelf_w, y=group_y1 - 15.0)
        chosen_t_tag: TextElement | None = None
        chosen_t_sub: TextElement | None = None

        for mode, sx_dir, sy_dir, d_len in candidates_45:
            if mode == "rim":
                if sx_dir > 0 and sy_dir < 0:
                    ub = min(item_boxes, key=lambda b: (-b.x2, b.y1))
                elif sx_dir > 0 and sy_dir > 0:
                    ub = max(item_boxes, key=lambda b: (b.x2, b.y2))
                elif sx_dir < 0 and sy_dir < 0:
                    ub = min(item_boxes, key=lambda b: (b.x1, b.y1))
                else:
                    ub = min(item_boxes, key=lambda b: (b.x1, -b.y2))
                ucx_px = (ub.x1 + ub.x2) / 2.0
                ucy_px = (ub.y1 + ub.y2) / 2.0
                if item.shape == "vertical_cylinder":
                    ur = (ub.x2 - ub.x1) / 2.0
                    inv_s2 = 0.70710678
                    anc = Point(x=ucx_px + sx_dir * ur * inv_s2, y=ucy_px + sy_dir * ur * inv_s2)
                else:
                    anc = Point(
                        x=ub.x2 if sx_dir > 0 else ub.x1,
                        y=ub.y1 + 3.0 if sy_dir < 0 else ub.y2 - 3.0,
                    )
            else:
                # Bay-centered mode: anchor on far -sx_dir unit's top/bottom rim so 45° + shelf spans across group!
                if sy_dir < 0:
                    ub = min(item_boxes, key=lambda b: (b.x1 if sx_dir > 0 else -b.x2, b.y1))
                    anc_y = ub.y1
                else:
                    ub = min(item_boxes, key=lambda b: (b.x1 if sx_dir > 0 else -b.x2, -b.y2))
                    anc_y = ub.y2
                ucx_px = (ub.x1 + ub.x2) / 2.0
                if item.shape == "vertical_cylinder":
                    anc = Point(x=ucx_px, y=anc_y)
                else:
                    target_anc_x = group_cx - sx_dir * (shelf_w * 0.5 + d_len * 0.8)
                    anc = Point(
                        x=max(ub.x1 + 5.0, min(ub.x2 - 5.0, target_anc_x)),
                        y=anc_y,
                    )

            # Exact 45-degree diagonal leg (|dx| == |dy| == d_len)
            knee = Point(x=anc.x + sx_dir * d_len, y=anc.y + sy_dir * d_len)
            shelf_end = Point(x=knee.x + sx_dir * shelf_w, y=knee.y)
            mid_shelf_x = (knee.x + shelf_end.x) / 2.0

            cand_tag = _text(
                f"eq_{item.item_id}_tag",
                tag_line,
                Point(x=mid_shelf_x, y=knee.y - 3.2),
                fs=fs_tag,
                anchor="middle",
                halo=True,
                role="equipment_tag_text",
            )
            cand_sub = _text(
                f"eq_{item.item_id}_name",
                sub_line,
                Point(x=mid_shelf_x, y=knee.y + fs_sub + 3.0),
                fs=fs_sub,
                anchor="middle",
                halo=True,
                role="equipment_name_text",
            )
            b_tag = _visual_rect_of_text(cand_tag)
            b_sub = _visual_rect_of_text(cand_sub)
            combined = _Box(
                min(b_tag.x1, b_sub.x1),
                min(b_tag.y1, b_sub.y1),
                max(b_tag.x2, b_sub.x2),
                max(b_tag.y2, b_sub.y2),
            )
            if (
                combined.x1 < left_wall_x + 4.0
                or combined.x2 > right_wall_x - 4.0
                or combined.y1 < top_wall_y + 4.0
                or combined.y2 > bot_wall_y - 4.0
            ):
                continue
            if any(combined.expanded(2.2).overlaps(ob) for ob in thick_obstacle_boxes):
                continue
            if any(
                b_tag.expanded(2.2).overlaps(tb) or b_sub.expanded(2.2).overlaps(tb)
                for tb in occupied_text_boxes
            ):
                continue
            chosen_anchor = anc
            chosen_knee = knee
            chosen_shelf_end = shelf_end
            chosen_t_tag = cand_tag
            chosen_t_sub = cand_sub
            break

        if chosen_t_tag is None or chosen_t_sub is None:
            # Fallback to preferred direction with compact font if room is dense
            anc = Point(
                x=group_cx + pref_sx * (group_x2 - group_x1) * 0.35,
                y=group_y1 if pref_sy < 0 else group_y2,
            )
            chosen_anchor = anc
            chosen_knee = Point(x=anc.x + pref_sx * 16.0, y=anc.y + pref_sy * 16.0)
            chosen_shelf_end = Point(x=chosen_knee.x + pref_sx * shelf_w, y=chosen_knee.y)
            mid_sx = (chosen_knee.x + chosen_shelf_end.x) / 2.0
            chosen_t_tag = _text(
                f"eq_{item.item_id}_tag",
                tag_line,
                Point(x=mid_sx, y=chosen_knee.y - 3.2),
                fs=fs_tag,
                anchor="middle",
                halo=True,
                role="equipment_tag_text",
            )
            chosen_t_sub = _text(
                f"eq_{item.item_id}_name",
                sub_line,
                Point(x=mid_sx, y=chosen_knee.y + fs_sub + 2.6),
                fs=fs_sub,
                anchor="middle",
                halo=True,
                role="equipment_name_text",
            )

        layer_annotations.extend(
            [
                _circle(
                    f"eq_{item.item_id}_ldr_dot",
                    chosen_anchor.x,
                    chosen_anchor.y,
                    1.5,
                    sw=STROKE_DETAIL_FINE,
                    fill=PURE_BLACK,
                    role="leader_dot",
                ),
                _poly(
                    f"eq_{item.item_id}_ldr",
                    [chosen_anchor, chosen_knee, chosen_shelf_end],
                    sw=STROKE_DETAIL_FINE,
                    closed=False,
                    role="leader_line",
                ),
                chosen_t_tag,
                chosen_t_sub,
            ]
        )
        occupied_text_boxes.extend([_visual_rect_of_text(chosen_t_tag), _visual_rect_of_text(chosen_t_sub)])

    # ------------------------------------------------------------------ #
    # 8. Room Triad Annotations (编号+名称 + 面积 m² + 标高三角形符号)
    # ------------------------------------------------------------------ #
    for room in spec.rooms:
        area_val = (
            room.area_m2
            if room.area_m2 is not None
            else round(((room.x2_mm - room.x1_mm) * (room.y2_mm - room.y1_mm)) / 1_000_000.0, 1)
        )
        rbox = tf.box_px(room.x1_mm, room.y1_mm, room.x2_mm, room.y2_mm)
        title_str = f"{room.code}  {room.name}"
        area_str = f"S = {area_val:.1f} m²"

        if room.is_corridor:
            # Compact single-row triad along clear corridor segment
            base_x = tf.x(room.label_x_mm) if room.label_x_mm is not None else (rbox.x1 + rbox.x2) * 0.22
            base_y = tf.y(room.label_y_mm) if room.label_y_mm is not None else (rbox.y1 + rbox.y2) / 2.0 + 16.0
            t_title = _text(
                f"room_{room.room_id}_title",
                f"{title_str}（{area_str}）",
                Point(x=base_x, y=base_y),
                fs=9.4,
                anchor="middle",
                halo=True,
                role="room_title_text",
            )
            b_ttl = _visual_rect_of_text(t_title)
            elev_els, elev_txt = _draw_elevation_symbol(
                f"room_{room.room_id}_elev",
                b_ttl.x2 + 18.0,
                base_y + 1.0,
                room.elevation,
            )
            layer_annotations.append(t_title)
            layer_annotations.extend(elev_els)
            occupied_text_boxes.extend([b_ttl, _visual_rect_of_text(elev_txt)])
            continue

        # Search verified clear zone inside room if explicit label anchor hits anything
        cand_points_px: list[tuple[float, float]] = []
        if room.label_x_mm is not None and room.label_y_mm is not None:
            cand_points_px.append((tf.x(room.label_x_mm), tf.y(room.label_y_mm)))
        for fx in (0.50, 0.28, 0.72, 0.20, 0.80, 0.40, 0.60):
            for fy in (0.84, 0.18, 0.50, 0.72, 0.30):
                cand_points_px.append((rbox.x1 + (rbox.x2 - rbox.x1) * fx, rbox.y1 + (rbox.y2 - rbox.y1) * fy))

        picked_xy = cand_points_px[0]
        for cx_p, cy_p in cand_points_px:
            tt = _text("_tmp_rt", title_str, Point(x=cx_p, y=cy_p), fs=10.2, anchor="middle")
            ta = _text("_tmp_ra", area_str, Point(x=cx_p - 32.0, y=cy_p + 19.5), fs=8.6, anchor="middle")
            bt = _visual_rect_of_text(tt)
            ba = _visual_rect_of_text(ta)
            block = _Box(min(bt.x1, ba.x1 - 6.0), bt.y1, max(bt.x2, cx_p + 68.0), ba.y2 + 6.0)
            if (
                block.x1 < rbox.x1 + 10.0
                or block.x2 > rbox.x2 - 10.0
                or block.y1 < rbox.y1 + 10.0
                or block.y2 > rbox.y2 - 10.0
            ):
                continue
            if any(block.expanded(2.2).overlaps(ob) for ob in thick_obstacle_boxes):
                continue
            if any(block.expanded(2.2).overlaps(tb) for tb in occupied_text_boxes):
                continue
            picked_xy = (cx_p, cy_p)
            break

        rx_p, ry_p = picked_xy
        t_title = _text(
            f"room_{room.room_id}_title",
            title_str,
            Point(x=rx_p, y=ry_p),
            fs=10.2,
            anchor="middle",
            halo=True,
            role="room_title_text",
        )
        t_area = _text(
            f"room_{room.room_id}_area",
            area_str,
            Point(x=rx_p - 32.0, y=ry_p + 19.5),
            fs=8.6,
            anchor="middle",
            halo=True,
            role="room_area_text",
        )
        elev_els, elev_txt = _draw_elevation_symbol(
            f"room_{room.room_id}_elev",
            rx_p + 18.0,
            ry_p + 25.5,
            room.elevation,
        )
        layer_annotations.extend([t_title, t_area, *elev_els])
        occupied_text_boxes.extend(
            [_visual_rect_of_text(t_title), _visual_rect_of_text(t_area), _visual_rect_of_text(elev_txt)]
        )

    # ------------------------------------------------------------------ #
    # 9. Centered Bottom Plan Title + North Arrow + Right Sidebar Schedule
    # ------------------------------------------------------------------ #
    has_south_pen = any(p.side == "south" for p in spec.boundary_penetrations)
    plan_center_x = (tf.x(0.0) + tf.x(total_x_mm)) / 2.0
    sub_y = min(geom.inner_bottom - 26.0, bot_b_cy + bubble_r + (92.0 if has_south_pen else 54.0))
    sub_w = annotation_text_width(spec.plan_subtitle, 17.0)
    scale_txt = f"1:{spec.scale_denominator}"
    t_sub = _text(
        "plan_main_subtitle",
        spec.plan_subtitle,
        Point(x=plan_center_x - 24.0, y=sub_y),
        fs=17.0,
        anchor="middle",
        role="plan_subtitle",
    )
    t_scale = _text(
        "plan_main_scale",
        scale_txt,
        Point(x=plan_center_x - 24.0 + sub_w / 2.0 + 34.0, y=sub_y - 1.0),
        fs=12.5,
        anchor="middle",
        role="plan_subtitle",
    )
    ul_x1 = plan_center_x - 24.0 - sub_w / 2.0 - 6.0
    ul_x2 = plan_center_x - 24.0 + sub_w / 2.0 + 62.0
    layer_annotations.extend(
        [
            t_sub,
            t_scale,
            _line("plan_subtitle_ul_thick", Point(x=ul_x1, y=sub_y + 7.5), Point(x=ul_x2, y=sub_y + 7.5), sw=2.10),
            _line("plan_subtitle_ul_thin", Point(x=ul_x1, y=sub_y + 11.8), Point(x=ul_x2, y=sub_y + 11.8), sw=0.80),
        ]
    )
    occupied_text_boxes.extend([_visual_rect_of_text(t_sub), _visual_rect_of_text(t_scale)])

    # Upper-right North Arrow (`指北针`) + Coordinate Benchmark Note
    na_cx = sidebar_x1 + 54.0
    na_cy = geom.inner_top + 68.0
    layer_annotations.extend(_draw_north_arrow(na_cx, na_cy, spec.north_angle_deg))
    bm_lines = (
        "厂房施工测量基准：",
        "①×Ⓐ 轴交点坐标 A=1000.000, B=500.000",
        "±0.000 相当于绝对标高 +12.600 m",
    )
    for b_i, bm_str in enumerate(bm_lines):
        bt = _text(
            f"north_benchmark_{b_i}",
            bm_str,
            Point(x=sidebar_x1 + 108.0, y=geom.inner_top + 48.0 + b_i * 18.0),
            fs=9.2 if b_i == 0 else 8.5,
            anchor="start",
            role="benchmark_note",
        )
        layer_annotations.append(bt)
        occupied_text_boxes.append(_visual_rect_of_text(bt))

    # Optional Right-Hand Closed Equipment Schedule, Wall Sleeve Schedule & Legend (180 mm aligned)
    if spec.show_sidebar_schedule and spec.equipment_items:
        tbl_x1 = sidebar_x1
        tbl_x2 = geom.inner_right - 14.0
        tbl_w = tbl_x2 - tbl_x1
        tbl_top = geom.inner_top + 126.0
        avail_sidebar_h = (right_stack_top - 22.0) - tbl_top

        row_h = 31.0
        hdr_h = 32.0
        needed_eq_h = 30.0 + hdr_h + len(spec.equipment_items) * row_h
        if avail_sidebar_h >= needed_eq_h + 20.0:
            t_ban = _text(
                "sched_banner_title",
                "一、主要工艺设备平面定位及外形规格一览表",
                Point(x=(tbl_x1 + tbl_x2) / 2.0, y=tbl_top + 20.0),
                fs=11.2,
                anchor="middle",
                role="schedule_text",
            )
            layer_annotations.extend(
                [
                    _rect("sched_banner", tbl_x1, tbl_top, tbl_w, 30.0, sw=STROKE_SECONDARY, role="schedule_grid"),
                    t_ban,
                ]
            )
            occupied_text_boxes.append(_visual_rect_of_text(t_ban))

            gy0 = tbl_top + 30.0
            gy_end = gy0 + hdr_h + len(spec.equipment_items) * row_h
            # 5 columns: 设备位号 (28%) | 设备名称 (31%) | 房间 (10%) | 台数 (9%) | 外形尺寸 mm (22%)
            c_ratios = (0.0, 0.28, 0.59, 0.69, 0.78, 1.0)
            c_xs = [round(tbl_x1 + tbl_w * r, 3) for r in c_ratios]
            for ci, cx_l in enumerate(c_xs):
                layer_annotations.append(
                    _line(
                        f"sched_v_{ci}",
                        Point(x=cx_l, y=gy0),
                        Point(x=cx_l, y=gy_end),
                        sw=STROKE_SECONDARY,
                        role="schedule_grid",
                    )
                )
            layer_annotations.append(
                _line("sched_hdr_bot", Point(x=tbl_x1, y=gy0 + hdr_h), Point(x=tbl_x2, y=gy0 + hdr_h), sw=STROKE_SECONDARY)
            )
            for hi, h_txt in enumerate(("设备位号", "设备名称", "房间", "台数", "外形尺寸(mm)")):
                ht = _text(
                    f"sched_hdr_{hi}",
                    h_txt,
                    Point(x=(c_xs[hi] + c_xs[hi + 1]) / 2.0, y=gy0 + hdr_h / 2.0 + 3.2),
                    fs=8.8,
                    anchor="middle",
                    role="schedule_text",
                )
                layer_annotations.append(ht)
                occupied_text_boxes.append(_visual_rect_of_text(ht))

            room_code_map = {r.room_id: r.code for r in spec.rooms}
            for ri, eq in enumerate(spec.equipment_items):
                ry1 = gy0 + hdr_h + ri * row_h
                ry2 = ry1 + row_h
                rmid = (ry1 + ry2) / 2.0
                layer_annotations.append(
                    _line(f"sched_r_{ri}", Point(x=tbl_x1, y=ry2), Point(x=tbl_x2, y=ry2), sw=STROKE_THIN_FRAME)
                )
                qty = eq.rows * eq.cols
                if eq.shape == "vertical_cylinder":
                    dim_str = f"Ø{round(eq.diameter_mm or 0)}"
                else:
                    dim_str = f"{round(eq.length_mm or 0)}×{round(eq.width_mm or 0)}"
                units_e = eq.unit_centers_mm()
                tag_disp = (
                    f"{units_e[0][2]}~{units_e[-1][2].rsplit('-', 1)[-1]}"
                    if qty > 1 and not eq.tag.endswith(("A/B", "A/B/C"))
                    else eq.tag
                )
                vals = (tag_disp, eq.name, room_code_map.get(eq.room_id, eq.room_id), str(qty), dim_str)
                for ci, cell_v in enumerate(vals):
                    max_cw = (c_xs[ci + 1] - c_xs[ci]) - 6.0
                    cfs = 8.2
                    while cfs > 6.4 and annotation_text_width(cell_v, cfs) > max_cw:
                        cfs = round(cfs - 0.4, 2)
                    ct = _text(
                        f"sched_c_{ri}_{ci}",
                        cell_v,
                        Point(x=(c_xs[ci] + c_xs[ci + 1]) / 2.0, y=rmid + cfs * 0.35),
                        fs=cfs,
                        anchor="middle",
                        role="schedule_text",
                    )
                    layer_annotations.append(ct)
                    occupied_text_boxes.append(_visual_rect_of_text(ct))

            # Section II: Architectural & Piping Legend Box
            leg_top = gy_end + 22.0
            leg_row_h = 30.0
            leg_items = (
                ("rc_col", "钢筋混凝土框架柱 (600×600)", "shield_wall", "重混凝土辐射屏蔽墙 (800~1000)"),
                ("part_wall", "耐火隔墙 (240) 及防火门 FM", "pipe_rack", "双平行线主工艺管廊 (PR-01)"),
                ("wall_slv", "防辐射气密穿墙套管", "trench", "地下放射性排凝地沟"),
            )
            leg_h = 28.0 + len(leg_items) * leg_row_h
            if (right_stack_top - 18.0) - leg_top >= leg_h:
                lt_ban = _text(
                    "arch_leg_title",
                    "二、建筑结构与工艺配管图例说明",
                    Point(x=(tbl_x1 + tbl_x2) / 2.0, y=leg_top + 19.0),
                    fs=11.0,
                    anchor="middle",
                    role="schedule_text",
                )
                layer_annotations.extend(
                    [
                        _rect("arch_leg_box", tbl_x1, leg_top, tbl_w, leg_h, sw=STROKE_SECONDARY),
                        _line(
                            "arch_leg_hdr_b",
                            Point(x=tbl_x1, y=leg_top + 28.0),
                            Point(x=tbl_x2, y=leg_top + 28.0),
                            sw=STROKE_SECONDARY,
                        ),
                        _line(
                            "arch_leg_mid_v",
                            Point(x=tbl_x1 + tbl_w / 2.0, y=leg_top + 28.0),
                            Point(x=tbl_x1 + tbl_w / 2.0, y=leg_top + leg_h),
                            sw=STROKE_THIN_FRAME,
                        ),
                        lt_ban,
                    ]
                )
                occupied_text_boxes.append(_visual_rect_of_text(lt_ban))
                for li, (k1, d1, k2, d2) in enumerate(leg_items):
                    ly1 = leg_top + 28.0 + li * leg_row_h
                    lym = ly1 + leg_row_h / 2.0
                    if li < len(leg_items) - 1:
                        layer_annotations.append(
                            _line(
                                f"arch_leg_r_{li}",
                                Point(x=tbl_x1, y=ly1 + leg_row_h),
                                Point(x=tbl_x2, y=ly1 + leg_row_h),
                                sw=STROKE_THIN_FRAME,
                            )
                        )
                    for col_half, (lk, ld) in enumerate(((k1, d1), (k2, d2))):
                        hx0 = tbl_x1 + col_half * (tbl_w / 2.0)
                        gx_c = hx0 + 28.0
                        if lk == "rc_col":
                            layer_annotations.append(
                                _rect(f"aleg_{lk}", gx_c - 7.0, lym - 7.0, 14.0, 14.0, sw=1.1, fill=PURE_BLACK)
                            )
                        elif lk == "shield_wall":
                            layer_annotations.extend(
                                [
                                    _rect(f"aleg_{lk}", gx_c - 16.0, lym - 6.0, 32.0, 12.0, sw=1.5, fill=PURE_WHITE),
                                    _line(
                                        f"aleg_{lk}_h1",
                                        Point(x=gx_c - 4.0, y=lym + 4.0),
                                        Point(x=gx_c + 4.0, y=lym - 4.0),
                                        sw=0.55,
                                    ),
                                ]
                            )
                        elif lk == "part_wall":
                            layer_annotations.append(
                                _rect(f"aleg_{lk}", gx_c - 16.0, lym - 2.5, 32.0, 5.0, sw=1.15, fill=PURE_WHITE)
                            )
                        elif lk == "pipe_rack":
                            layer_annotations.extend(
                                [
                                    _line(f"aleg_{lk}_1", Point(x=gx_c - 16.0, y=lym - 4.0), Point(x=gx_c + 16.0, y=lym - 4.0), sw=1.35),
                                    _line(f"aleg_{lk}_2", Point(x=gx_c - 16.0, y=lym + 4.0), Point(x=gx_c + 16.0, y=lym + 4.0), sw=1.35),
                                ]
                            )
                        elif lk == "wall_slv":
                            layer_annotations.extend(
                                [
                                    _rect(f"aleg_{lk}", gx_c - 10.0, lym - 5.0, 20.0, 10.0, sw=1.25, fill=PURE_WHITE),
                                    _line(f"aleg_{lk}_d", Point(x=gx_c - 10.0, y=lym + 5.0), Point(x=gx_c + 10.0, y=lym - 5.0), sw=0.72),
                                ]
                            )
                        elif lk == "trench":
                            layer_annotations.extend(
                                [
                                    _line(f"aleg_{lk}_1", Point(x=gx_c - 16.0, y=lym - 3.5), Point(x=gx_c + 16.0, y=lym - 3.5), sw=0.72, dash=TRENCH_DASH),
                                    _line(f"aleg_{lk}_2", Point(x=gx_c - 16.0, y=lym + 3.5), Point(x=gx_c + 16.0, y=lym + 3.5), sw=0.72, dash=TRENCH_DASH),
                                ]
                            )
                        lt = _text(
                            f"aleg_txt_{li}_{col_half}",
                            ld,
                            Point(x=hx0 + 54.0, y=lym + 2.8),
                            fs=8.0,
                            anchor="start",
                            role="schedule_text",
                        )
                        layer_annotations.append(lt)
                        occupied_text_boxes.append(_visual_rect_of_text(lt))

                # Section III: Boundary Penetration & Shield-Wall Sleeve Interface Schedule (zero raw code IDs!)
                if spec.boundary_penetrations or spec.wall_sleeves:
                    if_top = leg_top + leg_h + 22.0
                    if_rows: list[tuple[str, str, str, str]] = []
                    for bp_i, bp in enumerate(spec.boundary_penetrations, 1):
                        bp_code = bp.code or f"N-{bp_i:02d}"
                        dir_cn = "进厂房外墙" if bp.direction == "in" else "出厂房外墙"
                        side_cn = {"west": "①轴西外墙", "east": "⑦轴东外墙", "north": "Ⓓ轴北外墙", "south": "Ⓐ轴南外墙"}[bp.side]
                        if_rows.append((bp_code, bp.line_tag, f"{side_cn}（{dir_cn}）", bp.destination))
                    for ws_i, ws in enumerate(spec.wall_sleeves[:6], 1):
                        ws_code = ws.code or f"WS-{ws_i:02d}"
                        w_obj = wall_map.get(ws.wall_id)
                        if ws.location_label:
                            loc_cn = ws.location_label
                        elif w_obj is not None:
                            loc_cn = (
                                "重混凝土屏蔽隔墙"
                                if w_obj.kind == "shield"
                                else "耐火分区隔墙 (240)"
                            )
                        else:
                            loc_cn = "辐射屏蔽隔墙"
                        if_rows.append((ws_code, f"气密套管 Ø{round(ws.diameter_mm)}", loc_cn, "防辐射柔性密封穿墙"))
                    if_row_h = 28.0
                    if_hdr_h = 28.0
                    avail_if_h = (right_stack_top - 22.0) - (if_top + 28.0 + if_hdr_h)
                    max_if_rows = max(0, int(avail_if_h // if_row_h))
                    if_rows = if_rows[:max_if_rows]
                    if len(if_rows) >= 2:
                        if_end = if_top + 28.0 + if_hdr_h + len(if_rows) * if_row_h
                        it_ban = _text(
                            "if_sched_title",
                            "三、厂房边界管道穿墙接口及重屏蔽套管一览表",
                            Point(x=(tbl_x1 + tbl_x2) / 2.0, y=if_top + 19.0),
                            fs=11.0,
                            anchor="middle",
                            role="schedule_text",
                        )
                        layer_annotations.extend(
                            [
                                _rect("if_sched_ban", tbl_x1, if_top, tbl_w, 28.0, sw=STROKE_SECONDARY),
                                it_ban,
                            ]
                        )
                        occupied_text_boxes.append(_visual_rect_of_text(it_ban))
                        iy0 = if_top + 28.0
                        ic_ratios = (0.0, 0.18, 0.44, 0.70, 1.0)
                        ic_xs = [round(tbl_x1 + tbl_w * r, 3) for r in ic_ratios]
                        for ci, cx_l in enumerate(ic_xs):
                            layer_annotations.append(
                                _line(f"if_v_{ci}", Point(x=cx_l, y=iy0), Point(x=cx_l, y=if_end), sw=STROKE_SECONDARY)
                            )
                        layer_annotations.append(
                            _line("if_hdr_b", Point(x=tbl_x1, y=iy0 + if_hdr_h), Point(x=tbl_x2, y=iy0 + if_hdr_h), sw=STROKE_SECONDARY)
                        )
                        for hi, h_txt in enumerate(("接口代号", "管线/套管规格", "穿墙部位", "工艺介质去向与密封要求")):
                            iht = _text(
                                f"if_hdr_{hi}",
                                h_txt,
                                Point(x=(ic_xs[hi] + ic_xs[hi + 1]) / 2.0, y=iy0 + if_hdr_h / 2.0 + 3.0),
                                fs=8.4,
                                anchor="middle",
                                role="schedule_text",
                            )
                            layer_annotations.append(iht)
                            occupied_text_boxes.append(_visual_rect_of_text(iht))
                        for ri, r_vals in enumerate(if_rows):
                            ry1 = iy0 + if_hdr_h + ri * if_row_h
                            ry2 = ry1 + if_row_h
                            rmid = (ry1 + ry2) / 2.0
                            layer_annotations.append(
                                _line(f"if_r_{ri}", Point(x=tbl_x1, y=ry2), Point(x=tbl_x2, y=ry2), sw=STROKE_THIN_FRAME)
                            )
                            for ci, cv in enumerate(r_vals):
                                max_cw = (ic_xs[ci + 1] - ic_xs[ci]) - 6.0
                                cfs = 7.8
                                while cfs > 6.2 and annotation_text_width(cv, cfs) > max_cw:
                                    cfs = round(cfs - 0.4, 2)
                                ict = _text(
                                    f"if_c_{ri}_{ci}",
                                    cv,
                                    Point(x=(ic_xs[ci] + ic_xs[ci + 1]) / 2.0, y=rmid + cfs * 0.35),
                                    fs=cfs,
                                    anchor="middle",
                                    role="schedule_text",
                                )
                                layer_annotations.append(ict)
                                occupied_text_boxes.append(_visual_rect_of_text(ict))

    # Assemble Document in strict bottom-to-top CAD rendering order
    all_elements: list[Element] = [
        *layer_grid_trench,
        *layer_walls_outer,
        *layer_walls_inner,
        *layer_columns,
        *layer_doors_sleeves,
        *layer_pipe_racks,
        *layer_equipment,
        *layer_annotations,
    ]
    for op in frame_ops:
        if isinstance(op, AddElementOperation):
            all_elements.append(op.element)

    width, height = PAPER_SIZES[spec.paper_size]
    doc = Document(
        id=spec.document_id or new_id("doc"),
        name=spec.drawing_name,
        revision=1,
        canvas={"width": width, "height": height, "grid_size": 20.0, "background": "#ffffff"},
        elements=all_elements,
        metadata={
            "cad_profile": "dttn",
            "paper_size": spec.paper_size,
            "sheet_role": "plant_layout",
            "scale": f"1:{spec.scale_denominator}",
            "scale_denominator": spec.scale_denominator,
            "declared_equipment_units": sum(item.rows * item.cols for item in spec.equipment_items),
        },
    )

    if validate:
        report = validate_plant_layout(spec, doc)
        if not report.ok:
            summary = "; ".join(f"[{err.code}] {err.message}" for err in report.errors)
            raise ValueError(f"plant layout geometric validation failed: {summary}")

    return doc


# --------------------------------------------------------------------------- #
# Deterministic Fail-Closed Geometric Gate: validate_plant_layout(spec, doc)
# --------------------------------------------------------------------------- #


def validate_plant_layout(spec: PlantLayoutSpec, doc: Document) -> PlantLayoutValidationReport:
    """Deterministically verify 1:100 physical plant layout invariants (fail-closed)."""

    issues: list[PlantLayoutIssue] = []
    declared_units = sum(item.rows * item.cols for item in spec.equipment_items)

    # 1. Check 0 abstract OPC pentagon symbols anywhere in document
    for el in doc.elements:
        if isinstance(el, SymbolElement) and _contains_forbidden_opc(el.symbol_key):
            issues.append(
                PlantLayoutIssue(
                    code="OPC_FORBIDDEN_IN_ROOM",
                    severity="error",
                    message=f"abstract OPC symbol {el.symbol_key} ({el.id}) is forbidden in plant layout",
                    element_ids=(el.id,),
                )
            )
        if _contains_forbidden_opc(str(el.metadata.get("annotation_role", ""))):
            issues.append(
                PlantLayoutIssue(
                    code="OPC_FORBIDDEN_IN_ROOM",
                    severity="error",
                    message=f"OPC flag element {el.id} is forbidden in physical plant layout",
                    element_ids=(el.id,),
                )
            )

    # Collect rendered physical geometries from document
    equip_units: list[tuple[str, dict[str, Any], _Box, _Box]] = []
    wall_boxes_mm: list[tuple[str, _Box]] = []
    wall_boxes_px: list[tuple[str, _Box]] = []
    col_boxes_px: list[tuple[str, _Box]] = []
    thick_segments_px: list[tuple[str, _Box]] = []
    texts: list[TextElement] = []

    for el in doc.elements:
        role = str(el.metadata.get("plant_role", el.metadata.get("annotation_role", "")))
        if role == "equipment_unit":
            b_px = el.metadata.get("bbox_px")
            b_mm = el.metadata.get("bbox_mm")
            if isinstance(b_px, list) and len(b_px) == 4 and isinstance(b_mm, list) and len(b_mm) == 4:
                box_px = _Box(float(b_px[0]), float(b_px[1]), float(b_px[2]), float(b_px[3]), owner_id=el.id)
                box_mm = _Box(float(b_mm[0]), float(b_mm[1]), float(b_mm[2]), float(b_mm[3]), owner_id=el.id)
                equip_units.append((el.id, el.metadata, box_px, box_mm))
                thick_segments_px.append((el.id, box_px))
        elif role == "wall_segment" and isinstance(el, RectangleElement):
            box_px = _Box(el.x, el.y, el.x + el.width, el.y + el.height, owner_id=el.id)
            wall_boxes_px.append((el.id, box_px))
            thick_segments_px.append((el.id, box_px))
            b_mm = el.metadata.get("bbox_mm")
            if isinstance(b_mm, list) and len(b_mm) == 4:
                wall_boxes_mm.append(
                    (el.id, _Box(float(b_mm[0]), float(b_mm[1]), float(b_mm[2]), float(b_mm[3]), owner_id=el.id))
                )
        elif role == "structural_column" and isinstance(el, RectangleElement):
            box_px = _Box(el.x, el.y, el.x + el.width, el.y + el.height, owner_id=el.id)
            col_boxes_px.append((el.id, box_px))
            thick_segments_px.append((el.id, box_px))
        elif isinstance(el, TextElement) and el.text.strip():
            texts.append(el)
        elif isinstance(el, LineElement) and el.style.stroke_width >= 2.2:
            lx1, lx2 = min(el.start.x, el.end.x), max(el.start.x, el.end.x)
            ly1, ly2 = min(el.start.y, el.end.y), max(el.start.y, el.end.y)
            thick_segments_px.append((el.id, _Box(lx1 - 1.0, ly1 - 1.0, lx2 + 1.0, ly2 + 1.0, owner_id=el.id)))

    # 2. Exact equipment unit count verification (e.g. 3×3 = 9 units!)
    rendered_units = len(equip_units)
    if rendered_units != declared_units:
        issues.append(
            PlantLayoutIssue(
                code="EQUIPMENT_COUNT_MISMATCH",
                severity="error",
                message=f"rendered {rendered_units} physical equipment units, expected {declared_units}",
                details={"declared": declared_units, "rendered": rendered_units},
            )
        )

    # 3. 0 Equipment-Wall Collision & 0 Equipment-Column Collision
    for eq_id, eq_meta, eq_px, eq_mm in equip_units:
        utag = str(eq_meta.get("unit_tag", eq_id))
        for w_id, w_px in wall_boxes_px:
            if eq_px.overlaps(w_px, eps=0.25):
                issues.append(
                    PlantLayoutIssue(
                        code="EQUIPMENT_WALL_COLLISION",
                        severity="error",
                        message=f"equipment {utag} ({eq_id}) collides with wall segment {w_id}",
                        element_ids=(eq_id, w_id),
                    )
                )
        for c_id, c_px in col_boxes_px:
            if eq_px.overlaps(c_px, eps=0.25):
                issues.append(
                    PlantLayoutIssue(
                        code="EQUIPMENT_COLUMN_COLLISION",
                        severity="error",
                        message=f"equipment {utag} ({eq_id}) collides with structural column {c_id}",
                        element_ids=(eq_id, c_id),
                    )
                )
        _ = eq_mm

    # 4. 0 Equipment-Equipment Overlap & Maintenance Clearance Check
    for i, (id1, meta1, px1, mm1) in enumerate(equip_units):
        for id2, meta2, px2, mm2 in equip_units[i + 1 :]:
            tag1 = str(meta1.get("unit_tag", id1))
            tag2 = str(meta2.get("unit_tag", id2))
            if px1.overlaps(px2, eps=0.25):
                issues.append(
                    PlantLayoutIssue(
                        code="EQUIPMENT_OVERLAP",
                        severity="error",
                        message=f"equipment {tag1} and {tag2} physically overlap",
                        element_ids=(id1, id2),
                    )
                )
                continue
            if meta1.get("room_id") == meta2.get("room_id"):
                req_mm = max(
                    float(meta1.get("min_clearance_mm", 450.0)),
                    float(meta2.get("min_clearance_mm", 450.0)),
                )
                gap_mm = mm1.clear_gap_to(mm2)
                if gap_mm + 1e-3 < req_mm:
                    issues.append(
                        PlantLayoutIssue(
                            code="MAINTENANCE_CLEARANCE_VIOLATION",
                            severity="error",
                            message=(
                                f"maintenance clearance between {tag1} and {tag2} is "
                                f"{gap_mm:.0f} mm < required {req_mm:.0f} mm"
                            ),
                            element_ids=(id1, id2),
                            details={"gap_mm": round(gap_mm, 1), "required_mm": req_mm},
                        )
                    )

    # 5. Text Out-of-Bounds, Text-Text Visual Overlap & Text-on-Thick-Line Check
    vis_texts = [(t, _visual_rect_of_text(t)) for t in texts]
    for t_el, vbox in vis_texts:
        if (
            vbox.x1 < 0.0
            or vbox.y1 < 0.0
            or vbox.x2 > doc.canvas.width
            or vbox.y2 > doc.canvas.height
        ):
            issues.append(
                PlantLayoutIssue(
                    code="TEXT_OUT_OF_BOUNDS",
                    severity="error",
                    message=f"text '{t_el.text}' ({t_el.id}) exceeds canvas bounds",
                    element_ids=(t_el.id,),
                )
            )

    sorted_vis = sorted(vis_texts, key=lambda item: item[1].x1)
    for idx, (t1, b1) in enumerate(sorted_vis):
        limit_x = b1.x2 - 0.6
        for t2, b2 in sorted_vis[idx + 1 :]:
            if b2.x1 >= limit_x:
                break
            if b1.overlaps(b2, eps=0.6):
                issues.append(
                    PlantLayoutIssue(
                        code="TEXT_OVERLAP",
                        severity="error",
                        message=f"text '{t1.text}' ({t1.id}) overlaps '{t2.text}' ({t2.id})",
                        element_ids=(t1.id, t2.id),
                    )
                )

    plan_text_roles = {
        "equipment_tag_text",
        "equipment_name_text",
        "room_title_text",
        "room_area_text",
        "room_elevation_text",
        "dimension_text",
    }
    for t_el, vbox in vis_texts:
        t_role = str(t_el.metadata.get("plant_role", ""))
        if t_role not in plan_text_roles:
            continue
        shrunk = vbox.expanded(-0.8)
        for obs_id, obs_box in thick_segments_px:
            if shrunk.overlaps(obs_box, eps=0.5):
                issues.append(
                    PlantLayoutIssue(
                        code="TEXT_THICK_LINE_COLLISION",
                        severity="error",
                        message=f"text '{t_el.text}' ({t_el.id}) collides with thick contour {obs_id}",
                        element_ids=(t_el.id, obs_id),
                    )
                )
                break

    return PlantLayoutValidationReport(
        declared_equipment_units=declared_units,
        rendered_equipment_units=rendered_units,
        issues=tuple(issues),
    )


def build_dttn_offgas_plant_layout_spec(
    *,
    drawing_name: str = "300 MWe反应堆尾气处理系统一层工艺设备平面布置图",
    paper_size: Literal["A1", "A0"] = "A1",
    title_block: Mapping[str, str] | None = None,
    revisions: Sequence[Mapping[str, str]] | None = None,
    general_notes: Sequence[str] | None = None,
    document_id: str | None = None,
) -> PlantLayoutSpec:
    """Canonical 1:100 DTTN 300 MWe MSR Off-Gas System 1st-Floor Plant Equipment Layout Spec.

    Covers E-1 (Scrubbing & H2O/O2 Trap Vault), E-2 (Retention Coil & Membrane Compressor Room),
    E-3 (3×3=9 Pressurized Decay Tanks Heavy Shield Vault with L-Labyrinth & Manifold),
    E-4 (Iodine & Activated Carbon Delay Adsorption Vault), E-5 (Kr-85 Cryogenic Distillation,
    Detritiation & Bottle Filling Room with 240 mm FM Fire Partition), and C-01 (Central
    Shielded Maintenance Corridor & Double-Line Main Process Pipe Rack).
    """

    tb = {
        "project_name": "300 MWe 双流体钍基熔盐堆核能示范工程",
        "project_code": "DTTN-300",
        "sub_item_code": "OGS",
        "specialty": "工艺/设备",
        "stage": "初步设计",
        "drawing_number": "DTTN-300-OGS-PLD-001",
        "revision": "A",
        "sheet_number": "1",
        "sheet_total": "1",
        "scale": "1:100",
        "confidentiality": "无",
    }
    if title_block:
        tb.update(title_block)

    revs = list(revisions) if revisions is not None else [
        {
            "rev": "0",
            "date": "2026.09",
            "status": "CFC",
            "qc": "—",
            "description": "方案设计版厂房轴网及屏蔽分区首次发布",
            "approved_by": "—",
        },
        {
            "rev": "A",
            "date": "2026.12",
            "status": "PRE",
            "qc": "—",
            "description": "初设版 1:100 真实物理尺寸投影、3×3衰变箱阵列及双线管廊定型",
            "approved_by": "—",
        },
    ]

    notes = list(general_notes) if general_notes is not None else [
        "本图按 1:100 真实物理毫米比例绘制，图中尺寸除标高以 m 计、面积以 m² 计外，其余均以毫米（mm）计。",
        "一层主地面标高 ±0.000（相当于绝对标高 +12.600 m）；E-3 重屏蔽间降板至 -0.200 m 并设周圈放射性排凝地沟。",
        "外墙及 E-3 独立重屏蔽墙采用 1000 mm 重混凝土屏蔽墙，其余工艺屏蔽隔墙厚 800 mm，气瓶防火隔墙厚 240 mm。",
        "主工艺管廊（PR-01）敷设于 C-01 中央屏蔽走廊上方，分支管道均经防辐射气密穿墙套管进出各屏蔽设备间。",
    ]

    # Grid: ①~⑦ = [6600, 6600, 6600, 6600, 6600, 6000] -> total 39,000 mm
    #       Ⓐ~Ⓓ = [7500, 7500, 8400] -> y = 0, 7500, 15000, 23400 mm
    walls = [
        # Perimeter 1000 mm heavy concrete nuclear shield envelope (full corner overlap -500..39500 / -500..23900)
        WallSpec(wall_id="w_south", x1_mm=-500.0, y1_mm=0.0, x2_mm=39500.0, y2_mm=0.0, thickness_mm=1000.0, kind="shield"),
        WallSpec(wall_id="w_north", x1_mm=-500.0, y1_mm=23400.0, x2_mm=39500.0, y2_mm=23400.0, thickness_mm=1000.0, kind="shield"),
        WallSpec(wall_id="w_west", x1_mm=0.0, y1_mm=-500.0, x2_mm=0.0, y2_mm=23900.0, thickness_mm=1000.0, kind="shield"),
        WallSpec(wall_id="w_east", x1_mm=39000.0, y1_mm=-500.0, x2_mm=39000.0, y2_mm=23900.0, thickness_mm=1000.0, kind="shield"),
        # Central shielded corridor walls: North wall on Axis C (y=15000, 1000 mm heavy shield), South wall at y=11400 (800 mm shield)
        WallSpec(wall_id="w_corr_n_e1", x1_mm=0.0, y1_mm=15000.0, x2_mm=13200.0, y2_mm=15000.0, thickness_mm=900.0, kind="shield"),
        WallSpec(wall_id="w_corr_n_e3", x1_mm=13200.0, y1_mm=15000.0, x2_mm=39000.0, y2_mm=15000.0, thickness_mm=1000.0, kind="shield"),
        WallSpec(wall_id="w_corr_s", x1_mm=0.0, y1_mm=11400.0, x2_mm=39000.0, y2_mm=11400.0, thickness_mm=800.0, kind="shield"),
        # North vertical heavy shield division on Axis ③ (x=13200) between E-1 and E-3
        WallSpec(wall_id="w_div_e1_e3", x1_mm=13200.0, y1_mm=15000.0, x2_mm=13200.0, y2_mm=23400.0, thickness_mm=1000.0, kind="shield"),
        # Radiation labyrinth baffle walls inside E-1 and E-3
        WallSpec(wall_id="w_lab_e1", x1_mm=9200.0, y1_mm=18100.0, x2_mm=13200.0, y2_mm=18100.0, thickness_mm=800.0, kind="shield"),
        WallSpec(wall_id="w_lab_e3_v", x1_mm=16500.0, y1_mm=15000.0, x2_mm=16500.0, y2_mm=19800.0, thickness_mm=900.0, kind="shield"),
        WallSpec(wall_id="w_lab_e3_h", x1_mm=14700.0, y1_mm=19800.0, x2_mm=16950.0, y2_mm=19800.0, thickness_mm=800.0, kind="shield"),
        # South vertical 800 mm shield divisions on Axis ③ (x=13200) and Axis ⑤ (x=26400)
        WallSpec(wall_id="w_div_e2_e4", x1_mm=13200.0, y1_mm=0.0, x2_mm=13200.0, y2_mm=11400.0, thickness_mm=800.0, kind="shield"),
        WallSpec(wall_id="w_div_e4_e5", x1_mm=26400.0, y1_mm=0.0, x2_mm=26400.0, y2_mm=11400.0, thickness_mm=800.0, kind="shield"),
        # 240 mm fire-rated partition wall on Axis ⑥ (x=33000) inside E-5 separating Cold-Box & Bottle Filling
        WallSpec(wall_id="w_part_e5", x1_mm=33000.0, y1_mm=0.0, x2_mm=33000.0, y2_mm=11400.0, thickness_mm=240.0, kind="partition"),
    ]

    doors = [
        # Exterior corridor personnel/equipment airlock doors on West & East ends of C-01 corridor (offset from -500 start)
        DoorSpec(door_id="d_west_corr", wall_id="w_west", center_offset_mm=13500.0, width_mm=1700.0, kind="shield_double", swing_dir=1, code="PM1724"),
        DoorSpec(door_id="d_east_corr", wall_id="w_east", center_offset_mm=13500.0, width_mm=1500.0, kind="fire_double", swing_dir=-1, code="FM1521"),
        # South exterior equipment hoisting door for E-2 compressor room (offset from -500 start)
        DoorSpec(door_id="d_south_e2", wall_id="w_south", center_offset_mm=10500.0, width_mm=2000.0, kind="shield_double", swing_dir=1, code="PM2024"),
        # E-1 & E-3 labyrinth shield doors swing NORTH (+1) into their labyrinth throats, keeping PR-01 rack 100% clear!
        DoorSpec(door_id="d_e1_corr", wall_id="w_corr_n_e1", center_offset_mm=11100.0, width_mm=1400.0, kind="shield_double", swing_dir=1, code="PM1421"),
        DoorSpec(door_id="d_e3_corr", wall_id="w_corr_n_e3", center_offset_mm=1650.0, width_mm=1400.0, kind="shield_double", swing_dir=1, code="PM1422"),
        # E-2, E-4, E-5 shield & fire doors swing SOUTH (-1) into room vestibules, keeping C-01 corridor 100% clear!
        DoorSpec(door_id="d_e2_corr", wall_id="w_corr_s", center_offset_mm=10400.0, width_mm=1500.0, kind="shield_double", swing_dir=-1, code="PM1521"),
        DoorSpec(door_id="d_e4_corr", wall_id="w_corr_s", center_offset_mm=20200.0, width_mm=1500.0, kind="shield_double", swing_dir=-1, code="PM1521"),
        DoorSpec(door_id="d_e5a_corr", wall_id="w_corr_s", center_offset_mm=27900.0, width_mm=1300.0, kind="fire_double", swing_dir=-1, code="FM1321"),
        DoorSpec(door_id="d_e5b_corr", wall_id="w_corr_s", center_offset_mm=37200.0, width_mm=1000.0, kind="fire_single", swing_dir=-1, hinge_side="high", code="FM1021"),
        # Internal 240 mm partition fire door between E-5 cryogenic bay and bottle-filling bay (in lower pedestrian aisle)
        DoorSpec(door_id="d_e5_part", wall_id="w_part_e5", center_offset_mm=2300.0, width_mm=1400.0, kind="fire_double", swing_dir=1, code="FM1421"),
    ]

    trenches = [
        TrenchSpec(
            trench_id="tr_e1",
            points_mm=[(1100.0, 16200.0), (7800.0, 16200.0)],
            width_mm=320.0,
        ),
        TrenchSpec(
            trench_id="tr_e3_ring",
            points_mm=[
                (17600.0, 16200.0),
                (37600.0, 16200.0),
                (37600.0, 22200.0),
                (17600.0, 22200.0),
                (17600.0, 16200.0),
            ],
            width_mm=360.0,
        ),
        TrenchSpec(
            trench_id="tr_south",
            points_mm=[(1400.0, 1300.0), (11800.0, 1300.0)],
            width_mm=320.0,
        ),
    ]

    rooms = [
        RoomSpec(
            room_id="E-1",
            code="E-1",
            name="入口调温与熔融碱洗涤屏蔽间",
            x1_mm=500.0,
            y1_mm=15450.0,
            x2_mm=12700.0,
            y2_mm=22900.0,
            elevation="±0.000",
            area_m2=90.9,
            label_x_mm=10300.0,
            label_y_mm=21800.0,
        ),
        RoomSpec(
            room_id="E-2",
            code="E-2",
            name="滞留盘管与膜压机间",
            x1_mm=500.0,
            y1_mm=500.0,
            x2_mm=12800.0,
            y2_mm=11000.0,
            elevation="±0.000",
            area_m2=129.2,
            label_x_mm=6600.0,
            label_y_mm=1800.0,
        ),
        RoomSpec(
            room_id="E-3",
            code="E-3",
            name="加压衰变箱独立重屏蔽间",
            x1_mm=13700.0,
            y1_mm=15500.0,
            x2_mm=38500.0,
            y2_mm=22900.0,
            elevation="-0.200",
            area_m2=183.5,
            label_x_mm=34200.0,
            label_y_mm=21600.0,
        ),
        RoomSpec(
            room_id="E-4",
            code="E-4",
            name="碘与活性炭延迟吸附间",
            x1_mm=13600.0,
            y1_mm=500.0,
            x2_mm=26000.0,
            y2_mm=11000.0,
            elevation="±0.000",
            area_m2=130.2,
            label_x_mm=19800.0,
            label_y_mm=1800.0,
        ),
        RoomSpec(
            room_id="E-5",
            code="E-5",
            name="氪-85低温精馏与除氚装瓶间",
            x1_mm=26800.0,
            y1_mm=500.0,
            x2_mm=38500.0,
            y2_mm=11000.0,
            elevation="±0.000",
            area_m2=122.8,
            label_x_mm=30200.0,
            label_y_mm=1800.0,
        ),
        RoomSpec(
            room_id="C-01",
            code="C-01",
            name="中央屏蔽检修走廊",
            x1_mm=500.0,
            y1_mm=11800.0,
            x2_mm=38500.0,
            y2_mm=14550.0,
            elevation="±0.000",
            area_m2=104.5,
            label_x_mm=6500.0,
            label_y_mm=12450.0,
            is_corridor=True,
        ),
    ]

    equipment_items = [
        # ---- E-1: Scrubbing, Particle Filtration & H2O/O2 Traps ---- #
        EquipmentItemSpec(
            item_id="e1_scrubber",
            room_id="E-1",
            tag="10KPL10BB001",
            name="熔融碱洗涤塔",
            shape="vertical_cylinder",
            center_x_mm=2400.0,
            center_y_mm=20400.0,
            diameter_mm=1700.0,
            min_clearance_mm=600.0,
            locate_to_x_axis=0,
            locate_to_y_axis=3,
            locate_offset_mm=750.0,
            leader_dx_mm=950.0,
            leader_dy_mm=-1150.0,
        ),
        EquipmentItemSpec(
            item_id="e1_filters",
            room_id="E-1",
            tag="10KPL10AT001A/B",
            name="高效颗粒过滤器",
            shape="vertical_cylinder",
            center_x_mm=5800.0,
            center_y_mm=20900.0,
            diameter_mm=900.0,
            rows=1,
            cols=2,
            pitch_x_mm=1600.0,
            standby_note="1用1备",
            min_clearance_mm=550.0,
            leader_dx_mm=850.0,
            leader_dy_mm=-950.0,
        ),
        EquipmentItemSpec(
            item_id="e1_o2_traps",
            room_id="E-1",
            tag="10KPL10AT002A/B",
            name="水氧深度捕集床",
            shape="vertical_cylinder",
            center_x_mm=4800.0,
            center_y_mm=17400.0,
            diameter_mm=1150.0,
            rows=1,
            cols=2,
            pitch_x_mm=2100.0,
            standby_note="1用1备",
            min_clearance_mm=600.0,
            leader_dx_mm=900.0,
            leader_dy_mm=850.0,
        ),
        # ---- E-2: Retention Coil, Buffer Tank & 1用1备 Membrane Compressors ---- #
        EquipmentItemSpec(
            item_id="e2_coil",
            room_id="E-2",
            tag="10KPL10AC002",
            name="短核素滞留盘管撬块",
            shape="retention_coil",
            center_x_mm=3300.0,
            center_y_mm=9100.0,
            length_mm=3400.0,
            width_mm=1500.0,
            min_clearance_mm=650.0,
            locate_to_x_axis=0,
            locate_offset_mm=650.0,
            leader_dx_mm=850.0,
            leader_dy_mm=-850.0,
        ),
        EquipmentItemSpec(
            item_id="e2_buffer",
            room_id="E-2",
            tag="10KPL10BB002",
            name="压缩前稳压缓冲罐",
            shape="horizontal_vessel",
            center_x_mm=3300.0,
            center_y_mm=5000.0,
            length_mm=3100.0,
            width_mm=1300.0,
            min_clearance_mm=650.0,
            leader_dx_mm=850.0,
            leader_dy_mm=-850.0,
        ),
        EquipmentItemSpec(
            item_id="e2_compressors",
            room_id="E-2",
            tag="10KPL10AN001A/B",
            name="无油膜式压缩机组",
            shape="compressor_skid",
            center_x_mm=9800.0,
            center_y_mm=7100.0,
            length_mm=2800.0,
            width_mm=1250.0,
            rows=2,
            cols=1,
            pitch_y_mm=2600.0,
            standby_note="1用1备",
            min_clearance_mm=800.0,
            locate_to_x_axis=2,
            locate_offset_mm=550.0,
            leader_dx_mm=650.0,
            leader_dy_mm=-750.0,
        ),
        # ---- E-3: 3×3 = 9 Pressurized Decay Tanks Heavy Shield Vault ---- #
        EquipmentItemSpec(
            item_id="e3_decay_array",
            room_id="E-3",
            tag="10KPL10CM003",
            name="加压衰变储罐组 (3×3=9台)",
            shape="vertical_cylinder",
            center_x_mm=24800.0,
            center_y_mm=19350.0,
            diameter_mm=1500.0,
            rows=3,
            cols=3,
            pitch_x_mm=3100.0,
            pitch_y_mm=2050.0,
            min_clearance_mm=500.0,
            manifold_header_y_mm=16450.0,
            manifold_connect_x_mm=19400.0,
            locate_to_x_axis=3,
            locate_to_y_axis=3,
            locate_offset_mm=550.0,
            leader_dx_mm=1100.0,
            leader_dy_mm=-1100.0,
        ),
        # ---- E-4: 1用1备 Silver-Zeolite Iodine Beds & 2用1备 Charcoal Delay Beds ---- #
        EquipmentItemSpec(
            item_id="e4_iodine_beds",
            room_id="E-4",
            tag="10KPL20AT001A/B",
            name="银沸石除碘吸附床",
            shape="vertical_cylinder",
            center_x_mm=16400.0,
            center_y_mm=9100.0,
            diameter_mm=1200.0,
            rows=1,
            cols=2,
            pitch_x_mm=2200.0,
            standby_note="1用1备",
            min_clearance_mm=600.0,
            locate_to_x_axis=2,
            locate_offset_mm=600.0,
            leader_dx_mm=750.0,
            leader_dy_mm=-800.0,
        ),
        EquipmentItemSpec(
            item_id="e4_regen_skid",
            room_id="E-4",
            tag="10KPL20AC001",
            name="再生加热与吹扫撬块",
            shape="adsorption_skid",
            center_x_mm=16400.0,
            center_y_mm=4400.0,
            length_mm=2500.0,
            width_mm=1150.0,
            min_clearance_mm=600.0,
            leader_dx_mm=700.0,
            leader_dy_mm=800.0,
        ),
        EquipmentItemSpec(
            item_id="e4_charcoal_beds",
            room_id="E-4",
            tag="10KPL20AT002A/B/C",
            name="活性炭动态延迟吸附床",
            shape="vertical_cylinder",
            center_x_mm=23400.0,
            center_y_mm=6900.0,
            diameter_mm=1350.0,
            rows=3,
            cols=1,
            pitch_y_mm=2350.0,
            standby_note="2用1备",
            min_clearance_mm=650.0,
            leader_dx_mm=-750.0,
            leader_dy_mm=-850.0,
        ),
        # ---- E-5: Kr-85 Cryogenic Cold Box, 1用1备 Detritiation & Kr-85 Bottle Rack ---- #
        EquipmentItemSpec(
            item_id="e5_cold_box",
            room_id="E-5",
            tag="10KPL30CB001",
            name="氪-85低温精馏冷箱 (-165°C)",
            shape="cold_box",
            center_x_mm=30000.0,
            center_y_mm=7900.0,
            length_mm=2900.0,
            width_mm=1850.0,
            min_clearance_mm=650.0,
            leader_dx_mm=700.0,
            leader_dy_mm=800.0,
        ),
        EquipmentItemSpec(
            item_id="e5_detrit_skids",
            room_id="E-5",
            tag="10KPL30CT001A/B",
            name="除氚催化氧化及分子筛撬块",
            shape="adsorption_skid",
            center_x_mm=29700.0,
            center_y_mm=4400.0,
            length_mm=1900.0,
            width_mm=1050.0,
            rows=1,
            cols=2,
            pitch_x_mm=2500.0,
            standby_note="1用1备",
            min_clearance_mm=600.0,
            leader_dx_mm=700.0,
            leader_dy_mm=-750.0,
        ),
        EquipmentItemSpec(
            item_id="e5_bottle_rack",
            room_id="E-5",
            tag="10KPL30CM010",
            name="氪-85高压充装汇流排及钢瓶组",
            shape="bottle_rack",
            center_x_mm=35900.0,
            center_y_mm=7900.0,
            length_mm=2500.0,
            width_mm=1200.0,
            min_clearance_mm=650.0,
            leader_dx_mm=650.0,
            leader_dy_mm=800.0,
        ),
    ]

    pipe_racks = [
        PipeRackSpec(
            rack_id="PR-01",
            label="双线主工艺管廊 PR-01（双层套管 E-1 / 电伴热 H1）",
            points_mm=[(1500.0, 13750.0), (37600.0, 13750.0)],
            width_mm=700.0,
            flow_direction="forward",
        )
    ]

    wall_sleeves = [
        WallSleeveSpec(
            sleeve_id="ws_e1_out",
            code="WS-01",
            location_label="Ⓒ轴 E-1南屏蔽墙",
            wall_id="w_corr_n_e1",
            offset_mm=4800.0,
            diameter_mm=380.0,
            label="穿墙套管",
            branch_points_mm=[(4800.0, 16800.0), (4800.0, 14100.0)],
        ),
        WallSleeveSpec(
            sleeve_id="ws_e2_in",
            code="WS-02",
            location_label="走廊南 E-2北屏蔽墙",
            wall_id="w_corr_s",
            offset_mm=3300.0,
            diameter_mm=380.0,
            branch_points_mm=[(3300.0, 13400.0), (3300.0, 9850.0)],
        ),
        WallSleeveSpec(
            sleeve_id="ws_e2_out",
            code="WS-03",
            location_label="走廊南 E-2出气屏蔽墙",
            wall_id="w_corr_s",
            offset_mm=8200.0,
            diameter_mm=380.0,
            branch_points_mm=[(8400.0, 8400.0), (8200.0, 8400.0), (8200.0, 13400.0)],
        ),
        WallSleeveSpec(
            sleeve_id="ws_e3_in",
            code="WS-04",
            location_label="Ⓒ轴 E-3重屏蔽墙进气",
            wall_id="w_corr_n_e3",
            offset_mm=6200.0,
            diameter_mm=420.0,
            label="穿墙套管",
            branch_points_mm=[(19400.0, 14100.0), (19400.0, 16450.0)],
        ),
        WallSleeveSpec(
            sleeve_id="ws_e3_out",
            code="WS-05",
            location_label="Ⓒ轴 E-3重屏蔽墙出气",
            wall_id="w_corr_n_e3",
            offset_mm=14700.0,
            diameter_mm=420.0,
            branch_points_mm=[(27900.0, 16450.0), (27900.0, 14100.0)],
        ),
        WallSleeveSpec(
            sleeve_id="ws_e4_in",
            code="WS-06",
            location_label="走廊南 E-4北屏蔽墙",
            wall_id="w_corr_s",
            offset_mm=16400.0,
            diameter_mm=380.0,
            branch_points_mm=[(16400.0, 13400.0), (16400.0, 9700.0)],
        ),
        WallSleeveSpec(
            sleeve_id="ws_e4_out",
            code="WS-07",
            location_label="走廊南 E-4出气屏蔽墙",
            wall_id="w_corr_s",
            offset_mm=23400.0,
            diameter_mm=380.0,
            branch_points_mm=[(23400.0, 9925.0), (23400.0, 13400.0)],
        ),
        WallSleeveSpec(
            sleeve_id="ws_e5_in",
            code="WS-08",
            location_label="走廊南 E-5北屏蔽墙",
            wall_id="w_corr_s",
            offset_mm=30000.0,
            diameter_mm=380.0,
            branch_points_mm=[(30000.0, 13400.0), (30000.0, 8825.0)],
        ),
        WallSleeveSpec(
            sleeve_id="ws_e5_kr",
            code="WS-09",
            location_label="⑥轴气瓶间耐火隔墙",
            wall_id="w_part_e5",
            offset_mm=7900.0,
            diameter_mm=300.0,
            branch_points_mm=[(31450.0, 7900.0), (34650.0, 7900.0)],
        ),
        WallSleeveSpec(
            sleeve_id="ws_e5_out",
            code="WS-10",
            location_label="⑥轴尾气出气隔墙",
            wall_id="w_part_e5",
            offset_mm=4400.0,
            diameter_mm=320.0,
            branch_points_mm=[(31900.0, 4400.0), (38500.0, 4400.0)],
        ),
    ]

    boundary_penetrations = [
        BoundaryPenetrationSpec(
            penetration_id="b_in_reactor",
            code="N-01",
            side="west",
            coord_mm=20400.0,
            direction="in",
            line_tag="DN50-OGS-001 (E-1/H1)",
            destination="来自堆本体覆盖气总管",
            connect_to_mm=(1550.0, 20400.0),
        ),
        BoundaryPenetrationSpec(
            penetration_id="b_out_he_recycle",
            code="N-02",
            side="east",
            coord_mm=13750.0,
            direction="out",
            line_tag="DN40-OGS-018",
            destination="洁净氦载气回一回路",
            connect_to_mm=(37600.0, 13750.0),
        ),
        BoundaryPenetrationSpec(
            penetration_id="b_out_stack",
            code="N-03",
            side="east",
            coord_mm=4400.0,
            direction="out",
            line_tag="DN50-OGS-022",
            destination="达标尾气去监测烟囱",
            connect_to_mm=(38500.0, 4400.0),
        ),
    ]

    return PlantLayoutSpec(
        drawing_name=drawing_name,
        plan_subtitle="一层工艺设备平面布置图",
        paper_size=paper_size,
        scale_denominator=100,
        x_bay_spacings_mm=[6600.0, 6600.0, 6600.0, 6600.0, 6600.0, 6000.0],
        y_bay_spacings_mm=[7500.0, 7500.0, 8400.0],
        column_size_mm=(600.0, 600.0),
        exterior_wall_thickness_mm=1000.0,
        walls=walls,
        doors=doors,
        trenches=trenches,
        rooms=rooms,
        equipment_items=equipment_items,
        pipe_racks=pipe_racks,
        wall_sleeves=wall_sleeves,
        boundary_penetrations=boundary_penetrations,
        show_sidebar_schedule=True,
        title_block=tb,
        revisions=revs,
        general_notes=notes,
        document_id=document_id,
    )


__all__ = [
    "ARCH_AXIS_LETTERS",
    "BoundaryPenetrationSpec",
    "ColumnOverrideSpec",
    "DoorSpec",
    "EquipmentItemSpec",
    "PipeRackSpec",
    "PlantLayoutIssue",
    "PlantLayoutSpec",
    "PlantLayoutValidationReport",
    "RoomSpec",
    "TrenchSpec",
    "WallSleeveSpec",
    "WallSpec",
    "build_dttn_offgas_plant_layout_spec",
    "compose_dttn_plant_layout_sheet",
    "validate_plant_layout",
]
