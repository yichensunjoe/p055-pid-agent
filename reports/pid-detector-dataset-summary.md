# Phase 5A mixed P&ID detector dataset summary

Date: 2026-12-11

Status: **PASS**

Usage scope: **`research_only`**

Commit status: reviewed before commit and included in the authorized Phase 5A feature commit.

## Delivered result

The frozen-source CLI build delivered **4,500 images and 98,250 detections** at `research_examples/pid-detector-mixed/`. The real report path was `reports/pid-detector-dataset-summary.json`, outside the output tree. The original CLI result is retained under `build.raw_result` in the JSON summary.

| Domain | Images | Detections |
| --- | --- | --- |
| Digitize external | 500 | 59498 |
| Phase 4C synthetic | 4000 | 38752 |
| **Total** | **4500** | **98250** |

| Output group | Images | Detections |
| --- | --- | --- |
| mixed_train | 2400 | 67642 |
| synthetic_val | 1200 | 10384 |
| external_val | 100 | 11840 |
| synthetic_test | 800 | 8384 |

`data.yaml` trains only on `images/mixed_train` and validates only on `images/synthetic_val`. `data.external-val.yaml` and `data.synthetic-test.yaml` are evaluation-only. External val and synthetic test are absent from `data.yaml` train/val.

### Source splits

| Domain | Source split | Source samples/images | Output image instances | Detections | Output group |
| --- | --- | --- | --- | --- | --- |
| digitize | train | 400 | 400 | 47658 | mixed_train |
| digitize | val | 100 | 100 | 11840 | external_val |
| synthetic | train | 250 | 2000 | 19984 | mixed_train |
| synthetic | val | 150 | 1200 | 10384 | synthetic_val |
| synthetic | test | 100 | 800 | 8384 | synthetic_test |

### Synthetic variants

| Variant | Images | Detections |
| --- | --- | --- |
| clean150 | 500 | 4844 |
| clean200 | 500 | 4844 |
| rotate | 500 | 4844 |
| gaussian | 500 | 4844 |
| salt_pepper | 500 | 4844 |
| jpeg | 500 | 4844 |
| monochrome | 500 | 4844 |
| linewidth_paper | 500 | 4844 |

### Synthetic families

| Family | Source samples | Exclusive split | Detections across eight variants |
| --- | --- | --- | --- |
| control_valve_bypass | 50 | train | 3200 |
| coverage_test | 50 | test | 4384 |
| coverage_train | 50 | train | 4384 |
| coverage_val | 50 | val | 4384 |
| heat_exchanger_utility | 50 | val | 2800 |
| instrumented_vessel | 50 | val | 3200 |
| multi_sheet_opc | 50 | test | 4000 |
| parallel_pumps | 50 | train | 2400 |
| recycle_branch | 50 | train | 6400 |
| simple_process | 50 | train | 3600 |

## Identities

| Identity | Value |
| --- | --- |
| Output manifest SHA-256 | `9bada19faadd49a7c22e5c03fd3d935642deed11cb831d75ef602a4903d0429e` |
| Output manifest bytes | 42339544 |
| Class map SHA-256 | `ec9ffcfcf4e57edb01ab434fa6fbdd12fa3828532d2477a913c4331abe4653b2` |
| Class map bytes | 34308 |
| Registry fingerprint | `98c9d82e640ac88f5d8df531c6727177d55de77b726f5f5b8eda4e44640e4018` |
| Digitize data.yaml SHA-256 | `bd8156f5315ac5badb623774301c084845a89c640533100f0d62ff1abfc24ec0` |
| Digitize README SHA-256 | `fc3058fc0132db57a7f282c2c88b15cc036a485e4785e6ff328e518bd3c3e529` |
| Synthetic root manifest SHA-256 | `a688d64b3e42d7301de32a84fed86d0133cbb83c5e99e8aba9f62c1624e3944a` |

The class map contains **149 stable classes** (IDs 0–149 except unused ID 14), **32 external mappings**, and **144 visible exact-symbol mappings**. External detection rows never acquire an exact key; synthetic rows retain their actual exact registry key.

## Source discrepancies and usage boundary

