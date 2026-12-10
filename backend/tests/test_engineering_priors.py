from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from agentcad.symbols import SymbolRegistry

EXPECTED_PATTERNS = (
    "pump_centrifugal_standard",
    "pump_parallel_ab_standard",
    "control_valve_bypass_standard",
    "vessel_safety_standard",
    "heat_exchanger_utility_standard",
)
LIBRARY_PATH = (
    Path(__file__).parents[1]
    / "agentcad"
    / "data"
    / "engineering_priors"
    / "process_hookup_patterns.json"
)


def test_five_approved_prior_patterns_load_with_a_recomputable_fingerprint() -> None:
    from agentcad.engineering_priors import load_engineering_prior_library

    library = load_engineering_prior_library(registry=SymbolRegistry())

    assert tuple(pattern.pattern_id for pattern in library.patterns) == EXPECTED_PATTERNS
    assert library.version == "2026.12-A"
    payload = json.loads(LIBRARY_PATH.read_text(encoding="utf-8"))
    declared = payload.pop("fingerprint")
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    assert declared == hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    assert library.fingerprint == declared
    for pattern in library.patterns:
        assert pattern.review_status == "approved_template"
        assert pattern.domain == "process"
        assert pattern.provenance.scope == "reviewed_project_template_not_industry_mandate"
        assert pattern.trigger_phrases
        assert pattern.sub_topology.segments
        assert pattern.port_bindings


def _mutated_library(tmp_path: Path, mutate) -> Path:
    payload = json.loads(LIBRARY_PATH.read_text(encoding="utf-8"))
    mutate(payload)
    payload.pop("fingerprint", None)
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    payload["fingerprint"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    path = tmp_path / "candidate_patterns.draft.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    "mutation",
    [
        lambda payload: payload["patterns"][0].update(review_status="candidate_draft"),
        lambda payload: payload["patterns"][0].update(unexpected="not allowed"),
        lambda payload: payload["patterns"][1].update(
            pattern_id=payload["patterns"][0]["pattern_id"]
        ),
        lambda payload: payload["patterns"][0]["sub_topology"]["insertions"][0].update(
            symbol_key="symbol_does_not_exist"
        ),
        lambda payload: payload["patterns"][0]["sub_topology"]["segments"][0].update(
            source_port="port_does_not_exist"
        ),
        lambda payload: payload["patterns"][0]["sub_topology"]["segments"][0].update(
            target="missing_reference"
        ),
    ],
)
def test_invalid_prior_libraries_fail_closed(tmp_path: Path, mutation) -> None:
    from agentcad.engineering_priors import EngineeringPriorError, load_engineering_prior_library

    path = _mutated_library(tmp_path, mutation)
    with pytest.raises(EngineeringPriorError):
        load_engineering_prior_library(path, registry=SymbolRegistry())


def test_a_fingerprint_mismatch_is_rejected_before_any_pattern_is_used(tmp_path: Path) -> None:
    from agentcad.engineering_priors import EngineeringPriorError, load_engineering_prior_library

    path = _mutated_library(tmp_path, lambda _payload: None)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["fingerprint"] = "0" * 64
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(EngineeringPriorError, match="fingerprint"):
        load_engineering_prior_library(path, registry=SymbolRegistry())


def _entity(entity_id: str, tag: str, symbol_key: str):
    from agentcad.m7_diagram_spec import DiagramEntity

    return DiagramEntity(
        engineering_id=entity_id,
        kind="equipment",
        system_id="S_main",
        tag=tag,
        name=tag,
        symbol_key=symbol_key,
    )


def _connection_spec(source_key="buffer_tank", target_key="buffer_tank"):
    from agentcad.m7_diagram_spec import DiagramConnection, DiagramSpec, DiagramSystem

    return DiagramSpec(
        systems=[DiagramSystem(system_id="S_main", name="主工艺")],
        entities=[
            _entity("el_source", "V-101", source_key),
            _entity("el_target", "V-102", target_key),
        ],
        connections=[
            DiagramConnection(
                engineering_id="cn_1",
                source_engineering_id="el_source",
                target_engineering_id="el_target",
                medium="process",
                nominal_diameter="DN50",
                tag="PL-1001",
            )
        ],
    )


def test_unrequested_prior_expansion_leaves_the_spec_byte_identical() -> None:
    from agentcad.engineering_priors import expand_engineering_priors

    spec = _connection_spec()
    expanded, uses = expand_engineering_priors(
        spec, source="把 V-101 接到 V-102", registry=SymbolRegistry()
    )

    assert expanded is spec
    assert uses == []


