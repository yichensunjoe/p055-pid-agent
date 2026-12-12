# Phase 5C Independent Raster Reading Benchmark Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deterministically evaluate frozen Phase 5B predictions with separate Symbol mAP@0.5, Tag OCR F1, Topology Edge F1 and four-category PIDQA Accuracy for Digitize external validation and Phase 4C synthetic test.

**Architecture:** A read-only benchmark consumes a frozen prediction bundle and independently verified sources. Separate external CSV and internal synthetic QA adapters compile public structured questions; pure metric and candidate-graph answerers never see GT beyond the final comparator. Reports expose unresolved/unanswered/unsupported states and unavailable metrics rather than turning uncertainty into negative truth.

**Tech Stack:** Python 3.11+, standard-library csv/ast/json/hashlib/dataclasses, existing Pydantic, pytest, frozen Phase 5A sources and Phase 5B prediction bundle. No GPU/model/framework dependency in the scorer.

**Spec:** `docs/superpowers/plans/2026-11-29-e001-governance-and-cad-harness-master-plan.md` §7.3 and Phase 5 gate; `docs/superpowers/plans/2026-12-11-phase5b-dual-path-raster-reading.md`; Phase 3 `pidqa_verifier.py`/`readback_verifier.py`; PIDQA CC0 and Digitize research-only source records.

## Global Constraints

- Consume only the frozen `pid-agent.raster-prediction-bundle/1`; never call a model, retrain, repair with GT, or use human-confirmed candidates in the headline reading run. Predictions bind to output name and image SHA; stale, duplicate, missing, extra or cross-split samples fail closed.
- Select external validation by actual `labels/val/{id}.txt`, never numeric ranges/modulo. Require 100 sheets and 12,800 official QA rows (3,200 per category). Training selections and predictions must be empty.
- Select synthetic test from the pinned Phase 4C root: 100 sources, eight variants each, 800 rasters and 40,000 raster-instance QA evaluations. Preserve per-source/per-variant slices and disclose correlated variants.
- External corpus-wide Tag OCR F1 and Topology Edge F1 are `not_measured` with explicit reasons because complete word/edge truth is unavailable. Do not relabel query-specific tag/topology answers as corpus-wide F1.
- Every QA outcome is `correct | incorrect | unresolved | unanswered | unsupported`. Headline accuracy is `correct / all_selected_questions`; publish every status and resolved-answer coverage. Unresolved candidates never become authoritative false/empty answers.
- Never execute supplied Cypher. Never pass GT, source internal element/connector IDs, graph answers, or hidden query payloads to candidate answerers. Use public structured references and visible unique labels.
- mAP uses canonical detection classes, not exact-symbol guesses. External class support is 31 after merging Butterfly source IDs 4/14; synthetic test support is 54 detection classes/56 exact symbols, not all-registry coverage.
- Prediction/report/scoring identity uses canonical sorted JSON, relative paths and content hashes without timestamps/host paths. Fresh-process scoring replay must be byte-identical. MPS inference replay is separate evidence and is not assumed deterministic.
- Generated predictions are git-ignored; reports are tracked. PIDQA is CC0; Digitize remains `research_only`; calibration remains `not_measured`. No live DB or engineering document write.
- Owner has authorized local commits and eventual push/PR/main integration after all Phase 5 gates. Commit each reviewed task; do not deploy.

## Review Focus

- Official duplicate questions and duplicate tag GT must retain multiplicity; no deduplication or set conversion (`test_external_multiset_and_duplicate_questions`, Task 1/3).
- Butterfly/exact-specialization ambiguity must produce unresolved answers unless actual secondary evidence exists, never GT-derived labels (`test_class_space_ambiguity_is_not_laundered`, Task 3).
- Exact IoU=0.5, duplicate predictions, wrong class, absent GT and deterministic ties need hand-computed AP/FP/FN (`test_map_hand_computed_and_tie_cases`, Task 2).
- Unresolved possible witnesses/members must not be converted to false/zero/empty truth (`test_unresolved_is_not_negative_truth`, Task 3).
- Missing/stale/cross-split predictions and replay-host drift must fail or be explicitly excluded from canonical identity (`test_prediction_binding_and_scoring_replay`, Task 4).

---

### Task 1: Frozen source selection and external/internal QA adapters

**Files:**
- Create: `backend/agentcad/pidqa_reading_benchmark.py`
- Create: `backend/tests/test_pidqa_reading_benchmark.py`

