"""One sentence, one specification -- and the sentence never becomes a coordinate.

Grouped by what each part promises: the sentence is read into candidates by code, the judgments only
choose among those candidates, an uncertain or unknown clause is reported rather than invented, and
the specification that comes out is one the deterministic chain can actually draw.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agentcad.auto_layout_semantic import STEP_5
from agentcad.device_phrases import candidate_symbols, split_clauses
from agentcad.m7_diagram_spec import load_diagram_spec, reject_geometry
from agentcad.m7_layout_materialization import (
    LABEL_ELEMENT_ROLE,
    materialize_canonical_layout,
)
from agentcad.m7_text_planner import (
    UNTAGGED_TAG_TEMPLATE,
    DiagramSpecPlanningError,
    TypesafeDiagramSpecPlanner,
)
from agentcad.symbols import SymbolRegistry
from agentcad.typesafe import TypesafeClient, TypesafeConfig

REGISTRY = SymbolRegistry()

SENTENCE = "添加一个缓冲罐 V-101，添加一台燃料盐泵 P-101，把 V-101 接到 P-101"


class _Recorder:
    """The service's shape, without the network: answers come from a table, and are recorded."""

    def __init__(self, answers: dict[str, dict] | None = None, *, model: str = "jev-latest"):
        self.answers = answers or {}
        self.model = model
        self.payloads: list[dict] = []

    def __call__(self, config: TypesafeConfig, payload: dict) -> dict:
        self.payloads.append(payload)
        answered = {question: self._answer(payload, question) for question in payload["questions"]}
        return {"model": self.model, "usage": {"in": 10, "out": 2}, "answers": answered}

    def _answer(self, payload: dict, question: str) -> dict:
        if question in self.answers:
            return self.answers[question]
        definition = payload["questions"][question]
        return {"choice": sorted(definition["criteria"])[0], "confidence": 0.9}


def _planner(recorder: _Recorder, **kwargs) -> TypesafeDiagramSpecPlanner:
    return TypesafeDiagramSpecPlanner(
        REGISTRY, client_factory=lambda config: TypesafeClient(config, transport=recorder), **kwargs
    )




class _RegistryWithoutTT:
    """The live catalogue minus temperature_transmitter and the four generic GB instrument
    frames: with temperature_transmitter visible, the current built-in catalogue plus the
    built-in phrase vocabulary has no natural sample that triggers a catalogue gap, and
    Task 6's generic instrument frames also match the generic 仪表 hint once TT is filtered.
    Hiding exactly those five keys restores the TT-less gap shape. The gap record is frozen
    contract, though -- an external catalogue override or a future hint can produce one
    again -- so these tests exercise the RECORD machinery rather than deleting the test."""

    def __init__(self, inner):
        self._inner = inner

    def list(self):
        excluded = {
            "temperature_transmitter",
            "local_instrument",
            "panel_instrument",
            "dcs_instrument",
            "sis_instrument",
        }
        return [s for s in self._inner.list() if s.key not in excluded]

    def get(self, key):
        return self._inner.get(key)


def _planner_without_tt(recorder):
    return TypesafeDiagramSpecPlanner(
        _RegistryWithoutTT(REGISTRY), client_factory=lambda config: TypesafeClient(config, transport=recorder)
    )


def _config() -> TypesafeConfig:
    return TypesafeConfig(api_key="test-key")


# ---------------------------------------------------------------------------------------------
# Reading the sentence: what code decides without asking
# ---------------------------------------------------------------------------------------------


def test_the_sentence_is_split_and_classified_by_code_not_by_a_judgment() -> None:
    clauses = split_clauses(SENTENCE)
    assert [clause.kind for clause in clauses] == ["add", "add", "connect"]
    assert clauses[-1].text.startswith("把")


def test_a_tag_the_sentence_spells_out_is_data_the_model_never_sees() -> None:
    """The tags come from a pattern, so a judgment can neither invent nor mistype one."""

    planner = _planner(_Recorder())
    entities, _connections, unknown, _unknown_clauses = planner.read(SENTENCE)
    assert [entity.tag for entity in entities] == ["V-101", "P-101"]
    assert [entity.engineering_id for entity in entities] == ["el_V_101", "el_P_101"]
    # The phrase reaches the judgment as the device words alone: no verb, no tag.
    assert [entity.phrase for entity in entities] == ["缓冲罐", "燃料盐泵"]
    assert unknown == ()


