"""Deterministic density assessment and subsystem-balanced multi-sheet pagination.

The planner only reports a reviewable split and reciprocal OPC identities. It never
creates, deletes or rewrites engineering objects; the caller decides whether to split.
For DTTN framed engineering drawings (`paper_size="A0" | "A1" | "A2" | "A3"`), splits
are balanced across connected process subsystems for A0/A1 capacity (10–18 major
equipment units on A0, 6–12 on A1) and strictly forbid stub sheets with <= 2 major
equipment units or pure OPC->OPC pass-through sheets.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from math import ceil
from typing import Literal

from .auto_layout_semantic import SemanticLayoutPlan, system_rank_lanes

DEFAULT_MAX_NODES = 24
DEFAULT_MAX_CONNECTIONS = 32
DEFAULT_DTTN_PAPER_SIZE: Literal["A0", "A1"] = "A0"

DttnPaginationPaperSize = Literal["A0", "A1", "A2", "A3"]


@dataclass(frozen=True)
class PaperPaginationProfile:
    paper_size: DttnPaginationPaperSize
    target_min_major_equipment: int
    max_major_equipment: int
    max_nodes: int
    max_connections: int
    min_major_equipment_per_sheet: int = 3


PAPER_PAGINATION_PROFILES: dict[DttnPaginationPaperSize, PaperPaginationProfile] = {
    "A0": PaperPaginationProfile(
        paper_size="A0",
        target_min_major_equipment=10,
        max_major_equipment=18,
        max_nodes=140,
        max_connections=180,
        min_major_equipment_per_sheet=3,
    ),
    "A1": PaperPaginationProfile(
        paper_size="A1",
        target_min_major_equipment=6,
        max_major_equipment=12,
        max_nodes=96,
        max_connections=125,
        min_major_equipment_per_sheet=3,
    ),
    "A2": PaperPaginationProfile(
        paper_size="A2",
        target_min_major_equipment=4,
        max_major_equipment=8,
        max_nodes=56,
        max_connections=72,
        min_major_equipment_per_sheet=3,
    ),
    "A3": PaperPaginationProfile(
        paper_size="A3",
        target_min_major_equipment=3,
        max_major_equipment=5,
        max_nodes=32,
        max_connections=42,
        min_major_equipment_per_sheet=3,
    ),
}

_AUXILIARY_SYMBOL_KEYS = frozenset(
    {
        "pipe_tee",
        "reducer",
        "eccentric_reducer",
        "concentric_reducer",
        "flange",
        "blind_flange",
        "spectacle_blind",
        "restriction_orifice",
        "orifice_plate",
        "steam_trap",
        "sight_glass",
        "y_strainer",
        "t_strainer",
        "strainer",
        "sample_point",
        "drain_funnel",
        "vent_silencer",
        "flame_arrestor",
    }
)


@dataclass(frozen=True)
class SheetSplit:
    sheet_id: str
    node_ids: tuple[str, ...]
    major_equipment_count: int = 0


@dataclass(frozen=True)
class OffPagePair:
    connection_id: str
    source_sheet_id: str
    target_sheet_id: str
    out_id: str
    in_id: str


@dataclass(frozen=True)
class SheetPagination:
    over_dense: bool
    reason_codes: tuple[str, ...] = ()
    sheets: tuple[SheetSplit, ...] = ()
    off_page_pairs: tuple[OffPagePair, ...] = ()


def is_opc_symbol_key(symbol_key: str) -> bool:
    return symbol_key.startswith("off_page_connector")


def is_major_process_equipment(kind: str, symbol_key: str) -> bool:
    """Return True for primary process equipment units (excluding OPCs, instruments, valves, fittings)."""

    if kind == "instrument":
        return False
    lowered = symbol_key.strip().casefold()
    if not lowered or is_opc_symbol_key(lowered):
        return False
    if lowered in _AUXILIARY_SYMBOL_KEYS:
        return False
    if "valve" in lowered or lowered.endswith("_tee") or "instrument" in lowered:
        return False
    if "transmitter" in lowered or "indicator" in lowered or "controller" in lowered:
        return False
    return True


def _build_off_page_pairs(
    plan: SemanticLayoutPlan,
    sheets: tuple[SheetSplit, ...],
) -> tuple[OffPagePair, ...]:
    sheet_of = {
        node_id: sheet.sheet_id
        for sheet in sheets
        for node_id in sheet.node_ids
    }
    pairs: list[OffPagePair] = []
    for edge in sorted(plan.connections, key=lambda item: item.connection_id):
        source_sheet = sheet_of[edge.source_engineering_id]
        target_sheet = sheet_of[edge.target_engineering_id]
        if source_sheet == target_sheet:
            continue
        pair_id = f"OPC-{edge.connection_id}"
        pairs.append(
            OffPagePair(
                connection_id=edge.connection_id,
                source_sheet_id=source_sheet,
                target_sheet_id=target_sheet,
                out_id=f"{pair_id}-OUT",
                in_id=f"{pair_id}-IN",
            )
        )
    return tuple(pairs)


def _select_subsystem_cuts(
    ordered_major: list[str],
    page_count: int,
    min_major: int,
    ranks: dict[str, int],
    systems: dict[str, str],
    undirected_adj: dict[str, set[str]],
) -> list[list[str]]:
    """Partition ordered major equipment into balanced connected functional stages."""

    total = len(ordered_major)
    if page_count <= 1 or total < 2 * min_major:
        return [ordered_major]

    target = total / page_count
    cuts: list[int] = []
    prev_cut = 0

    for split_idx in range(1, page_count):
        remaining_pages = page_count - split_idx
        ideal = round(split_idx * target)
        low = max(prev_cut + min_major, ideal - max(2, int(target * 0.35)))
        high = min(total - remaining_pages * min_major, ideal + max(2, int(target * 0.35)))
        if low > high:
            low = prev_cut + min_major
            high = total - remaining_pages * min_major

        best_cut = min(max(ideal, low), high)
        best_cost: tuple[float, int] | None = None
        for candidate in range(low, high + 1):
            left_set = set(ordered_major[prev_cut:candidate])
            right_set = set(ordered_major[candidate:])
            cross_edges = sum(
                1
                for u in left_set
                for v in undirected_adj.get(u, ())
                if v in right_set
            )
            same_rank_split = (
                1
                if ranks[ordered_major[candidate - 1]] == ranks[ordered_major[candidate]]
                and systems.get(ordered_major[candidate - 1]) == systems.get(ordered_major[candidate])
                else 0
            )
            system_boundary_bonus = (
                -1.5
                if systems.get(ordered_major[candidate - 1]) != systems.get(ordered_major[candidate])
                else 0.0
            )
            imbalance = abs((candidate - prev_cut) - (total - prev_cut) / (remaining_pages + 1))
            score = same_rank_split * 8.0 + cross_edges * 1.5 + imbalance * 1.2 + system_boundary_bonus
            cost = (round(score, 6), abs(candidate - ideal))
            if best_cost is None or cost < best_cost:
                best_cost = cost
                best_cut = candidate
        cuts.append(best_cut)
        prev_cut = best_cut

    boundaries = [0, *cuts, total]
    return [ordered_major[boundaries[i] : boundaries[i + 1]] for i in range(len(boundaries) - 1)]


def _attach_ancillary_nodes(
    plan: SemanticLayoutPlan,
    major_groups: list[list[str]],
    all_node_ids: tuple[str, ...],
    ranks: dict[str, int],
) -> list[tuple[str, ...]]:
    """Attach valves, tees, instruments, and boundary OPCs to their host major subsystem sheet."""

    sheet_index_of: dict[str, int] = {}
    for idx, group in enumerate(major_groups):
        for nid in group:
            sheet_index_of[nid] = idx

    entity_hosts = {
        entity.engineering_id: entity.host_engineering_id
        for entity in plan.engineering_entities
        if entity.host_engineering_id
    }
    adj: dict[str, list[str]] = defaultdict(list)
    for edge in sorted(plan.connections, key=lambda item: item.connection_id):
        u, v = edge.source_engineering_id, edge.target_engineering_id
        adj[u].append(v)
        adj[v].append(u)

    unassigned = [nid for nid in all_node_ids if nid not in sheet_index_of]
    # 1. Explicit host_engineering_id binding first
    for nid in list(unassigned):
        host = entity_hosts.get(nid)
        if host and host in sheet_index_of:
            sheet_index_of[nid] = sheet_index_of[host]
            unassigned.remove(nid)

    # 2. Shortest undirected graph distance to an assigned major equipment node
    for nid in unassigned:
        visited = {nid}
        queue: deque[str] = deque([nid])
        found_sheets: list[int] = []
        while queue and not found_sheets:
            for _ in range(len(queue)):
                curr = queue.popleft()
                for nxt in sorted(adj.get(curr, ())):
                    if nxt in sheet_index_of and nxt in {m for g in major_groups for m in g}:
                        found_sheets.append(sheet_index_of[nxt])
                    elif nxt not in visited:
                        visited.add(nxt)
                        queue.append(nxt)
        if found_sheets:
            # Deterministic tie-break: keep inline boundary/valve with upstream sheet
            sheet_index_of[nid] = min(found_sheets)
        else:
            # Disconnected ancillary / pure OPC->OPC sub-component: absorb into nearest-rank
            # major sheet so pure OPC->OPC pass-through empty sheets can NEVER be emitted.
            node_rank = ranks.get(nid, 0)
            best_idx = min(
                range(len(major_groups)),
                key=lambda i: min(abs(ranks.get(m, 0) - node_rank) for m in major_groups[i]),
            )
            sheet_index_of[nid] = best_idx

    buckets: list[list[str]] = [[] for _ in major_groups]
    for nid in sorted(all_node_ids, key=lambda item: (ranks.get(item, 0), item)):
        buckets[sheet_index_of[nid]].append(nid)
    return [tuple(bucket) for bucket in buckets]


def plan_sheet_pagination(
    plan: SemanticLayoutPlan,
    *,
    max_nodes: int = DEFAULT_MAX_NODES,
    max_connections: int = DEFAULT_MAX_CONNECTIONS,
    paper_size: DttnPaginationPaperSize | None = None,
    max_major_equipment: int | None = None,
    forbid_stub_sheets: bool | None = None,
) -> SheetPagination:
    """Return a deterministic split when the current sheet exceeds readable capacity.

    When ``paper_size`` is set (e.g. ``"A0"`` or ``"A1"``), thresholds default to DTTN
    engineering sheet capacities (10–18 major equipment units on A0, 6–12 on A1),
    splits follow connected functional stages, and stub sheets with ``<= 2`` major
    equipment units or pure ``OPC -> OPC`` pass-throughs are strictly forbidden.
    """

    profile = PAPER_PAGINATION_PROFILES[paper_size] if paper_size is not None else None
    eff_max_nodes = (
        profile.max_nodes
        if profile is not None and max_nodes == DEFAULT_MAX_NODES
        else max_nodes
    )
    eff_max_connections = (
        profile.max_connections
        if profile is not None and max_connections == DEFAULT_MAX_CONNECTIONS
        else max_connections
    )
    eff_max_major = (
        max_major_equipment
        if max_major_equipment is not None
        else (profile.max_major_equipment if profile is not None else None)
    )
    if eff_max_nodes < 2 or eff_max_connections < 1:
        raise ValueError("pagination thresholds must be positive")
    if eff_max_major is not None and eff_max_major < 3:
        raise ValueError("max_major_equipment must be at least 3 to prevent <=2 equipment stub sheets")

    node_ids = tuple(sorted(node_id for node_id, _kind in plan.node_kinds))
    kind_map = dict(plan.node_kinds)
    symbol_map = dict(plan.node_symbols)
    major_ids = [
        nid
        for nid in node_ids
        if is_major_process_equipment(kind_map.get(nid, "equipment"), symbol_map.get(nid, ""))
    ]

    strict_anti_stub = (
        forbid_stub_sheets
        if forbid_stub_sheets is not None
        else (
            paper_size is not None
            or max_major_equipment is not None
            or len(major_ids) != len(node_ids)
        )
    )
    min_major = profile.min_major_equipment_per_sheet if profile is not None else 3

    reasons: list[str] = []
    if eff_max_major is not None and len(major_ids) > eff_max_major:
        reasons.append("MAJOR_EQUIPMENT_EXCEEDS_SHEET_CAPACITY")
    if len(node_ids) > eff_max_nodes:
        reasons.append("NODE_COUNT_EXCEEDS_READABLE_THRESHOLD")
    if len(plan.connections) > eff_max_connections:
        reasons.append("CONNECTION_DENSITY_EXCEEDS_READABLE_THRESHOLD")
    if not reasons:
        return SheetPagination(over_dense=False)

    # Hard anti-fragmentation rule: if total major equipment cannot form at least two
    # valid subsystem sheets (> 2 major equipment each), never shatter into stub pages.
    if strict_anti_stub and len(major_ids) < 2 * min_major:
        return SheetPagination(over_dense=False)

    ranks = {
        node_id: rank
        for node_id, rank, _lane in system_rank_lanes(node_ids, plan.flow_edges)
    }

    if not strict_anti_stub:
        # Legacy homogeneous node-slice path (preserves exact behavior for explicit
        # sub-3 connection thresholds such as max_connections=1 in historical tests).
        ordered = sorted(node_ids, key=lambda item: (ranks[item], item))
        raw_page_count = min(
            len(ordered),
            max(
                2,
                (len(ordered) + eff_max_nodes - 1) // eff_max_nodes,
                (len(plan.connections) + eff_max_connections - 1) // eff_max_connections,
            ),
        )
        if eff_max_connections >= min_major and len(ordered) >= 2 * min_major:
            page_count = min(raw_page_count, len(ordered) // min_major)
        else:
            page_count = raw_page_count
        base_size, larger_sheets = divmod(len(ordered), page_count)
        sheet_rows: list[SheetSplit] = []
        offset = 0
        for index in range(page_count):
            size = base_size + (1 if index < larger_sheets else 0)
            slice_nodes = tuple(ordered[offset : offset + size])
            major_cnt = sum(1 for nid in slice_nodes if nid in set(major_ids))
            sheet_rows.append(
                SheetSplit(
                    sheet_id=f"SHEET-{index + 1:02d}",
                    node_ids=slice_nodes,
                    major_equipment_count=major_cnt,
                )
            )
            offset += size
        sheets = tuple(sheet_rows)
        return SheetPagination(
            over_dense=True,
            reason_codes=tuple(reasons),
            sheets=sheets,
            off_page_pairs=_build_off_page_pairs(plan, sheets),
        )

    # DTTN subsystem-balanced A0/A1 split:
    system_order_map = {
        sys.system_id: (sys.order, idx)
        for idx, sys in enumerate(plan.engineering_systems)
    }
    entity_system = {
        ent.engineering_id: ent.system_id
        for ent in plan.engineering_entities
    }
    ordered_major = sorted(
        major_ids,
        key=lambda nid: (
            system_order_map.get(entity_system.get(nid, ""), (0, 0)),
            ranks[nid],
            nid,
        ),
    )
    major_cap = eff_max_major or max(min_major, eff_max_nodes)
    desired_pages = max(
        2,
        ceil(len(ordered_major) / major_cap),
        ceil(len(node_ids) / eff_max_nodes),
        ceil(len(plan.connections) / eff_max_connections),
    )
    max_legal_pages = max(2, len(ordered_major) // min_major)
    page_count = min(desired_pages, max_legal_pages)

    major_set = set(ordered_major)
    undirected_major_adj: dict[str, set[str]] = defaultdict(set)
    # Build direct + 2-hop (across a single inline valve/tee) major-equipment adjacency
    full_adj: dict[str, set[str]] = defaultdict(set)
    for edge in plan.connections:
        u, v = edge.source_engineering_id, edge.target_engineering_id
        full_adj[u].add(v)
        full_adj[v].add(u)
    for m in ordered_major:
        for nb in full_adj.get(m, ()):
            if nb in major_set and nb != m:
                undirected_major_adj[m].add(nb)
            elif nb not in major_set:
                for nb2 in full_adj.get(nb, ()):
                    if nb2 in major_set and nb2 != m:
                        undirected_major_adj[m].add(nb2)

    major_groups = _select_subsystem_cuts(
        ordered_major,
        page_count,
        min_major,
        ranks,
        entity_system,
        undirected_major_adj,
    )
    grouped_nodes = _attach_ancillary_nodes(plan, major_groups, node_ids, ranks)
    sheet_rows = [
        SheetSplit(
            sheet_id=f"SHEET-{index + 1:02d}",
            node_ids=bucket,
            major_equipment_count=len(major_groups[index]),
        )
        for index, bucket in enumerate(grouped_nodes)
    ]
    sheets = tuple(sheet_rows)
    return SheetPagination(
        over_dense=True,
        reason_codes=tuple(reasons),
        sheets=sheets,
        off_page_pairs=_build_off_page_pairs(plan, sheets),
    )


def plan_dttn_sheet_pagination(
    plan: SemanticLayoutPlan,
    *,
    paper_size: DttnPaginationPaperSize = DEFAULT_DTTN_PAPER_SIZE,
) -> SheetPagination:
    """Subsystem-balanced pagination targeting DTTN A0/A1 engineering sheets by default."""

    return plan_sheet_pagination(
        plan,
        paper_size=paper_size,
        forbid_stub_sheets=True,
    )


__all__ = [
    "DEFAULT_DTTN_PAPER_SIZE",
    "DEFAULT_MAX_CONNECTIONS",
    "DEFAULT_MAX_NODES",
    "DttnPaginationPaperSize",
    "OffPagePair",
    "PAPER_PAGINATION_PROFILES",
    "PaperPaginationProfile",
    "SheetPagination",
    "SheetSplit",
    "is_major_process_equipment",
    "is_opc_symbol_key",
    "plan_dttn_sheet_pagination",
    "plan_sheet_pagination",
]
