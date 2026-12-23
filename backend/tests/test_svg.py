from agentcad.models import Document, JunctionElement, Point
from agentcad.svg import render_svg
from agentcad.symbols import SymbolRegistry


def test_junction_is_preserved_in_svg_export():
    document = Document(
        name="Export junction",
        elements=[
            JunctionElement(
                id="junction_svg",
                position=Point(x=240, y=160),
                radius=5,
                label="J-101",
            )
        ],
    )

    svg = render_svg(document, SymbolRegistry())

    assert 'data-element-type="junction"' in svg
    assert 'id="junction_svg"' in svg
    assert '>J-101</text>' in svg


def test_junction_uses_a_solid_black_dot_for_default_and_dttn_profiles():
    for metadata in ({}, {"cad_profile": "dttn"}):
        document = Document(
            name="Black junction",
            metadata=metadata,
            elements=[JunctionElement(id="black_junction", position=Point(x=40, y=40))],
        )

        svg = render_svg(document, SymbolRegistry())

        assert 'data-element-type="junction"' in svg
        assert 'fill="#000000"' in svg
        assert 'stroke="#000000"' in svg
        assert 'fill="#111827"' not in svg
        assert 'stroke="#111827"' not in svg


def test_multiline_text_exports_tspans_with_shared_anchor_and_line_step():
    from agentcad.models import TextElement

    document = Document(
        name="Multiline annotation",
        elements=[
            TextElement(
                id="multiline",
                position=Point(x=100, y=100),
                text="第一行\nsecond",
                font_size=12,
                anchor="middle",
            )
        ],
    )
    svg = render_svg(document, SymbolRegistry())
    assert svg.count("<tspan") == 2
    assert '<tspan x="100.0" dy="0">第一行</tspan>' in svg
    assert '<tspan x="100.0" dy="16.2">second</tspan>' in svg


def test_isa_bubble_mount_distinguishes_local_panel_dcs_and_sis():
    from xml.etree import ElementTree

    from agentcad.models import SymbolElement

    registry = SymbolRegistry()
    for mount, expect_bar, expect_rect, expect_diamond in (
        ("local", False, False, False),
        ("panel", True, False, False),
        ("dcs", True, True, False),
        ("sis", True, True, True),
    ):
        el = SymbolElement(
            id=f"inst_{mount}",
            symbol_key="pressure_indicator",
            position=Point(x=40, y=40),
            width=36,
            height=42,
            metadata={"isa_bubble": {"func": "PI", "loop": "101", "mount": mount}},
        )
        root = ElementTree.fromstring(render_svg(Document(elements=[el]), registry))
        group = next(
            node
            for node in root.iter()
            if node.tag.rsplit("}", 1)[-1] == "g" and node.attrib.get("id") == el.id
        )
        lines = [n for n in group if n.tag.rsplit("}", 1)[-1] == "line"]
        dividers = [n for n in lines if n.attrib.get("y1") == n.attrib.get("y2") == "17"]
        assert bool(dividers) is expect_bar, mount
        rects = [n for n in group if n.tag.rsplit("}", 1)[-1] == "rect"]
        assert bool(rects) is expect_rect, mount
        polygons = [n for n in group if n.tag.rsplit("}", 1)[-1] == "polygon"]
        assert bool(polygons) is expect_diamond, mount

    local_no_loop = SymbolElement(
        id="inst_local_sample",
        symbol_key="pressure_indicator",
        position=Point(x=40, y=40),
        width=36,
        height=42,
        metadata={"isa_bubble": {"func": "PI", "loop": "", "mount": "local"}},
    )
    root = ElementTree.fromstring(render_svg(Document(elements=[local_no_loop]), registry))
    texts = [n for n in root.iter() if n.tag.rsplit("}", 1)[-1] == "text"]
    assert len(texts) == 1 and texts[0].text == "PI"
    assert float(texts[0].attrib["y"]) > 17.0
