from __future__ import annotations

from test_m7_text_planner import _config, _planner, _Recorder

from agentcad.m7_attachment_targets import resolve_attachment_target
from agentcad.m7_diagram_spec import DiagramConnection, DiagramEntity, DiagramSpec, DiagramSystem
from agentcad.m7_layout_materialization import materialize_canonical_layout
from agentcad.m7_reference_topology import SOURCE_SHA256, expand_reference_diagram
from agentcad.symbols import SymbolRegistry


def source_spec() -> DiagramSpec:
    entities = (
        ("el_MS_101", "MS-101", "分子筛吸附床", "dwg_gas_molecular_sieve_adsorption_bed_split"),
        ("el_OX_101", "OX-101", "氧捕集床", "dwg_gas_oxygen_getter_bed"),
        ("el_PF_101", "PF-101", "粒子过滤器", "dwg_gas_particulate_filter_compartment"),
        ("el_V_101", "V-101", "气路图缓冲罐", "dwg_gas_buffer_tank_capsule"),
        ("el_C_101", "C-101", "膜压机", "dwg_gas_membrane_compressor"),
    )
    return DiagramSpec(
        systems=[DiagramSystem(system_id="S_main", name="主工艺系统")],
        entities=[
            DiagramEntity(
                engineering_id=engineering_id,
                kind="equipment",
                system_id="S_main",
                tag=tag,
                name=name,
                symbol_key=symbol_key,
            )
            for engineering_id, tag, name, symbol_key in entities
        ],
        connections=[
            DiagramConnection(
                engineering_id=f"cn_{index}",
                source_engineering_id=source,
                target_engineering_id=target,
            )
            for index, (source, target) in enumerate(
                (
                    ("el_MS_101", "el_OX_101"),
                    ("el_OX_101", "el_PF_101"),
                    ("el_PF_101", "el_V_101"),
                    ("el_V_101", "el_C_101"),
                ),
                start=1,
            )
        ],
    )


def test_source_topology_expands_real_components_ports_and_generated_tags():
    expanded, evidence = expand_reference_diagram(source_spec())
    entities = {entity.engineering_id: entity for entity in expanded.entities}

    assert [entity.symbol_key for entity in expanded.entities].count(
        "dwg_gas_control_valve_6q1c15"
    ) == 4
    assert entities["ref_cn_2_coil"].name == "滞留盘管"
    assert entities["ref_cn_2_coil"].tag == "GEN-COIL-01"
    assert entities["ref_pt_el_V_101"].symbol_key == "dwg_gas_pressure_transmitter"
    assert entities["ref_pt_el_V_101"].host_engineering_id == "el_V_101"
    assert all(
        entity.tag.startswith("GEN-")
        for entity in expanded.entities
        if entity.engineering_id.startswith("ref_")
    )
    assert [(edge.source_engineering_id, edge.source_port_id,
             edge.target_engineering_id, edge.target_port_id) for edge in expanded.connections] == [
        ("el_MS_101", "right", "ref_cn_1_valve", "left"),
        ("ref_cn_1_valve", "right", "el_OX_101", "connection_2"),
        ("el_OX_101", "connection_1", "ref_cn_2_valve", "left"),
        ("ref_cn_2_valve", "right", "ref_cn_2_coil", "connection_2"),
        ("ref_cn_2_coil", "connection_1", "ref_cn_2_valve_after_coil", "left"),
        ("ref_cn_2_valve_after_coil", "right", "el_PF_101", "connection_1"),
        ("el_PF_101", "connection_2", "ref_cn_3_valve", "left"),
        ("ref_cn_3_valve", "right", "el_V_101", "connection_1"),
        ("el_V_101", "connection_2", "el_C_101", "connection_1"),
    ]
    assert [edge.nominal_diameter for edge in expanded.connections].count("DN50") == 1
    dn_edge = next(edge for edge in expanded.connections if edge.nominal_diameter)
    assert dn_edge.engineering_id == "cn_3_01"
    assert dn_edge.tag == ""
    assert all(edge.medium == "" and edge.tag == "" for edge in expanded.connections)
    assert SOURCE_SHA256 in "\n".join(evidence)
    assert expanded.problems() == []


def test_reference_expansion_does_not_guess_for_other_symbols():
    spec = source_spec().model_copy(
        update={"entities": [source_spec().entities[0]], "connections": []}
    )
    expanded, evidence = expand_reference_diagram(spec)

    assert expanded is spec
    assert evidence == []


