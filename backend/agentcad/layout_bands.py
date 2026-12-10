"""Deterministic functional bands and parallel-train symmetry for semantic layouts.

This is a bounded post-processing step, not a second layout engine. Existing main-chain
positions stay in place unless a relief/instrument/utility band or a genuinely shared
parallel train gives a concrete reason to move them.
"""

from __future__ import annotations

import re
from dataclasses import replace

from .auto_layout_semantic import SemanticLayoutPlan, _quantize

_RELIEF_TOKENS = ("safety", "relief", "rupture", "psv", "prv")
_UTILITY_TOKENS = ("drain", "utility", "cooling_water", "instrument_air", "flare")
_BYPASS_TOKENS = ("bypass",)


def _parallel_groups(plan: SemanticLayoutPlan) -> list[list[str]]:
    incoming: dict[str, set[str]] = {}
    outgoing: dict[str, set[str]] = {}
    for edge in plan.flow_edges:
        source, target = edge
        outgoing.setdefault(source, set()).add(target)
        incoming.setdefault(target, set()).add(source)
    groups: dict[tuple, list[str]] = {}
    symbols = dict(plan.node_symbols)
    for node_id, kind in plan.node_kinds:
        if kind != "equipment":
            continue
        match = re.match(r"^(.*?)([A-Z])$", dict((fact.engineering_id, fact.tag) for fact in plan.engineering_entities).get(node_id, ""))
        if not match or not match.group(1):
            continue
        key = (
            symbols.get(node_id, ""),
            match.group(1),
            tuple(sorted(incoming.get(node_id, set()))),
            tuple(sorted(outgoing.get(node_id, set()))),
        )
        if not key[2] and not key[3]:
            continue
        groups.setdefault(key, []).append(node_id)
    return [sorted(members) for members in groups.values() if len(members) >= 2]


def _overlap(rows: list[dict]) -> bool:
    for index, left in enumerate(rows):
        for right in rows[index + 1 :]:
            if (
                left["x"] < right["x"] + right["width"]
                and right["x"] < left["x"] + left["width"]
                and left["y"] < right["y"] + right["height"]
                and right["y"] < left["y"] + left["height"]
            ):
                return True
    return False


def apply_layout_bands(
    plan: SemanticLayoutPlan, _snapshot: object = None
) -> SemanticLayoutPlan:
    """Apply relief/instrument/utility bands and parallel-train symmetry in place."""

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
    groups = _parallel_groups(plan)
    if not relief and not instruments and not utility and not bypass and not groups:
        return plan

    rows = [dict(row) for row in plan.placement]
    by_id = {row["engineering_id"]: row for row in rows}
    if not by_id:
        return plan
    gap = 40.0
    all_instruments = {node_id for node_id, kind in plan.node_kinds if kind == "instrument"}
    main_rows = [
        row
        for row in rows
        if row["engineering_id"] not in relief | utility | bypass | all_instruments
    ]
    main_top = min((row["y"] for row in main_rows), default=0.0)
    main_bottom = max((row["y"] + row["height"] for row in main_rows), default=0.0)

    def stack_above(node_ids: set[str], upper_bottom: float) -> float:
        if not node_ids:
            return upper_bottom
        max_height = max(by_id[node_id]["height"] for node_id in node_ids)
        y = _quantize(upper_bottom - max_height - gap)
        ordered = sorted(node_ids, key=lambda item: (by_id[item]["x"], item))
        total_width = sum(by_id[node_id]["width"] for node_id in ordered) + gap * (len(ordered) - 1)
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

    def restore(node_ids: set[str], snapshot: dict[str, dict]) -> None:
        for node_id in node_ids:
            by_id[node_id].update(snapshot[node_id])

    instrument_ids = instruments - relief
    before = {node_id: dict(by_id[node_id]) for node_id in instrument_ids}
    upper = stack_above(instrument_ids, main_top)
    if _overlap(rows):
        restore(instrument_ids, before)
        upper = main_top
    before = {node_id: dict(by_id[node_id]) for node_id in bypass}
    upper = stack_above(bypass, upper)
    if _overlap(rows):
        restore(bypass, before)
        upper = main_top
    before = {node_id: dict(by_id[node_id]) for node_id in relief}
    stack_above(relief, upper)
    if _overlap(rows):
        restore(relief, before)
    before = {node_id: dict(by_id[node_id]) for node_id in utility}
    if utility:
        ordered = sorted(utility, key=lambda item: (by_id[item]["x"], item))
        total_width = sum(by_id[node_id]["width"] for node_id in ordered) + gap * (len(ordered) - 1)
        center_rows = main_rows or [by_id[node_id] for node_id in ordered]
        center_x = sum(
            row["x"] + row["width"] / 2 for row in center_rows
        ) / len(center_rows)
        x = center_x - total_width / 2
        y = _quantize(main_bottom + gap)
        for node_id in ordered:
            row = by_id[node_id]
            row["x"] = _quantize(x)
            row["y"] = y
            x += row["width"] + gap
        if _overlap(rows):
            restore(utility, before)

    for group in groups:
        members = [by_id[node_id] for node_id in group if node_id in by_id]
        if len(members) < 2:
            continue
        members.sort(key=lambda row: row["engineering_id"])
        before = {row["engineering_id"]: dict(row) for row in members}
        x = min(row["x"] for row in members)
        total_height = sum(row["height"] for row in members) + gap * (len(members) - 1)
        center = sum(row["y"] + row["height"] / 2 for row in members) / len(members)
        y = center - total_height / 2
        for row in members:
            row["x"] = _quantize(x)
            row["y"] = _quantize(y)
            y += row["height"] + gap
        if _overlap(rows):
            restore(set(before), before)

    if _overlap(rows):
        return plan
    return replace(plan, placement=tuple(rows))


__all__ = ["apply_layout_bands"]
