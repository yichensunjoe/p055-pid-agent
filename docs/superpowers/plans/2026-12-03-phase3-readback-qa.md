# Phase 3 Render-Readback QA Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a deterministic generate → independent SVG/PDF/DXF readback → QA → bounded local layout-repair loop, with optional blind VLM probing and reproducible zero-touch metrics.

**Architecture:** Phase 3A derives typed questions and canonical answers from `EngineeringGraph + Document`. Phase 3B answers only from exported artifacts; its artifact parsers never receive the source Document or graph. Phase 3C reuses preview-only `DraftingEngine` transactions and admits a candidate only when a geometry-independent engineering digest is byte-identical, quality does not regress, and independent findings decrease.

**Tech Stack:** Python 3.11+, Pydantic strict models, stdlib SVG XML, pypdf, ezdxf audit/XDATA, optional pdftoppm, existing Cairo SVG/PDF and DXF exporters, existing governed transaction surface.

**Spec:** `docs/superpowers/plans/2026-11-29-e001-governance-and-cad-harness-master-plan.md` §5 and the Owner's 2026-12-03 Phase 3 request.

## Global Constraints

- Every new behavior follows observed RED→GREEN; no production code before its failing regression.
- Readback answer functions receive artifact bytes plus public quiz queries, never source Document JSON/IR.
- Blind VLM input contains PNG and public questions only; question IDs, prompts and answer shapes carry no Ground-Truth.
- `VisualClarityFinding` is diagnostic/layout-only, with machine-frozen `may_mutate_semantics=False` and `may_approve_release=False`.
- `max_visual_repairs=2`; every candidate is shadow-applied and rejected without store writes unless all guards pass.
- No schema migration, no second engineering write path, no automatic Approved/IFC/AFC/release.
- Tests and benchmarks use temporary SQLite and local fakes; the live library remains 148 documents.
- Existing frozen M4/M5/M7/DI-1 corpus identities and historical reports are not rewritten.

## Review Focus

- A malformed or adversarial artifact must produce typed findings/errors, not source-JSON fallback or entity expansion.
- A VLM transport spy must be able to prove that neither answers nor Document/IR fields were serialized.
- Geometry-only moves must leave the engineering digest unchanged; tag, property or endpoint edits must change it.
- Missing optional `pdftoppm` must be reported as skipped raster evidence, never as a successful raster check.
- Unsupported visual findings must stop honestly; they must not trigger whole-drawing relayout or fabricated convergence.

---

### Task 1: Phase 3A deterministic PIDQA quiz generation

**Files:**
- Create: `backend/agentcad/pidqa_verifier.py`
- Create: `backend/tests/test_pidqa_verifier.py`

**Interfaces:**
- `generate_pidqa_quiz(document: Document, graph: EngineeringGraph) -> PidqaQuiz`
- `PidqaQuestion.query` contains structured subject references for deterministic readers but never an answer; `public_payload() -> dict` for VLM calls contains only `question_id`, `category`, `prompt`, `answer_kind`.
- `PidqaQuestion.ground_truth_json` stores canonical JSON for integer/text/string-list answers; artifact-mutation tests must prove readers never echo it.
- `engineering_semantic_digest(document: Document, registry: SymbolRegistry) -> str` excludes coordinates, routes, styles and derived lengths but includes object identity/kind/tag/name/symbol binding, engineering properties, OPC targets and edge endpoints/ports/media/flow.

- [ ] Write hand-derived fixtures for simple counts, per-object degree, direct/path connection order and visible tag/line values; assert exact question order and answers.
- [ ] Assert public payloads contain no `ground_truth`, `answer`, `document`, `elements`, `objects` or `edges` keys.
- [ ] Assert two fresh processes produce byte-identical quiz JSON; assert layout-only changes preserve semantic digest and semantic mutations change it.
- [ ] Run and record RED, then implement deterministic sorting and canonical answer encoding; run the module GREEN.

### Task 2: Phase 3B Layer 1 independent artifact readback

**Files:**
- Create: `backend/agentcad/readback_verifier.py`
- Create: `backend/tests/test_readback_verifier.py`
- Modify: `backend/agentcad/svg.py` only to expose equivalent source/target/port and symbol metadata already present in DXF.
- Modify: `backend/agentcad/dxf_core.py` only to expose symbol-key XDATA needed for independent counting.
- Modify: `pyproject.toml` to promote the already-used `ezdxf` dependency if runtime packaging requires it.

**Interfaces:**
- `verify_rendered_readback(*, quiz: PidqaQuiz, svg_bytes: bytes, pdf_bytes: bytes, dxf_bytes: bytes, raster_check: bool = True) -> ReadbackReport`
- `ReadbackReport` contains per-format health, per-question/per-format answers and correctness, aggregate `readback_qa_accuracy`, typed located findings, and explicit skipped checks.
- Format parsers return independent observations; no parser or answer function accepts `Document`, `EngineeringGraph` or `SymbolRegistry`.

