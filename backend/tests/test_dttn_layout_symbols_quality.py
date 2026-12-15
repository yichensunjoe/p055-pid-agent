"""DTTN layout, routing, quality gates, and golden-proportion symbol regressions."""

from __future__ import annotations

from pathlib import Path

from agentcad.api_semantic_agent import _finalize_spec_layout
from agentcad.auto_layout_semantic import system_rank_lanes
from agentcad.diagram_quality import analyze_diagram_quality
from agentcad.drafting_geometry import structural_findings
from agentcad.drafting_models import DraftingPolicy
from agentcad.layout_bands import _parallel_groups
from agentcad.m7_diagram_spec import (
    DiagramConnection,
    DiagramEntity,
    DiagramSpec,
    DiagramSystem,
)
from agentcad.m7_layout_materialization import materialize_canonical_layout
from agentcad.m7_symbol_geometry import require_shapes_fit_the_intrinsic_box
from agentcad.models import (
    CanvasSettings,
    ConnectorElement,
    ConnectorEndpoint,
    Document,
    JunctionElement,
    LineElement,
    Point,
    Style,
    SymbolDefinition,
    SymbolElement,
    SystemGroup,
    TextElement,
)
from agentcad.symbol_proportion_audit import audit_symbol_proportions
from agentcad.symbols import SymbolRegistry

FORMER_SINGLE_SHAPE_GAS_EQUIPMENT = (
    "dwg_gas_membrane_compressor",
    "dwg_gas_aerosol_condenser_box",
    "dwg_gas_purifier_box",
    "dwg_gas_bubble_generator",
    "dwg_gas_bubble_separator",
    "dwg_gas_entrainment_separator",
    "dwg_gas_thorium_fuel_online_charge_tank",
    "dwg_gas_uranium_fuel_online_charge_tank",
    "dwg_gas_fertile_salt_charge_buffer_tank",
    "dwg_gas_fertile_salt_discharge_buffer_tank",
    "dwg_gas_fuel_salt_charge_buffer_tank",
    "dwg_gas_fuel_salt_discharge_buffer_tank",
    "dwg_gas_molten_salt_mixing_tank",
)

FORMER_SINGLE_SHAPE_GAS_INSTRUMENTS = (
    "dwg_gas_field_instrument_disc",
    "dwg_gas_pressure_transmitter",
)

COMPACT_INLINE_VALVES = (
    "control_valve",
    "globe_valve",
    "check_valve",
    "butterfly_valve",
    "needle_valve",
    "plug_valve",
    "three_way_valve",
    "motor_operated_valve",
    "solenoid_valve",
    "diaphragm_valve",
    "angle_valve",
    "three_way_control_valve",
    "pressure_reducing_valve",
)


def _symbol(
    registry: SymbolRegistry,
    element_id: str,
    symbol_key: str,
    x: float,
    y: float,
    label: str = "",
) -> SymbolElement:
    definition = registry.get(symbol_key)
    return SymbolElement(
        id=element_id,
        symbol_key=symbol_key,
        position=Point(x=x, y=y),
        width=definition.width,
        height=definition.height,
        label=label,
        properties={"tag": label} if label else {},
    )