def test_pressure_transmitter_has_a_real_source_disc_and_host_tap():
    registry = SymbolRegistry()
    instrument = registry.get("dwg_gas_pressure_transmitter")
    host = registry.get("dwg_gas_buffer_tank_capsule")
    resolution = resolve_attachment_target(
        instrument_tag="GEN-PT-01",
        instrument_symbol_key=instrument.key,
        host_tag="V-101",
        host_symbol_key=host.key,
        host_port_ids=tuple(port.id for port in host.ports),
        instrument_port_ids=tuple(port.id for port in instrument.ports),
    )

    assert instrument.shapes == registry.get("dwg_gas_field_instrument_disc").shapes
    assert instrument.metadata["source"]["sha256"] == SOURCE_SHA256
    assert instrument.metadata["derived_from"] == "dwg_gas_field_instrument_disc"
    assert resolution.resolved_port_id == "tap_pt"
    tap = next(port for port in host.ports if port.id == "tap_pt")
    assert tap.direction == "none"
    assert tap.medium == "process"


def test_reference_chain_materializes_diameter_and_governed_pressure_tap():
    from agentcad.api_semantic_agent import _finalize_spec_layout

    spec, _ = expand_reference_diagram(source_spec())
    layout = materialize_canonical_layout(_finalize_spec_layout(spec), document_id="doc_reference")
    connector_operations = [
        operation.element
        for operation in layout.operations
        if operation.op == "add_element" and operation.element.type == "connector"
    ]

    dn = next(element for element in connector_operations if element.nominal_diameter)
    assert dn.nominal_diameter == "DN50"
    assert dn.process_tag == ""
    tap = next(element for element in connector_operations if element.medium == "instrument")
    assert tap.source.port_id == "tap_pt"
    assert tap.target.port_id == "process"
    assert tap.flow_direction == "none"


def test_text_planner_applies_reference_topology_before_requirement_accounting():
    prompt = (
        "添加一个分子筛吸附床 MS-101，添加一个氧捕集床 OX-101，添加一个粒子过滤器 PF-101，"
        "添加一个气路图缓冲罐 V-101，添加一台膜压机 C-101；"
        "把 MS-101 接到 OX-101，把 OX-101 接到 PF-101，"
        "把 PF-101 接到 V-101，把 V-101 接到 C-101。"
    )
    planned = _planner(_Recorder()).plan(prompt, typesafe_config=_config())

    assert len(planned.spec.entities) == 11
    assert len(planned.spec.connections) == 9
    assert not any("滞留盘管" in item for item in planned.undelivered)
    assert any(SOURCE_SHA256 in note for note in planned.notes)
    connections = [row for row in planned.requirements if row.kind == "connect"]
    assert len(connections) == 4
    assert all(row.status == "fulfilled" for row in connections)
    oxygen_to_filter = next(row for row in connections if row.object_ids[0] == "cn_2_01")
    assert oxygen_to_filter.object_ids == ["cn_2_01", "cn_2_02", "cn_2_03", "cn_2_04"]
    assert oxygen_to_filter.evidence["reference_expanded"] is True


def test_opposing_horizontal_ports_try_one_bend_before_stub_corridors():
    from agentcad.auto_layout_geometry import _route_candidates

    candidates = _route_candidates(
        (120.0, 30.0),
        (220.0, 52.5048),
        (144.0, 30.0),
        (196.001, 52.5048),
        source_normal=(1.0, 0.0),
        target_normal=(-1.0, 0.0),
    )

    assert candidates[0] == ((120.0, 30.0), (220.0, 30.0), (220.0, 52.5048))


def test_direct_l_never_overrides_obstacle_avoidance():
    from agentcad.auto_layout_geometry import Rect, _first_clear_route

    blocker = Rect(160.0, 20.0, 20.0, 20.0)
    route = _first_clear_route(
        (120.0, 30.0),
        (220.0, 52.5048),
        (144.0, 30.0),
        (196.001, 52.5048),
        [blocker],
        served=[Rect(0.0, 0.0, 120.0, 60.0), Rect(220.0, 0.0, 120.002, 82.5058)],
        source_normal=(1.0, 0.0),
        target_normal=(-1.0, 0.0),
    )

    assert route is not None
    assert route != ((120.0, 30.0), (220.0, 30.0), (220.0, 52.5048))


def test_reference_process_routes_do_not_make_avoidable_z_shapes():
    from agentcad.api_semantic_agent import _finalize_spec_layout

    spec, _ = expand_reference_diagram(source_spec())
    plan = _finalize_spec_layout(spec)

    for route in plan.routing:
        if route["engineering_id"].startswith("tap_"):
            continue
        points = [(route["x"], route["y"]), *route["ordered_waypoints"]]
        if route["engineering_id"] == "cn_3_02":
            # The curved tank inlet is inside the symbol, so its short departure stub is necessary.
            assert len(points) <= 4, points
        else:
            assert len(points) <= 3, (route["engineering_id"], points)


def test_pressure_instrument_is_above_its_buffer_tank_tap():
    from agentcad.api_semantic_agent import _finalize_spec_layout

    spec, _ = expand_reference_diagram(source_spec())
    plan = _finalize_spec_layout(spec)
    placements = {row["engineering_id"]: row for row in plan.placement}
    host = placements["el_V_101"]
    instrument = placements["ref_pt_el_V_101"]
    tap = next(row for row in plan.routing if row["engineering_id"] == "tap_ref_pt_el_V_101")
    points = [(tap["x"], tap["y"]), *tap["ordered_waypoints"]]

    assert instrument["y"] + instrument["height"] < host["y"]
    assert len(points) == 2
    assert points[0][0] == points[1][0]