- [ ] Build real SVG/PDF/DXF bytes from a committed temporary fixture, then delete/hide the source from the verifier API; assert all four quiz categories are answered from artifact observations.
- [ ] Add missing/clipped/overlapping text, blank PDF, DXF audit/entity and connector metadata negatives; assert stable codes and element/page locations.
- [ ] Add source-independence API and artifact-mutation tests (deleting artifact text/connections must change the verdict) plus an XXE/malformed-artifact negative; do not use source-text greps as proof.
- [ ] Verify optional pdftoppm non-white PPM evidence when installed and explicit `skipped` evidence when absent.
- [ ] Watch focused tests fail, implement the smallest parsers and export metadata additions, then run export and readback regressions GREEN.

### Task 3: Phase 3B optional blind VLM probe and Charter hard locks

**Files:**
- Create: `backend/agentcad/visual_readback_judge.py`
- Create: `backend/tests/test_visual_readback_judge.py`
- Test: `backend/tests/test_readback_verifier.py`

**Interfaces:**
- `judge_blind_visual_readback(*, png_bytes: bytes, quiz: PidqaQuiz, client: BlindVisionClient, layer1_passed: bool) -> VisualReadbackReport`
- `BlindVisionClient.read_png_questions(png_bytes: bytes, questions: list[dict]) -> dict[str, str]` is model-agnostic; an OpenAI-compatible adapter may be injected but no real provider is required for tests.
- `VisualClarityFinding.code` is one of `VISUAL_TAG_AMBIGUOUS`, `VISUAL_CROSSING_CONFUSED`, `VISUAL_VALVE_CROWDED`, `VISUAL_FLOW_DIRECTION_UNCLEAR`, `VISUAL_SHEET_OVERDENSE`.

- [ ] Use a transport spy to assert only PNG plus public question payloads cross the boundary; compare returned answers to Ground-Truth only inside the judge.
- [ ] Prove Layer 1 failure suppresses VLM-only clarity conclusions and repeated visual errors map to the correct typed finding.
- [ ] Machine-check frozen authority fields and strict rejection of operations/approval/release extras; assert no harness approval or engineering writer is referenced by the module.
- [ ] Watch RED, implement the probe and typed report, then run focused tests GREEN.

### Task 4: Phase 3C bounded local visual repair

**Files:**
- Modify: `backend/agentcad/repair_orchestrator.py`
- Create: `backend/tests/test_visual_readback_repair.py`
- Modify only if required by focused tests: `backend/agentcad/drafting_models.py`, `backend/agentcad/drafting_engine.py`

**Interfaces:**
- `RepairOrchestrator.run_visual_repairs(document_id: str, findings: list[VisualClarityFinding], *, evaluate: Callable[[Document], list[VisualClarityFinding]], max_visual_repairs: int = 2) -> VisualRepairRunResult`
- The evaluator independently renders and reads a candidate; the orchestrator never treats its own operations as proof of repair.
- Existing `RepairWrite` remains the only optional write injection; expected revision and audit context remain mandatory at write time.

- [ ] Create real text clipping, text overlap and crossing-ambiguity negatives; prove independent detection before repair.
- [ ] Require local preview operations only, semantic digest byte parity, nondecreasing quality and fewer target findings for each accepted round.
- [ ] Add semantic-mutation, quality-regression, non-improving and third-attempt negatives; all must stop without a stored revision change.
- [ ] Prove accepted repairs can be undone/redone through the existing governed write and unsupported sheet-density findings return advice rather than mutation.
- [ ] Watch RED, implement bounded shadow admission and rollback/stop evidence, then run repair/orchestrator/drafting suites GREEN.

### Task 5: Benchmark and model-acceptance metrics

**Files:**
- Modify: `reports/a6_completion_benchmark.py`
- Modify: `backend/agentcad/a6_completion.py`
- Modify: `backend/agentcad/model_acceptance.py`
- Modify: `backend/tests/test_model_acceptance.py`
- Modify or create focused A6 tests already used by the project.
- Create: `reports/readback-qa-baseline.json`

**Interfaces:**
- Scenario and matrix reports expose `zero_touch_pass_rate`, `readback_qa_accuracy`, and `manual_adjustment_ops` with explicit denominators.
- Zero-touch success requires requirements fulfilled, zero engineering errors, quality ≥97, and 100% required artifact readback after at most the two bounded repairs.

- [ ] Write metric denominator and failure/blocked-case tests first; preserve historical report schemas by additive fields only.
- [ ] Run the frozen S1–S6 local-mock corpus twice and a complex chemical fixture through real artifact readback; record replay identity.
- [ ] Include independently injected clipping/overlap/crossing negatives with before/after QA, semantic digest and revision evidence.
- [ ] Produce `reports/readback-qa-baseline.json`; require unresolved findings to be reported rather than forced to zero.

### Task 6: Full Phase 3 acceptance

- [ ] Run Ruff, complete backend pytest, quality harness, M5 dev/72-case/scale/coverage and corpus identity.
- [ ] Run frontend unit tests, production/E2E builds, isolated local/shared Playwright and secret scan.
- [ ] Verify all generated baselines are byte-reproducible and the live library remains 148 documents with integrity ok.
- [ ] Obtain independent reviewer verdict; close every Critical/Important with RED→GREEN evidence.
- [ ] Commit Phase 3 changes separately from `1099af9`, push origin/main, and require GitHub Actions CI 4/4.
- [ ] Update project and园区 HANDOFF plus concise reusable pitfall entries; stop at Phase 3 for Owner review.
