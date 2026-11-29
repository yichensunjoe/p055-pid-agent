from dataclasses import replace
from io import StringIO
from types import SimpleNamespace
from xml.etree import ElementTree

import ezdxf
import pytest

from agentcad.dxf_export import render_dxf
from agentcad.exporting import ExportBounds
from agentcad.m7_symbol_geometry import require_shapes_fit_the_intrinsic_box
from agentcad.models import Document, Point, SymbolElement
from agentcad.svg import render_svg
from agentcad.symbols import SymbolRegistry

SOURCE_SHA256 = "5e62ec5c691dacf7a03e52f9ee89497380c0e59a9d16cc4dd69b14d1e4959bd9"
BLOCK_KEYS = {
    "dwg_gas_check_valve",
    "dwg_gas_control_valve_6q1c15",
    "dwg_gas_control_valve_6q3c15",
    "dwg_gas_diaphragm_actuator",
    "dwg_gas_fan_blower",
    "dwg_gas_field_instrument_disc",
    "dwg_gas_globe_valve",
    "dwg_gas_pressure_regulator",
    "dwg_gas_proportioning_pump",
}
def test_dwg_gas_catalog_exposes_every_reviewed_block_and_named_component():
    symbols = [symbol for symbol in SymbolRegistry().list() if symbol.key.startswith("dwg_gas_")]

    assert BLOCK_KEYS <= {symbol.key for symbol in symbols}
    source_labels = {
        label
        for symbol in symbols
        for label in [
            symbol.metadata["source"]["label"],
            *symbol.metadata["source"].get("usage_labels", []),
        ]
    }
    assert {
        "纯氩储罐",
        "纯氦储罐A",
        "缓冲罐",
        "气雾冷凝器",
        "粒子过滤器",
        "颗粒过滤器",
        "分子筛吸附床",
        "氚水吸附分子筛",
        "TF吸附床",
        "氧捕集床",
        "氚水还原床",
        "活性炭延迟床",
        "氚存储床",
        "碘吸附床A/B",
        "氚分离塔T101",
        "氚分离塔T201",
        "氚分离塔T102",
        "氚分离塔T202",
        "滞留盘管",
        "膜压机",
        "循环风机A",
        "气泡发生器",
        "气泡分离器",
        "夹带分离器",
        "冷却盐充排罐",
        "应急排盐罐",
        "燃料盐溢流罐A",
        "燃料盐泵A",
        "冷却盐泵C",
        "增压泵A",
        "纯化器A",
        "氚气(HT/T2)捕集塔",
        "氧化排放装置",
        "熔融碱洗涤",
        "Kr分离装置",
        "C-14去除装置",
        "分子筛脱氚器",
        "加压衰变罐A/B/C",
        "钍燃料在线加料罐",
        "铀燃料在线加料罐",
        "增殖盐装料缓存罐",
        "增殖盐卸料缓存罐",
        "燃料盐装料缓存罐",
        "燃料盐卸料缓存罐",
        "熔盐混合罐",
        "增殖盐溢流罐",
        "增殖盐排盐罐",
        "增殖盐泵",
    } <= source_labels


def test_dwg_gas_symbols_have_bounded_vector_geometry_and_port_provenance():
    registry = SymbolRegistry()
    symbols = [symbol for symbol in registry.list() if symbol.key.startswith("dwg_gas_")]
    assert symbols

    for symbol in symbols:
        assert symbol.metadata["source"]["sha256"] == SOURCE_SHA256
        assert symbol.metadata["source"]["geometry_handles"]
        require_shapes_fit_the_intrinsic_box(symbol)
        assert all(shape["type"] != "text" for shape in symbol.shapes)
        evidence = {
            item["port_id"]: item for item in symbol.metadata.get("port_evidence", [])
        }
        assert set(evidence) == {port.id for port in symbol.ports}
        for port in symbol.ports:
            assert port.direction in {"bidirectional", "none"}
            assert evidence[port.id]["source_handles"]
            assert evidence[port.id]["kind"] in {
                "source_contact",
                "source_boundary",
                "source_nearby_contact",
            }
        document = Document(elements=[
            SymbolElement(
                id="reviewed",
                symbol_key=symbol.key,
                position=Point(x=10, y=10),
                width=symbol.width,
                height=symbol.height,
            )
        ])
        svg = render_svg(document, registry)
        parsed = ElementTree.fromstring(svg)
        group = next(node for node in parsed if node.tag.endswith("g"))
        assert group.attrib["data-symbol-key"] == symbol.key
        assert not any(node.tag.endswith("text") for node in group)


