from __future__ import annotations

from agentcad.device_phrases import SymbolCandidate
from agentcad.m7_diagram_spec import DiagramConnection, DiagramEntity, DiagramSpec, DiagramSystem
from agentcad.m7_requirement_ledger import (
    fallback_requirement_ledger,
    requirements_payload,
    with_port_ambiguities,
    with_requirement_ledger,
)
from agentcad.m7_text_planner import PlannedConnection, PlannedDiagram, PlannedEntity


def _entity(tag: str, *, engineering_id: str | None = None, symbol_key: str = "buffer_tank") -> DiagramEntity:
    return DiagramEntity(
        engineering_id=engineering_id or f"el_{tag.replace('-', '_')}",
        kind="equipment",
        system_id="S_main",
        tag=tag,
        name=tag,
        symbol_key=symbol_key,
    )


def _spec(*, entities=(), connections=()) -> DiagramSpec:
    return DiagramSpec(
        label="ledger",
        systems=[DiagramSystem(system_id="S_main", name="主工艺系统", order=0)],
        entities=list(entities),
        connections=list(connections),
    )


def _planned_entity(tag: str, *, source: str, resolved=True, catalog_gap=False) -> PlannedEntity:
    candidates = () if catalog_gap else (SymbolCandidate(key="buffer_tank", name="缓冲罐", category="容器", description=""),)
    return PlannedEntity(
        engineering_id=f"el_{tag.replace('-', '_')}",
        tag=tag,
        phrase="缓冲罐",
        candidates=candidates,
        chosen_symbol_key="buffer_tank" if resolved else "",
        source_clause=source,
        catalog_gap=catalog_gap,
    )


def test_fulfilled_entries_have_real_object_evidence_and_stable_ids() -> None:
    source = "添加一个缓冲罐 V-101，把 V-101 接到 P-101"
    connection = DiagramConnection(
        engineering_id="cn_1",
        source_engineering_id="el_V_101",
        target_engineering_id="el_P_101",
    )
    planned = PlannedDiagram(
        spec=_spec(entities=[_entity("V-101"), _entity("P-101")], connections=[connection]),
        entities=(_planned_entity("V-101", source="添加一个缓冲罐 V-101"),),
        connections=(
            PlannedConnection(
                engineering_id="cn_1",
                phrase="把 V-101 接到 P-101",
                endpoints=("el_V_101", "el_P_101"),
                candidates=(("el_V_101", "el_P_101"),),
                chosen=("el_V_101", "el_P_101"),
            ),
        ),
    )
    result = with_requirement_ledger(planned, source=source)
    rows = result.requirements
    assert [(row.kind, row.status) for row in rows] == [("add", "fulfilled"), ("connect", "fulfilled")]
    assert rows[0].object_ids == ["el_V_101"]
    assert rows[0].evidence["tag"] == "V-101"
    assert rows[1].object_ids == ["cn_1"]
    assert rows[1].evidence["source_engineering_id"] == "el_V_101"
    assert rows[1].evidence["target_engineering_id"] == "el_P_101"
    assert requirements_payload(rows) == requirements_payload(with_requirement_ledger(planned, source=source).requirements)
    assert [row.requirement_id for row in rows] == [row.requirement_id for row in with_requirement_ledger(planned, source=source).requirements]


def test_uncertain_and_catalog_gap_requirements_are_never_fulfilled() -> None:
    uncertain = PlannedDiagram(
        spec=_spec(),
        connections=(),
        entities=(_planned_entity("V-101", source="添加一个缓冲罐 V-101", resolved=False),),
    )
    row = with_requirement_ledger(uncertain, source="添加一个缓冲罐 V-101").requirements[0]
    assert row.status == "needs_confirmation"
    assert row.reason_code == "symbol_choice_unresolved"

    gap = PlannedDiagram(
        spec=_spec(),
        connections=(),
        entities=(_planned_entity("X-101", source="添加一个未知设备 X-101", resolved=False, catalog_gap=True),),
    )
    row = with_requirement_ledger(gap, source="添加一个未知设备 X-101").requirements[0]
    assert row.status == "rejected"
    assert row.reason_code == "catalog_gap"
    assert row.object_ids == ["el_X_101"]