**Interfaces:**
- `BenchmarkSource(sample_key, output_name, source_split, output_group, image_path, image_sha256, variant, source_sample_id)`.
- `load_benchmark_sources(mixed_root: Path, digitize_root: Path, synthetic_root: Path, *, expected_detector_manifest_sha256: str, expected_synthetic_manifest_sha256: str) -> BenchmarkSources` uses the strict Phase 5A verifier/adapters and returns disjoint external/test selections.
- `CandidateNode`, `CandidateEdge`, and `CandidateGraph` are benchmark-local public observation models with candidate-local IDs, canonical/exact labels where genuinely observed, tags, resolution status, boxes and adjacency multiplicity; they contain no source internal IDs or GT.
- `ExternalQuestion` parses all four real CSV schemas with stable `(category, sheet_id, csv_row_number)` identity and retains repeated official rows. `ExternalQuestion.public_payload() -> PublicExternalQuestion` strips GT/Cypher and preserves only structured public query fields.
- `load_external_questions(pidqa_root: Path, selected_sheet_ids: set[int]) -> list[ExternalQuestion]` verifies CSV hashes and exactly 32 rows/category/sheet.
- `load_synthetic_questions(source_root: Path, selected_sources: list[BenchmarkSource]) -> list[PublicQuestion]` validates the delivered balanced quiz/digest and compiles internal element/connector IDs to public visible-label references before answering.
- `BlankValuePolicy = "blank_as_empty_list/v1"`; primary scoring treats the 162 blank external-validation Value cells as empty lists, reports sensitivity count, and records that this is a versioned interpretation.

- [ ] Write hermetic fixtures for four CSV schemas, non-contiguous val IDs, train/val isolation, 32-row denominators, repeated Q_id/query identity, unsorted duplicate tag lists, blank cells and CSV/image-hash drift.
- [ ] Cover internal `symbol_count`, `degree`, `direct_connections`, `directed_path`, `object_value`, `line_value`, `flow_direction` public compilation and prove internal IDs/answers do not leak into public payloads.
- [ ] Run focused tests RED, implement strict adapters, then GREEN with Ruff. No scorer imports torch/Ultralytics or reads live state.
- [ ] Commit after review: `feat: add leakage-safe PIDQA benchmark inputs`.

### Task 2: Pure detection, tag and topology metric kernels

**Files:**
- Create: `backend/agentcad/raster_reading_metrics.py`
- Create: `backend/tests/test_raster_reading_metrics.py`

**Interfaces:**
- `intersection_over_union(predicted: PixelBox, expected: PixelBox) -> float`.
- `symbol_map_at_50(predictions: list[ScoredDetection], ground_truth: list[GroundTruthBox]) -> SymbolMapResult` with per-class global descending score, stable image/prediction-ID ties, unmatched-highest-IoU/GT-ID matching, duplicate FP and 101-point interpolated AP over GT-bearing classes only.
- `tag_ocr_f1(predictions: CandidateGraph, ground_truth: TagTruth) -> F1Result` uses frozen one-to-one class-aware IoU≥0.5 host alignment; TP requires the exact visible object tag on the matched host. Publish TP/FP/FN, precision, recall and node-match counts.
- `topology_edge_f1(predictions: CandidateGraph, ground_truth: EdgeTruth) -> EdgeF1Result` compares undirected adjacency multisets after the same node alignment, preserving parallel edges and junction endpoints; port/direction exactness is a separate diagnostic.
- Domain/variant/family aggregation returns explicit numerators/denominators and per-class support, including FP outside GT-bearing classes.

- [ ] Write hand-computed tests for exact IoU 0.5, no prediction, duplicate prediction, wrong class, multiple GT classes, absent-GT FP, deterministic equal-score/equal-IoU ties and 101-point interpolation.
- [ ] Write tag tests for correct host/tag, wrong host, missing/unresolved binding and extra tags; topology tests for parallel edges, junctions, unmatched endpoints, and separate direction/port errors.
- [ ] Run RED, implement pure deterministic kernels without ML libraries, then focused tests/Ruff GREEN.
- [ ] Commit after review: `feat: add deterministic raster reading metrics`.

### Task 3: Candidate-graph answering without negative-truth laundering

**Files:**
- Modify: `backend/agentcad/pidqa_reading_benchmark.py`
- Test: `backend/tests/test_pidqa_reading_benchmark.py`

**Interfaces:**
- `AnswerOutcome(status: Literal["correct","incorrect","unresolved","unanswered","unsupported"], predicted, expected, reason_code)`.
- `answer_external_question(question: PublicExternalQuestion, graph: CandidateGraph) -> AnswerOutcome` implements Simple Counts by original class, Spatial Counting direct-relationship semantics, undirected length-two Spatial Connections witnesses, and Value sorted-multiset tag results.
- `answer_synthetic_question(question: PublicQuestion, graph: CandidateGraph) -> AnswerOutcome` supports the seven public query subjects compiled in Task 1.
- Candidate graph retains unresolved nodes/edges, source-specific secondary predictions only when genuinely produced, exact-symbol predictions only when genuinely available, and candidate-local IDs.

