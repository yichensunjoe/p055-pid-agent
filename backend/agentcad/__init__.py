"""P&ID-Agent core package (legacy import name: agentcad)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

__version__ = "2.1.0-alpha.1"

__all__ = [
    "__version__",
    "BoundaryPenetrationSpec",
    "ColumnOverrideSpec",
    "DoorSpec",
    "EquipmentItemSpec",
    "PipeRackSpec",
    "PlantLayoutIssue",
    "PlantLayoutSpec",
    "PlantLayoutValidationReport",
    "RoomSpec",
    "TrenchSpec",
    "WallSleeveSpec",
    "WallSpec",
    "build_dttn_offgas_plant_layout_spec",
    "compose_dttn_plant_layout_sheet",
    "validate_plant_layout",
]

_PLANT_LAYOUT_EXPORTS = set(__all__) - {"__version__"}

if TYPE_CHECKING:
    from .plant_layout_composer import (
        BoundaryPenetrationSpec,
        ColumnOverrideSpec,
        DoorSpec,
        EquipmentItemSpec,
        PipeRackSpec,
        PlantLayoutIssue,
        PlantLayoutSpec,
        PlantLayoutValidationReport,
        RoomSpec,
        TrenchSpec,
        WallSleeveSpec,
        WallSpec,
        build_dttn_offgas_plant_layout_spec,
        compose_dttn_plant_layout_sheet,
        validate_plant_layout,
    )


def __getattr__(name: str) -> Any:
    if name in _PLANT_LAYOUT_EXPORTS:
        from . import plant_layout_composer

        return getattr(plant_layout_composer, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
