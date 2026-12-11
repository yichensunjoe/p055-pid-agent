# M6 raster qualification — Phase 5B Task 5

## Scope and result

Real 12-epoch MPS training, 900 held-out detector+Tesseract+geometry packets, atomic frozen bundle, fresh-process checkpoint/bundle verification, selected MPS replay, and visual overlay review completed. This is research evidence, not engineering approval or a Phase 5C score.

- Bundle: `research_examples/phase5-raster-predictions/predictions.json`
- Bundle SHA-256: `2a82708570cd6e8bc9f4c9df29abcbbda9e9abc24ce7af7607438f934d2a57dc`
- Source-index SHA-256: `25b6c9584939384bf504d565daeacbb8ede580a489cee97bcb0d6816e1de325a`
- Best checkpoint SHA-256: `ff53ecb324e97ce26b638b520e718a2c171b3a5f1a17d839c1ab4c2d96d4dbd7`
- Last checkpoint SHA-256: `b5409a05ee15983c40f0aa6fd43940ed096cd6228c0a53385f35df555b331496`
- Initial weights SHA-256: `0ebbc80d4a7680d14987a577cd21342b65ecfd94632bd9a8da63ae6417644ee1`
- ML environment freeze SHA-256: `465a9a8f2ddc68032f93fe0cfd711c99b5031e38be4fc948524e2298e5d17521`

## Real training completion

Configuration: **12 epochs, 960 pixels, batch 4, seed 20261211, device mps**. The completion record has exit status zero and the results file has 12 epoch rows (1–12).

Training used `mixed_train`; checkpoint selection used only `synthetic_val` and its Ultralytics `best.pt`. Neither external-val nor synthetic-test entered selection. The post-run view matched its exact manifest. Start: `2026-12-11T21:43:24+00:00`; finish: `2026-12-11T22:36:16+00:00`; wall seconds: `3172.000`. Epoch values remain in `research_examples/phase5-raster-checkpoints/full-12epoch-mps/runs/train/results.csv`; no training-quality claim is made here.

| Evidence | SHA-256 |
| --- | --- |
| training_result_json | `1d6c59f6e27110d5bb3b24c60e6d40052d8a6e9dc85fc4e606dbea4787f534b9` |
| training_log | `23ab9085c27b2bac76b54643b32c0b02eb8a1d35b50a366f4c61994493e87c89` |
| results_csv | `107c5ceae1ab565be1d4ce1f8d9c1b80207c1dd303898a8fb6c55e3be5ba7db4` |
| training_view_manifest | `e7ca9a02c06ec8e988252fcad992d8f16be5a51b472f3270a11d5ca3905ca69c` |
| data_config | `651ca38941d33d871bdbf345f2347d9b3a843519630f8b794ae1ea7c85e2a9b4` |

## Frozen prediction coverage

The inference process had no manifest/annotation/QA/graph/internal-ID input. Its runtime audit opened exactly 900 dataset files, all under `images/external_val/` or `images/synthetic_test/`, with zero violations. Each packet was revalidated against its source-index metadata and actual raster bytes.

| Group/family/variant | Count |
| --- | ---: |
| external_val | 100 |
| synthetic_test | 800 |
| family: coverage_test | 400 |
| family: multi_sheet_opc | 400 |
| variant: clean150 | 100 |
| variant: clean200 | 100 |
| variant: gaussian | 100 |
| variant: jpeg | 100 |
| variant: linewidth_paper | 100 |
| variant: monochrome | 100 |
| variant: rotate | 100 |
| variant: salt_pepper | 100 |

Observation totals: detections=11220, texts=67722, routes=161281, connections=19938, issues=1230236.

## Low-confidence and unresolved distributions

Low confidence means score `< 0.5`. Detector observations below threshold: **2870**; OCR observations below threshold: **21914**.

| Distribution | external_val | synthetic_test |
| --- | ---: | ---: |
| Low-confidence detections | 2557 | 313 |
| Low-confidence OCR | 12900 | 9014 |
| Samples without detections | 0 | 0 |
| Samples without OCR text | 0 | 29 |
| Samples without routes | 0 | 1 |
| Samples with geometry issues | 100 | 800 |

Geometry issue codes: `collinear_route_gap`=46783, `non_orthogonal_stroke`=245162, `short_run`=938291.

### Real packet-derived failure examples

