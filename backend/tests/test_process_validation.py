"""Phase 1A: clean-room process-engineering validation rules.

The fixtures are drawings, not mocks of the validator: every finding is observed through
the same canonical engine used by REST, MCP, CLI and the browser.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from agentcad.models import (
    ConnectorElement,
    ConnectorEndpoint,
    Document,
    Layer,
    Point,
    SymbolElement,
)
from agentcad.symbols import SymbolRegistry
from agentcad.validation_engine import run_validation
from agentcad.validation_models import Waiver
from agentcad.validation_profile import (
    ProfileLayer,
    RuleOverride,
    built_in_profile,
    resolve_profile,
)

_NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def registry() -> SymbolRegistry:
    return SymbolRegistry()


def _symbol(element_id: str, symbol_key: str, tag: str, x: float, y: float) -> SymbolElement:
    return SymbolElement(
        id=element_id,
        symbol_key=symbol_key,
        position=Point(x=x, y=y),
        width=60,
        height=60,
        label=tag,
        properties={"tag": tag},
    )


def _connector(
    element_id: str,
    source: tuple[str, str],
    target: tuple[str, str],
    *,
    flow: str = "forward",
    line_number: str = "DN50-PG-1001-CS",
) -> ConnectorElement:
    def endpoint(value: tuple[str, str]) -> ConnectorEndpoint:
        return ConnectorEndpoint(element_id=value[0], port_id=value[1], point=Point(x=0, y=0))

    return ConnectorElement(
        id=element_id,
        points=[Point(x=0, y=0), Point(x=100, y=0)],
        source=endpoint(source),
        target=endpoint(target),
        routing="manual",
        process_tag=line_number,
        medium="water",
        nominal_diameter="DN50",
        flow_direction=flow,
    )


def _document(elements: list) -> Document:
    return Document(
        id="doc_process_rules",
        name="Process rules fixture",
        revision=1,
        layers=[Layer(id="layer_default", name="Process")],
        elements=elements,
    )


def _issues(document: Document, registry: SymbolRegistry, code: str, profile=None):
    profile = profile or resolve_profile(built_in_profile())
    result = run_validation(document, registry, profile, now=_NOW)
    return [issue for issue in result.issues if issue.code == code], result


def _profile_with(rule_id: str, **changes):
    profile = built_in_profile().model_copy(
        update={
            "profile_id": "process-test",
            "layers": [ProfileLayer(layer="standard", source="test", rules=[RuleOverride(rule_id=rule_id, **changes)])],
        }
    )
    return resolve_profile(profile)


def test_isa_instrument_tag_format_accepts_common_loop_tags(registry) -> None:
    document = _document([
        _symbol("pi", "pressure_indicator", "PI-101", 0, 0),
        _symbol("tt", "temperature_transmitter", "TT-102", 200, 0),
    ])
    issues, _ = _issues(document, registry, "ISA_INSTRUMENT_TAG_FORMAT")
    assert issues == []


def test_isa_instrument_tag_format_rejects_a_non_instrument_tag(registry) -> None:
    document = _document([_symbol("pi", "pressure_indicator", "9I-101", 0, 0)])
    issues, _ = _issues(document, registry, "ISA_INSTRUMENT_TAG_FORMAT")
    assert len(issues) == 1
    assert issues[0].severity == "warning"
    assert issues[0].rule_id == "process-engineering.ISA_INSTRUMENT_TAG_FORMAT"
    assert issues[0].element_ids == ["pi"]


def test_process_rule_profile_can_raise_severity(registry) -> None:
    document = _document([_symbol("pi", "pressure_indicator", "9I-101", 0, 0)])
    profile = _profile_with("process-engineering.ISA_INSTRUMENT_TAG_FORMAT", severity="error")
    issues, _ = _issues(document, registry, "ISA_INSTRUMENT_TAG_FORMAT", profile)
    assert [issue.severity for issue in issues] == ["error"]


def test_process_rule_profile_can_replace_the_tag_pattern(registry) -> None:
    document = _document([_symbol("pi", "pressure_indicator", "PI-101", 0, 0)])
    profile = _profile_with("process-engineering.ISA_INSTRUMENT_TAG_FORMAT", pattern=r"^PI-\d{3}$")
    issues, _ = _issues(document, registry, "ISA_INSTRUMENT_TAG_FORMAT", profile)
    assert issues == []


def test_instrument_loop_accepts_one_measured_variable(registry) -> None:
    document = _document([
        _symbol("pt", "pressure_indicator", "PT-101", 0, 0),
        _symbol("pi", "pressure_indicator", "PI-101", 200, 0),
    ])
    issues, _ = _issues(document, registry, "INSTRUMENT_LOOP_INCONSISTENT")
    assert issues == []


def test_instrument_loop_rejects_mixed_measured_variables(registry) -> None:
    document = _document([
        _symbol("pt", "pressure_indicator", "PT-101", 0, 0),
        _symbol("fcv", "control_valve", "FCV-101", 200, 0),
    ])
    issues, _ = _issues(document, registry, "INSTRUMENT_LOOP_INCONSISTENT")
    assert len(issues) == 1
    assert set(issues[0].element_ids) == {"pt", "fcv"}


def test_pressure_vessel_requires_a_pressure_measurement(registry) -> None:
    document = _document([_symbol("vessel", "buffer_tank", "V-101", 0, 0)])
    issues, _ = _issues(document, registry, "VESSEL_MISSING_PRESSURE_INSTRUMENT")
    assert len(issues) == 1
    assert issues[0].severity == "info"


def test_pressure_vessel_accepts_a_connected_pressure_indicator(registry) -> None:
    document = _document([
        _symbol("vessel", "buffer_tank", "V-101", 0, 0),
        _symbol("pi", "pressure_indicator", "PI-101", 200, 0),
        _connector("tap", ("vessel", "tap_pt"), ("pi", "process"), flow="none"),
    ])
    issues, _ = _issues(document, registry, "VESSEL_MISSING_PRESSURE_INSTRUMENT")
    assert issues == []


def test_pressure_vessel_requires_relief_protection(registry) -> None:
    document = _document([_symbol("vessel", "buffer_tank", "V-101", 0, 0)])
    issues, _ = _issues(document, registry, "VESSEL_MISSING_RELIEF_PROTECTION")
    assert len(issues) == 1


def test_pressure_vessel_accepts_a_connected_relief_valve(registry) -> None:
    document = _document([
        _symbol("vessel", "buffer_tank", "V-101", 0, 0),
        _symbol("psv", "safety_relief_valve", "PSV-101", 200, 0),
        _connector("relief", ("vessel", "tap_pt"), ("psv", "inlet"), flow="none"),
    ])
    issues, _ = _issues(document, registry, "VESSEL_MISSING_RELIEF_PROTECTION")
    assert issues == []


def test_pump_discharge_requires_a_check_valve(registry) -> None:
    document = _document([
        _symbol("pump", "centrifugal_pump", "P-101", 0, 0),
        _symbol("valve", "ball_valve", "XV-101", 200, 0),
        _connector("discharge", ("pump", "discharge"), ("valve", "in")),
    ])
    issues, _ = _issues(document, registry, "PUMP_DISCHARGE_MISSING_CHECK_VALVE")
    assert len(issues) == 1


def test_pump_discharge_accepts_a_check_valve(registry) -> None:
    document = _document([
        _symbol("pump", "centrifugal_pump", "P-101", 0, 0),
        _symbol("valve", "check_valve", "CV-101", 200, 0),
        _connector("discharge", ("pump", "discharge"), ("valve", "in")),
    ])
    issues, _ = _issues(document, registry, "PUMP_DISCHARGE_MISSING_CHECK_VALVE")
    assert issues == []


def test_check_valve_flow_conflict_combines_ports_connector_and_arrow(registry) -> None:
    document = _document([
        _symbol("pump", "centrifugal_pump", "P-101", 0, 0),
        _symbol("valve", "check_valve", "CV-101", 200, 0),
        _connector("discharge", ("pump", "discharge"), ("valve", "in")),
        _connector("outlet", ("valve", "out"), ("pump", "suction"), flow="reverse"),
    ])
    issues, _ = _issues(document, registry, "CHECK_VALVE_FLOW_CONFLICT")
    assert len(issues) == 1
    assert issues[0].severity == "error"
    assert issues[0].details["connector_flow_direction"] == "reverse"
    assert issues[0].details["port_flow_direction"] == "forward"
    assert issues[0].details["symbol_tip_direction"] == "toward_outlet"


def test_check_valve_flow_conflict_allows_aligned_three_layer_direction(registry) -> None:
    document = _document([
        _symbol("pump", "centrifugal_pump", "P-101", 0, 0),
        _symbol("valve", "check_valve", "CV-101", 200, 0),
        _connector("discharge", ("pump", "discharge"), ("valve", "in")),
        _connector("outlet", ("valve", "out"), ("pump", "suction"), flow="forward"),
    ])
    issues, _ = _issues(document, registry, "CHECK_VALVE_FLOW_CONFLICT")
    assert issues == []


def test_line_number_format_accepts_project_style_numbers(registry) -> None:
    document = _document([
        _symbol("pump", "centrifugal_pump", "P-101", 0, 0),
        _symbol("valve", "check_valve", "CV-101", 200, 0),
        _connector("line", ("pump", "discharge"), ("valve", "in"), line_number="DN50-PG-1001-CS"),
    ])
    issues, _ = _issues(document, registry, "LINE_NUMBER_FORMAT_INVALID")
    assert issues == []


def test_line_number_format_rejects_unstructured_text(registry) -> None:
    document = _document([
        _symbol("pump", "centrifugal_pump", "P-101", 0, 0),
        _symbol("valve", "check_valve", "CV-101", 200, 0),
        _connector("line", ("pump", "discharge"), ("valve", "in"), line_number="not a line number"),
    ])
    issues, _ = _issues(document, registry, "LINE_NUMBER_FORMAT_INVALID")
    assert len(issues) == 1
    assert issues[0].severity == "info"


def test_line_number_profile_pattern_is_enforced(registry) -> None:
    document = _document([
        _symbol("pump", "centrifugal_pump", "P-101", 0, 0),
        _symbol("valve", "check_valve", "CV-101", 200, 0),
        _connector("line", ("pump", "discharge"), ("valve", "in"), line_number="DN50-PG-1001-CS"),
    ])
    profile = _profile_with("process-engineering.LINE_NUMBER_FORMAT_INVALID", pattern=r"^L-\d{4}$")
    issues, _ = _issues(document, registry, "LINE_NUMBER_FORMAT_INVALID", profile)
    assert len(issues) == 1


def test_waiver_annotates_process_finding_without_deleting_it(registry) -> None:
    document = _document([_symbol("pi", "pressure_indicator", "9I-101", 0, 0)])
    waiver = Waiver(
        waiver_id="wv-process-1",
        rule_id="process-engineering.ISA_INSTRUMENT_TAG_FORMAT",
        actor="reviewer",
        reason="Legacy tag retained for this revision",
        granted_at=_NOW,
    )
    profile = built_in_profile().model_copy(update={"waivers": [waiver]})
    issues, _ = _issues(document, registry, "ISA_INSTRUMENT_TAG_FORMAT", resolve_profile(profile))
    assert len(issues) == 1
    assert issues[0].waiver_status == "waived"
    assert issues[0].waiver is not None
    assert issues[0].waiver.actor == "reviewer"


def test_process_profile_rejects_an_invalid_pattern() -> None:
    from agentcad.validation_profile import ProfileError

    with pytest.raises(ProfileError) as raised:
        _profile_with("process-engineering.ISA_INSTRUMENT_TAG_FORMAT", pattern="[")
    assert raised.value.code == "profile_pattern_invalid"


def test_process_profile_pattern_cannot_target_an_unrelated_rule() -> None:
    from agentcad.validation_profile import ProfileError

    with pytest.raises(ProfileError) as raised:
        _profile_with("diagram-quality.NODE_OVERLAP", pattern=".*")
    assert raised.value.code == "profile_pattern_not_configurable"


def test_check_valve_flow_conflict_reads_the_symbol_tip_geometry(tmp_path) -> None:
    import json
    from pathlib import Path

    from agentcad.symbols import SymbolRegistry

    source = json.loads(
        (Path(__file__).parents[1] / "agentcad" / "data" / "standard_symbols.json").read_text()
    )
    valve = next(item for item in source["symbols"] if item["key"] == "check_valve")
    valve = dict(valve)
    valve["key"] = "reversed_check_valve"
    valve["shapes"] = [dict(shape) for shape in valve["shapes"]]
    triangle = next(shape for shape in valve["shapes"] if shape["type"] == "polyline")
    triangle["points"] = [[58, 13], [40, 25], [58, 37]]
    extension = tmp_path / "reversed.json"
    extension.write_text(json.dumps({"symbols": [valve]}), encoding="utf-8")
    registry = SymbolRegistry(search_paths=[extension])
    document = _document([
        _symbol("pump", "centrifugal_pump", "P-101", 0, 0),
        _symbol("valve", "reversed_check_valve", "CV-101", 200, 0),
        _connector("discharge", ("pump", "discharge"), ("valve", "in")),
        _connector("outlet", ("valve", "out"), ("pump", "suction"), flow="forward"),
    ])
    issues, _ = _issues(document, registry, "CHECK_VALVE_FLOW_CONFLICT")
    assert len(issues) == 1
    assert issues[0].details["symbol_tip_direction"] == "opposite_outlet"