def test_centrifugal_pump_prior_expands_once_with_transparent_provenance() -> None:
    from agentcad.engineering_priors import expand_engineering_priors

    spec = _connection_spec()
    original = spec.model_dump_json()
    expanded, uses = expand_engineering_priors(
        spec, source="按离心泵标准接管把 V-101 接到 V-102", registry=SymbolRegistry()
    )

    assert spec.model_dump_json() == original
    assert len(expanded.entities) == 8
    assert len(expanded.connections) == 6
    assert len({entity.tag for entity in expanded.entities}) == 8
    assert all(entity.tag.startswith("GEN-") for entity in expanded.entities[2:])
    pressure = next(entity for entity in expanded.entities if entity.symbol_key == "pressure_indicator")
    assert pressure.host_engineering_id == "prior__pump_centrifugal_standard__cn_1__pump"
    assert expanded.connections[-1].medium == "process"
    assert expanded.connections[-1].nominal_diameter == "DN50"
    assert expanded.connections[-1].tag == "PL-1001"
    assert expanded.connections[0].medium == "process"
    assert expanded.connections[0].nominal_diameter == "DN50"
    assert expanded.connections[0].tag == "PL-1001"
    (use,) = uses
    assert use.pattern_id == "pump_centrifugal_standard"
    assert len(use.fingerprint) == 64
    assert len(use.expanded_engineering_ids) == 6
    assert use.source_connection_id == "cn_1"

    repeated, repeated_uses = expand_engineering_priors(
        expanded, source="按离心泵标准接管把 V-101 接到 V-102", registry=SymbolRegistry()
    )
    assert repeated.model_dump_json() == expanded.model_dump_json()
    assert repeated_uses == []


def test_parallel_pump_prior_builds_two_real_isolated_trains() -> None:
    from agentcad.engineering_priors import expand_engineering_priors

    expanded, uses = expand_engineering_priors(
        _connection_spec("off_page_connector_in", "off_page_connector_out"),
        source="按双泵并联标准接管连接",
        registry=SymbolRegistry(),
    )

    assert len(expanded.entities) == 10
    assert len(expanded.connections) == 10
    assert [entity.symbol_key for entity in expanded.entities].count("centrifugal_pump") == 2
    assert [entity.symbol_key for entity in expanded.entities].count("check_valve") == 2
    assert uses[0].pattern_id == "pump_parallel_ab_standard"


def test_control_valve_bypass_prior_keeps_main_bypass_and_drain_paths() -> None:
    from agentcad.engineering_priors import expand_engineering_priors

    expanded, _ = expand_engineering_priors(
        _connection_spec(), source="按控制阀标准旁路连接", registry=SymbolRegistry()
    )

    assert len(expanded.entities) == 8
    assert len(expanded.connections) == 8
    assert {entity.symbol_key for entity in expanded.entities} >= {
        "control_valve", "globe_valve", "needle_valve", "drain_vessel"
    }
    assert sum(connection.medium == "drain" for connection in expanded.connections) == 2


def test_vessel_safety_prior_adds_real_instrument_relief_and_drain_connections() -> None:
    from agentcad.engineering_priors import expand_engineering_priors
    from agentcad.m7_diagram_spec import DiagramSpec, DiagramSystem

    spec = DiagramSpec(
        systems=[DiagramSystem(system_id="S_main", name="主工艺")],
        entities=[_entity("el_vessel", "V-102", "horizontal_vessel")],
    )
    expanded, _ = expand_engineering_priors(
        spec, source="为 V-102 配容器标准安全附件", registry=SymbolRegistry()
    )

    assert len(expanded.entities) == 6
    assert len(expanded.connections) == 4
    assert {connection.medium for connection in expanded.connections} == {"relief", "drain"}
    assert all(entity.host_engineering_id for entity in expanded.entities if entity.kind == "instrument")


