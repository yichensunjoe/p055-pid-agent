"""Read-only audit of symbol size proportions and CAD visual craftsmanship."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_MAIN_CATEGORIES = {
    "容器",
    "工艺设备",
    "换热设备",
    "泵",
    "混合设备",
    "过滤设备",
    "塔器与分离",
    "容器与储罐",
    "换热与盘管",
    "过滤与吸附",
    "尾气处理设备",
    "压缩与风机",
    "风机",
}
_VALVE_CATEGORIES = {"阀门", "阀门附件", "安全附件"}
_INLINE_VALVE_TO_MAIN_MAX_RATIO = 0.55
_VALVE_ASSEMBLY_TO_MAIN_MAX_RATIO = 0.75
_OPC_MAX_HEIGHT = 32.0
_OPC_MIN_ASPECT_RATIO = 3.0
_MAX_SHAPES_PER_SYMBOL = 25
_M7_FROZEN_EXEMPT_KEYS = frozenset(
    {
        "buffer_tank",
        "cylinder_vessel",
        "fractionation_column",
        "positive_displacement_pump",
    }
)
_OPEN_FITTING_EXEMPT_KEYS = frozenset(
    {
        "blind_flange",
        "flange_pair",
        "flexible_hose",
        "line_break",
        "orifice_plate",
        "pipe_cross",
        "pipe_tee",
        "vent_to_atmosphere",
    }
)
_CATALOG_NAMES = (
    "symbols.json",
    "standard_symbols.json",
    "flow_symbols.json",
    "gas_system_symbols.json",
)


def _is_opc_symbol(symbol: dict[str, Any]) -> bool:
    key = str(symbol.get("key", ""))
    metadata = symbol.get("metadata") or {}
    return key.startswith("off_page_connector") or metadata.get("capability") == "opc"


def _groups(symbols: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    groups: dict[str, list[dict[str, Any]]] = {
        "main": [],
        "valve": [],
        "instrument": [],
        "other": [],
    }
    for symbol in symbols:
        category = symbol.get("category", "")
        if category in _MAIN_CATEGORIES:
            group = "main"
        elif category in _VALVE_CATEGORIES:
            group = "valve"
        elif category == "仪表":
            group = "instrument"
        else:
            group = "other"
        groups[group].append(symbol)
    return groups


def _audit_catalog(path: Path) -> dict[str, Any]:
    symbols = json.loads(path.read_text(encoding="utf-8"))["symbols"]
    groups = _groups(symbols)
    dimensions = {
        group: {
            "count": len(items),
            "min": min((max(item["width"], item["height"]) for item in items), default=0),
            "max": max((max(item["width"], item["height"]) for item in items), default=0),
        }
        for group, items in groups.items()
    }
    by_category: dict[str, dict[str, float]] = {}
    for item in symbols:
        category = item.get("category", "")
        dimension = max(item["width"], item["height"])
        current = by_category.setdefault(
            category, {"count": 0, "min": dimension, "max": dimension}
        )
        current["count"] += 1
        current["min"] = min(current["min"], dimension)
        current["max"] = max(current["max"], dimension)
    outliers: list[dict[str, Any]] = []
    main_max = dimensions["main"]["max"]
    valve_max = dimensions["valve"]["max"]
    for group in ("valve", "instrument"):
        for item in groups[group]:
            dimension = max(item["width"], item["height"])
            if main_max and dimension > main_max:
                outliers.append(
                    {
                        "symbol_key": item["key"],
                        "category": item.get("category", ""),
                        "dimension": dimension,
                        "main_equipment_max": main_max,
                        "reason": f"{group} symbol exceeds the largest main-equipment dimension",
                        "migration_required": True,
                    }
                )
            elif group == "valve" and main_max:
                ratio_cap = (
                    _INLINE_VALVE_TO_MAIN_MAX_RATIO
                    if item.get("category") == "阀门"
                    else _VALVE_ASSEMBLY_TO_MAIN_MAX_RATIO
                )
                if dimension > main_max * ratio_cap:
                    outliers.append(
                        {
                            "symbol_key": item["key"],
                            "category": item.get("category", ""),
                            "dimension": dimension,
                            "main_equipment_max": main_max,
                            "reason": (
                                f"valve dimension exceeds {int(ratio_cap * 100)}% "
                                "of the largest main-equipment dimension"
                            ),
                            "migration_required": True,
                        }
                    )
    if valve_max:
        for item in groups["instrument"]:
            dimension = max(item["width"], item["height"])
            if dimension > valve_max:
                outliers.append(
                    {
                        "symbol_key": item["key"],
                        "category": item.get("category", ""),
                        "dimension": dimension,
                        "valve_max": valve_max,
                        "reason": "instrument exceeds the largest valve dimension",
                        "migration_required": True,
                    }
                )
    for item in symbols:
        if not _is_opc_symbol(item):
            continue
        width = float(item["width"])
        height = float(item["height"])
        aspect = width / max(height, 1e-6)
        if height > _OPC_MAX_HEIGHT or aspect < _OPC_MIN_ASPECT_RATIO:
            outliers.append(
                {
                    "symbol_key": item["key"],
                    "category": item.get("category", ""),
                    "dimension": max(width, height),
                    "width": width,
                    "height": height,
                    "aspect_ratio": round(aspect, 3),
                    "reason": (
                        "off-page connector exceeds compact flag height or slender aspect ratio"
                    ),
                    "migration_required": True,
                }
            )
    return {
        "catalog": path.name,
        "dimensions": dimensions,
        "by_category": by_category,
        "outliers": outliers,
    }


def audit_symbol_proportions() -> dict[str, Any]:
    root = Path(__file__).with_name("data")
    catalogs = [_audit_catalog(root / name) for name in _CATALOG_NAMES]
    return {
        "read_only": True,
        "catalogs": catalogs,
        "migration_candidates": [
            {"catalog": catalog["catalog"], **outlier}
            for catalog in catalogs
            for outlier in catalog["outliers"]
        ],
    }


def audit_symbol_visual_craftsmanship() -> dict[str, Any]:
    """Read-only CAD visual quality audit across all 4 builtin symbol catalogs.

    Verifies that every non-frozen symbol meets DTTN CAD visual craftsmanship rules:
    - zero >25-segment DWG hairball clutter (`cluttered_symbols == []`),
    - opaque `#FFFFFF` body masking on closed equipment, valves, instruments, OPCs,
      and schematic shapes (`missing_white_mask == []`),
    - dual-layer CAD stroke hierarchy with fine `0.70..1.0` internal strokes
      (`missing_fine_stroke == []`).
    """
    root = Path(__file__).with_name("data")
    cluttered_symbols: list[dict[str, Any]] = []
    missing_white_mask: list[dict[str, Any]] = []
    missing_fine_stroke: list[dict[str, Any]] = []
    total_checked = 0

    for catalog_name in _CATALOG_NAMES:
        symbols = json.loads((root / catalog_name).read_text(encoding="utf-8"))["symbols"]
        for item in symbols:
            key = str(item["key"])
            total_checked += 1
            shapes = item.get("shapes") or []
            if len(shapes) > _MAX_SHAPES_PER_SYMBOL:
                cluttered_symbols.append(
                    {
                        "catalog": catalog_name,
                        "symbol_key": key,
                        "shape_count": len(shapes),
                    }
                )
            if key in _M7_FROZEN_EXEMPT_KEYS or key in _OPEN_FITTING_EXEMPT_KEYS:
                continue
            has_white = any(shape.get("fill") == "#FFFFFF" for shape in shapes)
            if not has_white:
                missing_white_mask.append(
                    {
                        "catalog": catalog_name,
                        "symbol_key": key,
                        "category": item.get("category", ""),
                    }
                )
            has_fine = any(
                isinstance(shape.get("stroke_width"), (int, float))
                and not isinstance(shape.get("stroke_width"), bool)
                and 0.70 <= float(shape["stroke_width"]) <= 1.0
                for shape in shapes
            )
            if not has_fine:
                missing_fine_stroke.append(
                    {
                        "catalog": catalog_name,
                        "symbol_key": key,
                        "category": item.get("category", ""),
                    }
                )

    return {
        "read_only": True,
        "total_symbols": total_checked,
        "max_shapes_limit": _MAX_SHAPES_PER_SYMBOL,
        "cluttered_symbols": cluttered_symbols,
        "missing_white_mask": missing_white_mask,
        "missing_fine_stroke": missing_fine_stroke,
    }


__all__ = ["audit_symbol_proportions", "audit_symbol_visual_craftsmanship"]
