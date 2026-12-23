import copy
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
from dataclasses import replace
from io import BytesIO
from pathlib import Path, PurePosixPath

import pytest
from PIL import Image

import agentcad.pid_detector_dataset as dataset_module
from agentcad.pid_detector_dataset import (
    DatasetBuildReport,
    DetectionClassAssignment,
    SourceDetection,
    SourceImage,
    assert_source_isolation,
    build_pid_detector_dataset,
    load_detection_class_map,
    load_digitize_sources,
    load_synthetic_sources,
    verify_pid_detector_dataset,
)
from agentcad.symbols import SymbolRegistry

MAP_PATH = Path(__file__).parents[1] / "agentcad" / "data" / "symbol_detection_class_map.json"
SCHEMA = "pid-agent.symbol-detection-class-map/1"
REGISTRY_FINGERPRINT = "b49ff5fe71108b5b439b9c5ffb8aeaf59446d7ac3945a41598907cc6aa96ca85"

NEWLY_HIDDEN_KEYS = (
    "diamond_decision",
    "parallelogram_io",
    "cube_cabinet",
    "cylinder_vessel",
    "callout_bubble",
    "block_arrow_right",
    "octagon_box",
    "dwg_gas_control_valve_6q1c15",
    "dwg_gas_control_valve_6q3c15",
    "dwg_gas_diaphragm_actuator",
    "dwg_gas_proportioning_pump",
    "dwg_gas_field_instrument_disc",
    "dwg_gas_pressure_transmitter",
    "dwg_gas_globe_valve",
    "dwg_gas_check_valve",
    "dwg_gas_fan_blower",
    "dwg_gas_pressure_regulator",
    "dwg_gas_manual_t_handle_valve",
    "dwg_gas_vertical_diaphragm_valve",
    "dwg_gas_angle_three_way_valve",
)
EXPECTED_NEW_CLASS_IDS = {
    "compressor": 150,
    "centrifugal_fan": 151,
    "turbine_expander": 152,
    "ejector": 153,
    "packed_column": 154,
    "fixed_bed_reactor": 155,
    "reboiler": 156,
    "spherical_tank": 157,
    "pneumatic_shutoff_valve": 158,
    "breather_valve": 159,
    "air_damper": 160,
    "pipe_cross": 161,
    "pipe_cap": 162,
    "y_strainer": 163,
    "local_instrument": 164,
    "panel_instrument": 165,
    "dcs_instrument": 166,
    "sis_instrument": 167,
    "inline_flowmeter": 168,
}


@pytest.fixture(autouse=True)
def _isolate_symbol_registry_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PID_AGENT_SYMBOL_PATHS", raising=False)
    monkeypatch.delenv("AGENTCAD_SYMBOL_PATHS", raising=False)


DIGITIZE_SOURCE_LABELS = (
    "Gate_Valve",
    "Globe_Valve",
    "Ball_Valve",
    "Plug_Valve",
    "Butterfly_Valve",
    "Needle_Valve",
    "Orifice",
    "Check_Valve",
    "3-Way_Valve",
    "Angle_Valve",
    "Diaphragm_Valve",
    "Double_Block_Valve",
    "Flame_Arrestor",
    "Control_Valve",
    "Butterfly_Valve_Alt",
    "Blind_Flange",
    "Safety_Valve",
    "Relief_Valve",
    "Pressure_Relief_Valve",
    "Reducer",
    "Strainer",
    "Spectacle_Blind",
    "Spacer",
    "Silencer",
    "Closed_Valve",
    "Indicator_General",
    "Rotameter",
    "Solenoid_Valve",
    "Differential_Indicator",
    "Static_Mixer",
    "Position_Switch",
    "Controller",
)
EXPECTED_EXTERNAL_CLASS_KEYS = (
    "gate_valve",
    "globe_valve",
    "ball_valve",
    "plug_valve",
    "butterfly_valve",
    "needle_valve",
    "orifice",
    "check_valve",
    "three_way_valve",
    "angle_valve",
    "diaphragm_valve",
    "double_block_valve",
    "flame_arrestor",
    "control_valve",
    "butterfly_valve",
    "blind_flange",
    "safety_valve",
    "relief_valve",
    "pressure_relief_valve",
    "reducer",
    "strainer",
    "spectacle_blind",
    "spacer",
    "silencer",
    "closed_valve",
    "indicator_general",
    "rotameter",
    "solenoid_valve",
    "differential_indicator",
    "static_mixer",
    "position_switch",
    "controller",
)
EXPECTED_CLASS_IDS = {
    "gate_valve": 0,
    "globe_valve": 1,
    "ball_valve": 2,
    "plug_valve": 3,
    "butterfly_valve": 4,
    "needle_valve": 5,
    "orifice": 6,
    "check_valve": 7,
    "three_way_valve": 8,
    "angle_valve": 9,
    "diaphragm_valve": 10,
    "double_block_valve": 11,
    "flame_arrestor": 12,
    "control_valve": 13,
    "blind_flange": 15,
    "safety_valve": 16,
    "relief_valve": 17,
    "pressure_relief_valve": 18,
    "reducer": 19,
    "strainer": 20,
    "spectacle_blind": 21,
    "spacer": 22,
    "silencer": 23,
    "closed_valve": 24,
    "indicator_general": 25,
    "rotameter": 26,
    "solenoid_valve": 27,
    "differential_indicator": 28,
    "static_mixer": 29,
    "position_switch": 30,
    "controller": 31,
    "analyzer_indicator": 32,
    "dwg_gas_field_instrument_disc": 33,
    "dwg_gas_pressure_transmitter": 34,
    "pressure_indicator": 35,
    "level_gauge": 36,
    "flow_indicator": 37,
    "temperature_transmitter": 38,
    "temperature_indicator": 39,
    "temperature_element": 40,
    "dwg_gas_proportioning_pump": 41,
    "dwg_gas_membrane_compressor": 42,
    "dwg_gas_fan_blower": 43,
    "octagon_box": 44,
    "hexagon_tag": 45,
    "revision_cloud": 46,
    "block_arrow_right": 47,
    "parallelogram_io": 48,
    "callout_bubble": 49,
    "trapezoid_hopper": 50,
    "cube_cabinet": 51,
    "cylinder_vessel": 52,
    "diamond_decision": 53,
    "dwg_gas_carbon_14_removal_unit": 54,
    "dwg_gas_krypton_separation_unit": 55,
    "dwg_gas_entrainment_separator": 56,
    "dwg_gas_bubble_separator": 57,
    "dwg_gas_bubble_generator": 58,
    "dwg_gas_tritium_separation_tower_t101": 59,
    "dwg_gas_tritium_separation_tower_t102": 60,
    "dwg_gas_tritium_separation_tower_t201": 61,
    "dwg_gas_tritium_separation_tower_t202": 62,
    "dwg_gas_tritium_capture_tower_u": 63,
    "safety_relief_valve": 64,
    "rupture_disc": 65,
    "horizontal_vessel": 66,
    "reactor_vessel": 67,
    "open_tank": 68,
    "drain_vessel": 69,
    "gas_tank": 70,
    "separator_vessel": 71,
    "fractionation_column": 72,
    "buffer_tank": 73,
    "dwg_gas_coolant_salt_fill_drain_tank": 74,
    "dwg_gas_coolant_salt_pump_capsule": 75,
    "dwg_gas_pressurized_decay_tank": 76,
    "dwg_gas_fertile_salt_discharge_buffer_tank": 77,
    "dwg_gas_fertile_salt_drain_tank": 78,
    "dwg_gas_fertile_salt_pump_capsule": 79,
    "dwg_gas_fertile_salt_overflow_tank": 80,
    "dwg_gas_fertile_salt_charge_buffer_tank": 81,
    "dwg_gas_emergency_salt_drain_tank": 82,
    "dwg_gas_molten_salt_mixing_tank": 83,
    "dwg_gas_fuel_salt_discharge_buffer_tank": 84,
    "dwg_gas_fuel_salt_pump_capsule": 85,
    "dwg_gas_fuel_salt_overflow_tank": 86,
    "dwg_gas_fuel_salt_charge_buffer_tank": 87,
    "dwg_gas_helium_storage_tank_compact": 88,
    "dwg_gas_argon_storage_tank": 89,
    "dwg_gas_buffer_tank_capsule": 90,
    "dwg_gas_thorium_fuel_online_charge_tank": 91,
    "dwg_gas_uranium_fuel_online_charge_tank": 92,
    "dwg_gas_oxidation_discharge_unit": 93,
    "dashed_cabinet": 94,
    "dwg_gas_aerosol_condenser_box": 95,
    "dwg_gas_retention_coil": 96,
    "condenser": 97,
    "heat_exchanger_horizontal_shell": 98,
    "heat_exchanger": 99,
    "plate_heat_exchanger": 100,
    "electric_heater": 101,
    "air_cooler": 102,
    "spiral_plate_heat_exchanger": 103,
    "spray_nozzle": 104,
    "floor_drain": 105,
    "open_funnel": 106,
    "vent_to_atmosphere": 107,
    "booster_pump": 108,
    "positive_displacement_pump": 109,
    "vacuum_pump": 110,
    "centrifugal_pump": 111,
    "screw_pump": 112,
    "agitator": 113,
    "venturi_mixer": 114,
    "pipe_tee": 115,
    "flange_pair": 116,
    "flexible_hose": 117,
    "steam_trap": 118,
    "line_break": 119,
    "sight_glass": 120,
    "metal_expansion_joint": 121,
    "off_page_connector_in": 122,
    "off_page_connector_out": 123,
    "dwg_gas_tf_adsorption_bed": 124,
    "dwg_gas_molecular_sieve_adsorption_bed_split": 125,
    "dwg_gas_molecular_sieve_detritiation_unit": 126,
    "dwg_gas_tritium_storage_bed": 127,
    "dwg_gas_tritiated_water_molecular_sieve": 128,
    "dwg_gas_tritiated_water_reduction_bed": 129,
    "dwg_gas_oxygen_getter_bed": 130,
    "dwg_gas_activated_carbon_delay_bed": 131,
    "dwg_gas_molten_alkali_scrubber": 132,
    "dwg_gas_iodine_adsorption_bed": 133,
    "dwg_gas_particulate_filter_compartment": 134,
    "dwg_gas_purifier_box": 135,
    "dwg_gas_particle_filter_grid_vertical": 136,
    "cyclone_separator": 137,
    "cartridge_filter": 138,
    "inline_filter": 139,
    "purifier": 140,
    "bag_filter": 141,
    "dwg_gas_manual_t_handle_valve": 142,
    "three_way_control_valve": 143,
    "motor_operated_valve": 144,
    "pressure_reducing_valve": 145,
    "dwg_gas_pressure_regulator": 146,
    "dwg_gas_diaphragm_actuator": 147,
    "roots_blower": 148,
    "axial_fan": 149,
    **EXPECTED_NEW_CLASS_IDS,
}