def test_nominal_diameter_is_a_visible_collision_checked_annotation():
    from agentcad.api_semantic_agent import _finalize_spec_layout
    from agentcad.diagram_quality import analyze_diagram_quality
    from agentcad.models import CanvasSettings, Document, SystemGroup
    from agentcad.svg import render_svg

    spec, _ = expand_reference_diagram(source_spec())
    layout = materialize_canonical_layout(_finalize_spec_layout(spec), document_id="doc_dn")
    diameter_rows = [
        row for row in layout.rows if row["kind"] == "annotation" and row["text"] == "DN50"
    ]
    assert len(diameter_rows) == 1
    diameter_row = diameter_rows[0]
    elements = [operation.element for operation in layout.operations if operation.op == "add_element"]
    diameter_text = next(element for element in elements if element.type == "text" and element.text == "DN50")
    connector = next(element for element in elements if element.type == "connector" and element.nominal_diameter == "DN50")

    assert diameter_text.metadata["parent_element_id"] == connector.id
    assert diameter_text.metadata["annotation_role"] == "connection_diameter"
    assert diameter_row["width"] > 0 and diameter_row["height"] > 0
    document = Document(
        canvas=CanvasSettings(width=layout.canvas_width, height=layout.canvas_height),
        systems=[SystemGroup(id="S_main", name="主工艺系统")],
        elements=elements,
    )
    report = analyze_diagram_quality(document, SymbolRegistry())
    assert "TEXT_OVERLAP" not in {issue.code for issue in report.issues}
    assert "DN50" in render_svg(document, SymbolRegistry())


def test_layout_identity_rejects_a_dropped_diameter_annotation():
    from dataclasses import replace

    from agentcad.api_semantic_agent import _finalize_spec_layout
    from agentcad.auto_layout_identity import geometry_coverage_problems
    from agentcad.m7_annotation_roles import DIAMETER_ANNOTATION_SUFFIX

    spec, _ = expand_reference_diagram(source_spec())
    plan = _finalize_spec_layout(spec)
    dropped = replace(
        plan,
        annotations=tuple(
            row for row in plan.annotations
            if not str(row["engineering_id"]).endswith(DIAMETER_ANNOTATION_SUFFIX)
        ),
    )

    assert "cn_3_01" in "\n".join(geometry_coverage_problems(dropped))


def test_reference_chain_commits_without_duplicate_route_points(tmp_path):
    from dataclasses import replace

    from test_m7_layout_materialization import make_service, seed_document

    from agentcad.api_semantic_agent import _finalize_spec_layout
    from agentcad.m7_layout_materialization import (
        apply_materialized_layout,
        materialization_matches_document,
    )

    spec, _ = expand_reference_diagram(source_spec())
    layout = materialize_canonical_layout(_finalize_spec_layout(spec), document_id="doc_commit")
    service = make_service(tmp_path)
    document_id = seed_document(service, layout)

    result = apply_materialized_layout(
        service, replace(layout, document_id=document_id), expected_revision=0
    )

    assert result.document.revision == 1
    assert materialization_matches_document(layout, result.document) == []
    for element in result.document.elements:
        if element.type == "connector":
            assert len({(point.x, point.y) for point in element.points}) == len(element.points)


def test_reference_uses_canonical_names_and_diameter_evidence():
    expanded, evidence = expand_reference_diagram(source_spec())
    entities = {entity.engineering_id: entity for entity in expanded.entities}

    assert entities["el_V_101"].name == "缓冲罐"
    assert any("45353" in item and "DN50" in item for item in evidence)


def test_repeated_reference_pairs_have_unique_generated_tags():
    spec = source_spec()
    spec.connections.append(
        DiagramConnection(
            engineering_id="cn_5",
            source_engineering_id="el_MS_101",
            target_engineering_id="el_OX_101",
        )
    )
    expanded, _ = expand_reference_diagram(spec)
    tags = [entity.tag for entity in expanded.entities]

    assert len(tags) == len(set(tags))
    assert expanded.entities[-2].tag == "GEN-6Q1C15-01-02"


def test_reference_valves_use_compact_intrinsic_size():
    from agentcad.api_semantic_agent import _finalize_spec_layout

    spec, _ = expand_reference_diagram(source_spec())
    plan = _finalize_spec_layout(spec)
    valves = [
        row for row in plan.placement
        if dict(plan.node_symbols)[row["engineering_id"]] == "dwg_gas_control_valve_6q1c15"
    ]

    assert len(valves) == 4
    assert all(row["width"] == 60.002 for row in valves)
    assert all(row["height"] == 41.2539 for row in valves)