def test_an_untagged_device_gets_a_deterministic_positional_tag() -> None:
    planner = _planner(_Recorder())
    entities, _connections, _unknown, _unknown_clauses = planner.read("添加一台离心泵，添加一个塔")
    assert [entity.tag for entity in entities] == [
        UNTAGGED_TAG_TEMPLATE.format(index=1),
        UNTAGGED_TAG_TEMPLATE.format(index=2),
    ]


def test_a_connection_that_names_two_tags_is_pinned_by_code() -> None:
    """Order is the only thing in the sentence that says which end is the source."""

    planner = _planner(_Recorder())
    entities, clauses, _unknown, _unknown_clauses = planner.read(SENTENCE)
    candidates = planner.connection_candidates(entities, clauses[0])
    assert candidates == (("el_V_101", "el_P_101"),)


def test_a_connection_that_names_no_tag_offers_the_ordered_pairs() -> None:
    planner = _planner(_Recorder())
    entities, clauses, _unknown, _unknown_clauses = planner.read("添加一台泵，添加一个塔，把泵连到塔")
    candidates = planner.connection_candidates(entities, clauses[0])
    assert set(candidates) == {("el_E_01", "el_E_02"), ("el_E_02", "el_E_01")}


def test_a_tag_no_device_declares_is_reported_rather_than_invented() -> None:
    """A typo must be visible. Turning it into a new device would be inventing plant."""

    planner = _planner(_Recorder())
    _entities, _clauses, unknown, _unknown_clauses = planner.read("添加一个过滤器 F-201，把 F-201 接到 P-999")
    assert unknown == ("P-999",)


# ---------------------------------------------------------------------------------------------
# The completeness account: coherent is not complete, and no clause disappears silently
# ---------------------------------------------------------------------------------------------


def test_a_fully_delivered_sentence_is_complete() -> None:
    plan = _planner(_Recorder()).plan(SENTENCE, typesafe_config=_config())
    assert plan.completeness == "complete"
    assert plan.undelivered == ()
    assert plan.requirements
    assert all(row.status == "fulfilled" for row in plan.requirements)
    assert {object_id for row in plan.requirements for object_id in row.object_ids} >= {
        "el_V_101", "el_P_101", "cn_1"
    }


def test_a_skipped_device_makes_the_plan_partial_and_receipts_everything_it_dropped() -> None:
    recorder = _Recorder({"el_P_101": {"choice": "centrifugal_pump", "confidence": 0.12}})
    plan = _planner(recorder).plan(SENTENCE, typesafe_config=_config())
    assert plan.completeness == "partial"
    # The skipped device and the connection that needed it are both receipted: the ledger
    # names what the sentence asked for and the spec does not carry.
    assert any("P-101" in item for item in plan.undelivered)
    assert any("把 V-101 接到 P-101" in item for item in plan.undelivered)
    # ...while the spec itself stays structurally coherent, which is exactly the trap: a
    # coherent spec that is not the whole sentence.
    assert plan.spec.problems() == []
    skipped_device = next(row for row in plan.requirements if row.evidence.get("tag") == "P-101")
    assert skipped_device.status == "needs_confirmation"
    skipped_connection = next(row for row in plan.requirements if row.kind == "connect")
    assert skipped_connection.status == "undelivered"
    assert plan.completeness != "complete"


def test_an_unknown_tag_makes_the_plan_partial() -> None:
    plan = _planner(_Recorder()).plan(
        "添加一个缓冲罐 V-101，把 V-101 接到 P-999", typesafe_config=_config()
    )
    assert plan.unknown_tags == ("P-999",)
    assert plan.completeness == "partial"


def test_an_unknown_clause_is_receipted_not_silently_dropped() -> None:
    plan = _planner(_Recorder()).plan(SENTENCE + "，说明一下画布", typesafe_config=_config())
    assert plan.completeness == "partial"
    assert any("说明一下画布" in item for item in plan.undelivered)


