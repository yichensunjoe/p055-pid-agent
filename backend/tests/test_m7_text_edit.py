"""The second sentence edits the stored spec: additions, removals, and the full ledger.

What is proved here is the edit semantics -- the surface behaviour lives in
``test_text_edit_surface.py`` and the redraw boundary in ``test_m7_redraw.py``. The
discipline is the planner's: code reads the sentence, judgments only choose among
candidates, removals are data (a named tag is looked up, never guessed), and the output
is always the complete spec N+1 with every edit clause delivered or receipted.
"""

from __future__ import annotations

from agentcad.device_phrases import split_clauses
from agentcad.m7_diagram_spec import DiagramConnection, DiagramEntity, DiagramSpec, DiagramSystem
from agentcad.m7_text_edit import TypesafeSpecEditor
from agentcad.m7_text_planner import TypesafeDiagramSpecPlanner
from agentcad.symbols import SymbolRegistry
from agentcad.typesafe import TypesafeClient, TypesafeConfig

REGISTRY = SymbolRegistry()

BASE = DiagramSpec(
    label="base",
    systems=[DiagramSystem(system_id="S_main", name="主工艺系统", order=0)],
    entities=[
        DiagramEntity(
            engineering_id="el_V_101",
            kind="equipment",
            system_id="S_main",
            tag="V-101",
            name="缓冲罐",
            equipment_class="vessel",
            symbol_key="buffer_tank",
        ),
        DiagramEntity(
            engineering_id="el_P_101",
            kind="equipment",
            system_id="S_main",
            tag="P-101",
            name="燃料盐泵",
            equipment_class="pump",
            symbol_key="fuel_salt_pump",
        ),
    ],
    connections=[
        DiagramConnection(
            engineering_id="cn_1",
            source_engineering_id="el_V_101",
            target_engineering_id="el_P_101",
            medium="",
            tag="",
        )
    ],
)


class _Recorder:
    def __init__(self, answers: dict | None = None) -> None:
        self.answers = answers or {}
        self.payloads: list[dict] = []

    def __call__(self, config: TypesafeConfig, payload: dict) -> dict:
        self.payloads.append(payload)
        answered = {}
        for question, definition in payload["questions"].items():
            answered[question] = self.answers.get(
                question, {"choice": sorted(definition["criteria"])[0], "confidence": 0.9}
            )
        return {"model": "jev-latest", "usage": {"in": 1, "out": 1}, "answers": answered}


def _editor(recorder: _Recorder) -> TypesafeSpecEditor:
    return TypesafeSpecEditor(
        REGISTRY, client_factory=lambda config: TypesafeClient(config, transport=recorder)
    )


def _editor_without_tt(recorder: _Recorder) -> TypesafeSpecEditor:
    """The TT-less catalogue: with temperature_transmitter or the four generic GB instrument
    frames visible, the generic 仪表 trigger resolves through them and the gap ledger this
    test pins stops triggering. The test exercises the gap LEDGER, so it pins the pre-unhide
    catalogue shape via _RegistryWithoutTT's five-key filter."""

    from test_m7_text_planner import _RegistryWithoutTT

    return TypesafeSpecEditor(
        _RegistryWithoutTT(REGISTRY),
        client_factory=lambda config: TypesafeClient(config, transport=recorder),
    )


def _config() -> TypesafeConfig:
    return TypesafeConfig(api_key="test-key")


def test_adding_a_device_appends_to_the_base_and_keeps_everything_it_had() -> None:
    plan = _editor(_Recorder()).plan_edit(
        "再添加一个缓冲罐 V-102", base_spec=BASE, typesafe_config=_config()
    )
    assert plan.completeness == "complete"
    assert plan.spec.problems() == []
    assert [entity.tag for entity in plan.spec.entities] == ["V-101", "P-101", "V-102"]
    assert len(plan.spec.connections) == 1
    assert plan.undelivered == ()


