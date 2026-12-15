"""M7-2 phase 2B step 3: real symbol geometry, orthogonal routing and annotation placement.

Step 2 placed nodes from the engine's own rules and said so. This step replaces those assumed
sizes with the frozen symbol geometry and then has to live with the consequences: a drawing whose
ranks were spaced for a 120x80 placeholder may not survive a 90x140 vessel in the same lane.

Three things happen here, in the order the contract fixes:

1. **Materialize.** Every node is bound to a frozen symbol fact, its instance size becomes the
   symbol's intrinsic size, and the step-2 placement is *re-validated*. If the real sizes still
   fit, the step-2 solution stands -- it was a correct initial solution, not a draft to discard.
   If they do not, the placement is recomputed deterministically from the real sizes, and the
   result is verified against the separately named materialized clearance policy. A reflow that
   still fails is a hard failure, because the alternative is a drawing that looks finished and
   overlaps itself.
2. **Bind, then route.** Endpoint bindings are resolved first (see ``m7_endpoint_binding``) and
   the router consumes bindings, never ports. Every semantic connection produces exactly one
   route; a route may add waypoints and may not add or remove a connection. A route never crosses
   the bounds of a node it does not serve, and a connection that cannot be routed orthogonally is
   a hard diagnostic -- drawing a straight line through equipment is not a fallback, it is the
   defect the rule exists to prevent.
3. **Annotate.** Labels try below, side and above slots in a fixed order, with connection
   diameters included in the same collision checks. The extent comes from ``annotation_layout``:
   no browser metrics, no installed fonts, no environment dependence, so the machine the layout
   ran on does not leak into the drawing's identity.

Everything here is a pure function of the plan, the frozen snapshot and the declared rules. No
clock, no service, no registry lookup after the snapshot was taken.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from .annotation_layout import (
    ANNOTATION_LABEL_MAX_WIDTH,
    text_bounds,
    wrap_annotation_lines,
)
from .auto_layout_semantic import (
    STEP_2,
    STEP_3,
    SemanticLayoutPlan,
    SemanticTopologyIngressError,
    SpacingPolicy,
    _quantize,
    system_rank_lanes,
)
from .diagram_quality import definition_port_side
from .layout_bands import apply_layout_bands
from .m7_endpoint_binding import binding_index, resolve_endpoint_bindings
from .m7_layout_contract import LAYOUT_COORDINATE_DECIMALS, ROUTING_IS_ORTHOGONAL_ONLY
from .m7_symbol_geometry import (
    SymbolGeometryFact,
    SymbolGeometrySnapshot,
    require_node_symbol,
)
from .models import Point, TextElement

#: Declared engine numbers, all under ``LAYOUT_RULES_VERSION``. Changing any of them is a rules
#: change and must bump that version -- which is why none of them is a hidden default in a
#: function body.
#:
#: The catalogue's nominal size is used as the instance size in v1. Scaling an instance away from
#: its intrinsic size is a real feature with real typography consequences, and inventing a scale
#: factor now would put a number nobody chose into every drawing.
INSTANCE_SCALE_FACTOR = 1.0
#: How far a route leaves a port before it is allowed to turn.
ROUTE_STUB_LENGTH = 24.0
#: Where a label sits relative to the node it belongs to.
ANNOTATION_LABEL_GAP = 10.0
#: The space kept between two labels that would otherwise touch, and the font size of a label.
ANNOTATION_CLEARANCE = 6.0
ANNOTATION_FONT_SIZE = 12.0
#: De-confliction is bounded: a label that cannot find room within this many pushes is a
#: diagnostic, not a loop that runs until the request times out.
ANNOTATION_PLACEMENT_ATTEMPTS = 32
#: A short opposing-port mismatch is repaired by moving the less-connected node, not by
#: manufacturing a sub-grid jog. Larger offsets remain intentional routing geometry.
PORT_ALIGNMENT_MAX_DELTA = 96.0
#: Parallel corridor track-offset pitch and minimum clear parallel spacing (16-24 px).
PARALLEL_TRACK_OFFSET_STEP = 20.0
MIN_PARALLEL_TRACK_CLEARANCE = 16.0
COLLINEAR_ROUTE_TOLERANCE = 1e-3


class StepThreeError(SemanticTopologyIngressError):
    """A step-3 refusal that is not specific to ports or symbol geometry."""

    code = "step_three_error"


class PlacementReflowFailedError(StepThreeError):
    """Real geometry broke the placement, and the deterministic reflow could not repair it."""

    code = "placement_reflow_failed"


class UnknownClearanceClassError(StepThreeError):
    """A density class with no materialized clearance. Hard failure, never a fallback."""

    code = "unknown_clearance_class"


class UnroutableEdgeError(StepThreeError):
    """A connection that cannot be routed orthogonally without crossing protected node bounds."""

    code = "no_orthogonal_route"


class AnnotationPlacementError(StepThreeError):
    """A label that could not be placed clear of the nodes and labels already there."""

    code = "annotation_placement_failed"


@dataclass(frozen=True)
class MaterializedClearance:
    """The clearance a *materialized* placement must keep, keyed by the density class.

    Deliberately not the spacing policy. ``rank_gap`` spaces *origins* on the step-2 lattice;
    this separates the real symbol bounds the drawing now has. A 120-wide node on a 150 origin
    spacing has a clearance of 30, and that violates neither rule -- which is exactly why the
    two rules are named separately instead of one of them borrowing the other's vocabulary.
    """

    minimum_node_clearance: float
    minimum_system_clearance: float

    def to_projection(self) -> dict[str, float]:
        return {
            "minimum_node_clearance": self.minimum_node_clearance,
            "minimum_system_clearance": self.minimum_system_clearance,
        }


#: The numbers the clearance policy maps a density class to. Like the spacing policy, they are
#: engine facts under ``LAYOUT_RULES_VERSION``: a change here is a layout-rules change, not a
#: separate version axis (§13).
MATERIALIZED_CLEARANCE_POLICY: tuple[tuple[str, MaterializedClearance], ...] = (
    (
        "compact",
        MaterializedClearance(minimum_node_clearance=30.0, minimum_system_clearance=60.0),
    ),
    (
        "comfortable",
        MaterializedClearance(minimum_node_clearance=50.0, minimum_system_clearance=100.0),
    ),
)


def materialized_clearance(density: str) -> MaterializedClearance:
    """The clearance policy a density class names. An unknown class is a failure, not a default."""

    for name, clearance in MATERIALIZED_CLEARANCE_POLICY:
        if name == density:
            return clearance
    raise UnknownClearanceClassError(
        f"no materialized clearance is declared for density {density!r}: defaulting would choose "
        "a separation nobody asked for"
    )


@dataclass(frozen=True)
class _PlanNode:
    """The three facts step 3 needs about a node, without holding the whole topology."""

    kind: str
    engineering_id: str
    symbol_key: str


@dataclass(frozen=True)
class Rect:
    """An axis-aligned box. ``touches`` is deliberately strict: sharing an edge is not crossing."""

    x: float
    y: float
    width: float
    height: float

    @property
    def right(self) -> float:
        return self.x + self.width

    @property
    def bottom(self) -> float:
        return self.y + self.height

    def contains_point(self, point: tuple[float, float]) -> bool:
        return self.x <= point[0] <= self.right and self.y <= point[1] <= self.bottom

    def crosses(self, other: Rect) -> bool:
        return (
            min(self.right, other.right) - max(self.x, other.x) > 1e-9
            and min(self.bottom, other.bottom) - max(self.y, other.y) > 1e-9
        )

    def expanded(self, margin: float) -> Rect:
        return Rect(self.x - margin, self.y - margin, self.width + margin * 2, self.height + margin * 2)


def _rects_from_rows(rows: Iterable[dict[str, Any]]) -> dict[str, Rect]:
    return {
        row["engineering_id"]: Rect(row["x"], row["y"], row["width"], row["height"])
        for row in rows
    }


def _axis_aligned(points: Sequence[tuple[float, float]]) -> bool:
    for start, end in zip(points, points[1:], strict=False):
        if abs(start[0] - end[0]) > 1e-9 and abs(start[1] - end[1]) > 1e-9:
            return False
    return True


def _segment_crosses_rect(
    start: tuple[float, float], end: tuple[float, float], rect: Rect
) -> bool:
    """Whether an axis-aligned segment passes through a rectangle's interior."""

    if abs(start[1] - end[1]) <= 1e-9:  # horizontal
        y = start[1]
        if not (rect.y + 1e-9 < y < rect.bottom - 1e-9):
            return False
        low, high = sorted((start[0], end[0]))
        return min(high, rect.right) - max(low, rect.x) > 1e-9
    if abs(start[0] - end[0]) <= 1e-9:  # vertical
        x = start[0]
        if not (rect.x + 1e-9 < x < rect.right - 1e-9):
            return False
        low, high = sorted((start[1], end[1]))
        return min(high, rect.bottom) - max(low, rect.y) > 1e-9
    return False  # non-orthogonal segments are refused before they are tested


def _simplify(points: Sequence[tuple[float, float]]) -> tuple[tuple[float, float], ...]:
    """Drop duplicate and collinear points, so two equal routes are equal point for point."""

    unique: list[tuple[float, float]] = []
    for point in points:
        quantized = (_quantize(point[0]), _quantize(point[1]))
        if not unique or unique[-1] != quantized:
            unique.append(quantized)
    simplified: list[tuple[float, float]] = []
    for index, point in enumerate(unique):
        if index in (0, len(unique) - 1):
            simplified.append(point)
            continue
        previous, following = unique[index - 1], unique[index + 1]
        same_x = previous[0] == point[0] == following[0]
        same_y = previous[1] == point[1] == following[1]
        if not (same_x or same_y):
            simplified.append(point)
    return tuple(simplified)


