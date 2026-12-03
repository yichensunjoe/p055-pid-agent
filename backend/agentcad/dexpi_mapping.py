"""Clean-room DEXPI component mapping for AgentCAD engineering objects."""

from __future__ import annotations

_RDL = "http://data.posccaesar.org/rdl/"

#: Public DEXPI class names; unknown AgentCAD keys degrade explicitly to Custom* with
#: the original key preserved in GenericAttributes.
EQUIPMENT_MAP: dict[str, tuple[str, str]] = {
    "buffer_tank": ("Tank", "Tank"),
    "horizontal_vessel": ("Vessel", "Vessel"),
    "separator_vessel": ("ProcessColumn", "ProcessColumn"),
    "reactor_vessel": ("Reactor", "Reactor"),
    "drain_vessel": ("Vessel", "Vessel"),
    "open_tank": ("Tank", "Tank"),
    "centrifugal_pump": ("CentrifugalPump", "CentrifugalPump"),
    "positive_displacement_pump": ("PositiveDisplacementPump", "PositiveDisplacementPump"),
    "screw_pump": ("PositiveDisplacementPump", "PositiveDisplacementPump"),
    "vacuum_pump": ("VacuumPump", "VacuumPump"),
    "booster_pump": ("CentrifugalPump", "CentrifugalPump"),
    "heat_exchanger": ("ShellAndTubeHeatExchanger", "ShellAndTubeHeatExchanger"),
    "heat_exchanger_horizontal_shell": ("ShellAndTubeHeatExchanger", "ShellAndTubeHeatExchanger"),
    "distillation_column": ("ProcessColumn", "ProcessColumn"),
    "fractionation_column": ("ProcessColumn", "ProcessColumn"),
}
VALVE_MAP: dict[str, str] = {
    "gate_valve": "GateValve",
    "globe_valve": "GlobeValve",
    "ball_valve": "BallValve",
    "butterfly_valve": "ButterflyValve",
    "check_valve": "CheckValve",
    "plug_valve": "PlugValve",
    "needle_valve": "NeedleValve",
    "control_valve": "ControlValve",
    "safety_relief_valve": "SafetyValve",
}
#: Only unambiguous public classes are reversible. Multi-meaning classes (Tank,
#: Vessel, ProcessColumn, heat exchanger variants) intentionally require the
#: original AgentcadSymbolKey instead of guessing a catalogue entry.
REVERSE_MAP: dict[str, str] = {
    "CentrifugalPump": "centrifugal_pump",
    "PositiveDisplacementPump": "positive_displacement_pump",
    "ReciprocatingPump": "positive_displacement_pump",
    "Reactor": "reactor_vessel",
    "SpringLoadedAngleGlobeSafetyValve": "safety_relief_valve",
    "SwingCheckValve": "check_valve",
    **{value: key for key, value in VALVE_MAP.items()},
}


def component_for(symbol_key: str, kind: str) -> tuple[str, str, str]:
    if kind == "valve":
        component_class = VALVE_MAP.get(symbol_key, "CustomPipingComponent")
        return component_class, _RDL + component_class, "valve"
    component_name, component_class = EQUIPMENT_MAP.get(
        symbol_key, ("CustomEquipment", "CustomEquipment")
    )
    return component_class, _RDL + component_class, component_name


def symbol_key_for(component_class: str, *, kind_hint: str = "") -> str | None:
    if component_class in {"CustomEquipment", "CustomPipingComponent", "ProcessInstrumentationFunction"}:
        return None
    return REVERSE_MAP.get(component_class)


__all__ = ["component_for", "symbol_key_for"]
