from __future__ import annotations

import hashlib
import time

import pytest

from agentcad.engineering_sheet_composer import MM_TO_PX, PAPER_SIZES, PURE_BLACK, PURE_WHITE
from agentcad.models import (
    CircleElement,
    Document,
    LineElement,
    Point,
    PolylineElement,
    RectangleElement,
    SymbolElement,
    TextElement,
)
from agentcad.plant_layout_composer import (
    BoundaryPenetrationSpec,
    ColumnOverrideSpec,
    EquipmentItemSpec,
    PlantLayoutSpec,
    RoomSpec,
    WallSpec,
    build_dttn_offgas_plant_layout_spec,
    compose_dttn_plant_layout_sheet,
    validate_plant_layout,
)
from agentcad.svg import render_png, render_svg
from agentcad.symbols import SymbolRegistry


def test_offgas_a1_plant_layout_1_to_100_geometry_brand_and_elements() -> None:
    spec = build_dttn_offgas_plant_layout_spec(document_id="doc_test_pld_a1")
    doc = compose_dttn_plant_layout_sheet(spec)
    report = validate_plant_layout(spec, doc)

    assert report.ok
    assert report.errors == ()
    assert report.declared_equipment_units == 28
    assert report.rendered_equipment_units == 28

    # Standard A1 landscape canvas & DTTN metadata
    assert (doc.canvas.width, doc.canvas.height) == PAPER_SIZES["A1"] == (3179.0, 2245.0)
    assert doc.metadata["cad_profile"] == "dttn"
    assert doc.metadata["paper_size"] == "A1"
    assert doc.metadata["scale"] == "1:100"

    # Brand compliance & zero banned legacy institute tokens
    svg_text = render_svg(doc, SymbolRegistry())
    assert "国家电投 SPIC" in svg_text
    assert "电投钍能 DTTN" in svg_text
    assert "1:100" in svg_text
    assert "一层工艺设备平面布置图" in svg_text
    assert "北  N" in svg_text
    lowered = svg_text.lower()
    legacy_en = "".join(("sn", "erdi"))
    legacy_cn = "".join(("上海", "核工"))
    assert legacy_en not in lowered
    assert legacy_cn not in svg_text

    # Exact 1:100 physical millimeter conversion on closed axis grid (39000 mm × 23400 mm)
    scale_100 = MM_TO_PX / 100.0
    x_axis_lines = [
        el
        for el in doc.elements
        if isinstance(el, LineElement) and el.id.startswith("axis_x_line_")
    ]
    y_axis_lines = [
        el
        for el in doc.elements
        if isinstance(el, LineElement) and el.id.startswith("axis_y_line_")
    ]
    assert len(x_axis_lines) == 7
    assert len(y_axis_lines) == 4
    span_x_px = x_axis_lines[-1].start.x - x_axis_lines[0].start.x
    span_y_px = y_axis_lines[0].start.y - y_axis_lines[-1].start.y
    assert span_x_px == pytest.approx(39000.0 * scale_100, abs=1e-2)
    assert span_y_px == pytest.approx(23400.0 * scale_100, abs=1e-2)

    # 3-tier closed outer dimension chains on all 4 sides + 45-deg ticks + -90 deg vertical labels
    for side in ("top", "bot", "left", "right"):
        for tier in (1, 2, 3):
            assert any(el.id == f"dim_{side}_t{tier}_main" for el in doc.elements)
    ticks = [
        el
        for el in doc.elements
        if isinstance(el, LineElement) and el.metadata.get("plant_role") == "dimension_tick"
    ]
    assert len(ticks) >= 40
    for tk in ticks:
        dx = abs(tk.end.x - tk.start.x)
        dy = abs(tk.end.y - tk.start.y)
        assert dx == pytest.approx(dy, abs=1e-3)

    vert_dim_texts = [
        el
        for el in doc.elements
        if isinstance(el, TextElement)
        and (el.id.startswith("dim_left_") or el.id.startswith("dim_right_"))
    ]
    assert len(vert_dim_texts) >= 12
    assert all(el.metadata.get("rotation") == -90.0 for el in vert_dim_texts)

    # 28 solid black 600×600 mm RC columns at all 7×4 grid intersections
    columns = [
        el
        for el in doc.elements
        if isinstance(el, RectangleElement) and el.metadata.get("plant_role") == "structural_column"
    ]
    assert len(columns) == 28
    for col in columns:
        assert col.style.fill == PURE_BLACK
        assert col.width == pytest.approx(600.0 * scale_100, abs=1e-2)
        assert col.height == pytest.approx(600.0 * scale_100, abs=1e-2)

    # E-3 heavy shield room 3×3 = 9 pressurized decay tanks with exact Ø1500 mm circles & +15% centerlines
    decay_shells = [
        el
        for el in doc.elements
        if isinstance(el, CircleElement)
        and el.metadata.get("plant_role") == "equipment_unit"
        and el.metadata.get("item_id") == "e3_decay_array"
    ]
    assert len(decay_shells) == 9
    expected_r = 750.0 * scale_100
    for shell in decay_shells:
        assert shell.style.fill == PURE_WHITE
        assert shell.radius == pytest.approx(expected_r, abs=1e-2)

    # Verify + centerline protrudes 15% beyond outer diameter
    c0 = decay_shells[0]
    cl_h = next(
        el for el in doc.elements if isinstance(el, LineElement) and el.id == "eq_e3_decay_array_0_0_cl_h"
    )
    protrusion = (c0.center.x - c0.radius) - cl_h.start.x
    assert protrusion == pytest.approx(2.0 * expected_r * 0.15, abs=1e-2)

    # Verify 45-degree bent leader lines with horizontal shelves on all 13 equipment groups
    leaders = [
        el
        for el in doc.elements
        if isinstance(el, PolylineElement)
        and el.id.startswith("eq_")
        and el.id.endswith("_ldr")
    ]
    assert len(leaders) == len(spec.equipment_items) == 13
    for ldr in leaders:
        p0, p1, p2 = ldr.points
        assert abs(p1.x - p0.x) == pytest.approx(abs(p1.y - p0.y), abs=1e-2)
        assert p2.y == pytest.approx(p1.y, abs=1e-3)

    # Double-line pipe rack, shield wall sleeves, door arcs & room elevation symbols present
    roles = {str(el.metadata.get("plant_role", "")) for el in doc.elements}
    assert {
        "pipe_rack",
        "wall_sleeve",
        "door_arc",
        "drain_trench",
        "elevation_symbol",
        "north_arrow",
        "boundary_arrow",
    }.issubset(roles)