def _placement_decomposition(plan: SemanticLayoutPlan) -> dict[str, tuple[int, int, str]]:
    """``node_id -> (rank, lane, system_id)`` for every node the plan places."""

    system_of = {
        node_id: system_id
        for system_id, node_ids in plan.node_ids_by_system
        for node_id in node_ids
    }
    rows: dict[str, tuple[int, int, str]] = {}
    for node_id, _kind in plan.node_kinds:
        system_id = system_of.get(node_id, "")
        rows[node_id] = (0, 0, system_id)
    for system_id, node_ids in plan.node_ids_by_system:
        intra = tuple(
            (source, target)
            for source, target in plan.flow_edges
            if system_of.get(source) == system_id and system_of.get(target) == system_id
        )
        for node_id, rank, lane in system_rank_lanes(tuple(node_ids), intra):
            rows[node_id] = (rank, lane, system_id)
    return rows


def overlap_problems(rows: Sequence[dict[str, Any]]) -> list[str]:
    """Whether two nodes now share space -- the failure real geometry can introduce.

    Step 2 spaced origins by the density policy for *assumed* sizes, and that separation is
    inherited here rather than re-derived: re-checking it with the real sizes would report a
    shortfall on every drawing, since origin spacing and clear spacing are different quantities.
    What real geometry genuinely adds is the possibility that two nodes now overlap, and that is
    what this answers.
    """

    rects = _rects_from_rows(rows)
    if len(rects) < 2:
        return []
    ordered = sorted(rects.items(), key=lambda item: (item[1].x, item[0]))
    hit_pairs: list[tuple[str, str]] = []
    n = len(ordered)
    for index in range(n):
        first_id, first_rect = ordered[index]
        first_right = first_rect.right
        for j in range(index + 1, n):
            second_id, second_rect = ordered[j]
            if second_rect.x >= first_right - 1e-9:
                break
            if first_rect.crosses(second_rect):
                pair = (first_id, second_id) if first_id < second_id else (second_id, first_id)
                hit_pairs.append(pair)
    hit_pairs.sort()
    return [f"nodes {first!r} and {second!r} overlap" for first, second in hit_pairs]


def _axis_gap(first: Rect, second: Rect, axis: str) -> float:
    """The signed gap between two boxes along one axis (negative when they overlap on it)."""

    if axis == "x":
        return max(first.x, second.x) - min(first.right, second.right)
    return max(first.y, second.y) - min(first.bottom, second.bottom)


def _envelope(boxes: Sequence[Rect]) -> Rect:
    x = min(box.x for box in boxes)
    y = min(box.y for box in boxes)
    return Rect(
        x,
        y,
        max(box.right for box in boxes) - x,
        max(box.bottom for box in boxes) - y,
    )


def placement_problems(
    rows: Sequence[dict[str, Any]],
    plan: SemanticLayoutPlan,
    clearance: MaterializedClearance | None = None,
) -> list[str]:
    """The full check: no overlap, and the *materialized clearance* between neighbours.

    Used to verify a *reflowed* placement. The rule is the separately named clearance policy --
    `minimum_node_clearance` / `minimum_system_clearance` -- and not the density class's
    `rank_gap` / `node_gap`: those space origins on the step-2 lattice, and asking for them here
    would redefine a rule this project has already signed off on. A placement that has not been
    reflowed is only required not to overlap, because that is the question real geometry asks of
    an inherited solution.
    """

    problems = overlap_problems(rows)
    policy = clearance if clearance is not None else materialized_clearance(plan.intent.density)
    rects = _rects_from_rows(rows)
    ids = sorted(rects)
    decomposition = _placement_decomposition(plan)
    horizontal = plan.intent.primary_flow_direction == "left_to_right"
    for index, first in enumerate(ids):
        for second in ids[index + 1 :]:
            first_rank, first_lane, first_system = decomposition[first]
            second_rank, second_lane, second_system = decomposition[second]
            if first_system != second_system:
                continue
            a, b = rects[first], rects[second]
            if first_lane == second_lane and abs(first_rank - second_rank) == 1:
                gap = _axis_gap(a, b, "x" if horizontal else "y")
                if gap < policy.minimum_node_clearance - 1e-9:
                    problems.append(
                        f"rank clearance between {first!r} and {second!r} is {gap:g}, below the "
                        f"materialized node clearance {policy.minimum_node_clearance:g}"
                    )
            if first_rank == second_rank and abs(first_lane - second_lane) == 1:
                gap = _axis_gap(a, b, "y" if horizontal else "x")
                if gap < policy.minimum_node_clearance - 1e-9:
                    problems.append(
                        f"lane clearance between {first!r} and {second!r} is {gap:g}, below the "
                        f"materialized node clearance {policy.minimum_node_clearance:g}"
                    )

    # Different systems are separated by the grouping class: `flat` chains them along the flow
    # axis, a grouped layout stacks them across it. Whichever axis does the separating is the one
    # the system clearance is measured on -- measuring the other would compare two boxes that are
    # deliberately side by side.
    boxes_by_system: dict[str, list[Rect]] = {}
    for node_id, box in rects.items():
        boxes_by_system.setdefault(decomposition[node_id][2], []).append(box)
    if len(boxes_by_system) > 1:
        axis = "x" if (plan.intent.grouping == "flat") == horizontal else "y"
        envelopes = {name: _envelope(boxes) for name, boxes in boxes_by_system.items()}
        names = sorted(envelopes)
        for index, first in enumerate(names):
            for second in names[index + 1 :]:
                gap = _axis_gap(envelopes[first], envelopes[second], axis)
                if gap < policy.minimum_system_clearance - 1e-9:
                    problems.append(
                        f"system clearance between {first!r} and {second!r} is {gap:g}, below the "
                        f"materialized system clearance {policy.minimum_system_clearance:g}"
                    )
    return problems


def _real_sizes(
    plan: SemanticLayoutPlan, snapshot: SymbolGeometrySnapshot
) -> tuple[dict[str, Rect], dict[str, SymbolGeometryFact]]:
    """The instance size of every placed node, from its frozen symbol geometry."""

    facts: dict[str, SymbolGeometryFact] = {}
    sizes: dict[str, Rect] = {}
    placed_by_id = {row["engineering_id"]: row for row in plan.placement}
    for node_id, kind in plan.node_kinds:
        node = plan_node(plan, node_id, kind)
        fact = require_node_symbol(node, snapshot)
        facts[node_id] = fact
        placed = placed_by_id[node_id]
        sizes[node_id] = Rect(
            placed["x"],
            placed["y"],
            _quantize(fact.intrinsic_width * INSTANCE_SCALE_FACTOR),
            _quantize(fact.intrinsic_height * INSTANCE_SCALE_FACTOR),
        )
    return sizes, facts


def _place_with_real_sizes(
    plan: SemanticLayoutPlan, sizes: Mapping[str, Rect], policy: SpacingPolicy
) -> list[dict[str, Any]]:
    """Step 2's algorithm, asked to leave room for the sizes the symbols really have.

    A rank is as wide as its widest node and a lane as tall as its tallest, so the declared gaps
    are gaps between *nodes* rather than between origins. That is the whole difference between
    the initial solution and the reflow, and it is why the reflow is a recomputation rather than
    a nudge.
    """

    kinds = dict(plan.node_kinds)
    system_of = {
        node_id: system_id
        for system_id, node_ids in plan.node_ids_by_system
        for node_id in node_ids
    }
    horizontal = plan.intent.primary_flow_direction == "left_to_right"
    honoured_grouping = plan.intent.grouping

    rows: list[dict[str, Any]] = []
    cursor = 0.0
    for system_id in plan.systems_in_reading_order:
        node_ids = next(
            (nodes for candidate, nodes in plan.node_ids_by_system if candidate == system_id),
            (),
        )
        if not node_ids:
            continue
        intra = tuple(
            (source, target)
            for source, target in plan.flow_edges
            if system_of.get(source) == system_id and system_of.get(target) == system_id
        )
        decomposition = system_rank_lanes(tuple(node_ids), intra)
        rank_flow: dict[int, float] = {}
        lane_cross: dict[int, float] = {}
        flow_cursor = 0.0
        per_rank: dict[int, float] = {}
        for node_id, rank, _lane in decomposition:
            flow_extent = sizes[node_id].width if horizontal else sizes[node_id].height
            per_rank[rank] = max(per_rank.get(rank, 0.0), flow_extent)
        for rank in sorted(per_rank):
            rank_flow[rank] = _quantize(flow_cursor)
            flow_cursor += per_rank[rank] + policy.rank_gap
        per_lane: dict[int, float] = {}
        for node_id, _rank, lane in decomposition:
            cross_extent = sizes[node_id].height if horizontal else sizes[node_id].width
            per_lane[lane] = max(per_lane.get(lane, 0.0), cross_extent)
        cross_cursor = 0.0
        for lane in sorted(per_lane):
            lane_cross[lane] = _quantize(cross_cursor)
            cross_cursor += per_lane[lane] + policy.node_gap
        system_flow_extent = flow_cursor - policy.rank_gap if per_rank else 0.0
        system_cross_extent = cross_cursor - policy.node_gap if per_lane else 0.0
        if honoured_grouping == "flat":
            block_flow, block_cross = cursor, 0.0
            advance = system_flow_extent + policy.component_gap
        else:
            block_flow, block_cross = 0.0, cursor
            advance = system_cross_extent + policy.system_gap
        for node_id, rank, lane in decomposition:
            flow = block_flow + rank_flow[rank]
            cross = block_cross + lane_cross[lane]
            x, y = (flow, cross) if horizontal else (cross, flow)
            size = sizes[node_id]
            rows.append(
                {
                    "placement_kind": kinds[node_id],
                    "engineering_id": node_id,
                    "x": _quantize(x),
                    "y": _quantize(y),
                    "width": size.width,
                    "height": size.height,
                }
            )
        cursor += advance
    rows.sort(key=lambda row: (row["placement_kind"], row["engineering_id"]))
    return rows


