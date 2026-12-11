# Phase 5A P&ID Detector Dataset Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a deterministic, auditable detector dataset that combines the 500-image Digitize-PID YOLO mirror with all eight raster variants of the 500-sample Phase 4C corpus, while preserving exact-symbol provenance and strictly separated evaluation domains.

**Architecture:** A versioned JSON map assigns stable detection-class IDs independently from exact engine symbol keys. Strict source adapters validate the two real input layouts and produce one normalized internal representation; an atomic CLI copies bytes, remaps labels, writes separate training/evaluation configs, and emits a content-bound manifest without importing any ML framework. Phase 5B inference/M6 ingestion and Phase 5C metrics are separate plans.

**Tech Stack:** Python 3.11+, standard-library JSON/hashlib/argparse/pathlib/shutil, existing Pydantic and SymbolRegistry, existing Pillow development dependency for image verification, pytest, temporary directories. No PyTorch, Ultralytics, OCR, GPU, or new production dependency.

**Spec:** `docs/superpowers/plans/2026-11-29-e001-governance-and-cad-harness-master-plan.md` §7.1 and Phase 5 gates; `docs/superpowers/plans/2026-12-10-phase4c-multimodal-corpus.md`; `reports/multimodal-pid-corpus-summary.md`; `research_examples/external-pid-corpus/SOURCES.md`; Charter M6 and P0-1/P0-3/P0-5/P0-10.

## Global Constraints

- Scope is Phase 5A only. Do not implement raster inference, OCR, topology reconstruction, detector training, M6 candidate writing, PIDQA scoring, or mAP/F1 claims in this plan.
- Digitize-PID's local `README.md` says **“research purposes only”**; use that stricter restriction over the less-specific upstream public-use wording. Every output manifest/report must say `usage_scope="research_only"`, not commercial-ready, golden, calibrated, or formally approved.
- External samples never receive an `exact_symbol_key`. Synthetic samples retain both a canonical detection `class_key` and the real final-Document `exact_symbol_key`; no coarse external label may masquerade as a manufacturer/engine symbol.
- The class map explicitly covers all 32 external source IDs and all 144 currently visible registry keys. There is no normalization-only or nearest-name fallback. Pin registry fingerprint `98c9d82e640ac88f5d8df531c6727177d55de77b726f5f5b8eda4e44640e4018`.
- Preserve the actual source bytes and actual source splits. Preflight facts to verify, not assumptions to force: external 400 train/100 val, 47,658/11,840 boxes, 500 unique image hashes, no split intersection; Phase 4C root manifest SHA-256 `a688d64b3e42d7301de32a84fed86d0133cbb83c5e99e8aba9f62c1624e3944a`.
- The external mirror's real images are flat `images/{0..499}.jpg`, despite `data.yaml` and README declaring `images/train` and `images/val`. Discover split membership from `labels/{train,val}/{id}.txt`; bind the inspected `data.yaml` SHA-256 `bd8156f5315ac5badb623774301c084845a89c640533100f0d62ff1abfc24ec0` when running the real build.
- Output groups are exactly `mixed_train` = external train + synthetic train, `synthetic_val`, `external_val`, and `synthetic_test`. External val is excluded from training and model selection; synthetic test is held out. Never report one mixed validation metric as domain-independent evidence.
- Include all eight synthetic variants: `clean150`, `clean200`, `rotate`, `gaussian`, `salt_pepper`, `jpeg`, `monochrome`, `linewidth_paper`. With the frozen 500-sample corpus this yields 4,000 synthetic image instances and 4,500 total output images.
- Output is `research_examples/pid-detector-mixed/` or an explicit temporary path. It and its staging/backup/recovery records are git-ignored. Copy file bytes rather than symlinks/hardlinks; never mutate either source tree or any engineering/live database.
- Build and verification must be deterministic across fresh processes and different source/output absolute roots. Canonical manifests contain relative source/output paths and content hashes, no timestamps, random IDs, host paths, or environment-derived values.
- No schema migration, REST/MCP surface, production write path, model/provider call, dependency installation, commit, push, or deployment without separate Owner authorization. Proposed commit checkpoints below are not authorization to run them.

## Review Focus

