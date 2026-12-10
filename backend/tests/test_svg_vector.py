from __future__ import annotations

import pytest

from agentcad.svg_vector import SvgImportError, parse_svg_document


def _geometry(document, ref):
    return next(item for item in document.geometry if item.ref == ref)


def test_utf16_namespaced_svg_uses_dimensions_when_viewbox_is_missing() -> None:
    payload = """<?xml version="1.0" encoding="UTF-16"?>
      <svg xmlns="http://www.w3.org/2000/svg" width="120" height="80">
        <rect id="tank" x="10" y="20" width="30" height="40" />
      </svg>""".encode("utf-16")

    document = parse_svg_document(payload)

    assert document.view_box == (0.0, 0.0, 120.0, 80.0)
    assert len(document.geometry) == 1
    assert document.geometry[0].ref == "tank"
    assert document.geometry[0].bounds == (10.0, 20.0, 40.0, 60.0)
    assert document.issues == ()


@pytest.mark.parametrize(
    ("transform", "expected"),
    [
        ("translate(10 20)", (11.0, 21.0)),
        ("matrix(1 0 0 1 10 20)", (11.0, 21.0)),
        ("scale(2 3)", (2.0, 3.0)),
        ("rotate(90)", (-1.0, 1.0)),
        ("rotate(90 1 0)", (0.0, 0.0)),
        ("skewX(45)", (2.0, 1.0)),
        ("skewY(45)", (1.0, 2.0)),
        ("translate(10 20) scale(2) rotate(90)", (8.0, 22.0)),
    ],
)
def test_affine_transforms_compose_in_svg_order(transform: str, expected: tuple[float, float]) -> None:
    document = parse_svg_document(
        f'<svg viewBox="0 0 100 100"><line id="line" x1="1" y1="1" x2="2" y2="1" transform="{transform}" /></svg>'.encode()
    )

    geometry = _geometry(document, "line")
    assert geometry.points[0] == pytest.approx(expected)
    assert geometry.traceable is True


def test_path_sampling_preserves_relative_curve_and_arc_endpoints() -> None:
    document = parse_svg_document(
        b'''<svg viewBox="0 0 200 100"><g transform="scale(2)">
          <path id="process" d="M 10 10 l 10 0 q 10 10 20 0 c 0 20 10 20 10 0 a 5 5 0 0 1 10 0" />
          <path id="closed" d="M0 0 L10 0 L10 10 Z" />
          <path id="multi" d="M0 0 L5 0 M10 10 L15 10" />
        </g></svg>'''
    )

    process = _geometry(document, "process")
    assert process.points[0] == pytest.approx((20.0, 20.0))
    assert process.points[-1] == pytest.approx((120.0, 20.0))
    assert process.bounds[0] == pytest.approx(20.0)
    assert process.bounds[2] == pytest.approx(120.0)
    assert process.traceable is True
    assert _geometry(document, "closed").closed is True
    assert _geometry(document, "closed").traceable is False
    assert _geometry(document, "multi").traceable is False


def test_text_tspans_inherit_inline_styles_and_transform() -> None:
    document = parse_svg_document(
        b'''<svg viewBox="0 0 200 100">
          <g style="font-size:20px;text-anchor:middle" transform="translate(5 5)">
            <text id="tag" x="50" y="40"><tspan x="50" y="40">P-101</tspan><tspan x="50" dy="20">Feed pump</tspan></text>
          </g>
        </svg>'''
    )

    text = document.texts[0]
    assert text.ref == "tag"
    assert text.text == "P-101 Feed pump"
    assert text.anchor == pytest.approx((55.0, 45.0))
    assert text.font_size == 20.0
    assert text.text_anchor == "middle"
    assert text.bounds is not None
    assert text.bounds[0] == pytest.approx(55.0 - 54.0)
    assert text.bounds[2] == pytest.approx(55.0 + 54.0)


def test_local_use_expands_referenced_geometry_once() -> None:
    document = parse_svg_document(
        b'''<svg viewBox="0 0 100 100">
          <defs><g id="valve"><rect id="body" x="1" y="2" width="3" height="4" /></g></defs>
          <use id="instance" href="#valve" transform="translate(10 20)" />
        </svg>'''
    )

    assert len(document.geometry) == 1
    geometry = document.geometry[0]
    assert geometry.ref == "instance/body"
    assert geometry.bounds == (11.0, 22.0, 14.0, 26.0)
    assert document.issues == ()