def test_a_new_device_may_connect_to_one_that_already_exists() -> None:
    plan = _editor(_Recorder()).plan_edit(
        "再添加一个缓冲罐 V-102，把 V-102 接到 V-101",
        base_spec=BASE,
        typesafe_config=_config(),
    )
    assert plan.completeness == "complete"
    pairs = {(c.source_engineering_id, c.target_engineering_id) for c in plan.spec.connections}
    assert ("el_V_102", "el_V_101") in pairs
    assert ("el_V_101", "el_P_101") in pairs


def test_removing_a_device_drops_its_connections_as_a_named_consequence() -> None:
    plan = _editor(_Recorder()).plan_edit(
        "删除 P-101", base_spec=BASE, typesafe_config=_config()
    )
    assert plan.completeness == "complete"
    assert [entity.tag for entity in plan.spec.entities] == ["V-101"]
    assert plan.spec.connections == []
    # the dropped connection is a consequence of the removal, named in the notes --
    # not an undelivered clause
    assert plan.undelivered == ()
    assert any("cn_1" in note for note in plan.notes)
    removal = next(row for row in plan.requirements if row.kind == "remove")
    assert removal.status == "fulfilled"
    assert removal.object_ids == ["el_P_101"]
    assert removal.evidence["removed"] is True


def test_removing_a_tag_that_is_not_there_is_receipted_not_guessed() -> None:
    plan = _editor(_Recorder()).plan_edit(
        "删除 P-999", base_spec=BASE, typesafe_config=_config()
    )
    assert plan.completeness == "partial"
    assert any("P-999" in item for item in plan.undelivered)
    assert [entity.tag for entity in plan.spec.entities] == ["V-101", "P-101"]


def test_adding_a_duplicate_tag_is_receipted_and_not_merged() -> None:
    plan = _editor(_Recorder()).plan_edit(
        "再添加一个缓冲罐 V-101", base_spec=BASE, typesafe_config=_config()
    )
    assert plan.completeness == "partial"
    assert [entity.tag for entity in plan.spec.entities].count("V-101") == 1
    assert any("已有这个位号" in item for item in plan.undelivered)
    (addition,) = plan.requirements
    assert addition.status == "rejected"
    assert addition.reason_code == "duplicate_tag"
    assert addition.evidence["delivered"] is False


def test_an_edit_connection_naming_an_unknown_tag_is_not_substituted() -> None:
    plan = _editor(_Recorder()).plan_edit(
        "把 V-101 接到 P-999", base_spec=BASE, typesafe_config=_config()
    )
    assert plan.completeness == "partial"
    assert plan.unknown_tags == ("P-999",)
    assert len(plan.spec.connections) == 1  # only the base connection survives
    assert any("把 V-101 接到 P-999" in item for item in plan.undelivered)


def test_every_edit_clause_is_delivered_or_receipted() -> None:
    recorder = _Recorder()
    plan = _editor_without_tt(recorder).plan_edit(
        "添加一个仪表 FV-101，顺便把布局说清楚", base_spec=BASE, typesafe_config=_config()
    )
    assert plan.completeness == "partial"
    assert any("FV-101" in item for item in plan.undelivered)  # catalogue gap
    assert len(plan.catalog_gaps) == 1
    assert any("说清楚" in item or "布局" in item for item in plan.undelivered)
    # the untouched base is still whole
    assert {entity.tag for entity in plan.spec.entities} == {"V-101", "P-101"}


def test_remove_clauses_are_classified_by_code_not_by_a_judgment() -> None:
    assert [c.kind for c in split_clauses("添加一个塔 T-1，删除 T-1，把 T-1 接到 T-2")] == [
        "add",
        "remove",
        "connect",
    ]
    recorder = _Recorder()
    _editor(recorder).plan_edit("删除 P-101", base_spec=BASE, typesafe_config=_config())
    assert recorder.payloads == [], "a removal names data; no judgment is needed"


