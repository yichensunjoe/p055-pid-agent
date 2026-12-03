"""Deterministic density assessment and optional multi-sheet pagination advice.

The planner only reports a reviewable split and reciprocal OPC identities. It never
creates, deletes or rewrites engineering objects; the caller decides whether to split.
"""

from __future__ import annotations

from dataclasses import dataclass

from .auto_layout_semantic import SemanticLayoutPlan, system_rank_lanes

DEFAULT_MAX_NODES = 24
DEFAULT_MAX_CONNECTIONS = 32


@dataclass(frozen=True)
class SheetSplit:
    sheet_id: str
    node_ids: tuple[str, ...]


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


def plan_sheet_pagination(
    plan: SemanticLayoutPlan,
    *,
    max_nodes: int = DEFAULT_MAX_NODES,
    max_connections: int = DEFAULT_MAX_CONNECTIONS,
) -> SheetPagination:
    """Return a deterministic split when the current sheet is too dense to read."""

    if max_nodes < 2 or max_connections < 1:
        raise ValueError("pagination thresholds must be positive")
    node_ids = tuple(sorted(node_id for node_id, _kind in plan.node_kinds))
    reasons: list[str] = []
    if len(node_ids) > max_nodes:
        reasons.append("NODE_COUNT_EXCEEDS_READABLE_THRESHOLD")
    if len(plan.connections) > max_connections:
        reasons.append("CONNECTION_DENSITY_EXCEEDS_READABLE_THRESHOLD")
    if not reasons:
        return SheetPagination(over_dense=False)

    ranks = {
        node_id: rank
        for node_id, rank, _lane in system_rank_lanes(node_ids, plan.flow_edges)
    }
    ordered = sorted(node_ids, key=lambda item: (ranks[item], item))
    page_count = min(
        len(ordered),
        max(
            2,
            (len(ordered) + max_nodes - 1) // max_nodes,
            (len(plan.connections) + max_connections - 1) // max_connections,
        ),
    )
    base_size, larger_sheets = divmod(len(ordered), page_count)
    sheet_rows: list[SheetSplit] = []
    offset = 0
    for index in range(page_count):
        size = base_size + (1 if index < larger_sheets else 0)
        sheet_rows.append(
            SheetSplit(
                sheet_id=f"SHEET-{index + 1:02d}",
                node_ids=tuple(ordered[offset : offset + size]),
            )
        )
        offset += size
    sheets = tuple(sheet_rows)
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
    return SheetPagination(
        over_dense=True,
        reason_codes=tuple(reasons),
        sheets=sheets,
        off_page_pairs=tuple(pairs),
    )


__all__ = [
    "DEFAULT_MAX_CONNECTIONS",
    "DEFAULT_MAX_NODES",
    "OffPagePair",
    "SheetPagination",
    "SheetSplit",
    "plan_sheet_pagination",
]