def _heat_exchanger_spec(*, with_boundaries: bool):
    from agentcad.m7_diagram_spec import DiagramConnection, DiagramSpec, DiagramSystem

    entities = [
        _entity("el_source", "V-101", "buffer_tank"),
        _entity("el_exchanger", "E-101", "heat_exchanger_horizontal_shell"),
        _entity("el_target", "V-102", "buffer_tank"),
    ]
    if with_boundaries:
        entities.extend([
            _entity("el_cw_in", "CW-IN", "off_page_connector_in"),
            _entity("el_cw_out", "CW-OUT", "off_page_connector_out"),
        ])
    return DiagramSpec(
        systems=[DiagramSystem(system_id="S_main", name="主工艺")],
        entities=entities,
        connections=[
            DiagramConnection(
                engineering_id="cn_process_in",
                source_engineering_id="el_source",
                target_engineering_id="el_exchanger",
                source_port_id="out",
                target_port_id="tube_in",
            ),
            DiagramConnection(
                engineering_id="cn_process_out",
                source_engineering_id="el_exchanger",
                target_engineering_id="el_target",
                source_port_id="tube_out",
                target_port_id="in",
            ),
        ],
    )


def test_heat_exchanger_prior_requires_and_uses_real_utility_boundaries() -> None:
    from agentcad.engineering_priors import (
        EngineeringPriorError,
        expand_engineering_priors,
    )

    with pytest.raises(EngineeringPriorError, match="boundary"):
        expand_engineering_priors(
            _heat_exchanger_spec(with_boundaries=False),
            source="为 E-101 配换热器标准公用工程",
            registry=SymbolRegistry(),
        )

    with pytest.raises(EngineeringPriorError, match="boundary"):
        expand_engineering_priors(
            _heat_exchanger_spec(with_boundaries=True),
            source="为 E-101 配换热器标准公用工程",
            registry=SymbolRegistry(),
        )

    expanded, _ = expand_engineering_priors(
        _heat_exchanger_spec(with_boundaries=True),
        source="为 E-101 配换热器标准公用工程",
        registry=SymbolRegistry(),
        **_utility_peer_bundle(),
    )
    assert len(expanded.entities) == 6
    assert len(expanded.connections) == 5
    assert sum(connection.medium == "cooling_water" for connection in expanded.connections) == 2
    assert [entity.symbol_key for entity in expanded.entities].count("off_page_connector_in") == 1
    assert [entity.symbol_key for entity in expanded.entities].count("off_page_connector_out") == 1