- The mirror README declares **47,258 train + 11,740 val = 58,998 boxes**. Actual parsed labels contain **47,658 + 11,840 = 59,498**, exactly **400 train + 100 val = 500 more boxes**. Every actual label was preserved and audited; no source label was edited to fit the README.
- README and source `data.yaml` declare `images/train` and `images/val`; the actual source is flat `images/{0..499}.jpg`, with split membership recovered from `labels/{train,val}/{id}.txt`.
- `research_examples/external-pid-corpus/SOURCES.md` also calls the mirror images PNG although the verified files are JPEG; its documentation reconciliation is Task 5 scope.
- The local mirror README says **“This dataset is provided for research purposes only.”** There is no independent LICENSE file. This stricter local restriction governs over less-specific upstream public-use wording.
- Known domain gap: the external corpus is synthetic scanned P&ID imagery with 32 coarse labels; Phase 4C is local-registry synthetic imagery with 144 exact symbols and controlled degradations. This does not establish real-customer, hand-drawn, historical-CAD, or cross-domain generalization.

## Hermetic smoke gate

Python: `3.12.13 | packaged by conda-forge | (main, Mar  5 2026, 17:06:14) [Clang 19.1.7 ]`. `torch`, `torchvision`, `ultralytics`, `tensorflow`, and `jax` were all absent; no dependency was installed.

| Command | Observed result |
| --- | --- |
| `PYTHONPATH=backend $MAIN_ROOT/.venv/bin/python -m pytest backend/tests/test_pid_detector_dataset.py::test_cli_fresh_process_report_replay_and_verification -q -W error::UserWarning` | 1 passed in 0.80s |
| `PYTHONPATH=backend $MAIN_ROOT/.venv/bin/python -m pytest backend/tests/test_pid_detector_dataset.py -q -W error::UserWarning` | 109 passed in 5.58s |
| `PYTHONPATH=backend $MAIN_ROOT/.venv/bin/python -m pytest backend/tests/test_multimodal_pid_corpus.py -q` | 33 passed, 2 warnings in 110.62s |

The multimodal run emitted the two previously documented unrelated Pydantic warnings in `cable_models.py:35` and `semantic_diff_models.py:55`.

## Independent fresh-process audit

Implementation: `.superpowers/sdd/2026-12-11-phase5a-pid-detector-dataset/task-4-independent-audit.py`

Audit script SHA-256: `7e2c72c0477ac492ec1fd8f3d7128da5ddd5d648721646eddbeaea2650405e16`

Evidence: `.superpowers/sdd/2026-12-11-phase5a-pid-detector-dataset/task-4-independent-audit.json`

Method: fresh process; raw source parse/decode/hash; independent expected delivery reconstruction; no production import; Pillow `12.3.0`; production imports `[]`.

- Independently decoded **500 external + 4,000 synthetic source images** and all **4,500 delivered images**.
- Parsed every external YOLO label and every synthetic COCO/transform/class declaration, then parsed all **4,500 output labels / 98,250 rows**.
- Recomputed **38,503 source hashes**: 1,002 external records including data/README and 37,501 synthetic records including the root manifest, 500 per-sample manifests, and 37,000 declared sample files. All 500 synthetic file inventories matched.
- Recomputed every output hash/size and independently reconstructed the complete canonical manifest and all **9,004 non-manifest files**; the manifest itself is **42,339,544 bytes** and reconstructs byte-for-byte.
- Verified **zero missing/orphan pairs**, exactly 10 expected directories, 9,005 regular single-link files including the manifest, and the four group assignments.
- Verified exact-key absence on **59,498 external detection rows** and exact-key presence/agreement on **38,752 synthetic rows**. All **144 exact keys** occur across the synthetic corpus.
- Verified no cross-split source-image or semantic-content reuse, family-exclusive splits, and the train/val config exclusions.

## Replay and recursive byte comparison

Evidence: `.superpowers/sdd/2026-12-11-phase5a-pid-detector-dataset/task-4-replay.json`.

A fresh CLI process rebuilt into a disposable temporary directory. Root manifests are byte-identical at `9bada19faadd49a7c22e5c03fd3d935642deed11cb831d75ef602a4903d0429e`. Recursive comparison used `filecmp.cmp(..., shallow=False)` on **9005 files**: 4500 images, 4500 labels, 4 config/class-map files, and the root manifest. Relative file and directory inventories also matched; 10 directories were compared. The disposable replay was deleted after evidence capture: **True**.

