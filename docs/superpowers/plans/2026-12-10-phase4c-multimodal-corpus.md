# Phase 4C Multimodal P&ID Corpus Factory Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Generate 500 deterministic, full-symbol-coverage P&ID samples with semantically true DiagramSpec/EngineeringGraph, native SVG/DXF/DEXPI, clean and degraded raster images, pixel-aligned YOLO/COCO/ports/routes/OCR/topology annotations, and 30–50 PIDQA questions per image.

**Architecture:** A deterministic scenario builder composes reviewed engineering priors and legal catalog symbols, then materializes one governed Document per sample. All five modalities read that same Document. A single document-to-pixel affine transform drives every annotation and every degraded-image transform. A CLI packages family-exclusive train/val/test splits, manifests, alignment checks and reproducible summaries without writing the live library or tracking generated corpus files.

**Tech Stack:** Python 3.11+, existing M7 layout/materialization, EngineeringGraph, SVG/DXF/DEXPI/PIDQA exporters, Pydantic/dataclasses, Pillow development dependency for real raster transforms/noise/JPEG, pytest, temporary SQLite.

**Spec:** `docs/superpowers/plans/2026-11-29-e001-governance-and-cad-harness-master-plan.md` §6.3 and Phase 4 gate; `docs/m6-governed-semantic-ingestion.md` §11–12; Charter M6 and P0-1/P0-3/P0-5/P0-10.

## Global Constraints

- Every new behavior follows observed RED→GREEN; no production code before its failing regression.
- Generate only from our own catalog, approved Phase 4A priors and deterministic exporters. No ArchCAD/openpidl code, external drawings, customer data or frozen benchmark mutation.
- Every sample uses 5–40 entities, contains real ports/topology, and has exactly 30–50 QA questions. No fabricated OPC peers, coordinates, class labels, answers, quality scores or calibration status.
- All modalities derive from the same Document. No second layout, SVG, geometry, OCR-box, port or answer generator may diverge from it.
- All degraded images preserve evidence or explicitly report degradation; rotations use `expand=True` so no content is cropped. Annotation transforms must match the exact raster operation.
- Ten family templates are exclusive: `simple_process`, `parallel_pumps`, `control_valve_bypass`, `recycle_branch`, `coverage_train` = train; `instrumented_vessel`, `heat_exchanger_utility`, `coverage_val` = val; `multi_sheet_opc`, `coverage_test` = test. Each family has 50 samples in the full run, interleaved so a 20-sample smoke covers every family.
- All 144 currently visible symbol keys appear in the full run. Zero-port accessories remain legal auxiliaries rather than being hard-wired. Process instruments use the real `instrument_tap` path where appropriate.
- Output goes to `research_examples/synthetic-multimodal-pid/` or an explicit temporary path. That directory is git-ignored and never promoted to golden corpus, measured calibration or M6 Final Acceptance.
- No schema migration, production write surface, live-database write, new model/provider call, commit, push or deployment without separate Owner authorization.
- Replaying the same seed must reproduce JSON/vector/raster bytes in the same environment. Platform/font-dependent pixel hashes are identified as such, not claimed cross-platform identities.

## Review Focus

- A tiny 5-entity scenario must not silently fall below 30 QA questions or create isolated, semantically false accessories merely to reach a count.
- A rotation must transform boxes, ports and route masks exactly like the image; dimension mismatches, clipping and stale annotations must fail.
- Symbol labels, independent text and embedded instrument/OPC text all need OCR evidence; a plain-TextElement-only extractor is incomplete.
- Duplicate semantic digests, family leakage, missing symbol keys or an empty/corrupt output directory must stop honestly rather than be overwritten silently.
- Reported generation success must count only samples whose five modalities and alignment checks actually passed.

---

### Task 1: Deterministic scenarios and governed Document truth

**Files:**
- Create: `backend/agentcad/multimodal_pid_corpus.py`
- Create: `backend/tests/test_multimodal_pid_corpus.py`