def test_dwg_gas_arcs_and_dense_coils_survive_svg_and_dxf_rendering():
    registry = SymbolRegistry()
    for key in ("dwg_gas_control_valve_6q1c15", "dwg_gas_tritium_separation_tower_t101"):
        definition = registry.get(key)
        document = Document(elements=[
            SymbolElement(
                id="rendered",
                symbol_key=key,
                position=Point(x=20, y=20),
                width=definition.width,
                height=definition.height,
            )
        ])
        assert f'data-symbol-key="{key}"' in render_svg(document, registry)
        result = render_dxf(document, registry, ExportBounds(0, 0, 300, 300))
        drawing = ezdxf.read(StringIO(result.payload))
        assert not drawing.audit().errors

    valve = registry.get("dwg_gas_control_valve_6q1c15")
    assert any(shape["type"] == "circle" and shape["r"] == 9 for shape in valve.shapes)
    assert any(shape["type"] == "path" and " A 11.25 11.25 " in shape["d"] for shape in valve.shapes)


def test_dwg_gas_unblocked_units_keep_outline_and_exclude_pipeline_decoration():
    registry = SymbolRegistry()
    krypton = registry.get("dwg_gas_krypton_separation_unit")
    assert len(krypton.shapes) == 2
    assert {port.id for port in krypton.ports} == {"upper", "lower"}
    evidence = {item["port_id"]: item for item in krypton.metadata["port_evidence"]}
    assert evidence["upper"]["source_handles"] == ["45332"]
    assert evidence["lower"]["source_handles"] == ["45333"]

    pump = registry.get("dwg_gas_coolant_salt_pump_capsule")
    pump_handles = set(pump.metadata["source"]["geometry_handles"])
    assert {"43F23", "43F24", "43F25", "43F26"} <= pump_handles
    assert pump_handles.isdisjoint({"43F4C", "43F4D", "43F4E"})
    assert len(pump.ports) == 2


def test_dwg_gas_fan_arc_keeps_the_source_major_arc_orientation():
    import math

    from agentcad.symbol_paths import arc_center_parameters, parse_symbol_path, sample_symbol_path

    fan = SymbolRegistry().get("dwg_gas_fan_blower")
    segment = parse_symbol_path(fan.shapes[0]["d"])[0]
    center, rx, ry, start, delta, _ = arc_center_parameters(
        start=segment.start,
        end=segment.end,
        radius_x=segment.arc[0],
        radius_y=segment.arc[1],
        rotation=math.radians(segment.arc[2]),
        large_arc=segment.arc[3],
        sweep=segment.arc[4],
    )
    padding = fan.metadata["source"]["curve_envelope_padding"]
    assert center == pytest.approx((50.7532 + padding, 50.7532 + padding), abs=.0001)
    assert rx == ry == pytest.approx(50.7532, abs=.0001)
    assert start == pytest.approx(-1.6951509911410036, abs=.0001)
    assert delta == pytest.approx(-4.840900869169069, abs=.0001)
    for x, y in sample_symbol_path(fan.shapes[0]["d"]):
        assert math.hypot(x-center[0], y-center[1]) == pytest.approx(rx, abs=.0001)