Environment-dependent difference: original uses research_examples/pid-detector-mixed; replay report contains its disposable absolute output path. Delivered dataset-tree difference: **none**.

## Actual visual review

Review tool: **ReadMediaFile**. Every overlay below was opened; native-resolution side-panel and image regions were used where full-canvas downsampling would hide text. The three contact sheets were also opened. File existence was not used as visual evidence.

External selection algorithm: sort by output name, select an image iff it adds an unseen source label, stop only when all 32 labels are seen. This selected three images with 90/92/95 boxes. Ten `clean150` representatives use the first output name in each sorted family. The eight-variant sample is `mm_0011`, deliberately distinct from the ten family representatives.

### External overlays actually viewed

- `.freebuff/phase5a-detector-dataset/external/01-digitize-train-000000.png`
- `.freebuff/phase5a-detector-dataset/external/02-digitize-train-000001.png`
- `.freebuff/phase5a-detector-dataset/external/03-digitize-train-000003.png`

### Ten clean150 family overlays actually viewed

- `.freebuff/phase5a-detector-dataset/synthetic-clean150/control_valve_bypass-mm_0003-clean150.png`
- `.freebuff/phase5a-detector-dataset/synthetic-clean150/coverage_test-mm_0010-clean150.png`
- `.freebuff/phase5a-detector-dataset/synthetic-clean150/coverage_train-mm_0005-clean150.png`
- `.freebuff/phase5a-detector-dataset/synthetic-clean150/coverage_val-mm_0008-clean150.png`
- `.freebuff/phase5a-detector-dataset/synthetic-clean150/heat_exchanger_utility-mm_0007-clean150.png`
- `.freebuff/phase5a-detector-dataset/synthetic-clean150/instrumented_vessel-mm_0006-clean150.png`
- `.freebuff/phase5a-detector-dataset/synthetic-clean150/multi_sheet_opc-mm_0009-clean150.png`
- `.freebuff/phase5a-detector-dataset/synthetic-clean150/parallel_pumps-mm_0002-clean150.png`
- `.freebuff/phase5a-detector-dataset/synthetic-clean150/recycle_branch-mm_0004-clean150.png`
- `.freebuff/phase5a-detector-dataset/synthetic-clean150/simple_process-mm_0001-clean150.png`

### Eight variants of mm_0011 actually viewed

- `.freebuff/phase5a-detector-dataset/synthetic-eight-variants/mm_0011-clean150.png`
- `.freebuff/phase5a-detector-dataset/synthetic-eight-variants/mm_0011-clean200.png`
- `.freebuff/phase5a-detector-dataset/synthetic-eight-variants/mm_0011-rotate.png`
- `.freebuff/phase5a-detector-dataset/synthetic-eight-variants/mm_0011-gaussian.png`
- `.freebuff/phase5a-detector-dataset/synthetic-eight-variants/mm_0011-salt_pepper.png`
- `.freebuff/phase5a-detector-dataset/synthetic-eight-variants/mm_0011-jpeg.png`
- `.freebuff/phase5a-detector-dataset/synthetic-eight-variants/mm_0011-monochrome.png`
- `.freebuff/phase5a-detector-dataset/synthetic-eight-variants/mm_0011-linewidth_paper.png`

### Contact sheets actually viewed

- `.freebuff/phase5a-detector-dataset/contact-sheets/external-01.png`
- `.freebuff/phase5a-detector-dataset/contact-sheets/synthetic-clean150-ten-families.png`
- `.freebuff/phase5a-detector-dataset/contact-sheets/synthetic-eight-variants.png`

### Visual findings and limits

