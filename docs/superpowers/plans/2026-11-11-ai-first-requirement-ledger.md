# AI-first Requirement Ledger Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete A2 by giving every natural-language drawing/edit requirement a deterministic, auditable ledger entry with explicit status, stable reason code and real object evidence, while preserving the existing governed write and layout chain.

**Architecture:** Build the ledger in Python from the planned objects, final `DiagramSpec` and optional base-spec diff; the model never emits it. Reuse `PlannedDiagram`, `split_clauses`, `replace_target`, attachment/port receipts and existing completeness gates. Carry the same entries through API responses, exact intent and session receipt, then render them in the existing NL panel without introducing another workflow or persistence schema.

**Tech Stack:** Python 3.12, Pydantic, FastAPI, pytest, React 19, TypeScript 7, Vite 8, Playwright.

**Spec:** `docs/tasks.md` (A2 and the existing P0 governance constraints in `PROJECT_CHARTER.md`)

## Global Constraints

- Preserve all current uncommitted Wave 1 changes and the eight existing remediation commits.
- The model never generates the ledger, object IDs, coordinates or repair authority. All entries are deterministic and derived from code-owned evidence.
- `partial` must never become `complete`; an unfulfilled/confirmation/rejected requirement cannot be silently omitted or reported as fulfilled.
- Do not add a database migration. Reuse response models, exact-intent payloads and the existing `nl_receipt` session metadata.
- Preserve existing reason codes where they already exist (`catalog_gap`, `instrument_attachment_ambiguity`, `port_ambiguity`, `attachment_host_has_dependents`); do not rewrite the planner grammar.
- No real provider calls, commits, merge, push, deploy or edits to other worktrees. Backend shell commands use `PYTHONPATH=backend`.
- Completing A2 does not complete A6, Wave 1 as a whole, Wave 2–4, M9 or the overall goal.

## Review Focus

- Enumeration and embedded declarations must produce one entry per actual requirement, not silently collapse into a single clause.
- Remove/replace/attachment/port cases must carry object evidence and must not become fulfilled merely because a response returned 200.
- A malformed ledger row must not be accepted by the API/UI as a trustworthy receipt.
- Exact-intent tampering must continue to fail; adding requirements must not bypass approval or alter engineering hashes accidentally.
- Partial responses must remain non-committable, and committed responses must contain only entries supported by real objects.

---

### Task 1: Canonical Ledger and Planner Integration

**Files:**
- Create: `backend/agentcad/m7_requirement_ledger.py`
- Modify: `backend/agentcad/m7_text_planner.py`
- Modify: `backend/agentcad/m7_text_edit.py`
- Test: `backend/tests/test_m7_requirement_ledger.py`
- Modify: `backend/tests/test_m7_text_planner.py`
- Modify: `backend/tests/test_m7_text_edit.py`

**Interfaces:**
- Produces `RequirementLedgerEntry(StrictModel)` with `requirement_id`, `source_requirement`, `kind`, `status`, `reason_code`, `object_ids`, `evidence`.
- Produces `with_requirement_ledger(planned, *, source: str, base_spec: DiagramSpec | None = None)`, returning the same `PlannedDiagram` with deterministic `requirements`.
- Produces `requirements_payload(entries)` and `with_port_ambiguities(entries, receipts)` for later surfaces.
- Adds `requirements: tuple[RequirementLedgerEntry, ...] = ()` to `PlannedDiagram` with a backward-compatible default.

- [ ] **Step 1: Write failing pure-ledger and planner tests**

Cover: fulfilled add/connect with real IDs; catalog gap; uncertain choice; unsupported connection removal; enumeration; duplicate tag; fulfilled/blocked/missing remove; fulfilled/refused replace; attachment ambiguity; port ambiguity; deterministic ID and payload order. Assert `partial` remains partial and no unfulfilled row is presented as fulfilled.

- [ ] **Step 2: Run the tests and verify RED**

Run `PYTHONPATH=backend python -m pytest -q backend/tests/test_m7_requirement_ledger.py backend/tests/test_m7_text_planner.py backend/tests/test_m7_text_edit.py`. Expected: the new module and fields do not exist.

- [ ] **Step 3: Implement deterministic derivation**

Create the entry model and builders. Derive add/connect evidence from final spec objects; derive remove/replace evidence from base/final spec comparison; use existing receipt reasons for catalog/attachment/port gaps. Generate stable IDs from source/kind/object identity, not random UUIDs. Integrate at the end of `plan()` and `plan_edit()` without changing candidate selection or layout.

- [ ] **Step 4: Run the focused suite**