def test_plant_layout_speed_under_80ms_and_two_run_byte_identical_svg() -> None:
    spec = build_dttn_offgas_plant_layout_spec(document_id="doc_determinism_pld")
    registry = SymbolRegistry()

    # Warm-up call
    _ = compose_dttn_plant_layout_sheet(spec)

    timings_ms: list[float] = []
    docs = []
    for _ in range(3):
        t0 = time.perf_counter()
        d = compose_dttn_plant_layout_sheet(spec)
        timings_ms.append((time.perf_counter() - t0) * 1000.0)
        docs.append(d)

    assert min(timings_ms) < 80.0, f"Expected <80 ms A1 composition, got {timings_ms}"

    svg_1 = render_svg(docs[0], registry).encode("utf-8")
    svg_2 = render_svg(docs[1], registry).encode("utf-8")
    assert hashlib.sha256(svg_1).hexdigest() == hashlib.sha256(svg_2).hexdigest()
    assert svg_1 == svg_2


def test_vertical_axis_labels_automatically_skip_letter_i() -> None:
    spec = PlantLayoutSpec(
        paper_size="A0",
        x_bay_spacings_mm=[6000.0, 6000.0],
        y_bay_spacings_mm=[4000.0] * 10,  # 11 axes: A, B, C, D, E, F, G, H, J, K, L
    )
    labels = spec.resolved_y_labels()
    assert "I" not in labels
    assert labels[:10] == ["A", "B", "C", "D", "E", "F", "G", "H", "J", "K"]

    with pytest.raises(ValueError, match="skip 'I'"):
        PlantLayoutSpec(
            x_bay_spacings_mm=[6000.0],
            y_bay_spacings_mm=[6000.0],
            y_axis_labels=["A", "I"],
        )


