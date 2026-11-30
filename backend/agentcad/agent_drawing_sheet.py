"""Compatibility shim for the governed Agent sheet composer."""

from .engineering_sheet_composer import (
    AgentDrawingSheet,
    _bounds,
    _line_captions,
    _width,
    _wrap,
    build_agent_drawing_sheet,
)

__all__ = [
    "AgentDrawingSheet",
    "_bounds",
    "_line_captions",
    "_width",
    "_wrap",
    "build_agent_drawing_sheet",
]