- Reviewed external rectangles enclose the corresponding visible valves, instruments, connectors, and other depicted symbols in the full views and detailed crops; no box-to-symbol displacement was observed.
- All 32 external source labels are covered by the three deterministic selections. Source labels and mapped detection class IDs/keys are visible; Butterfly_Valve_Alt retains its source label while mapping to butterfly_valve class ID 4.
- Every reviewed external detection panel row shows exact_symbol_key=<absent>.
- Every reviewed synthetic detection panel row has a populated exact_symbol_key equal to its source label, including specialized symbols assigned to shared detection classes.
- The ten clean150 family samples show boxes around the visible registry symbols without observed displacement. Lines and textual annotations are not incorrectly substituted for symbol detections.
- All eight mm_0011 variants were inspected. The clean200 scaling and rotate geometry move with their boxes; gaussian, salt_pepper, jpeg, monochrome, and linewidth_paper preserve the reviewed box locations and exact-key identities.
- Dense external images and the wide recycle_branch sample have overlapping on-image caption text; native-resolution side panels were used to read every listed provenance row. This is overlay readability congestion, not an observed box-coordinate mismatch.
- Visual acceptance covers only the listed deterministic samples and annotation/provenance alignment.
- It is not detector training, model accuracy, mAP/F1/PIDQA evaluation, engineering approval, or evidence of real-world domain generalization.

## External source-label counts

| Source ID | Source label | Class ID | Class key | Images containing | Boxes |
| --- | --- | --- | --- | --- | --- |
| 0 | `Gate_Valve` | 0 | `gate_valve` | 478 | 1656 |
| 1 | `Globe_Valve` | 1 | `globe_valve` | 483 | 1810 |
| 2 | `Ball_Valve` | 2 | `ball_valve` | 481 | 1749 |
| 3 | `Plug_Valve` | 3 | `plug_valve` | 487 | 1768 |
| 4 | `Butterfly_Valve` | 4 | `butterfly_valve` | 482 | 1813 |
| 5 | `Needle_Valve` | 5 | `needle_valve` | 482 | 1834 |
| 6 | `Orifice` | 6 | `orifice` | 486 | 1668 |
| 7 | `Check_Valve` | 7 | `check_valve` | 478 | 1711 |
| 8 | `3-Way_Valve` | 8 | `three_way_valve` | 485 | 1807 |
| 9 | `Angle_Valve` | 9 | `angle_valve` | 484 | 1701 |
| 10 | `Diaphragm_Valve` | 10 | `diaphragm_valve` | 485 | 1756 |
| 11 | `Double_Block_Valve` | 11 | `double_block_valve` | 483 | 1840 |
| 12 | `Flame_Arrestor` | 12 | `flame_arrestor` | 479 | 1780 |
| 13 | `Control_Valve` | 13 | `control_valve` | 478 | 1730 |
| 14 | `Butterfly_Valve_Alt` | 4 | `butterfly_valve` | 480 | 1724 |
| 15 | `Blind_Flange` | 15 | `blind_flange` | 483 | 1820 |
| 16 | `Safety_Valve` | 16 | `safety_valve` | 480 | 1737 |
| 17 | `Relief_Valve` | 17 | `relief_valve` | 482 | 1739 |
| 18 | `Pressure_Relief_Valve` | 18 | `pressure_relief_valve` | 475 | 1700 |
| 19 | `Reducer` | 19 | `reducer` | 481 | 1715 |
| 20 | `Strainer` | 20 | `strainer` | 500 | 5625 |
| 21 | `Spectacle_Blind` | 21 | `spectacle_blind` | 482 | 1686 |
| 22 | `Spacer` | 22 | `spacer` | 479 | 1687 |
| 23 | `Silencer` | 23 | `silencer` | 483 | 1657 |
| 24 | `Closed_Valve` | 24 | `closed_valve` | 481 | 1806 |
| 25 | `Indicator_General` | 25 | `indicator_general` | 480 | 1666 |
| 26 | `Rotameter` | 26 | `rotameter` | 487 | 1758 |
| 27 | `Solenoid_Valve` | 27 | `solenoid_valve` | 491 | 1766 |
| 28 | `Differential_Indicator` | 28 | `differential_indicator` | 483 | 1743 |
| 29 | `Static_Mixer` | 29 | `static_mixer` | 474 | 1620 |
| 30 | `Position_Switch` | 30 | `position_switch` | 485 | 1723 |
| 31 | `Controller` | 31 | `controller` | 479 | 1703 |

## All detection-class counts