def test_use_cycle_is_a_located_issue_not_recursion() -> None:
    document = parse_svg_document(
        b'''<svg viewBox="0 0 100 100"><defs><use id="a" href="#b" /><use id="b" href="#a" /></defs><use id="root" href="#a" /></svg>'''
    )

    assert document.geometry == ()
    assert [(issue.code, issue.ref) for issue in document.issues] == [("svg_use_cycle", "root")]


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        (b"<html><body>Wikimedia Error</body></html>", "svg_schema_invalid"),
        (b"<!DOCTYPE html><html><body>Wikimedia Error</body></html>", "svg_schema_invalid"),
        (b"<svg><broken></svg>", "svg_xml_invalid"),
        (b'<!DOCTYPE svg [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><svg />', "xxe_not_allowed"),
        (b"<svg viewBox=\"0 0 nope 20\" />", "svg_viewbox_invalid"),
    ],
)
def test_invalid_xml_and_security_inputs_are_refused(payload: bytes, code: str) -> None:
    with pytest.raises(SvgImportError) as raised:
        parse_svg_document(payload)
    assert raised.value.code == code


def test_invalid_path_and_transform_are_issues_without_fake_geometry() -> None:
    document = parse_svg_document(
        b'''<svg viewBox="0 0 100 100">
          <path id="bad-path" d="M 1 2 L" />
          <rect id="bad-transform" x="0" y="0" width="2" height="2" transform="rotate(no-op)" />
          <circle id="good" cx="5" cy="5" r="1" />
        </svg>'''
    )

    assert [item.ref for item in document.geometry] == ["good"]
    assert {(issue.code, issue.ref) for issue in document.issues} == {
        ("svg_path_invalid", "bad-path"),
        ("svg_transform_invalid", "bad-transform"),
    }


def test_external_use_stylesheet_and_unknown_visible_elements_are_explicit_limitations() -> None:
    document = parse_svg_document(
        b'''<svg viewBox="0 0 100 100"><style>.hidden { display:none }</style>
          <use id="external" href="https://example.com/a.svg#x" />
          <video id="video" />
        </svg>'''
    )

    assert document.geometry == ()
    assert {(issue.code, issue.ref) for issue in document.issues} == {
        ("svg_stylesheet_unsupported", "/svg/style[0]"),
        ("svg_use_external", "external"),
        ("svg_element_unsupported", "video"),
    }


def test_native_connector_attributes_and_decorative_geometry_survive() -> None:
    document = parse_svg_document(
        b'''<svg viewBox="0 0 100 100">
          <polyline id="cn" points="0,0 10,0" data-source-element-id="pump" data-target-element-id="tank" data-flow-direction="forward" />
          <polygon id="arrow" points="0,0 2,1 0,2" data-arrow-for="cn" />
          <path id="jump" d="M0 0 Q1 1 2 0" data-jump-for="cn" />
        </svg>'''
    )

    connector = _geometry(document, "cn")
    assert connector.source_element_id == "pump"
    assert connector.target_element_id == "tank"
    assert connector.flow_direction == "forward"
    assert connector.traceable is True
    assert _geometry(document, "arrow").decorative is True
    assert _geometry(document, "arrow").traceable is False
    assert _geometry(document, "jump").decorative is True
    assert _geometry(document, "jump").traceable is False


def test_foreign_root_namespace_is_rejected() -> None:
    with pytest.raises(SvgImportError) as raised:
        parse_svg_document(b'<svg xmlns="urn:not-svg" viewBox="0 0 10 10"><rect id="r" width="1" height="1" /></svg>')
    assert raised.value.code == "svg_namespace_invalid"


def test_foreign_visible_child_is_an_issue_not_svg_geometry() -> None:
    document = parse_svg_document(
        b'''<svg viewBox="0 0 20 20"><rect id="good" width="2" height="2" /><rect xmlns="urn:not-svg" id="foreign" width="3" height="3" /></svg>'''
    )
    assert [item.ref for item in document.geometry] == ["good"]
    assert [(issue.code, issue.ref) for issue in document.issues] == [("svg_namespace_unsupported", "foreign")]


@pytest.mark.parametrize(
    ("payload", "code", "ref"),
    [
        (b'<svg viewBox="0 0 10 10"><rect id="r" width="10junk" height="2" /></svg>', "svg_geometry_invalid", "r"),
        (b'<svg viewBox="0 0 20 20"><line id="l" x1="0" y1="0" x2="2" y2="2" transform="translate(10 junk 20)" /></svg>', "svg_transform_invalid", "l"),
        (b'<svg viewBox="0 0 20 20"><path id="p" d="M0 0 L10 0 junk L20 0" /></svg>', "svg_path_invalid", "p"),
    ],
)
def test_mixed_valid_and_invalid_numeric_tokens_never_create_geometry(payload: bytes, code: str, ref: str) -> None:
    document = parse_svg_document(payload)
    assert document.geometry == ()
    assert [(issue.code, issue.ref) for issue in document.issues] == [(code, ref)]


def test_viewbox_with_embedded_garbage_is_rejected() -> None:
    with pytest.raises(SvgImportError) as raised:
        parse_svg_document(b'<svg viewBox="0 0 nope 100 100" />')
    assert raised.value.code == "svg_viewbox_invalid"