Run the Step 2 command. Expected: all existing and new tests PASS; existing planner/surface behavior outside the new field is unchanged.

### Task 2: API, Intent and Session Receipt Parity

**Files:**
- Modify: `backend/agentcad/api_semantic_agent.py`
- Modify: `backend/tests/test_text_plan_surface.py`
- Modify: `backend/tests/test_text_edit_surface.py`
- Modify only if contract registration requires it: `backend/agentcad/m7_synthesis_contract.py`

**Interfaces:**
- Consumes `planned.requirements` and `requirements_payload` / `with_port_ambiguities` from Task 1.
- Adds `requirements: list[dict] = Field(default_factory=list)` to `TextPlanResult` for response compatibility.
- Carries the same list in `nl_receipt` and non-dry-run exact intent.

- [ ] **Step 1: Add failing surface assertions**

For draw/edit dry-run, prepare and commit, assert the response and persisted session receipt contain the same requirement IDs/statuses. For port-ambiguity refusal, assert a `needs_confirmation` entry with source and candidates. For committed results, assert every listed object exists in the committed document/spec. Verify no requirement field contains provider keys or raw secrets.

- [ ] **Step 2: Verify RED**

Run `PYTHONPATH=backend python -m pytest -q backend/tests/test_text_plan_surface.py backend/tests/test_text_edit_surface.py`. Expected: response/session/intent currently have no requirements field.

- [ ] **Step 3: Implement response, intent and receipt propagation**

Populate the field from the planned ledger in dry-run, prepare and committed responses; append structured port-ambiguity requirements when those refusals are generated. Do not change existing spec/materialization hash inputs except the intended exact-intent field, and do not rebuild planning during apply.

- [ ] **Step 4: Verify GREEN and exact-approval non-regression**

Run the Step 2 command plus the existing tamper/replay/missing-approval cases. Expected: all PASS; exact-intent approval still rejects any mutation.

### Task 3: Human-Readable Requirement Review

**Files:**
- Modify: `frontend/src/api.ts`
- Modify: `frontend/src/nlWrite.ts`
- Modify: `frontend/src/App.tsx`
- Modify: `frontend/src/styles.css`
- Test: `frontend/tests/nlWriteContract.test.ts`
- Modify: `frontend/e2e/nl-draw.spec.ts`
- Modify: `frontend/e2e/security.shared.spec.ts`

**Interfaces:**
- Adds `requirements` to `TextPlanResult` and typed `RequirementLedgerEntry` parsing/status labels in `nlWrite.ts`.
- Renders the same ledger in pending approval, preview/refusal and committed result surfaces.

- [ ] **Step 1: Add failing client and browser assertions**

Test row validation, status labels and counts. In the local committed/partial/ambiguity scenarios, assert source text, status and reason/object evidence are visible. In the shared real-browser scenario, assert fulfilled V-101/P-101 after draw and V-102 after edit, in addition to the existing SVG checks.

- [ ] **Step 2: Verify RED**

Run `npm test` and the targeted NL Playwright scenarios. Expected: the ledger is not currently rendered.

- [ ] **Step 3: Implement a compact ledger view**

Render a `<details class="nl-requirements">` with status counts and one row per requirement, using the same response/intent data. Do not introduce another state owner or client-side replanning. Keep current exact-approval, pending and error behavior unchanged.

- [ ] **Step 4: Verify GREEN**

Run `npm test`, `npm run build`, local NL E2E and the shared real-browser scenario. Expected: all PASS without real provider calls.

### Task 4: A2 Closeout Evidence

**Files:**
- Modify: `docs/tasks.md`
- Modify: `HANDOFF.md`

- [ ] **Step 1: Run complete verification**

Run full backend with `PYTHONPATH=backend`, ruff, frontend unit/build, full local and shared browser suites, and secrets checks. Record exact SHA, runtime paths and counts.

- [ ] **Step 2: Independent review**

Request one fresh read-only reviewer over the existing remediation history plus current uncommitted changes. Fix Critical/Important findings with failing tests and full regression; do not re-review repeatedly.

- [ ] **Step 3: Update only verified status**

Mark A2 complete only if the model, planner/edit, API, intent/receipt, UI and browser evidence all pass. Keep A6 and all later work pending. Update HANDOFF with actual remaining work and the uncommitted delivery inventory. Do not mark the overall AI-first goal complete.

## Assumptions

- A2 covers the current text-plan/text-edit workflow and its receipts; it does not create a second planner, project-wide graph or generic requirement-management service.
- Existing legacy responses that omit `requirements` remain parseable, but new NL responses must carry the field.
- No production schema migration or new provider dependency is needed for this slice.