def test_positive_length_collinear_overlap_is_detected_as_error() -> None:
    """A13/A15 short-circuit pattern: two distinct connectors sharing a positive coaxial segment."""
    registry = SymbolRegistry()
    in_a = _symbol(registry, "opc_in_a", "off_page_connector_in", 40.0, 100.0, "IN-01")
    in_b = _symbol(registry, "opc_in_b", "off_page_connector_in", 40.0, 220.0, "IN-02")
    out_a = _symbol(registry, "opc_out_a", "off_page_connector_out", 420.0, 160.0, "OUT-01")
    out_b = _symbol(registry, "opc_out_b", "off_page_connector_out", 420.0, 280.0, "OUT-02")

    p_in_a = Point(x=40.0 + in_a.width, y=100.0 + in_a.height / 2)
    p_in_b = Point(x=40.0 + in_b.width, y=220.0 + in_b.height / 2)
    p_out_a = Point(x=420.0, y=160.0 + out_a.height / 2)
    p_out_b = Point(x=420.0, y=280.0 + out_b.height / 2)

    # Both connectors share x = 240.0 along y in [p_in_b.y, p_out_a.y] or [160..220]
    first = ConnectorElement(
        id="conn_reuse",
        points=[
            p_in_a,
            Point(x=240.0, y=p_in_a.y),
            Point(x=240.0, y=p_out_b.y),
            p_out_b,
        ],
        source=ConnectorEndpoint(element_id="opc_in_a", port_id="process", point=p_in_a),
        target=ConnectorEndpoint(element_id="opc_out_b", port_id="process", point=p_out_b),
        routing="manual",
        flow_direction="forward",
    )
    second = ConnectorElement(
        id="conn_exhaust",
        points=[
            p_in_b,
            Point(x=240.0, y=p_in_b.y),
            Point(x=240.0, y=p_out_a.y),
            p_out_a,
        ],
        source=ConnectorEndpoint(element_id="opc_in_b", port_id="process", point=p_in_b),
        target=ConnectorEndpoint(element_id="opc_out_a", port_id="process", point=p_out_a),
        routing="manual",
        flow_direction="forward",
    )
    document = Document(
        canvas=CanvasSettings(width=800, height=500),
        elements=[in_a, in_b, out_a, out_b, first, second],
    )

    report = analyze_diagram_quality(document, registry)
    codes = {issue.code for issue in report.issues}
    assert report.passed is False
    assert "CONNECTOR_COLLINEAR_OVERLAP" in codes
    finding = next(issue for issue in report.issues if issue.code == "CONNECTOR_COLLINEAR_OVERLAP")
    assert finding.severity == "error"
    assert sorted(finding.element_ids) == ["conn_exhaust", "conn_reuse"]

    draft_codes = {
        item.code for item in structural_findings(document, registry, DraftingPolicy())
    }
    assert "DRAFT_COLLINEAR_OVERLAP" in draft_codes


def test_zero_length_junction_tee_touch_is_not_collinear_overlap() -> None:
    """Two collinear pipes meeting end-to-end at a physical JunctionElement have 0-length overlap."""
    registry = SymbolRegistry()
    in_opc = _symbol(registry, "opc_in", "off_page_connector_in", 40.0, 187.0)
    out_opc = _symbol(registry, "opc_out", "off_page_connector_out", 520.0, 187.0)
    branch_opc = _symbol(registry, "opc_branch", "off_page_connector_out", 340.0, 320.0)
    p_start = Point(x=40.0 + in_opc.width, y=187.0 + in_opc.height / 2)
    p_tee = Point(x=280.0, y=p_start.y)
    p_end = Point(x=520.0, y=187.0 + out_opc.height / 2)
    p_branch = Point(x=340.0, y=320.0 + branch_opc.height / 2)
    tee = JunctionElement(id="j_tee", position=p_tee)

    c1 = ConnectorElement(
        id="c_upstream",
        points=[p_start, p_tee],
        source=ConnectorEndpoint(element_id="opc_in", port_id="process", point=p_start),
        target=ConnectorEndpoint(element_id="j_tee", port_id="node", point=p_tee),
        routing="manual",
        flow_direction="forward",
    )
    c2 = ConnectorElement(
        id="c_downstream",
        points=[p_tee, p_end],
        source=ConnectorEndpoint(element_id="j_tee", port_id="node", point=p_tee),
        target=ConnectorEndpoint(element_id="opc_out", port_id="process", point=p_end),
        routing="manual",
        flow_direction="forward",
    )
    c3 = ConnectorElement(
        id="c_branch",
        points=[p_tee, Point(x=280.0, y=p_branch.y), p_branch],
        source=ConnectorEndpoint(element_id="j_tee", port_id="node", point=p_tee),
        target=ConnectorEndpoint(element_id="opc_branch", port_id="process", point=p_branch),
        routing="manual",
        flow_direction="forward",
    )
    document = Document(
        canvas=CanvasSettings(width=800, height=500),
        elements=[in_opc, out_opc, branch_opc, tee, c1, c2, c3],
    )
    report = analyze_diagram_quality(document, registry)
    assert "CONNECTOR_COLLINEAR_OVERLAP" not in {issue.code for issue in report.issues}


