# Phase 5B Dual-Path Raster P&ID Reading Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Convert raster images and single-page raster PDFs into a reproducible dual-path extraction package and M6 proposed review queue, then produce real local-MPS detector/OCR/geometry predictions without ever writing the engineering target before human approval.

**Architecture:** Strict versioned packet models separate detector observations, OCR text, deterministic orthogonal routes and unresolved issues. Optional detector/OCR plugins write packets only; `m6_raster_adapter.py` alone maps packets into the existing M6 pin→region→candidate→review→compile→apply/revert chain. A separately isolated vision environment trains and runs the detector; normal runtime and CI never import ML/OCR frameworks.

**Tech Stack:** Python 3.11+, Pydantic, existing Pillow development dependency, standard-library geometry/subprocess/hashlib, pytest; optional local Ultralytics + PyTorch MPS; existing Tesseract 5.5.2 and `pdftoppm` command-line tools.

**Spec:** `docs/superpowers/plans/2026-11-29-e001-governance-and-cad-harness-master-plan.md` §7.2 and Phase 5 gate; `docs/m6-governed-semantic-ingestion.md`; `docs/superpowers/plans/2026-12-11-phase5a-pid-detector-dataset.md`; Charter M6/P0.

## Global Constraints

- Every M6 candidate is born `proposed`, uses `calibration_class="not_measured"`, and enters through `SQLiteDocumentStore.file_semantic_candidates()`. Only existing human review and apply-v2 runtime may write the target. No new HTTP/MCP surface or schema migration.
- Use only existing producer keys: model/fused detections use `repair_llm_model`; deterministic-only observations use `deterministic_rule_engine`. Confidence source is `model`, `consensus`, or `deterministic_rule` as appropriate. Confidence never grants authority.
- Packet schema is `pid-agent.raster-extraction/1`; identity binds original source SHA, raster SHA, dimensions, page, extractor/checkpoint/OCR versions, registry fingerprint and class-map SHA. No timestamps or host paths enter semantic identity.
- One imported source document per raster page. Source and target documents are distinct; initial placement supports only target canvas origin `(0,0)` and dimensions exactly matching packet pixels. Other transforms fail closed rather than guessing scale.
- Coarse classes with zero/multiple exact registry mappings, competing OCR hosts/endpoints, missing direction, and unsupported topology become `unresolved` with evidence. Never merge source labels into exact symbols silently.
- Existing M6 compilation cannot preserve traced waypoints or create junction/line-metadata objects. Keep those as packet observations/unresolved evidence; do not broaden the frozen compiler in this phase.
- Inference never reads COCO/YOLO labels, OCR truth, graph truth, QA answers, or internal source element IDs. Train only on `mixed_train`; select checkpoints only on `synthetic_val`; do not inspect `external_val`/`synthetic_test` results for tuning.
- Generated datasets, checkpoints, packets and overlays are git-ignored. External data remains `research_only`; synthetic data remains research evidence, not golden/calibrated/approved data.
- Optional ML imports are lazy and confined to plugins/runners. Checked-in CI tests use small in-memory images and fake detector/OCR implementations without GPU, network, model calls, live DB, or real corpora.
- Owner has authorized local commits and eventual push/PR/main integration for complete Phase 5. Commit each reviewed task; do not push, deploy, or merge before the final all-phase gate.

## Review Focus

- Duplicate/stale packet observations, wrong image dimensions, or changed checkpoint bytes must fail rather than enter review (`test_packet_source_and_identity_validation`, Task 1).
- Equidistant OCR hosts/endpoints and one-to-many detection-class mappings must remain unresolved (`test_binding_ties_and_class_ambiguity`, Task 3).
- Masked symbols/text, thick lines, gaps, crossings and non-orthogonal strokes must not be promoted to true junctions or connections (`test_geometry_masking_and_negative_shapes`, Task 1).
- ML absence must not break core imports/CI, and fake plugins must prove the real packet contract (`test_plugins_are_optional_and_cli_has_no_store`, Task 2).
- Real training must prove the actual MPS device, split membership and checkpoint identity; no report-only or CPU-substituted claim (`test_training_view_identity_and_framework_ids`, Task 4; real gate, Task 5).

