# Phase 4B Vector SVG M6 Ingestion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deterministically turn external vector SVG geometry, text and explicit connection evidence into reviewable M6 candidates, then evaluate the real Wikimedia SVG corpus without ever writing an engineering target before human confirmation.

**Architecture:** A pure SVG reader normalizes safe XML, local `<use>` instances, affine transforms, path samples and text into document-frame observations. A separate M6 adapter clusters geometry, binds nearby tags, traces connector endpoints and files only proposed candidates through the existing atomic review queue. Explicit semantic attributes and unique catalogue matches may produce facts; geometric ambiguity, missing direction and unsupported features produce `unresolved` evidence. Existing M6 confirm → patch → apply-v2 → revert remains the only engineering write path.

**Tech Stack:** Python 3.11+, stdlib `xml.etree.ElementTree`, dataclasses, existing `symbol_paths` SVG grammar, Pydantic M6 models, `DocumentService`, SQLite, FastAPI `TestClient`, pytest.

**Spec:** `docs/superpowers/plans/2026-11-29-e001-governance-and-cad-harness-master-plan.md` §6.2 and Phase 4 gate; `docs/m6-governed-semantic-ingestion.md`; Charter §16/§37/§51.

## Global Constraints

- Every new behavior follows observed RED→GREEN; no production implementation before its failing regression.
- Only `apply_v2_transaction` may mutate the engineering target. SVG import creates a separate pinned source document; ingestion only files `proposed` candidates in one atomic batch.
- No auto-accept, confidence-based authority, schema migration, new HTTP/MCP write surface, second writer, automatic approval or release.
- Never infer a catalogue class from fuzzy geometry or a directed connection from left-to-right placement. Missing unique evidence becomes `unresolved` with `insufficient_evidence`, `ambiguous`, or `out_of_catalog`.
- Decode UTF-8/UTF-16 before rejecting DTD/ENTITY; HTML error pages and non-SVG roots are invalid inputs, not zero-candidate successes.
- Reuse `symbol_paths` for `M/L/H/V/C/S/Q/T/A/Z` path parsing and sampling; do not add an SVG path dependency.
- Tests and evaluation use temporary SQLite. Never write the live `data/pid-agent.db` or change its 148 documents.
- External SVGs remain research inputs, never golden corpus or calibrated accuracy evidence. Precision is reported only for explicitly reviewed labels with visible denominators.
- The current request does not authorize commit, push or deployment; leave the completed work in the isolated worktree unless the Owner separately authorizes those actions.

## Review Focus

- A namespaced, transformed or multiply referenced SVG must preserve geometry evidence; unsupported CSS/features must stay visible as limitations rather than silently vanish.
- Multiple subpaths, closed shapes, decorative arrows and connector jump geometry must not become false equipment or false connections.
- A connector whose endpoints touch two tagged clusters but has no provable direction must remain unresolved.
- Re-ingestion must be idempotent, while a changed payload under the same pin must fail before candidate writes.
- Corpus evaluation must isolate per-file failures, bind metrics to source SHA-256, and remain byte-reproducible across fresh runs.

---

### Task 1: Safe SVG parsing and document-frame geometry

**Files:**
- Create: `backend/agentcad/svg_vector.py`
- Create: `backend/tests/test_svg_vector.py`

**Interfaces:**
- Produces: `parse_svg_document(payload: bytes) -> SvgDocument`.
- `SvgDocument` exposes `view_box`, `geometry: tuple[SvgGeometry, ...]`, `texts: tuple[SvgText, ...]`, `groups: tuple[SvgGroup, ...]`, and deterministic `issues: tuple[SvgIssue, ...]`.
- `SvgGeometry` exposes stable `ref`, `kind`, `group_ref`, `bounds`, sampled `points`, `closed`, semantic/source/target/flow attributes, and whether the shape is decorative connector geometry.
- `SvgText` exposes `ref`, `group_ref`, normalized `text`, `anchor`, `bounds`, and `font_size`; `SvgGroup` exposes `ref`, `symbol_hint`, `label`, and member geometry refs.