def test_enumerated_devices_each_get_their_own_entry() -> None:
    source = "给 V-101 添加一台液位计 LIT-101、一台温度变送器 TT-101"
    planned = PlannedDiagram(
        spec=_spec(entities=[_entity("LIT-101"), _entity("TT-101")]),
        connections=(),
        entities=(
            _planned_entity("LIT-101", source="给 V-101 添加一台液位计 LIT-101"),
            _planned_entity("TT-101", source="给 V-101 添加一台温度变送器 TT-101"),
        ),
    )
    rows = with_requirement_ledger(planned, source=source).requirements
    assert len(rows) == 2
    assert [row.evidence["tag"] for row in rows] == ["LIT-101", "TT-101"]
    assert all(row.status == "fulfilled" for row in rows)


def test_remove_and_replace_use_base_to_final_object_evidence() -> None:
    base = _spec(entities=[_entity("V-101"), _entity("P-101")])
    final = _spec(entities=[_entity("V-101", symbol_key="control_valve")])
    planned = PlannedDiagram(spec=final, entities=(), connections=())
    rows = with_requirement_ledger(
        planned,
        source="删除 P-101，把 V-101 换成调节阀",
        base_spec=base,
    ).requirements
    by_kind = {row.kind: row for row in rows}
    assert by_kind["remove"].status == "fulfilled"
    assert by_kind["remove"].object_ids == ["el_P_101"]
    assert by_kind["remove"].evidence["removed"] is True
    assert by_kind["replace"].status == "fulfilled"
    assert by_kind["replace"].object_ids == ["el_V_101"]
    assert by_kind["replace"].evidence["before_symbol_key"] == "buffer_tank"
    assert by_kind["replace"].evidence["after_symbol_key"] == "control_valve"

    blocked = with_requirement_ledger(
        PlannedDiagram(spec=base, entities=(), connections=()),
        source="删除 P-101",
        base_spec=base,
    ).requirements[0]
    assert blocked.status == "rejected"
    assert blocked.reason_code == "delete_blocked"

    missing = with_requirement_ledger(
        PlannedDiagram(spec=base, entities=(), connections=()),
        source="删除 P-999",
        base_spec=base,
    ).requirements[0]
    assert missing.status == "undelivered"
    assert missing.reason_code == "tag_not_found"


def test_receipts_keep_their_stable_reason_and_candidates() -> None:
    planned = PlannedDiagram(
        spec=_spec(),
        entities=(),
        connections=(),
        attachment_gaps=({
            "code": "instrument_attachment_ambiguity",
            "reason": "no_governed_tap_port",
            "instrument_tag": "LT-101",
            "host_tag": "V-101",
            "candidates": [],
        },),
    )
    with_attachment = with_requirement_ledger(planned, source="给 V-101 添加液位计 LT-101")
    attachment = with_attachment.requirements[0]
    assert attachment.status == "needs_confirmation"
    assert attachment.reason_code == "instrument_attachment_ambiguity"
    assert attachment.evidence["reason"] == "no_governed_tap_port"
    assert attachment.object_ids == []
    assert attachment.evidence["instrument_tag"] == "LT-101"
    assert attachment.evidence["host_tag"] == "V-101"

    with_port = with_port_ambiguities(
        with_attachment.requirements,
        [{
            "code": "port_ambiguity",
            "reason": "missing_selector",
            "source_requirement": "把 V-101 接到 P-101",
            "role": "source",
            "element_tag": "V-101",
            "connection_id": "cn_1",
            "element_id": "el_V_101",
            "candidates": [{"port_id": "out"}, {"port_id": "bottom"}],
        }],
    )
    port = with_port[-1]
    assert port.status == "needs_confirmation"
    assert port.reason_code == "port_ambiguity"
    assert port.object_ids == ["cn_1", "el_V_101"]
    assert port.evidence["candidates"] == ["out", "bottom"]
    assert port.evidence["reason"] == "missing_selector"


