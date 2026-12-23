import json
from math import hypot
from pathlib import Path
from xml.etree import ElementTree

import pytest

from agentcad.agent_semantic_models import ReplaceSymbolOperation, SemanticTransaction
from agentcad.m7_endpoint_binding import PortBindingError, bind_endpoint
from agentcad.m7_port_selectors import parse_selector, resolve_with_selector
from agentcad.m7_symbol_geometry import (
    freeze_symbol_geometry,
    require_shapes_fit_the_intrinsic_box,
    unstroked_shape_bounds,
)
from agentcad.models import (
    ConnectorElement,
    ConnectorEndpoint,
    Document,
    Point,
    Style,
    SymbolDefinition,
    SymbolElement,
)
from agentcad.semantic_compiler_engine import SemanticTransactionCompiler
from agentcad.service import DocumentService
from agentcad.store import SQLiteDocumentStore, StoredDocument
from agentcad.svg import render_svg
from agentcad.symbol_paths import sample_symbol_path
from agentcad.symbol_proportion_audit import (
    audit_symbol_proportions,
    audit_symbol_visual_craftsmanship,
)
from agentcad.symbols import (
    HIDDEN_BUILTIN_SYMBOL_KEYS,
    SymbolCatalogLoadError,
    SymbolRegistry,
)

DATA_DIR = Path(__file__).parents[1] / "agentcad" / "data"
BUILTIN_FILES = (
    DATA_DIR / "symbols.json",
    DATA_DIR / "standard_symbols.json",
    DATA_DIR / "flow_symbols.json",
    DATA_DIR / "gas_system_symbols.json",
)

LEGACY_KEYS = {
    "ball_valve",
    "centrifugal_pump",
    "control_valve",
    "flow_indicator",
    "gas_tank",
    "gate_valve",
    "heat_exchanger",
    "heat_exchanger_horizontal_shell",
    "pressure_indicator",
    "system_interface",
    "temperature_indicator",
}

HIDDEN_DWG_GAS_KEYS = {
    "dwg_gas_control_valve_6q1c15",
    "dwg_gas_control_valve_6q3c15",
    "dwg_gas_diaphragm_actuator",
    "dwg_gas_proportioning_pump",
    "dwg_gas_field_instrument_disc",
    "dwg_gas_pressure_transmitter",
    "dwg_gas_globe_valve",
    "dwg_gas_check_valve",
    "dwg_gas_fan_blower",
    "dwg_gas_pressure_regulator",
    "dwg_gas_manual_t_handle_valve",
    "dwg_gas_vertical_diaphragm_valve",
    "dwg_gas_angle_three_way_valve",
}

HIDDEN_BUILTIN_KEYS = {
    "system_interface",
    "off_page_connector",
    "flow_transmitter",
    "level_transmitter",
    "diamond_decision",
    "parallelogram_io",
    "cube_cabinet",
    "cylinder_vessel",
    "callout_bubble",
    "block_arrow_right",
    "octagon_box",
} | HIDDEN_DWG_GAS_KEYS

REQUIRED_STANDARD_KEYS = {
    "agitator",
    "air_cooler",
    "analyzer_indicator",
    "basket_strainer",
    "blind_flange",
    "butterfly_valve",
    "check_valve",
    "condenser",
    "eccentric_reducer",
    "flame_arrester",
    "flexible_hose",
    "floor_drain",
    "globe_valve",
    "level_gauge",
    "metal_expansion_joint",
    "needle_valve",
    "off_page_connector_in",
    "off_page_connector_out",
    "orifice_plate",
    "plate_heat_exchanger",
    "positive_displacement_pump",
    "rupture_disc",
    "safety_relief_valve",
    "separator_vessel",
    "steam_trap",
    "three_way_valve",
    "temperature_element",
    "vent_to_atmosphere",
}

REQUIRED_CATEGORIES = {
    "安全附件",
    "泵",
    "管件",
    "管道附件",
    "过滤设备",
    "混合设备",
    "换热设备",
    "排放与边界",
    "边界与跨图连接",
    "容器",
    "仪表",
    "阀门",
    "风机",
}