- [ ] Write tests for UTF-8/UTF-16, namespace handling, missing viewBox fallback to width/height, all affine transform forms, and `matrix/translate/rotate/scale/skewX/skewY` composition order.
- [ ] Add path fixtures covering relative commands, cubic/quadratic/arc sampling and a transformed open path; assert hand-computed endpoints and bounds within `1e-6`.
- [ ] Add `<text>/<tspan>` fixtures with inherited inline font/anchor styles, plus local `<use>` expansion and a use-cycle negative. Assert definitions are not emitted as visible geometry.
- [ ] Add HTML error, malformed XML, DTD/ENTITY, invalid path/transform, external `<use>` and unsupported visible-element negatives. Invalid root/security failures raise `SvgImportError(code=...)`; unsupported local features become stable issues and never invented geometry.
- [ ] Run `PYTHONPATH=backend .venv/bin/python -m pytest backend/tests/test_svg_vector.py -q` and observe import/behavior RED.
- [ ] Implement the pure reader using `symbol_paths.sample_symbol_path` and `path_points`, then rerun the module and `test_symbol_paths.py`/`test_readback_verifier.py` GREEN.

### Task 2: Spatial clusters, text anchors and governed candidate filing

**Files:**
- Create: `backend/agentcad/m6_svg_adapter.py`
- Create: `backend/tests/test_m6_svg_adapter.py`
- Test: `backend/tests/test_m6_ingestion_contract.py`

**Interfaces:**
- Consumes: Task 1 `parse_svg_document` and observation models.
- Produces: `import_svg_source(service, svg_bytes, *, name="SVG source") -> Document` and `ingest_svg(service, source, svg_bytes, *, target_document_id) -> dict`.
- Produces: pure `derive_svg_candidates(document: SvgDocument, *, artifact, target_document_id: str, registry: SymbolRegistry) -> list[SemanticCandidate]` for focused tests.
- Source metadata includes `svg_sha256`, `imported_artifact=True`, parser/rules versions and canvas evidence. The target must be non-empty and distinct from the source.
- Candidate regions use canonical `build_source_region`; candidate IDs include rules, artifact, region, target, type, facts and producer. Extraction digest binds source SHA, registry fingerprint, rules and non-volatile candidate payloads.

- [ ] Build a hand-derived SVG with two closed clusters, a unique nearest `P001`/`T001` label, an equidistant label and an unknown shape. Assert deterministic cluster membership, exact text preservation, unique binding, tie ambiguity and no fuzzy class matching.
- [ ] Assert explicit `data-symbol-key` and exact group id/label matches against registry key/name/aliases are the only symbol-class routes; multiple matches and unknown classes become unresolved.
- [ ] Assert each unresolved candidate has evidence refs/geometry/text where available and cannot masquerade as a confirmable fact.
- [ ] Write pin mismatch, distinct-target, empty-target, idempotent re-ingestion and atomic filing failure tests. Before human decisions the target remains revision 0 and empty; all candidates are `proposed`.
- [ ] Run focused tests and observe RED, then implement clustering (touch + containment only), quantized unique-nearest tag binding, candidate construction and one-batch filing.
- [ ] Rerun focused tests plus `test_m6_source_adapter.py`, `test_m6_ingestion_contract.py` and `test_m6_dexpi_adapter.py` GREEN.

### Task 3: Connector endpoint tracing and full M6 apply/revert

**Files:**
- Modify: `backend/agentcad/m6_svg_adapter.py`
- Test: `backend/tests/test_m6_svg_adapter.py`

**Interfaces:**
- Connector observations come from Task 1; candidate construction and filing come from Task 2.
- Native SVG `data-source-element-id`, `data-target-element-id` and `data-flow-direction` are explicit evidence. `reverse` swaps the proposed endpoint roles; `none` never creates a relationship.
- Geometric endpoints must independently resolve to the declared clusters within a declared tolerance. Generic touching geometry without explicit direction yields unresolved evidence.