def test_a_catalogue_gap_is_reported_never_widened_into_a_judgment() -> None:
    """「仪表」has no symbol in the catalogue. The gap is receipted, and no question is asked
    that would let the model pick a look-alike the sentence did not name."""

    recorder = _Recorder()
    plan = _planner_without_tt(recorder).plan(
        "添加一个缓冲罐 V-101，添加一个仪表 FV-101，把 V-101 接到 FV-101",
        typesafe_config=_config(),
    )
    for payload in recorder.payloads:
        assert "el_FV_101" not in payload["questions"]
    assert "FV-101" not in [entity.tag for entity in plan.spec.entities]
    assert plan.completeness == "partial"
    assert any("目录" in item and "FV-101" in item for item in plan.undelivered)


def test_a_catalogue_gap_carries_the_frozen_machine_visible_record() -> None:
    """The gap is a structured record with exactly the synthesis contract's frozen fields:
    what was asked, under which tag, in which clause, and what the catalogue does carry."""

    from agentcad.m7_synthesis_contract import CATALOG_GAP_REQUIRED_FIELDS

    plan = _planner_without_tt(_Recorder()).plan(
        "添加一个仪表 FV-101，添加一个塔 T-101",
        typesafe_config=_config(),
    )
    assert len(plan.catalog_gaps) == 1
    (gap,) = plan.catalog_gaps
    assert tuple(gap) == CATALOG_GAP_REQUIRED_FIELDS
    assert gap["requested_type"] == "仪表"
    assert gap["requested_tag"] == "FV-101"
    assert gap["source_requirement"] == "添加一个仪表 FV-101"
    assert gap["available_alternatives"], "the record shows what the catalogue does carry"
    assert all(set(row) == {"key", "name", "category"} for row in gap["available_alternatives"])


def test_a_connection_naming_an_unknown_tag_is_never_substituted() -> None:
    """The clause names P-999 and only T-101 / V-201 exist. Old behaviour paired the known end
    with the other declared device -- even deterministically, with no judgment. A named-but-
    undeclared tag is a requirement, not a wildcard: no candidate, no connection, a receipt."""

    recorder = _Recorder()
    plan = _planner(recorder).plan(
        "添加一个塔 T-101，添加一个罐 V-201，把 T-101 接到 P-999",
        typesafe_config=_config(),
    )
    assert plan.unknown_tags == ("P-999",)
    assert plan.spec.connections == []
    assert plan.completeness == "partial"
    assert any("把 T-101 接到 P-999" in item for item in plan.undelivered)
    for payload in recorder.payloads:
        assert "cn_1" not in payload["questions"], "no endpoint judgment may be asked"


def test_every_clause_is_delivered_or_receipted_in_sentence_order() -> None:
    """The ledger plus the spec covers the input exactly: three clauses in, three accounted."""

    plan = _planner_without_tt(_Recorder()).plan(
        "添加一个塔 T-101，添加一个仪表 FV-101，随便说说", typesafe_config=_config()
    )
    assert plan.completeness == "partial"
    # two receipts: the catalogue-gapped device and the unrecognised clause; the tower is
    # delivered and must not appear in the ledger.
    assert any("FV-101" in item for item in plan.undelivered)
    assert any("随便说说" in item for item in plan.undelivered)
    assert not any("T-101" in item for item in plan.undelivered)
    assert [entity.tag for entity in plan.spec.entities] == ["T-101"]


# ---------------------------------------------------------------------------------------------
# The judgments: one per undecided choice, and the answer is an index into the candidates
# ---------------------------------------------------------------------------------------------


def test_a_kind_the_catalogue_spells_once_is_a_lookup_with_no_judgment() -> None:
    """「冷凝器」 has exactly one symbol, so asking a model would only add a way to be wrong."""

    recorder = _Recorder()
    assert len(candidate_symbols(REGISTRY, "冷凝器")) == 1
    plan = _planner(recorder).plan("添加一台冷凝器 E-101", typesafe_config=_config())
    assert recorder.payloads == []  # no request was made at all
    assert plan.judgment_count == 0
    assert plan.entities[0].decided_by == "lookup"
    assert plan.spec.entities[0].tag == "E-101"
    assert plan.spec.entities[0].symbol_key == "condenser"


def test_a_device_phrase_asks_one_question_whose_criteria_are_the_candidates() -> None:
    recorder = _Recorder()
    plan = _planner(recorder).plan(SENTENCE, typesafe_config=_config())
    assert len(recorder.payloads) == 1  # every undecided choice, asked together
    payload = recorder.payloads[0]
    # The two adds need a judgment each; the connect was pinned by code, so it asks nothing.
    assert set(payload["questions"]) == {"el_V_101", "el_P_101"}
    criteria = payload["questions"]["el_P_101"]["criteria"]
    assert set(criteria) == {row.key for row in candidate_symbols(REGISTRY, "燃料盐泵")}
    # The engine's own symbol key is in the criteria, so the answer is a choice among spellings
    # rather than free text that a later step would have to validate.
    assert plan.spec.entities[1].symbol_key in criteria
    assert "api_key" not in json.dumps(payload)