def test_early_failure_still_receipts_every_input_clause() -> None:
    rows = fallback_requirement_ledger(
        "删除 V-101 和 P-101 的连接，说明一下画布",
        status="rejected",
        reason_code="typesafe_spec_no_device",
    )
    assert len(rows) == 2
    assert all(row.status == "rejected" for row in rows)
    assert all(row.reason_code == "typesafe_spec_no_device" for row in rows)
    assert [row.source_requirement for row in rows] == [
        "删除 V-101 和 P-101 的连接",
        "说明一下画布",
    ]


def test_duplicate_add_is_not_fulfilled_by_the_existing_base_object() -> None:
    source = "再添加一个缓冲罐 V-101"
    base = _spec(entities=[_entity("V-101")])
    planned = PlannedDiagram(
        spec=base,
        entities=(_planned_entity("V-101", source=source),),
        connections=(),
    )
    result = with_requirement_ledger(planned, source=source, base_spec=base)
    (row,) = result.requirements
    assert row.status == "rejected"
    assert row.reason_code == "duplicate_tag"
    assert row.object_ids == ["el_V_101"]
    assert row.evidence["delivered"] is False
    assert result.completeness == "partial"


def test_an_identical_replacement_is_partial_instead_of_a_false_complete() -> None:
    base = _spec(entities=[_entity("V-101")])
    result = with_requirement_ledger(
        PlannedDiagram(spec=base, entities=(), connections=()),
        source="把 V-101 换成缓冲罐",
        base_spec=base,
    )
    (row,) = result.requirements
    assert row.status == "rejected"
    assert row.reason_code == "replacement_not_applied"
    assert result.completeness == "partial"


def test_successful_attachment_has_real_host_instrument_and_tap_evidence() -> None:
    from agentcad.symbols import SymbolRegistry

    source = "给 V-101 添加一台温度变送器 TT-101"
    instrument = DiagramEntity(
        engineering_id="el_TT_101",
        kind="instrument",
        system_id="S_main",
        tag="TT-101",
        name="温度变送器",
        symbol_key="temperature_transmitter",
        host_engineering_id="el_V_101",
    )
    planned = PlannedDiagram(
        spec=_spec(entities=[_entity("V-101"), instrument]),
        entities=(PlannedEntity(
            engineering_id="el_TT_101",
            tag="TT-101",
            phrase="温度变送器",
            candidates=(),
            chosen_symbol_key="temperature_transmitter",
            source_clause=source,
            host_tag="V-101",
        ),),
        connections=(),
    )
    result = with_requirement_ledger(planned, source=source, symbols=SymbolRegistry())
    attachment = next(row for row in result.requirements if row.kind == "attachment")
    assert attachment.status == "fulfilled"
    assert attachment.reason_code == "attached"
    assert attachment.object_ids == ["el_TT_101", "el_V_101"]
    assert attachment.evidence["instrument_tag"] == "TT-101"
    assert attachment.evidence["host_tag"] == "V-101"
    assert attachment.evidence["host_port_id"] == "tap_pt"
    assert attachment.evidence["instrument_port_id"] == "process"
    assert attachment.evidence["attached"] is True


def test_missing_attachment_host_gets_its_own_undelivered_row() -> None:
    source = "给 V-999 添加一台温度变送器 TT-101"
    instrument = DiagramEntity(
        engineering_id="el_TT_101",
        kind="instrument",
        system_id="S_main",
        tag="TT-101",
        name="温度变送器",
        symbol_key="temperature_transmitter",
    )
    planned = PlannedDiagram(
        spec=_spec(entities=[instrument]),
        entities=(PlannedEntity(
            engineering_id="el_TT_101",
            tag="TT-101",
            phrase="温度变送器",
            candidates=(),
            chosen_symbol_key="temperature_transmitter",
            source_clause=source,
            host_tag="V-999",
        ),),
        connections=(),
    )
    result = with_requirement_ledger(planned, source=source)
    attachment = next(row for row in result.requirements if row.kind == "attachment")
    assert attachment.status == "undelivered"
    assert attachment.reason_code == "attachment_host_not_declared"
    assert attachment.object_ids == ["el_TT_101"]
    assert attachment.evidence["host_tag"] == "V-999"
    assert attachment.evidence["attached"] is False
    assert result.completeness == "partial"