---

### Task 1: Strict extraction packet and deterministic geometry path

**Files:**
- Create: `backend/agentcad/raster_models.py`
- Create: `backend/agentcad/raster_geometry.py`
- Create: `backend/tests/test_raster_models.py`
- Create: `backend/tests/test_raster_geometry.py`

**Interfaces:**
- `PixelBox(x: float, y: float, width: float, height: float)` with finite, positive, in-image validation.
- `RasterDetection`, `RasterTextObservation`, `RasterRoute`, `RasterConnectionObservation`, and `RasterIssue`; every observation has a stable caller-independent `observation_id` derived from normalized content.
- `RasterExtractionPackage` with `schema`, `source_sha256`, `image_sha256`, `page`, `width`, `height`, `coordinate_frame="pixels"`, extractor/procedure versions, checkpoint/OCR provenance, observations and issues.
- `validate_raster_packet(packet: RasterExtractionPackage, *, image_bytes: bytes) -> None` uses lazy Pillow decoding and validates hashes, dimensions, IDs, boxes, scores, references and resource limits.
- `quantized_point_rect_distance(point: tuple[float,float], box: PixelBox) -> float` rounds to six decimals; `nearest_observation_ids(...)` retains every equal minimum.
- `trace_orthogonal_routes(image_bytes: bytes, *, detections: list[RasterDetection], texts: list[RasterTextObservation], min_run_length: int = 8, max_pixels: int = 40_000_000) -> RasterGeometryResult` masks detector/OCR boxes and returns deterministic orthogonal route/crossing/T observations plus explicit issues.

- [x] Write failing tests for shuffled-input identity, malformed/non-finite boxes/scores, duplicate IDs, source/raster hash drift, invalid page, non-orthogonal routes, dangling references, oversized input and corrupt images.
- [x] Hand-test six-decimal distance ties, points inside boxes, unique nearest host, thick horizontal/vertical runs, collinear merge, masked symbol/text, gaps, diagonal strokes, crossings and T observations.
- [x] Run both focused files and observe RED from missing modules/interfaces.
- [x] Implement strict Pydantic packet models and deterministic standard-library/Pillow run tracing. Use no GT annotations, ML package, database or engineering write. Treat all traced topology as observations, not authoritative engineering facts.
- [x] Re-run focused tests, fresh-process replay and Ruff GREEN; inspect tiny rendered masks/overlays.
- [x] Commit after review: `feat: add strict raster extraction and geometry contracts`.

### Task 2: Optional detector/OCR plugins and packet-only CLI

**Files:**
- Create: `backend/agentcad/raster_plugins.py`
- Create: `scripts/raster_pid_extractor.py`
- Create: `backend/tests/test_raster_plugins.py`
- Modify: `pyproject.toml`
- Modify: `.gitignore`

**Interfaces:**
- `RasterDetector.detect(image_bytes: bytes) -> list[RasterDetection]` and `RasterOcr.extract(image_bytes: bytes) -> list[RasterTextObservation]` Protocols.
- `UltralyticsRasterDetector(checkpoint: Path, class_map_path: Path)` lazily loads a content-pinned checkpoint and emits persistent detection class keys/scores.
- `TesseractRasterOcr(language: str = "eng", timeout_seconds: float = 30.0)` invokes Tesseract with an argument list, parses TSV, and never invokes a shell.
- `extract_raster_packet(image_bytes: bytes, *, source_bytes: bytes | None, page: int, detector: RasterDetector, ocr: RasterOcr) -> RasterExtractionPackage` runs both paths plus Task 1 geometry.
- CLI accepts one image or one explicitly selected PDF page and atomic `--out`; PDF uses existing `pdftoppm` discovery and a temporary directory. The CLI has no service/store/database/approval arguments.