def _load_class_map():
    return load_detection_class_map(MAP_PATH)


def _write_payload(tmp_path: Path, payload: dict) -> Path:
    path = tmp_path / "class-map.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_class_map_pins_sources_stable_classes_and_visible_symbols():
    registry = SymbolRegistry()
    class_map = _load_class_map()
    payload = json.loads(MAP_PATH.read_text(encoding="utf-8"))

    assert class_map.schema == payload["schema"] == SCHEMA
    assert class_map.model_dump(by_alias=True)["schema"] == SCHEMA
    assert "schema_" not in class_map.model_dump(by_alias=True)
    assert class_map.usage_scope == payload["usage_scope"] == "research_only"
    assert class_map.registry_fingerprint == payload["registry_fingerprint"]
    assert registry.fingerprint() == class_map.registry_fingerprint == REGISTRY_FINGERPRINT

    assert [entry.source_id for entry in class_map.external_mappings] == list(range(32))
    assert tuple(entry.source_label for entry in class_map.external_mappings) == (
        DIGITIZE_SOURCE_LABELS
    )
    assert tuple(entry.class_key for entry in class_map.external_mappings) == (
        EXPECTED_EXTERNAL_CLASS_KEYS
    )
    assert all(entry.exact_symbol_key is None for entry in class_map.external_mappings)

    actual_class_ids = {entry.class_key: entry.class_id for entry in class_map.classes}
    assert actual_class_ids == EXPECTED_CLASS_IDS
    assert 14 not in actual_class_ids.values()
    assert len(class_map.classes) == len(actual_class_ids) == 168
    assert len({entry.class_id for entry in class_map.classes}) == 168

    visible_keys = {symbol.key for symbol in registry.list()}
    mapped_keys = {entry.symbol_key for entry in class_map.symbol_mappings}
    assert len(visible_keys) == 143
    assert mapped_keys == visible_keys
    assert len(class_map.symbol_mappings) == 143
    for key in NEWLY_HIDDEN_KEYS:
        assert registry.is_hidden(key) is True, key
        assert key not in mapped_keys, key
        with pytest.raises(KeyError):
            class_map.for_symbol(key)
    for key, class_id in EXPECTED_NEW_CLASS_IDS.items():
        assignment = class_map.for_symbol(key)
        assert (assignment.class_id, assignment.class_key, assignment.exact_symbol_key) == (
            class_id,
            key,
            key,
        )
    for entry in class_map.symbol_mappings:
        assert entry.exact_symbol_key == entry.symbol_key
        assert entry.class_key in actual_class_ids
        assert entry.relation == ("exact" if entry.class_key == entry.symbol_key else "specialization")


def test_class_map_separates_detection_class_from_exact_symbol():
    class_map = _load_class_map()

    external = class_map.for_digitize(19)
    specialized = class_map.for_symbol("concentric_reducer")
    assert isinstance(external, DetectionClassAssignment)
    assert isinstance(specialized, DetectionClassAssignment)
    assert external.class_key == specialized.class_key == "reducer"
    assert external.class_id == specialized.class_id == 19
    assert external.exact_symbol_key is None
    assert external.source_label == "Reducer"
    assert specialized.exact_symbol_key == "concentric_reducer"
    assert specialized.source_label is None

    relief_classes = [class_map.for_digitize(source_id) for source_id in (16, 17, 18)]
    assert {entry.source_label for entry in relief_classes} == {
        "Safety_Valve",
        "Relief_Valve",
        "Pressure_Relief_Valve",
    }
    assert len({entry.class_key for entry in relief_classes}) == 3
    assert len({entry.class_id for entry in relief_classes}) == 3

    alternate = class_map.for_digitize(14)
    canonical = class_map.for_digitize(4)
    assert alternate.source_label == "Butterfly_Valve_Alt"
    assert alternate.class_key == canonical.class_key == "butterfly_valve"
    assert alternate.class_id == canonical.class_id == 4
    assert alternate.exact_symbol_key is None


@pytest.mark.parametrize(
    "case",
    [
        "wrong_schema",
        "internal_schema_field",
        "wrong_usage_scope",
        "wrong_registry_fingerprint",
        "duplicate_class_id",
        "duplicate_class_key",
        "unknown_class_reference",
        "unknown_external_source",
        "duplicate_external_source",
        "missing_external_source",
        "wrong_external_label",
        "external_exact_symbol",
        "unknown_symbol",
        "duplicate_symbol",
        "missing_symbol",
        "hidden_symbol",
        "wrong_exact_symbol",
        "unknown_symbol_class",
        "wrong_relation",
        "extra_root_key",
        "extra_entry_key",
    ],
)
def test_invalid_class_maps_fail_closed(case: str, tmp_path: Path):
    payload = json.loads(MAP_PATH.read_text(encoding="utf-8"))

    if case == "wrong_schema":
        payload["schema"] = "pid-agent.symbol-detection-class-map/2"
    elif case == "internal_schema_field":
        payload["schema_"] = payload.pop("schema")
    elif case == "wrong_usage_scope":
        payload["usage_scope"] = "production"
    elif case == "wrong_registry_fingerprint":
        payload["registry_fingerprint"] = "0" * 64
    elif case == "duplicate_class_id":
        payload["classes"][1]["class_id"] = payload["classes"][0]["class_id"]
    elif case == "duplicate_class_key":
        payload["classes"][1]["class_key"] = payload["classes"][0]["class_key"]
    elif case == "unknown_class_reference":
        payload["external_mappings"][0]["class_key"] = "unregistered_class"
    elif case == "unknown_external_source":
        payload["external_mappings"][0]["source_id"] = 32
    elif case == "duplicate_external_source":
        payload["external_mappings"][1]["source_id"] = 0
    elif case == "missing_external_source":
        payload["external_mappings"].pop(0)
    elif case == "wrong_external_label":
        payload["external_mappings"][0]["source_label"] = "Globe_Valve"
    elif case == "external_exact_symbol":
        payload["external_mappings"][0]["exact_symbol_key"] = "gate_valve"
    elif case == "unknown_symbol":
        unknown = copy.deepcopy(payload["symbol_mappings"][0])
        unknown["symbol_key"] = "not_a_registry_symbol"
        unknown["class_key"] = "not_a_registry_symbol"
        unknown["exact_symbol_key"] = "not_a_registry_symbol"
        payload["classes"].append(
            {"class_id": 169, "class_key": "not_a_registry_symbol"}
        )
        payload["symbol_mappings"].append(unknown)
    elif case == "duplicate_symbol":
        payload["symbol_mappings"].append(copy.deepcopy(payload["symbol_mappings"][0]))
    elif case == "missing_symbol":
        payload["symbol_mappings"].pop(0)
    elif case == "hidden_symbol":
        hidden = copy.deepcopy(payload["symbol_mappings"][0])
        hidden["symbol_key"] = "system_interface"
        hidden["class_key"] = "system_interface"
        hidden["exact_symbol_key"] = "system_interface"
        payload["classes"].append({"class_id": 169, "class_key": "system_interface"})
        payload["symbol_mappings"].append(hidden)
    elif case == "wrong_exact_symbol":
        payload["symbol_mappings"][0]["exact_symbol_key"] = "another_symbol"
    elif case == "unknown_symbol_class":
        payload["symbol_mappings"][0]["class_key"] = "unregistered_class"
    elif case == "wrong_relation":
        exact = next(
            entry
            for entry in payload["symbol_mappings"]
            if entry["relation"] == "exact"
        )
        exact["relation"] = "specialization"
    elif case == "extra_root_key":
        payload["unexpected"] = True
    elif case == "extra_entry_key":
        payload["classes"][0]["unexpected"] = True
    else:
        raise AssertionError(f"unhandled case: {case}")

    with pytest.raises(ValueError):
        load_detection_class_map(_write_payload(tmp_path, payload))


