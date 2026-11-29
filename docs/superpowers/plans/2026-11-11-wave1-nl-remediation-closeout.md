# Wave 1 NL Remediation Closeout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Close the verified NL governance and browser-lifecycle gaps in the existing `m7-nl-remediation` worktree without redoing the eight existing backend commits or claiming the separate A2 requirement-ledger milestone.

**Architecture:** Add an opt-in `terminal_on_refusal` policy to one-shot NL sessions, preserving generic Harness behavior for every other session. Return an explicit structured committed result for postcommit reconciliation failures, then make the browser synchronize the actual revision, reject stale approvals safely, and re-check document identity after every await. Prove the real backend + real browser + local mock-provider chain end to end.

**Tech Stack:** Python 3.12, FastAPI, Pydantic, SQLite, pytest, React 19, TypeScript 7, Vite 8, Node test runner, Playwright.

**Spec:** `/Users/joe/ai/Astra/引擎区/E001-流程图引擎/docs/tasks.md` (Wave 1 A0–A5; A2 is deliberately outside this closeout)

## Global Constraints

- Preserve all existing uncommitted frontend work and the eight existing backend commits; do not recreate the fixes in the old `m7-semantic-first-synthesis` worktree.
- Do not change generic Harness rejection semantics unless `session.metadata["terminal_on_refusal"] is True`; existing multi-call sessions must retain current behavior.
- A postcommit reconciliation failure means the engineering revision **did commit**. Never report it as an unwritten failure or invite an approval replay.
- A2's per-requirement `fulfilled / undelivered / needs_confirmation / rejected` ledger and A6 remain separate; this plan must not mark A2 or all of Wave 1 complete.
- No real provider calls. Browser tests use only local route interception or `e2e/mock-provider.mjs` on `127.0.0.1:8999`.
- All backend shell commands run from this worktree with `PYTHONPATH=backend`; record `sys.executable` and both `agentcad.__file__` and `agentcad.runtime.__file__` to prevent stale editable-install evidence.
- Do not commit, merge, rebase, push, deploy, or modify the other worktrees. Preserve `.learnings/` and all pre-existing dirty files.

## Review Focus

- A human rejection and an exact-intent/replay refusal must close a one-shot NL session, while an ordinary Harness session keeps its existing lifecycle.
- A structured postcommit response must carry `committed=true`, the actual revision, session/approval identity and reconciliation problems; no second write may occur.
- A rejection network failure must keep the pending handle for retry rather than silently losing it.
- Delayed `getDocument`/`listDocuments` responses must never overwrite a document the user switched to afterward.
- The shared browser test must drive actual HTTP and canvas updates, not intercept the NL write endpoints or assert only API responses.

---

### Task 1: Terminal One-Shot NL Governance

**Files:**
- Modify: `backend/agentcad/runtime/harness.py:184-215,327-359,380-450,615-685`
- Modify: `backend/agentcad/api_semantic_agent.py:1204-1225,1400-1421`
- Test: `backend/tests/test_text_plan_surface.py`
- Test: `backend/tests/test_text_edit_surface.py`

**Interfaces:**
- Consumes: existing `AgentHarnessRuntime.transit_session`, NL `202 prepare -> resolve -> exact apply` flow.
- Produces: `session.metadata["terminal_on_refusal"] = True` on NL plan/edit sessions; rejected human decisions become `cancelled`, authorization refusals become `failed`, with current document revision preserved as `end_revision`.

- [x] **Step 1: Add failing backend lifecycle assertions**

Add a draw prepare + `approved=false` test asserting `approval.status == "rejected"`, `session.status == "cancelled"`, no revision/semantic source and no apply request. Strengthen the existing draw/edit tampered-intent tests to assert `session.status == "failed"` and current `end_revision`. Add one ordinary-session control proving rejection without the opt-in does not close that session.

- [x] **Step 2: Run the lifecycle tests and verify RED**

