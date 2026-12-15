"""Deterministic functional bands, parallel-train symmetry, and S-fold wrapping.

This is a bounded post-processing step, not a second layout engine. Existing main-chain
positions stay in place unless a relief/instrument/utility band, a genuinely shared
parallel train, or an ultra-long horizontal chain (>10 ranks) gives a concrete reason
to organize them.
"""

from __future__ import annotations

import re
from dataclasses import replace
from math import ceil
from typing import Literal

from .auto_layout_semantic import SemanticLayoutPlan, _quantize

_RELIEF_TOKENS = ("safety", "relief", "rupture", "psv", "prv")
_UTILITY_TOKENS = ("drain", "utility", "cooling_water", "instrument_air", "flare")
_BYPASS_TOKENS = ("bypass",)
_S_FOLD_MIN_COLUMNS = 11
_S_FOLD_MIN_FLOW_WIDTH = 2200.0
_S_FOLD_TIER_CORRIDOR_GAP = 220.0

_ALPHA_TAIL_RE = re.compile(r"^(.+?)[-_]?([A-Z])$")
_NUMERIC_TAIL_RE = re.compile(r"^(.+?)[-_]0*(\d{1,2})$")
_EMBEDDED_ALPHA_RE = re.compile(r"^(.+?)[-_]([A-Z])[-_](.+)$")


def _train_tag_stem(tag: str) -> tuple[str, str] | None:
    """Extract ``(stem, train_token)`` for A/B or -01/-02 parallel unit tags."""

    cleaned = tag.strip()
    if not cleaned:
        return None
    alpha_tail = _ALPHA_TAIL_RE.match(cleaned)
    if alpha_tail and alpha_tail.group(1) and any(ch.isdigit() or ch in "-_" for ch in alpha_tail.group(1)):
        return (alpha_tail.group(1).rstrip("-_"), alpha_tail.group(2))
    numeric_tail = _NUMERIC_TAIL_RE.match(cleaned)
    if numeric_tail and numeric_tail.group(1):
        return (numeric_tail.group(1).rstrip("-_"), f"{int(numeric_tail.group(2)):02d}")
    embedded_alpha = _EMBEDDED_ALPHA_RE.match(cleaned)
    if embedded_alpha:
        return (f"{embedded_alpha.group(1)}-{embedded_alpha.group(3)}", embedded_alpha.group(2))
    return None


def _serial_train_anchors(
    node_id: str,
    incoming: dict[str, set[str]],
    outgoing: dict[str, set[str]],
    equipment_ids: set[str],
) -> tuple[tuple[str, ...], tuple[str, ...], int]:
    """Walk through 1-in-1-out serial inline equipment/valves to find shared manifold anchors."""

    def is_serial_link(candidate: str) -> bool:
        return (
            candidate in equipment_ids
            and len(incoming.get(candidate, set())) == 1
            and len(outgoing.get(candidate, set())) == 1
        )

    steps_up = 0
    curr = node_id
    visited_up = {node_id}
    while len(incoming.get(curr, set())) == 1:
        pred = next(iter(incoming[curr]))
        if pred in visited_up or not is_serial_link(pred) or steps_up >= 6:
            break
        visited_up.add(pred)
        curr = pred
        steps_up += 1
    up_anchors = tuple(sorted(incoming.get(curr, set())))

    steps_down = 0
    curr_d = node_id
    visited_down = {node_id}
    while len(outgoing.get(curr_d, set())) == 1:
        succ = next(iter(outgoing[curr_d]))
        if succ in visited_down or not is_serial_link(succ) or steps_down >= 6:
            break
        visited_down.add(succ)
        curr_d = succ
        steps_down += 1
    down_anchors = tuple(sorted(outgoing.get(curr_d, set())))
    return (up_anchors, down_anchors, steps_up)