def test_the_state_carries_the_phrase_and_the_tag_and_never_a_key() -> None:
    recorder = _Recorder()
    _planner(recorder).plan(SENTENCE, typesafe_config=_config())
    state = recorder.payloads[0]["state"]
    assert state["el_P_101"] == {"phrase": "燃料盐泵", "tag": "P-101"}
    assert state["request"]["tags"] == ["V-101", "P-101"]
    assert "test-key" not in json.dumps(recorder.payloads[0])


def test_an_answer_outside_the_candidates_cannot_become_a_symbol() -> None:
    """The model cannot name a device the catalogue does not carry: it can only choose a candidate."""

    recorder = _Recorder({"el_P_101": {"choice": "fusion_reactor", "confidence": 0.99}})
    plan = _planner(recorder).plan(SENTENCE, typesafe_config=_config())
    assert [entity.symbol_key for entity in plan.spec.entities] == [
        sorted(recorder.payloads[0]["questions"]["el_V_101"]["criteria"])[0]
    ]
    assert not any(entity.symbol_key == "fusion_reactor" for entity in plan.spec.entities)
    assert "P-101" not in [entity.tag for entity in plan.spec.entities]


def test_an_uncertain_choice_is_reported_and_skipped_rather_than_drawn() -> None:
    recorder = _Recorder({"el_P_101": {"choice": "centrifugal_pump", "confidence": 0.12}})
    plan = _planner(recorder).plan(SENTENCE, typesafe_config=_config())
    assert [entity.tag for entity in plan.spec.entities] == ["V-101"]
    assert any("阈值" in note for note in plan.skipped)
    # The skipped device is named, and the connection that needed it is dropped rather than
    # pointing at an identity the specification no longer declares.
    assert plan.spec.connections == []
    assert plan.spec.problems() == []


def test_a_connection_leading_no_declared_device_is_dropped_and_the_spec_stays_coherent() -> None:
    recorder = _Recorder({"el_P_101": {"choice": "centrifugal_pump", "confidence": 0.12}})
    plan = _planner(recorder).plan(SENTENCE, typesafe_config=_config())
    assert len(plan.connections) == 1
    assert plan.connections[0].chosen == ("el_V_101", "el_P_101")  # the judgment did happen
    assert plan.spec.problems() == []


# ---------------------------------------------------------------------------------------------
# The specification: no coordinates, always coherent, and always drawable
# ---------------------------------------------------------------------------------------------


def test_the_specification_carries_no_geometry_at_all() -> None:
    plan = _planner(_Recorder()).plan(SENTENCE, typesafe_config=_config())
    payload = plan.spec.model_dump(mode="json")
    reject_geometry(payload)  # raises if any coordinate-shaped field survived
    assert load_diagram_spec(payload).problems() == []
    assert plan.spec.systems[0].system_id == "S_main"
    assert all(entity.system_id == "S_main" for entity in plan.spec.entities)


def test_the_same_sentence_and_the_same_answers_produce_the_same_specification() -> None:
    first = _planner(_Recorder()).plan(SENTENCE, typesafe_config=_config())
    second = _planner(_Recorder()).plan(SENTENCE, typesafe_config=_config())
    assert first.spec == second.spec
    assert first.spec.model_dump(mode="json") == second.spec.model_dump(mode="json")


def test_a_sentence_with_no_device_is_refused_with_the_sentence_in_the_message() -> None:
    with pytest.raises(DiagramSpecPlanningError) as raised:
        _planner(_Recorder()).plan("把所有的东西都连起来", typesafe_config=_config())
    assert "把所有的东西都连起来" in str(raised.value.detail()) + str(raised.value)


def _finalized(spec) -> object:
    """The whole deterministic chain, as production runs it: spec -> step 5, no coordinates in."""

    from agentcad.api_semantic_agent import _finalize_spec_layout

    finalized = _finalize_spec_layout(spec)
    assert finalized.produced_at_step == STEP_5
    assert finalized.canonical_layout_digest
    return finalized