def test_the_editor_is_a_planner_with_the_same_no_geometry_boundary() -> None:
    import pathlib

    import agentcad.m7_text_edit as module

    source = pathlib.Path(module.__file__).read_text(encoding="utf-8")
    for forbidden in ("auto_layout_semantic", "m7_layout_contract", "agent_semantic_models"):
        assert forbidden not in source
    assert issubclass(TypesafeSpecEditor, TypesafeDiagramSpecPlanner)


def test_connection_id_remap_carries_port_selectors_with_the_connection() -> None:
    """Q2R1: base cn_1 + an edit declaring two connections -> final cn_2/cn_3.

    The merged spec remints connection ids to avoid the base's cn_1; the port-selector
    map is keyed by the planner's connection ids, so a remap that loses the correspondence
    hands the first new connection the second connection's selectors (observed on DEV-6:
    the tower-side requirement carried the condenser's 「工艺出口」 selector).
    """

    base = DiagramSpec(
        label="base",
        systems=[DiagramSystem(system_id="S_main", name="主工艺系统", order=0)],
        entities=[
            DiagramEntity(
                engineering_id="el_P_101",
                kind="equipment",
                system_id="S_main",
                tag="P-101",
                name="进料泵",
                equipment_class="pump",
                symbol_key="centrifugal_pump",
            ),
            DiagramEntity(
                engineering_id="el_T_101",
                kind="equipment",
                system_id="S_main",
                tag="T-101",
                name="精馏塔",
                equipment_class="column",
                symbol_key="fractionation_column",
            ),
        ],
        connections=[
            DiagramConnection(
                engineering_id="cn_1",
                source_engineering_id="el_P_101",
                target_engineering_id="el_T_101",
                medium="",
                tag="",
            )
        ],
    )
    plan = _editor(_Recorder()).plan_edit(
        "添加一个冷凝器 E-101，把 T-101 的塔顶气相出口接到 E-101 的工艺入口，"
        "把 E-101 的工艺出口接到 T-101 的回流入口",
        base_spec=base,
        typesafe_config=_config(),
    )

    spec_ids = {c.engineering_id for c in plan.spec.connections}
    assert "cn_1" in spec_ids  # the base connection keeps its id
    new_spec = [c for c in plan.spec.connections if c.engineering_id != "cn_1"]
    assert [c.engineering_id for c in new_spec] == ["cn_2", "cn_3"]

    # The planned (delta) connections must carry the remapped ids, so the selector map
    # keys line up with the spec the binder reads.
    planned_by_endpoints = {c.chosen: c for c in plan.connections if c.chosen is not None}
    assert {c.engineering_id for c in planned_by_endpoints.values()} == {"cn_2", "cn_3"}
    assert all(c.engineering_id in spec_ids for c in planned_by_endpoints.values())

    overhead_to_condenser = planned_by_endpoints[("el_T_101", "el_E_101")]
    assert "塔顶" in overhead_to_condenser.source_port_selector
    assert "工艺入" in overhead_to_condenser.target_port_selector
    reflux_loop = planned_by_endpoints[("el_E_101", "el_T_101")]
    assert "工艺出" in reflux_loop.source_port_selector
    assert "回流" in reflux_loop.target_port_selector


def test_condenser_names_its_own_symbol_through_a_precise_hint() -> None:
    """Q2-2(a): 「冷凝器」must narrow to the condenser symbol, never the open catalogue."""

    plan = _editor(_Recorder()).plan_edit(
        "添加一个冷凝器 E-101", base_spec=BASE, typesafe_config=_config()
    )
    condenser = next(entity for entity in plan.spec.entities if entity.tag == "E-101")
    assert condenser.symbol_key == "condenser"
    assert plan.completeness == "complete"