def _with_real_sizes(
    rows: Sequence[dict[str, Any]], sizes: Mapping[str, Rect]
) -> list[dict[str, Any]]:
    """The step-2 coordinates, carrying the real sizes: what the initial solution actually is."""

    resized: list[dict[str, Any]] = []
    for row in rows:
        size = sizes[row["engineering_id"]]
        resized.append(
            {
                "placement_kind": row["placement_kind"],
                "engineering_id": row["engineering_id"],
                "x": row["x"],
                "y": row["y"],
                "width": size.width,
                "height": size.height,
            }
        )
    return resized


def materialize_semantic_layout(
    plan: SemanticLayoutPlan,
    snapshot: SymbolGeometrySnapshot,
    port_selectors: dict[tuple[str, str], str] | None = None,
) -> SemanticLayoutPlan:
    """Step 3a: bind every node to frozen geometry, then keep or reflow the placement.

    The step-2 result is treated as an initial solution rather than a frame the real sizes must
    fit into: it is kept whenever the real sizes still do not overlap, and recomputed when they
    do. Either way the result is verified -- an inherited placement against overlap, a reflowed
    one against the materialized clearance policy -- and ``placement_reflowed`` records which of
    the two happened, because a drawing that moved silently is a drawing nobody can explain.
    """

    if plan.produced_at_step != STEP_2:
        raise StepThreeError(
            f"step 3 materializes the step-2 plan, not one produced at {plan.produced_at_step!r}: "
            "materializing an unplaced plan would place it while claiming to refine a placement"
        )
    policy = plan.spacing
    if policy is None:
        raise StepThreeError("the step-2 plan carries no spacing policy, so nothing can be checked")

    sizes, _facts = _real_sizes(plan, snapshot)
    initial = _with_real_sizes(plan.placement, sizes)
    problems = overlap_problems(initial)
    reflowed = False
    if problems:
        reflowed = True
        rows = _place_with_real_sizes(plan, sizes, policy)
        remaining = placement_problems(rows, plan, materialized_clearance(plan.intent.density))
        if remaining:
            raise PlacementReflowFailedError(
                "the deterministic reflow still leaves the drawing invalid: "
                + "; ".join(remaining)
            )
    else:
        rows = initial

    for row in rows:
        if row["width"] <= 0 or row["height"] <= 0:
            raise PlacementReflowFailedError(
                f"node {row['engineering_id']!r} materialized a non-positive size "
                f"({row['width']}, {row['height']}): a node with no area cannot be drawn"
            )
        for coordinate in (row["x"], row["y"], row["width"], row["height"]):
            if coordinate != coordinate or coordinate in (float("inf"), float("-inf")):
                raise PlacementReflowFailedError(
                    f"node {row['engineering_id']!r} materialized a non-finite coordinate"
                )
            if round(coordinate, LAYOUT_COORDINATE_DECIMALS) != coordinate:
                raise PlacementReflowFailedError(
                    f"node {row['engineering_id']!r} carries {coordinate!r}, which is finer than "
                    "the declared coordinate quantum"
                )

    nodes = tuple(plan_node(plan, node_id, kind) for node_id, kind in plan.node_kinds)
    bindings = resolve_endpoint_bindings(
        connections=plan.connections,
        nodes=nodes,
        snapshot=snapshot,
        port_selectors=port_selectors,
    )
    aligned = _align_horizontal_endpoint_ports(plan, rows, bindings, snapshot)
    aligned = _align_attached_instrument_positions(plan, aligned, snapshot)
    banded = list(
        apply_layout_bands(replace(plan, placement=tuple(aligned)), snapshot).placement
    )
    if banded != aligned:
        aligned = _align_horizontal_endpoint_ports(plan, banded, bindings, snapshot)
        aligned = _align_attached_instrument_positions(plan, aligned, snapshot)
    if aligned != rows:
        rows = aligned
        reflowed = True
    return replace(
        plan,
        placement=tuple(rows),
        produced_at_step=STEP_3,
        symbol_geometry_catalog_digest=snapshot.digest,
        symbol_geometry_closure=snapshot.closure,
        placement_reflowed=reflowed,
        endpoint_bindings=bindings,
    )


def _instance_anchor(rect: Rect, fact: SymbolGeometryFact, port_id: str) -> tuple[float, float]:
    port = fact.port(port_id)
    if port is None:  # pragma: no cover - the binding step already proved it exists
        raise UnroutableEdgeError(
            f"symbol {fact.symbol_key!r} does not define port {port_id!r}",
        )
    return (_quantize(rect.x + port.normalized_x * rect.width), _quantize(rect.y + port.normalized_y * rect.height))


def _outward_normal(
    rect: Rect, fact: SymbolGeometryFact, port_id: str
) -> tuple[float, float]:
    """Which way the route leaves the port, from the anchor's own side of the symbol.

    The side is read with the same rule the drafting layer uses, so "where does this port point"
    has one answer in this codebase rather than two.
    """

    anchor = _instance_anchor(rect, fact, port_id)
    side = definition_port_side(rect.width, rect.height, anchor[0] - rect.x, anchor[1] - rect.y)
    if side == "interior":
        # An anchor in the middle of a symbol has no side to leave through; for a route that
        # means "go towards the other end", which the candidate ordering then resolves.
        return (0.0, 0.0)
    return {
        "left": (-1.0, 0.0),
        "right": (1.0, 0.0),
        "top": (0.0, -1.0),
        "bottom": (0.0, 1.0),
    }[side]


def align_inline_flow_ports(
    plan: SemanticLayoutPlan, snapshot: SymbolGeometrySnapshot
) -> SemanticLayoutPlan:
    """Align a single chain with compatible opposing ports before routing."""
    if len(plan.systems_in_reading_order) != 1 or len(plan.connections) != len(plan.placement) - 1:
        return plan
    horizontal = plan.intent.primary_flow_direction == "left_to_right"
    normal = (1, 0) if horizontal else (0, 1)
    opposing = (-normal[0], -normal[1])
    axis = 0 if horizontal else 1
    cross_axis = 1 - axis
    position = "y" if horizontal else "x"
    rects = _rects_from_rows(plan.placement)
    facts = {fact.symbol_key: fact for fact in snapshot.facts}
    bindings = binding_index(plan.endpoint_bindings)
    sources: set[str] = set()
    targets: set[str] = set()
    offsets: dict[str, float] = {}
    centers: list[float] = []
    for edge in plan.connections:
        source = bindings[(edge.connection_id, "source")]
        target = bindings[(edge.connection_id, "target")]
        if source.node_id in sources or target.node_id in targets:
            return plan
        sources.add(source.node_id)
        targets.add(target.node_id)
        anchors = []
        for end, expected_normal in ((source, normal), (target, opposing)):
            rect = rects[end.node_id]
            fact = facts[end.symbol_key]
            if _outward_normal(rect, fact, end.port_id) != expected_normal:
                return plan
            anchor = _instance_anchor(rect, fact, end.port_id)
            offset = _quantize(anchor[cross_axis] - getattr(rect, position))
            if offsets.setdefault(end.node_id, offset) != offset:
                return plan
            centers.append(anchor[cross_axis])
            anchors.append(anchor[axis])
        if anchors[0] >= anchors[1]:
            return plan
    if offsets.keys() != rects.keys() or not centers:
        return plan
    center = max(centers)
    aligned = tuple(
        {**row, position: _quantize(center - offsets[row["engineering_id"]])}
        for row in plan.placement
    )
    if overlap_problems(aligned):
        return plan
    return replace(plan, placement=aligned)