def test_duplicate_json_object_keys_fail_closed(tmp_path: Path):
    raw = MAP_PATH.read_text(encoding="utf-8")
    declaration = f'"schema": "{SCHEMA}",'
    path = tmp_path / "duplicate-key.json"
    path.write_text(raw.replace(declaration, f"{declaration}\n  {declaration}", 1), encoding="utf-8")

    with pytest.raises(ValueError, match="duplicate JSON key"):
        load_detection_class_map(path)


def test_unknown_lookups_fail_closed():
    class_map = _load_class_map()

    for source_id in (-1, 32):
        with pytest.raises(KeyError):
            class_map.for_digitize(source_id)
    for symbol_key in ("not_a_registry_symbol", "system_interface", *NEWLY_HIDDEN_KEYS):
        with pytest.raises(KeyError):
            class_map.for_symbol(symbol_key)


def test_ambient_symbol_registry_overrides_are_isolated(tmp_path: Path):
    override = tmp_path / "ambient-symbol.json"
    override.write_text(
        json.dumps(
            {
                "symbols": [
                    {
                        "key": "ambient_override_symbol",
                        "name": "Ambient override",
                        "category": "Test",
                        "description": "Changes the registry unless test isolation clears it.",
                        "width": 20,
                        "height": 20,
                        "ports": [],
                        "shapes": [
                            {"type": "line", "x1": 0, "y1": 10, "x2": 20, "y2": 10}
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    worktree = Path(__file__).parents[2]
    env = {
        **os.environ,
        "PYTHONPATH": str(worktree / "backend"),
        "PID_AGENT_SYMBOL_PATHS": str(override),
        "AGENTCAD_SYMBOL_PATHS": str(override),
    }

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            (
                f"{Path(__file__).resolve()}::"
                "test_class_map_separates_detection_class_from_exact_symbol"
            ),
            "-q",
        ],
        cwd=worktree,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr


SYNTHETIC_VARIANT_DIMENSIONS = {
    "clean150": (200, 100),
    "clean200": (400, 200),
    "rotate": (100, 200),
    "gaussian": (200, 100),
    "salt_pepper": (200, 100),
    "jpeg": (200, 100),
    "monochrome": (200, 100),
    "linewidth_paper": (200, 100),
}
SYNTHETIC_SYMBOL_KEYS = ["concentric_reducer", "gate_valve"]


def _json_bytes(payload) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_json_bytes(payload))


def _write_image(path: Path, size: tuple[int, int], color: tuple[int, int, int]) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    output = BytesIO()
    with Image.new("RGB", size, color) as image:
        image.save(output, format="JPEG" if path.suffix.lower() in {".jpg", ".jpeg"} else "PNG")
    payload = output.getvalue()
    path.write_bytes(payload)
    return payload


def _make_digitize_fixture(root: Path) -> Path:
    (root / "labels" / "train").mkdir(parents=True)
    (root / "labels" / "val").mkdir(parents=True)
    (root / "data.yaml").write_text(
        "path: /nonexistent\ntrain: images/train\nval: images/val\nnames: [Gate_Valve]\n",
        encoding="utf-8",
    )
    _write_image(root / "images" / "0.jpg", (200, 100), (240, 240, 240))
    _write_image(root / "images" / "1.jpg", (200, 100), (30, 40, 50))
    (root / "labels" / "train" / "0.txt").write_text(
        "1 0.5 0.5 0.4 0.2\n", encoding="utf-8"
    )
    (root / "labels" / "val" / "1.txt").write_text(
        "14 0.25 0.5 0.2 0.4\n", encoding="utf-8"
    )
    return root


def test_digitize_adapter_uses_label_splits_and_flat_images(tmp_path: Path):
    root = _make_digitize_fixture(tmp_path / "digitize")
    data_yaml_sha256 = hashlib.sha256((root / "data.yaml").read_bytes()).hexdigest()
    assert not (root / "images" / "train").exists()
    assert not (root / "images" / "val").exists()

    samples = load_digitize_sources(
        root,
        _load_class_map(),
        expected_data_yaml_sha256=data_yaml_sha256,
    )

    assert [sample.output_name for sample in samples] == [
        "digitize-train-000000",
        "digitize-val-000001",
    ]
    assert [sample.source_id for sample in samples] == ["0", "1"]
    assert [sample.source_split for sample in samples] == ["train", "val"]
    assert [sample.output_group for sample in samples] == ["mixed_train", "external_val"]
    assert [sample.image_path for sample in samples] == [
        root / "images" / "0.jpg",
        root / "images" / "1.jpg",
    ]
    assert all(sample.family is None for sample in samples)
    assert all(sample.variant is None for sample in samples)
    assert all(sample.semantic_digest is None for sample in samples)
    assert samples[0].detections == (
        SourceDetection(1, "globe_valve", None, 0.5, 0.5, 0.4, 0.2, "Globe_Valve", None),
    )
    assert samples[1].detections[0].class_id == 4
    assert samples[1].detections[0].class_key == "butterfly_valve"
    assert samples[1].detections[0].source_label == "Butterfly_Valve_Alt"
    assert all(
        detection.exact_symbol_key is None and detection.element_id is None
        for sample in samples
        for detection in sample.detections
    )
    assert [sample.image_sha256 for sample in samples] == [
        hashlib.sha256((root / "images" / f"{stem}.jpg").read_bytes()).hexdigest()
        for stem in ("0", "1")
    ]
    assert_source_isolation(samples)


@pytest.mark.parametrize(
    "case",
    ["missing_image", "orphan_image", "duplicate_split_stem", "duplicate_image_stem"],
)
def test_digitize_adapter_rejects_missing_orphan_and_duplicate_stems(
    case: str, tmp_path: Path
):
    root = _make_digitize_fixture(tmp_path / "digitize")
    if case == "missing_image":
        (root / "images" / "0.jpg").unlink()
    elif case == "orphan_image":
        (root / "labels" / "val" / "1.txt").unlink()
    elif case == "duplicate_split_stem":
        (root / "labels" / "val" / "0.txt").write_text(
            "0 0.5 0.5 0.2 0.2\n", encoding="utf-8"
        )
    else:
        _write_image(root / "images" / "0.jpeg", (200, 100), (1, 2, 3))

    with pytest.raises(ValueError):
        load_digitize_sources(root, _load_class_map())


@pytest.mark.parametrize(
    "line",
    [
        "1 0.5 0.5 0.2",
        "1 0.5 0.5 0.2 0.2 unexpected",
        "1 nope 0.5 0.2 0.2",
        "1 nan 0.5 0.2 0.2",
        "1 0.5 inf 0.2 0.2",
        "1 0.5 0.5 -inf 0.2",
        "32 0.5 0.5 0.2 0.2",
        "-1 0.5 0.5 0.2 0.2",
        "1.0 0.5 0.5 0.2 0.2",
        "1 0.5 0.5 0 0.2",
        "1 0.5 0.5 -0.2 0.2",
        "1 0.5 0.5 0.2 0",
        "1 0.5 0.5 0.2 -0.2",
        "1 -0.01 0.5 0.2 0.2",
        "1 1.01 0.5 0.2 0.2",
        "1 0.05 0.5 0.2 0.2",
        "1 0.95 0.5 0.2 0.2",
        "1 0.5 -0.01 0.2 0.2",
        "1 0.5 1.01 0.2 0.2",
        "1 0.5 0.05 0.2 0.2",
        "1 0.5 0.95 0.2 0.2",
        "1 0.499999998 0.5 1.0 0.2",
    ],
)
def test_digitize_adapter_rejects_invalid_yolo_rows(line: str, tmp_path: Path):
    root = _make_digitize_fixture(tmp_path / "digitize")
    (root / "labels" / "train" / "0.txt").write_text(line + "\n", encoding="utf-8")

    with pytest.raises(ValueError):
        load_digitize_sources(root, _load_class_map())


def test_digitize_adapter_preserves_valid_box_at_tolerance_without_clipping(tmp_path: Path):
    root = _make_digitize_fixture(tmp_path / "digitize")
    (root / "labels" / "train" / "0.txt").write_text(
        "1 0.4999999995 0.5 1.0 0.2\n", encoding="utf-8"
    )

    sample = load_digitize_sources(root, _load_class_map())[0]

    assert sample.detections[0].x_center == 0.4999999995
    assert sample.detections[0].width == 1.0


def test_digitize_adapter_binds_data_yaml_hash_and_image_readability(tmp_path: Path):
    root = _make_digitize_fixture(tmp_path / "digitize")
    with pytest.raises(ValueError, match="data.yaml"):
        load_digitize_sources(root, _load_class_map(), expected_data_yaml_sha256="0" * 64)

    (root / "images" / "0.jpg").write_bytes(b"not a JPEG")
    with pytest.raises(ValueError, match="image"):
        load_digitize_sources(root, _load_class_map())


def _make_synthetic_fixture(
    root: Path,
    *,
    sample_id: str = "mm_0001",
    split: str = "train",
    family: str = "simple_process",
    semantic_digest: str = "a" * 64,
    color_offset: int = 0,
) -> Path:
    sample_root = root / sample_id
    files: dict[str, bytes] = {}
    transforms = {}
    for index, (variant, (width, height)) in enumerate(SYNTHETIC_VARIANT_DIMENSIONS.items()):
        raster_relative = f"raster/{variant}.png"
        image_path = sample_root / raster_relative
        image_bytes = _write_image(
            image_path,
            (width, height),
            (
                (20 + color_offset + index * 20) % 256,
                (80 + color_offset + index * 10) % 256,
                (120 + color_offset + index * 5) % 256,
            ),
        )
        image_sha256 = hashlib.sha256(image_bytes).hexdigest()
        coco = {
            "images": [
                {
                    "id": 1,
                    "file_name": raster_relative,
                    "width": width,
                    "height": height,
                }
            ],
            "annotations": [
                {
                    "id": 1,
                    "image_id": 1,
                    "category_id": 1,
                    "element_id": "el_gate",
                    "bbox": [20, 10, 40, 20],
                    "area": 800,
                    "iscrowd": 0,
                },
                {
                    "id": 2,
                    "image_id": 1,
                    "category_id": 2,
                    "element_id": "el_globe",
                    "bbox": [60, 30, 20, 10],
                    "area": 200,
                    "iscrowd": 0,
                },
            ],
            "categories": [
                {"id": 1, "name": "gate_valve", "supercategory": "pid_symbol"},
                {
                    "id": 2,
                    "name": "concentric_reducer",
                    "supercategory": "pid_symbol",
                },
            ],
        }
        transform = {
            "view_box": [0, 0, 200, 100],
            "matrix": [1, 0, 0, 1, 0, 0],
            "width": width,
            "height": height,
            "source_png_sha256": image_sha256,
            "document_digest": semantic_digest,
        }
        coco_relative = f"annotations/{variant}/coco.json"
        transform_relative = f"annotations/{variant}/transform.json"
        files[raster_relative] = image_bytes
        files[coco_relative] = _json_bytes(coco)
        files[transform_relative] = _json_bytes(transform)
        transforms[variant] = {
            **transform,
            "requested_dpi": 150 if variant == "clean150" else 200 if variant == "clean200" else None,
            "effective_dpi": 96 if variant in {"clean150", "clean200"} else None,
        }
    files["annotations/yolo_classes.json"] = _json_bytes(
        {"0": "gate_valve", "1": "concentric_reducer"}
    )
    manifest = {
        "sample_id": sample_id,
        "split": split,
        "family": family,
        "semantic_digest": semantic_digest,
        "content_digest": "b" * 64,
        "qa_content_digest": "c" * 64,
        "raster_sha256": hashlib.sha256(files["raster/clean150.png"]).hexdigest(),
        "qa_count": 30,
        "symbol_keys": list(SYNTHETIC_SYMBOL_KEYS),
        "intent_symbol_keys": list(SYNTHETIC_SYMBOL_KEYS),
        "files": [
            {
                "path": relative,
                "sha256": hashlib.sha256(payload).hexdigest(),
                "bytes": len(payload),
            }
            for relative, payload in sorted(files.items())
        ],
        "transforms": transforms,
    }
    for relative, payload in files.items():
        path = sample_root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
    _write_json(sample_root / "manifest.json", manifest)
    root_manifest = {
        "schema": "pid-agent.multimodal-corpus/1",
        "seed": 42,
        "sample_count": 1,
        "split_counts": {split: 1},
        "family_counts": {family: 1},
        "symbol_coverage": {
            "covered": len(SYNTHETIC_SYMBOL_KEYS),
            "total": 143,
            "keys": list(SYNTHETIC_SYMBOL_KEYS),
        },
        "qa_min": 30,
        "qa_max": 30,
        "alignment_failures": 0,
        "samples": [manifest],
    }
    _write_json(root / "manifest.json", root_manifest)
    return root


def _refresh_synthetic_manifest(root: Path, sample_id: str = "mm_0001") -> None:
    sample_path = root / sample_id / "manifest.json"
    sample = json.loads(sample_path.read_text(encoding="utf-8"))
    for record in sample["files"]:
        payload = (root / sample_id / record["path"]).read_bytes()
        record["sha256"] = hashlib.sha256(payload).hexdigest()
        record["bytes"] = len(payload)
    _write_json(sample_path, sample)
    root_path = root / "manifest.json"
    root_manifest = json.loads(root_path.read_text(encoding="utf-8"))
    root_manifest["samples"] = [
        sample if item["sample_id"] == sample_id else item
        for item in root_manifest["samples"]
    ]
    _write_json(root_path, root_manifest)


def _mutate_synthetic_json(root: Path, relative: str, mutate) -> None:
    path = root / "mm_0001" / relative
    payload = json.loads(path.read_text(encoding="utf-8"))
    mutate(payload)
    _write_json(path, payload)
    _refresh_synthetic_manifest(root)


def test_synthetic_adapter_converts_every_variant_with_actual_dimensions(tmp_path: Path):
    root = _make_synthetic_fixture(tmp_path / "synthetic")
    manifest_sha256 = hashlib.sha256((root / "manifest.json").read_bytes()).hexdigest()

    samples = load_synthetic_sources(
        root,
        _load_class_map(),
        expected_manifest_sha256=manifest_sha256,
    )

    assert len(samples) == 8
    assert [sample.variant for sample in samples] == list(SYNTHETIC_VARIANT_DIMENSIONS)
    assert [sample.output_name for sample in samples] == [
        f"mm_0001-{variant}" for variant in SYNTHETIC_VARIANT_DIMENSIONS
    ]
    assert all(sample.source_id == "mm_0001" for sample in samples)
    assert all(sample.source_split == "train" for sample in samples)
    assert all(sample.output_group == "mixed_train" for sample in samples)
    assert all(sample.family == "simple_process" for sample in samples)
    assert all(sample.semantic_digest == "a" * 64 for sample in samples)
    clean = samples[0]
    assert clean.image_path == root / "mm_0001" / "raster" / "clean150.png"
    assert clean.image_sha256 == hashlib.sha256(clean.image_path.read_bytes()).hexdigest()
    assert clean.detections == (
        SourceDetection(0, "gate_valve", "gate_valve", 0.2, 0.2, 0.2, 0.2, "gate_valve", "el_gate"),
        SourceDetection(
            19,
            "reducer",
            "concentric_reducer",
            0.35,
            0.35,
            0.1,
            0.1,
            "concentric_reducer",
            "el_globe",
        ),
    )
    rotate = samples[2].detections[0]
    assert (rotate.x_center, rotate.y_center, rotate.width, rotate.height) == (0.4, 0.1, 0.4, 0.1)
    clean200 = samples[1].detections[0]
    assert (clean200.x_center, clean200.y_center, clean200.width, clean200.height) == (
        0.1,
        0.1,
        0.1,
        0.1,
    )
    for sample in samples:
        assert {detection.exact_symbol_key for detection in sample.detections} == set(
            SYNTHETIC_SYMBOL_KEYS
        )
    assert_source_isolation(samples)


@pytest.mark.parametrize(
    ("split", "family", "output_group"),
    [
        ("train", "simple_process", "mixed_train"),
        ("val", "instrumented_vessel", "synthetic_val"),
        ("test", "multi_sheet_opc", "synthetic_test"),
    ],
)
def test_synthetic_adapter_preserves_source_splits(
    split: str, family: str, output_group: str, tmp_path: Path
):
    root = _make_synthetic_fixture(
        tmp_path / "synthetic", split=split, family=family
    )

    samples = load_synthetic_sources(root, _load_class_map())

    assert {sample.source_split for sample in samples} == {split}
    assert {sample.output_group for sample in samples} == {output_group}
    assert_source_isolation(samples)


@pytest.mark.parametrize(
    "relative",
    [
        "annotations/rotate/coco.json",
        "annotations/rotate/transform.json",
        "raster/rotate.png",
        "annotations/yolo_classes.json",
    ],
)
def test_synthetic_adapter_requires_every_variant_annotation_and_raster(
    relative: str, tmp_path: Path
):
    root = _make_synthetic_fixture(tmp_path / "synthetic")
    (root / "mm_0001" / relative).unlink()

    with pytest.raises(ValueError):
        load_synthetic_sources(root, _load_class_map())


def test_synthetic_adapter_requires_root_schema_and_matching_sample_manifest(tmp_path: Path):
    root = _make_synthetic_fixture(tmp_path / "synthetic")
    root_path = root / "manifest.json"
    root_manifest = json.loads(root_path.read_text(encoding="utf-8"))
    root_manifest["schema"] = "pid-agent.multimodal-corpus/2"
    _write_json(root_path, root_manifest)
    with pytest.raises(ValueError, match="schema"):
        load_synthetic_sources(root, _load_class_map())

    root = _make_synthetic_fixture(tmp_path / "other-synthetic")
    sample_path = root / "mm_0001" / "manifest.json"
    sample = json.loads(sample_path.read_text(encoding="utf-8"))
    sample["split"] = "val"
    _write_json(sample_path, sample)
    with pytest.raises(ValueError, match="manifest"):
        load_synthetic_sources(root, _load_class_map())


@pytest.mark.parametrize("field", ["sample_id", "split", "family", "semantic_digest"])
def test_synthetic_adapter_requires_sample_identity_split_family_and_digests(
    field: str, tmp_path: Path
):
    root = _make_synthetic_fixture(tmp_path / "synthetic")
    sample_path = root / "mm_0001" / "manifest.json"
    sample = json.loads(sample_path.read_text(encoding="utf-8"))
    sample[field] = "" if field != "split" else "validation"
    _write_json(sample_path, sample)
    _refresh_synthetic_manifest(root)

    with pytest.raises(ValueError):
        load_synthetic_sources(root, _load_class_map())


def test_source_adapters_reject_stale_or_invalid_annotations(tmp_path: Path):
    root = _make_synthetic_fixture(tmp_path / "synthetic")

    with pytest.raises(ValueError, match="manifest"):
        load_synthetic_sources(root, _load_class_map(), expected_manifest_sha256="0" * 64)

    def unknown_category(coco):
        coco["annotations"][0]["category_id"] = 99

    _mutate_synthetic_json(root, "annotations/clean150/coco.json", unknown_category)
    with pytest.raises(ValueError, match="category"):
        load_synthetic_sources(root, _load_class_map())


@pytest.mark.parametrize(
    "bbox",
    [
        ["bad", 10, 40, 20],
        [float("nan"), 10, 40, 20],
        [20, 10, 40],
        [20, 10, 0, 20],
        [20, 10, -40, 20],
        [-1, 10, 40, 20],
        [190, 10, 40, 20],
    ],
)
def test_synthetic_adapter_rejects_invalid_coco_boxes(bbox, tmp_path: Path):
    root = _make_synthetic_fixture(tmp_path / "synthetic")

    def invalid_box(coco):
        coco["annotations"][0]["bbox"] = bbox

    _mutate_synthetic_json(root, "annotations/clean150/coco.json", invalid_box)
    with pytest.raises(ValueError):
        load_synthetic_sources(root, _load_class_map())


def test_synthetic_adapter_rejects_stale_per_file_hash(tmp_path: Path):
    root = _make_synthetic_fixture(tmp_path / "synthetic")
    _write_image(root / "mm_0001" / "raster" / "clean150.png", (200, 100), (1, 2, 3))

    with pytest.raises(ValueError, match="file hash|file size"):
        load_synthetic_sources(root, _load_class_map())


def test_synthetic_adapter_rejects_same_size_wrong_image_with_stale_source_hash(tmp_path: Path):
    root = _make_synthetic_fixture(tmp_path / "synthetic")
    _write_image(root / "mm_0001" / "raster" / "clean150.png", (200, 100), (1, 2, 3))
    _refresh_synthetic_manifest(root)

    with pytest.raises(ValueError, match="source PNG"):
        load_synthetic_sources(root, _load_class_map())


def test_synthetic_adapter_rejects_actual_dimension_drift(tmp_path: Path):
    root = _make_synthetic_fixture(tmp_path / "synthetic")
    _write_image(root / "mm_0001" / "raster" / "clean150.png", (100, 100), (1, 2, 3))
    _refresh_synthetic_manifest(root)

    with pytest.raises(ValueError, match="dimension"):
        load_synthetic_sources(root, _load_class_map())


def test_synthetic_adapter_rejects_unreadable_image(tmp_path: Path):
    root = _make_synthetic_fixture(tmp_path / "synthetic")
    (root / "mm_0001" / "raster" / "clean150.png").write_bytes(b"not a PNG")
    _refresh_synthetic_manifest(root)

    with pytest.raises(ValueError, match="image"):
        load_synthetic_sources(root, _load_class_map())


def test_synthetic_adapter_rejects_stale_transform_source_hash(tmp_path: Path):
    root = _make_synthetic_fixture(tmp_path / "synthetic")

    def stale_source(transform):
        transform["source_png_sha256"] = "0" * 64

    _mutate_synthetic_json(root, "annotations/clean150/transform.json", stale_source)
    with pytest.raises(ValueError, match="source PNG|transform"):
        load_synthetic_sources(root, _load_class_map())


def test_synthetic_adapter_binds_exact_keys_to_final_manifest_and_variant_union(tmp_path: Path):
    root = _make_synthetic_fixture(tmp_path / "synthetic")
    sample_path = root / "mm_0001" / "manifest.json"
    sample = json.loads(sample_path.read_text(encoding="utf-8"))
    sample["symbol_keys"] = ["gate_valve"]
    _write_json(sample_path, sample)
    _refresh_synthetic_manifest(root)
    with pytest.raises(ValueError, match="symbol"):
        load_synthetic_sources(root, _load_class_map())

    root = _make_synthetic_fixture(tmp_path / "other-synthetic")
    sample_path = root / "mm_0001" / "manifest.json"
    sample = json.loads(sample_path.read_text(encoding="utf-8"))
    sample["symbol_keys"] = [*SYNTHETIC_SYMBOL_KEYS, "globe_valve"]
    _write_json(sample_path, sample)
    _refresh_synthetic_manifest(root)
    with pytest.raises(ValueError, match="union|symbol"):
        load_synthetic_sources(root, _load_class_map())


def test_synthetic_adapter_rejects_coco_dimension_and_image_identity_drift(tmp_path: Path):
    root = _make_synthetic_fixture(tmp_path / "synthetic")

    def wrong_dimensions(coco):
        coco["images"][0]["width"] = 201

    _mutate_synthetic_json(root, "annotations/clean150/coco.json", wrong_dimensions)
    with pytest.raises(ValueError, match="dimension"):
        load_synthetic_sources(root, _load_class_map())


def test_source_isolation_rejects_cross_split_content(tmp_path: Path):
    root = _make_digitize_fixture(tmp_path / "digitize")
    (root / "images" / "1.jpg").write_bytes((root / "images" / "0.jpg").read_bytes())
    samples = load_digitize_sources(root, _load_class_map())

    with pytest.raises(ValueError, match="content|split"):
        assert_source_isolation(samples)


def _moved_synthetic_samples(
    samples: list[SourceImage],
    *,
    source_id: str,
    split: str,
    family: str,
    semantic_digest: str,
) -> list[SourceImage]:
    output_group = {"train": "mixed_train", "val": "synthetic_val", "test": "synthetic_test"}[split]
    return [
        replace(
            sample,
            source_id=source_id,
            output_name=f"{source_id}-{sample.variant}",
            source_split=split,
            output_group=output_group,
            image_sha256=f"{index + 1:064x}",
            family=family,
            semantic_digest=semantic_digest,
        )
        for index, sample in enumerate(samples)
    ]


def test_source_isolation_rejects_synthetic_semantic_leak_across_splits(tmp_path: Path):
    root = _make_synthetic_fixture(tmp_path / "synthetic")
    samples = load_synthetic_sources(root, _load_class_map())
    moved = _moved_synthetic_samples(
        samples,
        source_id="mm_0002",
        split="val",
        family="instrumented_vessel",
        semantic_digest="a" * 64,
    )

    with pytest.raises(ValueError, match="semantic|content|split"):
        assert_source_isolation([*samples, *moved])


def test_source_isolation_rejects_family_exclusive_split_leak(tmp_path: Path):
    root = _make_synthetic_fixture(tmp_path / "synthetic")
    samples = load_synthetic_sources(root, _load_class_map())
    moved = _moved_synthetic_samples(
        samples,
        source_id="mm_0002",
        split="val",
        family="simple_process",
        semantic_digest="f" * 64,
    )

    with pytest.raises(ValueError, match="family|split"):
        assert_source_isolation([*samples, *moved])


def test_source_isolation_keeps_variants_in_original_split_and_output_name(tmp_path: Path):
    root = _make_synthetic_fixture(tmp_path / "synthetic")
    samples = load_synthetic_sources(root, _load_class_map())
    moved_variant = replace(
        samples[0], source_split="val", output_group="synthetic_val"
    )
    with pytest.raises(ValueError, match="sample|split"):
        assert_source_isolation([*samples, moved_variant])

    wrong_name = replace(samples[0], output_name="mm_0001-wrong")
    with pytest.raises(ValueError, match="output name"):
        assert_source_isolation([wrong_name, *samples[1:]])

    external = load_digitize_sources(
        _make_digitize_fixture(tmp_path / "digitize"), _load_class_map()
    )
    wrong_external_name = replace(external[0], output_name="digitize-val-000000")
    with pytest.raises(ValueError, match="output name"):
        assert_source_isolation([wrong_external_name, *external[1:]])


def test_pid_detector_dataset_import_does_not_require_pillow():
    worktree = Path(__file__).parents[2]
    env = {**os.environ, "PYTHONPATH": str(worktree / "backend")}
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; import agentcad.pid_detector_dataset; "
                "assert not any(name == 'PIL' or name.startswith('PIL.') for name in sys.modules)"
            ),
        ],
        cwd=worktree,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr


DATASET_SCHEMA = "pid-agent.detector-dataset/1"
OUTPUT_GROUPS = ("mixed_train", "synthetic_val", "external_val", "synthetic_test")


def _make_all_split_sources(tmp_path: Path) -> tuple[Path, Path]:
    digitize = _make_digitize_fixture(tmp_path / "digitize")
    synthetic = tmp_path / "synthetic"
    synthetic.mkdir()
    declarations = []
    declarations_by_split = {}
    declarations_by_family = {}
    for sample_id, split, family, digest, color_offset in (
        ("mm_train", "train", "simple_process", "a" * 64, 0),
        ("mm_val", "val", "instrumented_vessel", "d" * 64, 37),
        ("mm_test", "test", "multi_sheet_opc", "e" * 64, 73),
    ):
        part = _make_synthetic_fixture(
            tmp_path / f"fixture-{split}",
            sample_id=sample_id,
            split=split,
            family=family,
            semantic_digest=digest,
            color_offset=color_offset,
        )
        shutil.copytree(part / sample_id, synthetic / sample_id)
        declaration = json.loads((part / "manifest.json").read_text(encoding="utf-8"))[
            "samples"
        ][0]
        declarations.append(declaration)
        declarations_by_split[split] = declaration
        declarations_by_family[family] = declaration
    _write_json(
        synthetic / "manifest.json",
        {
            "schema": "pid-agent.multimodal-corpus/1",
            "seed": 42,
            "sample_count": 3,
            "split_counts": {split: 1 for split in declarations_by_split},
            "family_counts": {family: 1 for family in declarations_by_family},
            "symbol_coverage": {
                "covered": len(SYNTHETIC_SYMBOL_KEYS),
                "total": 143,
                "keys": list(SYNTHETIC_SYMBOL_KEYS),
            },
            "qa_min": 30,
            "qa_max": 30,
            "alignment_failures": 0,
            "samples": declarations,
        },
    )
    return digitize, synthetic


def _build_fixture_dataset(
    digitize: Path, synthetic: Path, out: Path, *, overwrite: bool = False
) -> DatasetBuildReport:
    return build_pid_detector_dataset(
        digitize_root=digitize,
        synthetic_root=synthetic,
        class_map_path=MAP_PATH,
        out=out,
        expected_digitize_data_yaml_sha256=hashlib.sha256(
            (digitize / "data.yaml").read_bytes()
        ).hexdigest(),
        expected_synthetic_manifest_sha256=hashlib.sha256(
            (synthetic / "manifest.json").read_bytes()
        ).hexdigest(),
        overwrite=overwrite,
    )


def _relative_tree(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _assert_relative_record(record: dict) -> None:
    relative = record["path"]
    posix = PurePosixPath(relative)
    assert relative and not posix.is_absolute()
    assert "\\" not in relative and ".." not in posix.parts
    assert len(record["sha256"]) == 64
    assert record["bytes"] >= 0


def test_builder_converts_coordinates_and_names_outputs(tmp_path: Path):
    digitize = _make_digitize_fixture(tmp_path / "digitize")
    (digitize / "images" / "0.jpg").rename(digitize / "images" / "0.JPEG")
    synthetic = _make_synthetic_fixture(tmp_path / "synthetic")
    out = tmp_path / "dataset"

    report = _build_fixture_dataset(digitize, synthetic, out)

    assert isinstance(report, DatasetBuildReport)
    assert report.sample_count == 10
    assert report.detection_count == 18
    assert report.group_counts == {
        "external_val": 1,
        "mixed_train": 9,
        "synthetic_test": 0,
        "synthetic_val": 0,
    }
    clean_image = out / "images" / "mixed_train" / "mm_0001-clean150.png"
    clean_label = out / "labels" / "mixed_train" / "mm_0001-clean150.txt"
    assert clean_image.is_file() and clean_label.is_file()
    assert clean_label.read_text(encoding="utf-8") == (
        "0 0.20000000 0.20000000 0.20000000 0.20000000\n"
        "19 0.35000000 0.35000000 0.10000000 0.10000000\n"
    )
    assert clean_image.read_bytes() == (
        synthetic / "mm_0001" / "raster" / "clean150.png"
    ).read_bytes()
    assert not clean_image.is_symlink()
    assert not clean_image.samefile(synthetic / "mm_0001" / "raster" / "clean150.png")
    external_image = out / "images" / "mixed_train" / "digitize-train-000000.jpeg"
    external_label = out / "labels" / "mixed_train" / "digitize-train-000000.txt"
    assert external_image.is_file() and external_label.is_file()
    assert not (out / "images" / "mixed_train" / "digitize-train-000000.jpeg.jpeg").exists()
    assert external_image.read_bytes() == (digitize / "images" / "0.JPEG").read_bytes()
    assert external_label.read_text(encoding="utf-8") == (
        "1 0.50000000 0.50000000 0.40000000 0.20000000\n"
    )
    assert (out / "images" / "external_val" / "digitize-val-000001.jpg").is_file()
    assert (out / "labels" / "external_val" / "digitize-val-000001.txt").is_file()
    assert verify_pid_detector_dataset(out) == replace(report, backup_path=None)


def test_training_and_evaluation_configs_are_disjoint(tmp_path: Path):
    digitize, synthetic = _make_all_split_sources(tmp_path)
    out = tmp_path / "dataset"

    report = _build_fixture_dataset(digitize, synthetic, out)

    assert report.group_counts == {
        "external_val": 1,
        "mixed_train": 9,
        "synthetic_test": 8,
        "synthetic_val": 8,
    }
    assert {path.name for path in (out / "images" / "mixed_train").iterdir()} == {
        "digitize-train-000000.jpg",
        *(f"mm_train-{variant}.png" for variant in SYNTHETIC_VARIANT_DIMENSIONS),
    }
    assert {path.name for path in (out / "images" / "synthetic_val").iterdir()} == {
        *(f"mm_val-{variant}.png" for variant in SYNTHETIC_VARIANT_DIMENSIONS),
    }
    assert {path.name for path in (out / "images" / "external_val").iterdir()} == {
        "digitize-val-000001.jpg"
    }
    assert {path.name for path in (out / "images" / "synthetic_test").iterdir()} == {
        *(f"mm_test-{variant}.png" for variant in SYNTHETIC_VARIANT_DIMENSIONS),
    }
    training = (out / "data.yaml").read_text(encoding="utf-8")
    assert "path: .\n" in training
    assert "train: images/mixed_train\n" in training
    assert "val: images/synthetic_val\n" in training
    assert "images/external_val" not in training
    assert "images/synthetic_test" not in training
    assert "usage_scope: research_only\n" in training
    for filename, group in (
        ("data.external-val.yaml", "external_val"),
        ("data.synthetic-test.yaml", "synthetic_test"),
    ):
        evaluation = (out / filename).read_text(encoding="utf-8")
        assert "evaluation_only: true\n" in evaluation
        assert f"val: images/{group}\n" in evaluation
        assert "train:" not in evaluation
        assert "test:" not in evaluation
        assert "usage_scope: research_only\n" in evaluation


def test_manifest_binds_provenance_hashes_and_actual_label_counts(tmp_path: Path):
    digitize, synthetic = _make_all_split_sources(tmp_path)
    out = tmp_path / "dataset"

    report = _build_fixture_dataset(digitize, synthetic, out)
    manifest_path = out / "manifest.json"
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)

    assert manifest["schema"] == DATASET_SCHEMA
    assert manifest["usage_scope"] == "research_only"
    assert set(manifest) == {
        "schema",
        "usage_scope",
        "class_map",
        "sources",
        "sample_count",
        "detection_count",
        "group_counts",
        "files",
        "samples",
    }
    assert manifest["class_map"] == {
        "path": "class-map.json",
        "sha256": hashlib.sha256(MAP_PATH.read_bytes()).hexdigest(),
        "bytes": MAP_PATH.stat().st_size,
        "registry_fingerprint": REGISTRY_FINGERPRINT,
    }
    assert manifest["sources"] == {
        "digitize": {
            "data_yaml_path": "data.yaml",
            "data_yaml_sha256": hashlib.sha256(
                (digitize / "data.yaml").read_bytes()
            ).hexdigest(),
        },
        "synthetic": {
            "root_manifest_path": "manifest.json",
            "root_manifest_sha256": hashlib.sha256(
                (synthetic / "manifest.json").read_bytes()
            ).hexdigest(),
        },
    }
    assert str(tmp_path) not in manifest_bytes.decode("utf-8")
    assert not any(key in manifest for key in ("created_at", "timestamp", "random", "out"))
    actual_detection_count = 0
    actual_group_counts = {}
    for group in OUTPUT_GROUPS:
        labels = sorted((out / "labels" / group).glob("*.txt"))
        actual_group_counts[group] = len(labels)
        actual_detection_count += sum(
            len([line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()])
            for path in labels
        )
    assert manifest["sample_count"] == report.sample_count == len(manifest["samples"]) == 26
    assert manifest["detection_count"] == report.detection_count == actual_detection_count == 50
    assert manifest["group_counts"] == report.group_counts == actual_group_counts
    assert report.manifest_sha256 == hashlib.sha256(manifest_bytes).hexdigest()

    for sample in manifest["samples"]:
        for field in ("source_image", "source_annotation", "output_image", "output_label"):
            _assert_relative_record(sample[field])
        source_root = digitize if sample["source_type"] == "digitize" else synthetic
        for field in ("source_image", "source_annotation"):
            record = sample[field]
            payload = (source_root / record["path"]).read_bytes()
            assert record["sha256"] == hashlib.sha256(payload).hexdigest()
            assert record["bytes"] == len(payload)
        for field in ("output_image", "output_label"):
            record = sample[field]
            payload = (out / record["path"]).read_bytes()
            assert record["sha256"] == hashlib.sha256(payload).hexdigest()
            assert record["bytes"] == len(payload)
        assert sample["source_image"]["sha256"] == sample["output_image"]["sha256"]
        assert sample["source_split"] in {"train", "val", "test"}
        if sample["source_type"] == "digitize":
            assert sample["family"] is None
            assert sample["variant"] is None
            assert all("exact_symbol_key" not in row for row in sample["detections"])
        else:
            assert sample["family"] and sample["variant"] in SYNTHETIC_VARIANT_DIMENSIONS
            assert all(
                row["exact_symbol_key"] in SYNTHETIC_SYMBOL_KEYS
                for row in sample["detections"]
            )
        assert all(row["class_id"] >= 0 and row["class_key"] for row in sample["detections"])

    listed_files = {}
    for record in manifest["files"]:
        _assert_relative_record(record)
        assert record["path"] not in listed_files
        listed_files[record["path"]] = record
        payload = (out / record["path"]).read_bytes()
        assert record["sha256"] == hashlib.sha256(payload).hexdigest()
        assert record["bytes"] == len(payload)
    assert set(listed_files) == set(_relative_tree(out)) - {"manifest.json"}


@pytest.mark.parametrize(
    "drift",
    [
        "image",
        "label",
        "config",
        "class_map",
        "manifest",
        "extra",
        "missing_label",
        "symlink",
        "hardlink",
    ],
)
def test_verify_rejects_any_output_tree_drift(drift: str, tmp_path: Path):
    digitize = _make_digitize_fixture(tmp_path / "digitize")
    synthetic = _make_synthetic_fixture(tmp_path / "synthetic")
    out = _build_fixture_dataset(digitize, synthetic, tmp_path / "dataset")
    root = Path(out.out)
    assert verify_pid_detector_dataset(root).manifest_sha256 == out.manifest_sha256

    image = root / "images" / "mixed_train" / "mm_0001-clean150.png"
    label = root / "labels" / "mixed_train" / "mm_0001-clean150.txt"
    if drift == "image":
        image.write_bytes(image.read_bytes() + b"drift")
    elif drift == "label":
        label.write_text(label.read_text(encoding="utf-8") + "0 0.5 0.5 0.2 0.2\n")
    elif drift == "config":
        path = root / "data.yaml"
        path.write_text(
            path.read_text(encoding="utf-8").replace(
                "val: images/synthetic_val", "val: images/external_val"
            ),
            encoding="utf-8",
        )
    elif drift == "class_map":
        path = root / "class-map.json"
        path.write_bytes(path.read_bytes() + b"\n")
    elif drift == "manifest":
        path = root / "manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest["sample_count"] += 1
        _write_json(path, manifest)
    elif drift == "extra":
        (root / "orphan.txt").write_text("orphan", encoding="utf-8")
    elif drift == "missing_label":
        label.unlink()
    elif drift == "symlink":
        image.unlink()
        image.symlink_to(synthetic / "mm_0001" / "raster" / "clean150.png")
    else:
        image.unlink()
        os.link(synthetic / "mm_0001" / "raster" / "clean150.png", image)
        assert image.stat().st_nlink == 2

    with pytest.raises(ValueError):
        verify_pid_detector_dataset(root)


def test_existing_output_is_not_clobbered_without_overwrite(tmp_path: Path):
    digitize = _make_digitize_fixture(tmp_path / "digitize")
    synthetic = _make_synthetic_fixture(tmp_path / "synthetic")
    out = tmp_path / "dataset"
    out.mkdir()
    (out / "keep.txt").write_text("original", encoding="utf-8")

    with pytest.raises(FileExistsError):
        _build_fixture_dataset(digitize, synthetic, out)

    assert _relative_tree(out) == {"keep.txt": b"original"}


def test_dangling_output_symlink_is_not_replaced_without_overwrite(tmp_path: Path):
    digitize = _make_digitize_fixture(tmp_path / "digitize")
    synthetic = _make_synthetic_fixture(tmp_path / "synthetic")
    out = tmp_path / "dataset"
    missing_target = tmp_path / "missing-target"
    out.symlink_to(missing_target, target_is_directory=True)
    assert not out.exists() and os.path.lexists(out)

    with pytest.raises(FileExistsError):
        _build_fixture_dataset(digitize, synthetic, out)

    assert out.is_symlink()
    assert os.readlink(out) == str(missing_target)
    assert not missing_target.exists()
    assert not list(tmp_path.glob(".dataset.backup-*"))


def test_late_created_output_is_not_replaced_without_overwrite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    digitize = _make_digitize_fixture(tmp_path / "digitize")
    synthetic = _make_synthetic_fixture(tmp_path / "synthetic")
    out = tmp_path / "dataset"
    original_verify = dataset_module.verify_pid_detector_dataset

    def create_late_output_after_staging_verification(path: Path):
        result = original_verify(path)
        if Path(path) != out and not os.path.lexists(out):
            out.mkdir()
            (out / "late.txt").write_text("late owner", encoding="utf-8")
        return result

    monkeypatch.setattr(
        dataset_module,
        "verify_pid_detector_dataset",
        create_late_output_after_staging_verification,
    )

    with pytest.raises(FileExistsError):
        _build_fixture_dataset(digitize, synthetic, out)

    assert _relative_tree(out) == {"late.txt": b"late owner"}
    assert not list(tmp_path.glob(".dataset.backup-*"))
    assert not list(tmp_path.glob(".dataset.staging-*"))


def test_concurrent_non_overwrite_builders_have_one_winner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    digitize = _make_digitize_fixture(tmp_path / "digitize")
    synthetic = _make_synthetic_fixture(tmp_path / "synthetic")
    out = tmp_path / "dataset"
    barrier = threading.Barrier(2)
    original_install = dataset_module._install_staging_directory

    def synchronized_install(*args, **kwargs):
        barrier.wait(timeout=30)
        return original_install(*args, **kwargs)

    monkeypatch.setattr(
        dataset_module, "_install_staging_directory", synchronized_install
    )
    reports = []
    errors = []

    def run_builder():
        try:
            reports.append(_build_fixture_dataset(digitize, synthetic, out))
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=run_builder, daemon=True) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert all(not thread.is_alive() for thread in threads)
    assert len(reports) == 1
    assert len(errors) == 1 and isinstance(errors[0], FileExistsError)
    assert not list(tmp_path.glob(".dataset.backup-*"))
    assert verify_pid_detector_dataset(out).manifest_sha256 == reports[0].manifest_sha256


def test_staging_failure_leaves_old_output_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    digitize = _make_digitize_fixture(tmp_path / "digitize")
    synthetic = _make_synthetic_fixture(tmp_path / "synthetic")
    out = tmp_path / "dataset"
    _build_fixture_dataset(digitize, synthetic, out)
    before = _relative_tree(out)

    def fail_copy(source, destination):
        raise RuntimeError("injected copy failure")

    monkeypatch.setattr(dataset_module.shutil, "copyfile", fail_copy)
    with pytest.raises(RuntimeError, match="injected copy failure"):
        _build_fixture_dataset(digitize, synthetic, out, overwrite=True)

    assert _relative_tree(out) == before
    assert not list(tmp_path.glob(".dataset.staging-*"))
    assert not list(tmp_path.glob(".dataset.commit-*.json"))


def test_overwrite_retains_a_restorable_backup(tmp_path: Path):
    digitize = _make_digitize_fixture(tmp_path / "digitize")
    synthetic = _make_synthetic_fixture(tmp_path / "synthetic")
    out = tmp_path / "dataset"
    first = _build_fixture_dataset(digitize, synthetic, out)
    before = _relative_tree(out)
    (digitize / "labels" / "train" / "0.txt").write_text(
        "0 0.5 0.5 0.4 0.2\n", encoding="utf-8"
    )

    second = _build_fixture_dataset(digitize, synthetic, out, overwrite=True)

    assert second.backup_path is not None
    backup = Path(second.backup_path)
    assert _relative_tree(backup) == before
    assert verify_pid_detector_dataset(backup).manifest_sha256 == first.manifest_sha256
    assert verify_pid_detector_dataset(out).manifest_sha256 == second.manifest_sha256
    assert second.manifest_sha256 != first.manifest_sha256


def test_interrupted_rename_recovers_previous_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    digitize = _make_digitize_fixture(tmp_path / "digitize")
    synthetic = _make_synthetic_fixture(tmp_path / "synthetic")
    out = tmp_path / "dataset"
    first = _build_fixture_dataset(digitize, synthetic, out)
    before = _relative_tree(out)
    original_replace = dataset_module.os.replace

    def interrupted(source, destination):
        if Path(destination) == out:
            raise KeyboardInterrupt("injected interrupted rename")
        return original_replace(source, destination)

    with monkeypatch.context() as patch:
        patch.setattr(dataset_module.os, "replace", interrupted)
        with pytest.raises(KeyboardInterrupt, match="interrupted rename"):
            _build_fixture_dataset(digitize, synthetic, out, overwrite=True)
    assert not out.exists()
    assert len(list(tmp_path.glob(".dataset.commit-*.json"))) == 1

    dataset_module._recover_interrupted_commit(out)

    assert _relative_tree(out) == before
    assert verify_pid_detector_dataset(out).manifest_sha256 == first.manifest_sha256
    assert not list(tmp_path.glob(".dataset.commit-*.json"))
    assert not list(tmp_path.glob(".dataset.staging-*"))


def _builder_cli(
    worktree: Path,
    digitize: Path,
    synthetic: Path,
    out: Path,
    report: Path,
    *,
    class_map: Path = MAP_PATH,
) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONPATH": str(worktree / "backend")}
    env.pop("PID_AGENT_SYMBOL_PATHS", None)
    env.pop("AGENTCAD_SYMBOL_PATHS", None)
    return subprocess.run(
        [
            sys.executable,
            str(worktree / "scripts" / "build_pid_detector_dataset.py"),
            "--digitize-root",
            str(digitize),
            "--synthetic-root",
            str(synthetic),
            "--class-map",
            str(class_map),
            "--out",
            str(out),
            "--expected-digitize-data-yaml-sha256",
            hashlib.sha256((digitize / "data.yaml").read_bytes()).hexdigest(),
            "--expected-synthetic-manifest-sha256",
            hashlib.sha256((synthetic / "manifest.json").read_bytes()).hexdigest(),
            "--report",
            str(report),
        ],
        cwd=worktree,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_cli_fresh_process_report_replay_and_verification(tmp_path: Path):
    worktree = Path(__file__).parents[2]
    digitize = _make_digitize_fixture(tmp_path / "sources-one" / "digitize")
    synthetic = _make_synthetic_fixture(tmp_path / "sources-one" / "synthetic")
    first_out = tmp_path / "output-one" / "dataset"
    first_report_path = tmp_path / "reports" / "pid-detector-dataset-summary.json"
    first_report_path.parent.mkdir(parents=True)
    first_report_path.write_bytes(b'{"existing": "replace atomically"}\n')

    first = _builder_cli(worktree, digitize, synthetic, first_out, first_report_path)

    assert first.returncode == 0, first.stdout + first.stderr
    stdout_payload = json.loads(first.stdout)
    report_payload = json.loads(first_report_path.read_text(encoding="utf-8"))
    assert stdout_payload == report_payload
    assert not list(
        first_report_path.parent.glob(".pid-detector-dataset-summary.json-*.tmp")
    )
    assert stdout_payload["usage_scope"] == "research_only"
    assert stdout_payload["sample_count"] == 10
    assert stdout_payload["detection_count"] == 18
    assert stdout_payload["out"] == str(first_out)
    assert stdout_payload["backup_path"] is None
    assert verify_pid_detector_dataset(first_out).manifest_sha256 == (
        stdout_payload["manifest_sha256"]
    )

    replay_digitize = tmp_path / "sources-two" / "digitize"
    replay_synthetic = tmp_path / "sources-two" / "synthetic"
    replay_digitize.parent.mkdir(parents=True)
    shutil.copytree(digitize, replay_digitize)
    shutil.copytree(synthetic, replay_synthetic)
    second_out = tmp_path / "output-two" / "dataset"
    second = _builder_cli(
        worktree,
        replay_digitize,
        replay_synthetic,
        second_out,
        tmp_path / "output-two" / "report.json",
    )

    assert second.returncode == 0, second.stdout + second.stderr
    second_payload = json.loads(second.stdout)
    assert second_payload["manifest_sha256"] == stdout_payload["manifest_sha256"]
    assert _relative_tree(second_out) == _relative_tree(first_out)

    env = {**os.environ, "PYTHONPATH": str(worktree / "backend")}
    env.pop("PID_AGENT_SYMBOL_PATHS", None)
    env.pop("AGENTCAD_SYMBOL_PATHS", None)
    verified = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "from pathlib import Path; "
                "from agentcad.pid_detector_dataset import verify_pid_detector_dataset; "
                f"report = verify_pid_detector_dataset(Path({str(first_out)!r})); "
                "assert report.sample_count == 10 and report.detection_count == 18; "
                "print(report.manifest_sha256)"
            ),
        ],
        cwd=worktree,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert verified.returncode == 0, verified.stdout + verified.stderr
    assert verified.stdout.strip() == stdout_payload["manifest_sha256"]


