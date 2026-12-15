"""Compatibility shim and re-exports for the governed DTTN Agent sheet composer."""

from .engineering_sheet_composer import (
    AgentDrawingSheet,
    DttnFrameGeometry,
    DttnIndexEntry,
    _bounds,
    _line_captions,
    _width,
    _wrap,
    build_agent_drawing_sheet,
    compose_dttn_drawing_index_sheet,
    compose_dttn_symbol_legend_sheet,
    dttn_frame_geometry,
    dttn_zone_for_point,
    engineering_frame,
)

__all__ = [
    "AgentDrawingSheet",
    "DttnFrameGeometry",
    "DttnIndexEntry",
    "_bounds",
    "_line_captions",
    "_width",
    "_wrap",
    "build_agent_drawing_sheet",
    "compose_dttn_drawing_index_sheet",
    "compose_dttn_symbol_legend_sheet",
    "dttn_frame_geometry",
    "dttn_zone_for_point",
    "engineering_frame",
]