def _load_file(path: Path) -> list[dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(payload["symbols"], list)
    return payload["symbols"]


def test_builtin_symbol_json_loads_without_duplicate_or_legacy_key_override(monkeypatch):
    monkeypatch.delenv("PID_AGENT_SYMBOL_PATHS", raising=False)
    monkeypatch.delenv("AGENTCAD_SYMBOL_PATHS", raising=False)

    builtin_entries = [_load_file(path) for path in BUILTIN_FILES]
    legacy = builtin_entries[0]
    legacy_keys = {item["key"] for item in legacy}
    nonlegacy_keys = {
        item["key"] for entries in builtin_entries[1:] for item in entries
    }
    all_entries = [item for entries in builtin_entries for item in entries]
    all_keys = [item["key"] for item in all_entries]

    assert legacy_keys == LEGACY_KEYS
    assert legacy_keys.isdisjoint(nonlegacy_keys)
    assert len(all_keys) == len(set(all_keys))
    assert all(SymbolDefinition.model_validate(item) for item in all_entries)

    registry = SymbolRegistry()
    registry_keys = {item.key for item in registry.list()}
    assert registry_keys == set(all_keys) - HIDDEN_BUILTIN_KEYS
    assert HIDDEN_BUILTIN_KEYS.isdisjoint(registry_keys)
    library = registry.get("condenser").metadata["library"]
    assert library["name"] == "P&ID-Agent 内置标准图例库"
    assert library["version"] == "2026.1"
    opc_in = registry.get("off_page_connector_in")
    opc_out = registry.get("off_page_connector_out")
    assert opc_in.metadata["library"]["name"] == "P&ID-Agent 流向与跨图连接图例"
    assert opc_in.width == opc_out.width == 108
    assert opc_in.height == opc_out.height == 26
    assert opc_in.ports[0].x == 108
    assert opc_out.ports[0].x == 0
    assert opc_in.shapes[0]["points"][2] == [108, 13]


def test_rotated_opc_keeps_embedded_direction_text_upright():
    registry = SymbolRegistry()
    definition = registry.get("off_page_connector_in")
    document = Document(
        elements=[
            SymbolElement(
                id="reverse_inlet",
                symbol_key=definition.key,
                position=Point(x=100, y=100),
                width=definition.width,
                height=definition.height,
                rotation=180,
            )
        ]
    )

    svg = render_svg(document, registry)

    assert 'transform="rotate(-180.0 50 16.5)"' in svg


def test_external_symbol_override_does_not_inherit_builtin_library_metadata(
    tmp_path: Path, monkeypatch
):
    monkeypatch.delenv("PID_AGENT_SYMBOL_PATHS", raising=False)
    monkeypatch.delenv("AGENTCAD_SYMBOL_PATHS", raising=False)
    override_path = tmp_path / "override.json"
    override_path.write_text(
        json.dumps(
            {
                "symbols": [
                    {
                        "key": "condenser",
                        "name": "单位专用冷凝器",
                        "category": "单位图例",
                        "description": "单位覆盖定义",
                        "width": 80,
                        "height": 40,
                        "ports": [],
                        "shapes": [
                            {
                                "type": "rect",
                                "x": 0,
                                "y": 0,
                                "width": 80,
                                "height": 40,
                            }
                        ],
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    overridden = SymbolRegistry(search_paths=[override_path]).get("condenser")

    assert overridden.name == "单位专用冷凝器"
    assert overridden.category == "单位图例"
    assert overridden.metadata == {}


def test_duplicate_key_in_one_symbol_file_is_rejected(tmp_path: Path):
    duplicate_path = tmp_path / "duplicate.json"
    symbol = {
        "key": "duplicate_fixture",
        "name": "重复图例",
        "category": "测试",
        "description": "用于验证同一文件内重复 key。",
        "width": 20,
        "height": 20,
        "ports": [],
        "shapes": [{"type": "line", "x1": 0, "y1": 10, "x2": 20, "y2": 10}],
    }
    duplicate_path.write_text(
        json.dumps({"symbols": [symbol, {**symbol, "name": "重复图例二"}]}),
        encoding="utf-8",
    )

    with pytest.raises(SymbolCatalogLoadError) as raised:
        SymbolRegistry(search_paths=[duplicate_path])

    assert raised.value.code == "SYMBOL_FILE_DUPLICATE_KEY"
    assert raised.value.symbol_key == "duplicate_fixture"
    assert raised.value.entry_index == 1


def test_same_key_in_separate_files_remains_a_legal_ordered_override(tmp_path: Path):
    base_path = tmp_path / "01-base.json"
    override_path = tmp_path / "02-override.json"

    def payload(name: str):
        return {
            "symbols": [
                {
                    "key": "layered_fixture",
                    "name": name,
                    "category": "测试",
                    "description": "用于验证跨文件覆盖。",
                    "width": 20,
                    "height": 20,
                    "ports": [],
                    "shapes": [
                        {"type": "line", "x1": 0, "y1": 10, "x2": 20, "y2": 10}
                    ],
                }
            ]
        }

    base_path.write_text(json.dumps(payload("基础定义")), encoding="utf-8")
    override_path.write_text(json.dumps(payload("覆盖定义")), encoding="utf-8")

    registry = SymbolRegistry(search_paths=[base_path, override_path])

    assert registry.get("layered_fixture").name == "覆盖定义"


def test_builtin_symbol_ports_are_unique_and_inside_local_geometry():
    entries = [item for path in BUILTIN_FILES for item in _load_file(path)]

    for raw in entries:
        symbol = SymbolDefinition.model_validate(raw)
        port_ids = [port.id for port in symbol.ports]
        assert len(port_ids) == len(set(port_ids)), symbol.key
        assert symbol.shapes, symbol.key
        for port in symbol.ports:
            assert 0 <= port.x <= symbol.width, (symbol.key, port.id, port.x)
            assert 0 <= port.y <= symbol.height, (symbol.key, port.id, port.y)
            assert port.name.strip(), (symbol.key, port.id)
            assert port.medium.strip(), (symbol.key, port.id)


def test_standard_library_covers_core_pid_categories_and_symbols(monkeypatch):
    monkeypatch.delenv("PID_AGENT_SYMBOL_PATHS", raising=False)
    monkeypatch.delenv("AGENTCAD_SYMBOL_PATHS", raising=False)
    registry = SymbolRegistry()
    symbols = registry.list()

    keys = {item.key for item in symbols}
    categories = {item.category for item in symbols}

    assert REQUIRED_STANDARD_KEYS <= keys
    assert REQUIRED_CATEGORIES <= categories
    assert len(symbols) >= 56


def _migration_symbol(key="company_filter", migrations=None):
    return {
        "key": key,
        "name": "单位过滤器",
        "category": "过滤设备",
        "description": "用于验证显式图例迁移。",
        "width": 100,
        "height": 60,
        "ports": [
            {"id": "in", "name": "入口", "x": 0, "y": 30, "direction": "in"},
            {"id": "out", "name": "出口", "x": 100, "y": 30, "direction": "out"},
        ],
        "shapes": [{"type": "line", "x1": 0, "y1": 30, "x2": 100, "y2": 30}],
        "metadata": {} if migrations is None else {"migrations": migrations},
    }


def _migration_catalog(tmp_path: Path, symbols):
    path = tmp_path / "company-v2.json"
    path.write_text(
        json.dumps(
            {
                "library": {"name": "单位测试图例", "version": "2"},
                "symbols": symbols,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return path


def test_explicit_symbol_migration_is_queryable_without_a_shadow_alias(tmp_path: Path):
    catalog = _migration_catalog(
        tmp_path,
        [
            _migration_symbol(
                migrations=[
                    {
                        "from": "legacy_filter",
                        "port_mapping": {"inlet": "in", "outlet": "out"},
                    }
                ]
            )
        ],
    )
    registry = SymbolRegistry(search_paths=[catalog])

    migration = registry.migration_for("legacy_filter")
    assert migration is not None
    assert migration.from_key == "legacy_filter"
    assert migration.to_key == "company_filter"
    assert migration.port_mapping == {"inlet": "in", "outlet": "out"}
    assert registry.migration_for("company_filter") is None
    assert registry.migration_for("unknown_filter") is None
    assert registry.exists("legacy_filter") is False
    with pytest.raises(KeyError):
        registry.get("legacy_filter")
    assert "legacy_filter" not in {symbol.key for symbol in registry.list()}


def test_declared_migration_uses_governed_replacement_and_undo_redo(tmp_path: Path):
    catalog = _migration_catalog(
        tmp_path,
        [
            _migration_symbol(
                migrations=[
                    {
                        "from": "legacy_filter",
                        "port_mapping": {"inlet": "in", "outlet": "out"},
                    }
                ]
            )
        ],
    )
    registry = SymbolRegistry(search_paths=[catalog])
    service = DocumentService(SQLiteDocumentStore(tmp_path / "migration.db"), registry)
    definition = registry.get("company_filter")
    legacy = SymbolElement(
        id="legacy",
        symbol_key="legacy_filter",
        position=Point(x=100, y=100),
        width=100,
        height=60,
        label="F-100",
        properties={"material": "ss316"},
    )
    current = SymbolElement(
        id="current",
        symbol_key=definition.key,
        position=Point(x=400, y=100),
        width=definition.width,
        height=definition.height,
        label="F-101",
    )
    document = Document(
        id="legacy_migration",
        name="Historical symbol migration",
        elements=[
            legacy,
            current,
            ConnectorElement(
                id="line",
                points=[Point(x=200, y=130), Point(x=400, y=130)],
                source=ConnectorEndpoint(
                    element_id="legacy",
                    port_id="outlet",
                    point=Point(x=200, y=130),
                ),
                target=ConnectorEndpoint(
                    element_id="current",
                    port_id="in",
                    point=Point(x=400, y=130),
                ),
                routing="manual",
                flow_direction="forward",
            ),
        ],
    )
    service.store.save(StoredDocument(document=document, undo_stack=[], redo_stack=[]))
    migration = registry.migration_for("legacy_filter")
    assert migration is not None

    compiled = SemanticTransactionCompiler(service).compile(
        document.id,
        SemanticTransaction(
            expected_revision=0,
            operations=[
                ReplaceSymbolOperation(
                    element_id="legacy",
                    symbol_key=migration.to_key,
                    port_mapping=migration.port_mapping,
                )
            ],
            label="Migrate company symbol v1 to v2",
        ),
    )
    assert compiled.assessment.valid, compiled.assessment.issues
    assert compiled.transaction is not None
    applied = service.apply_transaction(document.id, compiled.transaction).document

    assert applied.revision == 1
    elements = {element.id: element for element in applied.elements}
    assert elements["legacy"].symbol_key == "company_filter"
    assert elements["legacy"].properties == {"material": "ss316"}
    assert elements["legacy"].position == legacy.position
    assert elements["line"].source.port_id == "out"
    assert elements["line"].target.port_id == "in"
    assert elements["line"].points == [Point(x=200, y=130), Point(x=400, y=130)]
    assert elements["current"].symbol_key == "company_filter"
    assert "<svg" in render_svg(applied, registry)

    undone = service.undo(document.id, expected_revision=1)
    undone_elements = {element.id: element for element in undone.elements}
    assert undone.revision == 2
    assert undone_elements["legacy"].symbol_key == "legacy_filter"
    assert undone_elements["line"].source.port_id == "outlet"
    redone = service.redo(document.id, expected_revision=2)
    redone_elements = {element.id: element for element in redone.elements}
    assert redone.revision == 3
    assert redone_elements["legacy"].symbol_key == "company_filter"
    assert redone_elements["line"].source.port_id == "out"


def test_symbol_migration_rejects_duplicate_sources_and_live_key_conflicts(tmp_path: Path):
    duplicate = _migration_catalog(
        tmp_path,
        [
            _migration_symbol("filter_a", [{"from": "legacy_shared", "port_mapping": {}}]),
            _migration_symbol("filter_b", [{"from": "legacy_shared", "port_mapping": {}}]),
        ],
    )
    with pytest.raises(SymbolCatalogLoadError) as raised:
        SymbolRegistry(search_paths=[duplicate])
    assert raised.value.code == "SYMBOL_MIGRATION_CONFLICT"
    assert raised.value.symbol_key == "legacy_shared"

    live_conflict = _migration_catalog(
        tmp_path,
        [_migration_symbol(migrations=[{"from": "company_filter", "port_mapping": {}}])],
    )
    with pytest.raises(SymbolCatalogLoadError) as raised:
        SymbolRegistry(search_paths=[live_conflict])
    assert raised.value.code == "SYMBOL_MIGRATION_CONFLICT"
    assert raised.value.symbol_key == "company_filter"


def test_symbol_migration_rejects_unknown_target_ports(tmp_path: Path):
    catalog = _migration_catalog(
        tmp_path,
        [
            _migration_symbol(
                migrations=[{"from": "legacy_filter", "port_mapping": {"inlet": "missing"}}]
            )
        ],
    )

    with pytest.raises(SymbolCatalogLoadError) as raised:
        SymbolRegistry(search_paths=[catalog])

    assert raised.value.code == "SYMBOL_MIGRATION_PORT_INVALID"
    assert raised.value.symbol_key == "legacy_filter"


@pytest.fixture
def builtin_registry(monkeypatch: pytest.MonkeyPatch) -> SymbolRegistry:
    monkeypatch.delenv("PID_AGENT_SYMBOL_PATHS", raising=False)
    monkeypatch.delenv("AGENTCAD_SYMBOL_PATHS", raising=False)
    return SymbolRegistry()


def _port_contracts(registry: SymbolRegistry, key: str) -> dict[str, tuple]:
    sides = registry.port_sides(key)
    return {
        port.id: (port.x, port.y, port.direction, port.medium, sides[port.id])
        for port in registry.get(key).ports
    }


def _lines(symbol) -> list[dict]:
    return [shape for shape in symbol.shapes if shape["type"] == "line"]


def _closed_polylines(symbol) -> list[dict]:
    return [
        shape
        for shape in symbol.shapes
        if shape["type"] == "polyline" and shape.get("closed")
    ]


def test_ball_valve_gb_geometry_and_description(builtin_registry: SymbolRegistry):
    symbol = builtin_registry.get("ball_valve")

    assert (symbol.width, symbol.height) == (60, 40)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert _port_contracts(builtin_registry, "ball_valve") == {
        "in": (0.0, 20.0, "in", "process", "left"),
        "out": (60.0, 20.0, "out", "process", "right"),
    }
    triangles = sorted(
        tuple(sorted(tuple(point) for point in shape["points"]))
        for shape in _closed_polylines(symbol)
    )
    assert triangles == [
        ((15.0, 11.5), (15.0, 28.5), (30.0, 20.0)),
        ((30.0, 20.0), (45.0, 11.5), (45.0, 28.5)),
    ]
    for shape in _closed_polylines(symbol):
        assert shape.get("fill") == "#FFFFFF"
        assert shape.get("stroke_width", 1.32) == pytest.approx(1.32)

    circles = [shape for shape in symbol.shapes if shape["type"] == "circle"]
    assert len(circles) == 1
    assert (circles[0]["cx"], circles[0]["cy"], circles[0]["r"]) == (30.0, 20.0, 4.6)
    assert circles[0]["fill"] == "#FFFFFF"

    stem = [
        line
        for line in _lines(symbol)
        if line["x1"] == line["x2"] == 30.0
        and {line["y1"], line["y2"]} == {15.4, 7.5}
    ]
    assert len(stem) == 1 and stem[0]["stroke_width"] == pytest.approx(0.76)
    bar = [
        line
        for line in _lines(symbol)
        if line["y1"] == line["y2"] == 7.5 and {line["x1"], line["x2"]} == {23.0, 37.0}
    ]
    assert len(bar) == 1 and bar[0]["stroke_width"] == pytest.approx(0.76)

    assert "圆形 + 两条对角斜线" not in symbol.description
    assert "占位图例" not in symbol.description
    assert "三角" in symbol.description and "圆" in symbol.description
    assert "手柄" in symbol.description or "T" in symbol.description


def test_gate_valve_gb_geometry_and_description(builtin_registry: SymbolRegistry):
    symbol = builtin_registry.get("gate_valve")

    assert (symbol.width, symbol.height) == (60, 50)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert _port_contracts(builtin_registry, "gate_valve") == {
        "in": (0.0, 30.0, "in", "process", "left"),
        "out": (60.0, 30.0, "out", "process", "right"),
    }
    triangles = sorted(
        tuple(sorted(tuple(point) for point in shape["points"]))
        for shape in _closed_polylines(symbol)
    )
    assert triangles == [
        ((15.0, 21.5), (15.0, 38.5), (30.0, 30.0)),
        ((30.0, 30.0), (45.0, 21.5), (45.0, 38.5)),
    ]
    assert all(shape.get("fill") == "#FFFFFF" for shape in _closed_polylines(symbol))

    gate_lines = [
        line
        for line in _lines(symbol)
        if line["x1"] == line["x2"] == 30.0
        and {line["y1"], line["y2"]} == {36.0, 14.0}
    ]
    assert len(gate_lines) == 1
    assert gate_lines[0]["stroke_width"] == pytest.approx(0.76)
    handles = [
        line
        for line in _lines(symbol)
        if line["y1"] == line["y2"] == 14.0 and {line["x1"], line["x2"]} == {22.0, 38.0}
    ]
    assert len(handles) == 1

    assert "占位图例" not in symbol.description
    assert "三角" in symbol.description
    assert "闸板" in symbol.description
    assert "手轮" in symbol.description or "手柄" in symbol.description


def test_gas_tank_vessel_contract_and_description(builtin_registry: SymbolRegistry):
    symbol = builtin_registry.get("gas_tank")

    assert (symbol.width, symbol.height) == (90, 140)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert _port_contracts(builtin_registry, "gas_tank") == {
        "in": (0.0, 70.0, "in", "process", "left"),
        "out": (90.0, 70.0, "out", "process", "right"),
        "top": (45.0, 0.0, "bidirectional", "process", "top"),
        "drain": (45.0, 140.0, "out", "process", "bottom"),
    }
    paths = [shape for shape in symbol.shapes if shape["type"] == "path"]
    assert len(paths) == 1 and paths[0].get("fill") == "#FFFFFF"
    assert paths[0].get("stroke_width", 1.32) == pytest.approx(1.32)
    assert "占位图例" not in symbol.description
    assert "椭圆" in symbol.description


def test_centrifugal_pump_simplified_gb_geometry_and_ports(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("centrifugal_pump")

    assert (symbol.width, symbol.height) == (80, 70)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert _port_contracts(builtin_registry, "centrifugal_pump") == {
        "suction": (0.0, 38.0, "in", "process", "left"),
        "discharge": (48.0, 0.0, "out", "process", "top"),
        "tap_pt": (58.0, 18.0, "bidirectional", "instrument", "interior"),
    }
    assert "占位图例" not in symbol.description
    assert "GB/T" in symbol.description

    assert [shape for shape in symbol.shapes if shape["type"] == "path"] == []
    circles = [shape for shape in symbol.shapes if shape["type"] == "circle"]
    assert len(circles) == 1
    casing = circles[0]
    assert casing["fill"] == "#FFFFFF"
    assert casing.get("stroke_width", 1.32) == pytest.approx(1.32)
    cx, cy, radius = casing["cx"], casing["cy"], casing["r"]
    assert 20.0 <= radius <= 25.0

    suction_lines = [
        line
        for line in _lines(symbol)
        if min(line["x1"], line["x2"]) == 0.0
        and line["y1"] == line["y2"] == 38.0
        and max(line["x1"], line["x2"]) >= cx - radius
    ]
    assert suction_lines, "horizontal suction pipe must reach the casing at y=38"

    discharge_lines = [
        line
        for line in _lines(symbol)
        if line["x1"] == line["x2"] == 48.0
        and min(line["y1"], line["y2"]) == 0.0
        and max(line["y1"], line["y2"]) >= cy - radius
    ]
    assert discharge_lines, "top discharge pipe at x=48 must connect to the casing"

    chords = [
        shape
        for shape in symbol.shapes
        if shape["type"] == "polyline" and not shape.get("closed")
    ]
    assert len(chords) == 1
    chord = chords[0]
    assert chord["stroke_width"] == pytest.approx(0.76)
    points = [(float(x), float(y)) for x, y in chord["points"]]
    assert len(points) == 3
    assert all(hypot(x - cx, y - cy) == pytest.approx(radius, abs=0.25) for x, y in points)
    apex = min(points, key=lambda point: point[1])
    assert apex == pytest.approx((48.0, 18.4), abs=0.25)

    bases = [
        shape
        for shape in _closed_polylines(symbol)
        if cy <= min(y for _, y in shape["points"]) < cy + radius
        and max(y for _, y in shape["points"]) > cy + radius
    ]
    assert len(bases) == 1

    tap_lines = [
        line
        for line in _lines(symbol)
        if line.get("stroke_width") == pytest.approx(0.76)
        and (
            (line["x1"], line["y1"]) == (58.0, 18.0)
            or (line["x2"], line["y2"]) == (58.0, 18.0)
        )
    ]
    assert tap_lines, "tap_pt line must terminate at (58, 18)"


@pytest.mark.parametrize("key", ["pressure_indicator", "temperature_indicator", "flow_indicator"])
def test_indicator_compact_bubble_geometry_and_ports(
    builtin_registry: SymbolRegistry, key: str
):
    symbol = builtin_registry.get(key)

    assert (symbol.width, symbol.height) == (36, 42)
    assert builtin_registry.bounds(key) == (36.0, 42.0)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert _port_contracts(builtin_registry, key) == {
        "process": (18.0, 42.0, "in", "process", "bottom"),
    }
    assert "占位图例" not in symbol.description
    assert "GB/T 2625" in symbol.description
    assert "上半圆" in symbol.description and "下半圆" in symbol.description

    assert [shape for shape in symbol.shapes if shape["type"] == "text"] == []
    circles = [shape for shape in symbol.shapes if shape["type"] == "circle"]
    assert len(circles) == 1
    circle = circles[0]
    assert (circle["cx"], circle["cy"], circle["r"]) == (18.0, 17.0, 16.0)
    assert circle["fill"] == "#FFFFFF"
    assert circle.get("stroke_width", 1.32) == pytest.approx(1.32)

    lines = _lines(symbol)
    assert len(lines) == 1
    assert all(line["stroke_width"] == pytest.approx(0.76) for line in lines)
    stems = [
        line
        for line in lines
        if line["x1"] == line["x2"] == 18.0
        and {line["y1"], line["y2"]} == {33.0, 42.0}
    ]
    assert len(stems) == 1


@pytest.mark.parametrize(
    ("key", "func_code"),
    [
        ("pressure_indicator", "PI"),
        ("temperature_indicator", "TI"),
        ("flow_indicator", "FI"),
    ],
)
def test_indicator_renders_labels_without_hardcoded_center_text(
    builtin_registry: SymbolRegistry, key: str, func_code: str
):
    plain_element = SymbolElement(
        id=f"plain_{key}",
        symbol_key=key,
        position=Point(x=100.0, y=100.0),
        width=36.0,
        height=42.0,
        label=f"{func_code}-101",
    )
    plain_root = ElementTree.fromstring(
        render_svg(Document(elements=[plain_element]), builtin_registry)
    )
    plain_texts = [
        "".join(node.itertext()).strip()
        for node in plain_root.iter()
        if node.tag.rsplit("}", 1)[-1] == "text"
    ]
    assert f"{func_code}-101" in plain_texts
    assert func_code not in plain_texts

    isa_element = SymbolElement(
        id=f"isa_{key}",
        symbol_key=key,
        position=Point(x=100.0, y=100.0),
        width=36.0,
        height=42.0,
        metadata={"isa_bubble": {"func": func_code, "loop": "101", "mount": "local"}},
    )
    isa_root = ElementTree.fromstring(
        render_svg(Document(elements=[isa_element]), builtin_registry)
    )
    isa_nodes = {
        "".join(node.itertext()).strip(): node
        for node in isa_root.iter()
        if node.tag.rsplit("}", 1)[-1] == "text"
    }
    assert set(isa_nodes) == {func_code, "101"}
    func_y = float(isa_nodes[func_code].attrib["y"])
    loop_y = float(isa_nodes["101"].attrib["y"])
    assert 17.0 - 16.0 < func_y < 17.0
    assert 17.0 < loop_y < 17.0 + 16.0
    assert float(isa_nodes[func_code].attrib["x"]) == 18.0
    assert float(isa_nodes["101"].attrib["x"]) == 18.0


def _rendered_symbol_group(registry: SymbolRegistry, key: str) -> ElementTree.Element:
    definition = registry.get(key)
    element = SymbolElement(
        id=f"render_{key}",
        symbol_key=key,
        position=Point(x=100.0, y=100.0),
        width=definition.width,
        height=definition.height,
    )
    root = ElementTree.fromstring(render_svg(Document(elements=[element]), registry))
    groups = [
        node
        for node in root.iter()
        if node.tag.rsplit("}", 1)[-1] == "g"
        and node.attrib.get("data-symbol-key") == key
    ]
    assert len(groups) == 1
    return groups[0]


def _sorted_points(shape: dict) -> list[tuple[float, float]]:
    return sorted((float(x), float(y)) for x, y in shape["points"])


def test_globe_valve_description_matches_retained_geometry(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("globe_valve")

    assert (symbol.width, symbol.height) == (39, 26)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert _port_contracts(builtin_registry, "globe_valve") == {
        "in": (0.0, 16.0, "in", "process", "left"),
        "out": (39.0, 16.0, "out", "process", "right"),
    }
    assert len(symbol.shapes) == 7
    triangles = sorted(
        _sorted_points(shape) for shape in _closed_polylines(symbol)
    )
    assert triangles == [
        [(7.0, 9.0), (7.0, 23.0), (19.5, 16.0)],
        [(19.5, 16.0), (32.0, 9.0), (32.0, 23.0)],
    ]
    circles = [shape for shape in symbol.shapes if shape["type"] == "circle"]
    assert len(circles) == 1
    assert (circles[0]["cx"], circles[0]["cy"], circles[0]["r"]) == (19.5, 16, 3)
    assert circles[0]["fill"] == "#000000"
    assert "小圆阀体" not in symbol.description
    assert "三角" in symbol.description and "黑圆" in symbol.description
    assert "手柄" in symbol.description or "手轮" in symbol.description


def test_safety_relief_valve_description_and_outlet_selector_preserved(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("safety_relief_valve")

    assert (symbol.width, symbol.height) == (40, 45)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert _port_contracts(builtin_registry, "safety_relief_valve") == {
        "inlet": (17.5, 45.0, "in", "process", "bottom"),
        "outlet": (40.0, 27.5, "out", "relief", "right"),
    }
    assert set(builtin_registry.port_map("safety_relief_valve")) == {"inlet", "outlet"}
    assert len(symbol.shapes) == 7
    triangles = sorted(
        _sorted_points(shape) for shape in _closed_polylines(symbol)
    )
    assert triangles == [
        [(11.0, 38.0), (17.5, 27.5), (24.0, 38.0)],
        [(17.5, 27.5), (28.0, 21.0), (28.0, 34.0)],
    ]
    springs = [
        shape
        for shape in symbol.shapes
        if shape["type"] == "polyline" and not shape.get("closed")
    ]
    assert len(springs) == 1 and springs[0]["stroke_width"] == pytest.approx(0.76)
    assert "左上弹簧折线" not in symbol.description
    assert "沙漏" not in symbol.description
    assert "弹簧" in symbol.description and "双三角" in symbol.description


def test_plug_valve_description_mentions_retained_diamond_plug(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("plug_valve")

    assert (symbol.width, symbol.height) == (40, 22)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert _port_contracts(builtin_registry, "plug_valve") == {
        "in": (0.0, 12.0, "in", "process", "left"),
        "out": (40.0, 12.0, "out", "process", "right"),
    }
    closed = _closed_polylines(symbol)
    assert len(closed) == 3
    diamonds = [shape for shape in closed if len(shape["points"]) == 4]
    assert len(diamonds) == 1
    assert _sorted_points(diamonds[0]) == [
        (17.0, 12.0),
        (20.0, 7.8),
        (20.0, 16.2),
        (23.0, 12.0),
    ]
    assert diamonds[0]["fill"] == "#FFFFFF"
    assert "菱形" in symbol.description and "三角" in symbol.description
    assert "沙漏 + 顶部 T 形横杆" not in symbol.description


def test_buffer_tank_m7_authorized_white_mask_only(builtin_registry: SymbolRegistry):
    symbol = builtin_registry.get("buffer_tank")

    assert (symbol.width, symbol.height) == (70, 100)
    assert builtin_registry.bounds("buffer_tank") == (70.0, 100.0)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert _port_contracts(builtin_registry, "buffer_tank") == {
        "in": (0.0, 50.0, "in", "process", "left"),
        "out": (70.0, 50.0, "out", "process", "right"),
        "tap_pt": (35.0, 0.0, "bidirectional", "instrument", "top"),
        "tap_level": (70.0, 38.0, "bidirectional", "instrument", "right"),
    }
    assert symbol.shapes == [
        {
            "type": "path",
            "d": "M 0 35 A 35 35 0 0 1 70 35 L 70 65 A 35 35 0 0 1 0 65 Z",
            "fill": "#FFFFFF",
        }
    ]


def test_fractionation_column_m7_authorized_mask_and_tray_strokes(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("fractionation_column")

    assert (symbol.width, symbol.height) == (70, 160)
    assert builtin_registry.bounds("fractionation_column") == (70.0, 160.0)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert _port_contracts(builtin_registry, "fractionation_column") == {
        "overhead": (35.0, 0.0, "out", "process", "top"),
        "bottom": (35.0, 160.0, "out", "process", "bottom"),
        "reflux": (0.0, 35.0, "in", "process", "left"),
        "feed": (0.0, 80.0, "in", "process", "left"),
        "side_draw": (70.0, 110.0, "out", "process", "right"),
    }
    paths = [shape for shape in symbol.shapes if shape["type"] == "path"]
    assert paths == [
        {
            "type": "path",
            "d": "M 0 25 A 35 25 0 0 1 70 25 L 70 135 A 35 25 0 0 1 0 135 Z",
            "fill": "#FFFFFF",
        }
    ]
    lines = _lines(symbol)
    assert len(lines) == 6
    trays = [
        line
        for line in lines
        if (line["x1"], line["y1"], line["x2"], line["y2"])
        in {(12, 45, 58, 45), (12, 65, 58, 65), (12, 95, 58, 95), (12, 115, 58, 115)}
    ]
    assert len(trays) == 4
    assert all(line["stroke_width"] == pytest.approx(0.76) for line in trays)
    skirts = [line for line in lines if line not in trays]
    assert sorted((line["x1"], line["y1"], line["x2"], line["y2"]) for line in skirts) == [
        (10, 155, 5, 160),
        (60, 155, 65, 160),
    ]
    assert all("stroke_width" not in line for line in skirts)


def test_diaphragm_valve_gb_seated_cap_geometry_and_ports(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("diaphragm_valve")

    assert (symbol.width, symbol.height) == (39, 26)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert _port_contracts(builtin_registry, "diaphragm_valve") == {
        "in": (0.0, 16.8, "in", "process", "left"),
        "out": (39.0, 16.8, "out", "process", "right"),
    }
    assert len(symbol.shapes) <= 25
    paths = [shape for shape in symbol.shapes if shape["type"] == "path"]
    assert len(paths) == 2
    cap = paths[0]
    assert cap.get("fill") == "#FFFFFF"
    assert cap.get("stroke_width", 1.32) == pytest.approx(1.32)
    cap_points = sample_symbol_path(cap["d"])
    assert min(x for x, _ in cap_points) == pytest.approx(8.0)
    assert max(x for x, _ in cap_points) == pytest.approx(31.0)
    assert max(y for _, y in cap_points) == pytest.approx(18.8)
    assert paths[1].get("stroke_width") == pytest.approx(0.76)

    stems = [
        line
        for line in _lines(symbol)
        if line["x1"] == line["x2"] == 19.5
    ]
    assert len(stems) == 1
    assert {stems[0]["y1"], stems[0]["y2"]} == {10.3, 2.4}
    assert stems[0]["stroke_width"] == pytest.approx(0.76)
    handles = [
        line
        for line in _lines(symbol)
        if line["y1"] == line["y2"] == 2.4 and {line["x1"], line["x2"]} == {14, 25}
    ]
    assert len(handles) == 1 and handles[0]["stroke_width"] == pytest.approx(0.76)

    assert "隔膜" in symbol.description
    assert "GB/T 20063.8" in symbol.description


def test_butterfly_valve_gb_end_lines_disc_and_hollow_center(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("butterfly_valve")

    assert (symbol.width, symbol.height) == (40, 24)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert _port_contracts(builtin_registry, "butterfly_valve") == {
        "in": (0.0, 14.0, "in", "process", "left"),
        "out": (40.0, 14.0, "out", "process", "right"),
    }
    assert [shape for shape in symbol.shapes if shape["type"] == "path"] == []
    masks = [
        shape
        for shape in symbol.shapes
        if shape["type"] == "rect" and shape.get("fill") == "#FFFFFF"
    ]
    assert len(masks) == 1
    assert (masks[0]["x"], masks[0]["y"], masks[0]["width"], masks[0]["height"]) == (
        10,
        6,
        20,
        16,
    )

    discs = [
        line
        for line in _lines(symbol)
        if line["x1"] != line["x2"]
        and line["y1"] != line["y2"]
        and abs((line["x2"] - line["x1"]) * (14 - line["y1"]) - (line["y2"] - line["y1"]) * (20 - line["x1"])) < 1e-6
    ]
    assert len(discs) == 1 and discs[0]["stroke_width"] == pytest.approx(0.76)

    circles = [shape for shape in symbol.shapes if shape["type"] == "circle"]
    assert len(circles) == 1
    assert (circles[0]["cx"], circles[0]["cy"], circles[0]["r"]) == (20, 14, 3.2)
    assert circles[0]["fill"] == "#000000"
    assert circles[0]["stroke_width"] == pytest.approx(0.76)

    assert "两条相对弧线" not in symbol.description
    assert "蝶板" in symbol.description and "实心" in symbol.description


def test_needle_valve_gb_elongated_solid_needle_distinct_from_globe(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("needle_valve")

    assert (symbol.width, symbol.height) == (38, 21)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert _port_contracts(builtin_registry, "needle_valve") == {
        "in": (0.0, 13.5, "in", "process", "left"),
        "out": (38.0, 13.5, "out", "process", "right"),
    }
    triangles = [
        shape
        for shape in _closed_polylines(symbol)
        if len(shape["points"]) == 3 and shape.get("fill") == "#FFFFFF"
    ]
    assert len(triangles) == 2

    black_shapes = [shape for shape in symbol.shapes if shape.get("fill") == "#000000"]
    assert len(black_shapes) == 1
    needle = black_shapes[0]
    assert needle["type"] == "polyline" and needle.get("closed")
    xs = [float(x) for x, _ in needle["points"]]
    ys = [float(y) for _, y in needle["points"]]
    assert max(ys) - min(ys) >= 7.0
    assert max(xs) - min(xs) <= 4.0
    assert max(ys) > 13.5
    assert not [
        shape
        for shape in symbol.shapes
        if shape["type"] == "circle" and shape.get("fill") == "#000000"
    ]
    bars = [
        line
        for line in _lines(symbol)
        if line["y1"] == line["y2"] == 2.2 and {line["x1"], line["x2"]} == {14, 24}
    ]
    assert len(bars) == 1 and bars[0]["stroke_width"] == pytest.approx(0.76)

    assert "两个实心黑色三角形对接" not in symbol.description
    assert "针" in symbol.description and ("锥" in symbol.description or "细长" in symbol.description)


def test_steam_trap_gb_compact_on_axis_circle_without_isolated_verticals(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("steam_trap")

    assert (symbol.width, symbol.height) == (100, 70)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert _port_contracts(builtin_registry, "steam_trap") == {
        "in": (0.0, 20.0, "in", "condensate", "left"),
        "out": (100.0, 20.0, "out", "condensate", "right"),
    }
    circles = [shape for shape in symbol.shapes if shape["type"] == "circle"]
    assert len(circles) == 1
    circle = circles[0]
    assert (circle["cx"], circle["cy"], circle["r"]) == (50, 20, 11)
    assert circle["fill"] == "#FFFFFF"
    assert circle.get("stroke_width", 1.32) == pytest.approx(1.32)

    black_paths = [
        shape
        for shape in symbol.shapes
        if shape["type"] == "path" and shape.get("fill") == "#000000"
    ]
    assert len(black_paths) == 1
    half_points = sample_symbol_path(black_paths[0]["d"])
    ys = [y for _, y in half_points]
    xs = [x for x, _ in half_points]
    assert min(ys) == pytest.approx(20.0)
    assert max(ys) == pytest.approx(31.0)
    assert min(xs) == pytest.approx(39.0)
    assert max(xs) == pytest.approx(61.0)
    assert black_paths[0]["stroke_width"] == pytest.approx(0.76)

    assert not [line for line in _lines(symbol) if line["x1"] == line["x2"]]
    pipes = [
        line
        for line in _lines(symbol)
        if line["y1"] == line["y2"] == 20
    ]
    assert any(min(pipe["x1"], pipe["x2"]) == 0 for pipe in pipes)
    assert any(max(pipe["x1"], pipe["x2"]) == 100 for pipe in pipes)

    assert "沙漏" not in symbol.description and "外框" not in symbol.description
    assert "下半圆" in symbol.description and "凝结水" in symbol.description


def test_sight_glass_boundary_ports_flanged_window_and_no_crosshair(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("sight_glass")

    assert (symbol.width, symbol.height) == (50, 50)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert _port_contracts(builtin_registry, "sight_glass") == {
        "in": (0.0, 25.0, "in", "process", "left"),
        "out": (50.0, 25.0, "out", "process", "right"),
    }
    assert [shape for shape in symbol.shapes if shape["type"] == "circle"] == []

    crossing_center = [
        line
        for line in _lines(symbol)
        if (line["y1"] == line["y2"] == 25 and min(line["x1"], line["x2"]) < 25 < max(line["x1"], line["x2"]))
        or (line["x1"] == line["x2"] == 25 and min(line["y1"], line["y2"]) < 25 < max(line["y1"], line["y2"]))
    ]
    assert crossing_center == []

    windows = [
        shape
        for shape in symbol.shapes
        if shape["type"] == "rect" and shape.get("fill") == "#FFFFFF"
    ]
    assert len(windows) == 1
    window = windows[0]
    assert (window["x"], window["y"], window["width"], window["height"]) == (15, 17, 20, 16)
    assert window["width"] > window["height"]

    lines = _lines(symbol)
    left_flanges = sorted(
        line["x1"]
        for line in lines
        if line["x1"] == line["x2"] and line["x1"] < 15
    )
    right_flanges = sorted(
        line["x1"]
        for line in lines
        if line["x1"] == line["x2"] and line["x1"] > 35
    )
    assert left_flanges == [10, 13] and right_flanges == [37, 40]
    for line in lines:
        if line["x1"] == line["x2"]:
            assert abs(line["y2"] - line["y1"]) >= 20

    assert any(
        line["y1"] == line["y2"] == 25 and min(line["x1"], line["x2"]) == 0
        for line in lines
    )
    assert any(
        line["y1"] == line["y2"] == 25 and max(line["x1"], line["x2"]) == 50
        for line in lines
    )
    assert "十字" not in symbol.description
    assert "法兰" in symbol.description and "观察窗" in symbol.description


def test_vent_to_atmosphere_compact_open_pipe_and_rain_cap(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("vent_to_atmosphere")

    assert (symbol.width, symbol.height) == (80, 90)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert _port_contracts(builtin_registry, "vent_to_atmosphere") == {
        "inlet": (40.0, 90.0, "in", "vent", "bottom"),
    }
    assert not [
        shape
        for shape in _closed_polylines(symbol)
        if len(shape["points"]) == 3
    ]
    assert all("dash" not in shape for shape in symbol.shapes)
    assert any(
        isinstance(shape.get("stroke_width"), (int, float))
        and 0.70 <= shape["stroke_width"] <= 1.0
        for shape in symbol.shapes
    )

    for shape in symbol.shapes:
        min_x, min_y, max_x, _max_y = unstroked_shape_bounds(shape)
        assert min_x >= 24.0 and max_x <= 56.0
        assert min_y >= 24.0

    risers = [
        line
        for line in _lines(symbol)
        if line["x1"] == line["x2"] == 40 and {line["y1"], line["y2"]} == {32, 90}
    ]
    assert len(risers) == 1

    caps = [
        shape
        for shape in symbol.shapes
        if shape["type"] == "polyline" and not shape.get("closed", False)
    ]
    assert len(caps) == 1
    assert caps[0]["points"] == [[24, 42], [40, 24], [56, 42]]

    assert "三角" not in symbol.description
    assert "防雨尖帽" in symbol.description and "2039" in symbol.description


@pytest.mark.parametrize(
    "key",
    [
        "globe_valve",
        "safety_relief_valve",
        "plug_valve",
        "buffer_tank",
        "fractionation_column",
        "diaphragm_valve",
        "butterfly_valve",
        "needle_valve",
        "steam_trap",
        "sight_glass",
        "vent_to_atmosphere",
    ],
)
def test_task2_symbols_craftsmanship_and_real_svg_rendering(
    builtin_registry: SymbolRegistry, key: str
):
    symbol = builtin_registry.get(key)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert len(symbol.shapes) <= 25
    for shape in symbol.shapes:
        if shape["type"] == "polyline" and shape.get("closed"):
            assert shape.get("fill") in {"#FFFFFF", "#000000"}
        if shape["type"] == "rect":
            assert shape.get("fill") == "#FFFFFF"
    if key not in {"buffer_tank", "fractionation_column", "vent_to_atmosphere"}:
        assert any(shape.get("fill") == "#FFFFFF" for shape in symbol.shapes)
        assert any(
            isinstance(shape.get("stroke_width"), (int, float))
            and not isinstance(shape.get("stroke_width"), bool)
            and 0.70 <= float(shape["stroke_width"]) <= 1.0
            for shape in symbol.shapes
        )

    group = _rendered_symbol_group(builtin_registry, key)
    rendered_tags = [node.tag.rsplit("}", 1)[-1] for node in group]
    assert rendered_tags and "text" not in rendered_tags
    if key == "sight_glass":
        assert "circle" not in rendered_tags
        assert any(
            node.tag.rsplit("}", 1)[-1] == "rect" and node.attrib.get("fill") == "#FFFFFF"
            for node in group
        )
    if key == "butterfly_valve":
        assert "path" not in rendered_tags


def _inclined_lines(symbol) -> list[dict]:
    return [
        line
        for line in _lines(symbol)
        if line["x1"] != line["x2"] and line["y1"] != line["y2"]
    ]


def _tags_under(group: ElementTree.Element, tag: str) -> list[ElementTree.Element]:
    return [
        node
        for node in group.iter()
        if node.tag.rsplit("}", 1)[-1] == tag
    ]


def test_vacuum_pump_gb_converging_chords_and_ports(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("vacuum_pump")

    assert (symbol.width, symbol.height) == (85, 75)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert len(symbol.shapes) <= 25
    assert _port_contracts(builtin_registry, "vacuum_pump") == {
        "suction": (0.0, 44.0, "in", "process", "left"),
        "discharge": (45.0, 0.0, "out", "process", "top"),
    }

    assert [shape for shape in symbol.shapes if shape["type"] == "path"] == []
    circles = [shape for shape in symbol.shapes if shape["type"] == "circle"]
    assert len(circles) == 1
    casing = circles[0]
    assert casing.get("fill") == "#FFFFFF"
    assert casing.get("stroke_width", 1.32) == pytest.approx(1.32)

    chords = _inclined_lines(symbol)
    assert len(chords) == 2
    tops = []
    bottoms = []
    for chord in chords:
        assert chord["stroke_width"] == pytest.approx(0.76)
        p1 = (float(chord["x1"]), float(chord["y1"]))
        p2 = (float(chord["x2"]), float(chord["y2"]))
        for x, y in (p1, p2):
            assert hypot(x - casing["cx"], y - casing["cy"]) == pytest.approx(casing["r"], abs=0.25)
        top, bottom = (p1, p2) if p1[1] < p2[1] else (p2, p1)
        assert abs(top[0] - 45.0) < abs(bottom[0] - 45.0)
        tops.append(top)
        bottoms.append(bottom)
    tops.sort()
    bottoms.sort()
    assert tops[0][1] == pytest.approx(tops[1][1])
    assert tops[0][0] + tops[1][0] == pytest.approx(90.0)
    assert bottoms[0][1] == pytest.approx(bottoms[1][1])
    assert bottoms[0][0] + bottoms[1][0] == pytest.approx(90.0)

    assert any(
        line["y1"] == line["y2"] == 44.0 and min(line["x1"], line["x2"]) == 0.0
        for line in _lines(symbol)
    )
    assert any(
        line["x1"] == line["x2"] == 45.0 and min(line["y1"], line["y2"]) == 0.0
        for line in _lines(symbol)
    )
    assert "真空泵" in symbol.description and "GB/T 20063" in symbol.description

    group = _rendered_symbol_group(builtin_registry, "vacuum_pump")
    rendered_circles = _tags_under(group, "circle")
    assert len(rendered_circles) == 1 and rendered_circles[0].attrib.get("fill") == "#FFFFFF"
    assert _tags_under(group, "path") == []
    fine_lines = [
        node
        for node in _tags_under(group, "line")
        if node.attrib.get("stroke-width") == "0.76"
    ]
    assert len(fine_lines) >= 2


def test_booster_pump_gb_closed_triangle_apex_on_circumference(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("booster_pump")

    assert (symbol.width, symbol.height) == (60, 40)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert 4 <= len(symbol.shapes) <= 18
    assert _port_contracts(builtin_registry, "booster_pump") == {
        "in": (0.0, 20.0, "in", "process", "left"),
        "out": (60.0, 20.0, "out", "process", "right"),
    }

    circles = [shape for shape in symbol.shapes if shape["type"] == "circle"]
    assert len(circles) == 1
    casing = circles[0]
    assert casing.get("fill") == "#FFFFFF"
    assert casing.get("stroke_width", 1.32) == pytest.approx(1.32)

    polylines = [shape for shape in symbol.shapes if shape["type"] == "polyline"]
    assert len(polylines) == 1 and polylines[0].get("closed") is False
    chevron = polylines[0]
    assert chevron["stroke_width"] == pytest.approx(0.76)
    points = [(float(x), float(y)) for x, y in chevron["points"]]
    assert len(points) == 3
    assert all(hypot(x - casing["cx"], y - casing["cy"]) == pytest.approx(casing["r"], abs=0.25) for x, y in points)
    max_x = max(x for x, _ in points)
    apexes = [point for point in points if point[0] == max_x]
    assert len(apexes) == 1
    apex = apexes[0]
    base = [point for point in points if point[0] != max_x]
    assert base[0][0] == pytest.approx(base[1][0])
    assert abs(base[0][1] - apex[1]) == pytest.approx(abs(base[1][1] - apex[1]))

    assert (
        "GB/T 20063.9" in symbol.description
        and "增压泵" in symbol.description
        and "矩形增压泵" not in symbol.description
    )

    group = _rendered_symbol_group(builtin_registry, "booster_pump")
    assert len(_tags_under(group, "circle")) == 1
    rendered_chevrons = _tags_under(group, "polyline")
    assert len(rendered_chevrons) == 1


def test_positive_displacement_pump_authorized_mask_rotors_and_support(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("positive_displacement_pump")

    assert (symbol.width, symbol.height) == (90, 70)
    assert builtin_registry.bounds("positive_displacement_pump") == (90.0, 70.0)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert _port_contracts(builtin_registry, "positive_displacement_pump") == {
        "suction": (0.0, 35.0, "in", "process", "left"),
        "discharge": (90.0, 35.0, "out", "process", "right"),
    }

    circles = [shape for shape in symbol.shapes if shape["type"] == "circle"]
    assert len(circles) == 3
    main = [c for c in circles if (c["cx"], c["cy"], c["r"]) == (45, 35, 30)]
    assert len(main) == 1 and main[0].get("fill") == "#FFFFFF"
    rotors = sorted(
        (c for c in circles if c["r"] == 10), key=lambda c: c["cx"]
    )
    assert [(c["cx"], c["cy"]) for c in rotors] == [(35, 35), (55, 35)]
    assert all(c.get("fill") == "#FFFFFF" for c in rotors)
    assert all(c["stroke_width"] == pytest.approx(0.76) for c in rotors)

    assert not any(
        line["y1"] == line["y2"] == 68 and line["x1"] != line["x2"]
        for line in _lines(symbol)
    )
    supports = [
        shape
        for shape in _closed_polylines(symbol)
        if min(y for _, y in shape["points"]) >= 60
    ]
    assert len(supports) == 1 and supports[0].get("fill") == "#FFFFFF"

    group = _rendered_symbol_group(builtin_registry, "positive_displacement_pump")
    rendered_circles = _tags_under(group, "circle")
    assert len(rendered_circles) == 3
    assert all(node.attrib.get("fill") == "#FFFFFF" for node in rendered_circles)
    fine_circles = [
        node for node in rendered_circles if node.attrib.get("stroke-width") == "0.76"
    ]
    assert len(fine_circles) == 2


def test_screw_pump_crisp_body_and_meshing_twin_screws(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("screw_pump")

    assert (symbol.width, symbol.height) == (90, 55)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert len(symbol.shapes) <= 25
    assert _port_contracts(builtin_registry, "screw_pump") == {
        "suction": (0.0, 28.0, "in", "process", "left"),
        "discharge": (90.0, 28.0, "out", "process", "right"),
    }

    rects = [shape for shape in symbol.shapes if shape["type"] == "rect"]
    assert len(rects) == 1
    body = rects[0]
    assert body.get("rx", 0) <= 2
    assert body.get("fill") == "#FFFFFF"
    assert body.get("stroke_width", 1.32) == pytest.approx(1.32)

    screws = [
        shape
        for shape in symbol.shapes
        if shape["type"] == "polyline"
        and not shape.get("closed")
        and len(shape["points"]) >= 7
    ]
    assert len(screws) == 2
    means_y = []
    for screw in screws:
        assert screw["stroke_width"] == pytest.approx(0.76)
        pts = [(float(x), float(y)) for x, y in screw["points"]]
        ys = [y for _, y in pts]
        assert max(ys) - min(ys) >= 8.0
        assert all(
            body["x"] < x < body["x"] + body["width"]
            and body["y"] < y < body["y"] + body["height"]
            for x, y in pts
        )
        means_y.append(sum(ys) / len(ys))
    assert abs(means_y[0] - means_y[1]) >= 8.0

    assert "螺杆" in symbol.description
    group = _rendered_symbol_group(builtin_registry, "screw_pump")
    rendered_screws = [
        node
        for node in _tags_under(group, "polyline")
        if node.attrib.get("stroke-width") == "0.76"
    ]
    assert len(rendered_screws) >= 2
    rendered_body = _tags_under(group, "rect")
    assert len(rendered_body) == 1 and float(rendered_body[0].attrib["rx"]) <= 2.0


def test_axial_fan_white_circle_and_converging_chords_without_petals(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("axial_fan")

    assert (symbol.width, symbol.height) == (90, 70)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert len(symbol.shapes) <= 25
    assert _port_contracts(builtin_registry, "axial_fan") == {
        "in": (0.0, 35.0, "in", "gas", "left"),
        "out": (90.0, 35.0, "out", "gas", "right"),
    }

    assert [shape for shape in symbol.shapes if shape["type"] == "path"] == []
    circles = [shape for shape in symbol.shapes if shape["type"] == "circle"]
    assert len(circles) == 1
    casing = circles[0]
    assert casing.get("fill") == "#FFFFFF"
    assert casing.get("stroke_width", 1.32) == pytest.approx(1.32)

    chords = _inclined_lines(symbol)
    assert len(chords) == 2
    left_ys = []
    right_ys = []
    for chord in chords:
        assert chord["stroke_width"] == pytest.approx(0.76)
        left = (
            (float(chord["x1"]), float(chord["y1"]))
            if chord["x1"] < chord["x2"]
            else (float(chord["x2"]), float(chord["y2"]))
        )
        right = (
            (float(chord["x1"]), float(chord["y1"]))
            if chord["x1"] > chord["x2"]
            else (float(chord["x2"]), float(chord["y2"]))
        )
        for x, y in (left, right):
            assert hypot(x - casing["cx"], y - casing["cy"]) == pytest.approx(casing["r"], abs=0.25)
        assert abs(right[1] - 35.0) < abs(left[1] - 35.0)
        left_ys.append(left[1])
        right_ys.append(right[1])
    assert min(left_ys) + max(left_ys) == pytest.approx(70.0)
    assert min(right_ys) + max(right_ys) == pytest.approx(70.0)

    group = _rendered_symbol_group(builtin_registry, "axial_fan")
    assert _tags_under(group, "path") == []
    rendered_circles = _tags_under(group, "circle")
    assert len(rendered_circles) == 1 and rendered_circles[0].attrib.get("fill") == "#FFFFFF"


LEVEL_FREE_VESSELS = {
    "horizontal_vessel": {
        "size": (130, 80),
        "ports": {
            "in": (0.0, 40.0, "in", "process", "left"),
            "out": (130.0, 40.0, "out", "process", "right"),
            "top": (65.0, 0.0, "bidirectional", "process", "top"),
            "tap_pt": (65.0, 0.0, "bidirectional", "instrument", "top"),
            "tap_level": (0.0, 40.0, "bidirectional", "instrument", "left"),
            "drain": (65.0, 80.0, "out", "drain", "bottom"),
        },
        "cavity": (30.0, 15.0, 100.0, 70.0),
    },
    "separator_vessel": {
        "size": (90, 140),
        "ports": {
            "feed": (0.0, 65.0, "in", "process", "left"),
            "side_out": (90.0, 65.0, "out", "process", "right"),
            "gas_out": (45.0, 0.0, "out", "gas", "top"),
            "liquid_out": (45.0, 140.0, "out", "liquid", "bottom"),
        },
        "cavity": (30.0, 48.0, 60.0, 114.0),
    },
    "drain_vessel": {
        "size": (120, 70),
        "ports": {
            "in": (0.0, 35.0, "in", "process", "left"),
            "out": (120.0, 35.0, "out", "process", "right"),
            "top": (60.0, 0.0, "bidirectional", "process", "top"),
            "drain": (60.0, 70.0, "out", "drain", "bottom"),
        },
        "cavity": (32.0, 15.0, 88.0, 55.0),
    },
    "open_tank": {
        "size": (110, 100),
        "ports": {
            "in": (0.0, 35.0, "in", "process", "left"),
            "out": (110.0, 70.0, "out", "process", "right"),
            "drain": (55.0, 100.0, "out", "drain", "bottom"),
        },
        "cavity": (20.0, 18.0, 90.0, 82.0),
    },
}


@pytest.mark.parametrize("key", sorted(LEVEL_FREE_VESSELS))
def test_vessels_drop_fixed_level_marks_and_keep_shell_and_cavity(
    builtin_registry: SymbolRegistry, key: str
):
    expected = LEVEL_FREE_VESSELS[key]
    symbol = builtin_registry.get(key)

    assert (symbol.width, symbol.height) == expected["size"]
    require_shapes_fit_the_intrinsic_box(symbol)
    assert len(symbol.shapes) <= 25
    assert _port_contracts(builtin_registry, key) == expected["ports"]

    assert all("dash" not in shape for shape in symbol.shapes)
    assert not [
        shape
        for shape in _closed_polylines(symbol)
        if len(shape["points"]) == 3
    ]

    x_min, y_min, x_max, y_max = expected["cavity"]
    for shape in symbol.shapes:
        if shape["type"] == "line":
            pts = [(shape["x1"], shape["y1"]), (shape["x2"], shape["y2"])]
        elif shape["type"] == "polyline" and not shape.get("closed"):
            pts = shape["points"]
        else:
            continue
        inside_cavity = all(
            x_min <= px <= x_max and y_min <= py <= y_max for px, py in pts
        )
        assert not inside_cavity, f"{key} has interior line work inside the tag cavity"

    assert any(shape.get("fill") == "#FFFFFF" for shape in symbol.shapes)

    group = _rendered_symbol_group(builtin_registry, key)
    assert _tags_under(group, "text") == []
    assert all("stroke-dasharray" not in node.attrib for node in group.iter())


def test_horizontal_vessel_retains_shell_tangents_supports_and_nozzles(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("horizontal_vessel")
    paths = [shape for shape in symbol.shapes if shape["type"] == "path"]
    assert len(paths) == 1 and paths[0].get("fill") == "#FFFFFF"
    tangents = sorted(
        line["x1"]
        for line in _lines(symbol)
        if line["x1"] == line["x2"] and {line["y1"], line["y2"]} == {5, 75}
    )
    assert tangents == [20, 110]
    supports = [
        shape
        for shape in _closed_polylines(symbol)
        if min(y for _, y in shape["points"]) >= 75
    ]
    assert len(supports) == 2


def test_separator_vessel_retains_demister_and_baffle(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("separator_vessel")
    paths = [shape for shape in symbol.shapes if shape["type"] == "path"]
    assert len(paths) == 2
    assert any(shape.get("fill") == "#FFFFFF" for shape in paths)
    demister = [
        shape
        for shape in symbol.shapes
        if shape["type"] == "rect"
        and (shape["x"], shape["y"], shape["width"], shape["height"]) == (17, 32, 56, 10)
    ]
    assert len(demister) == 1 and demister[0]["stroke_width"] == pytest.approx(0.76)
    baffles = [
        shape
        for shape in symbol.shapes
        if shape["type"] == "polyline"
        and not shape.get("closed")
        and shape["points"] == [[15, 65], [27, 65], [27, 77]]
    ]
    assert len(baffles) == 1


def test_drain_vessel_and_open_tank_retain_shell_or_open_rim(
    builtin_registry: SymbolRegistry,
):
    drain = builtin_registry.get("drain_vessel")
    assert len([s for s in drain.shapes if s["type"] == "path" and s.get("fill") == "#FFFFFF"]) == 1
    drain_tangents = sorted(
        line["x1"]
        for line in _lines(drain)
        if line["x1"] == line["x2"] and {line["y1"], line["y2"]} == {8, 62}
    )
    assert drain_tangents == [25, 95]

    tank = builtin_registry.get("open_tank")
    open_u = [
        shape
        for shape in tank.shapes
        if shape["type"] == "polyline"
        and not shape.get("closed")
        and shape["points"] == [[12, 12], [12, 88], [98, 88], [98, 12]]
    ]
    assert len(open_u) == 1
    assert open_u[0].get("fill") == "#FFFFFF"
    assert "stroke_width" not in open_u[0]
    assert len(tank.shapes) == 9
    rims = [
        line
        for line in _lines(tank)
        if line["y1"] == line["y2"] == 12
    ]
    assert len(rims) == 2
    assert {(line["x1"], line["x2"]) for line in rims} == {(6, 17), (93, 104)}

    tank_group = _rendered_symbol_group(builtin_registry, "open_tank")
    assert _tags_under(tank_group, "polygon") == []
    rendered_polylines = _tags_under(tank_group, "polyline")
    assert len(rendered_polylines) == 1
    rendered_u = rendered_polylines[0]
    assert rendered_u.attrib.get("fill") == "#FFFFFF"
    assert "stroke-width" not in rendered_u.attrib
    rendered_points = [
        tuple(float(v) for v in pair.split(","))
        for pair in rendered_u.attrib["points"].split()
    ]
    assert rendered_points == [(12.0, 12.0), (12.0, 88.0), (98.0, 88.0), (98.0, 12.0)]
    for first, second in zip(rendered_points, rendered_points[1:], strict=False):
        assert not (first[1] == second[1] == 12.0)
    rendered_y12_lines = [
        node
        for node in _tags_under(tank_group, "line")
        if float(node.attrib["y1"]) == 12.0 and float(node.attrib["y2"]) == 12.0
    ]
    assert {(float(n.attrib["x1"]), float(n.attrib["x2"])) for n in rendered_y12_lines} == {
        (6.0, 17.0),
        (93.0, 104.0),
    }


def test_reactor_vessel_pitched_paddle_blades_and_wider_half_jacket(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("reactor_vessel")

    assert (symbol.width, symbol.height) == (100, 150)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert len(symbol.shapes) <= 25
    assert _port_contracts(builtin_registry, "reactor_vessel") == {
        "feed": (0.0, 55.0, "in", "process", "left"),
        "product": (100.0, 95.0, "out", "process", "right"),
        "vent": (75.0, 0.0, "out", "vent", "top"),
        "drain": (50.0, 150.0, "out", "drain", "bottom"),
    }

    paths = [shape for shape in symbol.shapes if shape["type"] == "path"]
    assert len(paths) == 1 and paths[0].get("fill") == "#FFFFFF"

    closed = _closed_polylines(symbol)
    paddles = [
        shape
        for shape in closed
        if min(x for x, _ in shape["points"]) < 50 < max(x for x, _ in shape["points"])
    ]
    assert len(paddles) == 2
    for paddle in paddles:
        assert paddle["stroke_width"] == pytest.approx(0.76)
        assert paddle.get("fill") == "#FFFFFF"
        assert len(paddle["points"]) >= 4
        pts = paddle["points"]
        edges = list(zip(pts, pts[1:] + pts[:1], strict=False))
        assert any(x1 != x2 and y1 != y2 for (x1, y1), (x2, y2) in edges)
        assert min(y for _, y in pts) < 110

    left_jackets = [
        shape
        for shape in closed
        if max(x for x, _ in shape["points"]) <= 15
        and min(x for x, _ in shape["points"]) < 15
    ]
    right_jackets = [
        shape
        for shape in closed
        if min(x for x, _ in shape["points"]) >= 85
        and max(x for x, _ in shape["points"]) > 85
    ]
    assert len(left_jackets) == 1 and len(right_jackets) == 1
    left_gap = 15.0 - min(x for x, _ in left_jackets[0]["points"])
    right_gap = max(x for x, _ in right_jackets[0]["points"]) - 85.0
    assert 6.0 <= left_gap <= 8.0
    assert 6.0 <= right_gap <= 8.0

    group = _rendered_symbol_group(builtin_registry, "reactor_vessel")
    assert len(_tags_under(group, "path")) == 1
    fine_polygons = [
        node
        for node in _tags_under(group, "polygon")
        if node.attrib.get("stroke-width") == "0.76"
    ]
    assert len(fine_polygons) >= 4


def test_purifier_enlarged_bed_ports_normalized_anchors_and_selectors(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("purifier")

    assert (symbol.width, symbol.height) == (100, 60)
    assert builtin_registry.bounds("purifier") == (100.0, 60.0)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert 4 <= len(symbol.shapes) <= 18
    assert _port_contracts(builtin_registry, "purifier") == {
        "in": (0.0, 30.0, "in", "process", "left"),
        "out": (100.0, 30.0, "out", "process", "right"),
    }
    assert set(builtin_registry.port_map("purifier")) == {"in", "out"}
    assert "tap" not in {port.id for port in symbol.ports}

    rects = [shape for shape in symbol.shapes if shape["type"] == "rect"]
    assert len(rects) == 1 and rects[0].get("fill") == "#FFFFFF"
    shell = rects[0]
    plate_xs = sorted(
        line["x1"]
        for line in _lines(symbol)
        if line["x1"] == line["x2"]
        and shell["x"] < line["x1"] < shell["x"] + shell["width"]
        and line["stroke_width"] == pytest.approx(0.76)
    )
    assert len(plate_xs) == 2
    assert plate_xs[0] + plate_xs[1] == pytest.approx(symbol.width)

    diagonals = _inclined_lines(symbol)
    assert len(diagonals) == 2
    slopes = []
    for line in diagonals:
        assert line["stroke_width"] == pytest.approx(0.76)
        assert min(line["x1"], line["x2"]) > plate_xs[0]
        assert max(line["x1"], line["x2"]) < plate_xs[1]
        mid_x = (line["x1"] + line["x2"]) / 2.0
        mid_y = (line["y1"] + line["y2"]) / 2.0
        assert (mid_x, mid_y) == (pytest.approx(50.0), pytest.approx(30.0))
        slopes.append((line["y2"] - line["y1"]) / (line["x2"] - line["x1"]))
    assert slopes[0] * slopes[1] < 0

    assert all("dash" not in shape for shape in symbol.shapes)
    assert "吸附" in symbol.description and "矩形纯化器" not in symbol.description

    fact = freeze_symbol_geometry(["purifier"]).require("purifier")
    assert (fact.intrinsic_width, fact.intrinsic_height) == (100.0, 60.0)
    assert (fact.port("in").normalized_x, fact.port("in").normalized_y) == (0.0, 0.5)
    assert (fact.port("out").normalized_x, fact.port("out").normalized_y) == (1.0, 0.5)
    assert fact.port("in").anchor(100.0, 60.0) == (0.0, 30.0)
    assert fact.port("out").anchor(100.0, 60.0) == (100.0, 30.0)

    inferred = bind_endpoint(
        connection_id="cn_purifier",
        role="source",
        node_id="n_purifier",
        fact=fact,
        declared_port_id="",
    )
    assert (inferred.port_id, inferred.resolution) == ("out", "inferred_unique")
    with pytest.raises(PortBindingError):
        bind_endpoint(
            connection_id="cn_purifier",
            role="target",
            node_id="n_purifier",
            fact=fact,
            declared_port_id="tap",
        )

    surviving, _ = resolve_with_selector(
        ports=fact.ports,
        allowed_directions=("in", "out", "bidirectional"),
        selector=parse_selector("out"),
        width=fact.intrinsic_width,
        height=fact.intrinsic_height,
    )
    assert [port.port_id for port in surviving] == ["out"]
    assert surviving[0].anchor(fact.intrinsic_width, fact.intrinsic_height) == (
        100.0,
        30.0,
    )

    group = _rendered_symbol_group(builtin_registry, "purifier")
    assert len(_tags_under(group, "rect")) == 1
    assert all("stroke-dasharray" not in node.attrib for node in group.iter())


def test_dashed_cabinet_single_dashdot_right_angle_boundary_and_ten_ports(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("dashed_cabinet")

    assert (symbol.width, symbol.height) == (160, 120)
    require_shapes_fit_the_intrinsic_box(symbol)
    expected_ports = {
        **{
            f"l{index}": (0.0, y, "bidirectional", "process", "left")
            for index, y in enumerate((12.0, 36.0, 60.0, 84.0, 108.0), start=1)
        },
        **{
            f"r{index}": (160.0, y, "bidirectional", "process", "right")
            for index, y in enumerate((12.0, 36.0, 60.0, 84.0, 108.0), start=1)
        },
    }
    assert _port_contracts(builtin_registry, "dashed_cabinet") == expected_ports

    assert len(symbol.shapes) == 1
    rect = symbol.shapes[0]
    assert rect["type"] == "rect"
    assert rect.get("rx", 0) == 0
    assert rect["dash"] == [14.0, 4.0, 2.5, 4.0]
    assert rect.get("fill") == "#FFFFFF"
    assert rect["stroke_width"] == pytest.approx(0.76)

    group = _rendered_symbol_group(builtin_registry, "dashed_cabinet")
    rendered_rects = _tags_under(group, "rect")
    assert len(rendered_rects) == 1
    attribs = rendered_rects[0].attrib
    assert attribs.get("rx") == "0"
    assert attribs.get("fill") == "#FFFFFF"
    assert attribs.get("stroke-width") == "0.76"
    assert [float(v) for v in attribs.get("stroke-dasharray", "").split(",")] == [
        14.0,
        4.0,
        2.5,
        4.0,
    ]


@pytest.mark.parametrize(
    "key",
    [
        "vacuum_pump",
        "booster_pump",
        "positive_displacement_pump",
        "screw_pump",
        "axial_fan",
        "horizontal_vessel",
        "separator_vessel",
        "drain_vessel",
        "open_tank",
        "reactor_vessel",
        "purifier",
        "dashed_cabinet",
    ],
)
def test_task3_symbols_craftsmanship_and_real_svg_rendering(
    builtin_registry: SymbolRegistry, key: str
):
    symbol = builtin_registry.get(key)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert len(symbol.shapes) <= 25
    assert any(shape.get("fill") == "#FFFFFF" for shape in symbol.shapes)
    assert any(
        isinstance(shape.get("stroke_width"), (int, float))
        and not isinstance(shape.get("stroke_width"), bool)
        and 0.70 <= shape["stroke_width"] <= 1.0
        for shape in symbol.shapes
    )
    group = _rendered_symbol_group(builtin_registry, key)
    rendered_tags = [node.tag.rsplit("}", 1)[-1] for node in group]
    assert rendered_tags and "text" not in rendered_tags


TASK4_COMPACT_INSTRUMENTS = {
    "temperature_element": {
        "size": (36, 42),
        "ports": {"process": (18.0, 42.0, "in", "process", "bottom")},
        "hidden": False,
        "circle": (18, 17, 16),
        "shapes": [
            {"type": "circle", "cx": 18, "cy": 17, "r": 16, "fill": "#FFFFFF"},
            {"type": "line", "x1": 18, "y1": 33, "x2": 18, "y2": 42, "stroke_width": 0.76},
        ],
    },
    "analyzer_indicator": {
        "size": (36, 42),
        "ports": {"process": (18.0, 42.0, "in", "process", "bottom")},
        "hidden": False,
        "circle": (18, 17, 16),
        "shapes": [
            {"type": "circle", "cx": 18, "cy": 17, "r": 16, "fill": "#FFFFFF"},
            {"type": "line", "x1": 18, "y1": 33, "x2": 18, "y2": 42, "stroke_width": 0.76},
        ],
    },
    "temperature_transmitter": {
        "size": (42, 45),
        "ports": {
            "process": (18.0, 45.0, "in", "process", "bottom"),
            "signal": (42.0, 16.8, "out", "signal", "right"),
        },
        "hidden": False,
        "circle": (18, 16.8, 14.4),
        "signal_bridge": (32.4, 16.8, 42, 16.8),
        "shapes": [
            {"type": "circle", "cx": 18, "cy": 16.8, "r": 14.4, "fill": "#FFFFFF"},
            {"type": "line", "x1": 18, "y1": 31.2, "x2": 18, "y2": 45, "stroke_width": 0.76},
            {
                "type": "line",
                "x1": 32.4,
                "y1": 16.8,
                "x2": 42,
                "y2": 16.8,
                "stroke_width": 0.76,
                "dash": [2.5, 1.8],
            },
        ],
    },
    "flow_transmitter": {
        "size": (42, 45),
        "ports": {
            "process": (18.0, 45.0, "in", "process", "bottom"),
            "signal": (42.0, 16.8, "out", "signal", "right"),
        },
        "hidden": True,
        "circle": (18, 16.8, 14.4),
        "signal_bridge": (32.4, 16.8, 42, 16.8),
        "shapes": [
            {"type": "circle", "cx": 18, "cy": 16.8, "r": 14.4, "fill": "#FFFFFF"},
            {"type": "line", "x1": 18, "y1": 31.2, "x2": 18, "y2": 45, "stroke_width": 0.76},
            {
                "type": "line",
                "x1": 32.4,
                "y1": 16.8,
                "x2": 42,
                "y2": 16.8,
                "stroke_width": 0.76,
                "dash": [2.5, 1.8],
            },
        ],
    },
    "level_transmitter": {
        "size": (42, 32),
        "ports": {
            "process": (0.0, 16.0, "in", "process", "left"),
            "signal": (42.0, 16.0, "out", "signal", "right"),
        },
        "hidden": True,
        "circle": (21, 16, 14),
        "signal_bridge": (35, 16, 42, 16),
        "shapes": [
            {"type": "circle", "cx": 21, "cy": 16, "r": 14, "fill": "#FFFFFF"},
            {"type": "line", "x1": 0, "y1": 16, "x2": 7, "y2": 16, "stroke_width": 0.76},
            {
                "type": "line",
                "x1": 35,
                "y1": 16,
                "x2": 42,
                "y2": 16,
                "stroke_width": 0.76,
                "dash": [2.5, 1.8],
            },
        ],
    },
}


@pytest.mark.parametrize("key", sorted(TASK4_COMPACT_INSTRUMENTS))
def test_task4_compact_instrument_geometry_and_port_contracts(
    builtin_registry: SymbolRegistry, key: str
):
    expected = TASK4_COMPACT_INSTRUMENTS[key]
    symbol = builtin_registry.get(key)

    assert builtin_registry.is_hidden(key) is expected["hidden"]
    assert (symbol.width, symbol.height) == expected["size"]
    assert builtin_registry.bounds(key) == tuple(float(v) for v in expected["size"])
    assert symbol.category == "仪表"
    require_shapes_fit_the_intrinsic_box(symbol)
    assert len(symbol.shapes) <= 25
    assert _port_contracts(builtin_registry, key) == expected["ports"]
    assert set(builtin_registry.port_map(key)) == set(expected["ports"])

    assert [shape for shape in symbol.shapes if shape["type"] == "text"] == []
    assert symbol.shapes == expected["shapes"]
    lines = _lines(symbol)
    assert lines and all(line["stroke_width"] == pytest.approx(0.76) for line in lines)

    dashed = [line for line in lines if "dash" in line]
    if "signal_bridge" in expected:
        bx1, by1, bx2, by2 = expected["signal_bridge"]
        assert dashed == [
            {
                "type": "line",
                "x1": bx1,
                "y1": by1,
                "x2": bx2,
                "y2": by2,
                "stroke_width": 0.76,
                "dash": [2.5, 1.8],
            }
        ]
        assert (bx1, by1, bx2, by2) == (
            pytest.approx(expected["circle"][0] + expected["circle"][2]),
            pytest.approx(expected["circle"][1]),
            pytest.approx(expected["ports"]["signal"][0]),
            pytest.approx(expected["ports"]["signal"][1]),
        )
    else:
        assert dashed == []

    # Collinear lines (divider / stems / signal bridge) may meet at endpoints only.
    horizontal = [line for line in lines if line["y1"] == line["y2"]]
    for index, first in enumerate(horizontal):
        for second in horizontal[index + 1 :]:
            assert first["y1"] == second["y1"]
            overlap = min(max(first["x1"], first["x2"]), max(second["x1"], second["x2"])) - max(
                min(first["x1"], first["x2"]), min(second["x1"], second["x2"])
            )
            assert overlap <= 1e-9

    assert "GB/T 2625" in symbol.description
    assert "上半圆" in symbol.description and "下半圆" in symbol.description
    assert "占位图例" not in symbol.description


@pytest.mark.parametrize(
    ("key", "func_code"),
    [
        ("temperature_element", "TE"),
        ("analyzer_indicator", "AI"),
        ("temperature_transmitter", "TT"),
        ("flow_transmitter", "FT"),
        ("level_transmitter", "LT"),
    ],
)
def test_task4_compact_instruments_render_upper_function_and_lower_loop(
    builtin_registry: SymbolRegistry, key: str, func_code: str
):
    width, height = TASK4_COMPACT_INSTRUMENTS[key]["size"]
    cx, cy, _ = TASK4_COMPACT_INSTRUMENTS[key]["circle"]

    plain = SymbolElement(
        id=f"plain_{key}",
        symbol_key=key,
        position=Point(x=100.0, y=100.0),
        width=float(width),
        height=float(height),
        label=f"{func_code}-101",
    )
    plain_root = ElementTree.fromstring(render_svg(Document(elements=[plain]), builtin_registry))
    plain_texts = [
        "".join(node.itertext()).strip()
        for node in plain_root.iter()
        if node.tag.rsplit("}", 1)[-1] == "text"
    ]
    assert f"{func_code}-101" in plain_texts
    assert func_code not in plain_texts

    isa = SymbolElement(
        id=f"isa_{key}",
        symbol_key=key,
        position=Point(x=100.0, y=100.0),
        width=float(width),
        height=float(height),
        metadata={"isa_bubble": {"func": func_code, "loop": "101", "mount": "local"}},
    )
    isa_root = ElementTree.fromstring(render_svg(Document(elements=[isa]), builtin_registry))
    isa_nodes = {
        "".join(node.itertext()).strip(): node
        for node in isa_root.iter()
        if node.tag.rsplit("}", 1)[-1] == "text"
    }
    assert set(isa_nodes) == {func_code, "101"}
    assert float(isa_nodes[func_code].attrib["x"]) == float(cx)
    assert float(isa_nodes["101"].attrib["x"]) == float(cx)
    assert float(isa_nodes[func_code].attrib["y"]) < cy
    assert float(isa_nodes["101"].attrib["y"]) > cy


def test_task4_hidden_sets_exact_and_hidden_definitions_deserialize_and_render(
    builtin_registry: SymbolRegistry,
):
    expected_standard_hidden = {
        "off_page_connector",
        "flow_transmitter",
        "level_transmitter",
        "diamond_decision",
        "parallelogram_io",
        "cube_cabinet",
        "cylinder_vessel",
        "callout_bubble",
        "block_arrow_right",
        "octagon_box",
    }
    assert HIDDEN_BUILTIN_SYMBOL_KEYS.get("symbols.json", frozenset()) == frozenset(
        {"system_interface"}
    )
    assert HIDDEN_BUILTIN_SYMBOL_KEYS.get("standard_symbols.json", frozenset()) == frozenset(
        expected_standard_hidden
    )
    assert set(HIDDEN_BUILTIN_SYMBOL_KEYS) == {
        "symbols.json",
        "standard_symbols.json",
        "gas_system_symbols.json",
    }
    assert HIDDEN_BUILTIN_SYMBOL_KEYS.get("gas_system_symbols.json") == frozenset(
        HIDDEN_DWG_GAS_KEYS
    )
    for other_file in ("flow_symbols.json",):
        assert HIDDEN_BUILTIN_SYMBOL_KEYS.get(other_file, frozenset()) == frozenset()

    for key in sorted(HIDDEN_BUILTIN_KEYS):
        assert builtin_registry.exists(key) is True, key
        assert builtin_registry.is_hidden(key) is True, key
        definition = builtin_registry.get(key)
        assert definition.key == key and definition.shapes, key
        assert key not in {symbol.key for symbol in builtin_registry.list()}
        assert f"- {key}: " not in builtin_registry.as_prompt_catalog()
        assert builtin_registry.migration_for(key) is None

    for visible_key in (
        "temperature_element",
        "analyzer_indicator",
        "temperature_transmitter",
        "hexagon_tag",
        "revision_cloud",
        "trapezoid_hopper",
    ):
        assert builtin_registry.is_hidden(visible_key) is False, visible_key

    elements = [
        {
            "id": f"hist_{index}",
            "type": "symbol",
            "symbol_key": key,
            "position": {"x": (index % 4) * 200.0, "y": (index // 4) * 200.0},
            "width": builtin_registry.get(key).width,
            "height": builtin_registry.get(key).height,
        }
        for index, key in enumerate(sorted(HIDDEN_BUILTIN_KEYS))
    ]
    restored = Document.model_validate(
        {
            "id": "historical_hidden_doc",
            "name": "历史图纸",
            "canvas": {"width": 1200, "height": 1400},
            "elements": elements,
        }
    )
    assert len(restored.elements) == len(HIDDEN_BUILTIN_KEYS)
    svg = render_svg(restored, builtin_registry)
    assert "<svg" in svg
    for key in HIDDEN_BUILTIN_KEYS:
        assert f'data-symbol-key="{key}"' in svg


def test_cylinder_vessel_definition_and_m7_frozen_digest_unchanged(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("cylinder_vessel")
    assert builtin_registry.is_hidden("cylinder_vessel") is True
    assert (symbol.name, symbol.category) == ("立式圆柱体", "基础图元")
    assert (symbol.width, symbol.height) == (70, 100)
    assert [(p.id, p.x, p.y, p.direction, p.medium) for p in symbol.ports] == [
        ("top", 35.0, 6.0, "in", "process"),
        ("bottom", 35.0, 94.0, "out", "process"),
        ("in", 0.0, 50.0, "in", "process"),
        ("out", 70.0, 50.0, "out", "process"),
    ]
    assert symbol.shapes == [
        {"type": "path", "d": "M 0,20 C 0,5 70,5 70,20 L 70,80 C 70,95 0,95 0,80 Z"},
        {"type": "path", "d": "M 0,20 C 0,35 70,35 70,20"},
    ]

    frozen = freeze_symbol_geometry(
        ["buffer_tank", "cylinder_vessel", "fractionation_column", "positive_displacement_pump"],
        registry=builtin_registry,
    )
    assert frozen.digest == "7253f2d415d12df0360e76d22c4a21f2220b6e9ba94848734c762739cea7cc1f"


@pytest.mark.parametrize(
    ("key", "bridge_left_x", "cy", "port_x"),
    [
        ("temperature_transmitter", 32.4, 16.8, 42.0),
        ("flow_transmitter", 32.4, 16.8, 42.0),
        ("level_transmitter", 35.0, 16.0, 42.0),
    ],
)
def test_transmitter_signal_dash_bridge_meets_external_instrument_connector(
    builtin_registry: SymbolRegistry, key: str, bridge_left_x: float, cy: float, port_x: float
):
    definition = builtin_registry.get(key)
    position = Point(x=100.0, y=100.0)
    symbol_element = SymbolElement(
        id=f"tx_{key}",
        symbol_key=key,
        position=position,
        width=definition.width,
        height=definition.height,
    )
    # Global signal port coordinate on the symbol boundary (position + local port).
    gx = position.x + port_x
    gy = position.y + cy
    external = ConnectorElement(
        id=f"sig_ext_{key}",
        points=[Point(x=gx, y=gy), Point(x=gx + 90.0, y=gy)],
        source=ConnectorEndpoint(
            element_id=symbol_element.id, port_id="signal", point=Point(x=gx, y=gy)
        ),
        routing="manual",
        medium="signal",
        flow_direction="none",
        style=Style(stroke="#000000", stroke_width=0.76, dash=[2.5, 1.8]),
        metadata={"line_service_tier": "instrument"},
    )
    root = ElementTree.fromstring(
        render_svg(Document(elements=[symbol_element, external]), builtin_registry)
    )

    groups = [
        node
        for node in root.iter()
        if node.tag.rsplit("}", 1)[-1] == "g"
        and node.attrib.get("data-symbol-key") == key
    ]
    assert len(groups) == 1
    bridge_nodes = [
        node
        for node in _tags_under(groups[0], "line")
        if float(node.attrib["x1"]) == pytest.approx(bridge_left_x)
        and float(node.attrib["x2"]) == pytest.approx(port_x)
        and float(node.attrib["y1"]) == pytest.approx(cy)
        and float(node.attrib["y2"]) == pytest.approx(cy)
    ]
    assert len(bridge_nodes) == 1
    assert bridge_nodes[0].attrib.get("stroke-dasharray") == "2.5,1.8"
    assert float(bridge_nodes[0].attrib["stroke-width"]) == pytest.approx(0.76)

    ext_nodes = [
        node
        for node in _tags_under(root, "polyline")
        if node.attrib.get("id") == external.id
    ]
    assert len(ext_nodes) == 1
    ext_attrib = ext_nodes[0].attrib
    assert ext_attrib.get("stroke-dasharray") == "2.5,1.8"
    assert float(ext_attrib["stroke-width"]) == pytest.approx(0.76)
    assert ext_attrib.get("data-medium") == "signal"
    ext_points = [
        (float(pair.split(",")[0]), float(pair.split(",")[1]))
        for pair in ext_attrib["points"].split()
    ]
    assert ext_points == [(gx, gy), (gx + 90.0, gy)]

    # Zero process flow arrowheads on the instrument signal connector.
    arrow_polys = [
        node
        for node in _tags_under(root, "polygon")
        if node.attrib.get("data-arrow-for") == external.id
    ]
    assert arrow_polys == []

    # Bridge (local [bridge_left_x, port_x] shifted by position.x) and external segment
    # touch at the port boundary gx only -- zero collinear overlap.
    bridge_global_start = position.x + bridge_left_x
    bridge_global_end = position.x + port_x
    overlap = min(bridge_global_end, gx + 90.0) - max(bridge_global_start, gx)
    assert overlap == pytest.approx(0.0)


def test_hexagon_tag_single_hexagon_signal_medium_and_instrument_category(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("hexagon_tag")

    assert builtin_registry.is_hidden("hexagon_tag") is False
    assert symbol.category == "仪表"
    assert symbol.width == 42
    assert symbol.height == pytest.approx(36.373067)
    bound_w, bound_h = builtin_registry.bounds("hexagon_tag")
    assert bound_w == 42.0
    assert bound_h == pytest.approx(36.373067)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert len(symbol.shapes) == 1
    outline = symbol.shapes[0]
    assert outline == {
        "type": "polyline",
        "points": [
            [31.5, 0],
            [42, 18.1865335],
            [31.5, 36.373067],
            [10.5, 36.373067],
            [0, 18.1865335],
            [10.5, 0],
        ],
        "closed": True,
        "fill": "#FFFFFF",
        "stroke_width": 0.76,
    }

    # Regular R=21 hexagon: equal side lengths and all 6 vertices on circumcircle.
    pts = [(float(x), float(y)) for x, y in outline["points"]]
    center_x, center_y = 21.0, symbol.height / 2.0
    sides = [
        hypot(pts[(i + 1) % 6][0] - pts[i][0], pts[(i + 1) % 6][1] - pts[i][1])
        for i in range(6)
    ]
    assert all(side == pytest.approx(21.0, abs=1e-5) for side in sides)
    assert all(
        hypot(x - center_x, y - center_y) == pytest.approx(21.0, abs=1e-5) for x, y in pts
    )

    assert {p.id: p.name for p in symbol.ports} == {
        "in": "输入口",
        "out": "输出口",
        "top": "顶部引脚",
        "bottom": "底部引脚",
    }
    assert _port_contracts(builtin_registry, "hexagon_tag") == {
        "in": (0.0, 18.1865335, "in", "signal", "left"),
        "out": (42.0, 18.1865335, "out", "signal", "right"),
        "top": (21.0, 0.0, "bidirectional", "signal", "top"),
        "bottom": (21.0, 36.373067, "bidirectional", "signal", "bottom"),
    }
    normalized = builtin_registry.normalized_ports("hexagon_tag")
    assert normalized["in"] == pytest.approx((0.0, 0.5))
    assert normalized["out"] == pytest.approx((1.0, 0.5))
    assert normalized["top"] == pytest.approx((0.5, 0.0))
    assert normalized["bottom"] == pytest.approx((0.5, 1.0))

    group = _rendered_symbol_group(builtin_registry, "hexagon_tag")
    assert _tags_under(group, "text") == []
    assert _tags_under(group, "path") == [] and _tags_under(group, "polyline") == []
    polygons = _tags_under(group, "polygon")
    assert len(polygons) == 1
    assert polygons[0].attrib.get("fill") == "#FFFFFF"
    assert polygons[0].attrib.get("stroke-width") == "0.76"


def test_revision_cloud_outline_without_triangle_or_ports_remains_visible(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("revision_cloud")

    assert builtin_registry.is_hidden("revision_cloud") is False
    assert (symbol.width, symbol.height) == (100, 70)
    assert symbol.ports == []
    assert _port_contracts(builtin_registry, "revision_cloud") == {}
    require_shapes_fit_the_intrinsic_box(symbol)
    assert len(symbol.shapes) == 1
    cloud = symbol.shapes[0]
    assert cloud["type"] == "path"
    assert cloud.get("fill") == "#FFFFFF"
    assert cloud.get("stroke_width") == pytest.approx(0.76)
    min_x, min_y, max_x, max_y = unstroked_shape_bounds(cloud)
    assert max_x - min_x >= 80.0 and max_y - min_y >= 50.0
    assert len(sample_symbol_path(cloud["d"])) >= 12

    group = _rendered_symbol_group(builtin_registry, "revision_cloud")
    assert len(_tags_under(group, "path")) == 1
    assert _tags_under(group, "polygon") == []
    assert _tags_under(group, "text") == []


def test_trapezoid_hopper_normalized_container_hopper_without_suspended_lines(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("trapezoid_hopper")

    assert builtin_registry.is_hidden("trapezoid_hopper") is False
    assert symbol.category == "容器"
    assert (symbol.width, symbol.height) == (80, 60)
    require_shapes_fit_the_intrinsic_box(symbol)
    assert len(symbol.shapes) <= 25
    assert _port_contracts(builtin_registry, "trapezoid_hopper") == {
        "feed": (40.0, 0.0, "in", "process", "top"),
        "discharge": (40.0, 60.0, "out", "process", "bottom"),
        "overflow_left": (12.0, 30.0, "out", "process", "interior"),
        "overflow_right": (68.0, 30.0, "out", "process", "interior"),
    }

    shells = [
        shape
        for shape in symbol.shapes
        if shape["type"] == "path" and shape.get("fill") == "#FFFFFF"
    ]
    assert len(shells) == 1
    assert shells[0]["d"] == "M 0,0 L 80,0 L 55,60 L 25,60 Z"
    assert all("dash" not in shape for shape in symbol.shapes)
    lines = _lines(symbol)
    assert len(lines) == 1
    assert (lines[0]["x1"], lines[0]["y1"], lines[0]["x2"], lines[0]["y2"]) == (
        12.5,
        30.0,
        67.5,
        30.0,
    )
    assert lines[0]["stroke_width"] == pytest.approx(0.76)
    assert "GB/T 20063.12" in symbol.description

    group = _rendered_symbol_group(builtin_registry, "trapezoid_hopper")
    assert _tags_under(group, "text") == []
    assert all("stroke-dasharray" not in node.attrib for node in group.iter())


TASK6_NEW_KEYS = (
    "compressor",
    "centrifugal_fan",
    "turbine_expander",
    "ejector",
    "packed_column",
    "fixed_bed_reactor",
    "reboiler",
    "spherical_tank",
    "pneumatic_shutoff_valve",
    "breather_valve",
    "air_damper",
    "pipe_cross",
    "pipe_cap",
    "y_strainer",
    "local_instrument",
    "panel_instrument",
    "dcs_instrument",
    "sis_instrument",
    "inline_flowmeter",
)

TASK6_EXPECTED_META = {
    "compressor": ("风机", 100, 90),
    "centrifugal_fan": ("风机", 100, 100),
    "turbine_expander": ("风机", 110, 80),
    "ejector": ("泵", 110, 70),
    "packed_column": ("容器", 80, 140),
    "fixed_bed_reactor": ("容器", 100, 140),
    "reboiler": ("换热设备", 120, 100),
    "spherical_tank": ("容器", 120, 120),
    "pneumatic_shutoff_valve": ("阀门", 44, 48),
    "breather_valve": ("安全附件", 40, 40),
    "air_damper": ("阀门", 48, 36),
    "pipe_cross": ("管件", 36, 36),
    "pipe_cap": ("管件", 32, 32),
    "y_strainer": ("过滤设备", 64, 56),
    "local_instrument": ("仪表", 40, 40),
    "panel_instrument": ("仪表", 40, 40),
    "dcs_instrument": ("仪表", 40, 40),
    "sis_instrument": ("仪表", 40, 40),
    "inline_flowmeter": ("仪表", 44, 32),
}

TASK6_EXPECTED_PORTS = {
    "compressor": {
        "in": (0.0, 45.0, "in", "gas", "left"),
        "out": (100.0, 45.0, "out", "gas", "right"),
    },
    "centrifugal_fan": {
        "in": (0.0, 58.0, "in", "gas", "left"),
        "out": (80.0, 0.0, "out", "gas", "top"),
    },
    "turbine_expander": {
        "in": (0.0, 40.0, "in", "gas", "left"),
        "out": (110.0, 40.0, "out", "gas", "right"),
    },
    "ejector": {
        "motive": (0.0, 35.0, "in", "utility", "left"),
        "suction": (56.0, 0.0, "in", "process", "top"),
        "discharge": (110.0, 35.0, "out", "process", "right"),
    },
    "packed_column": {
        "overhead": (40.0, 0.0, "out", "gas", "top"),
        "bottom": (40.0, 140.0, "out", "process", "bottom"),
        "spray_in": (0.0, 34.0, "in", "process", "left"),
        "gas_in": (80.0, 72.0, "in", "gas", "right"),
    },
    "fixed_bed_reactor": {
        "in": (50.0, 0.0, "in", "process", "top"),
        "out": (50.0, 140.0, "out", "process", "bottom"),
        "side_in": (0.0, 70.0, "in", "process", "left"),
        "side_out": (100.0, 70.0, "out", "process", "right"),
    },
    "reboiler": {
        "process_in": (36.0, 100.0, "in", "process", "bottom"),
        "vapor_out": (60.0, 0.0, "out", "process", "top"),
        "heating_in": (0.0, 40.0, "in", "utility", "left"),
        "condensate_out": (120.0, 68.0, "out", "condensate", "right"),
    },
    "spherical_tank": {
        "top": (60.0, 0.0, "out", "process", "top"),
        "bottom": (60.0, 120.0, "out", "process", "bottom"),
        "in": (0.0, 52.0, "in", "process", "left"),
        "out": (120.0, 52.0, "out", "process", "right"),
    },
    "pneumatic_shutoff_valve": {
        "in": (0.0, 34.0, "in", "process", "left"),
        "out": (44.0, 34.0, "out", "process", "right"),
        "signal": (44.0, 12.0, "in", "signal", "right"),
    },
    "breather_valve": {
        "vent_left": (0.0, 20.0, "out", "vent", "left"),
        "vent_right": (40.0, 20.0, "out", "vent", "right"),
        "process": (20.0, 40.0, "in", "process", "bottom"),
    },
    "air_damper": {
        "in": (0.0, 19.0, "in", "gas", "left"),
        "out": (48.0, 19.0, "out", "gas", "right"),
    },
    "pipe_cross": {
        "left": (0.0, 18.0, "bidirectional", "process", "left"),
        "right": (36.0, 18.0, "bidirectional", "process", "right"),
        "top": (18.0, 0.0, "bidirectional", "process", "top"),
        "bottom": (18.0, 36.0, "bidirectional", "process", "bottom"),
    },
    "pipe_cap": {
        "in": (0.0, 16.0, "in", "process", "left"),
    },
    "y_strainer": {
        "in": (0.0, 20.0, "in", "process", "left"),
        "out": (64.0, 20.0, "out", "process", "right"),
    },
    "local_instrument": {
        "in": (0.0, 20.0, "in", "signal", "left"),
        "out": (40.0, 20.0, "out", "signal", "right"),
    },
    "panel_instrument": {
        "in": (0.0, 20.0, "in", "signal", "left"),
        "out": (40.0, 20.0, "out", "signal", "right"),
    },
    "dcs_instrument": {
        "in": (0.0, 20.0, "in", "signal", "left"),
        "out": (40.0, 20.0, "out", "signal", "right"),
    },
    "sis_instrument": {
        "in": (0.0, 20.0, "in", "signal", "left"),
        "out": (40.0, 20.0, "out", "signal", "right"),
    },
    "inline_flowmeter": {
        "in": (0.0, 16.0, "in", "process", "left"),
        "out": (44.0, 16.0, "out", "process", "right"),
    },
}


def test_task6_all_19_keys_unique_visible_model_valid_and_crafted(
    builtin_registry: SymbolRegistry,
):
    assert len(TASK6_NEW_KEYS) == 19
    assert len(set(TASK6_NEW_KEYS)) == 19
    assert set(TASK6_EXPECTED_META) == set(TASK6_NEW_KEYS)
    assert set(TASK6_EXPECTED_PORTS) == set(TASK6_NEW_KEYS)

    entries_by_file = {
        path.name: _load_file(path)
        for path in BUILTIN_FILES
    }
    total_definitions = sum(len(entries) for entries in entries_by_file.values())
    assert total_definitions == 167
    assert len(builtin_registry.list()) == 143
    assert len(HIDDEN_BUILTIN_KEYS) == 24

    prompt_catalog = builtin_registry.as_prompt_catalog()
    visible_keys = {symbol.key for symbol in builtin_registry.list()}
    standard_keys = [item["key"] for item in entries_by_file["standard_symbols.json"]]

    for key in TASK6_NEW_KEYS:
        assert not key.startswith("dwg_gas_")
        owners = [
            name
            for name, entries in entries_by_file.items()
            if key in {item["key"] for item in entries}
        ]
        assert owners == ["standard_symbols.json"], key
        assert standard_keys.count(key) == 1

        assert builtin_registry.exists(key) is True, key
        assert builtin_registry.is_hidden(key) is False, key
        assert key in visible_keys, key
        assert key not in HIDDEN_BUILTIN_KEYS
        assert f"- {key}: " in prompt_catalog

        symbol = builtin_registry.get(key)
        assert SymbolDefinition.model_validate(symbol.model_dump()) == symbol
        category, width, height = TASK6_EXPECTED_META[key]
        assert (symbol.category, symbol.width, symbol.height) == (category, width, height)
        assert symbol.name.strip() and symbol.description.strip()
        assert "GB/T" in symbol.description or "HG/T" in symbol.description

        require_shapes_fit_the_intrinsic_box(symbol)
        assert 1 <= len(symbol.shapes) <= 25
        if key != "pipe_cross":
            assert any(shape.get("fill") == "#FFFFFF" for shape in symbol.shapes), key
            assert any(
                isinstance(shape.get("stroke_width"), (int, float))
                and not isinstance(shape.get("stroke_width"), bool)
                and 0.70 <= float(shape["stroke_width"]) <= 1.0
                for shape in symbol.shapes
            ), key
        assert all(shape.get("type") != "text" for shape in symbol.shapes), key
        shape_json = json.dumps(symbol.shapes, ensure_ascii=False)
        for fixed_label in ("PI", "TI", "DCS", "SIS", "XV"):
            assert fixed_label not in shape_json, (key, fixed_label)

        assert symbol.ports, key
        assert _port_contracts(builtin_registry, key) == TASK6_EXPECTED_PORTS[key], key
        for port in symbol.ports:
            assert 0.0 <= port.x <= symbol.width
            assert 0.0 <= port.y <= symbol.height
            assert builtin_registry.port_sides(key)[port.id] != "interior"

        group = _rendered_symbol_group(builtin_registry, key)
        assert _tags_under(group, "text") == [], key
        if key != "pipe_cross":
            assert any(node.attrib.get("fill") == "#FFFFFF" for node in group.iter()), key
            assert any(
                node.attrib.get("stroke-width") == "0.76" for node in group.iter()
            ), key


def test_task6_proportion_craft_and_m7_invariants_hold_with_new_keys():
    proportions = audit_symbol_proportions()
    assert proportions["migration_candidates"] == []
    for catalog in proportions["catalogs"]:
        assert catalog["outliers"] == [], catalog["catalog"]

    craft = audit_symbol_visual_craftsmanship()
    assert craft["cluttered_symbols"] == []
    assert craft["missing_white_mask"] == []
    assert craft["missing_fine_stroke"] == []

    frozen = freeze_symbol_geometry(
        ["buffer_tank", "cylinder_vessel", "fractionation_column", "positive_displacement_pump"],
        registry=SymbolRegistry(),
    )
    assert frozen.digest == "7253f2d415d12df0360e76d22c4a21f2220b6e9ba94848734c762739cea7cc1f"


def test_task6_compressor_gb_converging_chords_and_boundary_ports(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("compressor")
    circles = [shape for shape in symbol.shapes if shape["type"] == "circle"]
    assert len(circles) == 1
    casing = circles[0]
    assert (casing["cx"], casing["cy"], casing["r"]) == (50.0, 45.0, 32.0)
    assert casing.get("fill") == "#FFFFFF"
    assert casing.get("stroke_width", 1.32) == pytest.approx(1.32)

    chords = _inclined_lines(symbol)
    assert len(chords) == 2
    assert all(chord["stroke_width"] == pytest.approx(0.76) for chord in chords)
    left_ends, right_ends = [], []
    for chord in chords:
        p1, p2 = (float(chord["x1"]), float(chord["y1"])), (float(chord["x2"]), float(chord["y2"]))
        left, right = (p1, p2) if p1[0] < p2[0] else (p2, p1)
        left_ends.append(left)
        right_ends.append(right)
        assert hypot(p1[0] - 50.0, p1[1] - 45.0) == pytest.approx(32.0, abs=0.25)
        assert hypot(p2[0] - 50.0, p2[1] - 45.0) == pytest.approx(32.0, abs=0.25)
    left_ends.sort()
    right_ends.sort()
    assert left_ends[0][0] == left_ends[1][0] == 34.0
    assert right_ends[0][0] == right_ends[1][0] == 77.7
    assert left_ends[0][1] + left_ends[1][1] == pytest.approx(90.0)
    assert right_ends[0][1] + right_ends[1][1] == pytest.approx(90.0)
    assert right_ends[0][1] < right_ends[1][1]
    right_spread = right_ends[1][1] - right_ends[0][1]
    left_spread = left_ends[1][1] - left_ends[0][1]
    assert 0 < right_spread < left_spread

    assert any(
        line["y1"] == line["y2"] == 45.0 and min(line["x1"], line["x2"]) == 0.0
        for line in _lines(symbol)
    )
    assert any(
        line["y1"] == line["y2"] == 45.0 and max(line["x1"], line["x2"]) == 100.0
        for line in _lines(symbol)
    )
    group = _rendered_symbol_group(builtin_registry, "compressor")
    assert len(_tags_under(group, "circle")) == 1
    assert len(_tags_under(group, "line")) == 6


def test_task6_centrifugal_fan_volute_nozzle_impeller_distinct_from_axial_fan(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("centrifugal_fan")
    axial = builtin_registry.get("axial_fan")
    assert symbol.shapes != axial.shapes
    assert _inclined_lines(symbol) == []

    paths = [shape for shape in symbol.shapes if shape["type"] == "path"]
    assert len(paths) == 1
    volute = paths[0]
    assert volute["d"] == "M 68 27.0 A 32 32 0 1 0 92 58 L 92 6 L 68 6 Z"
    assert volute.get("fill") == "#FFFFFF"
    assert volute.get("stroke_width", 1.32) == pytest.approx(1.32)

    circles = [shape for shape in symbol.shapes if shape["type"] == "circle"]
    assert len(circles) == 1
    impeller = circles[0]
    assert (impeller["cx"], impeller["cy"], impeller["r"]) == (60.0, 58.0, 13.0)
    assert impeller["stroke_width"] == pytest.approx(0.76)

    group = _rendered_symbol_group(builtin_registry, "centrifugal_fan")
    assert len(_tags_under(group, "circle")) == 1
    assert len(_tags_under(group, "path")) == 1
    assert len(_tags_under(group, "polyline")) == 0


def test_task6_turbine_expander_trapezoid_narrow_inlet_wide_outlet(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("turbine_expander")
    closed = _closed_polylines(symbol)
    assert len(closed) == 1
    casing = closed[0]
    assert casing["points"] == [[26, 24], [84, 8], [84, 72], [26, 56]]
    assert casing.get("fill") == "#FFFFFF"
    assert casing.get("stroke_width", 1.32) == pytest.approx(1.32)

    pts = [(float(x), float(y)) for x, y in casing["points"]]
    left_edge = hypot(pts[3][0] - pts[0][0], pts[3][1] - pts[0][1])
    right_edge = hypot(pts[2][0] - pts[1][0], pts[2][1] - pts[1][1])
    assert left_edge == pytest.approx(32.0)
    assert right_edge == pytest.approx(64.0)
    assert left_edge < right_edge

    interior_stage_lines = [
        line
        for line in _lines(symbol)
        if line["x1"] == line["x2"] and 26 < line["x1"] < 84
    ]
    assert interior_stage_lines == []
    assert _tags_under(_rendered_symbol_group(builtin_registry, "turbine_expander"), "path") == []


def test_task6_ejector_planar_nozzle_throat_diffuser_and_three_media_ports(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("ejector")
    assert symbol.shapes and all(shape["type"] != "path" for shape in symbol.shapes)
    closed = _closed_polylines(symbol)
    assert len(closed) == 2
    body = next(s for s in closed if len(s["points"]) == 8)
    nozzle_cone = next(s for s in closed if len(s["points"]) == 3)
    assert body["points"] == [
        [22, 23],
        [50, 30],
        [64, 30],
        [96, 20],
        [96, 50],
        [64, 40],
        [50, 40],
        [22, 47],
    ]
    assert body.get("fill") == "#FFFFFF"
    assert nozzle_cone["points"] == [[30, 29], [46, 35], [30, 41]]
    assert nozzle_cone.get("stroke_width") == pytest.approx(0.76)

    lines = _lines(symbol)
    assert any(
        (line["x1"], line["y1"], line["x2"], line["y2"]) == (56, 0, 56, 30)
        for line in lines
    )
    assert any(
        (line["x1"], line["y1"], line["x2"], line["y2"]) == (0, 35, 30, 35)
        for line in lines
    )
    assert any(
        (line["x1"], line["y1"], line["x2"], line["y2"]) == (96, 35, 110, 35)
        for line in lines
    )
    group = _rendered_symbol_group(builtin_registry, "ejector")
    assert len(_tags_under(group, "polygon")) == 2
    assert _tags_under(group, "text") == []


def test_task6_packed_column_packing_crosses_supports_and_spray_head_distinct_from_trays(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("packed_column")
    assert len(symbol.shapes) <= 25
    shells = [
        shape
        for shape in symbol.shapes
        if shape["type"] == "path" and shape.get("fill") == "#FFFFFF"
    ]
    assert len(shells) == 1
    assert shells[0]["d"] == "M 6 20 A 34 16 0 0 1 74 20 L 74 120 A 34 16 0 0 1 6 120 Z"

    support_lines = [
        line
        for line in _lines(symbol)
        if line["y1"] == line["y2"] and line["y1"] in (48, 102)
    ]
    assert len(support_lines) == 2
    for line in support_lines:
        assert (min(line["x1"], line["x2"]), max(line["x1"], line["x2"])) == (6, 74)
        assert line["stroke_width"] == pytest.approx(0.76)

    crosses = _inclined_lines(symbol)
    assert len(crosses) == 2
    assert all(line["stroke_width"] == pytest.approx(0.76) for line in crosses)
    assert sorted((line["x1"], line["y1"], line["x2"], line["y2"]) for line in crosses) == [
        (6, 48, 74, 102),
        (6, 102, 74, 48),
    ]

    spray_bar = [
        line
        for line in _lines(symbol)
        if (line["x1"], line["y1"], line["x2"], line["y2"]) == (6, 34, 60, 34)
    ]
    assert len(spray_bar) == 1 and spray_bar[0]["stroke_width"] == pytest.approx(0.76)
    spray_ticks = [
        line
        for line in _lines(symbol)
        if line["x1"] == line["x2"] in (24, 40, 56) and (line["y1"], line["y2"]) == (34, 41)
    ]
    assert len(spray_ticks) == 3
    assert all(line["stroke_width"] == pytest.approx(0.76) for line in spray_ticks)

    tray_symbol = builtin_registry.get("fractionation_column")
    assert symbol.shapes != tray_symbol.shapes
    tray_interior_horizontals = [
        line
        for line in _lines(tray_symbol)
        if line["y1"] == line["y2"] and 30 < line["y1"] < 130
    ]
    assert len(tray_interior_horizontals) == 4
    assert support_lines != tray_interior_horizontals


def test_task6_fixed_bed_reactor_grid_bed_geometry_and_process_ports(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("fixed_bed_reactor")
    shells = [
        shape
        for shape in symbol.shapes
        if shape["type"] == "path" and shape.get("fill") == "#FFFFFF"
    ]
    assert len(shells) == 1
    assert shells[0]["d"] == "M 10 22 A 40 18 0 0 1 90 22 L 90 118 A 40 18 0 0 1 10 118 Z"
    crosses = _inclined_lines(symbol)
    assert len(crosses) == 4
    assert all(line["stroke_width"] == pytest.approx(0.76) for line in crosses)
    assert sorted((line["x1"], line["y1"], line["x2"], line["y2"]) for line in crosses) == [
        (10, 34, 90, 62),
        (10, 62, 90, 34),
        (10, 78, 90, 106),
        (10, 106, 90, 78),
    ]

    support_lines = [
        line
        for line in _lines(symbol)
        if line["y1"] == line["y2"] and line["y1"] in (34, 62, 78, 106)
    ]
    assert len(support_lines) == 4
    for line in support_lines:
        assert (line["x1"], line["x2"]) == (10, 90)
        assert line["stroke_width"] == pytest.approx(0.76)

    assert all(port.medium == "process" for port in symbol.ports)


def test_task6_reboiler_white_shell_serpentine_coil_and_explicit_media(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("reboiler")
    shells = [
        shape
        for shape in symbol.shapes
        if shape["type"] == "path" and shape.get("fill") == "#FFFFFF"
    ]
    assert len(shells) == 1
    assert shells[0]["d"] == "M 18 32 L 38 32 L 52 16 L 98 16 A 12 34 0 0 1 98 84 L 18 84 A 10 26 0 0 1 18 32 Z"

    coils = [
        shape
        for shape in symbol.shapes
        if shape["type"] == "path" and shape.get("stroke_width") == pytest.approx(0.76)
    ]
    assert len(coils) == 1
    coil = coils[0]
    assert coil.get("fill", "none") == "none"
    points = sample_symbol_path(coil["d"])
    assert min(p[0] for p in points) >= 10 and max(p[0] for p in points) <= 106
    assert min(p[1] for p in points) >= 22 and max(p[1] for p in points) <= 86

    assert any(
        (line["x1"], line["y1"], line["x2"], line["y2"]) == (0, 40, 18, 40)
        for line in _lines(symbol)
    )
    assert any(
        (line["x1"], line["y1"], line["x2"], line["y2"]) == (98, 68, 120, 68)
        for line in _lines(symbol)
    )
    group = _rendered_symbol_group(builtin_registry, "reboiler")
    assert len(_tags_under(group, "path")) == 2
    coil_paths = [
        node
        for node in _tags_under(group, "path")
        if node.attrib.get("stroke-width") == "0.76"
    ]
    assert len(coil_paths) == 1


def test_task6_spherical_tank_white_sphere_support_legs_and_no_3d_shading(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("spherical_tank")
    circles = [shape for shape in symbol.shapes if shape["type"] == "circle"]
    assert len(circles) == 1
    shell = circles[0]
    assert (shell["cx"], shell["cy"], shell["r"]) == (60.0, 52.0, 44.0)
    assert shell.get("fill") == "#FFFFFF"
    assert shell.get("stroke_width", 1.32) == pytest.approx(1.32)
    assert all(shape["type"] != "path" for shape in symbol.shapes)

    legs = [
        line
        for line in _lines(symbol)
        if line["x1"] == line["x2"] and line["y2"] == 118
    ]
    assert len(legs) == 4
    assert sorted(line["x1"] for line in legs) == [24, 36, 84, 96]
    for leg in legs:
        expected_surface_y = 52.0 + (44.0**2 - (leg["x1"] - 60.0) ** 2) ** 0.5
        assert leg["y1"] == pytest.approx(expected_surface_y, abs=0.05)
        assert leg["y1"] > shell["cy"]

    for x1, y1, x2, y2 in (
        (60, 0, 60, 8),
        (60, 96, 60, 120),
        (0, 52, 16, 52),
        (104, 52, 120, 52),
    ):
        assert any(
            (line["x1"], line["y1"], line["x2"], line["y2"]) == (x1, y1, x2, y2)
            for line in _lines(symbol)
        )
    assert len(_tags_under(_rendered_symbol_group(builtin_registry, "spherical_tank"), "circle")) == 1


def test_task6_pneumatic_shutoff_valve_body_actuator_and_signal_port(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("pneumatic_shutoff_valve")
    triangles = [
        shape
        for shape in _closed_polylines(symbol)
        if len(shape["points"]) == 3 and shape.get("fill") == "#FFFFFF"
    ]
    assert len(triangles) == 2
    point_sets = {tuple(tuple(p) for p in t["points"]) for t in triangles}
    assert point_sets == {
        ((6, 26), (22, 34), (6, 42)),
        ((38, 26), (22, 34), (38, 42)),
    }

    actuators = [
        shape
        for shape in symbol.shapes
        if shape["type"] == "rect" and shape.get("fill") == "#FFFFFF"
    ]
    assert len(actuators) == 1
    actuator = actuators[0]
    assert (actuator["x"], actuator["y"], actuator["width"], actuator["height"]) == (
        10,
        4,
        24,
        16,
    )
    assert actuator.get("stroke_width", 1.32) == pytest.approx(1.32)

    fine = [
        line
        for line in _lines(symbol)
        if line.get("stroke_width") == pytest.approx(0.76)
    ]
    fine_spans = {(line["x1"], line["y1"], line["x2"], line["y2"]) for line in fine}
    assert (10, 12, 34, 12) in fine_spans
    assert (22, 12, 22, 34) in fine_spans

    bridge = [
        line
        for line in _lines(symbol)
        if (line["x1"], line["y1"], line["x2"], line["y2"]) == (34, 12, 44, 12)
    ]
    assert len(bridge) == 1
    assert bridge[0]["stroke_width"] == pytest.approx(0.76)
    assert bridge[0]["dash"] == [2.5, 1.8]

    piston = [
        line
        for line in _lines(symbol)
        if (line["x1"], line["y1"], line["x2"], line["y2"]) == (10, 12, 34, 12)
    ]
    assert len(piston) == 1
    assert "dash" not in piston[0]

    no_dash_shapes = [shape for shape in symbol.shapes if "dash" not in shape]
    assert len(no_dash_shapes) == 7
    assert len(symbol.shapes) == 8
    assert [shape for shape in symbol.shapes if "dash" in shape] == [bridge[0]]

    group = _rendered_symbol_group(builtin_registry, "pneumatic_shutoff_valve")
    polygons = _tags_under(group, "polygon")
    assert len(polygons) == 2
    assert all(node.attrib.get("fill") == "#FFFFFF" for node in polygons)
    assert len(_tags_under(group, "rect")) == 1

    rendered_lines = _tags_under(group, "line")
    dashed_rendered = [
        node for node in rendered_lines if "stroke-dasharray" in node.attrib
    ]
    assert len(dashed_rendered) == 1
    assert dashed_rendered[0].attrib.get("stroke-dasharray") == "2.5,1.8"
    assert dashed_rendered[0].attrib.get("stroke-width") == "0.76"
    assert (dashed_rendered[0].attrib.get("x1"), dashed_rendered[0].attrib.get("x2")) == ("34", "44")
    piston_rendered = [
        node
        for node in rendered_lines
        if node.attrib.get("x1") == "10"
        and node.attrib.get("x2") == "34"
        and node.attrib.get("y1") == "12"
    ]
    assert len(piston_rendered) == 1
    assert "stroke-dasharray" not in piston_rendered[0].attrib

    position = Point(x=100.0, y=100.0)
    symbol_element = SymbolElement(
        id="sv_pneumatic_shutoff_valve",
        symbol_key="pneumatic_shutoff_valve",
        position=position,
        width=symbol.width,
        height=symbol.height,
    )
    gx = position.x + 44.0
    gy = position.y + 12.0
    external = ConnectorElement(
        id="sig_ext_pneumatic_shutoff_valve",
        points=[Point(x=gx, y=gy), Point(x=gx + 90.0, y=gy)],
        source=ConnectorEndpoint(
            element_id=symbol_element.id, port_id="signal", point=Point(x=gx, y=gy)
        ),
        routing="manual",
        medium="signal",
        flow_direction="none",
        style=Style(stroke="#000000", stroke_width=0.76, dash=[2.5, 1.8]),
        metadata={"line_service_tier": "instrument"},
    )
    root = ElementTree.fromstring(
        render_svg(Document(elements=[symbol_element, external]), builtin_registry)
    )
    ext_nodes = [
        node for node in _tags_under(root, "polyline") if node.attrib.get("id") == external.id
    ]
    assert len(ext_nodes) == 1
    ext_attrib = ext_nodes[0].attrib
    assert ext_attrib.get("stroke-dasharray") == "2.5,1.8"
    assert ext_attrib.get("stroke-width") == "0.76"
    assert ext_attrib.get("data-medium") == "signal"
    ext_points = [
        (float(pair.split(",")[0]), float(pair.split(",")[1]))
        for pair in ext_attrib["points"].split()
    ]
    assert ext_points == [(gx, gy), (gx + 90.0, gy)]
    assert [
        node
        for node in _tags_under(root, "polygon")
        if node.attrib.get("data-arrow-for") == external.id
    ] == []

    bridge_global_start, bridge_global_end = position.x + 34.0, position.x + 44.0
    overlap = min(bridge_global_end, gx + 90.0) - max(bridge_global_start, gx)
    assert overlap == pytest.approx(0.0)
    assert piston[0]["y1"] == piston[0]["y2"] == bridge[0]["y1"] == bridge[0]["y2"] == 12


def test_task6_breather_valve_pressure_vacuum_body_hood_and_ports(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("breather_valve")
    triangles = [
        shape
        for shape in _closed_polylines(symbol)
        if len(shape["points"]) == 3 and shape.get("fill") == "#FFFFFF"
    ]
    assert len(triangles) == 2
    assert any(
        shape["type"] == "path" and shape["d"] == "M 8 11 Q 20 3 32 11"
        for shape in symbol.shapes
    )
    assert any(
        (line["x1"], line["y1"], line["x2"], line["y2"]) == (0, 20, 16, 20)
        for line in _lines(symbol)
    )
    assert any(
        (line["x1"], line["y1"], line["x2"], line["y2"]) == (24, 20, 40, 20)
        for line in _lines(symbol)
    )
    assert any(
        (line["x1"], line["y1"], line["x2"], line["y2"]) == (20, 40, 20, 34)
        for line in _lines(symbol)
    )


def test_task6_air_damper_frame_inclined_blade_and_duct_ports(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("air_damper")
    frames = [
        shape
        for shape in symbol.shapes
        if shape["type"] == "rect" and shape.get("fill") == "#FFFFFF"
    ]
    assert len(frames) == 1
    frame = frames[0]
    assert (frame["x"], frame["y"], frame["width"], frame["height"]) == (10, 4, 28, 30)
    assert frame.get("stroke_width", 1.32) == pytest.approx(1.32)

    blades = _inclined_lines(symbol)
    assert len(blades) == 1
    blade = blades[0]
    assert (blade["x1"], blade["y1"], blade["x2"], blade["y2"]) == (14, 29, 34, 9)
    assert blade["stroke_width"] == pytest.approx(0.76)

    hubs = [shape for shape in symbol.shapes if shape["type"] == "circle"]
    assert len(hubs) == 1
    assert (hubs[0]["cx"], hubs[0]["cy"], hubs[0]["r"]) == (24, 19, 3)
    assert hubs[0]["stroke_width"] == pytest.approx(0.76)
    assert any(
        (line["x1"], line["y1"], line["x2"], line["y2"]) == (0, 19, 10, 19)
        for line in _lines(symbol)
    )
    assert any(
        (line["x1"], line["y1"], line["x2"], line["y2"]) == (38, 19, 48, 19)
        for line in _lines(symbol)
    )


def test_task6_pipe_cross_four_way_white_junction_and_four_ports(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("pipe_cross")
    lines = _lines(symbol)
    assert sorted((line["x1"], line["y1"], line["x2"], line["y2"]) for line in lines) == [
        (0, 18, 36, 18),
        (18, 0, 18, 36),
    ]
    dots = [shape for shape in symbol.shapes if shape["type"] == "circle"]
    assert dots == [{"type": "circle", "cx": 18, "cy": 18, "r": 3.4, "fill": "#000000"}]
    group = _rendered_symbol_group(builtin_registry, "pipe_cross")
    assert len(_tags_under(group, "line")) == 2
    rendered_dots = _tags_under(group, "circle")
    assert len(rendered_dots) == 1 and rendered_dots[0].attrib.get("fill") == "#000000"


def test_task6_pipe_cap_single_boundary_port_and_closed_white_cap(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("pipe_cap")
    paths = [shape for shape in symbol.shapes if shape["type"] == "path"]
    assert len(paths) == 1
    cap = paths[0]
    assert cap["d"] == "M 14 7 L 16 7 A 9 9 0 0 1 16 25 L 14 25 Z"
    assert cap.get("fill") == "#FFFFFF"
    assert cap.get("stroke_width", 1.32) == pytest.approx(1.32)
    assert len(symbol.ports) == 1

    sampled = sample_symbol_path(cap["d"])
    assert min(x for x, _ in sampled) == pytest.approx(14.0)
    assert min(y for _, y in sampled) == pytest.approx(7.0)
    assert max(x for x, _ in sampled) == pytest.approx(25.0)
    assert max(y for _, y in sampled) == pytest.approx(25.0)

    group = _rendered_symbol_group(builtin_registry, "pipe_cap")
    rendered_paths = _tags_under(group, "path")
    assert len(rendered_paths) == 1
    assert rendered_paths[0].attrib.get("fill") == "#FFFFFF"
    assert rendered_paths[0].attrib.get("stroke-width") is None


def test_task6_y_strainer_white_body_mesh_and_inline_ports(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("y_strainer")
    closed = _closed_polylines(symbol)
    white_shells = [shape for shape in closed if shape.get("fill") == "#FFFFFF"]
    assert len(white_shells) == 2
    bodies = [shape for shape in white_shells if len(shape["points"]) == 6]
    assert len(bodies) == 1
    assert bodies[0]["points"] == [
        [14, 12],
        [42, 12],
        [50, 20],
        [42, 28],
        [14, 28],
        [6, 20],
    ]

    fine_lines = [
        line
        for line in _lines(symbol)
        if line.get("stroke_width") == pytest.approx(0.76)
    ]
    mesh_or_cap = [
        line
        for line in fine_lines
        if line["x1"] != line["x2"] and line["y1"] != line["y2"]
    ]
    assert len(mesh_or_cap) == 3
    for line in mesh_or_cap:
        assert min(line["y1"], line["y2"]) >= 29

    group = _rendered_symbol_group(builtin_registry, "y_strainer")
    polygons = _tags_under(group, "polygon")
    assert len(polygons) == 2
    assert all(node.attrib.get("fill") == "#FFFFFF" for node in polygons)


@pytest.mark.parametrize(
    ("key", "expected_shapes"),
    [
        (
            "local_instrument",
            [{"type": "circle", "cx": 20, "cy": 20, "r": 20, "fill": "#FFFFFF", "stroke_width": 0.76}],
        ),
        (
            "panel_instrument",
            [
                {"type": "circle", "cx": 20, "cy": 20, "r": 20, "fill": "#FFFFFF"},
                {"type": "line", "x1": 0, "y1": 20, "x2": 40, "y2": 20, "stroke_width": 0.76},
            ],
        ),
        (
            "dcs_instrument",
            [
                {"type": "rect", "x": 0, "y": 0, "width": 40, "height": 40, "fill": "#FFFFFF"},
                {"type": "circle", "cx": 20, "cy": 20, "r": 20, "fill": "#FFFFFF", "stroke_width": 0.76},
                {"type": "line", "x1": 0, "y1": 20, "x2": 40, "y2": 20, "stroke_width": 0.76},
            ],
        ),
        (
            "sis_instrument",
            [
                {"type": "rect", "x": 0, "y": 0, "width": 40, "height": 40, "fill": "#FFFFFF"},
                {
                    "type": "polyline",
                    "points": [[20, 0], [40, 20], [20, 40], [0, 20]],
                    "closed": True,
                    "fill": "#FFFFFF",
                    "stroke_width": 0.76,
                },
                {"type": "line", "x1": 0, "y1": 20, "x2": 40, "y2": 20, "stroke_width": 0.76},
            ],
        ),
    ],
)
def test_task6_instrument_frames_exact_gb_geometry_signal_ports_and_no_text(
    builtin_registry: SymbolRegistry, key: str, expected_shapes: list[dict]
):
    symbol = builtin_registry.get(key)
    assert symbol.category == "仪表"
    assert 36.0 <= max(symbol.width, symbol.height) <= 42.0
    assert symbol.shapes == expected_shapes
    assert _tags_under(_rendered_symbol_group(builtin_registry, key), "text") == []

    group = _rendered_symbol_group(builtin_registry, key)
    if key == "local_instrument":
        circles = _tags_under(group, "circle")
        assert len(circles) == 1 and circles[0].attrib.get("fill") == "#FFFFFF"
        assert len(_tags_under(group, "line")) == 0
    elif key == "panel_instrument":
        assert len(_tags_under(group, "circle")) == 1
        lines = _tags_under(group, "line")
        assert len(lines) == 1 and lines[0].attrib.get("stroke-width") == "0.76"
    elif key == "dcs_instrument":
        assert len(_tags_under(group, "rect")) == 1
        assert len(_tags_under(group, "circle")) == 1
        assert _tags_under(group, "polygon") == []
    else:
        assert len(_tags_under(group, "rect")) == 1
        diamonds = _tags_under(group, "polygon")
        assert len(diamonds) == 1 and diamonds[0].attrib.get("fill") == "#FFFFFF"
        assert _tags_under(group, "circle") == []

    assert all(port.medium == "signal" for port in symbol.ports)
    signal_port = next(p for p in symbol.ports if p.id in ("signal", "out"))
    assert signal_port.medium == "signal"
    assert builtin_registry.port_sides(key)[signal_port.id] in {"left", "right", "top", "bottom"}


def test_task6_inline_flowmeter_body_measurement_mark_and_process_ports(
    builtin_registry: SymbolRegistry,
):
    symbol = builtin_registry.get("inline_flowmeter")
    assert symbol.category == "仪表"
    assert (symbol.width, symbol.height) == (44, 32)
    rects = [
        shape
        for shape in symbol.shapes
        if shape["type"] == "rect" and shape.get("fill") == "#FFFFFF"
    ]
    assert len(rects) == 3
    body_rect = next(r for r in rects if r["width"] == 28)
    assert (body_rect["x"], body_rect["y"], body_rect["width"], body_rect["height"]) == (
        8,
        9,
        28,
        14,
    )
    flanges = sorted(r["x"] for r in rects if r["width"] == 4)
    assert flanges == [6, 34]

    marks = [shape for shape in symbol.shapes if shape["type"] == "circle"]
    assert len(marks) == 3
    main_mark = next(c for c in marks if c["r"] == 6)
    assert (main_mark["cx"], main_mark["cy"]) == (22, 16)
    assert main_mark["fill"] == "#FFFFFF"
    assert main_mark["stroke_width"] == pytest.approx(0.76)
    electrodes = [c for c in marks if c["r"] == 1.5]
    assert sorted(c["cx"] for c in electrodes) == [13, 31]

    group = _rendered_symbol_group(builtin_registry, "inline_flowmeter")
    assert len(_tags_under(group, "rect")) == 3
    assert len(_tags_under(group, "circle")) == 3
    assert _tags_under(group, "text") == []


def test_pass2_gb_proofread_symbol_geometries(builtin_registry: SymbolRegistry):
    pass2_keys = (
        "gas_tank",
        "air_cooler",
        "spiral_plate_heat_exchanger",
        "inline_filter",
        "cartridge_filter",
        "agitator",
        "three_way_valve",
        "pressure_reducing_valve",
        "pneumatic_shutoff_valve",
        "breather_valve",
        "rupture_disc",
        "flame_arrester",
        "floor_drain",
        "spectacle_blind_open",
        "spectacle_blind_closed",
        "flexible_hose",
    )
    for key in pass2_keys:
        symbol = builtin_registry.get(key)
        require_shapes_fit_the_intrinsic_box(symbol)
        assert len(symbol.shapes) <= 25
        assert "GB/T" in symbol.description or "ISO 10628-2" in symbol.description
        group = _rendered_symbol_group(builtin_registry, key)
        assert _tags_under(group, "text") == [], key

    gas_tank = builtin_registry.get("gas_tank")
    assert all("dash" not in shape for shape in gas_tank.shapes)
    assert len(gas_tank.shapes) == 11

    air_cooler = builtin_registry.get("air_cooler")
    assert [s for s in air_cooler.shapes if s["type"] == "path"] == []
    assert len([s for s in air_cooler.shapes if s["type"] == "circle"]) == 1

    spiral = builtin_registry.get("spiral_plate_heat_exchanger")
    spiral_paths = [s for s in spiral.shapes if s["type"] == "path"]
    assert len(spiral_paths) == 1 and "M 37 40 A 4.5 4.5" in spiral_paths[0]["d"]
    assert any(s["type"] == "circle" and s["r"] == 3.0 for s in spiral.shapes)

    inline_filter = builtin_registry.get("inline_filter")
    dashed_screens = [s for s in _lines(inline_filter) if "dash" in s]
    assert len(dashed_screens) == 2
    assert all(s["x1"] == s["x2"] for s in dashed_screens)
    assert _inclined_lines(inline_filter) == []

    cartridge = builtin_registry.get("cartridge_filter")
    cartridge_rects = [s for s in cartridge.shapes if s["type"] == "rect"]
    assert len(cartridge_rects) == 3
    assert all(s.get("dash") == [3.5, 2.0] for s in cartridge_rects)

    agitator = builtin_registry.get("agitator")
    assert [s for s in agitator.shapes if s["type"] == "path"] == []
    assert len(_closed_polylines(agitator)) == 2

    three_way = builtin_registry.get("three_way_valve")
    assert [s for s in three_way.shapes if s["type"] == "circle"] == []
    assert len(_closed_polylines(three_way)) == 3

    prv = builtin_registry.get("pressure_reducing_valve")
    assert [s for s in prv.shapes if s["type"] == "rect"] == []
    assert len([s for s in prv.shapes if s["type"] == "path"]) == 1
    assert any(
        s["type"] == "polyline" and not s.get("closed") and s["points"] == [[37, 12], [37, 3.2], [25.5, 3.2]]
        for s in prv.shapes
    )

    psv_shut = builtin_registry.get("pneumatic_shutoff_valve")
    assert any(
        (line["x1"], line["y1"], line["x2"], line["y2"]) == (22, 12, 22, 34)
        for line in _lines(psv_shut)
    )

    breather = builtin_registry.get("breather_valve")
    assert sorted(_sorted_points(s) for s in _closed_polylines(breather)) == [
        [(10.0, 14.0), (20.0, 24.0), (30.0, 14.0)],
        [(10.0, 34.0), (20.0, 24.0), (30.0, 34.0)],
    ]

    rupture = builtin_registry.get("rupture_disc")
    rupture_paths = [s for s in rupture.shapes if s["type"] == "path"]
    assert len(rupture_paths) == 1
    assert rupture_paths[0]["d"] == "M 16 3.5 Q 26.5 12 16 20.5"

    flame = builtin_registry.get("flame_arrester")
    assert [s for s in flame.shapes if s["type"] == "polyline"] == []
    assert len([s for s in _lines(flame) if s.get("stroke_width") == pytest.approx(0.76)]) == 5

    drain = builtin_registry.get("floor_drain")
    drain_paths = [s for s in drain.shapes if s["type"] == "path"]
    assert len(drain_paths) == 1
    assert "L 40 70 L 40 80" in drain_paths[0]["d"]

    blind_open = builtin_registry.get("spectacle_blind_open")
    assert any(s["type"] == "rect" and s["fill"] == "#FFFFFF" for s in blind_open.shapes)
    assert len([s for s in blind_open.shapes if s["type"] == "circle"]) == 1

    blind_closed = builtin_registry.get("spectacle_blind_closed")
    assert any(s["type"] == "rect" and s["fill"] == "#000000" for s in blind_closed.shapes)
    assert len([s for s in blind_closed.shapes if s["type"] == "circle"]) == 1

    hose = builtin_registry.get("flexible_hose")
    assert [s for s in hose.shapes if s["type"] == "rect"] == []
    assert len([s for s in hose.shapes if s["type"] == "path"]) == 1
