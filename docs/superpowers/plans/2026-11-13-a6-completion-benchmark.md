# A6 Completion Benchmark Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the frozen DI-1 S1–S6 corpus into a reproducible AI-first completion baseline that reports requirement coverage, false-complete results, silent omissions, first-pass success, deterministic repair success and manual correction count without treating HTTP 200 as success.

**Architecture:** Reuse the frozen corpus, current text-plan/text-edit API and the existing baseline runner's real HTTP/server helpers. Add a pure metric projector for testable scoring, then a thin runner that uses the existing local System One mock and a governed drafting repair probe. Historical DI-1 reports and the frozen corpus bytes remain unchanged.

**Tech Stack:** Python 3.12 standard library, existing FastAPI/uvicorn backend, pytest, Node.js local mock provider.

**Spec:** `docs/tasks.md` A6 and `PROJECT_CHARTER.md` §55D; frozen inputs are `backend/tests/di1_corpus/corpus.json` and its pinned SHA-256.

## Global Constraints

- Work only in the existing `m7-nl-remediation` worktree; no commit, merge, rebase, push, deploy or real provider call.
- Do not change `backend/tests/di1_corpus/corpus.json` or historical `reports/di1-*` evidence.
- All backend commands use `PYTHONPATH=backend`; all benchmark data uses fresh scratch databases and local loopback servers.
- Requirement coverage means every frozen expected tag/connection is either present in the final semantic readback or explicitly named by a non-fulfilled requirement receipt; unaccounted missing units are silent omissions.
- `false-complete` means a committed complete result contradicts final semantic evidence, or a complete response contains an unfulfilled requirement.
- First-pass success is evaluated only for one-step scenarios, using committed outcome + semantic match + passing drawing quality. Multi-step scenarios are `not_applicable`, not automatic successes.
- Repair success covers only the declared deterministic annotation-overlap repair probe; it must not be presented as general engineering repair coverage.
- Human review stays `PENDING_OWNER`; the automated benchmark performs zero manual corrections.

## Review Focus

- A missing expected tag/connection with no non-fulfilled receipt must increment silent omissions — Task 1 negative fixture.
- A complete response containing `undelivered`, `needs_confirmation` or `rejected` must increment false-complete even when HTTP committed — Task 1 negative fixture.
- A refused scenario may have full requirement coverage but cannot count as first-pass success — Task 1 refused fixture.
- A multi-step scenario or absent repair probe must be excluded from its denominator — Task 1 denominator fixture.
- The runner must bind TypeSafe to loopback and the frozen corpus hash, never an ambient real provider — Task 3 runtime evidence and frozen-corpus assertion.

---

### Task 1: Pure Completion Metrics

**Files:**
- Create: `backend/agentcad/a6_completion.py`
- Test: `backend/tests/test_a6_completion.py`

**Interfaces:**
- Consumes frozen `scenario` dictionaries and runner `entry` dictionaries containing `steps`, `semantic_check`, optional `repair` and `manual_correction_count`.
- Produces `scenario_completion(scenario: dict, entry: dict) -> dict` and `summarize_completion(entries: list[dict]) -> dict`; entries carry `scenario` plus the evaluated scenario data.

- [ ] **Step 1: Write failing metric tests**

Cover full/partial requirement coverage, false-complete despite committed status, silent omission, refused-not-success, multi-step exclusion, repair denominator and zero manual corrections. Include literal expected counts and ratios rather than recomputing them through production helpers.

- [ ] **Step 2: Verify RED**

Run `PYTHONPATH=backend python -m pytest -q backend/tests/test_a6_completion.py`. Expected: the module does not exist.

- [ ] **Step 3: Implement the pure projector**

Use only standard-library arithmetic and explicit `None`/`not_evaluated` values for missing evidence. Read final committed semantic evidence and non-fulfilled requirement source text; do not infer success from HTTP status alone.

- [ ] **Step 4: Verify GREEN**

Run the Step 2 command. Expected: all metric tests pass, including empty denominators.

### Task 2: Evidence Capture and Local Provider Isolation

**Files:**
- Modify: `reports/di1_baseline_runner.py` (`_start_server`, `_summarize`)
- Modify: `frontend/e2e/mock-provider.mjs`
- Test: `backend/tests/test_a6_completion.py`

**Interfaces:**
- `_start_server(port: int, scratch: Path, environment: dict[str, str] | None = None)` preserves current defaults and applies explicit environment overrides.
- `_summarize(...)` additionally preserves each response's `requirements` list for both success and structured error bodies.
- The mock accepts `PID_AGENT_MOCK_PROVIDER_PORT`, defaulting to the existing `8999`.

- [ ] **Step 1: Add failing contract fixtures**

Test that requirement entries survive success and structured-error projection, and that explicit server environment replaces ambient provider settings without exposing credentials.

- [ ] **Step 2: Verify RED**

Run `PYTHONPATH=backend python -m pytest -q backend/tests/test_a6_completion.py`. Expected: current helpers omit requirements or lack the override argument.

- [ ] **Step 3: Implement minimal capture/override changes**

Keep the old runner's default behavior and existing report fields unchanged; add only the fields/parameters above. The mock's default port remains byte-compatible with current E2E usage.

- [ ] **Step 4: Verify GREEN and isolation**

Run the focused tests plus `cd frontend && npm run test:e2e:secrets`. Expected: all pass and no credential artifacts are found.

### Task 3: Reproducible A6 Runner and Repair Probe

**Files:**
- Create: `reports/a6_completion_benchmark.py`
- Create on execution: `reports/a6-completion-baseline.json`
- Test: `backend/tests/test_a6_completion.py`

**Interfaces:**
- Consumes Task 1 projectors and Task 2 helpers.
- Produces per-scenario records, replay comparison and aggregate metrics in `reports/a6-completion-baseline.json`.

- [ ] **Step 1: Add failing repair-probe tests**

Use two existing text annotations: move the second onto the first through a normal revision-checked transaction; require an actual `ANNOTATION_OVERLAP`, then run drafting with relayout/reroute/collision-disabled and apply its returned transaction. Success requires the injected overlap to disappear, no new error codes and no topology change. Missing text or absent preview is an explicit failure/not-evaluated result, never success.

- [ ] **Step 2: Verify RED**

Run the focused tests. Expected: the probe/module does not exist.

- [ ] **Step 3: Implement the runner**

Start the Node mock on an allocated loopback port, set `TYPESAFE_BASE_URL` to that server and a dummy E2E key, run S1–S6 twice on fresh backend processes, execute the repair probe once per eligible committed scenario, compare spec digests/outcomes, and write actual results plus code/corpus provenance.

- [ ] **Step 4: Run the real baseline**

Run `PYTHONPATH=backend python reports/a6_completion_benchmark.py`. Expected: exit 0; report binds the pinned corpus hash, local mock and actual counts; refused or failed cases remain visible.

### Task 4: A6 Closeout

**Files:**
- Modify: `docs/tasks.md`
- Modify: `HANDOFF.md`

- [ ] **Step 1: Run complete verification**

Run ruff, full backend pytest, frontend unit/build/secrets, full local browser and shared suites. Record exact counts and any still-pending human evaluation separately from machine metrics.

- [ ] **Step 2: Update only verified status**

Mark A6 complete only if the frozen report exists and contains all required metric families with real evidence. Later waves and the overall AI-first goal remain open. Do not commit or push.