| Output | Reasons | Detections | OCR | Routes | Issue codes |
| --- | --- | ---: | ---: | ---: | --- |
| `digitize-val-000002` | low_confidence_detection, low_confidence_text, geometry_issues | 42 | 457 | 1521 | collinear_route_gap, non_orthogonal_stroke, short_run |
| `digitize-val-000005` | low_confidence_detection, low_confidence_text, geometry_issues | 40 | 347 | 1757 | collinear_route_gap, non_orthogonal_stroke, short_run |
| `digitize-val-000006` | low_confidence_detection, low_confidence_text, geometry_issues | 30 | 424 | 866 | collinear_route_gap, non_orthogonal_stroke, short_run |
| `digitize-val-000008` | low_confidence_detection, low_confidence_text, geometry_issues | 37 | 495 | 1174 | collinear_route_gap, non_orthogonal_stroke, short_run |
| `digitize-val-000011` | low_confidence_detection, low_confidence_text, geometry_issues | 22 | 479 | 912 | collinear_route_gap, non_orthogonal_stroke, short_run |
| `mm_0010-clean150` | low_confidence_detection, low_confidence_text, geometry_issues | 12 | 22 | 63 | collinear_route_gap, non_orthogonal_stroke, short_run |
| `mm_0010-clean200` | low_confidence_detection, low_confidence_text, geometry_issues | 12 | 22 | 69 | collinear_route_gap, non_orthogonal_stroke, short_run |
| `mm_0010-gaussian` | low_confidence_detection, low_confidence_text, geometry_issues | 12 | 22 | 57 | collinear_route_gap, non_orthogonal_stroke, short_run |
| `mm_0010-jpeg` | low_confidence_detection, low_confidence_text, geometry_issues | 12 | 26 | 70 | collinear_route_gap, non_orthogonal_stroke, short_run |
| `mm_0080-linewidth_paper` | low_confidence_detection, no_text, geometry_issues | 12 | 0 | 51 | collinear_route_gap, non_orthogonal_stroke, short_run |
| `mm_0050-monochrome` | low_confidence_detection, low_confidence_text, geometry_issues | 11 | 21 | 82 | collinear_route_gap, non_orthogonal_stroke, short_run |
| `mm_0030-rotate` | low_confidence_detection, low_confidence_text, geometry_issues | 11 | 21 | 67 | collinear_route_gap, non_orthogonal_stroke, short_run |
| `mm_0010-salt_pepper` | low_confidence_detection, low_confidence_text, geometry_issues | 12 | 24 | 57 | collinear_route_gap, non_orthogonal_stroke, short_run |
| `mm_0009-clean150` | low_confidence_text, geometry_issues | 8 | 23 | 76 | collinear_route_gap, non_orthogonal_stroke, short_run |
| `mm_0009-clean200` | low_confidence_text, geometry_issues | 8 | 24 | 85 | collinear_route_gap, non_orthogonal_stroke, short_run |
| `mm_0009-gaussian` | low_confidence_detection, low_confidence_text, geometry_issues | 8 | 22 | 79 | collinear_route_gap, non_orthogonal_stroke, short_run |
| `mm_0009-jpeg` | low_confidence_text, geometry_issues | 8 | 25 | 76 | collinear_route_gap, non_orthogonal_stroke, short_run |
| `mm_0009-linewidth_paper` | low_confidence_text, geometry_issues | 8 | 6 | 60 | collinear_route_gap, non_orthogonal_stroke, short_run |
| `mm_0009-monochrome` | low_confidence_text, geometry_issues | 8 | 22 | 101 | collinear_route_gap, non_orthogonal_stroke, short_run |
| `mm_0009-rotate` | low_confidence_text, geometry_issues | 8 | 34 | 20 | non_orthogonal_stroke, short_run |
| `mm_0009-salt_pepper` | low_confidence_detection, low_confidence_text, geometry_issues | 8 | 23 | 80 | collinear_route_gap, non_orthogonal_stroke, short_run |

## Fresh reload and replay

A separate ML-interpreter process reloaded the best checkpoint and bundle and validated schema, exact coverage, checkpoint/class-map/plugin/threshold/device identity, all source/image hashes and every packet. Verification bundle SHA: `2a82708570cd6e8bc9f4c9df29abcbbda9e9abc24ce7af7607438f934d2a57dc`.

Selected replay covered 18 images (two external and all eight variants for each test family). Whole-packet MPS equality: **18/18**; detector-observation equality: **18/18**. Deterministic geometry replay over the frozen observations passed **18/18**. MPS comparison is not a deterministic scoring replay; Phase 5C scoring remains unperformed.

## Actually viewed overlays

All listed PNGs were opened with `ReadMediaFile` and their current hashes were rechecked. Red=detector, blue=OCR, green=geometry routes, magenta=connection observations.