def test_unleadered_annotation_closer_to_foreign_host_is_flagged_until_leader_added() -> None:
    """A03/A05 OPC misattribution: IN-01 label pushed next to IN-02 without a leader line."""
    registry = SymbolRegistry()
    opc_1 = _symbol(registry, "in_01", "off_page_connector_in", 60.0, 100.0)
    opc_2 = _symbol(registry, "in_02", "off_page_connector_in", 60.0, 210.0)
    # Placed right under opc_2 instead of opc_1, without any leader line
    misplaced = TextElement(
        id="in_01__caption",
        position=Point(x=60.0, y=210.0 + opc_2.height + 16.0),
        text="IN-01 来自反应堆气空间",
        font_size=12.0,
        anchor="start",
        metadata={"subject_element_id": "in_01"},
    )
    document = Document(
        canvas=CanvasSettings(width=800, height=500),
        elements=[opc_1, opc_2, misplaced],
    )
    report = analyze_diagram_quality(document, registry)
    codes = {issue.code for issue in report.issues}
    assert "ANNOTATION_FOREIGN_HOST_PROXIMITY" in codes
    assert report.passed is False

    # Adding an explicit leader line pointing from misplaced text back to opc_1 resolves it
    leader = LineElement(
        id="in_01__leader",
        start=Point(x=60.0 + opc_1.width / 2, y=100.0 + opc_1.height),
        end=Point(x=65.0, y=misplaced.position.y - 12.0),
        style=Style(stroke="#000000", stroke_width=0.76),
        metadata={
            "annotation_role": "leader_line",
            "subject_element_id": "in_01",
            "text_element_id": "in_01__caption",
        },
    )
    with_leader = Document(
        canvas=CanvasSettings(width=800, height=500),
        elements=[opc_1, opc_2, misplaced, leader],
    )
    resolved = analyze_diagram_quality(with_leader, registry)
    assert "ANNOTATION_FOREIGN_HOST_PROXIMITY" not in {issue.code for issue in resolved.issues}


def test_symbol_internal_text_overflow_detects_pierced_opc_and_instrument_frames(
    tmp_path: Path,
) -> None:
    """Text inside an OPC pentagon or ISA instrument circle must not pierce the outer contour."""
    registry = SymbolRegistry()
    opc = _symbol(registry, "opc_flag", "off_page_connector_in", 100.0, 120.0)
    # Oversized internal text placed at the center of opc_flag, piercing its narrow 26px height / width
    overflow_text = TextElement(
        id="opc_flag_inner",
        position=Point(x=100.0 + opc.width / 2, y=120.0 + opc.height / 2 + 4.0),
        text="超长跨页接续说明刺破窄旗标五边形外框 /002.15K-LONG- OVERFLOW",
        font_size=12.0,
        anchor="middle",
        metadata={"subject_element_id": "opc_flag", "inside_host": True},
    )
    doc = Document(
        canvas=CanvasSettings(width=800, height=400),
        elements=[opc, overflow_text],
    )
    report = analyze_diagram_quality(doc, registry)
    assert "SYMBOL_TEXT_OVERFLOW" in {issue.code for issue in report.issues}
    assert report.passed is False

    # Embedded catalog text shape overflowing an instrument circle is also caught
    bad_catalog = tmp_path / "bad_inst.json"
    bad_catalog.write_text(
        '{"symbols":[{"key":"pierced_disc","name":"越界仪表","category":"仪表",'
        '"description":"内部文字刺破圆框","width":36,"height":36,"ports":[],'
        '"shapes":[{"type":"circle","cx":18,"cy":18,"r":14},'
        '{"type":"text","x":18,"y":22,"text":"PICA-99999","font_size":11,"anchor":"middle"}]}]}',
        encoding="utf-8",
    )
    ext_reg = SymbolRegistry(search_paths=[bad_catalog])
    bad_sym = _symbol(ext_reg, "inst_1", "pierced_disc", 100.0, 100.0)
    bad_report = analyze_diagram_quality(
        Document(canvas=CanvasSettings(width=400, height=300), elements=[bad_sym]),
        ext_reg,
    )
    assert "SYMBOL_TEXT_OVERFLOW" in {issue.code for issue in bad_report.issues}