Run: `PYTHONPATH=backend python -m pytest -q backend/tests/test_text_plan_surface.py backend/tests/test_text_edit_surface.py -k "rejection or tampered_exact_intent"`
Expected: FAIL because the approval is rejected while the session remains active.

- [x] **Step 3: Implement the opt-in terminal policy**

Set `terminal_on_refusal=True` only in the NL plan/edit session metadata. In the runtime, after recording a human rejection or authorization refusal, transition only opted-in active sessions to `cancelled` or `failed` respectively, using the adapter's current document revision. Keep the default behavior unchanged and do not add a second rejection audit/tool call.

- [x] **Step 4: Run the lifecycle tests and verify GREEN**

Run the Step 2 command plus `backend/tests/test_harness_permissions.py`. Expected: all PASS; no changes to revision/history/audit semantics beyond the terminal transition.

### Task 2: Structured Postcommit Fact and Browser Recovery

**Files:**
- Modify: `backend/agentcad/api_semantic_agent.py:450-540`
- Test: `backend/tests/test_text_plan_surface.py`
- Modify: `frontend/src/nlWrite.ts`
- Test: `frontend/tests/nlWriteContract.test.ts`
- Modify: `frontend/src/App.tsx:555-754`
- Test: `frontend/e2e/nl-draw.spec.ts`

**Interfaces:**
- Consumes: `PostCommitReconciliationError.result` and its `problems`.
- Produces: HTTP 409 detail `{code:"postcommit_reconciliation_failed", committed:true, document_id, revision, session_id, approval_id, approval_required:false, spec_digest, canonical_layout_digest, materialization_digest, reconciliation_problems, retryable:false}`.
- Produces: `readCommittedNlFailure(detail: unknown)` in `nlWrite.ts`, returning the committed revision/message/problems only for that exact shape.

- [x] **Step 1: Add failing backend and pure-client contract tests**

Inject failure only in the post-write reconciliation call and assert the 409 detail and committed session closure above. Add Node tests accepting the exact committed failure and rejecting uncommitted/ordinary errors.

- [x] **Step 2: Verify the new tests are RED**

Run the targeted backend test and `npm test -- tests/nlWriteContract.test.ts`. Expected: backend 409 is currently an unstructured string and the pure helper does not exist.

- [x] **Step 3: Implement the structured response and browser recovery**

Catch `PostCommitReconciliationError` before generic materialization errors. In both NL catch paths, when `readCommittedNlFailure` matches, clear the consumed approval handle, refresh the actual document and NL source, and show that revision `rN` committed but reconciliation failed; never replay the approval. Return early before ordinary error handling.

- [x] **Step 4: Add a failing browser scenario, then verify GREEN**

In `nl-draw.spec.ts`, mock a 409 committed postcommit response after approval and assert canvas/source synchronize to the returned revision, the pending card disappears, and the message says committed. Run the targeted backend test, Node contract test and `npm run test:e2e -- e2e/nl-draw.spec.ts`. Expected: all PASS with only one apply request.

### Task 3: Pending-Rejection and Document-Race Lifecycle

**Files:**
- Modify: `frontend/src/App.tsx:387-399,555-567,669-754`
- Test: `frontend/e2e/nl-draw.spec.ts`

**Interfaces:**
- Consumes: `NlPendingWrite`, `api.resolveToolApproval`, and Task 2's guarded refresh.
- Produces: `syncCanvasAfterNlCommit(documentId): Promise<boolean>` that re-reads the active document id after both awaits and writes state only when it still matches.
- Produces: one rejection helper with an in-flight approval-id guard; rejection failure keeps `nlPending` for retry, success clears it, and `tool_approval_already_resolved` is treated as already terminal.

- [x] **Step 1: Add three failing browser regressions**