- `research_examples/phase5-raster-predictions/overlays/digitize-val-000002.png` — digitize-val-000002, viewed=True
- `research_examples/phase5-raster-predictions/overlays/digitize-val-000005.png` — digitize-val-000005, viewed=True
- `research_examples/phase5-raster-predictions/overlays/mm_0010-clean150.png` — mm_0010-clean150, viewed=True
- `research_examples/phase5-raster-predictions/overlays/mm_0010-clean200.png` — mm_0010-clean200, viewed=True
- `research_examples/phase5-raster-predictions/overlays/mm_0010-gaussian.png` — mm_0010-gaussian, viewed=True
- `research_examples/phase5-raster-predictions/overlays/mm_0010-jpeg.png` — mm_0010-jpeg, viewed=True
- `research_examples/phase5-raster-predictions/overlays/mm_0010-linewidth_paper.png` — mm_0010-linewidth_paper, viewed=True
- `research_examples/phase5-raster-predictions/overlays/mm_0010-monochrome.png` — mm_0010-monochrome, viewed=True
- `research_examples/phase5-raster-predictions/overlays/mm_0010-rotate.png` — mm_0010-rotate, viewed=True
- `research_examples/phase5-raster-predictions/overlays/mm_0010-salt_pepper.png` — mm_0010-salt_pepper, viewed=True
- `research_examples/phase5-raster-predictions/overlays/mm_0009-clean150.png` — mm_0009-clean150, viewed=True
- `research_examples/phase5-raster-predictions/overlays/mm_0009-clean200.png` — mm_0009-clean200, viewed=True
- `research_examples/phase5-raster-predictions/overlays/mm_0009-gaussian.png` — mm_0009-gaussian, viewed=True
- `research_examples/phase5-raster-predictions/overlays/mm_0009-jpeg.png` — mm_0009-jpeg, viewed=True
- `research_examples/phase5-raster-predictions/overlays/mm_0009-linewidth_paper.png` — mm_0009-linewidth_paper, viewed=True
- `research_examples/phase5-raster-predictions/overlays/mm_0009-monochrome.png` — mm_0009-monochrome, viewed=True
- `research_examples/phase5-raster-predictions/overlays/mm_0009-rotate.png` — mm_0009-rotate, viewed=True
- `research_examples/phase5-raster-predictions/overlays/mm_0009-salt_pepper.png` — mm_0009-salt_pepper, viewed=True

Visual notes:

- Both external overlays were opened; the first was also inspected at native resolution in a 2200x1500 crop. Red detections coexist with unboxed symbol-like shapes, blue OCR boxes include some non-text symbol geometry, and green routes/magenta connection observations include title-block, border, text and other non-process geometry.
- Both synthetic families were opened for all eight variants. Red boxes visibly locate multiple valves and pumps, but visible coverage is incomplete in places, including off-page shapes in the reviewed multi-sheet samples; visual inspection alone does not establish class or topology correctness.
- Clean150, clean200, Gaussian and JPEG variants retain readable source structure with detector/OCR/route overlays visible. Blue boxes demonstrate OCR output locations only; they do not validate the recognized strings.
- Linewidth-paper variants have visibly reduced OCR/geometry output relative to clean samples. Monochrome samples include text-like route/connection observations.
- Rotate variants differ by family: the reviewed coverage-test packet has zero OCR text and extensive geometry issues, while the multi-sheet packet has OCR output and fewer issues. These are real failure examples for later independent evaluation, not candidates for label-based repair here.
- Salt-and-pepper variants visibly contain severe noise and their headers record thousands of geometry issues. Detector boxes remain visible but do not make the noisy geometry engineering-ready.

## Limitations and boundaries

- External and synthetic packets are research evidence, not calibrated or approved engineering truth.
- MPS packet replay is observational and is reported separately from deterministic geometry replay.
- No mAP, F1, PIDQA, training-quality, or other Phase 5C metric is calculated in this report.
- Prediction overlays are observations and require human engineering review before any M6 use.
- Visual review covered two external rasters and one source raster per synthetic family across eight variants, not all 900 images.
- Full external views were downsampled by the media tool; only the first external overlay received an additional native-resolution crop review, so fine external text/class details remain incompletely inspected.
- Overlays display predictions without ground-truth comparison; no detection accuracy, OCR correctness, topology correctness, calibration or approval conclusion follows from their appearance.
- Green routes and magenta connections are deterministic pixel observations, not verified engineering connections, and include visible non-process geometry.
- No noisy, missing, low-confidence or ambiguous output was repaired using labels or truth data.