def test_port_bindings_refresh_evidence_without_changing_the_semantic_spec() -> None:
    from types import SimpleNamespace

    from agentcad.m7_endpoint_binding import ResolvedEndpointBinding
    from agentcad.m7_requirement_ledger import with_port_bindings

    source = "把 V-101 接到 P-101"
    connection = DiagramConnection(
        engineering_id="cn_1",
        source_engineering_id="el_V_101",
        target_engineering_id="el_P_101",
    )
    planned = PlannedDiagram(
        spec=_spec(entities=[_entity("V-101"), _entity("P-101")], connections=[connection]),
        entities=(),
        connections=(PlannedConnection(
            engineering_id="cn_1",
            phrase=source,
            endpoints=("el_V_101", "el_P_101"),
            candidates=(("el_V_101", "el_P_101"),),
            chosen=("el_V_101", "el_P_101"),
        ),),
    )
    planned = with_requirement_ledger(planned, source=source)
    finalized = SimpleNamespace(endpoint_bindings=[
        ResolvedEndpointBinding(
            connection_id="cn_1", role="source", node_id="el_V_101",
            symbol_key="buffer_tank", port_id="out", direction="out",
            medium="process", resolution="selected",
        ),
        ResolvedEndpointBinding(
            connection_id="cn_1", role="target", node_id="el_P_101",
            symbol_key="fuel_salt_pump", port_id="in", direction="in",
            medium="process", resolution="inferred_unique",
        ),
    ])
    result = with_port_bindings(planned, finalized)
    (row,) = result.requirements
    assert row.evidence["source_port_id"] == "out"
    assert row.evidence["target_port_id"] == "in"
    assert row.evidence["source_port_resolution"] == "selected"
    assert row.evidence["target_port_resolution"] == "inferred_unique"
    assert result.spec == planned.spec


def test_fallback_expands_enumerated_and_embedded_requirements_without_model_calls() -> None:
    enumerated = fallback_requirement_ledger(
        "给 V-101 添加一台液位计 LIT-101、一台温度变送器 TT-101",
        status="rejected",
        reason_code="provider_failed",
    )
    assert [row.kind for row in enumerated] == ["add", "add"]
    assert [row.evidence["tag"] for row in enumerated] == ["LIT-101", "TT-101"]
    assert len({row.source_requirement for row in enumerated}) == 2

    embedded = fallback_requirement_ledger(
        "把 V-101 接到一个缓冲罐 V-102",
        status="rejected",
        reason_code="provider_failed",
    )
    assert [row.kind for row in embedded] == ["add", "connect"]
    assert embedded[0].evidence == {"embedded": True, "tag": "V-102"}
    assert all(row.object_ids == [] for row in embedded)

    repeated = fallback_requirement_ledger(
        "说明画布，说明画布", status="rejected", reason_code="provider_failed"
    )
    assert len({row.requirement_id for row in repeated}) == 2