def test_the_generated_specification_reaches_the_finalized_canonical_layout() -> None:
    """The point of the whole step: a sentence becomes a layout the deterministic chain drew."""

    plan = _planner(_Recorder()).plan(SENTENCE, typesafe_config=_config())
    finalized = _finalized(plan.spec)

    layout = materialize_canonical_layout(finalized, document_id="doc_nl")
    labels = {
        row["engineering_id"]: row["text"] for row in layout.rows if row["kind"] == "annotation"
    }
    # Both the device name and the requested tag survive the native drawing chain.
    assert labels == {"el_V_101": "缓冲罐\nV-101", "el_P_101": "燃料盐泵\nP-101"}
    assert layout.element_id_for("el_V_101", LABEL_ELEMENT_ROLE).startswith("el_label_")
    assert len(layout.operations) == len(layout.rows) + len(finalized.engineering_systems)


def test_the_planner_does_not_import_the_layout_chain_or_the_legacy_semantic_plan() -> None:
    """It produces a specification. Deciding what to do with one is somebody else's job."""

    import agentcad.m7_text_planner as module

    source = Path(module.__file__).read_text(encoding="utf-8")
    for forbidden in (
        "auto_layout_semantic",
        "m7_layout_contract",
        "m7_layout_materialization",
        "agent_semantic_models",
        "SemanticTransaction",
    ):
        assert forbidden not in source


def test_temperature_transmitter_is_the_exact_candidate_and_only_candidate() -> None:
    """Q2-1R2: 温度变送器 names temperature_transmitter exactly.

    The generic transmitter hint would also match pressure_transmitter (both keys
    contain "transmitter"); the exact-phrase table must win and the candidate set must
    be exactly the one symbol -- no indicator/element lookalikes either.
    """

    # Corpus-shaped sentence: the G2 enumeration decomposition isolates TT-101's own tag.
    planner = _planner(_Recorder())
    entities, _connections, _unknown, _unknown_clauses = planner.read(
        "添加一个缓冲罐 V-101，给 V-101 添加一台液位计 LIT-101、一台压力表 PIT-101 和一台温度变送器 TT-101"
    )
    tt = next(entity for entity in entities if entity.tag == "TT-101")
    assert [candidate.key for candidate in tt.candidates] == ["temperature_transmitter"]
    assert tt.catalog_gap is False

    # The exact phrase wins over the generic transmitter hint on any clause shape.
    keys = {candidate.key for candidate in candidate_symbols(REGISTRY, "添加一台温度变送器 TT-101")}
    assert keys == {"temperature_transmitter"}
    assert "temperature_indicator" not in keys
    assert "temperature_element" not in keys
    # pressure_transmitter was unhidden by 8d82f75 but does not exist in the catalogue at
    # all (verified against the data file), so it cannot leak in; the exact-phrase guard
    # is what keeps any future transmitter lookalike out.


def test_transmitter_visibility_matrix_is_unchanged_elsewhere() -> None:
    """Q2-1R2 guards: FT/LT remain hidden; TT becomes visible; PT remains absent from the
    current catalogue (it was removed from the data, not merely hidden)."""

    visible = {symbol.key for symbol in REGISTRY.list()}
    assert "temperature_transmitter" in visible
    assert "flow_transmitter" not in visible
    assert "level_transmitter" not in visible
    assert REGISTRY.is_hidden("flow_transmitter") is True
    assert REGISTRY.is_hidden("level_transmitter") is True
    assert REGISTRY.is_hidden("temperature_transmitter") is False
    # 8d82f75 removed pressure_transmitter from the hidden list and the symbol itself is
    # now absent from the catalogue data: exists() is False and it must stay that way.
    assert REGISTRY.exists("pressure_transmitter") is False


