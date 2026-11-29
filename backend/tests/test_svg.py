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