- Mirror documentation/layout/count drift: trust verified files, preserve all actual boxes, and report the README discrepancy instead of deleting data (`test_digitize_adapter_uses_label_splits_and_flat_images`, Task 2; real audit, Task 4).
- Data leakage and overweighting: reject identical source content across splits/families, keep all variants in their source sample's split, and never mix external val into `data.yaml` (`test_source_isolation_rejects_cross_split_content`, Task 2; `test_training_and_evaluation_configs_are_disjoint`, Task 3).
- Coarse-to-exact semantic laundering: external assignments always have `exact_symbol_key=None`; specialized synthetic keys may share a detection superclass but retain their real exact key (`test_class_map_separates_detection_class_from_exact_symbol`, Task 1).
- Stale/misaligned labels: reject invalid YOLO numbers, out-of-image boxes, PNG dimension/source-hash drift, unknown categories, and missing variant annotations (`test_source_adapters_reject_stale_or_invalid_annotations`, Task 2).
- Partial/clobbered deliverables and false reproducibility: non-clobber by default, atomic recovery, full output hash verification, and byte-identical replay (`test_atomic_output_and_replay`, Task 3; fresh-process audit, Task 4).

---

### Task 1: Versioned detection-class map and strict contract

**Files:**
- Create: `backend/agentcad/data/symbol_detection_class_map.json`
- Create: `backend/agentcad/pid_detector_dataset.py`
- Create: `backend/tests/test_pid_detector_dataset.py`

**Interfaces:**
- `DetectionClassAssignment(class_id: int, class_key: str, exact_symbol_key: str | None, source_label: str | None)`.
- `DetectionClassMap` validates schema `pid-agent.symbol-detection-class-map/1`, registry fingerprint, stable classes, external mappings, and exact-symbol mappings.
- `load_detection_class_map(path: Path, *, registry: SymbolRegistry | None = None) -> DetectionClassMap`.
- `DetectionClassMap.for_digitize(source_id: int) -> DetectionClassAssignment` and `.for_symbol(symbol_key: str) -> DetectionClassAssignment`.

- [x] **Step 1: Write failing map-contract tests.** Assert source IDs are exactly 0–31 with the 32 names from `data.yaml`, visible symbol keys exactly equal `SymbolRegistry().list()` (144 keys), class IDs/keys are unique and stable, and the pinned registry fingerprint matches. Unknown, duplicate, missing, hidden, and extra keys fail closed.
- [x] **Step 2: Add the coarse/exact negative test.**

```python
external = class_map.for_digitize(1)  # Globe_Valve
specialized = class_map.for_symbol("dwg_gas_globe_valve")
assert external.class_key == specialized.class_key == "globe_valve"
assert external.exact_symbol_key is None
assert specialized.exact_symbol_key == "dwg_gas_globe_valve"
```

Also assert `Safety_Valve`, `Relief_Valve`, and `Pressure_Relief_Valve` remain three distinct detection classes; do not infer semantic equivalence from similar names. Preserve `Butterfly_Valve_Alt` as source provenance when mapping it to the canonical butterfly detection superclass.
- [x] **Step 3: Run focused tests and observe RED.** Run `PYTHONPATH=backend .venv/bin/python -m pytest backend/tests/test_pid_detector_dataset.py -q`; expected failure is the missing module/map, not a relaxed assertion.
- [x] **Step 4: Implement the explicit map and loader.** Give every class an explicit integer ID that future additions must not renumber. Each external entry stores `source_id`, `source_label`, `class_key`, and `exact_symbol_key=null`; each synthetic entry stores `symbol_key`, `class_key`, `exact_symbol_key=<the same real registry key>`, and `relation="exact"|"specialization"`. Record `usage_scope="research_only"` and the registry fingerprint in the JSON.
- [x] **Step 5: Re-run focused tests and Ruff.** Expect the new tests and existing symbol-registry tests GREEN; verify that adding this data file does not change the registry fingerprint.
- [ ] **Step 6: Commit checkpoint only after separate Owner authorization.** Proposed message: `feat: add versioned P&ID detection class map`.

### Task 2: Strict external and synthetic source adapters

**Files:**
- Modify: `backend/agentcad/pid_detector_dataset.py`
- Test: `backend/tests/test_pid_detector_dataset.py`