def test_instrument_on_host_location_clause_is_an_attachment() -> None:
    """DI-1-D4 F-b: 「在 <HOST> 的<方位>加<仪表>」 lands in the same attachment pipeline
    as 「给 HOST 添加」 — same host relation, same governed tap resolution."""

    clauses = split_clauses("添加一台离心泵 P-101，在 P-101 的出口加一台压力表 PI-101")
    assert [clause.kind for clause in clauses] == ["add", "add"]

    answers = {"el_PI_101": {"choice": "pressure_indicator", "confidence": 0.95}}
    plan = _planner(_Recorder(answers)).plan(
        "添加一台离心泵 P-101，在 P-101 的出口加一台压力表 PI-101",
        typesafe_config=_config(),
    )
    by_tag = {entity.tag: entity for entity in plan.spec.entities}
    assert by_tag["P-101"].kind == "equipment"
    assert by_tag["PI-101"].kind == "instrument"
    assert by_tag["PI-101"].symbol_key == "pressure_indicator"
    assert by_tag["PI-101"].host_engineering_id == "el_P_101"

    # A positional placement of a non-instrument is not the attachment grammar: the
    # location word carries no instrument suffix, so no host is claimed.
    from agentcad.m7_text_planner import _host_tag_of

    placement = split_clauses("在 V-101 的旁边加一个缓冲罐 V-102")
    assert placement[0].kind == "add"
    assert _host_tag_of(placement[0].text) == ""
    assert _host_tag_of("在 P-101 的出口加一台压力表 PI-101") == "P-101"


def test_s2_reflux_drum_uses_the_unique_joint_inlet_outlet_allocation() -> None:
    """The two omitted V-102 endpoints have one allocation using only directional ports.

    Resolving either endpoint in isolation raises on in/top or out/top. The joint incident
    connections must instead recover E-101 -> in and out -> P-102, without a vessel default.
    """
    from agentcad.api_semantic_agent import _finalize_spec_layout

    plan = _planner(_Recorder({
        "el_P_101": {"choice": "centrifugal_pump", "confidence": 0.9},
        "el_P_102": {"choice": "centrifugal_pump", "confidence": 0.9},
    })).plan(
        "添加一台进料泵 P-101，添加一个精馏塔 T-101，添加一个冷凝器 E-101，"
        "添加一个回流罐 V-102，添加一台回流泵 P-102，把 P-101 接到 T-101 的原料进料口，"
        "把 T-101 的塔顶气相出口接到 E-101 的工艺入口，把 E-101 的工艺出口接到 V-102，"
        "把 V-102 接到 P-102，把 P-102 接到 T-101 的回流入口",
        typesafe_config=_config(),
    )
    selectors = {
        (connection.engineering_id, role): selector
        for connection in plan.connections
        for role, selector in (
            ("source", connection.source_port_selector),
            ("target", connection.target_port_selector),
        )
        if selector
    }

    finalized = _finalize_spec_layout(plan.spec, port_selectors=selectors)

    bindings = {binding.key: binding for binding in finalized.endpoint_bindings}
    assert bindings[("cn_3", "target")].port_id == "in"
    assert bindings[("cn_3", "target")].resolution == "inferred_unique"
    assert bindings[("cn_4", "source")].port_id == "out"
    assert bindings[("cn_4", "source")].resolution == "inferred_unique"


def test_reflux_drum_is_an_exact_lookup_not_a_confidence_gamble() -> None:
    """DI-1-D4 F-a: 「回流罐」 names a reflux drum — exactly one horizontal_vessel candidate,
    resolved by lookup without asking the model (the baseline showed the generic 罐 pool
    landing on cylinder_vessel at 0.27 < 0.34 and being skipped)."""

    keys = {candidate.key for candidate in candidate_symbols(REGISTRY, "添加一个回流罐 V-102")}
    assert keys == {"horizontal_vessel"}
    assert "cylinder_vessel" not in keys
    assert "buffer_tank" not in keys

    recorder = _Recorder()
    plan = _planner(recorder).plan(
        "添加一个回流罐 V-102，添加一台回流泵 P-102，把 V-102 接到 P-102",
        typesafe_config=_config(),
    )
    recorder = _Recorder()
    plan = _planner(recorder).plan(
        "添加一个回流罐 V-102，添加一台回流泵 P-102，把 V-102 接到 P-102",
        typesafe_config=_config(),
    )
    v102 = next(entity for entity in plan.spec.entities if entity.tag == "V-102")
    assert v102.symbol_key == "horizontal_vessel"
    assert v102.tag not in {note for note in plan.skipped}