def test_fail_closed_rejects_off_page_connector_inside_physical_room() -> None:
    # 1. Spec-level fail-closed rejection via symbol_key / shape / tag / room
    with pytest.raises(ValueError, match="off_page_connector"):
        EquipmentItemSpec(
            item_id="bad_opc",
            room_id="E-1",
            tag="OPC-01",
            name="非法跨页符",
            shape="vertical_cylinder",
            symbol_key="off_page_connector_in",
            center_x_mm=3000.0,
            center_y_mm=3000.0,
            diameter_mm=800.0,
        )

    with pytest.raises(ValueError, match="off_page_connector"):
        RoomSpec(
            room_id="E-1",
            code="E-1",
            name="含 off_page_connector 房间",
            x1_mm=0.0,
            y1_mm=0.0,
            x2_mm=6000.0,
            y2_mm=6000.0,
        )

    with pytest.raises(ValueError, match="off_page_connector"):
        BoundaryPenetrationSpec(
            penetration_id="bad_pen",
            side="west",
            coord_mm=3000.0,
            direction="in",
            line_tag="off_page_connector_in",
            destination="来自外系统",
        )

    # 2. Document-level validator fail-closed rejection if an OPC SymbolElement is injected
    spec = build_dttn_offgas_plant_layout_spec(document_id="doc_opc_inject")
    doc = compose_dttn_plant_layout_sheet(spec)
    doc.elements.append(
        SymbolElement(
            id="injected_opc",
            symbol_key="off_page_connector_out",
            position=Point(x=600.0, y=600.0),
            width=120.0,
            height=38.0,
        )
    )
    report = validate_plant_layout(spec, doc)
    assert not report.ok
    assert any(err.code == "OPC_FORBIDDEN_IN_ROOM" for err in report.errors)


def test_fail_closed_detects_wall_column_equipment_collisions_and_clearance() -> None:
    base_walls = [
        WallSpec(wall_id="w_s", x1_mm=-400.0, y1_mm=0.0, x2_mm=13600.0, y2_mm=0.0, thickness_mm=800.0),
        WallSpec(wall_id="w_n", x1_mm=-400.0, y1_mm=8000.0, x2_mm=13600.0, y2_mm=8000.0, thickness_mm=800.0),
        WallSpec(wall_id="w_w", x1_mm=0.0, y1_mm=-400.0, x2_mm=0.0, y2_mm=8400.0, thickness_mm=800.0),
        WallSpec(wall_id="w_e", x1_mm=13200.0, y1_mm=-400.0, x2_mm=13200.0, y2_mm=8400.0, thickness_mm=800.0),
    ]
    base_room = [
        RoomSpec(room_id="R1", code="R-1", name="测试屏蔽间", x1_mm=400.0, y1_mm=400.0, x2_mm=12800.0, y2_mm=7600.0)
    ]

    # Case A: Equipment colliding with shield wall (center_y = 600, radius = 600 -> y1=0 overlaps wall y=[-400, 400])
    spec_wall_hit = PlantLayoutSpec(
        x_bay_spacings_mm=[6600.0, 6600.0],
        y_bay_spacings_mm=[8000.0],
        exterior_wall_thickness_mm=800.0,
        walls=base_walls,
        rooms=base_room,
        equipment_items=[
            EquipmentItemSpec(
                item_id="hit_wall",
                room_id="R1",
                tag="V-01",
                name="撞墙罐",
                shape="vertical_cylinder",
                center_x_mm=3300.0,
                center_y_mm=700.0,
                diameter_mm=1000.0,
            )
        ],
    )
    with pytest.raises(ValueError, match="EQUIPMENT_WALL_COLLISION"):
        compose_dttn_plant_layout_sheet(spec_wall_hit)

    # Case B: Equipment colliding with interior 600×600 RC column at (6600, 7500)
    spec_col_hit = PlantLayoutSpec(
        x_bay_spacings_mm=[6600.0, 6600.0],
        y_bay_spacings_mm=[7500.0, 7500.0],
        exterior_wall_thickness_mm=800.0,
        walls=[
            WallSpec(wall_id="ws", x1_mm=-400.0, y1_mm=0.0, x2_mm=13600.0, y2_mm=0.0, thickness_mm=800.0),
            WallSpec(wall_id="wn", x1_mm=-400.0, y1_mm=15000.0, x2_mm=13600.0, y2_mm=15000.0, thickness_mm=800.0),
            WallSpec(wall_id="ww", x1_mm=0.0, y1_mm=-400.0, x2_mm=0.0, y2_mm=15400.0, thickness_mm=800.0),
            WallSpec(wall_id="we", x1_mm=13200.0, y1_mm=-400.0, x2_mm=13200.0, y2_mm=15400.0, thickness_mm=800.0),
        ],
        rooms=[
            RoomSpec(room_id="R1", code="R-1", name="双跨车间", x1_mm=400.0, y1_mm=400.0, x2_mm=12800.0, y2_mm=14600.0)
        ],
        equipment_items=[
            EquipmentItemSpec(
                item_id="hit_col",
                room_id="R1",
                tag="V-02",
                name="撞柱罐",
                shape="vertical_cylinder",
                center_x_mm=6700.0,
                center_y_mm=7500.0,
                diameter_mm=1200.0,
            )
        ],
    )
    with pytest.raises(ValueError, match="EQUIPMENT_COLUMN_COLLISION"):
        compose_dttn_plant_layout_sheet(spec_col_hit)

    # Case C: Equipment-equipment overlap
    spec_eq_overlap = PlantLayoutSpec(
        x_bay_spacings_mm=[6600.0, 6600.0],
        y_bay_spacings_mm=[8000.0],
        exterior_wall_thickness_mm=800.0,
        walls=base_walls,
        rooms=base_room,
        equipment_items=[
            EquipmentItemSpec(
                item_id="eq_a",
                room_id="R1",
                tag="V-10A",
                name="一号罐",
                shape="vertical_cylinder",
                center_x_mm=3300.0,
                center_y_mm=4000.0,
                diameter_mm=1600.0,
            ),
            EquipmentItemSpec(
                item_id="eq_b",
                room_id="R1",
                tag="V-10B",
                name="二号罐",
                shape="vertical_cylinder",
                center_x_mm=4200.0,
                center_y_mm=4000.0,
                diameter_mm=1600.0,
            ),
        ],
    )
    with pytest.raises(ValueError, match="EQUIPMENT_OVERLAP"):
        compose_dttn_plant_layout_sheet(spec_eq_overlap)

    # Case D: Maintenance clearance violation (non-overlapping 200 mm gap < required 800 mm)
    spec_clearance = PlantLayoutSpec(
        x_bay_spacings_mm=[6600.0, 6600.0],
        y_bay_spacings_mm=[8000.0],
        exterior_wall_thickness_mm=800.0,
        walls=base_walls,
        rooms=base_room,
        equipment_items=[
            EquipmentItemSpec(
                item_id="eq_c1",
                room_id="R1",
                tag="K-01A",
                name="膜压机A",
                shape="vertical_cylinder",
                center_x_mm=3000.0,
                center_y_mm=4000.0,
                diameter_mm=1200.0,
                min_clearance_mm=800.0,
            ),
            EquipmentItemSpec(
                item_id="eq_c2",
                room_id="R1",
                tag="K-01B",
                name="膜压机B",
                shape="vertical_cylinder",
                center_x_mm=4400.0,  # gap = 1400 - 1200 = 200 mm < 800 mm
                center_y_mm=4000.0,
                diameter_mm=1200.0,
                min_clearance_mm=800.0,
            ),
        ],
    )
    with pytest.raises(ValueError, match="MAINTENANCE_CLEARANCE_VIOLATION"):
        compose_dttn_plant_layout_sheet(spec_clearance)