def test_dev6_edit_binds_condenser_process_ports_through_selectors() -> None:
    """Q2-2(a) acceptance on the DEV-6 shape: condenser chosen, selectors attached, and
    the Q2R1 connection-id/selector alignment must not regress."""

    base = DiagramSpec(
        label="base",
        systems=[DiagramSystem(system_id="S_main", name="主工艺系统", order=0)],
        entities=[
            DiagramEntity(
                engineering_id="el_P_101",
                kind="equipment",
                system_id="S_main",
                tag="P-101",
                name="进料泵",
                equipment_class="pump",
                symbol_key="centrifugal_pump",
            ),
            DiagramEntity(
                engineering_id="el_T_101",
                kind="equipment",
                system_id="S_main",
                tag="T-101",
                name="精馏塔",
                equipment_class="column",
                symbol_key="fractionation_column",
            ),
        ],
        connections=[
            DiagramConnection(
                engineering_id="cn_1",
                source_engineering_id="el_P_101",
                target_engineering_id="el_T_101",
                medium="",
                tag="",
            )
        ],
    )
    plan = _editor(_Recorder()).plan_edit(
        "添加一个冷凝器 E-101，把 T-101 的塔顶气相出口接到 E-101 的工艺入口，"
        "把 E-101 的工艺出口接到 T-101 的回流入口",
        base_spec=base,
        typesafe_config=_config(),
    )

    condenser = next(entity for entity in plan.spec.entities if entity.tag == "E-101")
    assert condenser.symbol_key == "condenser"  # never a generic in/top-port symbol
    planned_by_endpoints = {c.chosen: c for c in plan.connections if c.chosen is not None}
    assert planned_by_endpoints[("el_T_101", "el_E_101")].target_port_selector == "工艺入口"
    assert planned_by_endpoints[("el_E_101", "el_T_101")].source_port_selector == "工艺出口"
    assert {c.engineering_id for c in planned_by_endpoints.values()} == {"cn_2", "cn_3"}


def _dev6_base() -> DiagramSpec:
    return DiagramSpec(
        label="base",
        systems=[DiagramSystem(system_id="S_main", name="主工艺系统", order=0)],
        entities=[
            DiagramEntity(
                engineering_id="el_P_101",
                kind="equipment",
                system_id="S_main",
                tag="P-101",
                name="进料泵",
                equipment_class="pump",
                symbol_key="centrifugal_pump",
            ),
            DiagramEntity(
                engineering_id="el_T_101",
                kind="equipment",
                system_id="S_main",
                tag="T-101",
                name="精馏塔",
                equipment_class="column",
                symbol_key="fractionation_column",
            ),
            DiagramEntity(
                engineering_id="el_E_101",
                kind="equipment",
                system_id="S_main",
                tag="E-101",
                name="冷凝器",
                equipment_class="heat_exchanger",
                symbol_key="condenser",
            ),
        ],
        connections=[
            DiagramConnection(
                engineering_id="cn_1",
                source_engineering_id="el_P_101",
                target_engineering_id="el_T_101",
                medium="",
                tag="",
            ),
            DiagramConnection(
                engineering_id="cn_2",
                source_engineering_id="el_T_101",
                target_engineering_id="el_E_101",
                medium="",
                tag="",
            ),
            DiagramConnection(
                engineering_id="cn_3",
                source_engineering_id="el_E_101",
                target_engineering_id="el_T_101",
                medium="",
                tag="",
            ),
        ],
    )


def test_embedded_target_device_declaration_is_registered_with_verbatim_source() -> None:
    """Q2R2 acceptance (DEV-6 s3): 「接到一个缓冲罐 V-102」 declares V-102 inline.

    The ledger gains the entity AND keeps the connection; the entity's source_clause is
    the user's full original sentence, never a synthetic add sentence.
    """

    answers = {"el_V_102": {"choice": "buffer_tank", "confidence": 0.9}}
    plan = _editor(_Recorder(answers)).plan_edit(
        "把 T-101 的侧线采出口接到一个缓冲罐 V-102",
        base_spec=_dev6_base(),
        typesafe_config=_config(),
    )

    assert plan.completeness == "complete"
    v102 = next(entity for entity in plan.spec.entities if entity.tag == "V-102")
    assert v102.symbol_key == "buffer_tank"
    planned = next(entity for entity in plan.entities if entity.tag == "V-102")
    assert planned.source_clause == "把 T-101 的侧线采出口接到一个缓冲罐 V-102"
    pairs = {(c.source_engineering_id, c.target_engineering_id) for c in plan.spec.connections}
    assert ("el_T_101", "el_V_102") in pairs
    connection = next(
        c for c in plan.connections if c.chosen == ("el_T_101", "el_V_102")
    )
    assert "侧线" in connection.source_port_selector