def test_router_assigns_distinct_track_offsets_to_parallel_corridors_without_collinear_overlap() -> None:
    """Two distinct connections crossing the same inter-equipment gap use offset parallel tracks (16-24px) without sharing segments."""
    spec = DiagramSpec(
        label="parallel distinct boundary corridors",
        systems=[DiagramSystem(system_id="S", name="Main", order=0)],
        entities=[
            DiagramEntity(
                engineering_id="cab_in",
                kind="equipment",
                system_id="S",
                tag="CAB-IN",
                name="上游阀箱",
                symbol_key="dashed_cabinet",
            ),
            DiagramEntity(
                engineering_id="cab_out",
                kind="equipment",
                system_id="S",
                tag="CAB-OUT",
                name="下游阀箱",
                symbol_key="dashed_cabinet",
            ),
        ],
        connections=[
            DiagramConnection(
                engineering_id="c1",
                source_engineering_id="cab_in",
                source_port_id="r1",
                target_engineering_id="cab_out",
                target_port_id="l3",
            ),
            DiagramConnection(
                engineering_id="c2",
                source_engineering_id="cab_in",
                source_port_id="r4",
                target_engineering_id="cab_out",
                target_port_id="l2",
            ),
            DiagramConnection(
                engineering_id="c3",
                source_engineering_id="cab_in",
                source_port_id="r5",
                target_engineering_id="cab_out",
                target_port_id="l4",
            ),
        ],
    )
    plan = _finalize_spec_layout(spec)
    layout = materialize_canonical_layout(plan, document_id="doc_tracks")
    elements = [op.element for op in layout.operations if op.op == "add_element"]
    doc = Document(
        canvas=CanvasSettings(width=layout.canvas_width, height=layout.canvas_height),
        systems=[SystemGroup(id="S", name="Main")],
        elements=elements,
    )
    report = analyze_diagram_quality(doc, SymbolRegistry())
    assert "CONNECTOR_COLLINEAR_OVERLAP" not in {issue.code for issue in report.issues}

    connectors = [el for el in elements if el.type == "connector"]
    vertical_legs = [
        (round(p1.x, 3), min(p1.y, p2.y), max(p1.y, p2.y))
        for conn in connectors
        for p1, p2 in zip(conn.points, conn.points[1:], strict=False)
        if abs(p1.x - p2.x) <= 1e-6 and abs(p1.y - p2.y) > 1.0
    ]
    assert len(vertical_legs) >= 2
    overlapping_pairs = 0
    for idx, (x_a, y1_a, y2_a) in enumerate(vertical_legs):
        for x_b, y1_b, y2_b in vertical_legs[idx + 1 :]:
            if min(y2_a, y2_b) - max(y1_a, y1_b) > 1e-3:
                overlapping_pairs += 1
                assert abs(x_a - x_b) >= 16.0, (
                    f"co-elevated parallel vertical tracks too close: {vertical_legs}"
                )
    assert overlapping_pairs >= 1


def test_horizontal_spine_straightens_across_degree_gt_2_equipment_with_vertical_branches() -> None:
    """Main horizontal header stays razor-straight across a vessel carrying top relief and bottom drain."""
    spec = DiagramSpec(
        label="straight horizontal spine with vertical relief and drain",
        systems=[DiagramSystem(system_id="S", name="Main", order=0)],
        entities=[
            DiagramEntity(
                engineering_id="feed_v",
                kind="equipment",
                system_id="S",
                tag="XV-101",
                name="进料隔离阀",
                symbol_key="gate_valve",
            ),
            DiagramEntity(
                engineering_id="vessel",
                kind="equipment",
                system_id="S",
                tag="V-101",
                name="立式缓冲储罐",
                symbol_key="gas_tank",
            ),
            DiagramEntity(
                engineering_id="out_v",
                kind="equipment",
                system_id="S",
                tag="XV-102",
                name="出料隔离阀",
                symbol_key="gate_valve",
            ),
            DiagramEntity(
                engineering_id="psv",
                kind="equipment",
                system_id="S",
                tag="PSV-101",
                name="安全泄放阀",
                symbol_key="safety_relief_valve",
            ),
            DiagramEntity(
                engineering_id="drain",
                kind="equipment",
                system_id="S",
                tag="DRN-101",
                name="排凝收集罐",
                symbol_key="drain_vessel",
            ),
        ],
        connections=[
            DiagramConnection(
                engineering_id="c_in",
                source_engineering_id="feed_v",
                source_port_id="out",
                target_engineering_id="vessel",
                target_port_id="in",
            ),
            DiagramConnection(
                engineering_id="c_out",
                source_engineering_id="vessel",
                source_port_id="out",
                target_engineering_id="out_v",
                target_port_id="in",
            ),
            DiagramConnection(
                engineering_id="c_relief",
                source_engineering_id="vessel",
                source_port_id="top",
                target_engineering_id="psv",
                target_port_id="inlet",
                medium="relief",
            ),
            DiagramConnection(
                engineering_id="c_drain",
                source_engineering_id="vessel",
                source_port_id="drain",
                target_engineering_id="drain",
                target_port_id="in",
                medium="drain",
            ),
        ],
    )
    plan = _finalize_spec_layout(spec)
    routes = {row["engineering_id"]: row for row in plan.routing}
    in_pts = [(routes["c_in"]["x"], routes["c_in"]["y"]), *routes["c_in"]["ordered_waypoints"]]
    out_pts = [(routes["c_out"]["x"], routes["c_out"]["y"]), *routes["c_out"]["ordered_waypoints"]]
    spine_ys = {round(pt[1], 4) for pt in (*in_pts, *out_pts)}
    assert len(spine_ys) == 1, f"expected single collinear horizontal spine y, got {spine_ys}"