def test_multiple_eligible_patterns_are_an_explicit_ambiguity() -> None:
    from agentcad.engineering_priors import (
        EngineeringPriorError,
        expand_engineering_priors,
        load_engineering_prior_library,
    )

    registry = SymbolRegistry()
    library = load_engineering_prior_library(registry=registry)
    first = library.patterns[0]
    alternate = first.model_copy(update={"pattern_id": "pump_centrifugal_alternate", "order": 99})
    duplicated = library.model_copy(update={"patterns": (first, alternate)})
    unsigned = duplicated.model_dump(mode="json", exclude_defaults=True)
    unsigned.pop("fingerprint")
    canonical = json.dumps(unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    duplicated = duplicated.model_copy(
        update={"fingerprint": hashlib.sha256(canonical.encode("utf-8")).hexdigest()}
    )
    with pytest.raises(EngineeringPriorError, match="ambiguous"):
        expand_engineering_priors(
            _connection_spec(),
            source="按离心泵标准接管连接",
            registry=registry,
            library=duplicated,
        )


def test_text_planner_records_the_prior_as_a_separate_requirement() -> None:
    from test_m7_text_planner import _config, _planner, _Recorder

    planned = _planner(_Recorder()).plan(
        "添加一个缓冲罐 V-101，添加一个缓冲罐 V-102，按离心泵标准接管把 V-101 接到 V-102",
        typesafe_config=_config(),
    )

    prior = next(row for row in planned.requirements if row.kind == "prior")
    assert prior.status == "fulfilled"
    assert prior.reason_code == "engineering_prior_expanded"
    assert prior.evidence["source"] == "approved_engineering_prior:pump_centrifugal_standard"
    assert len(prior.evidence["prior_fingerprint"]) == 64
    assert prior.object_ids


def test_pump_prior_materializes_commits_and_round_trips_undo_redo(tmp_path: Path) -> None:
    from agentcad.api_semantic_agent import _finalize_spec_layout
    from agentcad.engineering_priors import expand_engineering_priors
    from agentcad.m7_layout_materialization import (
        apply_materialized_layout,
        materialization_matches_document,
        materialize_canonical_layout,
    )
    from agentcad.models import CreateDocumentRequest
    from agentcad.service import DocumentService
    from agentcad.store import SQLiteDocumentStore

    expanded, _ = expand_engineering_priors(
        _connection_spec(), source="按离心泵标准接管连接", registry=SymbolRegistry()
    )
    layout = materialize_canonical_layout(
        _finalize_spec_layout(expanded), document_id="doc_prior"
    )
    service = DocumentService(SQLiteDocumentStore(tmp_path / "prior.db"), SymbolRegistry())
    created = service.create_document(CreateDocumentRequest(
        name="prior pump", width=layout.canvas_width, height=layout.canvas_height
    ))
    layout = layout.__class__(**{**layout.__dict__, "document_id": created.id})

    committed = apply_materialized_layout(service, layout, expected_revision=created.revision)

    assert committed.document.revision == 1
    assert materialization_matches_document(layout, committed.document) == []
    tap = next(
        element
        for element in committed.document.elements
        if element.type == "connector" and element.medium == "instrument"
    )
    assert tap.source.port_id == "tap_pt"
    assert tap.target.port_id == "process"
    assert service.audit.revision_evidence(created.id, 1).audit_record is not None
    assert service.undo(created.id, expected_revision=1).revision == 2
    assert service.redo(created.id, expected_revision=2).revision == 3


def _seed_distillation_db(tmp_path: Path):
    from agentcad.models import (
        AddElementOperation,
        ConnectorElement,
        ConnectorEndpoint,
        CreateDocumentRequest,
        Point,
        SymbolElement,
        TransactionRequest,
    )
    from agentcad.service import DocumentService
    from agentcad.store import SQLiteDocumentStore

    path = tmp_path / "distillation.db"
    service = DocumentService(SQLiteDocumentStore(path), SymbolRegistry())
    document_ids = []
    for suffix in ("A", "B"):
        created = service.create_document(CreateDocumentRequest(name=f"confirmed-{suffix}"))
        rows = [
            (f"source_{suffix}", f"V-{suffix}", "buffer_tank", 100.0),
            (f"pump_{suffix}", f"P-{suffix}", "centrifugal_pump", 300.0),
            (f"valve_{suffix}", f"X-{suffix}", "gate_valve", 500.0),
            (f"target_{suffix}", f"T-{suffix}", "buffer_tank", 700.0),
        ]
        symbols = [
            SymbolElement(
                id=element_id,
                symbol_key=symbol_key,
                position=Point(x=x, y=100.0),
                width=service.symbols.get(symbol_key).width,
                height=service.symbols.get(symbol_key).height,
                properties={"engineering_id": element_id, "tag": tag},
            )
            for element_id, tag, symbol_key, x in rows
        ]
        document = service.apply_transaction(
            created.id,
            TransactionRequest(
                expected_revision=created.revision,
                operations=[AddElementOperation(element=element) for element in symbols],
            ),
        ).document
        by_id = {element.id: element for element in document.elements}
        edge_rows = [
            (f"source_{suffix}", "out", f"pump_{suffix}", "suction"),
            (f"pump_{suffix}", "discharge", f"valve_{suffix}", "in"),
            (f"valve_{suffix}", "out", f"target_{suffix}", "in"),
        ]
        connectors = []
        for index, (source_id, source_port, target_id, target_port) in enumerate(edge_rows, start=1):
            source_point = service._symbol_port_point(by_id[source_id], source_port)
            target_point = service._symbol_port_point(by_id[target_id], target_port)
            connectors.append(
                ConnectorElement(
                    id=f"cn_{index}_{suffix}",
                    points=[source_point, target_point],
                    source=ConnectorEndpoint(
                        element_id=source_id, port_id=source_port, point=source_point
                    ),
                    target=ConnectorEndpoint(
                        element_id=target_id, port_id=target_port, point=target_point
                    ),
                    routing="manual",
                    medium="process",
                    nominal_diameter="DN50",
                    process_tag=f"PL-{suffix}",
                    flow_direction="forward",
                )
            )
        document = service.apply_transaction(
            created.id,
            TransactionRequest(
                expected_revision=document.revision,
                operations=[AddElementOperation(element=element) for element in connectors],
            ),
        ).document
        assert document.revision == 2
        document_ids.append(created.id)
    return path, document_ids


def test_distillation_counts_each_confirmed_source_once_and_never_activates_a_draft(tmp_path: Path) -> None:
    from agentcad.engineering_priors import (
        EngineeringPriorError,
        load_engineering_prior_library,
    )
    from agentcad.prior_distillation import distill_confirmed_documents

    database, document_ids = _seed_distillation_db(tmp_path)
    registry = SymbolRegistry()
    before = load_engineering_prior_library(registry=registry).fingerprint

    payload = distill_confirmed_documents(
        database, document_ids=[document_ids[0], document_ids[0], document_ids[1]]
    )

    (pattern,) = payload["patterns"]
    assert pattern["review_status"] == "candidate_draft"
    assert pattern["occurrences"] == 2
    assert [source["document_id"] for source in pattern["sources"]] == sorted(document_ids)
    assert pattern["sub_topology"]["insertions"]
    assert pattern["tag_examples"]
    draft_path = tmp_path / "candidate_patterns.draft.json"
    draft_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(EngineeringPriorError):
        load_engineering_prior_library(draft_path, registry=registry)
    assert load_engineering_prior_library(registry=registry).fingerprint == before


def test_distillation_requires_explicit_confirmed_document_ids(tmp_path: Path) -> None:
    from agentcad.prior_distillation import PriorDistillationError, distill_confirmed_documents

    database, _ = _seed_distillation_db(tmp_path)
    with pytest.raises(PriorDistillationError, match="confirmed_document"):
        distill_confirmed_documents(database, document_ids=[])
    with pytest.raises(PriorDistillationError, match="source"):
        distill_confirmed_documents(database, document_ids=["doc_does_not_exist"])


def test_distillation_cli_is_byte_reproducible_and_read_only(tmp_path: Path) -> None:
    import subprocess
    import sys

    database, document_ids = _seed_distillation_db(tmp_path)
    before = database.read_bytes()
    script = Path(__file__).parents[2] / "scripts" / "distill_pid_patterns.py"
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    for output in (first, second):
        subprocess.run(
            [
                sys.executable,
                str(script),
                "--database",
                str(database),
                "--document-id",
                *document_ids,
                "--out",
                str(output),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    assert first.read_bytes() == second.read_bytes()
    assert database.read_bytes() == before


def test_text_edit_uses_the_same_explicit_prior_expansion() -> None:
    from test_m7_text_edit import _editor, _Recorder
    from test_m7_text_planner import _config

    from agentcad.m7_diagram_spec import DiagramSpec, DiagramSystem

    base = DiagramSpec(
        systems=[DiagramSystem(system_id="S_main", name="主工艺")],
        entities=[
            _entity("el_source", "V-101", "buffer_tank"),
            _entity("el_target", "V-102", "buffer_tank"),
        ],
        connections=[],
    )

    planned = _editor(_Recorder()).plan_edit(
        "按离心泵标准接管把 V-101 接到 V-102",
        base_spec=base,
        typesafe_config=_config(),
    )

    assert len(planned.spec.entities) == 8
    assert len(planned.spec.connections) == 6
    prior = next(row for row in planned.requirements if row.kind == "prior")
    assert prior.evidence["source"] == "approved_engineering_prior:pump_centrifugal_standard"


def test_distillation_cli_refuses_to_overwrite_its_input_database(tmp_path: Path) -> None:
    import subprocess
    import sys

    database, document_ids = _seed_distillation_db(tmp_path)
    before = database.read_bytes()
    script = Path(__file__).parents[2] / "scripts" / "distill_pid_patterns.py"

    result = subprocess.run(
        [
            sys.executable,
            str(script),
            "--database",
            str(database),
            "--document-id",
            *document_ids,
            "--out",
            str(database),
        ],
        capture_output=True,
        text=True,
    )

    assert result.returncode != 0
    assert database.read_bytes() == before


@pytest.mark.parametrize(
    ("spec_factory", "source", "pattern_id", "peer_targets"),
    [
        (_connection_spec, "按离心泵标准接管连接", "pump_centrifugal_standard", None),
        (
            lambda: _connection_spec("off_page_connector_in", "off_page_connector_out"),
            "按双泵并联标准接管连接",
            "pump_parallel_ab_standard",
            None,
        ),
        (_connection_spec, "按控制阀标准旁路连接", "control_valve_bypass_standard", None),
        (
            lambda: __import__("agentcad.m7_diagram_spec", fromlist=["DiagramSpec", "DiagramSystem"]).DiagramSpec(
                systems=[__import__("agentcad.m7_diagram_spec", fromlist=["DiagramSystem"]).DiagramSystem(system_id="S_main", name="主工艺")],
                entities=[_entity("el_vessel", "V-102", "horizontal_vessel")],
            ),
            "为 V-102 配容器标准安全附件",
            "vessel_safety_standard",
            None,
        ),
        (
            lambda: _heat_exchanger_spec(with_boundaries=True),
            "为 E-101 配换热器标准公用工程",
            "heat_exchanger_utility_standard",
            {"utility_in": "doc_cw_source", "utility_out": "doc_cw_return"},
        ),
    ],
)
def test_every_approved_pattern_finalizes_and_materializes(
    spec_factory, source: str, pattern_id: str, peer_targets
) -> None:
    from agentcad.api_semantic_agent import _finalize_spec_layout
    from agentcad.m7_layout_materialization import (
        materialize_canonical_layout,
        materialize_canonical_layout_with_priors,
    )

    expanded, uses = expand_engineering_priors_for_test(
        spec_factory(), source, peer_targets
    )

    materializer = materialize_canonical_layout_with_priors if uses else materialize_canonical_layout
    layout = materializer(
        _finalize_spec_layout(expanded),
        document_id=f"doc_{pattern_id}",
        **({"prior_uses": uses} if uses else {}),
    )

    assert layout.rows
    assert uses[0].pattern_id == pattern_id


def expand_engineering_priors_for_test(spec, source: str, peer_targets):
    from agentcad.engineering_priors import expand_engineering_priors

    evidence = _utility_peer_bundle() if peer_targets is not None else {}
    return expand_engineering_priors(
        spec,
        source=source,
        registry=SymbolRegistry(),
        **evidence,
    )


def test_negated_prior_request_does_not_expand() -> None:
    from agentcad.engineering_priors import expand_engineering_priors

    spec = _connection_spec()
    expanded, uses = expand_engineering_priors(
        spec,
        source="不要按离心泵标准接管把 V-101 接到 V-102",
        registry=SymbolRegistry(),
    )

    assert expanded is spec
    assert uses == []


def test_prior_expansion_can_be_scoped_to_named_connections() -> None:
    from agentcad.engineering_priors import expand_engineering_priors
    from agentcad.m7_diagram_spec import DiagramConnection

    spec = _connection_spec()
    spec.connections.append(
        DiagramConnection(
            engineering_id="cn_new",
            source_engineering_id="el_target",
            target_engineering_id="el_source",
        )
    )

    expanded, uses = expand_engineering_priors(
        spec,
        source="按离心泵标准接管连接",
        registry=SymbolRegistry(),
        connection_ids={"cn_new"},
    )

    assert [use.source_connection_id for use in uses] == ["cn_new"]
    assert any(connection.engineering_id == "cn_1" for connection in expanded.connections)
    assert not any(connection.engineering_id == "cn_1_01" for connection in expanded.connections)


def test_text_edit_does_not_expand_unmentioned_existing_connections() -> None:
    from test_m7_text_edit import _editor, _Recorder
    from test_m7_text_planner import _config

    base = _connection_spec()
    base.entities.extend([
        _entity("el_v_c", "V-C", "buffer_tank"),
        _entity("el_v_d", "V-D", "buffer_tank"),
    ])

    planned = _editor(_Recorder()).plan_edit(
        "按离心泵标准接管把 V-C 接到 V-D",
        base_spec=base,
        typesafe_config=_config(),
    )

    assert len(planned.spec.entities) == 10
    assert [use.source_connection_id for use in planned.prior_uses] == ["cn_2"]
    assert any(connection.engineering_id == "cn_1" for connection in planned.spec.connections)


def test_entity_prior_expansion_is_idempotent_and_rejects_partial_state() -> None:
    from agentcad.engineering_priors import EngineeringPriorError, expand_engineering_priors
    from agentcad.m7_diagram_spec import DiagramSpec, DiagramSystem

    spec = DiagramSpec(
        systems=[DiagramSystem(system_id="S_main", name="主工艺")],
        entities=[_entity("el_vessel", "V-102", "horizontal_vessel")],
    )
    expanded, uses = expand_engineering_priors(
        spec, source="为 V-102 配容器标准安全附件", registry=SymbolRegistry()
    )
    assert len(uses) == 1

    repeated, repeated_uses = expand_engineering_priors(
        expanded, source="为 V-102 配容器标准安全附件", registry=SymbolRegistry()
    )
    assert repeated.model_dump_json() == expanded.model_dump_json()
    assert repeated_uses == []

    partial = expanded.model_copy(
        update={"connections": expanded.connections[:-1]}
    )
    with pytest.raises(EngineeringPriorError, match="partial prior expansion"):
        expand_engineering_priors(
            partial, source="为 V-102 配容器标准安全附件", registry=SymbolRegistry()
        )


def test_custom_prior_library_revalidates_status_and_fingerprint() -> None:
    from agentcad.engineering_priors import (
        EngineeringPriorError,
        expand_engineering_priors,
        load_engineering_prior_library,
    )

    registry = SymbolRegistry()
    library = load_engineering_prior_library(registry=registry)
    draft = library.patterns[0].model_copy(update={"review_status": "candidate_draft"})
    draft_library = library.model_copy(update={"patterns": (draft, *library.patterns[1:])})
    unsigned = draft_library.model_dump(mode="json", exclude_defaults=True)
    unsigned.pop("fingerprint")
    canonical = json.dumps(unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    draft_library = draft_library.model_copy(
        update={"fingerprint": hashlib.sha256(canonical.encode("utf-8")).hexdigest()}
    )
    with pytest.raises(EngineeringPriorError, match="approved_template"):
        expand_engineering_priors(
            _connection_spec(),
            source="按离心泵标准接管连接",
            registry=registry,
            library=draft_library,
        )

    with pytest.raises(EngineeringPriorError, match="fingerprint"):
        expand_engineering_priors(
            _connection_spec(),
            source="按离心泵标准接管连接",
            registry=registry,
            library=library.model_copy(update={"fingerprint": "0" * 64}),
        )


def _utility_peer_bundle():
    from agentcad.engineering_priors import UtilityPeerTarget
    from agentcad.models import Document, Point, SymbolElement

    target_document_id = "doc_heat_main"
    connection_id = "CW-LOOP-001"

    def peer(document_id: str, symbol_key: str):
        return Document(
            id=document_id,
            revision=2,
            elements=[
                SymbolElement(
                    id=f"{document_id}_opc",
                    symbol_key=symbol_key,
                    position=Point(x=0.0, y=0.0),
                    width=100.0,
                    height=50.0,
                    properties={
                        "target_document_id": target_document_id,
                        "connection_id": connection_id,
                    },
                )
            ],
        )

    return {
        "utility_peer_targets": {
            "utility_in": UtilityPeerTarget("doc_cw_source", connection_id, 2),
            "utility_out": UtilityPeerTarget("doc_cw_return", connection_id, 2),
        },
        "peer_documents": {
            "doc_cw_source": peer("doc_cw_source", "off_page_connector_out"),
            "doc_cw_return": peer("doc_cw_return", "off_page_connector_in"),
        },
        "target_document_id": target_document_id,
    }


def test_utility_peer_evidence_is_verified_and_materialized_into_local_opcs() -> None:
    from agentcad.api_semantic_agent import _finalize_spec_layout
    from agentcad.engineering_priors import EngineeringPriorError, expand_engineering_priors
    from agentcad.m7_layout_materialization import materialize_canonical_layout_with_priors

    bundle = _utility_peer_bundle()
    expanded, uses = expand_engineering_priors(
        _heat_exchanger_spec(with_boundaries=True),
        source="为 E-101 配换热器标准公用工程",
        registry=SymbolRegistry(),
        **bundle,
    )
    layout = materialize_canonical_layout_with_priors(
        _finalize_spec_layout(expanded), document_id="doc_heat_main", prior_uses=uses
    )
    symbols = {
        operation.element.properties["engineering_id"]: operation.element
        for operation in layout.operations
        if operation.op == "add_element" and operation.element.type == "symbol"
    }
    assert symbols["el_cw_in"].properties["target_document_id"] == "doc_cw_source"
    assert symbols["el_cw_out"].properties["target_document_id"] == "doc_cw_return"
    assert symbols["el_cw_in"].properties["connection_id"] == "CW-LOOP-001"

    stale = dict(bundle)
    stale["peer_documents"] = dict(bundle["peer_documents"])
    stale["peer_documents"]["doc_cw_source"] = stale["peer_documents"][
        "doc_cw_source"
    ].model_copy(update={"revision": 99})
    with pytest.raises(EngineeringPriorError, match="stale"):
        expand_engineering_priors(
            _heat_exchanger_spec(with_boundaries=True),
            source="为 E-101 配换热器标准公用工程",
            registry=SymbolRegistry(),
            **stale,
        )