def test_required_loop_reconciles_the_ordered_return_edge() -> None:
    from test_m7_diagram_adapter import fixture_a_payload

    from agentcad.m7_diagram_spec import load_diagram_spec

    payload = fixture_a_payload()
    broken = with_requirement_ledger(
        PlannedDiagram(spec=load_diagram_spec(payload), entities=(), connections=()),
        source="",
    )
    (broken_row,) = broken.requirements
    assert broken_row.kind == "loop"
    assert broken_row.status == "undelivered"
    assert broken_row.reason_code == "loop_not_closed"
    assert broken_row.object_ids == ["loop_cover_gas", "cn_1", "cn_2"]
    assert broken_row.evidence["required_edges"] == [
        {"source_engineering_id": "el_ar_tank", "target_engineering_id": "el_purifier"},
        {"source_engineering_id": "el_purifier", "target_engineering_id": "el_recycle"},
        {"source_engineering_id": "el_recycle", "target_engineering_id": "el_ar_tank"},
    ]
    assert broken_row.evidence["missing_edges"] == [
        {"source_engineering_id": "el_recycle", "target_engineering_id": "el_ar_tank"}
    ]
    assert broken.completeness == "partial"

    payload["connections"].append(
        {
            "engineering_id": "cn_4",
            "source_engineering_id": "el_recycle",
            "target_engineering_id": "el_ar_tank",
            "source_port_id": "out",
            "target_port_id": "in",
            "medium": "argon",
        }
    )
    closed = with_requirement_ledger(
        PlannedDiagram(spec=load_diagram_spec(payload), entities=(), connections=()),
        source="",
    )
    (closed_row,) = closed.requirements
    assert closed_row.status == "fulfilled"
    assert closed_row.reason_code == "loop_closed"
    assert closed_row.object_ids == ["loop_cover_gas", "cn_1", "cn_2", "cn_4"]
    assert closed_row.evidence["connection_ids"] == ["cn_1", "cn_2", "cn_4"]
    assert closed_row.evidence["missing_edges"] == []
    assert closed.completeness == "complete"


def test_closed_loop_receipt_survives_a_real_second_sentence_edit() -> None:
    from test_m7_diagram_adapter import fixture_a_payload
    from test_m7_text_edit import _config, _editor, _Recorder

    from agentcad.m7_diagram_spec import load_diagram_spec

    payload = fixture_a_payload()
    payload["connections"].append(
        {
            "engineering_id": "cn_4",
            "source_engineering_id": "el_recycle",
            "target_engineering_id": "el_ar_tank",
            "source_port_id": "out",
            "target_port_id": "in",
            "medium": "argon",
        }
    )
    base = load_diagram_spec(payload)

    planned = _editor(_Recorder()).plan_edit(
        "再添加一个缓冲罐 V-102",
        base_spec=base,
        typesafe_config=_config(),
    )

    loop = next(row for row in planned.requirements if row.kind == "loop")
    assert loop.status == "fulfilled"
    assert loop.reason_code == "loop_closed"
    assert loop.object_ids == ["loop_cover_gas", "cn_1", "cn_2", "cn_4"]
    assert planned.spec.required_loops == base.required_loops
    assert planned.completeness == "complete"
    assert any(row.kind == "add" and row.status == "fulfilled" for row in planned.requirements)


def _utility_spec(connections) -> DiagramSpec:
    return _spec(
        entities=[
            _entity("E-101", symbol_key="condenser"),
            _entity("AIR-IN", symbol_key="off_page_connector_in"),
            _entity("AIR-OUT", symbol_key="off_page_connector_out"),
        ],
        connections=connections,
    )


def _utility_connections() -> list[DiagramConnection]:
    return [
        DiagramConnection(
            engineering_id="cn_air_in",
            source_engineering_id="el_AIR_IN",
            target_engineering_id="el_E_101",
            source_port_id="process",
            target_port_id="utility_in",
            medium="cooling_air",
        ),
        DiagramConnection(
            engineering_id="cn_air_out",
            source_engineering_id="el_E_101",
            target_engineering_id="el_AIR_OUT",
            source_port_id="utility_out",
            target_port_id="process",
            medium="cooling_air",
        ),
    ]