def _load_builder_script():
    path = Path(__file__).parents[2] / "scripts" / "build_pid_detector_dataset.py"
    spec = importlib.util.spec_from_file_location("phase5a_builder_script_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    "destination",
    [
        "output_manifest",
        "output_label",
        "output_config",
        "output_extra",
        "digitize_manifest",
        "synthetic_manifest",
        "class_map",
        "symlink_to_class_map",
    ],
)
def test_cli_rejects_report_destinations_that_can_corrupt_delivery_or_inputs(
    destination: str, tmp_path: Path
):
    worktree = Path(__file__).parents[2]
    digitize = _make_digitize_fixture(tmp_path / "digitize")
    synthetic = _make_synthetic_fixture(tmp_path / "synthetic")
    class_map = tmp_path / "class-map.json"
    shutil.copyfile(MAP_PATH, class_map)
    out = tmp_path / "dataset"
    destinations = {
        "output_manifest": out / "manifest.json",
        "output_label": out / "labels" / "mixed_train" / "mm_0001-clean150.txt",
        "output_config": out / "data.yaml",
        "output_extra": out / "unexpected-report.json",
        "digitize_manifest": digitize / "data.yaml",
        "synthetic_manifest": synthetic / "manifest.json",
        "class_map": class_map,
        "symlink_to_class_map": tmp_path / "report-link.json",
    }
    report = destinations[destination]
    protected = (digitize / "data.yaml", synthetic / "manifest.json", class_map)
    before = {path: path.read_bytes() for path in protected}
    if destination == "symlink_to_class_map":
        report.symlink_to(class_map)

    result = _builder_cli(
        worktree, digitize, synthetic, out, report, class_map=class_map
    )

    assert result.returncode != 0
    assert "report" in result.stderr.lower()
    assert not out.exists()
    for path, payload in before.items():
        assert path.read_bytes() == payload
    if destination == "symlink_to_class_map":
        assert report.is_symlink()