- [x] Write fake-detector/fake-OCR tests proving full packet output, stable ordering, optional import isolation, OCR malformed-row/timeouts, checkpoint mismatch, unknown class and PDF missing-tool/page failures.
- [x] Prove in fresh subprocesses that core packet/adapter imports do not import torch, Ultralytics, OpenCV, OCR Python packages, or read the live DB.
- [x] Implement the Protocols, lazy plugins, deterministic packet orchestration and atomic CLI. Add a `vision-ml` optional extra with an exact compatible Ultralytics version resolved during preflight; record exact versions in real evidence, not in core test requirements.
- [x] Run focused tests, a real one-image Tesseract+`pdftoppm` smoke without a detector claim, and Ruff GREEN.
- [x] Commit after review: `feat: add optional raster detector and OCR plugins`.

### Task 3: M6 raster adapter and governed review/apply/revert

**Files:**
- Create: `backend/agentcad/m6_raster_adapter.py`
- Create: `backend/tests/test_m6_raster_adapter.py`

**Interfaces:**
- `import_raster_source(service: DocumentService, packet: RasterExtractionPackage, image_bytes: bytes, *, source_bytes: bytes | None = None, name: str = "Raster P&ID source") -> Document`.
- `derive_raster_candidates(packet: RasterExtractionPackage, *, artifact: SourceArtifactRef, target_document_id: str, registry: SymbolRegistry, class_map: DetectionClassMap) -> list[SemanticCandidate]`.
- `ingest_raster(service: DocumentService, source: Document, image_bytes: bytes, packet: RasterExtractionPackage, *, target_document_id: str) -> RasterIngestionSummary`.
- Summary includes artifact/source/target, sorted candidate IDs, filed/already-present counts, unresolved IDs, extraction digest and `engineering_write_performed=False`.

- [x] Write failing tests for full `m6reg_` selectors, text spans, `not_measured`, proposed filing, stable replay, same-ID content conflicts, packet/source drift and target/canvas mismatch. Assert zero target/source engineering revision changes before review.
- [x] Implement reverse class-map resolution with all competitors in evidence. Unique resolvable symbols may combine a uniquely bound tag in the same `symbol_class` candidate; standalone tag candidates are not used for new hosts. Use six-decimal nearest-host binding with a declared pixel reach of `max(24.0, 2 * max(box.width, box.height))`; ties are `unresolved(ambiguous)`.
- [x] File relationship candidates only when both symbols/tags and endpoints are unique and direction evidence is explicit. Otherwise file unresolved candidates; never infer direction from left/right position. Preserve traced routes as evidence only.
- [x] Exercise real existing M6 routes: file → human confirm symbols → compile/apply symbols → file/confirm/apply relationships → revert → replay/audit checks. Prove unresolved candidates cannot compile/apply, and a store failure rolls back the whole filing batch.
- [x] Run focused M6 raster plus existing SVG/M6 suites and Ruff GREEN.
- [x] Commit after review: `feat: ingest raster observations through M6 governance`.

### Task 4: Reproducible MPS training runner and framework view

**Files:**
- Create: `backend/agentcad/raster_training.py`
- Create: `scripts/train_pid_detector.py`
- Create: `backend/tests/test_raster_training.py`
- Modify: `pyproject.toml` only if the optional extra needs correction from Task 2
- Modify: `.gitignore`

**Interfaces:**
- `build_framework_class_mapping(class_map: DetectionClassMap) -> FrameworkClassMapping` maps the 149 persistent classes (IDs 0–149 except 14) to contiguous framework IDs 0–148 without changing persistent IDs or the delivered Phase 5A tree.
- `prepare_training_view(dataset_root: Path, out: Path) -> TrainingViewReport` copies required images, rewrites labels to framework IDs, writes train=`mixed_train`, val=`synthetic_val`, and records the bidirectional mapping/hash and source manifest identity.
- `train_pid_detector(..., epochs: int = 12, imgsz: int = 960, batch: int = 4, device: str = "mps", seed: int = 20261211) -> TrainingResult` lazily invokes pinned Ultralytics and records exact configuration, logs, weights and resulting best-checkpoint SHA.