def _align_horizontal_endpoint_ports(
    plan: SemanticLayoutPlan,
    rows: Sequence[dict[str, Any]],
    bindings: Sequence[Any],
    snapshot: SymbolGeometrySnapshot,
) -> list[dict[str, Any]]:
    if plan.intent.primary_flow_direction != "left_to_right":
        return [dict(row) for row in rows]
    facts = {
        node_id: require_node_symbol(plan_node(plan, node_id, kind), snapshot)
        for node_id, kind in plan.node_kinds
    }
    rects = _rects_from_rows(rows)
    by_connection = binding_index(tuple(bindings))
    total_degree: dict[str, int] = {}
    horizontal_degree: dict[str, int] = {}
    port_load: dict[tuple[str, str], int] = {}
    for binding in bindings:
        total_degree[binding.node_id] = total_degree.get(binding.node_id, 0) + 1
        port_load[(binding.node_id, binding.port_id)] = (
            port_load.get((binding.node_id, binding.port_id), 0) + 1
        )
        normal = _outward_normal(
            rects[binding.node_id], facts[binding.node_id], binding.port_id
        )
        if normal[1] == 0:
            horizontal_degree[binding.node_id] = (
                horizontal_degree.get(binding.node_id, 0) + 1
            )

    max_rounds = max(8, len(plan.connections))
    for _round in range(max_rounds):
        changed = False
        ordered_connections = sorted(
            plan.connections,
            key=lambda item: (
                rects[by_connection[(item.connection_id, "source")].node_id].x
                if (item.connection_id, "source") in by_connection
                and by_connection[(item.connection_id, "source")].node_id in rects
                else 0.0,
                item.connection_id,
            ),
        )
        for connection in ordered_connections:
            source = by_connection.get((connection.connection_id, "source"))
            target = by_connection.get((connection.connection_id, "target"))
            if source is None or target is None:
                continue
            source_rect = rects[source.node_id]
            target_rect = rects[target.node_id]
            source_normal = _outward_normal(
                source_rect, facts[source.node_id], source.port_id
            )
            target_normal = _outward_normal(
                target_rect, facts[target.node_id], target.port_id
            )
            # Vertical relief/drain/instrument branches on top/bottom ports do not
            # break the main horizontal process spine; only horizontal port branching
            # or shared horizontal manifold ports count against continuous_chain.
            shared_manifold_port = (
                port_load.get((source.node_id, source.port_id), 0) > 1
                or port_load.get((target.node_id, target.port_id), 0) > 1
            )
            continuous_chain = (
                not shared_manifold_port
                and max(
                    horizontal_degree.get(source.node_id, 0),
                    horizontal_degree.get(target.node_id, 0),
                )
                <= 2
            )
            horizontal_pair = (
                source_normal[1] == 0
                and target_normal[1] == 0
                and (
                    target_normal == (-source_normal[0], 0.0)
                    or (
                        continuous_chain
                        and (
                            (source_normal[0] != 0 and target_normal == (0.0, 0.0))
                            or (source_normal == (0.0, 0.0) and target_normal[0] != 0)
                        )
                    )
                )
            )
            if not horizontal_pair:
                continue
            source_point = _instance_anchor(source_rect, facts[source.node_id], source.port_id)
            target_point = _instance_anchor(target_rect, facts[target.node_id], target.port_id)
            forward_dir = source_normal[0] or -target_normal[0]
            if forward_dir * (target_point[0] - source_point[0]) <= 0:
                continue
            delta = _quantize(source_point[1] - target_point[1])
            max_delta = PORT_ALIGNMENT_MAX_DELTA if continuous_chain else 20.0
            if abs(delta) <= 1e-9 or abs(delta) >= max_delta:
                continue
            def _has_aligned_equipment_peer(nid: str, skip_conn_id: str) -> bool:
                for other_conn in plan.connections:
                    if other_conn.connection_id == skip_conn_id:
                        continue
                    s_b = by_connection.get((other_conn.connection_id, "source"))
                    t_b = by_connection.get((other_conn.connection_id, "target"))
                    if s_b is None or t_b is None:
                        continue
                    if s_b.node_id != nid and t_b.node_id != nid:
                        continue
                    peer_b = t_b if s_b.node_id == nid else s_b
                    if peer_b.symbol_key == "pipe_tee":
                        continue
                    s_n = _outward_normal(rects[s_b.node_id], facts[s_b.node_id], s_b.port_id)
                    t_n = _outward_normal(rects[t_b.node_id], facts[t_b.node_id], t_b.port_id)
                    if s_n[1] == 0 and t_n[1] == 0 and s_n[0] != 0 and t_n[0] == -s_n[0]:
                        p1 = _instance_anchor(rects[s_b.node_id], facts[s_b.node_id], s_b.port_id)
                        p2 = _instance_anchor(rects[t_b.node_id], facts[t_b.node_id], t_b.port_id)
                        if abs(p1[1] - p2[1]) <= 1e-6:
                            return True
                return False

            tgt_is_branch_tee = (
                target.symbol_key == "pipe_tee" and total_degree.get(target.node_id, 0) >= 3
            )
            src_is_branch_tee = (
                source.symbol_key == "pipe_tee" and total_degree.get(source.node_id, 0) >= 3
            )
            move_target = (
                0 if target.symbol_key == "pipe_tee" else 1,
                horizontal_degree.get(target.node_id, 0),
                total_degree.get(target.node_id, 0),
            ) <= (
                0 if source.symbol_key == "pipe_tee" else 1,
                horizontal_degree.get(source.node_id, 0),
                total_degree.get(source.node_id, 0),
            )
            candidates_to_move = (
                ((target.node_id, delta), (source.node_id, -delta))
                if move_target
                else ((source.node_id, -delta), (target.node_id, delta))
            )
            for node_id, adjustment in candidates_to_move:
                peer_is_branch_tee = (
                    tgt_is_branch_tee if node_id == source.node_id else src_is_branch_tee
                )
                if (
                    peer_is_branch_tee
                    and abs(adjustment) > 12.0
                    and _has_aligned_equipment_peer(node_id, connection.connection_id)
                ):
                    continue
                current = rects[node_id]
                proposed = Rect(
                    current.x,
                    _quantize(current.y + adjustment),
                    current.width,
                    current.height,
                )
                if not any(
                    proposed.crosses(other)
                    for other_id, other in rects.items()
                    if other_id != node_id
                ):
                    rects[node_id] = proposed
                    changed = True
                    break
        if not changed:
            break

    # Align degree-1 top-mounted instruments and relief valves directly above their upward host nozzle
    node_kinds = dict(plan.node_kinds)
    for connection in sorted(plan.connections, key=lambda item: item.connection_id):
        source = by_connection.get((connection.connection_id, "source"))
        target = by_connection.get((connection.connection_id, "target"))
        if source is None or target is None:
            continue
        if total_degree.get(target.node_id, 0) != 1:
            continue
        if node_kinds.get(target.node_id) != "instrument" and "relief" not in target.symbol_key.casefold():
            continue
        src_rect = rects[source.node_id]
        tgt_rect = rects[target.node_id]
        src_normal = _outward_normal(src_rect, facts[source.node_id], source.port_id)
        tgt_normal = _outward_normal(tgt_rect, facts[target.node_id], target.port_id)
        if src_normal == (0.0, -1.0) and tgt_normal == (0.0, 1.0):
            src_pt = _instance_anchor(src_rect, facts[source.node_id], source.port_id)
            tgt_pt = _instance_anchor(tgt_rect, facts[target.node_id], target.port_id)
            port_dx = tgt_pt[0] - tgt_rect.x
            for stem_len in (36.0, 56.0, 76.0):
                prop = Rect(
                    _quantize(src_pt[0] - port_dx),
                    _quantize(src_pt[1] - stem_len - tgt_rect.height),
                    tgt_rect.width,
                    tgt_rect.height,
                )
                if not any(
                    prop.crosses(other.expanded(8.0))
                    for other_id, other in rects.items()
                    if other_id != target.node_id
                ):
                    rects[target.node_id] = prop
                    break

    aligned = [dict(row) for row in rows]
    for row in aligned:
        rect = rects[row["engineering_id"]]
        row["x"] = rect.x
        row["y"] = rect.y
    if overlap_problems(aligned):
        return [dict(row) for row in rows]
    return aligned


def _align_attached_instrument_positions(
    plan: SemanticLayoutPlan,
    rows: Sequence[dict[str, Any]],
    snapshot: SymbolGeometrySnapshot,
) -> list[dict[str, Any]]:
    """Place instruments close to their governed horizontal or vertical host taps."""

    from .m7_attachment_targets import instrument_land_port_id, resolve_attachment_target

    facts = {fact.engineering_id: fact for fact in plan.engineering_entities}
    symbols = dict(plan.node_symbols)
    rects = _rects_from_rows(rows)
    for fact in sorted(plan.engineering_entities, key=lambda item: item.engineering_id):
        host_id = fact.host_engineering_id
        if fact.kind != "instrument" or not host_id:
            continue
        host_fact = facts.get(host_id)
        host_symbol = symbols.get(host_id, "")
        instrument_symbol = symbols.get(fact.engineering_id, "")
        if (
            host_fact is None
            or not host_symbol
            or not instrument_symbol
            or host_id not in rects
            or fact.engineering_id not in rects
        ):
            continue
        host_geometry = snapshot.require(host_symbol)
        instrument_geometry = snapshot.require(instrument_symbol)
        resolution = resolve_attachment_target(
            instrument_tag=fact.tag,
            instrument_symbol_key=instrument_symbol,
            host_tag=host_fact.tag,
            host_symbol_key=host_symbol,
            host_port_ids=tuple(port.port_id for port in host_geometry.ports),
            instrument_port_ids=tuple(port.port_id for port in instrument_geometry.ports),
        )
        if not resolution.resolved:
            continue
        land_port = instrument_land_port_id(
            instrument_symbol, tuple(port.port_id for port in instrument_geometry.ports)
        )
        if not land_port:
            continue
        host_rect = rects[host_id]
        instrument_rect = rects[fact.engineering_id]
        source_normal = _outward_normal(host_rect, host_geometry, resolution.resolved_port_id)
        target_normal = _outward_normal(instrument_rect, instrument_geometry, land_port)
        start = _instance_anchor(host_rect, host_geometry, resolution.resolved_port_id)
        end = _instance_anchor(instrument_rect, instrument_geometry, land_port)
        if source_normal[0] != 0 and target_normal == (-source_normal[0], 0.0):
            if source_normal[0] * (end[0] - start[0]) >= 2 * ROUTE_STUB_LENGTH - 1e-9:
                continue
            target_x = start[0] + source_normal[0] * 2 * ROUTE_STUB_LENGTH
            rects[fact.engineering_id] = Rect(
                _quantize(instrument_rect.x + target_x - end[0]),
                instrument_rect.y,
                instrument_rect.width,
                instrument_rect.height,
            )
            continue
        if source_normal[1] != 0 and target_normal == (0.0, -source_normal[1]):
            if source_normal[1] * (end[1] - start[1]) >= 2 * ROUTE_STUB_LENGTH - 1e-9:
                continue
            target_y = start[1] + source_normal[1] * 2 * ROUTE_STUB_LENGTH
            rects[fact.engineering_id] = Rect(
                _quantize(instrument_rect.x + start[0] - end[0]),
                _quantize(instrument_rect.y + target_y - end[1]),
                instrument_rect.width,
                instrument_rect.height,
            )
    aligned = [dict(row) for row in rows]
    for row in aligned:
        rect = rects[row["engineering_id"]]
        row["x"] = rect.x
        row["y"] = rect.y
    if overlap_problems(aligned):
        return [dict(row) for row in rows]
    return aligned