def test_embedded_declaration_refusals_are_shape_tested() -> None:
    """The narrow grammar refuses at the shape gate, before any planner work: no measure
    word, no tag, a colliding tag, a second measure word, or no catalogue hint -- none of
    these mints an entity."""

    from agentcad.device_phrases import Clause, embedded_device_declaration

    def refuse(text, existing=("V-101",)):
        assert (
            embedded_device_declaration(
                Clause(text=text, kind="connect"), existing_tags=frozenset(existing)
            )
            is None
        )

    refuse("把 T-101 的侧线采出口接到 V-102")                    # no measure word + unknown tag
    refuse("把 T-101 的侧线采出口接到一个缓冲罐")                # measure word, no tag
    refuse("把 T-101 的侧线采出口接到一个塔 T-101", existing=("T-101",))  # tag already declared
    refuse("把 T-101 的侧线采出口接到一个缓冲罐 V-102 V-103")    # two tags in the segment
    refuse("把 T-101 的侧线采出口接到一个缓冲罐 V-102", existing=("V-102",))
    # no catalogue hint: the phrase names no kind, so nothing may be minted
    refuse("把 T-101 的侧线采出口接到一个软水器 V-102")

    hit = embedded_device_declaration(
        Clause(text="把 T-101 的侧线采出口接到一个缓冲罐 V-102", kind="connect"),
        existing_tags=frozenset(),
    )
    assert hit == ("V-102", "缓冲罐")


def test_edit_connection_judgment_labels_resolve_across_base_entities() -> None:
    """Q2R2.1: an ambiguous edit connection joining a base device must not KeyError.

    The judgment still targets only the sentence's delta entities; base entities are
    label-only for the connection criteria.
    """

    base = _dev6_base()  # carries el_T_101 among its base entities
    recorder = _Recorder()
    plan = _editor(recorder).plan_edit(
        "添加一个缓冲罐",  # no tag: the connection below becomes a wildcard judgment
        base_spec=base,
        typesafe_config=_config(),
    )
    # The no-tag sentence above exercises the entity path only; the wildcard connection
    # case is what used to crash, so drive it directly:
    plan = _editor(recorder).plan_edit(
        "把 T-101 的侧线采出口接到塔",  # one known end (base T-101) + untagged new device
        base_spec=base,
        typesafe_config=_config(),
    )
    assert plan.completeness in {"partial", "complete"}
    questioned = [key for payload in recorder.payloads for key in payload["questions"]]
    assert not any(key == "el_T_101" for key in questioned)  # no question for a base entity


def _hosted_base() -> DiagramSpec:
    """A base spec whose V-101 hosts an attached instrument (Q2R3-A relation)."""

    base = _dev6_base()  # el_T_101 stands in as the host
    instrument = DiagramEntity(
        engineering_id="el_TT_101",
        kind="instrument",
        system_id="S_main",
        tag="TT-101",
        name="温度变送器",
        equipment_class="instrument",
        symbol_key="temperature_transmitter",
        host_engineering_id="el_T_101",
    )
    return base.model_copy(update={"entities": [*base.entities, instrument]})