- [ ] Add a native two-symbol SVG (`centrifugal_pump` P-101 → `buffer_tank` V-101) and assert exactly two symbol-class candidates and one `connection_relationship(P-101, V-101)` candidate.
- [ ] Add reverse-flow, mismatched declared endpoint, equidistant endpoint, missing direction, decorative arrow/jump and multi-subpath negatives. None may create an unsupported directed relationship.
- [ ] Through the real FastAPI M6 routes, confirm/compile/apply both symbols and then the relationship. Assert target revision increments only through apply-v2, actual ports are `discharge → in`, and source revision/content stay fixed.
- [ ] Revert in dependency order, assert created objects disappear, audit chain verifies, and unresolved confirmation is rejected.
- [ ] Run the new integration tests and observe RED before implementing tracing; then run all M6 adapter/apply regressions GREEN.

### Task 4: Real Wikimedia recovery, evaluation and reviewed micro-labels

**Files:**
- Create: `scripts/eval_wikimedia_svg_ingestion.py`
- Create: `backend/tests/test_m6_svg_ingestion_eval.py`
- Create: `reports/m6-svg-ingestion-labels.json`
- Create: `reports/m6-svg-ingestion-eval.json`

**Interfaces:**
- CLI: `PYTHONPATH=backend .venv/bin/python scripts/eval_wikimedia_svg_ingestion.py [--corpus PATH] [--labels PATH] [--output PATH]`.
- The script never downloads or modifies corpus files and isolates each sample in a fresh temporary service/source/target.
- Report fields include per-file SHA/status/counts/unresolved reasons/digest, valid vs invalid totals, parse success rate, cluster/text-binding coverage, unresolved distribution, and reviewed precision with explicit denominators or `null/not_measured`.

- [ ] Write script tests with temporary SVG/HTML/malformed files. Assert one bad file does not abort the run, all targets stay r0, missing labels do not fabricate precision, and two runs are byte-identical.
- [ ] Back up the 31 locally observed HTML error files to `/tmp/e001-wikimedia-invalid-svg-backup-20261210`; fetch their recorded public `LICENSES.tsv` URLs sequentially with a descriptive User-Agent into temporary files. Validate an SVG root before atomic replacement; retain and report any unrecovered input instead of hiding it.
- [ ] Review `Pump with tank pid en.svg`: freeze its source SHA and minimal labels identifying the vessel/pump geometry anchors and `T001`/`P001` text bindings. Do not turn the two reviewed bindings into a corpus-wide claim.
- [ ] Run all discovered `*.svg` files, including non-P&ID and unrecoverable inputs, and write `reports/m6-svg-ingestion-eval.json`. Record actual recovery/valid counts rather than assuming 33 valid P&IDs.
- [ ] Run the evaluation twice and `cmp` the reports; run script and adapter tests GREEN.

### Task 5: Phase 4B acceptance and closeout

**Files:**
- Modify: `HANDOFF.md`
- Modify: `REUSE_AND_PITFALL_LOG.md`
- Modify if behavior documentation requires it: `docs/architecture.md`
- Modify outside the repository as required by project rules: `/Users/joe/ai/Astra/HANDOFF.md`, `/Users/joe/ai/Astra/踩坑日志.md`

- [ ] Run Ruff, complete backend pytest, quality harness, M5 development/72-case/scale and frozen corpus identity checks.
- [ ] Run frontend unit tests, production/E2E builds, isolated local/shared Playwright and secret/diff checks without touching the live database.
- [ ] Re-verify real M6 confirm → apply → revert and the reproducible Wikimedia report on the exact deliverable; confirm the live library still has 148 documents and integrity ok through read-only checks.
- [ ] Obtain one fresh-context whole-branch review. Close every Critical/Important with its own RED→GREEN regression and rerun the affected suites; record deferred minors explicitly.
- [ ] Update project and园区 handoff/pitfall records with actual evidence and remaining limits. Do not claim M6 Final Acceptance, calibrated corpus accuracy, formal engineering approval or deployment.
- [ ] Report the isolated worktree and uncommitted deliverable. Do not commit, push, deploy, delete the worktree or start Phase 4C without explicit Owner authorization.