def test_compact_signed_coordinate_lists_remain_valid() -> None:
    document = parse_svg_document(
        b'<svg viewBox="0 0 30 30"><polyline id="p" points="0,0 10-10 20,20" /></svg>'
    )
    assert document.geometry[0].points == ((0.0, 0.0), (10.0, -10.0), (20.0, 20.0))


def test_inline_tspan_runs_and_tails_preserve_exact_text() -> None:
    document = parse_svg_document(
        b'''<svg viewBox="0 0 100 100">
          <text id="inline" x="0" y="10">P<tspan>001</tspan></text>
          <text id="tail" x="0" y="20">P<tspan>-</tspan>001</text>
          <text id="nested" x="0" y="30">P<tspan><tspan>001</tspan>X</tspan>Y</text>
        </svg>'''
    )

    assert {text.ref: text.text for text in document.texts} == {
        "inline": "P001",
        "tail": "P-001",
        "nested": "P001XY",
    }


def test_positioned_tspan_uses_its_own_font_style() -> None:
    document = parse_svg_document(
        b'''<svg viewBox="0 0 100 100"><text id="tag" x="10" y="10" style="font-size:10px">
          <tspan>P</tspan><tspan x="20" y="30" style="font-size:20px">001</tspan>
        </text></svg>'''
    )

    text = document.texts[0]
    assert text.text == "P 001"
    assert text.font_size == 10.0
    assert text.anchor == (10.0, 10.0)
    assert text.bounds[1] == pytest.approx(0.0)
    assert text.bounds[3] == pytest.approx(36.0)


def test_display_none_important_is_not_visible_geometry() -> None:
    document = parse_svg_document(
        b'<svg viewBox="0 0 20 20"><rect id="hidden" width="2" height="2" style="display:none !important" /></svg>'
    )
    assert document.geometry == ()


def test_symbol_use_with_viewport_is_explicitly_unsupported() -> None:
    document = parse_svg_document(
        b'''<svg viewBox="0 0 100 100"><defs><symbol id="s" viewBox="0 0 10 10"><rect id="r" width="10" height="10" /></symbol></defs>
          <use id="instance" href="#s" width="20" height="20" />
        </svg>'''
    )
    assert document.geometry == ()
    assert [(issue.code, issue.ref) for issue in document.issues] == [
        ("svg_use_viewport_unsupported", "instance")
    ]


def test_source_payload_limit_is_a_coded_refusal(monkeypatch) -> None:
    monkeypatch.setattr("agentcad.svg_vector.SVG_MAX_SOURCE_BYTES", 8, raising=False)
    with pytest.raises(SvgImportError) as raised:
        parse_svg_document(b'<svg viewBox="0 0 10 10" />')
    assert raised.value.code == "svg_payload_too_large"


def test_xml_node_and_depth_limits_are_coded_refusals(monkeypatch) -> None:
    payload = b'<svg viewBox="0 0 10 10"><rect width="1" height="1" /></svg>'
    monkeypatch.setattr("agentcad.svg_vector.SVG_MAX_XML_NODES", 1, raising=False)
    with pytest.raises(SvgImportError) as raised:
        parse_svg_document(payload)
    assert raised.value.code == "svg_xml_node_limit"

    monkeypatch.setattr("agentcad.svg_vector.SVG_MAX_XML_NODES", 100, raising=False)
    monkeypatch.setattr("agentcad.svg_vector.SVG_MAX_XML_DEPTH", 1, raising=False)
    with pytest.raises(SvgImportError) as raised:
        parse_svg_document(payload)
    assert raised.value.code == "svg_xml_depth_limit"


def _nested_use_payload() -> bytes:
    return b'''<svg viewBox="0 0 10 10"><defs>
      <g id="g0"><rect width="1" height="1" /></g>
      <g id="g1"><use href="#g0" /><use href="#g0" /></g>
      <g id="g2"><use href="#g1" /><use href="#g1" /></g>
    </defs><use id="root" href="#g2" /></svg>'''


def test_use_expansion_limit_stops_recursive_fanout(monkeypatch) -> None:
    monkeypatch.setattr("agentcad.svg_vector.SVG_MAX_USE_EXPANSIONS", 4, raising=False)
    with pytest.raises(SvgImportError) as raised:
        parse_svg_document(_nested_use_payload())
    assert raised.value.code == "svg_use_expansion_limit"


def test_expanded_geometry_limit_stops_large_inputs(monkeypatch) -> None:
    monkeypatch.setattr("agentcad.svg_vector.SVG_MAX_EXPANDED_GEOMETRY", 3, raising=False)
    with pytest.raises(SvgImportError) as raised:
        parse_svg_document(_nested_use_payload())
    assert raised.value.code == "svg_geometry_limit"


def test_use_depth_limit_stops_long_reference_chains(monkeypatch) -> None:
    monkeypatch.setattr("agentcad.svg_vector.SVG_MAX_USE_DEPTH", 2, raising=False)
    with pytest.raises(SvgImportError) as raised:
        parse_svg_document(_nested_use_payload())
    assert raised.value.code == "svg_use_depth_limit"