def _parallel_groups_with_anchors(
    plan: SemanticLayoutPlan,
) -> list[tuple[tuple[tuple[str, ...], tuple[str, ...]], int, list[str]]]:
    kinds = dict(plan.node_kinds)
    equipment_ids = {node_id for node_id, kind in plan.node_kinds if kind == "equipment"}
    incoming: dict[str, set[str]] = {}
    outgoing: dict[str, set[str]] = {}
    for source, target in plan.flow_edges:
        if kinds.get(source) == "instrument" or kinds.get(target) == "instrument":
            continue
        outgoing.setdefault(source, set()).add(target)
        incoming.setdefault(target, set()).add(source)

    tags = {fact.engineering_id: fact.tag for fact in plan.engineering_entities}
    symbols = dict(plan.node_symbols)
    groups: dict[tuple, list[tuple[str, str]]] = {}
    for node_id, kind in plan.node_kinds:
        if kind != "equipment":
            continue
        parsed = _train_tag_stem(tags.get(node_id, ""))
        if parsed is None:
            continue
        stem, train_token = parsed
        up_anchors, down_anchors, stage_offset = _serial_train_anchors(
            node_id, incoming, outgoing, equipment_ids
        )
        if not up_anchors and not down_anchors:
            continue
        key = (
            symbols.get(node_id, ""),
            stem,
            up_anchors,
            down_anchors,
            stage_offset,
        )
        groups.setdefault(key, []).append((train_token, node_id))

    result: list[tuple[tuple[tuple[str, ...], tuple[str, ...]], int, list[str]]] = []
    for key, members in sorted(groups.items(), key=lambda item: (item[0][4], item[0][1], item[0][0])):
        if len(members) < 2:
            continue
        ordered_members = [
            nid for _, nid in sorted(members, key=lambda item: (item[0], item[1]))
        ]
        if len(set(ordered_members)) < 2:
            continue
        result.append(((key[2], key[3]), key[4], ordered_members))
    return result


def _parallel_groups(plan: SemanticLayoutPlan) -> list[list[str]]:
    return [sorted(members) for _anchors, _stage, members in _parallel_groups_with_anchors(plan)]


def _overlap(rows: list[dict]) -> bool:
    if len(rows) < 2:
        return False
    ordered = sorted(rows, key=lambda r: r["x"])
    n = len(ordered)
    for index in range(n):
        left = ordered[index]
        lx2 = left["x"] + left["width"]
        ly1 = left["y"]
        ly2 = ly1 + left["height"]
        for j in range(index + 1, n):
            right = ordered[j]
            if right["x"] >= lx2:
                break
            if ly1 < right["y"] + right["height"] and right["y"] < ly2:
                return True
    return False