**Interfaces:**
- `CorpusScenario(sample_id, split, family, spec, document_id, prior_uses, peer_documents)`.
- `scenario_for_index(index: int, *, registry: SymbolRegistry) -> CorpusScenario` for 1-based indices.
- `materialize_scenario(scenario, service: DocumentService) -> CorpusDocument` returning `(document, graph, spec, split, family, prior_uses)`.
- `semantic_digest(document, registry) -> str` uses the existing PIDQA digest, not a new semantic hash family.

- [ ] Test ten-family order and full-run counts: 500 samples, 250 train/150 val/100 test, 50 per family, all families present in the first 20; no family crosses a split.
- [ ] Test deterministic spec and document creation for every family, including real utility OPC peers and process-instrument taps. Assert 5–40 entities, unique tags/IDs, no live writes and one deterministic document ID per sample.
- [ ] Add full-catalog coverage test proving all 144 keys are assigned, zero-port accessories are not hard-wired, and each sample stays within the entity limit.
- [ ] Add QA bound test proving each materialized smoke sample has 30–50 questions after deterministic truncation; no answer is synthesized by the corpus builder.
- [ ] Run `PYTHONPATH=backend .venv/bin/python -m pytest backend/tests/test_multimodal_pid_corpus.py -q` and observe RED; implement the smallest scenario/materialization layer and rerun it with prior/M7 regressions GREEN.

### Task 2: Five modalities and exact annotation transforms

**Files:**
- Modify: `backend/agentcad/multimodal_pid_corpus.py`
- Modify: `pyproject.toml` (declare Pillow in `dev`, not production dependencies)
- Test: `backend/tests/test_multimodal_pid_corpus.py`

**Interfaces:**
- `render_vector_and_qa(document, graph, registry) -> VectorQaBundle` containing native SVG bytes, DXF bytes, DEXPI bytes and PIDQA JSON.
- `render_annotation_bundle(document, registry, *, view_box, image_width, image_height, transform=None) -> AnnotationBundle` with YOLO classes/rows, COCO annotations, port points, route polylines/masks, OCR boxes/text, graph edges, dimensions and transform evidence.
- `degrade_raster(png_bytes, annotations: AnnotationBundle, *, variant: str, seed: int, angle_degrees: float | None = None) -> RasterVariant` for `clean150`, `clean200`, `rotate`, `gaussian`, `salt_pepper`, `jpeg`, `monochrome`, `linewidth_paper`; each carries its own `AnnotationBundle`. The base annotations are mandatory so raster and coordinates transform together.

- [ ] Verify vector formats against real exporters/readback and graph/QA identity; no duplicate layout or answer generator.
- [ ] Hand-compute symbol/label/embedded-text/port/route coordinates at 150 and 200dpi, including non-square viewBoxes. Cover plain text, virtual symbol labels and embedded text.
- [ ] Hand-compute a 90° expanded rotation and small ±1.5° rotations. Assert image dimensions and every annotation kind share exactly the same affine transform; test stale-dimension and cropped-input failures.
- [ ] Verify each degradation is real, deterministic and nonblank; JPEG is decoded back to PNG, noise/threshold/line-paper variants remain inspectable, and annotations remain aligned.
- [ ] Produce red-box/polyline/port overlay PNGs for human inspection; do not treat self-reported transforms as visual proof.
- [ ] Watch focused RED, implement using existing exporters and Pillow, then run annotation/export/readback regressions GREEN.

### Task 3: CLI packaging, isolation and replay manifests

**Files:**
- Create: `scripts/generate_multimodal_pid_corpus.py`
- Modify: `.gitignore`
- Test: `backend/tests/test_multimodal_pid_corpus.py`