Add scenarios for: rejection 500 followed by a successful retry; switching documents while an approval is pending sends `approved=false` and clears the stale card; delayed commit document/list reads cannot replace a document selected afterward. Keep real user interactions and assertions on `approved=false`, current document id, revision and visible card.

- [x] **Step 2: Run the new scenarios and verify RED**

Run: `npm run test:e2e -- e2e/nl-draw.spec.ts`. Expected: the current `finally` drops the failed rejection, document switching silently discards it, and late reads can overwrite the active document.

- [x] **Step 3: Implement the minimal lifecycle fixes**

Guard state writes by current document id, centralize pending rejection without duplicate requests, and call it for both manual rejection and stale-document/revision abandonment. Keep confirmation disabled while the document identity/revision mismatches. Do not clear the handle on rejection transport failure.

- [x] **Step 4: Run all NL browser and frontend tests**

Run `npm run test:e2e -- e2e/nl-draw.spec.ts` and `npm test`. Expected: all existing and new tests PASS without changing the exact-intent apply flow.

### Task 4: Real-Browser Chain and A0 Evidence

**Files:**
- Modify: `frontend/e2e/security.shared.spec.ts`
- Modify only if ambient-key isolation is still missing: `frontend/playwright.config.ts`, `frontend/playwright.shared.config.ts`, `frontend/e2e/dxf-export.spec.ts`
- Modify: `docs/tasks.md` (port the canonical AI-first table from the old worktree and mark only evidence-backed rows)
- Modify: `HANDOFF.md`

**Interfaces:**
- Consumes: the real shared backend, local mock provider, and Tasks 1–3.
- Produces: a non-intercepted shared browser scenario proving draw approval, edit approval, undo/redo and current semantic source; A0 runtime provenance and full-suite evidence.

- [x] **Step 1: Add the real shared-browser scenario**

Using the existing shared token and mock provider, open the actual UI, configure `127.0.0.1:8999`, then drive the known-good draw sentence and the known-good edit sentence `再添加一个缓冲罐 V-102，把 V-102 接到 V-101`. Assert 202 pending cards, explicit human confirmation, canvas revisions, semantic source, and undo/redo against both UI and the real document API. Do not route/intercept NL write endpoints.

- [x] **Step 2: Verify the new scenario is meaningful before fixes**

Run `npx playwright test --config playwright.shared.config.ts -g "real browser NL"`. Expected: it must fail if the browser path is broken or missing; if it passes immediately, review carefully to ensure no NL route interception and all assertions execute. Any failure is diagnosed at its actual layer rather than weakening the scenario.

- [x] **Step 3: Isolate ambient provider configuration and run focused verification**

Ensure the local Playwright backend cannot inherit `TYPESAFE_API_KEY`, and any direct DXF request uses shared `API_ROOT`. Run the new shared scenario, existing shared governed NL API chain, and all local NL browser tests with isolated ports. Expected: PASS without a real provider.

- [x] **Step 4: Capture A0 provenance and full regression**

Run `PYTHONPATH=backend python -m pytest -q`, `ruff check backend`, `npm test`, `npm run build`, local full E2E, shared full E2E and `npm run test:e2e:secrets`. Record exact SHA, Python executable, runtime module paths, counts and unverified platform gaps. Update only A0/A1/A3/A4/A5 rows whose evidence is complete; A2 remains `待办`.

- [x] **Step 5: Independent review and closeout**

Request one fresh read-only reviewer over the eight existing commits plus uncommitted changes. Fix any Critical/Important findings with RED→GREEN evidence. Update HANDOFF with the actual final state and leave the worktree/branch uncommitted for the Owner.

## Assumptions

- The `m7-nl-remediation` worktree is the active continuation point; the older Wave 0 worktree is only the source of the canonical AI-first task table.
- Existing commits are treated as implementation history, not as fresh test evidence; their behaviors must pass the new full suite.
- This is one coherent closeout slice, not a promise to finish A2, A6, Wave 2, Linux/remote CI or deployment in the same turn.