def test_report_atomic_write_failure_preserves_existing_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    module = _load_builder_script()
    report = tmp_path / "report.json"
    original = b'{"existing": true}\n'
    report.write_bytes(original)
    original_replace = module.os.replace

    def fail_report_rename(source, destination):
        if Path(destination) == report:
            raise OSError("injected report rename failure")
        return original_replace(source, destination)

    monkeypatch.setattr(module.os, "replace", fail_report_rename)
    with pytest.raises(OSError, match="injected report rename failure"):
        module._write_report_atomic(report, {"replacement": True})

    assert report.read_bytes() == original
    assert not list(tmp_path.glob(".report.json-*.tmp"))


def test_builder_rejects_quantization_that_collapses_positive_box(tmp_path: Path):
    digitize = _make_digitize_fixture(tmp_path / "digitize")
    synthetic = _make_synthetic_fixture(tmp_path / "synthetic")
    (digitize / "labels" / "train" / "0.txt").write_text(
        "1 0.5 0.5 0.0000000001 0.2\n", encoding="utf-8"
    )
    out = tmp_path / "dataset"

    with pytest.raises(ValueError, match="quantized|box"):
        _build_fixture_dataset(digitize, synthetic, out)

    assert not out.exists()
    assert not list(tmp_path.glob(".dataset.staging-*"))