def test_barycenter_minimizes_same_rank_branch_crossings_deterministically() -> None:
    """Rank 0 has n_a (lane 0), n_b (lane 1); n_a -> z_upper and n_b -> a_lower should uncross rank 1."""
    nodes = ("n_a", "n_b", "a_lower", "z_upper")
    edges = (("n_a", "z_upper"), ("n_b", "a_lower"))
    lanes = {node_id: (rank, lane) for node_id, rank, lane in system_rank_lanes(nodes, edges)}
    assert lanes["n_a"] == (0, 0)
    assert lanes["n_b"] == (0, 1)
    # z_upper connects to lane 0 (n_a), so barycenter places z_upper at lane 0 above a_lower at lane 1
    assert lanes["z_upper"] == (1, 0)
    assert lanes["a_lower"] == (1, 1)


def test_parallel_groups_recognize_numeric_suffixes_and_serial_inline_valves() -> None:
    """Parallel trains with -01/-02 suffixes and dedicated inlet/outlet valves align symmetrically."""
    spec = DiagramSpec(
        label="parallel filter trains with numeric tags and serial valves",
        systems=[DiagramSystem(system_id="S", name="Main", order=0)],
        entities=[
            DiagramEntity(
                engineering_id="hdr_in",
                kind="equipment",
                system_id="S",
                tag="HDR-IN",
                name="进气汇管",
                symbol_key="pipe_tee",
            ),
            DiagramEntity(
                engineering_id="xv_in_1",
                kind="equipment",
                system_id="S",
                tag="XV-101-01",
                name="一列进口阀",
                symbol_key="gate_valve",
            ),
            DiagramEntity(
                engineering_id="pf_1",
                kind="equipment",
                system_id="S",
                tag="PF-101-01",
                name="颗粒过滤器一列",
                symbol_key="dwg_gas_particulate_filter_compartment",
            ),
            DiagramEntity(
                engineering_id="xv_out_1",
                kind="equipment",
                system_id="S",
                tag="XV-102-01",
                name="一列出口阀",
                symbol_key="gate_valve",
            ),
            DiagramEntity(
                engineering_id="xv_in_2",
                kind="equipment",
                system_id="S",
                tag="XV-101-02",
                name="二列进口阀",
                symbol_key="gate_valve",
            ),
            DiagramEntity(
                engineering_id="pf_2",
                kind="equipment",
                system_id="S",
                tag="PF-101-02",
                name="颗粒过滤器二列",
                symbol_key="dwg_gas_particulate_filter_compartment",
            ),
            DiagramEntity(
                engineering_id="xv_out_2",
                kind="equipment",
                system_id="S",
                tag="XV-102-02",
                name="二列出口阀",
                symbol_key="gate_valve",
            ),
            DiagramEntity(
                engineering_id="hdr_out",
                kind="equipment",
                system_id="S",
                tag="HDR-OUT",
                name="出气汇管",
                symbol_key="pipe_tee",
            ),
        ],
        connections=[
            DiagramConnection(
                engineering_id="c1",
                source_engineering_id="hdr_in",
                source_port_id="right",
                target_engineering_id="xv_in_1",
                target_port_id="in",
            ),
            DiagramConnection(
                engineering_id="c2",
                source_engineering_id="xv_in_1",
                source_port_id="out",
                target_engineering_id="pf_1",
                target_port_id="connection_1",
            ),
            DiagramConnection(
                engineering_id="c3",
                source_engineering_id="pf_1",
                source_port_id="connection_2",
                target_engineering_id="xv_out_1",
                target_port_id="in",
            ),
            DiagramConnection(
                engineering_id="c4",
                source_engineering_id="xv_out_1",
                source_port_id="out",
                target_engineering_id="hdr_out",
                target_port_id="left",
            ),
            DiagramConnection(
                engineering_id="c5",
                source_engineering_id="hdr_in",
                source_port_id="branch",
                target_engineering_id="xv_in_2",
                target_port_id="in",
            ),
            DiagramConnection(
                engineering_id="c6",
                source_engineering_id="xv_in_2",
                source_port_id="out",
                target_engineering_id="pf_2",
                target_port_id="connection_1",
            ),
            DiagramConnection(
                engineering_id="c7",
                source_engineering_id="pf_2",
                source_port_id="connection_2",
                target_engineering_id="xv_out_2",
                target_port_id="in",
            ),
            DiagramConnection(
                engineering_id="c8",
                source_engineering_id="xv_out_2",
                source_port_id="out",
                target_engineering_id="hdr_out",
                target_port_id="branch",
            ),
        ],
    )
    plan = _finalize_spec_layout(spec)
    groups = [tuple(group) for group in _parallel_groups(plan)]
    assert ("pf_1", "pf_2") in groups
    assert ("xv_in_1", "xv_in_2") in groups
    assert ("xv_out_1", "xv_out_2") in groups
    placed = {row["engineering_id"]: row for row in plan.placement}
    assert placed["pf_1"]["x"] == placed["pf_2"]["x"]
    assert placed["xv_in_1"]["x"] == placed["xv_in_2"]["x"]
    assert placed["xv_out_1"]["x"] == placed["xv_out_2"]["x"]