def test_instruments_attach_to_the_host_the_sentence_names() -> None:
    """Q2R3-A: 「给 <HOST> 添加 <仪表>」 becomes a formal spec relation (DEV-4 shape)."""

    plan = _planner(_Recorder()).plan(
        "添加一个缓冲罐 V-101，给 V-101 添加一台液位计 LIT-101、一台压力表 PIT-101 和一台温度变送器 TT-101",
        typesafe_config=_config(),
    )
    assert plan.spec.problems() == []
    by_tag = {entity.tag: entity for entity in plan.spec.entities}
    assert by_tag["V-101"].kind == "equipment"
    assert by_tag["V-101"].host_engineering_id is None
    for tag, key in (("LIT-101", None), ("PIT-101", None), ("TT-101", "temperature_transmitter")):
        instrument = by_tag[tag]
        assert instrument.kind == "instrument"
        assert instrument.host_engineering_id == "el_V_101"
        if key:
            assert instrument.symbol_key == key
    # The relation is part of the semantic record the digest reads.
    assert "host_engineering_id" in plan.spec.model_dump()["entities"][1]
    attachments = [row for row in plan.requirements if row.kind == "attachment"]
    assert len(attachments) == 3
    by_instrument = {row.evidence["instrument_tag"]: row for row in attachments}
    assert by_instrument["TT-101"].status == "fulfilled"
    assert by_instrument["TT-101"].object_ids == ["el_TT_101", "el_V_101"]
    assert by_instrument["TT-101"].evidence["host_port_id"] == "tap_pt"
    assert by_instrument["TT-101"].evidence["instrument_port_id"] == "process"
    assert by_instrument["LIT-101"].status == "needs_confirmation"
    assert by_instrument["PIT-101"].status == "needs_confirmation"


def test_equipment_never_carries_a_host() -> None:
    """An explicit 「给 <HOST> 添加 <设备>」 with an equipment names no attachment."""

    plan = _planner(_Recorder()).plan(
        "添加一个缓冲罐 V-101，给 V-101 添加一个泵 P-101",
        typesafe_config=_config(),
    )
    pump = next(entity for entity in plan.spec.entities if entity.tag == "P-101")
    assert pump.kind == "equipment"
    assert pump.host_engineering_id is None
    assert plan.spec.problems() == []


def test_undeclared_host_is_receipted_not_guessed() -> None:
    """The instrument is still delivered; the attachment is a structured receipt."""

    plan = _planner(_Recorder()).plan(
        "添加一个缓冲罐 V-101，给 V-999 添加一台温度变送器 TT-101",
        typesafe_config=_config(),
    )
    instrument = next(entity for entity in plan.spec.entities if entity.tag == "TT-101")
    assert instrument.host_engineering_id is None
    assert plan.completeness == "partial"
    assert any("V-999" in item and "宿主" in item for item in plan.undelivered)
    attachment = next(row for row in plan.requirements if row.kind == "attachment")
    assert attachment.status == "undelivered"
    assert attachment.reason_code == "attachment_host_not_declared"
    assert attachment.object_ids == ["el_TT_101"]
    assert attachment.evidence["host_tag"] == "V-999"


def test_spec_problems_reject_illegal_host_relations() -> None:
    """Validator invariants: equipment cannot carry a host; an instrument's host must be
    declared, must not be itself, and must be equipment -- never a process-port accident."""


    def entity(eid, kind, host=None):
        return type(plan_spec.entities[0])(
            engineering_id=eid,
            kind=kind,
            system_id="S_main",
            tag=eid,
            symbol_key="buffer_tank" if kind == "equipment" else "temperature_transmitter",
            host_engineering_id=host,
        )

    plan_spec = _planner(_Recorder()).plan(
        "添加一个缓冲罐 V-101", typesafe_config=_config()
    ).spec
    base_entities = list(plan_spec.entities)
    equipment_hosting = plan_spec.model_copy(
        update={"entities": [*base_entities, entity("el_P_101", "equipment", "el_V_101")]}
    )
    assert any("not an instrument" in p for p in equipment_hosting.problems())
    instrument_unknown_host = plan_spec.model_copy(
        update={"entities": [*base_entities, entity("el_TT_101", "instrument", "el_NOPE")]}
    )
    assert any("undeclared host" in p for p in instrument_unknown_host.problems())
    instrument_self_host = plan_spec.model_copy(
        update={"entities": [*base_entities, entity("el_TT_101", "instrument", "el_TT_101")]}
    )
    assert any("its own host" in p for p in instrument_self_host.problems())
    instrument_on_instrument = plan_spec.model_copy(
        update={
            "entities": [
                *base_entities,
                entity("el_TT_101", "instrument", None),
                entity("el_TT_102", "instrument", "el_TT_101"),
            ]
        }
    )
    assert any("not equipment" in p for p in instrument_on_instrument.problems())