def _route_candidates(
    start: tuple[float, float],
    end: tuple[float, float],
    start_stub: tuple[float, float],
    end_stub: tuple[float, float],
    *,
    source_normal: tuple[float, float] | None = None,
    target_normal: tuple[float, float] | None = None,
) -> tuple[tuple[tuple[float, float], ...], ...]:
    """Prefer a direct L for opposing horizontal ports, then keep guarded fallbacks."""

    source_normal = source_normal or (
        start_stub[0] - start[0], start_stub[1] - start[1]
    )
    target_normal = target_normal or (
        end_stub[0] - end[0], end_stub[1] - end[1]
    )
    candidates: list[tuple[tuple[float, float], ...]] = []
    forward = source_normal[0] or -target_normal[0]
    if (
        source_normal[1] == 0
        and forward != 0
        and target_normal == (-forward, 0.0)
        and forward * (end[0] - start[0]) > 0
    ):
        candidates.append((start, (end[0], start[1]), end))
        candidates.append((start, (start[0], end[1]), end))
    v_forward = source_normal[1] or -target_normal[1]
    if (
        source_normal[0] == 0
        and v_forward != 0
        and target_normal == (0.0, -v_forward)
        and v_forward * (end[1] - start[1]) > 0
    ):
        candidates.append((start, (end[0], start[1]), end))
        candidates.append((start, (start[0], end[1]), end))
    candidates.extend([
        (start, start_stub, (end_stub[0], start_stub[1]), end_stub, end),
        (start, start_stub, (start_stub[0], end_stub[1]), end_stub, end),
    ])
    mid_x = _quantize((start_stub[0] + end_stub[0]) / 2)
    mid_y = _quantize((start_stub[1] + end_stub[1]) / 2)
    candidates.append(
        (start, start_stub, (mid_x, start_stub[1]), (mid_x, end_stub[1]), end_stub, end)
    )
    # Parallel track-offset corridors (20px increments -> clear 16-24px spacing):
    # try 2-bend vertical x-tracks before 4-bend y-corridor detours.
    min_terminal_leg = 20.0
    opposing_h = (
        source_normal[1] == 0
        and target_normal[1] == 0
        and source_normal[0] != 0
        and target_normal[0] == -source_normal[0]
        and source_normal[0] * (end[0] - start[0]) >= 2 * min_terminal_leg
    )
    bound_low_x = _quantize(min(start[0], end[0]) + min_terminal_leg)
    bound_high_x = _quantize(max(start[0], end[0]) - min_terminal_leg)
    if opposing_h and bound_high_x >= bound_low_x:
        span_x = bound_high_x - bound_low_x
        track_xs: list[float] = [
            bound_low_x,
            bound_high_x,
        ]
        for step in (1, -1, 2, -2, 3, -3, 4, -4):
            offset = step * PARALLEL_TRACK_OFFSET_STEP
            for base_x in (mid_x, start_stub[0], end_stub[0], bound_low_x, bound_high_x):
                cand_x = _quantize(base_x + offset)
                if bound_low_x - 1e-9 <= cand_x <= bound_high_x + 1e-9:
                    track_xs.append(cand_x)
        for frac in (0.25, 0.75, 1.0 / 3.0, 2.0 / 3.0, 0.2, 0.4, 0.6, 0.8):
            track_xs.append(_quantize(bound_low_x + span_x * frac))
        for x_track in dict.fromkeys(track_xs):
            candidates.append(
                (start, (x_track, start[1]), (x_track, end[1]), end)
            )
    else:
        for step in (1, -1, 2, -2, 3, -3, 4, -4):
            offset = step * PARALLEL_TRACK_OFFSET_STEP
            x_track = _quantize(mid_x + offset)
            candidates.append(
                (start, start_stub, (x_track, start_stub[1]), (x_track, end_stub[1]), end_stub, end)
            )
            if source_normal[1] == 0 and source_normal[0] != 0 and step > 0:
                x_out = _quantize(start_stub[0] + source_normal[0] * abs(offset))
                candidates.append(
                    (start, (x_out, start[1]), (x_out, mid_y), (end_stub[0], mid_y), end_stub, end)
                )
    candidates.append(
        (start, start_stub, (start_stub[0], mid_y), (end_stub[0], mid_y), end_stub, end)
    )
    for step in (1, -1, 2, -2, 3, -3, 4, -4):
        y_mid = _quantize(mid_y + step * PARALLEL_TRACK_OFFSET_STEP)
        candidates.append(
            (start, start_stub, (start_stub[0], y_mid), (end_stub[0], y_mid), end_stub, end)
        )
        if source_normal[1] == 0 and source_normal[0] != 0:
            x_out = _quantize(start_stub[0] + source_normal[0] * PARALLEL_TRACK_OFFSET_STEP)
            candidates.append(
                (start, (x_out, start[1]), (x_out, y_mid), (end_stub[0], y_mid), end_stub, end)
            )
    return tuple(candidates)


def _route_segments_conflict(
    segments: Sequence[tuple[tuple[float, float], tuple[float, float]]],
    existing_routes: Sequence[
        tuple[
            frozenset[tuple[str, str]],
            tuple[tuple[tuple[float, float], tuple[float, float]], ...],
        ]
    ],
    port_keys: frozenset[tuple[str, str]],
    *,
    allow_shared_port_stub: bool,
    min_parallel_clearance: float,
) -> bool:
    """Reject positive-length collinear overlap and enforce parallel track clearance."""

    if not existing_routes:
        return False
    seg_count = len(segments)
    if seg_count == 0:
        return False
    cand_min_x = min(min(a[0], b[0]) for a, b in segments)
    cand_max_x = max(max(a[0], b[0]) for a, b in segments)
    cand_min_y = min(min(a[1], b[1]) for a, b in segments)
    cand_max_y = max(max(a[1], b[1]) for a, b in segments)
    pad = max(COLLINEAR_ROUTE_TOLERANCE, min_parallel_clearance) + 1e-6

    filtered_routes: list[
        tuple[
            bool,
            int,
            tuple[tuple[tuple[float, float], tuple[float, float]], ...],
        ]
    ] = []
    for other_ports, other_segs in existing_routes:
        if not other_segs:
            continue
        ox1 = min(min(oa[0], ob[0]) for oa, ob in other_segs)
        ox2 = max(max(oa[0], ob[0]) for oa, ob in other_segs)
        if ox2 < cand_min_x - pad or ox1 > cand_max_x + pad:
            continue
        oy1 = min(min(oa[1], ob[1]) for oa, ob in other_segs)
        oy2 = max(max(oa[1], ob[1]) for oa, ob in other_segs)
        if oy2 < cand_min_y - pad or oy1 > cand_max_y + pad:
            continue
        shared_port = bool(port_keys and other_ports and (port_keys & other_ports))
        filtered_routes.append((shared_port, len(other_segs), other_segs))

    if not filtered_routes:
        return False

    for seg_idx, (a, b) in enumerate(segments):
        if abs(a[0] - b[0]) + abs(a[1] - b[1]) <= 1e-9:
            continue
        a_horiz = abs(a[1] - b[1]) <= 1e-9
        a_vert = abs(a[0] - b[0]) <= 1e-9
        for shared_port, other_count, other_segs in filtered_routes:
            for other_idx, (oa, ob) in enumerate(other_segs):
                if abs(oa[0] - ob[0]) + abs(oa[1] - ob[1]) <= 1e-9:
                    continue
                b_horiz = abs(oa[1] - ob[1]) <= 1e-9
                b_vert = abs(oa[0] - ob[0]) <= 1e-9
                if a_horiz and b_horiz:
                    low = max(min(a[0], b[0]), min(oa[0], ob[0]))
                    high = min(max(a[0], b[0]), max(oa[0], ob[0]))
                    overlap = high - low
                    if overlap <= COLLINEAR_ROUTE_TOLERANCE:
                        continue
                    dy = abs(a[1] - oa[1])
                    if dy <= COLLINEAR_ROUTE_TOLERANCE:
                        is_terminal_stub = (
                            allow_shared_port_stub
                            and shared_port
                            and seg_idx in (0, seg_count - 1)
                            and other_idx in (0, other_count - 1)
                            and overlap <= ROUTE_STUB_LENGTH + COLLINEAR_ROUTE_TOLERANCE
                        )
                        if not is_terminal_stub:
                            return True
                    elif (
                        min_parallel_clearance > 0
                        and dy < min_parallel_clearance - COLLINEAR_ROUTE_TOLERANCE
                        and 0 < seg_idx < seg_count - 1
                        and 0 < other_idx < other_count - 1
                    ):
                        return True
                elif a_vert and b_vert:
                    low = max(min(a[1], b[1]), min(oa[1], ob[1]))
                    high = min(max(a[1], b[1]), max(oa[1], ob[1]))
                    overlap = high - low
                    if overlap <= COLLINEAR_ROUTE_TOLERANCE:
                        continue
                    dx = abs(a[0] - oa[0])
                    if dx <= COLLINEAR_ROUTE_TOLERANCE:
                        is_terminal_stub = (
                            allow_shared_port_stub
                            and shared_port
                            and seg_idx in (0, seg_count - 1)
                            and other_idx in (0, other_count - 1)
                            and overlap <= ROUTE_STUB_LENGTH + COLLINEAR_ROUTE_TOLERANCE
                        )
                        if not is_terminal_stub:
                            return True
                    elif (
                        min_parallel_clearance > 0
                        and dx < min_parallel_clearance - COLLINEAR_ROUTE_TOLERANCE
                        and 0 < seg_idx < seg_count - 1
                        and 0 < other_idx < other_count - 1
                    ):
                        return True
    return False