def test_long_serial_chain_wraps_into_2_to_3_s_fold_horizontal_tiers_with_golden_aspect() -> None:
    """A 14-stage serial off-gas process chain folds into 2-3 horizontal tiers instead of an 8000px ribbon."""
    entities = [
        DiagramEntity(
            engineering_id="stage_00",
            kind="equipment",
            system_id="S",
            tag="IN-01",
            name="尾气总入口",
            symbol_key="off_page_connector_in",
        )
    ]
    for idx in range(1, 13):
        entities.append(
            DiagramEntity(
                engineering_id=f"stage_{idx:02d}",
                kind="equipment",
                system_id="S",
                tag=f"EQ-{idx:02d}",
                name=f"尾气处理单元{idx:02d}",
                symbol_key="dwg_gas_purifier_box",
            )
        )
    entities.append(
        DiagramEntity(
            engineering_id="stage_13",
            kind="equipment",
            system_id="S",
            tag="OUT-01",
            name="净化尾气排放口",
            symbol_key="off_page_connector_out",
        )
    )
    connections = []
    for idx in range(13):
        src = f"stage_{idx:02d}"
        dst = f"stage_{idx + 1:02d}"
        src_port = "process" if idx == 0 else "connection_1"
        dst_port = "process" if idx + 1 == 13 else "connection_2"
        connections.append(
            DiagramConnection(
                engineering_id=f"cn_{idx:02d}",
                source_engineering_id=src,
                source_port_id=src_port,
                target_engineering_id=dst,
                target_port_id=dst_port,
            )
        )
    spec = DiagramSpec(
        label="14-stage off-gas PFD chain",
        systems=[DiagramSystem(system_id="S", name="尾气主流程", order=0)],
        entities=entities,
        connections=connections,
    )
    plan = _finalize_spec_layout(spec)
    ys = sorted({round(row["y"], 1) for row in plan.placement})
    # Should fold into 2 or 3 distinct horizontal tiers (not 1 giant ribbon and not >3 vertical snake)
    # Note: OPC height differs slightly from purifier_box height after port alignment, so cluster tiers by 150px
    tier_anchors: list[float] = []
    for y in ys:
        if not tier_anchors or abs(y - tier_anchors[-1]) > 140.0:
            tier_anchors.append(y)
    assert 2 <= len(tier_anchors) <= 3, f"expected 2..3 horizontal tiers, got {tier_anchors}"

    assert plan.canvas_bounds is not None
    aspect = plan.canvas_bounds["width"] / plan.canvas_bounds["height"]
    assert 0.9 <= aspect <= 2.6, f"expected balanced A0/A1 aspect ratio (~1.41), got {aspect:.2f}"

    layout = materialize_canonical_layout(plan, document_id="doc_sfold")
    elements = [op.element for op in layout.operations if op.op == "add_element"]
    doc = Document(
        canvas=CanvasSettings(width=layout.canvas_width, height=layout.canvas_height),
        systems=[SystemGroup(id="S", name="尾气主流程")],
        elements=elements,
    )
    report = analyze_diagram_quality(doc, SymbolRegistry())
    assert "CONNECTOR_COLLINEAR_OVERLAP" not in {issue.code for issue in report.issues}
    assert "PIPE_THROUGH_EQUIPMENT" not in {issue.code for issue in report.issues}