- [x] Write hermetic tests for contiguous mapping round-trip, the intentional persistent gap, labels/config split membership, non-clobber/atomic outputs and absence of external-val/synthetic-test inputs. Fake the framework for unit tests; do not call it in CI.
- [x] Implement the framework view and runner. Reject unavailable MPS rather than silently falling back to CPU. Record `torch.backends.mps.is_available()`, an actual MPS tensor operation, and inference-time tensor/parameter devices.
- [x] Create an isolated worktree-local ML environment with `uv`; do not alter the main `.venv`. Resolve/pin compatible Ultralytics and reuse the available arm64 PyTorch 2.12.1 MPS runtime where compatible. Run a one-batch real preflight before the full run.
- [x] Run focused tests/Ruff GREEN and commit after review: `feat: add reproducible MPS detector training runner`.

### Task 5: Real training and frozen prediction-bundle production

**Files:**
- Create: `backend/agentcad/raster_predictions.py`
- Create: `scripts/build_raster_prediction_bundle.py`
- Create: `backend/tests/test_raster_prediction_bundle.py`
- Create: `reports/m6-raster-qualification.json`
- Create: `reports/m6-raster-qualification.md`
- Create: ignored `research_examples/phase5-raster-predictions/predictions.json`
- Create: ignored overlays/logs/checkpoints under the paths declared in `.gitignore`

**Interfaces:**
- `build_prediction_bundle(...)` and `verify_prediction_bundle(...)` validate coverage, output names, source/image hashes, checkpoint/plugin identities and atomic output without reading annotation/QA paths.
- Prediction bundle schema `pid-agent.raster-prediction-bundle/1`, one extraction packet per required `output_name`, bound to image SHA, source split/group, checkpoint SHA, plugin versions and thresholds. No labels, QA, GT or internal IDs are inputs to inference.
- Output covers exactly 100 `external_val` images and all 800 `synthetic_test` raster variants; no train/synthetic-val predictions may be substituted.

- [x] Run the actual 12-epoch, 960-pixel, batch-4, seed-20261211 MPS training from `mixed_train`; select best checkpoint only on `synthetic_val`. Preserve full logs, timing, failures, package/weights hashes and explicit non-daemon completion evidence.
- [x] Load the resulting checkpoint and produce real detector+Tesseract+geometry packets for all 900 required rasters. Prove inference device and per-sample source/image binding; do not read any annotation or QA file in the inference process.
- [x] Save atomic prediction-bundle and qualification reports. Include counts, low-confidence/unresolved distributions and real failure examples; do not calculate Phase 5C scores here.
- [x] Render and actually open representative overlays across external data, both test families and all eight variants. Record viewed paths and limitations. No candidate auto-approval or live target write.
- [x] Independently reload the checkpoint/bundle in a fresh process and validate coverage/hash/schema. Record any MPS nondeterminism separately from deterministic scoring replay.
- [x] Commit after review: `test: qualify real MPS raster reading pipeline`.

### Task 6: Phase 5B non-regression and handoff

**Files:**
- Modify: `docs/architecture.md`, `HANDOFF.md`, `REUSE_AND_PITFALL_LOG.md`
- Modify outside repo per project rules: `/Users/joe/ai/Astra/HANDOFF.md`, `/Users/joe/ai/Astra/踩坑日志.md`
- Modify: this plan with actual evidence

- [x] Run full Ruff/backend pytest, frontend unit and both builds, isolated browser, shared browser after E2E rebuild, secret scan and quality harness on exact committed code.
- [x] Verify the current live inventory read-only by provenance and zero Phase 5 writes; preserve all external documents and never restore a stale numeric count.
- [x] Document packet/M6 boundaries, real MPS/checkpoint/prediction identities, unresolved behavior, optional dependencies, domain gaps and the fact that 5C metrics are not yet produced.
- [x] Obtain task and whole-5B reviews, close Critical/Important with RED→GREEN, and commit the reviewed documentation. Whole-5B final reviewer agent-35 and scoped re-review approved the guards in `76c9d1e`; all twelve deferred minors were explicitly triaged as non-blocking. Do not claim Phase 5C or deploy.