def _attachment_route_rows(
    plan: SemanticLayoutPlan,
    snapshot: SymbolGeometrySnapshot,
    existing_routes: list[
        tuple[
            frozenset[tuple[str, str]],
            tuple[tuple[tuple[float, float], tuple[float, float]], ...],
        ]
    ]
    | None = None,
) -> list[dict[str, Any]]:
    """Route resolved instrument taps before annotation placement, using the process router."""

    from .m7_attachment_targets import instrument_land_port_id, resolve_attachment_target

    tracked = existing_routes if existing_routes is not None else []
    rects = _rects_from_rows(plan.placement)
    facts = {fact.engineering_id: fact for fact in plan.engineering_entities}
    symbols = dict(plan.node_symbols)
    rows: list[dict[str, Any]] = []
    for fact in sorted(plan.engineering_entities, key=lambda item: item.engineering_id):
        host_id = fact.host_engineering_id
        if fact.kind != "instrument" or not host_id:
            continue
        host_fact = facts.get(host_id)
        host_symbol = symbols.get(host_id, "")
        instrument_symbol = symbols.get(fact.engineering_id, "")
        if (
            host_fact is None
            or not host_symbol
            or not instrument_symbol
            or host_id not in rects
            or fact.engineering_id not in rects
        ):
            continue
        host_geometry = snapshot.require(host_symbol)
        instrument_geometry = snapshot.require(instrument_symbol)
        resolution = resolve_attachment_target(
            instrument_tag=fact.tag,
            instrument_symbol_key=instrument_symbol,
            host_tag=host_fact.tag,
            host_symbol_key=host_symbol,
            host_port_ids=tuple(port.port_id for port in host_geometry.ports),
            instrument_port_ids=tuple(port.port_id for port in instrument_geometry.ports),
        )
        if not resolution.resolved:
            continue
        land_port = instrument_land_port_id(
            instrument_symbol, tuple(port.port_id for port in instrument_geometry.ports)
        )
        if not land_port:
            continue
        host_rect = rects[host_id]
        instrument_rect = rects[fact.engineering_id]
        start = _instance_anchor(host_rect, host_geometry, resolution.resolved_port_id)
        end = _instance_anchor(instrument_rect, instrument_geometry, land_port)
        source_normal = _outward_normal(host_rect, host_geometry, resolution.resolved_port_id)
        target_normal = _outward_normal(instrument_rect, instrument_geometry, land_port)
        start_stub = (
            _quantize(start[0] + source_normal[0] * ROUTE_STUB_LENGTH),
            _quantize(start[1] + source_normal[1] * ROUTE_STUB_LENGTH),
        )
        end_stub = (
            _quantize(end[0] + target_normal[0] * ROUTE_STUB_LENGTH),
            _quantize(end[1] + target_normal[1] * ROUTE_STUB_LENGTH),
        )
        served = [host_rect, instrument_rect]
        port_keys = frozenset(
            {
                (host_id, resolution.resolved_port_id),
                (fact.engineering_id, land_port),
            }
        )
        route = _first_clear_route(
            start,
            end,
            start_stub,
            end_stub,
            list(rects.values()),
            served=served,
            existing_routes=tracked,
            port_keys=port_keys,
            allow_compact_elbow=True,
        )
        tap_id = f"tap_{fact.engineering_id}"
        if route is None:
            raise UnroutableEdgeError(
                f"attachment {tap_id!r} cannot be routed orthogonally from "
                f"{host_id!r}.{resolution.resolved_port_id} to "
                f"{fact.engineering_id!r}.{land_port} without crossing protected node bounds"
            )
        tracked.append((port_keys, tuple(zip(route, route[1:], strict=False))))
        rows.append(
            {
                "placement_kind": "routing",
                "engineering_id": tap_id,
                "x": route[0][0],
                "y": route[0][1],
                "width": 0.0,
                "height": 0.0,
                "ordered_waypoints": [[x, y] for x, y in route[1:]],
            }
        )
    return rows


def route_semantic_layout(
    plan: SemanticLayoutPlan, snapshot: SymbolGeometrySnapshot
) -> SemanticLayoutPlan:
    """Step 3b: one orthogonal route per semantic connection, around everything it does not serve.

    The router reads the resolved bindings, so it never guesses a port; the endpoints come from
    the frozen port anchors on the materialized instance. A connection with no collision-free
    orthogonal shape is a hard diagnostic: the alternative would be a drawing that looks
    complete while a pipe passes through a vessel.
    """

    if plan.produced_at_step != STEP_3:
        raise StepThreeError(
            f"routing takes the materialized plan, not one produced at {plan.produced_at_step!r}"
        )
    if not plan.endpoint_bindings:
        # B3 attachment-only exception: a drawing with NO semantic process connections
        # has no process edge whose ports the router would have to guess -- the refused
        # guessing case does not exist. When at least one verified attachment relation
        # is present, its governed tap is resolved and routed from the relation below,
        # so routing may proceed with zero process rows. A drawing with neither
        # connections nor attachments is still refused unchanged.
        has_attachments = any(
            fact.kind == "instrument" and fact.host_engineering_id
            for fact in plan.engineering_entities
        )
        if plan.connections or not has_attachments:
            raise StepThreeError(
                "routing needs resolved endpoint bindings: without them it would have to guess ports"
            )
    _require_matching_snapshot(plan, snapshot)
    rects = _rects_from_rows(plan.placement)
    bindings = binding_index(plan.endpoint_bindings)
    facts_by_symbol = {fact.symbol_key: fact for fact in snapshot.facts}

    rows: list[dict[str, Any]] = []
    tracked_routes: list[
        tuple[
            frozenset[tuple[str, str]],
            tuple[tuple[tuple[float, float], tuple[float, float]], ...],
        ]
    ] = []
    attachment_rows = _attachment_route_rows(plan, snapshot, tracked_routes)
    top_corridor_slot = 0
    for connection in plan.connections:
        source_binding = bindings.get((connection.connection_id, "source"))
        target_binding = bindings.get((connection.connection_id, "target"))
        if source_binding is None or target_binding is None:
            raise StepThreeError(
                f"connection {connection.connection_id!r} is missing an endpoint binding: "
                "routing may not invent one"
            )
        source_rect = rects[source_binding.node_id]
        target_rect = rects[target_binding.node_id]
        source_fact = facts_by_symbol[source_binding.symbol_key]
        target_fact = facts_by_symbol[target_binding.symbol_key]
        start = _instance_anchor(source_rect, source_fact, source_binding.port_id)
        end = _instance_anchor(target_rect, target_fact, target_binding.port_id)
        source_normal = _outward_normal(source_rect, source_fact, source_binding.port_id)
        target_normal = _outward_normal(target_rect, target_fact, target_binding.port_id)
        start_stub = (
            _quantize(start[0] + source_normal[0] * ROUTE_STUB_LENGTH),
            _quantize(start[1] + source_normal[1] * ROUTE_STUB_LENGTH),
        )
        end_stub = (
            _quantize(end[0] + target_normal[0] * ROUTE_STUB_LENGTH),
            _quantize(end[1] + target_normal[1] * ROUTE_STUB_LENGTH),
        )
        served_ids = {source_binding.node_id, target_binding.node_id}
        obstacles = [
            rect for node_id, rect in rects.items() if node_id not in served_ids
        ]
        served = [rects[source_binding.node_id], rects[target_binding.node_id]]
        allow_top_corridor = any(
            token in connection.medium.casefold()
            for token in ("relief", "vent", "flare", "recycle")
        ) or end[0] < start[0]
        corridor_index = top_corridor_slot
        if allow_top_corridor:
            top_corridor_slot += 1
        port_keys = frozenset(
            {
                (source_binding.node_id, source_binding.port_id),
                (target_binding.node_id, target_binding.port_id),
            }
        )
        route = _first_clear_route(
            start,
            end,
            start_stub,
            end_stub,
            [*obstacles, *served],
            served=served,
            allow_top_corridor=allow_top_corridor,
            corridor_index=corridor_index,
            existing_routes=tracked_routes,
            port_keys=port_keys,
        )
        if route is None:
            raise UnroutableEdgeError(
                f"connection {connection.connection_id!r} cannot be routed orthogonally from "
                f"{source_binding.node_id!r}.{source_binding.port_id} to "
                f"{target_binding.node_id!r}.{target_binding.port_id} without crossing "
                f"{len(obstacles)} other node bounds"
            )
        tracked_routes.append((port_keys, tuple(zip(route, route[1:], strict=False))))
        rows.append(
            {
                "placement_kind": "routing",
                "engineering_id": connection.connection_id,
                "x": route[0][0],
                "y": route[0][1],
                "width": 0.0,
                "height": 0.0,
                "ordered_waypoints": [[x, y] for x, y in route[1:]],
            }
        )
    if len(rows) != len(plan.connections):
        raise StepThreeError(
            f"routing produced {len(rows)} routes for {len(plan.connections)} connections: "
            "every semantic connection is routed exactly once"
        )
    rows.extend(attachment_rows)
    rows.sort(key=lambda row: (row["placement_kind"], row["engineering_id"]))
    return replace(plan, routing=tuple(rows))