def test_host_with_attached_instruments_cannot_be_deleted() -> None:
    """Q2R3-B1 deletion guard: refuse + receipt; no cascade, no silent detach."""

    plan = _editor(_Recorder()).plan_edit(
        "删除 T-101", base_spec=_hosted_base(), typesafe_config=_config()
    )
    tags = {entity.tag for entity in plan.spec.entities}
    assert "T-101" in tags  # the host survives
    assert "TT-101" in tags  # the instrument survives unattached-to-nothing
    assert any("attachment_host_has_dependents" in item for item in plan.undelivered)
    tt = next(e for e in plan.spec.entities if e.tag == "TT-101")
    assert tt.host_engineering_id == "el_T_101"


def test_deleting_host_and_all_dependents_together_is_allowed() -> None:
    plan = _editor(_Recorder()).plan_edit(
        "删除 T-101，删除 TT-101",
        base_spec=_hosted_base(),
        typesafe_config=_config(),
    )
    tags = {entity.tag for entity in plan.spec.entities}
    assert "T-101" not in tags
    assert "TT-101" not in tags
    assert not any("attachment_host_has_dependents" in item for item in plan.undelivered)


# ---------------------------------------------------------------------------
# DI-1-D4 F-e: 「把 <TAG> 换成 …」 in-place replacement
# ---------------------------------------------------------------------------

_BASE_VALVE = DiagramSpec(
    label="base",
    systems=[DiagramSystem(system_id="S_main", name="主工艺系统", order=0)],
    entities=[
        DiagramEntity(
            engineering_id="el_V_101",
            kind="equipment",
            system_id="S_main",
            tag="V-101",
            name="缓冲罐",
            equipment_class="vessel",
            symbol_key="buffer_tank",
        ),
        DiagramEntity(
            engineering_id="el_XV_101",
            kind="equipment",
            system_id="S_main",
            tag="XV-101",
            name="闸阀",
            equipment_class="valve",
            symbol_key="gate_valve",
        ),
        DiagramEntity(
            engineering_id="el_P_101",
            kind="equipment",
            system_id="S_main",
            tag="P-101",
            name="离心泵",
            equipment_class="pump",
            symbol_key="centrifugal_pump",
        ),
    ],
    connections=[
        DiagramConnection(
            engineering_id="cn_1",
            source_engineering_id="el_V_101",
            target_engineering_id="el_XV_101",
            medium="",
            tag="",
        ),
        DiagramConnection(
            engineering_id="cn_2",
            source_engineering_id="el_XV_101",
            target_engineering_id="el_P_101",
            medium="",
            tag="",
        ),
    ],
)


def test_replace_clauses_are_classified_by_code() -> None:
    clauses = split_clauses("把 XV-101 换成一个控制阀")
    assert [clause.kind for clause in clauses] == ["replace"]


def test_replacing_a_valve_keeps_identity_tag_and_connections() -> None:
    """The tag is data, the new kind is a judgment among code-built valve candidates."""

    recorder = _Recorder({"el_XV_101": {"choice": "control_valve", "confidence": 0.95}})
    plan = _editor(recorder).plan_edit(
        "把 XV-101 换成一个控制阀", base_spec=_BASE_VALVE, typesafe_config=_config()
    )
    assert plan.completeness == "complete", plan.undelivered
    assert plan.spec.problems() == []
    by_id = {entity.engineering_id: entity for entity in plan.spec.entities}
    replaced = by_id["el_XV_101"]
    assert replaced.symbol_key == "control_valve"
    assert replaced.tag == "XV-101"  # identity survives the replacement
    assert [entity.tag for entity in plan.spec.entities] == ["V-101", "XV-101", "P-101"]
    pairs = {(c.source_engineering_id, c.target_engineering_id) for c in plan.spec.connections}
    assert ("el_V_101", "el_XV_101") in pairs
    assert ("el_XV_101", "el_P_101") in pairs
    # The judgment's criteria are valve symbols only -- never the whole catalogue.
    criteria = recorder.payloads[0]["questions"]["el_XV_101"]["criteria"]
    assert "control_valve" in criteria and "gate_valve" in criteria
    assert "centrifugal_pump" not in criteria
    # The decision record carries what the sentence actually said.
    assert any("XV-101" in note and "替换" in note for note in plan.notes)