def test_redrawn_gas_symbols_and_compact_valve_opc_golden_proportions() -> None:
    """All 13+ former blank-box gas symbols have rich white-filled engineering internals; valves & OPCs are compact."""
    registry = SymbolRegistry()

    for key in FORMER_SINGLE_SHAPE_GAS_EQUIPMENT:
        symbol = registry.get(key)
        assert isinstance(symbol, SymbolDefinition)
        require_shapes_fit_the_intrinsic_box(symbol)
        assert len(symbol.shapes) >= 4, f"{key} still looks like an empty box ({len(symbol.shapes)} shapes)"
        assert any(shape.get("fill") == "#FFFFFF" for shape in symbol.shapes), f"{key} missing #FFFFFF fill"
        assert any(
            0.7 <= float(shape.get("stroke_width", 0.0)) <= 1.0
            for shape in symbol.shapes
            if "stroke_width" in shape
        ), f"{key} missing fine internal construction stroke_width (0.76~0.95)"

    # Membrane compressor specifically has circular rotor / trapezoidal chamber geometry
    comp = registry.get("dwg_gas_membrane_compressor")
    assert any(shape["type"] == "circle" for shape in comp.shapes)

    for key in FORMER_SINGLE_SHAPE_GAS_INSTRUMENTS:
        inst = registry.get(key)
        require_shapes_fit_the_intrinsic_box(inst)
        assert len(inst.shapes) >= 2
        assert any(shape["type"] == "circle" and shape.get("fill") == "#FFFFFF" for shape in inst.shapes)
        assert any(shape["type"] == "line" for shape in inst.shapes)

    for key in COMPACT_INLINE_VALVES:
        valve = registry.get(key)
        require_shapes_fit_the_intrinsic_box(valve)
        assert 36.0 <= valve.width <= 45.0, f"{key} width={valve.width} outside 36..45"
        assert 18.0 <= valve.height <= 26.0, f"{key} height={valve.height} outside 18..26"
        assert any(shape.get("fill") == "#FFFFFF" for shape in valve.shapes), f"{key} missing #FFFFFF body fill"

    for key in ("ball_valve", "gate_valve"):
        legacy_valve = registry.get(key)
        require_shapes_fit_the_intrinsic_box(legacy_valve)
        assert any(shape.get("fill") == "#FFFFFF" for shape in legacy_valve.shapes)

    for key in ("off_page_connector_in", "off_page_connector_out"):
        opc = registry.get(key)
        require_shapes_fit_the_intrinsic_box(opc)
        assert 96.0 <= opc.width <= 120.0, f"{key} width={opc.width}"
        assert 24.0 <= opc.height <= 28.0, f"{key} height={opc.height}"
        assert any(shape.get("fill") == "#FFFFFF" for shape in opc.shapes)

    audit = audit_symbol_proportions()
    audited_names = [item["catalog"] for item in audit["catalogs"]]
    assert set(audited_names) == {
        "symbols.json",
        "standard_symbols.json",
        "flow_symbols.json",
        "gas_system_symbols.json",
    }
    by_catalog = {item["catalog"]: item for item in audit["catalogs"]}
    assert by_catalog["flow_symbols.json"]["outliers"] == []
    assert by_catalog["gas_system_symbols.json"]["outliers"] == []
    assert by_catalog["standard_symbols.json"]["outliers"] == []

    # Brand hygiene: zero banned legacy institute strings anywhere in our modules
    banned_en = "".join(("sn", "er", "di"))
    banned_zh = "".join(("上海", "核工"))
    for rel in (
        "backend/agentcad/symbol_proportion_audit.py",
        "backend/agentcad/auto_layout_geometry.py",
        "backend/agentcad/auto_layout_semantic.py",
        "backend/agentcad/layout_bands.py",
        "backend/agentcad/diagram_quality.py",
        "backend/agentcad/drafting_geometry.py",
        "backend/tests/test_dttn_layout_symbols_quality.py",
    ):
        content = Path(rel).read_text(encoding="utf-8")
        assert banned_en not in content.casefold()
        assert banned_zh not in content
