"""Phase 1B-2: functional bands and parallel-train symmetry."""

from __future__ import annotations

from test_m7_layout_materialization import _tap_probe_spec

from agentcad.api_semantic_agent import _finalize_spec_layout
from agentcad.layout_bands import apply_layout_bands
from agentcad.m7_diagram_spec import (
    DiagramConnection,
    DiagramEntity,
    DiagramSpec,
    DiagramSystem,
)


def _placement(plan):
    return {row["engineering_id"]: row for row in plan.placement}


def test_plain_chain_is_not_moved_by_functional_bands() -> None:
    plan = _finalize_spec_layout(_tap_probe_spec(hosted=False))
    assert apply_layout_bands(plan).placement == plan.placement


def test_instruments_sit_in_the_band_above_the_main_process_spine() -> None:
    spec = _tap_probe_spec(hosted=False)
    spec.entities.append(
        DiagramEntity(
            engineering_id="pi", kind="instrument", system_id="S_main", tag="PI-101",
            name="压力指示仪", symbol_key="pressure_indicator",
        )
    )
    plan = _finalize_spec_layout(spec)
    rows = _placement(plan)
    assert rows["pi"]["y"] + rows["pi"]["height"] < rows["el_V_101"]["y"]
    main_route = next(row for row in plan.routing if row["engineering_id"] == "cn_1")
    route_points = [(main_route["x"], main_route["y"]), *main_route["ordered_waypoints"]]
    assert len({point[1] for point in route_points}) == 1


def test_hosted_instruments_keep_their_aligned_landing() -> None:
    plan = _finalize_spec_layout(_tap_probe_spec(hosted=True))
    assert apply_layout_bands(plan).placement == plan.placement


def _parallel_spec() -> DiagramSpec:
    spec = DiagramSpec(
        label="parallel pumps",
        systems=[DiagramSystem(system_id="S", name="Main", order=0)],
        entities=[
            DiagramEntity(
                engineering_id="in", kind="equipment", system_id="S", tag="IN-1",
                name="进料接口", symbol_key="off_page_connector_in",
            ),
            DiagramEntity(
                engineering_id="pa", kind="equipment", system_id="S", tag="P-101A",
                name="备用泵A", symbol_key="centrifugal_pump",
            ),
            DiagramEntity(
                engineering_id="pb", kind="equipment", system_id="S", tag="P-101B",
                name="备用泵B", symbol_key="centrifugal_pump",
            ),
            DiagramEntity(
                engineering_id="out", kind="equipment", system_id="S", tag="V-101",
                name="缓冲罐", symbol_key="buffer_tank",
            ),
        ],
        connections=[
            DiagramConnection(
                engineering_id="ca", source_engineering_id="in", source_port_id="process",
                target_engineering_id="pa", target_port_id="suction",
            ),
            DiagramConnection(
                engineering_id="cb", source_engineering_id="in", source_port_id="process",
                target_engineering_id="pb", target_port_id="suction",
            ),
            DiagramConnection(
                engineering_id="da", source_engineering_id="pa", source_port_id="discharge",
                target_engineering_id="out", target_port_id="in",
            ),
            DiagramConnection(
                engineering_id="db", source_engineering_id="pb", source_port_id="discharge",
                target_engineering_id="out", target_port_id="in",
            ),
        ],
    )
    return spec

def test_parallel_pumps_are_vertically_symmetric_with_equal_spacing() -> None:
    spec = _parallel_spec()

    plan = _finalize_spec_layout(spec)
    rows = _placement(plan)
    assert rows["pa"]["x"] == rows["pb"]["x"]
    assert rows["pb"]["y"] - rows["pa"]["y"] == rows["pa"]["height"] + 40.0


def test_relief_devices_use_the_top_band() -> None:
    spec = _tap_probe_spec(hosted=True)
    spec.entities[0] = spec.entities[0].model_copy(update={"symbol_key": "horizontal_vessel"})
    spec.entities.append(
        DiagramEntity(
            engineering_id="psv", kind="equipment", system_id="S_main", tag="PSV-101",
            name="安全泄放阀", symbol_key="safety_relief_valve",
        )
    )
    spec.connections.append(
        DiagramConnection(
            engineering_id="relief", source_engineering_id="el_V_101", source_port_id="top",
            target_engineering_id="psv", target_port_id="inlet", medium="relief",
        )
    )
    plan = _finalize_spec_layout(spec)
    rows = _placement(plan)
    assert rows["psv"]["y"] + rows["psv"]["height"] < rows["el_P_101"]["y"]
    assert rows["psv"]["y"] + rows["psv"]["height"] < rows["el_TT_101"]["y"]