def test_validator_catches_missing_rendered_unit_and_oversize_building() -> None:
    # 1. Dropping 1 of the 3×3=9 tank contours triggers EQUIPMENT_COUNT_MISMATCH
    spec = build_dttn_offgas_plant_layout_spec(document_id="doc_missing_unit")
    doc = compose_dttn_plant_layout_sheet(spec)
    doc.elements = [el for el in doc.elements if el.id != "eq_e3_decay_array_2_2_shell"]
    report = validate_plant_layout(spec, doc)
    assert not report.ok
    assert report.declared_equipment_units == 28
    assert report.rendered_equipment_units == 27
    assert any(err.code == "EQUIPMENT_COUNT_MISMATCH" for err in report.errors)

    # 2. Oversize 90 m building at 1:100 on A1 fails closed and directs to A0
    spec_oversize = PlantLayoutSpec(
        paper_size="A1",
        scale_denominator=100,
        x_bay_spacings_mm=[9000.0] * 10,
        y_bay_spacings_mm=[9000.0] * 4,
    )
    with pytest.raises(ValueError, match="A0"):
        compose_dttn_plant_layout_sheet(spec_oversize)

    # 3. A0 landscape accommodates larger plant layout cleanly
    spec_a0 = build_dttn_offgas_plant_layout_spec(paper_size="A0", document_id="doc_pld_a0")
    doc_a0 = compose_dttn_plant_layout_sheet(spec_a0)
    assert (doc_a0.canvas.width, doc_a0.canvas.height) == PAPER_SIZES["A0"]