def test_attached_instruments_without_governed_tap_get_machine_readable_gaps() -> None:
    """Q2R3-B1 fail-closed lane: an attached instrument whose symbol has no selection
    rule receipts with unsupported_instrument_type -- even now that tap ports exist."""

    plan = _planner(_Recorder()).plan(
        "添加一个缓冲罐 V-101，给 V-101 添加一台液位计 LIT-101、一台压力表 PIT-101 和一台温度变送器 TT-101",
        typesafe_config=_config(),
    )
    records = {record["instrument_tag"]: record for record in plan.attachment_gaps}
    # The recorder's default judgment lands LIT/PIT on symbols outside the selection
    # table, so they stay receipted; TT resolves through the exact phrase + tap_pt and
    # leaves no receipt.
    assert "TT-101" not in records
    assert {record["reason"] for record in records.values()} == {"unsupported_instrument_type"}
    for record in records.values():
        assert record["code"] == "instrument_attachment_ambiguity"
        assert record["host_tag"] == "V-101"
    assert {entity.tag for entity in plan.spec.entities} >= {"V-101", "LIT-101", "PIT-101", "TT-101"}


def test_dev4_shape_with_pinned_symbols_materializes_tt_and_pit() -> None:
    """Q2R3-B2 hard lock, updated by DI-1-D4 F-c: TT/PIT resolve and leave no receipt;
    LIT now resolves too — the level gauge lands on its declared lower port (the dual-tap
    semantics the old contract deferred as a separate design; F-c is that design)."""

    answers = {
        "el_LIT_101": {"choice": "level_gauge", "confidence": 0.9},
        "el_PIT_101": {"choice": "pressure_indicator", "confidence": 0.9},
    }
    plan = _planner(_Recorder(answers)).plan(
        "添加一个缓冲罐 V-101，给 V-101 添加一台液位计 LIT-101、一台压力表 PIT-101 和一台温度变送器 TT-101",
        typesafe_config=_config(),
    )
    records = {record["instrument_tag"]: record for record in plan.attachment_gaps}
    assert "TT-101" not in records
    assert "PIT-101" not in records
    assert "LIT-101" not in records
    assert plan.completeness == "complete"


def test_remove_connection_is_classified_before_generic_connect() -> None:
    clauses = split_clauses("删除 V-101 和 P-101 的连接")
    assert [(clause.text, clause.kind) for clause in clauses] == [
        ("删除 V-101 和 P-101 的连接", "remove_connection")
    ]
    assert [
        clause.kind
        for clause in split_clauses("断开 V-101 和 P-101 的管线，移除 V-101 和 P-101 的管道")
    ] == ["remove_connection", "remove_connection"]
    assert split_clauses("删除 P-101")[0].kind == "remove"


def test_create_remove_connection_is_partial_and_never_duplicates_the_connection() -> None:
    sentence = SENTENCE + "，删除 V-101 和 P-101 的连接"
    plan = _planner(_Recorder()).plan(sentence, typesafe_config=_config())

    assert plan.completeness == "partial"
    assert len(plan.spec.connections) == 1
    assert (
        plan.spec.connections[0].source_engineering_id,
        plan.spec.connections[0].target_engineering_id,
    ) == ("el_V_101", "el_P_101")
    assert all(connection.phrase != "删除 V-101 和 P-101 的连接" for connection in plan.connections)
    assert any("删除 V-101 和 P-101 的连接" in item for item in plan.undelivered)


def test_create_connection_with_three_named_endpoints_is_not_truncated() -> None:
    sentence = (
        "添加一个缓冲罐 V-101，添加一台燃料盐泵 P-101，添加一个缓冲罐 V-102，"
        "把 P-101 接到 V-101 和 V-102"
    )
    recorder = _Recorder()
    plan = _planner(recorder).plan(sentence, typesafe_config=_config())

    assert plan.unknown_tags == ()
    assert plan.spec.connections == []
    assert plan.connections[0].candidates == ()
    assert plan.completeness == "partial"
    assert any("把 P-101 接到 V-101 和 V-102" in item for item in plan.undelivered)
    for payload in recorder.payloads:
        assert "cn_1" not in payload["questions"]