def test_paired_utility_ports_reconcile_real_medium_and_boundaries() -> None:
    from agentcad.symbols import SymbolRegistry

    complete = with_requirement_ledger(
        PlannedDiagram(spec=_utility_spec(_utility_connections()), entities=(), connections=()),
        source="",
        symbols=SymbolRegistry(),
    )
    (row,) = complete.requirements
    assert row.kind == "utility"
    assert row.status == "fulfilled"
    assert row.reason_code == "utility_connected"
    assert row.object_ids == ["el_E_101", "cn_air_in", "cn_air_out"]
    assert row.evidence["required_port_ids"] == ["utility_in", "utility_out"]
    assert row.evidence["connected_port_ids"] == ["utility_in", "utility_out"]
    assert row.evidence["missing_port_ids"] == []
    assert row.evidence["invalid_connection_ids"] == []
    assert row.evidence["medium_missing_connection_ids"] == []
    assert row.evidence["mediums"] == ["cooling_air"]
    assert row.evidence["boundary_ids"] == ["el_AIR_IN", "el_AIR_OUT"]
    assert complete.completeness == "complete"

    incomplete = with_requirement_ledger(
        PlannedDiagram(spec=_utility_spec(_utility_connections()[:1]), entities=(), connections=()),
        source="",
        symbols=SymbolRegistry(),
    )
    (missing,) = incomplete.requirements
    assert missing.status == "undelivered"
    assert missing.reason_code == "utility_incomplete"
    assert missing.object_ids == ["el_E_101", "cn_air_in"]
    assert missing.evidence["connected_port_ids"] == ["utility_in"]
    assert missing.evidence["missing_port_ids"] == ["utility_out"]
    assert incomplete.completeness == "partial"


def test_utility_rejects_wrong_boundary_and_missing_or_process_medium() -> None:
    from agentcad.symbols import SymbolRegistry

    wrong_boundary_connections = _utility_connections()
    wrong_boundary_connections[1].target_engineering_id = "el_AIR_IN"
    wrong_boundary = with_requirement_ledger(
        PlannedDiagram(spec=_utility_spec(wrong_boundary_connections), entities=(), connections=()),
        source="",
        symbols=SymbolRegistry(),
    )
    (boundary_row,) = wrong_boundary.requirements
    assert boundary_row.status == "undelivered"
    assert boundary_row.reason_code == "utility_boundary_invalid"
    assert boundary_row.evidence["invalid_connection_ids"] == ["cn_air_out"]
    assert boundary_row.evidence["boundary_errors"] == [
        {
            "connection_id": "cn_air_out",
            "port_id": "utility_out",
            "expected_role": "source",
            "actual_role": "source",
            "expected_boundary": "off_page_connector_out",
            "actual_boundary": "off_page_connector_in",
        }
    ]
    assert wrong_boundary.completeness == "partial"

    missing_medium_connections = _utility_connections()
    missing_medium_connections[0].medium = ""
    missing_medium = with_requirement_ledger(
        PlannedDiagram(spec=_utility_spec(missing_medium_connections), entities=(), connections=()),
        source="",
        symbols=SymbolRegistry(),
    )
    (medium_row,) = missing_medium.requirements
    assert medium_row.reason_code == "utility_medium_missing"
    assert medium_row.evidence["medium_missing_connection_ids"] == ["cn_air_in"]
    assert medium_row.evidence["missing_port_ids"] == []
    assert missing_medium.completeness == "partial"

    process_medium_connections = _utility_connections()
    process_medium_connections[0].medium = "process"
    process_medium = with_requirement_ledger(
        PlannedDiagram(spec=_utility_spec(process_medium_connections), entities=(), connections=()),
        source="",
        symbols=SymbolRegistry(),
    )
    (process_row,) = process_medium.requirements
    assert process_row.reason_code == "utility_medium_invalid"
    assert process_row.evidence["invalid_medium_connection_ids"] == ["cn_air_in"]
    assert process_medium.completeness == "partial"


def test_utility_receipt_survives_a_real_second_sentence_edit() -> None:
    from test_m7_text_edit import _config, _editor, _Recorder

    base = _utility_spec(_utility_connections())
    planned = _editor(_Recorder()).plan_edit(
        "再添加一个缓冲罐 V-102",
        base_spec=base,
        typesafe_config=_config(),
    )

    utility = next(row for row in planned.requirements if row.kind == "utility")
    assert utility.status == "fulfilled"
    assert utility.reason_code == "utility_connected"
    assert utility.object_ids == ["el_E_101", "cn_air_in", "cn_air_out"]
    assert utility.evidence["mediums"] == ["cooling_air"]
    assert utility.evidence["boundary_ids"] == ["el_AIR_IN", "el_AIR_OUT"]
    assert planned.completeness == "complete"
    assert len(planned.spec.entities) == len(base.entities) + 1