- [ ] Write direct-relationship tests for multi-edges and `XX==YY`; path tests for same-neighbor classes and distinct witnesses; Value tests for unsorted duplicates and the declared blank policy.
- [ ] Write unresolved/no-witness tests: a Boolean false or empty list is correct only when unresolved candidates/edges cannot supply a witness; unresolved possible count members produce an interval/unresolved status rather than a lower-bound score.
- [ ] Cover Butterfly source-class ambiguity, seven exact-symbol multi-mapping classes, ambiguous visible labels, unresolved references and unsupported query fail-closed behavior.
- [ ] Prove the answerer cannot import/read GT or source internal IDs and that repeated official questions are independently scored.
- [ ] Run focused RED→GREEN and Ruff; commit after review: `feat: answer PIDQA against governed candidate graphs`.

### Task 4: Benchmark CLI, canonical reports and deterministic scoring replay

**Files:**
- Create: `scripts/eval_pidqa_reading_benchmark.py`
- Modify: `backend/agentcad/pidqa_reading_benchmark.py`
- Test: `backend/tests/test_pidqa_reading_benchmark.py`

**Interfaces:**
- CLI: `scripts/eval_pidqa_reading_benchmark.py --mixed-root PATH --digitize-root PATH --synthetic-root PATH --pidqa-root PATH --predictions PATH --expected-detector-manifest-sha256 HEX --expected-synthetic-manifest-sha256 HEX --json-report PATH --markdown-report PATH`.
- `RasterBenchmarkReport`, schema `pid-agent.raster-reading-benchmark/1`, with source/prediction/checkpoint/plugin identities, separate domain reports, metric availability/reasons, per-class/category/support/status counts, trivial baselines, per-sample hashes/statuses, and failure examples.
- `evaluate_reading_benchmark(...)` and `verify_prediction_bundle(...)` validate complete coverage and hashes before scoring; reports write atomically outside all input/output dataset trees.

- [ ] Write hermetic subprocess tests for correct tiny reports, missing/stale/duplicate/extra/cross-split predictions, unavailable external OCR/topology metrics, unsafe report destinations and malformed bundle schemas.
- [ ] Require exact external 100/12,800 and synthetic 100/800/40,000 selection checks in real-source validation. Pin canonical selected-ID hashes `cc7588fc2fbe3e185b39f12a01b180baec9186d7f5977cd51bd28d3435b6bc13` (external val) and `19027b28122116b57f4f4b9ea0b1aca09870f85109417e52f98da6866a4e5d3a` (synthetic test), and PIDQA CSV SHA-256 values `c948ca1b7970095eb719a13cf2bd207b9c70d25e76b3a7211c462df1872deec5` (Simple), `2227d1410d07082727f5c38988a164344cb465ed672247b1a6cfc59e29c01090` (Spatial Counting), `8a6a2d242e44379e95b77fc68f28a9878a866c0a41f6815096c3f0b38210ca40` (Spatial Connections), `3e4277d9a23595deeb9b425d6b5b9200a5c177307f91d07fc93648d240989e04` (Value).
- [ ] Prove two fresh scoring processes from the same frozen bundle produce byte-identical JSON and Markdown; no current time, absolute root or random identity enters either report.
- [ ] Run focused RED→GREEN, real CLI help, Ruff and existing PIDQA/readback regressions. Commit after review: `feat: add deterministic independent PIDQA reading benchmark`.

### Task 5: Real independent baseline and Phase 5C closeout

**Files:**
- Create: `reports/m6-raster-pidqa-benchmark.json`
- Create: `reports/m6-raster-pidqa-benchmark.md`
- Modify: `docs/architecture.md`, `HANDOFF.md`, `REUSE_AND_PITFALL_LOG.md`
- Modify outside repo per project rules: `/Users/joe/ai/Astra/HANDOFF.md`, `/Users/joe/ai/Astra/踩坑日志.md`
- Modify: this plan with actual evidence

**Interfaces:**
- Consumes only the reviewed frozen Phase 5B prediction bundle and pinned sources.
- Produces actual separate-domain metrics, per-category/per-class/per-variant/support tables, unresolved distributions, trivial baselines and failure examples.