**Interfaces:**
- `SourceDetection(class_id: int, class_key: str, exact_symbol_key: str | None, x_center: float, y_center: float, width: float, height: float, source_label: str, element_id: str | None)`.
- `SourceImage(source_id: str, output_name: str, source_split: str, output_group: str, image_path: Path, detections: tuple[SourceDetection, ...], image_sha256: str, family: str | None, variant: str | None, semantic_digest: str | None)`.
- `load_digitize_sources(root: Path, class_map: DetectionClassMap, *, expected_data_yaml_sha256: str | None = None) -> list[SourceImage]`.
- `load_synthetic_sources(root: Path, class_map: DetectionClassMap, *, expected_manifest_sha256: str | None = None) -> list[SourceImage]`.
- `assert_source_isolation(samples: list[SourceImage]) -> None`.

- [x] **Step 1: Write failing external-adapter fixtures.** In `tmp_path`, create flat JPGs plus `labels/train` and `labels/val`; deliberately make `data.yaml` point to nonexistent nested image directories. Assert discovery still uses the real flat images and label stems, maps source IDs through Task 1, emits `mixed_train`/`external_val`, and rejects missing/orphan/duplicate stems.
- [x] **Step 2: Write strict YOLO tests.** Cover valid normalized boxes and reject non-finite/non-numeric values, not-five columns, unknown class IDs, zero/negative sizes, and any box edge outside `[0,1]` beyond `1e-9`. Do not clip or repair invalid source boxes.
- [x] **Step 3: Write failing synthetic-adapter fixtures.** Require root schema `pid-agent.multimodal-corpus/1`, per-sample manifest identity/split/family/digests, all eight variants, `annotations/{variant}/{coco,transform}.json`, and `raster/{variant}.png`. Convert each COCO `[x,y,w,h]` through that variant's actual image dimensions; resolve original category IDs through `annotations/yolo_classes.json`, then exact keys through Task 1.
- [x] **Step 4: Pin source-image binding.** Verify full image readability, actual dimensions, source PNG SHA from `transform.json`, per-sample file hashes, and root manifest hash when supplied. Every emitted exact key must belong to final `manifest.symbol_keys`, and the union across a sample's eight variants must equal that set. Same-size wrong images, stale hashes, unknown categories, missing annotations, and changed expected hashes must fail.
- [x] **Step 5: Write leakage tests.** Reject identical source content across external train/val, across synthetic splits, or across family-exclusive split assignments. Variants of one synthetic sample are legal only inside that sample's original split. Assert no source sample can change its split during output naming.
- [x] **Step 6: Run RED, implement the adapters, then run GREEN.** Use lazy Pillow imports inside image verification so normal `agentcad` runtime does not require Pillow. Use no YAML or ML dependency; external source IDs come from the explicit class map and `data.yaml` is hash-bound provenance.
- [ ] **Step 7: Commit checkpoint only after separate Owner authorization.** Proposed message: `feat: validate detector corpus sources and split isolation`.

### Task 3: Atomic mixed-dataset builder, CLI, and provenance

**Files:**
- Modify: `backend/agentcad/pid_detector_dataset.py`
- Create: `scripts/build_pid_detector_dataset.py`
- Modify: `.gitignore`
- Test: `backend/tests/test_pid_detector_dataset.py`

**Interfaces:**
- `DatasetBuildReport(sample_count: int, detection_count: int, group_counts: dict[str, int], manifest_sha256: str, out: str, backup_path: str | None)`.
- `build_pid_detector_dataset(*, digitize_root: Path, synthetic_root: Path, class_map_path: Path, out: Path, expected_digitize_data_yaml_sha256: str | None = None, expected_synthetic_manifest_sha256: str | None = None, overwrite: bool = False) -> DatasetBuildReport`.
- `verify_pid_detector_dataset(out: Path) -> DatasetBuildReport` re-reads actual output and fails on any drift.
- CLI: `PYTHONPATH=backend .venv/bin/python scripts/build_pid_detector_dataset.py --digitize-root PATH --synthetic-root PATH --class-map PATH --out PATH [--expected-digitize-data-yaml-sha256 HEX] [--expected-synthetic-manifest-sha256 HEX] [--overwrite] [--report PATH]`.