def _apply_s_fold_wrapping(
    plan: SemanticLayoutPlan,
    rows: list[dict],
    *,
    fold_mode: Literal["tier_wrap", "serpentine"] = "tier_wrap",
) -> list[dict]:
    """Fold ultra-long left-to-right chains (>10 columns & >2200px) into 2-3 horizontal spines."""

    if (
        plan.intent.primary_flow_direction != "left_to_right"
        or plan.intent.preferred_aspect_class == "extra_wide"
        or len(plan.systems_in_reading_order) != 1
        or len(rows) < _S_FOLD_MIN_COLUMNS
    ):
        return rows

    by_id = {row["engineering_id"]: row for row in rows}
    hosts = {
        fact.engineering_id: fact.host_engineering_id
        for fact in plan.engineering_entities
        if fact.host_engineering_id and fact.host_engineering_id in by_id
    }
    anchor_nodes = [row for row in rows if row["engineering_id"] not in hosts]
    if not anchor_nodes:
        return rows

    min_x = min(row["x"] for row in anchor_nodes)
    max_right = max(row["x"] + row["width"] for row in anchor_nodes)
    if max_right - min_x < _S_FOLD_MIN_FLOW_WIDTH:
        return rows

    # Cluster non-hosted nodes into x-rank columns (within 40px x-origin tolerance).
    sorted_anchors = sorted(anchor_nodes, key=lambda r: (r["x"], r["engineering_id"]))
    columns: list[list[str]] = []
    column_xs: list[float] = []
    for row in sorted_anchors:
        if not columns or abs(row["x"] - column_xs[-1]) > 40.0:
            columns.append([row["engineering_id"]])
            column_xs.append(row["x"])
        else:
            columns[-1].append(row["engineering_id"])

    col_by_member: dict[str, list[str]] = {
        nid: col for col in columns for nid in col
    }
    for child_id, host_id in sorted(hosts.items()):
        host_col = col_by_member.get(host_id)
        if host_col is not None:
            host_col.append(child_id)

    num_cols = len(columns)
    if num_cols < _S_FOLD_MIN_COLUMNS:
        return rows

    num_tiers = 2 if num_cols <= 16 else 3
    chunk_size = ceil(num_cols / num_tiers)
    symbols = dict(plan.node_symbols)

    # Partition columns into 2 or 3 tiers, avoiding splitting immediately before an inline valve
    # when a cleaner adjacent equipment boundary is available.
    tier_slices: list[list[list[str]]] = []
    start_idx = 0
    for tier_idx in range(num_tiers):
        if tier_idx == num_tiers - 1:
            tier_slices.append(columns[start_idx:])
            break
        split_idx = min(num_cols - (num_tiers - 1 - tier_idx), start_idx + chunk_size)
        if 1 < split_idx < num_cols - 1:
            first_next = columns[split_idx][0]
            if "valve" in symbols.get(first_next, "").casefold() and split_idx + 1 < num_cols:
                split_idx += 1
        tier_slices.append(columns[start_idx:split_idx])
        start_idx = split_idx

    tier_slices = [sl for sl in tier_slices if sl]
    if len(tier_slices) < 2:
        return rows

    candidate_rows = [dict(row) for row in rows]
    cand_by_id = {row["engineering_id"]: row for row in candidate_rows}
    base_left = min(cand_by_id[nid]["x"] for col in tier_slices[0] for nid in col)
    base_right = max(
        cand_by_id[nid]["x"] + cand_by_id[nid]["width"]
        for col in tier_slices[0]
        for nid in col
    )
    prev_bottom = max(
        cand_by_id[nid]["y"] + cand_by_id[nid]["height"]
        for col in tier_slices[0]
        for nid in col
    )

    for tier_offset, tier_cols in enumerate(tier_slices[1:], start=1):
        tier_ids = [nid for col in tier_cols for nid in col]
        tier_left = min(cand_by_id[nid]["x"] for nid in tier_ids)
        tier_right = max(cand_by_id[nid]["x"] + cand_by_id[nid]["width"] for nid in tier_ids)
        tier_top = min(cand_by_id[nid]["y"] for nid in tier_ids)
        dy = _quantize(prev_bottom + _S_FOLD_TIER_CORRIDOR_GAP - tier_top)
        if fold_mode == "serpentine" and tier_offset % 2 == 1:
            # Mirror column x-positions inside [base_left, max(base_right, base_left + tier_span)]
            # so odd tiers flow right->left directly beneath the upper tier's right exit.
            mirror_right = max(base_right, base_left + (tier_right - tier_left))
            for nid in tier_ids:
                rel_x = cand_by_id[nid]["x"] - tier_left
                cand_by_id[nid]["x"] = _quantize(
                    mirror_right - rel_x - cand_by_id[nid]["width"]
                )
                cand_by_id[nid]["y"] = _quantize(cand_by_id[nid]["y"] + dy)
        else:
            dx = _quantize(base_left - tier_left)
            for nid in tier_ids:
                cand_by_id[nid]["x"] = _quantize(cand_by_id[nid]["x"] + dx)
                cand_by_id[nid]["y"] = _quantize(cand_by_id[nid]["y"] + dy)
        prev_bottom = max(
            cand_by_id[nid]["y"] + cand_by_id[nid]["height"] for nid in tier_ids
        )

    if _overlap(candidate_rows):
        return rows
    return candidate_rows