def plan_node(plan: SemanticLayoutPlan, node_id: str, kind: str) -> _PlanNode:
    """The node facts the symbol binding needs, read off the plan rather than off a document."""

    return _PlanNode(
        kind=kind,
        engineering_id=node_id,
        symbol_key=dict(plan.node_symbols).get(node_id, ""),
    )


def _require_matching_snapshot(
    plan: SemanticLayoutPlan, snapshot: SymbolGeometrySnapshot
) -> None:
    """The snapshot a plan was materialized from, or a hard failure.

    Routing against a *different* snapshot would anchor routes on geometry the placement was
    never validated against, and the resulting drawing would carry a digest for a catalogue it
    did not use.
    """

    if not plan.symbol_geometry_catalog_digest:
        raise StepThreeError(
            "the plan was not materialized against any frozen symbol geometry, so there is nothing "
            "to anchor a route on"
        )
    if plan.symbol_geometry_catalog_digest != snapshot.digest:
        raise StepThreeError(
            "the plan was materialized against symbol geometry "
            f"{plan.symbol_geometry_catalog_digest[:12]} but routing was handed "
            f"{snapshot.digest[:12]}: the drawing would be anchored on a catalogue it was never "
            "validated against"
        )
    return None


def _first_clear_route(
    start: tuple[float, float],
    end: tuple[float, float],
    start_stub: tuple[float, float],
    end_stub: tuple[float, float],
    obstacles: Sequence[Rect],
    served: Sequence[Rect] = (),
    *,
    source_normal: tuple[float, float] | None = None,
    target_normal: tuple[float, float] | None = None,
    allow_top_corridor: bool = False,
    corridor_index: int = 0,
    existing_routes: Sequence[
        tuple[
            frozenset[tuple[str, str]],
            tuple[tuple[tuple[float, float], tuple[float, float]], ...],
        ]
    ] = (),
    port_keys: frozenset[tuple[str, str]] = frozenset(),
    allow_compact_elbow: bool = False,
) -> tuple[tuple[float, float], ...] | None:
    """Choose the simplest candidate that clears protected node interiors and prior routes."""

    from .diagram_quality import _normal_mismatches

    source_normal = source_normal or (
        start_stub[0] - start[0], start_stub[1] - start[1]
    )
    target_normal = target_normal or (
        end_stub[0] - end[0], end_stub[1] - end[1]
    )
    source_check = source_normal if any(source_normal) else None
    target_check = target_normal if any(target_normal) else None
    candidates = _route_candidates(
        start,
        end,
        start_stub,
        end_stub,
        source_normal=source_normal,
        target_normal=target_normal,
    )
    if allow_top_corridor and obstacles:
        extra_corridors: list[tuple[tuple[float, float], ...]] = []
        if len(served) >= 2 and served[-1].y - served[0].bottom >= 48.0:
            src_rect, dst_rect = served[0], served[-1]
            upper_bottoms = [
                rect.bottom
                for rect in obstacles
                if rect.bottom <= dst_rect.y - 20.0 and rect.y <= src_rect.bottom + 40.0
            ]
            band_top = max(upper_bottoms, default=src_rect.bottom)
            lower_tops = [
                rect.y
                for rect in obstacles
                if rect.y >= band_top + 20.0 and rect.y <= dst_rect.bottom
            ]
            band_bot = min(lower_tops, default=dst_rect.y)
            y_base = _quantize((band_top + band_bot) / 2)
            x_right = _quantize(max(src_rect.right + 28.0, start_stub[0]))
            x_left = _quantize(min(dst_rect.x - 28.0, end_stub[0]))
            for step in (0, 1, -1, 2, -2):
                y_c = _quantize(y_base + step * PARALLEL_TRACK_OFFSET_STEP)
                extra_corridors.append(
                    (
                        start,
                        start_stub,
                        (start_stub[0], y_c),
                        (x_left, y_c),
                        (x_left, end_stub[1]),
                        end_stub,
                        end,
                    )
                )
                extra_corridors.append(
                    (
                        start,
                        start_stub,
                        (x_right, start_stub[1]),
                        (x_right, y_c),
                        (x_left, y_c),
                        (x_left, end_stub[1]),
                        end_stub,
                        end,
                    )
                )
        # Relief and recycle lines get one explicit top corridor after the ordinary
        # candidates fail. The corridor is above every protected node, never a direct
        # line through equipment, and remains orthogonal.
        top = _quantize(min(rect.y for rect in obstacles) - 48.0 * (1 + corridor_index))
        bottom = _quantize(max(rect.bottom for rect in obstacles) + 48.0 * (1 + corridor_index))
        x_outer_r = _quantize(max(rect.right for rect in obstacles) + 36.0 + 20.0 * corridor_index)
        candidates = (
            *candidates,
            *extra_corridors,
            (
                start,
                start_stub,
                (start_stub[0], top),
                (end_stub[0], top),
                end_stub,
                end,
            ),
            (
                start,
                start_stub,
                (x_outer_r, start_stub[1]),
                (x_outer_r, end_stub[1]),
                end_stub,
                end,
            ),
            (
                start,
                start_stub,
                (start_stub[0], bottom),
                (end_stub[0], bottom),
                end_stub,
                end,
            ),
        )

    def _has_micro_leg(
        segments: Sequence[tuple[tuple[float, float], tuple[float, float]]],
    ) -> bool:
        if len(segments) <= 1:
            return False
        for seg_index, (a, b) in enumerate(segments):
            seg_len = abs(a[0] - b[0]) + abs(a[1] - b[1])
            if not (0.0 < seg_len < 20.0 - 1e-6):
                continue
            # Governed attachment taps allow a 3-segment (4-point) Z-elbow between two
            # opposing ports whose natural lateral offset is < 20px; process connections
            # require every leg >= 20px so they stay >= grid_size after sheet framing.
            if allow_compact_elbow and len(segments) == 3 and seg_index == 1:
                continue
            return True
        return False

    def _select_with_policy(
        *,
        allow_shared_port_stub: bool,
        min_parallel_clearance: float,
        ignore_existing: bool = False,
        forbid_micro_legs: bool = True,
    ) -> tuple[tuple[float, float], ...] | None:
        routes_to_check = () if ignore_existing else existing_routes
        for candidate in candidates:
            simple = _simplify(candidate)
            if ROUTING_IS_ORTHOGONAL_ONLY and not _axis_aligned(simple):
                continue
            if _normal_mismatches(
                [Point(x=x, y=y) for x, y in simple], source_check, target_check
            ):
                continue
            segments = tuple(zip(simple, simple[1:], strict=False))
            if forbid_micro_legs and _has_micro_leg(segments):
                continue
            if any(
                _segment_crosses_rect(a, b, obstacle)
                for a, b in segments
                for obstacle in obstacles
            ):
                continue
            if routes_to_check and _route_segments_conflict(
                segments,
                routes_to_check,
                port_keys,
                allow_shared_port_stub=allow_shared_port_stub,
                min_parallel_clearance=min_parallel_clearance,
            ):
                continue
            return simple
        for candidate in candidates:
            simple = _simplify(candidate)
            if ROUTING_IS_ORTHOGONAL_ONLY and not _axis_aligned(simple):
                continue
            if _normal_mismatches(
                [Point(x=x, y=y) for x, y in simple], source_check, target_check
            ):
                continue
            segments = tuple(zip(simple, simple[1:], strict=False))
            if forbid_micro_legs and _has_micro_leg(segments):
                continue
            source_rect = served[0] if served else None
            target_rect = served[-1] if served else None
            if any(
                _segment_crosses_rect(a, b, obstacle)
                and not (
                    (index == 0 and obstacle == source_rect)
                    or (index == len(segments) - 1 and obstacle == target_rect)
                )
                for index, (a, b) in enumerate(segments)
                for obstacle in obstacles
            ):
                continue
            if routes_to_check and _route_segments_conflict(
                segments,
                routes_to_check,
                port_keys,
                allow_shared_port_stub=allow_shared_port_stub,
                min_parallel_clearance=min_parallel_clearance,
            ):
                continue
            return simple
        if forbid_micro_legs:
            return _select_with_policy(
                allow_shared_port_stub=allow_shared_port_stub,
                min_parallel_clearance=min_parallel_clearance,
                ignore_existing=ignore_existing,
                forbid_micro_legs=False,
            )
        return None

    if not existing_routes:
        return _select_with_policy(
            allow_shared_port_stub=False,
            min_parallel_clearance=0.0,
            ignore_existing=True,
        )

    shares_any_port = any(
        bool(port_keys and other_ports and (port_keys & other_ports))
        for other_ports, _ in existing_routes
    )
    policies: list[tuple[bool, float]] = [
        (False, MIN_PARALLEL_TRACK_CLEARANCE),
        (False, 0.0),
    ]
    if shares_any_port:
        policies.extend(
            [
                (True, MIN_PARALLEL_TRACK_CLEARANCE),
                (True, 0.0),
            ]
        )
    for allow_stub, clearance in policies:
        selected = _select_with_policy(
            allow_shared_port_stub=allow_stub, min_parallel_clearance=clearance
        )
        if selected is not None:
            return selected
    # Last-resort geometric fallback when multiple connections are tightly bound to one
    # port or constrained around adjacent equipment: still enforces strict orthogonality,
    # port outward normals, and obstacle interior avoidance without re-entering _first_clear_route.
    return _select_with_policy(
        allow_shared_port_stub=False,
        min_parallel_clearance=0.0,
        ignore_existing=True,
    )