- [x] **Step 1: Write the coordinate/output naming test.** For a 200×100 image and COCO box `[20,10,40,20]`, assert normalized YOLO `0.20000000 0.20000000 0.20000000 0.20000000` after the mapped class ID. External names are `digitize-{train|val}-{source_id:06d}` and synthetic names are `{sample_id}-{variant}`; image/label basename and extension handling must match exactly.
- [x] **Step 2: Write the split/config test.** With one hermetic fixture per source split, assert `mixed_train`, `synthetic_val`, `external_val`, and `synthetic_test` assignment without reading real corpora. `data.yaml` uses only `images/mixed_train` for train and `images/synthetic_val` for val. `data.external-val.yaml` and `data.synthetic-test.yaml` are explicitly evaluation-only configs targeting their respective group; no config produces a mixed evaluation score. Task 4 pins the real frozen-run counts.
- [x] **Step 3: Write manifest/provenance tests.** Use schema `pid-agent.detector-dataset/1`; bind class-map SHA, registry fingerprint, source root-manifest/data-YAML hashes, per-source relative paths and SHA, output SHA/bytes, source split/family/variant, detection class and optional exact key. Assert `research_only`, relative paths only, no timestamps/random values, and counts derived from actual emitted labels.
- [x] **Step 4: Write atomic-output and replay tests.** Existing output without `--overwrite` fails; failure during staging leaves the old directory untouched; explicit overwrite creates a restorable backup; interrupted rename recovers deterministically. Two fixture builds in different roots produce byte-identical relative trees and manifests.
- [x] **Step 5: Add hermetic CLI subprocess coverage.** Build tiny external+synthetic fixtures in `tmp_path`, invoke the real CLI in a fresh process, parse stdout/report JSON, then run `verify_pid_detector_dataset` against the delivered directory. No checked-in test reads the real research corpora or live database.
- [x] **Step 6: Run focused RED, implement the minimal builder and ignore rules, then rerun focused tests and existing corpus tests GREEN.** Copy into a sibling staging directory, verify every staged file, and atomically install it. Do not refactor Phase 4C's frozen generator.
- [ ] **Step 7: Commit checkpoint only after separate Owner authorization.** Proposed message: `feat: build isolated mixed P&ID detector dataset`.

### Task 4: Real 4,500-image build, independent audit, and visual review

**Files:**
- Modify only if focused tests expose a gap: `backend/agentcad/pid_detector_dataset.py`, `scripts/build_pid_detector_dataset.py`
- Create: `reports/pid-detector-dataset-summary.json`
- Create: `reports/pid-detector-dataset-summary.md`
- Test: `backend/tests/test_pid_detector_dataset.py`

**Interfaces:**
- Consumes all Task 1–3 interfaces and the real read-only source trees.
- Produces a reproducible dataset plus a summary containing actual per-domain/split/class/variant counts, source discrepancies, hashes, replay/audit evidence, reviewed overlays, and limitations.

- [x] **Step 1: Run the hermetic smoke gate before touching real output.** Expect the real CLI fixture test, all focused tests, and `backend/tests/test_multimodal_pid_corpus.py` GREEN with no GPU/ML package installed.
- [x] **Step 2: Build the real dataset from the Phase 5 worktree.** Set `MAIN_ROOT=/Users/joe/ai/Astra/引擎区/E001-流程图引擎`, use its `.venv`, and pass sources explicitly:

```bash
PYTHONPATH=backend "$MAIN_ROOT/.venv/bin/python" scripts/build_pid_detector_dataset.py \
  --digitize-root "$MAIN_ROOT/research_examples/external-pid-corpus/digitize-pid-yolo" \
  --synthetic-root "$MAIN_ROOT/.freebuff/worktrees/phase4c-multimodal-corpus/research_examples/synthetic-multimodal-pid" \
  --class-map backend/agentcad/data/symbol_detection_class_map.json \
  --expected-digitize-data-yaml-sha256 bd8156f5315ac5badb623774301c084845a89c640533100f0d62ff1abfc24ec0 \
  --expected-synthetic-manifest-sha256 a688d64b3e42d7301de32a84fed86d0133cbb83c5e99e8aba9f62c1624e3944a \
  --out research_examples/pid-detector-mixed \
  --report reports/pid-detector-dataset-summary.json
```