def apply_layout_bands(
    plan: SemanticLayoutPlan,
    _snapshot: object = None,
    *,
    fold_mode: Literal["tier_wrap", "serpentine"] = "tier_wrap",
) -> SemanticLayoutPlan:
    """Apply relief/instrument/utility bands, parallel-train symmetry, and S-fold wrapping."""

    kinds = dict(plan.node_kinds)
    relief: set[str] = set()
    utility: set[str] = set()
    bypass: set[str] = set()
    for node_id, symbol_key in plan.node_symbols:
        lowered = symbol_key.casefold()
        if any(token in lowered for token in _RELIEF_TOKENS):
            relief.add(node_id)
        if any(token in lowered for token in _UTILITY_TOKENS):
            utility.add(node_id)
        if any(token in lowered or token in node_id.casefold() for token in _BYPASS_TOKENS):
            bypass.add(node_id)
    incident: dict[str, list] = {}
    for edge in plan.connections:
        for node_id in (edge.source_engineering_id, edge.target_engineering_id):
            incident.setdefault(node_id, []).append(edge)
    for node_id, edges in incident.items():
        if all(
            any(token in edge.medium.casefold() for token in ("relief", "vent", "flare"))
            for edge in edges
        ):
            relief.add(node_id)
        if all(
            any(token in edge.medium.casefold() for token in _UTILITY_TOKENS)
            for edge in edges
        ):
            utility.add(node_id)
    relief = {node_id for node_id in relief if kinds.get(node_id) == "equipment"}
    utility = {node_id for node_id in utility if kinds.get(node_id) == "equipment"} - relief
    bypass = {node_id for node_id in bypass if kinds.get(node_id) == "equipment"} - relief - utility
    hosted = {
        fact.engineering_id
        for fact in plan.engineering_entities
        if fact.host_engineering_id
    }
    connected_instruments = {
        node_id
        for edge in plan.connections
        for node_id in (edge.source_engineering_id, edge.target_engineering_id)
        if kinds.get(node_id) == "instrument"
    }
    instruments = {
        node_id for node_id, kind in plan.node_kinds if kind == "instrument"
    } - hosted - connected_instruments
    anchored_groups = _parallel_groups_with_anchors(plan)

    rows = [dict(row) for row in plan.placement]
    if not rows:
        return plan

    if relief or instruments or utility or bypass or anchored_groups:
        by_id = {row["engineering_id"]: row for row in rows}
        gap = 40.0
        all_instruments = {node_id for node_id, kind in plan.node_kinds if kind == "instrument"}

        def restore(node_ids: set[str], snapshot: dict[str, dict]) -> None:
            for node_id in node_ids:
                by_id[node_id].update(snapshot[node_id])

        multi_system_grouped = (
            len(plan.node_ids_by_system) >= 2 and plan.intent.grouping != "flat"
        )
        system_scopes: list[set[str]] = (
            [set(nids) for _sid, nids in plan.node_ids_by_system if nids]
            if multi_system_grouped
            else [{row["engineering_id"] for row in rows}]
        )

        # Map each utility node to its upstream non-utility anchor x when available
        upstream_x_hint: dict[str, float] = {}
        for edge in plan.connections:
            s_id, t_id = edge.source_engineering_id, edge.target_engineering_id
            if t_id in utility and s_id not in utility and s_id in by_id:
                upstream_x_hint[t_id] = by_id[s_id]["x"] + by_id[s_id]["width"] / 2

        prev_scope_bottom: float | None = None
        for scope_ids in system_scopes:
            if prev_scope_bottom is not None:
                scope_top_now = min(
                    (by_id[nid]["y"] for nid in scope_ids if nid in by_id),
                    default=0.0,
                )
                needed_shift = _quantize(max(0.0, prev_scope_bottom + 110.0 - scope_top_now))
                if needed_shift > 0:
                    for nid in scope_ids:
                        if nid in by_id:
                            by_id[nid]["y"] = _quantize(by_id[nid]["y"] + needed_shift)

            s_relief = relief & scope_ids
            s_utility = utility & scope_ids
            s_bypass = bypass & scope_ids
            s_instruments = (instruments - relief) & scope_ids
            s_rows = [by_id[nid] for nid in scope_ids if nid in by_id]
            main_rows = [
                row
                for row in s_rows
                if row["engineering_id"] not in s_relief | s_utility | s_bypass | all_instruments
            ]
            main_top = min((row["y"] for row in main_rows), default=0.0)
            main_bottom = max((row["y"] + row["height"] for row in main_rows), default=0.0)

            def stack_above(
                node_ids: set[str], upper_bottom: float, *, min_band_span: float = 0.0
            ) -> float:
                if not node_ids:
                    return upper_bottom
                max_height = max(by_id[node_id]["height"] for node_id in node_ids)
                y = _quantize(upper_bottom - max(max_height + gap, min_band_span))
                ordered = sorted(node_ids, key=lambda item: (by_id[item]["x"], item))
                total_width = sum(by_id[node_id]["width"] for node_id in ordered) + gap * (
                    len(ordered) - 1
                )
                center_x = sum(
                    by_id[node_id]["x"] + by_id[node_id]["width"] / 2 for node_id in ordered
                ) / len(ordered)
                x = center_x - total_width / 2
                for node_id in ordered:
                    row = by_id[node_id]
                    row["x"] = _quantize(x)
                    row["y"] = y
                    x += row["width"] + gap
                return y

            before = {node_id: dict(by_id[node_id]) for node_id in s_instruments}
            upper = stack_above(s_instruments, main_top)
            if _overlap(rows):
                restore(s_instruments, before)
                upper = main_top
            before = {node_id: dict(by_id[node_id]) for node_id in s_bypass}
            upper = stack_above(s_bypass, upper)
            if _overlap(rows):
                restore(s_bypass, before)
                upper = main_top
            before = {node_id: dict(by_id[node_id]) for node_id in s_relief}
            stack_above(s_relief, upper, min_band_span=125.0)
            if _overlap(rows):
                restore(s_relief, before)
            before = {node_id: dict(by_id[node_id]) for node_id in s_utility}
            if s_utility:
                ordered = sorted(s_utility, key=lambda item: (by_id[item]["x"], item))
                utility_anchor_bottom = max(
                    [
                        main_bottom,
                        *(
                            row["y"] + row["height"]
                            for row in s_rows
                            if row["engineering_id"]
                            not in s_relief | s_utility | s_bypass | s_instruments
                        ),
                    ],
                    default=0.0,
                )
                y = _quantize(utility_anchor_bottom + gap)
                if multi_system_grouped:
                    # Keep each subsystem's drain valve/tank tucked directly under its upstream host
                    cursor_r = -1e9
                    for node_id in ordered:
                        row = by_id[node_id]
                        hint_cx = upstream_x_hint.get(
                            node_id, row["x"] + row["width"] / 2
                        )
                        prop_x = _quantize(max(cursor_r, hint_cx - row["width"] / 2))
                        row["x"] = prop_x
                        row["y"] = y
                        cursor_r = prop_x + row["width"] + gap
                else:
                    total_width = sum(by_id[node_id]["width"] for node_id in ordered) + gap * (
                        len(ordered) - 1
                    )
                    center_rows = main_rows or [by_id[node_id] for node_id in ordered]
                    center_x = sum(
                        row["x"] + row["width"] / 2 for row in center_rows
                    ) / len(center_rows)
                    x = center_x - total_width / 2
                    for node_id in ordered:
                        row = by_id[node_id]
                        row["x"] = _quantize(x)
                        row["y"] = y
                        x += row["width"] + gap
                if _overlap(rows):
                    restore(s_utility, before)

            if multi_system_grouped:
                prev_scope_bottom = max(
                    (by_id[nid]["y"] + by_id[nid]["height"] for nid in scope_ids if nid in by_id),
                    default=0.0,
                )

        # Group co-trains sharing manifold anchors & train arity so serial valves and
        # main units in each parallel train share clean horizontal train centerlines.
        trains_by_manifold: dict[tuple, list[list[str]]] = {}
        for anchors, _stage, members in anchored_groups:
            present = [nid for nid in members if nid in by_id]
            if len(present) >= 2:
                trains_by_manifold.setdefault((anchors, len(present)), []).append(present)

        for (_anchors, train_count), stages in trains_by_manifold.items():
            involved = {nid for stage in stages for nid in stage}
            before = {nid: dict(by_id[nid]) for nid in involved}
            train_heights = [
                max(by_id[stage[t_idx]]["height"] for stage in stages)
                for t_idx in range(train_count)
            ]
            anchor_stage = max(
                stages,
                key=lambda st: sum(by_id[nid]["height"] for nid in st),
            )
            center = sum(
                by_id[nid]["y"] + by_id[nid]["height"] / 2 for nid in anchor_stage
            ) / train_count
            total_height = sum(train_heights) + gap * (train_count - 1)
            cursor_y = center - total_height / 2
            train_centers: list[float] = []
            for t_height in train_heights:
                train_centers.append(cursor_y + t_height / 2)
                cursor_y += t_height + gap

            for stage in stages:
                stage_x = _quantize(min(by_id[nid]["x"] for nid in stage))
                for t_idx, nid in enumerate(stage):
                    row = by_id[nid]
                    row["x"] = stage_x
                    row["y"] = _quantize(train_centers[t_idx] - row["height"] / 2)
            if _overlap(rows):
                restore(set(before), before)

    rows = _apply_s_fold_wrapping(plan, rows, fold_mode=fold_mode)
    if _overlap(rows):
        return plan
    if tuple(rows) == plan.placement:
        return plan
    return replace(plan, placement=tuple(rows))


__all__ = ["_apply_s_fold_wrapping", "_parallel_groups", "apply_layout_bands"]