def test_validator_catches_text_overlap_out_of_bounds_and_thick_line_collision() -> None:
    spec = build_dttn_offgas_plant_layout_spec(document_id="doc_text_negatives")
    doc = compose_dttn_plant_layout_sheet(spec)

    # Strict Pydantic Document round-trip & PNG rasterization smoke check
    revalidated = Document.model_validate(doc.model_dump(mode="python"))
    assert len(revalidated.elements) == len(doc.elements)
    png_bytes = render_png(doc, SymbolRegistry(), output_width=800, output_height=565)
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"

    # Inject overlapping text, out-of-bounds text, and text directly over a black column
    existing_txt = next(el for el in doc.elements if isinstance(el, TextElement))
    col_el = next(
        el
        for el in doc.elements
        if isinstance(el, RectangleElement) and el.metadata.get("plant_role") == "structural_column"
    )
    doc.elements.extend(
        [
            TextElement(
                id="dup_overlap_txt",
                position=existing_txt.position,
                text="重叠文字负例",
                font_size=12.0,
                anchor=existing_txt.anchor,
            ),
            TextElement(
                id="oob_txt",
                position=Point(x=-25.0, y=50.0),
                text="越界负例",
                font_size=10.0,
            ),
            TextElement(
                id="on_col_txt",
                position=Point(x=col_el.x + col_el.width / 2.0, y=col_el.y + col_el.height / 2.0),
                text="压柱文字",
                font_size=10.0,
                anchor="middle",
                metadata={"plant_role": "equipment_tag_text"},
            ),
        ]
    )
    report = validate_plant_layout(spec, doc)
    assert not report.ok
    codes = {err.code for err in report.errors}
    assert "TEXT_OVERLAP" in codes
    assert "TEXT_OUT_OF_BOUNDS" in codes
    assert "TEXT_THICK_LINE_COLLISION" in codes


def test_column_override_and_north_south_boundary_penetrations() -> None:
    spec = PlantLayoutSpec(
        x_bay_spacings_mm=[6000.0, 6000.0],
        y_bay_spacings_mm=[7500.0],
        column_overrides=[ColumnOverrideSpec(x_index=1, y_index=0, omit=True)],
        walls=[
            WallSpec(wall_id="ws", x1_mm=-400.0, y1_mm=0.0, x2_mm=12400.0, y2_mm=0.0, thickness_mm=800.0),
            WallSpec(wall_id="wn", x1_mm=-400.0, y1_mm=7500.0, x2_mm=12400.0, y2_mm=7500.0, thickness_mm=800.0),
            WallSpec(wall_id="ww", x1_mm=0.0, y1_mm=-400.0, x2_mm=0.0, y2_mm=7900.0, thickness_mm=800.0),
            WallSpec(wall_id="we", x1_mm=12000.0, y1_mm=-400.0, x2_mm=12000.0, y2_mm=7900.0, thickness_mm=800.0),
        ],
        rooms=[
            RoomSpec(room_id="R1", code="E-9", name="北南穿墙测试间", x1_mm=400.0, y1_mm=400.0, x2_mm=11600.0, y2_mm=7100.0)
        ],
        equipment_items=[
            EquipmentItemSpec(
                item_id="v1",
                room_id="R1",
                tag="10KPL90BB001",
                name="测试立式容器",
                shape="vertical_cylinder",
                center_x_mm=6000.0,
                center_y_mm=3800.0,
                diameter_mm=1400.0,
            )
        ],
        boundary_penetrations=[
            BoundaryPenetrationSpec(
                penetration_id="p_north",
                side="north",
                coord_mm=3000.0,
                direction="in",
                line_tag="DN50-N01",
                destination="北侧进气",
            ),
            BoundaryPenetrationSpec(
                penetration_id="p_south",
                side="south",
                coord_mm=9000.0,
                direction="out",
                line_tag="DN40-S01",
                destination="南侧排凝",
            ),
        ],
    )
    doc = compose_dttn_plant_layout_sheet(spec)
    cols = [
        el
        for el in doc.elements
        if isinstance(el, RectangleElement) and el.metadata.get("plant_role") == "structural_column"
    ]
    assert len(cols) == 5  # 3×2 = 6 intersections minus 1 omitted column