def test_relief_and_recycle_can_use_a_dedicated_top_corridor() -> None:
    from agentcad.auto_layout_geometry import Rect, _first_clear_route

    start, end = (0.0, 100.0), (400.0, 100.0)
    start_stub, end_stub = (24.0, 100.0), (376.0, 100.0)
    obstacles = [Rect(x=100, y=-100, width=200, height=300)]
    served = [Rect(x=-20, y=50, width=20, height=100), Rect(x=400, y=50, width=20, height=100)]
    route = _first_clear_route(
        start, end, start_stub, end_stub, obstacles, served, allow_top_corridor=True
    )
    assert route is not None
    assert min(point[1] for point in route) < -100
    assert all(
        abs(a[0] - b[0]) <= 1e-6 or abs(a[1] - b[1]) <= 1e-6
        for a, b in zip(route, route[1:], strict=False)
    )
    assert _first_clear_route(start, end, start_stub, end_stub, obstacles, served) is None


def test_parallel_drawing_exports_svg_pdf_and_dxf_without_quality_regressions(tmp_path) -> None:
    from agentcad.dxf_export import render_dxf
    from agentcad.exporting import ExportBounds
    from agentcad.m7_layout_materialization import (
        apply_materialized_layout,
        materialize_canonical_layout,
    )
    from agentcad.models import CreateDocumentRequest
    from agentcad.pdf_export import (
        PdfExportOptions,
        ProjectSettings,
        build_pdf_export_plan,
        render_pdf_bytes,
    )
    from agentcad.service import DocumentService
    from agentcad.store import SQLiteDocumentStore
    from agentcad.svg import render_svg
    from agentcad.symbols import SymbolRegistry

    service = DocumentService(SQLiteDocumentStore(tmp_path / "parallel.db"), SymbolRegistry())
    spec = _parallel_spec()
    document = service.create_document(CreateDocumentRequest(name="parallel export"))
    layout = materialize_canonical_layout(_finalize_spec_layout(spec), document_id=document.id)
    document = apply_materialized_layout(service, layout, expected_revision=document.revision).document
    assert document.elements
    svg = render_svg(document, service.symbols)
    assert "P-101A" in svg and "P-101B" in svg
    bounds = ExportBounds(0, 0, document.canvas.width, document.canvas.height)
    dxf = render_dxf(document, service.symbols, bounds)
    assert dxf.entity_count > 0
    from io import StringIO

    import ezdxf

    model = ezdxf.read(StringIO(dxf.payload))
    assert not model.audit().errors
    plan = build_pdf_export_plan(
        document, bounds, ProjectSettings(name="Parallel export"), PdfExportOptions()
    )
    from io import BytesIO

    from pypdf import PdfReader

    reader = PdfReader(BytesIO(render_pdf_bytes(document, service.symbols, plan)))
    assert len(reader.pages) >= 1
    assert float(reader.pages[0].mediabox.width) > 0


def test_multiple_instruments_share_one_level_band() -> None:
    spec = _tap_probe_spec(hosted=False)
    for index in range(2):
        spec.entities.append(
            DiagramEntity(
                engineering_id=f"pi_{index}", kind="instrument", system_id="S_main",
                tag=f"PI-10{index}", name="压力指示仪", symbol_key="pressure_indicator",
            )
        )
    plan = _finalize_spec_layout(spec)
    rows = _placement(plan)
    assert rows["pi_0"]["y"] == rows["pi_1"]["y"]
    assert rows["pi_0"]["y"] + rows["pi_0"]["height"] < rows["el_V_101"]["y"]


def test_connected_instruments_are_not_lifted_out_of_the_process_spine() -> None:
    spec = _tap_probe_spec(hosted=False)
    spec.entities.append(
        DiagramEntity(
            engineering_id="fi", kind="instrument", system_id="S_main", tag="FI-101",
            name="流量指示仪", symbol_key="pressure_indicator",
        )
    )
    spec.connections.append(
        DiagramConnection(
            engineering_id="measure", source_engineering_id="el_V_101", source_port_id="out",
            target_engineering_id="fi", target_port_id="process",
        )
    )
    plan = _finalize_spec_layout(spec)
    assert apply_layout_bands(plan).placement == plan.placement