| Class ID | Class key | External boxes | Synthetic boxes | Total boxes |
| --- | --- | --- | --- | --- |
| 0 | `gate_valve` | 1656 | 7608 | 9264 |
| 1 | `globe_valve` | 1810 | 416 | 2226 |
| 2 | `ball_valve` | 1749 | 3208 | 4957 |
| 3 | `plug_valve` | 1768 | 8 | 1776 |
| 4 | `butterfly_valve` | 3537 | 8 | 3545 |
| 5 | `needle_valve` | 1834 | 408 | 2242 |
| 6 | `orifice` | 1668 | 8 | 1676 |
| 7 | `check_valve` | 1711 | 4024 | 5735 |
| 8 | `three_way_valve` | 1807 | 16 | 1823 |
| 9 | `angle_valve` | 1701 | 8 | 1709 |
| 10 | `diaphragm_valve` | 1756 | 16 | 1772 |
| 11 | `double_block_valve` | 1840 | 0 | 1840 |
| 12 | `flame_arrestor` | 1780 | 8 | 1788 |
| 13 | `control_valve` | 1730 | 424 | 2154 |
| 15 | `blind_flange` | 1820 | 8 | 1828 |
| 16 | `safety_valve` | 1737 | 0 | 1737 |
| 17 | `relief_valve` | 1739 | 0 | 1739 |
| 18 | `pressure_relief_valve` | 1700 | 0 | 1700 |
| 19 | `reducer` | 1715 | 16 | 1731 |
| 20 | `strainer` | 5625 | 2408 | 8033 |
| 21 | `spectacle_blind` | 1686 | 24 | 1710 |
| 22 | `spacer` | 1687 | 0 | 1687 |
| 23 | `silencer` | 1657 | 0 | 1657 |
| 24 | `closed_valve` | 1806 | 0 | 1806 |
| 25 | `indicator_general` | 1666 | 0 | 1666 |
| 26 | `rotameter` | 1758 | 0 | 1758 |
| 27 | `solenoid_valve` | 1766 | 8 | 1774 |
| 28 | `differential_indicator` | 1743 | 0 | 1743 |
| 29 | `static_mixer` | 1620 | 0 | 1620 |
| 30 | `position_switch` | 1723 | 0 | 1723 |
| 31 | `controller` | 1703 | 0 | 1703 |
| 32 | `analyzer_indicator` | 0 | 8 | 8 |
| 33 | `dwg_gas_field_instrument_disc` | 0 | 16 | 16 |
| 34 | `dwg_gas_pressure_transmitter` | 0 | 8 | 8 |
| 35 | `pressure_indicator` | 0 | 2808 | 2808 |
| 36 | `level_gauge` | 0 | 408 | 408 |
| 37 | `flow_indicator` | 0 | 8 | 8 |
| 38 | `temperature_transmitter` | 0 | 8 | 8 |
| 39 | `temperature_indicator` | 0 | 408 | 408 |
| 40 | `temperature_element` | 0 | 8 | 8 |
| 41 | `dwg_gas_proportioning_pump` | 0 | 8 | 8 |
| 42 | `dwg_gas_membrane_compressor` | 0 | 8 | 8 |
| 43 | `dwg_gas_fan_blower` | 0 | 8 | 8 |
| 44 | `octagon_box` | 0 | 8 | 8 |
| 45 | `hexagon_tag` | 0 | 8 | 8 |
| 46 | `revision_cloud` | 0 | 8 | 8 |
| 47 | `block_arrow_right` | 0 | 8 | 8 |
| 48 | `parallelogram_io` | 0 | 1960 | 1960 |
| 49 | `callout_bubble` | 0 | 8 | 8 |
| 50 | `trapezoid_hopper` | 0 | 16 | 16 |
| 51 | `cube_cabinet` | 0 | 8 | 8 |
| 52 | `cylinder_vessel` | 0 | 8 | 8 |
| 53 | `diamond_decision` | 0 | 8 | 8 |
| 54 | `dwg_gas_carbon_14_removal_unit` | 0 | 8 | 8 |
| 55 | `dwg_gas_krypton_separation_unit` | 0 | 8 | 8 |
| 56 | `dwg_gas_entrainment_separator` | 0 | 8 | 8 |
| 57 | `dwg_gas_bubble_separator` | 0 | 8 | 8 |
| 58 | `dwg_gas_bubble_generator` | 0 | 8 | 8 |
| 59 | `dwg_gas_tritium_separation_tower_t101` | 0 | 8 | 8 |
| 60 | `dwg_gas_tritium_separation_tower_t102` | 0 | 8 | 8 |
| 61 | `dwg_gas_tritium_separation_tower_t201` | 0 | 8 | 8 |
| 62 | `dwg_gas_tritium_separation_tower_t202` | 0 | 8 | 8 |
| 63 | `dwg_gas_tritium_capture_tower_u` | 0 | 8 | 8 |
| 64 | `safety_relief_valve` | 0 | 400 | 400 |
| 65 | `rupture_disc` | 0 | 8 | 8 |
| 66 | `horizontal_vessel` | 0 | 408 | 408 |
| 67 | `reactor_vessel` | 0 | 16 | 16 |
| 68 | `open_tank` | 0 | 8 | 8 |
| 69 | `drain_vessel` | 0 | 808 | 808 |
| 70 | `gas_tank` | 0 | 8 | 8 |
| 71 | `separator_vessel` | 0 | 8 | 8 |
| 72 | `fractionation_column` | 0 | 8 | 8 |
| 73 | `buffer_tank` | 0 | 6008 | 6008 |
| 74 | `dwg_gas_coolant_salt_fill_drain_tank` | 0 | 8 | 8 |
| 75 | `dwg_gas_coolant_salt_pump_capsule` | 0 | 8 | 8 |
| 76 | `dwg_gas_pressurized_decay_tank` | 0 | 8 | 8 |
| 77 | `dwg_gas_fertile_salt_discharge_buffer_tank` | 0 | 8 | 8 |
| 78 | `dwg_gas_fertile_salt_drain_tank` | 0 | 8 | 8 |
| 79 | `dwg_gas_fertile_salt_pump_capsule` | 0 | 8 | 8 |
| 80 | `dwg_gas_fertile_salt_overflow_tank` | 0 | 8 | 8 |
| 81 | `dwg_gas_fertile_salt_charge_buffer_tank` | 0 | 8 | 8 |
| 82 | `dwg_gas_emergency_salt_drain_tank` | 0 | 8 | 8 |
| 83 | `dwg_gas_molten_salt_mixing_tank` | 0 | 8 | 8 |
| 84 | `dwg_gas_fuel_salt_discharge_buffer_tank` | 0 | 16 | 16 |
| 85 | `dwg_gas_fuel_salt_pump_capsule` | 0 | 8 | 8 |
| 86 | `dwg_gas_fuel_salt_overflow_tank` | 0 | 8 | 8 |
| 87 | `dwg_gas_fuel_salt_charge_buffer_tank` | 0 | 8 | 8 |
| 88 | `dwg_gas_helium_storage_tank_compact` | 0 | 8 | 8 |
| 89 | `dwg_gas_argon_storage_tank` | 0 | 8 | 8 |
| 90 | `dwg_gas_buffer_tank_capsule` | 0 | 8 | 8 |
| 91 | `dwg_gas_thorium_fuel_online_charge_tank` | 0 | 8 | 8 |
| 92 | `dwg_gas_uranium_fuel_online_charge_tank` | 0 | 8 | 8 |
| 93 | `dwg_gas_oxidation_discharge_unit` | 0 | 8 | 8 |
| 94 | `dashed_cabinet` | 0 | 8 | 8 |
| 95 | `dwg_gas_aerosol_condenser_box` | 0 | 8 | 8 |
| 96 | `dwg_gas_retention_coil` | 0 | 8 | 8 |
| 97 | `condenser` | 0 | 8 | 8 |
| 98 | `heat_exchanger_horizontal_shell` | 0 | 408 | 408 |
| 99 | `heat_exchanger` | 0 | 8 | 8 |
| 100 | `plate_heat_exchanger` | 0 | 8 | 8 |
| 101 | `electric_heater` | 0 | 16 | 16 |
| 102 | `air_cooler` | 0 | 8 | 8 |
| 103 | `spiral_plate_heat_exchanger` | 0 | 8 | 8 |
| 104 | `spray_nozzle` | 0 | 8 | 8 |
| 105 | `floor_drain` | 0 | 8 | 8 |
| 106 | `open_funnel` | 0 | 8 | 8 |
| 107 | `vent_to_atmosphere` | 0 | 8 | 8 |
| 108 | `booster_pump` | 0 | 8 | 8 |
| 109 | `positive_displacement_pump` | 0 | 8 | 8 |
| 110 | `vacuum_pump` | 0 | 8 | 8 |
| 111 | `centrifugal_pump` | 0 | 4008 | 4008 |
| 112 | `screw_pump` | 0 | 8 | 8 |
| 113 | `agitator` | 0 | 8 | 8 |
| 114 | `venturi_mixer` | 0 | 8 | 8 |
| 115 | `pipe_tee` | 0 | 8 | 8 |
| 116 | `flange_pair` | 0 | 16 | 16 |
| 117 | `flexible_hose` | 0 | 8 | 8 |
| 118 | `steam_trap` | 0 | 8 | 8 |
| 119 | `line_break` | 0 | 8 | 8 |
| 120 | `sight_glass` | 0 | 8 | 8 |
| 121 | `metal_expansion_joint` | 0 | 8 | 8 |
| 122 | `off_page_connector_in` | 0 | 800 | 800 |
| 123 | `off_page_connector_out` | 0 | 800 | 800 |
| 124 | `dwg_gas_tf_adsorption_bed` | 0 | 8 | 8 |
| 125 | `dwg_gas_molecular_sieve_adsorption_bed_split` | 0 | 8 | 8 |
| 126 | `dwg_gas_molecular_sieve_detritiation_unit` | 0 | 8 | 8 |
| 127 | `dwg_gas_tritium_storage_bed` | 0 | 8 | 8 |
| 128 | `dwg_gas_tritiated_water_molecular_sieve` | 0 | 8 | 8 |
| 129 | `dwg_gas_tritiated_water_reduction_bed` | 0 | 8 | 8 |
| 130 | `dwg_gas_oxygen_getter_bed` | 0 | 8 | 8 |
| 131 | `dwg_gas_activated_carbon_delay_bed` | 0 | 8 | 8 |
| 132 | `dwg_gas_molten_alkali_scrubber` | 0 | 8 | 8 |
| 133 | `dwg_gas_iodine_adsorption_bed` | 0 | 8 | 8 |
| 134 | `dwg_gas_particulate_filter_compartment` | 0 | 8 | 8 |
| 135 | `dwg_gas_purifier_box` | 0 | 8 | 8 |
| 136 | `dwg_gas_particle_filter_grid_vertical` | 0 | 16 | 16 |
| 137 | `cyclone_separator` | 0 | 8 | 8 |
| 138 | `cartridge_filter` | 0 | 8 | 8 |
| 139 | `inline_filter` | 0 | 8 | 8 |
| 140 | `purifier` | 0 | 8 | 8 |
| 141 | `bag_filter` | 0 | 8 | 8 |
| 142 | `dwg_gas_manual_t_handle_valve` | 0 | 8 | 8 |
| 143 | `three_way_control_valve` | 0 | 8 | 8 |
| 144 | `motor_operated_valve` | 0 | 8 | 8 |
| 145 | `pressure_reducing_valve` | 0 | 8 | 8 |
| 146 | `dwg_gas_pressure_regulator` | 0 | 8 | 8 |
| 147 | `dwg_gas_diaphragm_actuator` | 0 | 8 | 8 |
| 148 | `roots_blower` | 0 | 8 | 8 |
| 149 | `axial_fan` | 0 | 8 | 8 |

## Scope and next gate

**No training, mAP, F1, or PIDQA evaluation has yet occurred.** No model/provider was called. Visual overlay inspection is not model accuracy or engineering approval.

Task 4 modified no production code and created only the two requested tracked reports plus ignored dataset/SDD/visual evidence. It did not alter either source corpus, live/frozen data, deployment, or historical evidence; installed no dependencies; performed no M6 write, commit/stage/push/merge/rebase, training, or deployment. Full project non-regression and documentation closeout remain Task 5.