def test_source_specific_symbols_do_not_capture_generic_equipment_requests():
    from agentcad.device_phrases import candidate_symbols

    registry = SymbolRegistry()
    assert [item.key for item in candidate_symbols(registry, "塔")] == ["fractionation_column"]
    generic_buffer_keys = {item.key for item in candidate_symbols(registry, "缓冲罐")}
    assert "buffer_tank" in generic_buffer_keys
    assert "dwg_gas_buffer_tank_capsule" not in generic_buffer_keys
    assert "dwg_gas_field_instrument_disc" not in {
        item.key for item in candidate_symbols(registry, "仪表")
    }
    assert [item.key for item in candidate_symbols(registry, "氚分离塔 T101")] == [
        "dwg_gas_tritium_separation_tower_t101"
    ]
    assert "dwg_gas_fuel_salt_pump_capsule" not in {
        item.key for item in candidate_symbols(registry, "燃料盐泵")
    }
    assert [item.key for item in candidate_symbols(registry, "dwg_gas_buffer_tank_capsule")] == [
        "dwg_gas_buffer_tank_capsule"
    ]


def test_complete_unblocked_valve_assemblies_include_their_fill_and_actuators():
    registry = SymbolRegistry()
    expected = {
        "dwg_gas_manual_t_handle_valve": ({"43B8F", "43B90", "43B95"}, {"left", "right"}),
        "dwg_gas_vertical_diaphragm_valve": ({"44D01", "44D06", "44D07", "44D08"}, {"upper", "lower"}),
        "dwg_gas_angle_three_way_valve": ({"43D19"}, {"left", "right", "bottom"}),
    }
    for key, (required_handles, port_ids) in expected.items():
        symbol = registry.get(key)
        assert required_handles <= set(symbol.metadata["source"]["geometry_handles"])
        assert {port.id for port in symbol.ports} == port_ids
        assert symbol.metadata["source"]["kind"] == "source_assembly"


def test_full_device_name_and_tag_are_derived_for_symbol_annotations():
    from agentcad.auto_layout_semantic import PlanEngineeringFact
    from agentcad.m7_layout_materialization import _label_box_matches_text, label_text_for

    fact = PlanEngineeringFact(
        kind="equipment",
        engineering_id="el_MS_101",
        system_id="S_main",
        tag="MS-101",
        name="分子筛吸附床",
        equipment_class="过滤与吸附",
        instrument_type="",
        measurement="",
    )
    plan = SimpleNamespace(
        engineering_entities=[fact],
        node_symbols=(("el_MS_101", "dwg_gas_molecular_sieve_adsorption_bed_split"),),
    )
    text = label_text_for(plan, "el_MS_101")
    assert text == "分子筛吸附床\nMS-101"
    assert _label_box_matches_text(
        {"x": 0, "y": 0, "width": 72.0, "height": 31.8}, text
    )

    unnamed = SimpleNamespace(
        engineering_entities=[replace(fact, name="")],
        node_symbols=plan.node_symbols,
    )
    assert label_text_for(unnamed, "el_MS_101") == "分子筛吸附床\nMS-101"

    without_tag = SimpleNamespace(
        engineering_entities=[replace(fact, tag="")],
        node_symbols=plan.node_symbols,
    )
    assert label_text_for(without_tag, "el_MS_101") == "分子筛吸附床"


def test_dwg_valves_keep_compact_source_scale():
    registry = SymbolRegistry()
    valve = registry.get("dwg_gas_control_valve_6q1c15")
    equipment = registry.get("dwg_gas_molecular_sieve_adsorption_bed_split")

    assert valve.width == pytest.approx(60.002)
    assert valve.height == pytest.approx(41.2539)
    assert valve.width / equipment.width == pytest.approx(0.5, abs=1e-4)
    assert any(shape["type"] == "circle" and shape["r"] == 9 for shape in valve.shapes)
    assert any(shape["type"] == "path" and " A 11.25 11.25 " in shape["d"] for shape in valve.shapes)
    for key in (
        "dwg_gas_control_valve_6q3c15",
        "dwg_gas_globe_valve",
        "dwg_gas_check_valve",
        "dwg_gas_manual_t_handle_valve",
        "dwg_gas_vertical_diaphragm_valve",
        "dwg_gas_angle_three_way_valve",
    ):
        assert registry.get(key).width <= 60.002