def annotate_semantic_layout(
    plan: SemanticLayoutPlan, labels: Mapping[str, str]
) -> SemanticLayoutPlan:
    """Step 3c: place the label of every node that has one, deterministically.

    Labels try below, side and above slots in the canonical node order until they clear nodes,
    routes and labels already placed. The extent comes from the existing pure text rule, so
    the same label produces the same box on every machine -- and the label *text* stays in the
    document rather than in the layout projection: a layout digest identifies where things are,
    not what they say.
    """

    if plan.produced_at_step != STEP_3:
        raise StepThreeError(
            f"annotation placement takes the materialized plan, not one produced at "
            f"{plan.produced_at_step!r}"
        )
    rects = _rects_from_rows(plan.placement)
    obstacles = list(rects.values())
    route_segments = [
        (tuple(point), tuple(next_point))
        for route in plan.routing
        for point, next_point in zip(
            [(route["x"], route["y"]), *route["ordered_waypoints"]],
            [*route["ordered_waypoints"]],
            strict=False,
        )
        if abs(point[0] - next_point[0]) + abs(point[1] - next_point[1]) > 1e-9
    ]
    route_seg_boxes = [
        (
            min(start[0], end[0]),
            min(start[1], end[1]),
            max(start[0], end[0]),
            max(start[1], end[1]),
            start,
            end,
        )
        for start, end in route_segments
    ]
    placed: list[Rect] = []
    rows: list[dict[str, Any]] = []
    for row in sorted(plan.placement, key=lambda item: (item["placement_kind"], item["engineering_id"])):
        node_id = row["engineering_id"]
        text = str(labels.get(node_id, "") or "").strip()
        if not text:
            continue
        wrapped = "\n".join(
            wrap_annotation_lines(text, ANNOTATION_FONT_SIZE, ANNOTATION_LABEL_MAX_WIDTH)
        )
        extent = text_bounds(
            TextElement(
                id=node_id,
                position=Point(x=0.0, y=0.0),
                text=wrapped,
                font_size=ANNOTATION_FONT_SIZE,
            )
        )
        width = _quantize(extent.x2 - extent.x1)
        height = _quantize(extent.y2 - extent.y1)
        node = rects[node_id]
        x = _quantize(node.x + (node.width - width) / 2)
        y = _quantize(node.bottom + ANNOTATION_LABEL_GAP)
        candidate = Rect(x, y, width, height)
        def _box_gap(a: Rect, b: Rect) -> float:
            dx = max(0.0, a.x - b.right, b.x - a.right)
            dy = max(0.0, a.y - b.bottom, b.y - a.bottom)
            return (dx * dx + dy * dy) ** 0.5

        def _is_clear_and_voronoi(
            option: Rect,
            *,
            require_voronoi: bool,
            host_id: str = node_id,
            host_rect: Rect = node,
        ) -> bool:
            if any(option.crosses(obstacle) for obstacle in obstacles):
                return False
            if any(option.crosses(other.expanded(ANNOTATION_CLEARANCE)) for other in placed):
                return False
            exp_opt = option.expanded(ANNOTATION_CLEARANCE)
            ox1, oy1, ox2, oy2 = exp_opt.x, exp_opt.y, exp_opt.right, exp_opt.bottom
            for sx1, sy1, sx2, sy2, start, end in route_seg_boxes:
                if sx2 <= ox1 or sx1 >= ox2 or sy2 <= oy1 or sy1 >= oy2:
                    continue
                if _segment_crosses_rect(start, end, exp_opt):
                    return False
            if require_voronoi:
                d_host = _box_gap(option, host_rect)
                if d_host > 24.0:
                    for other_id, other_rect in rects.items():
                        if other_id == host_id:
                            continue
                        d_other = _box_gap(option, other_rect)
                        if d_other + 12.0 < d_host and d_other < d_host * 0.75:
                            return False
            return True

        attempts = 0
        fallback_clear: Rect | None = None
        while attempts < ANNOTATION_PLACEMENT_ATTEMPTS:
            options = (
                candidate,
                Rect(node.right + ANNOTATION_LABEL_GAP, _quantize(node.y + (node.height - height) / 2), width, height),
                Rect(node.x - width - ANNOTATION_LABEL_GAP, _quantize(node.y + (node.height - height) / 2), width, height),
                Rect(x, _quantize(node.y - height - ANNOTATION_LABEL_GAP), width, height),
            )
            chosen = next(
                (option for option in options if _is_clear_and_voronoi(option, require_voronoi=True)),
                None,
            )
            if chosen is not None:
                candidate = chosen
                break
            if fallback_clear is None:
                fallback_clear = next(
                    (option for option in options if _is_clear_and_voronoi(option, require_voronoi=False)),
                    None,
                )
            y = _quantize(y + height + ANNOTATION_CLEARANCE)
            candidate = Rect(x, y, width, height)
            attempts += 1
        else:
            if fallback_clear is not None:
                candidate = fallback_clear
            else:
                raise AnnotationPlacementError(
                    f"the label of node {node_id!r} found no clear space in "
                    f"{ANNOTATION_PLACEMENT_ATTEMPTS} pushes: an unbounded search is not a placement "
                    "rule"
                )
        placed.append(candidate)
        rows.append(
            {
                "placement_kind": "annotation",
                "engineering_id": node_id,
                "x": candidate.x,
                "y": candidate.y,
                "width": candidate.width,
                "height": candidate.height,
                "ordered_waypoints": [],
            }
        )
    rows.extend(_diameter_annotation_rows(plan, obstacles, route_segments, placed))
    rows.sort(key=lambda item: (item["placement_kind"], item["engineering_id"]))
    return replace(plan, annotations=tuple(rows))


def _diameter_annotation_rows(
    plan: SemanticLayoutPlan,
    obstacles: Sequence[Rect],
    route_segments: Sequence[tuple[tuple[float, float], tuple[float, float]]],
    placed: list[Rect],
) -> list[dict[str, Any]]:
    from .m7_annotation_roles import DIAMETER_ANNOTATION_SUFFIX

    routes = {str(row["engineering_id"]): row for row in plan.routing}
    rows: list[dict[str, Any]] = []
    for connection in sorted(plan.connections, key=lambda item: item.connection_id):
        text = connection.nominal_diameter.strip()
        if not text:
            continue
        route = routes[connection.connection_id]
        points = [
            (route["x"], route["y"]),
            *[tuple(point) for point in route["ordered_waypoints"]],
        ]
        segments = sorted(
            zip(points, points[1:], strict=False),
            key=lambda segment: (
                -abs(segment[0][0] - segment[1][0]) - abs(segment[0][1] - segment[1][1]),
                segment,
            ),
        )
        extent = text_bounds(
            TextElement(
                id=connection.connection_id,
                position=Point(x=0.0, y=0.0),
                text=text,
                font_size=ANNOTATION_FONT_SIZE,
            )
        )
        width = _quantize(extent.x2 - extent.x1)
        height = _quantize(extent.y2 - extent.y1)
        chosen: Rect | None = None
        for start, end in segments:
            horizontal = abs(start[1] - end[1]) <= 1e-9
            for fraction in (0.5, 0.25, 0.75):
                center_x = _quantize(start[0] + (end[0] - start[0]) * fraction)
                center_y = _quantize(start[1] + (end[1] - start[1]) * fraction)
                if horizontal:
                    options = (
                        Rect(_quantize(center_x - width / 2), _quantize(center_y - height - ANNOTATION_CLEARANCE), width, height),
                        Rect(_quantize(center_x - width / 2), _quantize(center_y + ANNOTATION_CLEARANCE), width, height),
                    )
                else:
                    options = (
                        Rect(_quantize(center_x + ANNOTATION_CLEARANCE), _quantize(center_y - height / 2), width, height),
                        Rect(_quantize(center_x - width - ANNOTATION_CLEARANCE), _quantize(center_y - height / 2), width, height),
                    )
                chosen = next(
                    (
                        option
                        for option in options
                        if not any(option.crosses(obstacle.expanded(ANNOTATION_CLEARANCE)) for obstacle in obstacles)
                        and not any(option.crosses(other.expanded(ANNOTATION_CLEARANCE)) for other in placed)
                        and not any(
                            _segment_crosses_rect(first, second, option.expanded(ANNOTATION_CLEARANCE))
                            for first, second in route_segments
                        )
                    ),
                    None,
                )
                if chosen is not None:
                    break
            if chosen is not None:
                break
        if chosen is None:
            raise AnnotationPlacementError(
                f"diameter annotation for {connection.connection_id!r} has no clear route-side position"
            )
        placed.append(chosen)
        rows.append(
            {
                "placement_kind": "annotation",
                "engineering_id": f"{connection.connection_id}{DIAMETER_ANNOTATION_SUFFIX}",
                "x": chosen.x,
                "y": chosen.y,
                "width": chosen.width,
                "height": chosen.height,
                "ordered_waypoints": [],
            }
        )
    return rows


class SemanticLayoutGeometry:
    """Step 3, mixed into the one layout authority for the same reason step 1 is.

    A separate placer or router beside the engine would be a second geometry authority; the
    engine already knows how to place things, and this gives it one more declared stage rather
    than a competitor.
    """

    def layout_semantic_geometry(
        self,
        plan: SemanticLayoutPlan,
        snapshot: SymbolGeometrySnapshot,
        labels: Mapping[str, str] | None = None,
    ) -> SemanticLayoutPlan:
        """Materialize, bind, route and annotate a step-2 plan."""

        materialized = materialize_semantic_layout(plan, snapshot)
        routed = route_semantic_layout(materialized, snapshot)
        return annotate_semantic_layout(routed, labels or {})