def test_yolo_formatting_rejects_boundary_rounding_outside_image():
    detection = SourceDetection(
        0,
        "gate_valve",
        "gate_valve",
        0.9999999955,
        0.5,
        0.00000001,
        0.2,
        "gate_valve",
        "el_gate",
    )
    dataset_module._validate_normalized_box(
        detection.x_center, detection.y_center, detection.width, detection.height
    )
    assert f"{detection.x_center:.8f}" == "1.00000000"

    with pytest.raises(ValueError, match="quantized|box"):
        dataset_module._yolo_label_bytes((detection,))


@pytest.mark.parametrize(
    "row",
    [
        "0 0.5 0.5 0.00000000 0.2",
        "0 0.5 0.5 -0.00000001 0.2",
        "0 0.5 0.5 nan 0.2",
        "0 1.00000000 0.5 0.00000002 0.2",
    ],
)
def test_emitted_rows_require_finite_positive_in_image_boxes(row: str):
    with pytest.raises(ValueError):
        dataset_module._emitted_label_line_count((row + "\n").encode("utf-8"), "test")


def test_generated_dataset_and_atomic_sidecars_are_git_ignored():
    worktree = Path(__file__).parents[2]
    paths = (
        "research_examples/pid-detector-mixed/manifest.json",
        "research_examples/.pid-detector-mixed.staging-test/manifest.json",
        "research_examples/.pid-detector-mixed.backup-test/manifest.json",
        "research_examples/.pid-detector-mixed.commit-test.json",
        "research_examples/.pid-detector-mixed.lock",
    )

    for relative in paths:
        result = subprocess.run(
            ["git", "check-ignore", "-q", relative],
            cwd=worktree,
            capture_output=True,
            check=False,
        )
        assert result.returncode == 0, relative