- [x] Run the real benchmark against all 100 external-val and 800 synthetic-test predictions. Publish actual Symbol mAP@0.5, Tag OCR F1, Topology Edge F1 and four-category PIDQA Accuracy where available; external OCR/topology remain explicitly not measured.
- [x] Include the 1,372 Butterfly-affected external QA count, exact-symbol ambiguity counts, blank-Value sensitivity, trivial Boolean/zero baselines and correlated-variant warning. Do not hide poor scores or convert unresolved into success.
- [x] Independently recompute headline numerators/denominators and rerun scoring into a temporary path; require byte-identical JSON/Markdown. Keep MPS inference replay separate.
- [x] Run full Ruff/backend pytest, frontend unit/builds, isolated/shared browser, secrets and quality harness on final code; preserve the live inventory and zero Phase 5 writes.
- [ ] Controller: obtain the final all-Phase-5 whole-branch review, close Critical/Important with RED→GREEN, and only then proceed to the authorized push/PR/main integration; no deployment. Task 5 owns the records and one reviewed-baseline commit before that controller review.

### Task 5 actual baseline evidence (2026-12-12)

- Real outputs: `reports/m6-raster-pidqa-benchmark.{json,md}`. External Symbol mAP@0.5 **0.11581478592743778**, overall PIDQA **1472/12800 = 0.115**; external corpus-wide Tag OCR/Topology remain `not_measured`. Synthetic Symbol mAP@0.5 **0.14964462590702102**, Tag OCR F1 **0.62822436584494468**, Topology Edge F1 **0**, overall PIDQA **2376/40000 = 0.0594**.
- External four-category correct/support: simple **0/3200**, spatial count **0/3200**, spatial connections **1472/3200**, Value **0/3200**; synthetic: **2376/5576**, **0/7968**, **0/6808**, **0/19648**. External five-state correct/incorrect/unresolved/unanswered/unsupported = **1472/1482/9846/0/0**; synthetic = **2376/2337/13301/21986/0**. Poor results and all non-success states remain visible.
- Official CSV audit confirms **1,372** Butterfly-affected external QA, **162** blank Value cells and zero nonblank empty lists. Candidate ambiguity counts are external Butterfly 45 / exact-unresolved 24 / exact-observed 0 and synthetic Butterfly 0 / exact-unresolved 1398 / exact-observed 0. Trivial baselines and all class/category/variant/family/support/status tables are in the canonical reports; eight variants per source are correlated views.
- First real run exposed the frozen Phase 4C graph's actual `schema_name` field versus fixture-only `schema`. `test_synthetic_adapter_accepts_frozen_field_name_graph_schema` reproduced RED `1 failed, 97 deselected`, then the adapter-only normalization passed with focused **98 passed** and Ruff clean. No source, truth, prediction or global graph model was changed.
- Independent standard-library audit made **5,704 assertions**, recomputing 101-point AP, mAP class denominators, detection/F1 numerators, all QA/status/baseline fractions and overall/category/variant/family/sample slices without scorer imports. Fresh-process scoring replay produced byte-identical JSON **969744a7a84916d673c2e79f14d9527b342637e1a87e69a13fe6374fa699f995** and Markdown **de0a5c0f8291555ddcf1cc1aa2fe011bfecba435ddc00e0902e8698188098fab**. Temporary replay files were removed; MPS inference replay remains separate.
- Final gates: full Ruff clean; backend **2834 passed / 0 failed** (six established warnings); frontend **185 passed**; production and E2E builds passed; isolated browser **88 passed + 1 skipped**; fresh E2E rebuild then shared browser **9/9**; secrets clean; quality harness **9/9 / 144 symbols**. Temporary browser ports and run-created scratch databases/last-run files were cleaned.
- Read-only HTTP + SQLite `mode=ro/query_only=ON` before/after snapshots preserve **173 documents / schema v17 / integrity ok / FK 0**, with identical document-content, history and audit hashes, 639 audit rows, zero raster-related audit rows, and zero anomalies across 25 recent external-agent create records. Database size and mtime are unchanged; no stale count was restored and no live write/deploy occurred. The provenance helper initially used an incorrect one-operation assumption; it was corrected to one `system/create/r1` with positive operation count and both snapshots rerun, with original probes retained in SDD evidence.
- Fourteen deferred minors remain visible for controller triage: two Phase 4C test-evidence minors, two Phase 5A COCO/visual-status minors, eight Phase 5B mask/encoding/numeric/OCR/unresolved/probe/log/evidence minors, and Phase 5C multi-tag-status plus selected-ID mutation-test minors. Task 5 does not claim their closure or the final whole-Phase-5 review.