def test_replacing_a_tag_that_is_not_there_is_receipted() -> None:
    plan = _editor(_Recorder()).plan_edit(
        "把 XV-999 换成一个控制阀", base_spec=_BASE_VALVE, typesafe_config=_config()
    )
    assert plan.completeness == "partial"
    assert any("XV-999" in item and "不在当前图纸" in item for item in plan.undelivered)
    by_id = {entity.engineering_id: entity for entity in plan.spec.entities}
    assert by_id["el_XV_101"].symbol_key == "gate_valve"  # untouched


def test_replace_and_rename_together_is_receipted_not_split() -> None:
    plan = _editor(_Recorder()).plan_edit(
        "把 XV-101 换成一个控制阀 FCV-101", base_spec=_BASE_VALVE, typesafe_config=_config()
    )
    assert plan.completeness == "partial"
    assert any("暂不支持替换并改名" in item for item in plan.undelivered)
    by_id = {entity.engineering_id: entity for entity in plan.spec.entities}
    assert by_id["el_XV_101"].symbol_key == "gate_valve"


def test_remove_connection_edit_is_receipted_and_preserves_the_original_connection() -> None:
    plan = _editor(_Recorder()).plan_edit(
        "删除 V-101 和 P-101 的连接", base_spec=BASE, typesafe_config=_config()
    )

    assert plan.completeness == "partial"
    assert plan.spec.model_dump(mode="json") == BASE.model_dump(mode="json")
    assert plan.connections == ()
    assert any("删除 V-101 和 P-101 的连接" in item for item in plan.undelivered)


def test_edit_connection_with_three_named_endpoints_is_not_truncated() -> None:
    base = BASE.model_copy(
        update={
            "entities": [
                *BASE.entities,
                DiagramEntity(
                    engineering_id="el_V_102",
                    kind="equipment",
                    system_id="S_main",
                    tag="V-102",
                    name="缓冲罐",
                    equipment_class="vessel",
                    symbol_key="buffer_tank",
                ),
            ]
        }
    )
    plan = _editor(_Recorder()).plan_edit(
        "把 P-101 接到 V-101 和 V-102", base_spec=base, typesafe_config=_config()
    )

    assert plan.unknown_tags == ()
    assert plan.completeness == "partial"
    assert plan.spec.model_dump(mode="json") == base.model_dump(mode="json")
    assert plan.connections[0].candidates == ()
    assert any("把 P-101 接到 V-101 和 V-102" in item for item in plan.undelivered)


def test_system_declaration_edit_consumes_the_create_ledger() -> None:
    plan = _editor(_Recorder()).plan_edit(
        "添加一个氮气系统", base_spec=BASE, typesafe_config=_config()
    )

    assert plan.completeness == "partial"
    assert plan.spec.model_dump(mode="json") == BASE.model_dump(mode="json")
    assert "E-01" not in {entity.tag for entity in plan.spec.entities}
    assert any(
        "氮气系统" in item and "系统声明暂不支持" in item for item in plan.skipped
    )


def test_identical_replacement_is_rejected_by_the_requirement_ledger() -> None:
    plan = _editor(_Recorder({"el_XV_101": {"choice": "gate_valve", "confidence": 0.95}})).plan_edit(
        "把 XV-101 换成一个闸阀",
        base_spec=_BASE_VALVE,
        typesafe_config=_config(),
    )
    (replacement,) = [row for row in plan.requirements if row.kind == "replace"]
    assert replacement.status == "rejected"
    assert replacement.reason_code == "replacement_not_applied"
    assert replacement.object_ids == ["el_XV_101"]
    assert plan.completeness == "partial"
    assert [
        (entity.engineering_id, entity.tag, entity.name, entity.symbol_key)
        for entity in plan.spec.entities
    ] == [
        (entity.engineering_id, entity.tag, entity.name, entity.symbol_key)
        for entity in _BASE_VALVE.entities
    ]