**Interfaces:**
- CLI: `PYTHONPATH=backend .venv/bin/python scripts/generate_multimodal_pid_corpus.py [--count 500] [--out research_examples/synthetic-multimodal-pid] [--seed 20261210] [--overwrite]`.
- `generate_corpus(*, count: int, out: Path, seed: int, overwrite: bool = False) -> CorpusReport` validates every sample before reporting success.
- Per-sample files: `semantic/{spec,graph}.json`, `vector/{drawing.svg,drawing.dxf,drawing.dexpi.xml}`, `raster/{clean150,clean200,rotate,gaussian,salt_pepper,jpeg,monochrome,linewidth_paper}.png`, `annotations/{yolo.txt,yolo_classes.json,coco.json,ports.json,routes.json,ocr.json,edges.json}`, `qa/questions.json`, and per-sample manifest.

- [ ] Test output-directory non-clobber, explicit overwrite, partial-failure rollback, missing modality detection, duplicate semantic digest detection, family leakage detection and full symbol coverage accounting.
- [ ] Assert manifest excludes timestamps, records per-file SHA/bytes, modality counts and transform evidence, and two fresh-process runs are byte-identical in the same environment.
- [ ] Add a summary schema with totals by split/family/symbol/QA/variant/alignment failure; failed samples never count as passed.
- [ ] Watch CLI RED, implement atomic staging/rename and deterministic manifest/report generation, then run CLI and full affected regressions GREEN.

### Task 4: Twenty-sample smoke and visual acceptance

**Files:**
- Modify: `scripts/generate_multimodal_pid_corpus.py` only if focused tests expose a gap.
- Create: `reports/multimodal-pid-corpus-smoke.json`
- Test: `backend/tests/test_multimodal_pid_corpus.py`

- [ ] Run the exact gate `PYTHONPATH=backend .venv/bin/python scripts/generate_multimodal_pid_corpus.py --count 20 --out /tmp/test-mm-corpus` and assert all five modality directories, all ten families, 30–50 QA and no alignment failures.
- [ ] Independently parse every JSON, SVG, DXF, DEXPI and PNG; verify dimensions, counts, hashes and no stale manifest references.
- [ ] Open representative clean/rotated overlay PNGs for all ten families and inspect boxes, ports and route masks for visible zero offset. Record which files were visually reviewed, not just a numeric self-check.
- [ ] Save the deterministic smoke report, compare a second fresh run byte-for-byte, and remove only disposable generated output after evidence is copied.

### Task 5: Five-hundred-sample corpus, summary and final acceptance

**Files:**
- Create: `reports/multimodal-pid-corpus-summary.md`
- Create: `reports/multimodal-pid-corpus-summary.json`
- Modify: `docs/architecture.md`, `HANDOFF.md`, `REUSE_AND_PITFALL_LOG.md`
- Modify outside the repo per project rules: `/Users/joe/ai/Astra/HANDOFF.md`, `/Users/joe/ai/Astra/踩坑日志.md`

- [ ] Generate the full 500 samples. Prove 144/144 symbol coverage, 250/150/100 split totals, 50 per family, 5–40 entities, 30–50 QA, unique semantic digests and zero family leakage.
- [ ] Recompute all manifest/file hashes and the full alignment suite; sample overlays across every family and degradation kind for visual review. Do not claim 500/500 passed unless every sample passed.
- [ ] Re-run the generator into a second temporary directory and compare manifests and a deterministic sample subset byte-for-byte; report any environment-dependent pixel differences honestly.
- [ ] Obtain one fresh whole-deliverable review and close every Critical/Important with RED→GREEN evidence; record deferred minors explicitly.
- [ ] Run Ruff, complete backend pytest, frontend unit/builds, isolated local/shared browser, quality harness, M5 and frozen identity checks. Keep the deployed library at 148 documents and integrity ok.
- [ ] Update project and园区 records with actual evidence. Leave generated corpus git-ignored, do not commit/push/deploy without separate Owner authorization, and stop before Phase 5.