def test_main_vessel_with_process_and_relief_edges_stays_on_the_spine() -> None:
    spec = _tap_probe_spec(hosted=True)
    spec.entities[0] = spec.entities[0].model_copy(update={"symbol_key": "horizontal_vessel"})
    spec.entities.append(
        DiagramEntity(
            engineering_id="psv", kind="equipment", system_id="S_main", tag="PSV-101",
            name="安全泄放阀", symbol_key="safety_relief_valve",
        )
    )
    spec.connections.append(
        DiagramConnection(
            engineering_id="relief", source_engineering_id="el_V_101", source_port_id="top",
            target_engineering_id="psv", target_port_id="inlet", medium="relief",
        )
    )

    from dataclasses import replace

    from agentcad.auto_layout_semantic import plan_semantic_layout
    from agentcad.m7_diagram_adapter import adapt
    from agentcad.m7_diagram_spec import load_diagram_spec

    staged = plan_semantic_layout(adapt(load_diagram_spec(spec.model_dump(mode="json"))))
    placement = tuple(
        {
            "placement_kind": entity.kind,
            "engineering_id": entity.engineering_id,
            "x": index * 200.0,
            "y": 100.0,
            "width": 120.0,
            "height": 80.0,
        }
        for index, entity in enumerate(spec.entities)
    )
    rows = _placement(apply_layout_bands(replace(staged, placement=placement)))

    assert rows["el_V_101"]["y"] == 100.0
    assert rows["el_P_101"]["y"] == 100.0
    assert rows["psv"]["y"] + rows["psv"]["height"] < rows["el_V_101"]["y"]


def test_utility_devices_stack_horizontally_without_moving_main_equipment() -> None:
    spec = _tap_probe_spec(hosted=True)
    for index in range(2):
        spec.entities.append(
            DiagramEntity(
                engineering_id=f"drain_{index}", kind="equipment", system_id="S_main",
                tag=f"D-10{index}", name="排液罐", symbol_key="drain_vessel",
            )
        )
        spec.connections.append(
            DiagramConnection(
                engineering_id=f"drain_edge_{index}", source_engineering_id="el_V_101",
                source_port_id="out", target_engineering_id=f"drain_{index}",
                target_port_id="in", medium="drain",
            )
        )

    from agentcad.auto_layout_semantic import place_semantic_layout, plan_semantic_layout
    from agentcad.m7_diagram_adapter import adapt
    from agentcad.m7_diagram_spec import load_diagram_spec

    topology = adapt(load_diagram_spec(spec.model_dump(mode="json")))
    baseline = _placement(place_semantic_layout(plan_semantic_layout(topology)))
    rows = _placement(_finalize_spec_layout(spec))

    assert rows["el_V_101"]["y"] == baseline["el_V_101"]["y"]
    assert rows["el_P_101"]["y"] == baseline["el_P_101"]["y"]
    assert rows["drain_0"]["y"] == rows["drain_1"]["y"]
    assert rows["drain_0"]["x"] != rows["drain_1"]["x"]
    assert rows["drain_0"]["y"] > rows["el_V_101"]["y"]


def test_top_corridor_slots_ignore_preceding_ordinary_connections() -> None:
    from unittest.mock import patch

    import agentcad.auto_layout_geometry as geometry

    spec = _tap_probe_spec(hosted=True)
    spec.entities[0] = spec.entities[0].model_copy(update={"symbol_key": "horizontal_vessel"})
    spec.entities.append(
        DiagramEntity(
            engineering_id="psv", kind="equipment", system_id="S_main", tag="PSV-101",
            name="安全泄放阀", symbol_key="safety_relief_valve",
        )
    )
    spec.connections.append(
        DiagramConnection(
            engineering_id="relief", source_engineering_id="el_V_101", source_port_id="top",
            target_engineering_id="psv", target_port_id="inlet", medium="relief",
        )
    )
    corridor_slots = []
    original = geometry._first_clear_route

    def record_corridor(*args, **kwargs):
        if kwargs.get("allow_top_corridor"):
            corridor_slots.append(kwargs["corridor_index"])
        return original(*args, **kwargs)

    with patch.object(geometry, "_first_clear_route", record_corridor):
        _finalize_spec_layout(spec)

    assert corridor_slots == [0]