Expected: 4,500 images and group counts 2,400/1,200/100/800. External counts must be 400/100 images and 47,658/11,840 boxes; report that this is 400/100 more than the mirror README's 47,258/11,740, without changing source labels. Any new mismatch stops acceptance.
- [x] **Step 3: Audit the delivered tree in a fresh process.** Independently decode every image, parse every output label, recompute all output/source hashes and per-class counts, verify no missing/orphan pairs, verify exact-key absence on every external row, and prove external val and synthetic test never occur in `data.yaml` train/val.
- [x] **Step 4: Replay into a temporary directory and compare.** Require byte-identical root manifests and a recursive byte comparison of all image/label/config/map files. Record environment-dependent differences honestly; delete only the disposable replay after evidence is captured.
- [x] **Step 5: Perform visual acceptance.** Render review overlays outside git under `.freebuff/phase5a-detector-dataset/`. Select external images deterministically until all 32 source labels have been seen, plus one `clean150` sample from each of ten synthetic families and all eight variants of one sample. Open the overlays, check boxes and visible class/exact-key labels, and list the actually reviewed files in the report. Do not treat this as model accuracy or engineering approval.
- [x] **Step 6: Finish the summary.** Include actual totals, class map and manifest identities, replay result, source-license boundary, README/layout discrepancies, known domain gap, and the explicit statement that no training/mAP/F1/PIDQA evaluation has yet occurred.
- [ ] **Step 7: Commit checkpoint only after separate Owner authorization.** Proposed message: `test: audit mixed P&ID detector corpus`.

### Task 5: Non-regression, documentation, and Phase 5A closeout

**Files:**
- Modify: `docs/architecture.md`
- Modify: `research_examples/external-pid-corpus/SOURCES.md`
- Modify: `HANDOFF.md`, `REUSE_AND_PITFALL_LOG.md` only with verified lessons
- Modify outside the repo per project rules: `/Users/joe/ai/Astra/HANDOFF.md`, `/Users/joe/ai/Astra/踩坑日志.md` only with verified reusable lessons
- Modify: this plan's checkboxes with actual evidence

- [x] **Step 1: Run static and complete backend gates.** Run `PYTHONPATH=backend .venv/bin/python -m ruff check backend scripts/build_pid_detector_dataset.py` and `PYTHONPATH=backend .venv/bin/python -m pytest backend/tests -q`; require zero failures and no deletion/skip/xfail or relaxed frozen assertions.
- [x] **Step 2: Run frontend unit and both builds.** From `frontend/`, run `npm test`, `npm run build`, and `npm run build:e2e`; require success. No frontend behavior is changed by this slice.
- [x] **Step 3: Run real isolated browser acceptance.** Use unused override ports, for example `PID_AGENT_E2E_API_PORT=8021 PID_AGENT_E2E_PREVIEW_PORT=4184 npm run test:e2e`, then rebuild E2E and run shared mode with different unused ports. Require the established local suite and shared 9/9 to pass; never point fixtures at the live database.
- [x] **Step 4: Run the offline quality harness and frozen-state checks.** Run `PYTHONPATH=backend .venv/bin/pid-agent quality-harness`; require the established 9/9. Read the live library only; do not restart or deploy. **Controller variance (2026-12-11):** the historical 148-document expectation is stale; preserve all 165 documents and accept the live-data gate as schema v17, integrity ok, zero foreign-key violations, complete external-agent history/audit provenance for the 17 pre-Task-5 additions, and zero Phase 5 writes. No legitimate external work is deleted to restore the old count.
- [x] **Step 5: Update documentation to actual results.** Reconcile `SOURCES.md` with the local research-only README and real flat-image/count behavior, add a Phase 5A architecture note, and correct the stale Phase 4C “uncommitted/unpushed” wording using the verified fact `main=origin/main=f63405f9f2657514ee03b1fe3e81bd60dc10cfe8`.
- [x] **Step 6: Review the whole deliverable.** Check every spec requirement, actual output, report, license boundary, and negative test; close every Critical/Important with RED→GREEN evidence and record deferred minors explicitly. Do not claim Phase 5B/5C or M6 Final Acceptance.
- [x] **Step 7: Update project and园区 handoff/log records, clean only run-created disposable artifacts, and inspect `git status`.** Leave generated datasets ignored and sources untouched. Commit/push/deploy only if separately authorized; otherwise stop after Phase 5A with exact changed files and verification results.
