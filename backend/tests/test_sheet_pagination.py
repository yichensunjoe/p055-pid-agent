"""Deterministic density assessment and multi-sheet split suggestions."""

from __future__ import annotations

from agentcad.auto_layout_semantic import plan_semantic_layout
from agentcad.m7_diagram_adapter import adapt
from agentcad.m7_diagram_spec import (
    DiagramConnection,
    DiagramEntity,
    DiagramSpec,
    DiagramSystem,
    load_diagram_spec,
)
from agentcad.sheet_pagination import plan_sheet_pagination


def _chain(node_count: int) -> DiagramSpec:
    return DiagramSpec(
        label="pagination",
        systems=[DiagramSystem(system_id="S", name="Main", order=0)],
        entities=[
            DiagramEntity(
                engineering_id=f"node_{index:02d}", kind="equipment", system_id="S",
                tag=f"V-{index:03d}", name=f"容器{index}", symbol_key="buffer_tank",
            )
            for index in range(node_count)
        ],
        connections=[
            DiagramConnection(
                engineering_id=f"edge_{index:02d}",
                source_engineering_id=f"node_{index:02d}", source_port_id="out",
                target_engineering_id=f"node_{index + 1:02d}", target_port_id="in",
            )
            for index in range(node_count - 1)
        ],
    )


def test_small_sheet_does_not_split() -> None:
    plan = plan_semantic_layout(adapt(load_diagram_spec(_chain(8).model_dump(mode="json"))))
    result = plan_sheet_pagination(plan)
    assert result.over_dense is False
    assert result.sheets == ()
    assert result.off_page_pairs == ()


def test_thirty_node_chain_splits_into_balanced_sheets_with_reciprocal_opc_pairs() -> None:
    plan = plan_semantic_layout(adapt(load_diagram_spec(_chain(30).model_dump(mode="json"))))
    result = plan_sheet_pagination(plan)
    assert result.over_dense is True
    assert result.reason_codes == ("NODE_COUNT_EXCEEDS_READABLE_THRESHOLD",)
    assert [sheet.sheet_id for sheet in result.sheets] == ["SHEET-01", "SHEET-02"]
    assert [len(sheet.node_ids) for sheet in result.sheets] == [15, 15]
    assert len(result.off_page_pairs) == 1
    pair = result.off_page_pairs[0]
    assert pair.connection_id == "edge_14"
    assert pair.source_sheet_id == "SHEET-01"
    assert pair.target_sheet_id == "SHEET-02"
    assert pair.out_id.endswith("-OUT")
    assert pair.in_id.endswith("-IN")
    assert plan_sheet_pagination(plan) == result


def test_density_thresholds_are_explicit() -> None:
    plan = plan_semantic_layout(adapt(load_diagram_spec(_chain(6).model_dump(mode="json"))))
    result = plan_sheet_pagination(plan, max_nodes=4, max_connections=4)
    assert result.over_dense is True
    assert set(result.reason_codes) == {
        "NODE_COUNT_EXCEEDS_READABLE_THRESHOLD",
        "CONNECTION_DENSITY_EXCEEDS_READABLE_THRESHOLD",
    }
    assert len(result.off_page_pairs) == 1
