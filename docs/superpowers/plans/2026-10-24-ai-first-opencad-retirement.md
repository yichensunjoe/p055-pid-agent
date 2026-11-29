# AI-first OpenCAD Retirement Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Remove OpenCAD from the product's default UI and primary acceptance path while retaining its optional adapter code, and align the product documents with the approved AI-first ultimate task table.

**Architecture:** Keep `DocumentService`, the semantic IR, transactions, and SVG `EditorCanvas` as the only default product path. Disconnect OpenCAD only at the `App.tsx` composition boundary, delete obsolete UI-only acceptance, and retain pure adapter tests in an explicitly optional test suite. Do not add a feature flag or a second demo route.

**Tech Stack:** React 19, TypeScript 7, Vite 8, Node test runner, Playwright 1.61, Python/FastAPI regression suite, Markdown product contracts.

**Spec:** `docs/tasks.md`

## Global Constraints

- SVG `EditorCanvas` is the only default main canvas; the right dock contains 7 tabs after removal.
- Do not delete `frontend/src/opencad/` or make it a second source of engineering truth.
- Stop OpenCAD manual-editing parity and P6d-style expansion; do not add replacement entry points or feature flags.
- Preserve unrelated uncommitted changes in `HANDOFF.md` and `REUSE_AND_PITFALL_LOG.md`; do not commit, push, deploy, or dispatch remote workflows.
- Run backend tests, ruff, frontend unit/build, real-browser E2E, and visual acceptance. Do not regenerate screenshots merely to make tests green.
- Existing visual baselines predate the OpenCAD tab; first assert them after removal. Update only a reviewed, intentional residual difference.

## Review Focus

- A removed tab must not leave `canvasEngine`, `RightPanel`, or click-handler references that break TypeScript.
- OpenCAD UI specs must not remain discoverable by the main Playwright `testDir` and fail on an入口 that no longer exists.
- Pure OpenCAD adapter tests must remain runnable without being picked up by the main `tests/*.test.ts` glob.
- The right-dock guard must assert 7 tabs, absence of OpenCAD, and a visible SVG canvas; the pre-change run must fail.
- Production build must no longer include the OpenCAD React dependency or emit an `ocx_core` chunk; TypeScript still checks retained source under `src`.
- Product docs must not continue to describe manual CAD editing or direct model-owned coordinates as the primary direction.

---

### Task 1: Align Product Direction Documents

**Files:**
- Modify: `docs/product-vision.md`
- Modify: `docs/architecture.md`
- Modify: `docs/tasks.md` only if verification finds a mismatch
- Test: documentation review plus `Grep` for stale primary-path wording

**Interfaces:**
- Consumes: the approved north star, four tracks, stop list, and execution waves in `docs/tasks.md`.
- Produces: product and architecture documents that point future implementation at AI-owned semantics, deterministic geometry, review-centered UI, and one document transaction path.

- [x] **Step 1: Rewrite the product positioning and priorities**

Make AI generation, automatic validation/repair, and human review the three core workflows. Keep manual editing as a correction/review capability, not the first core workflow or first recent priority. Link `docs/tasks.md` as the execution master table.

- [x] **Step 2: Correct the planner architecture**

Replace the statement that the LLM's only output is a low-level `TransactionRequest` with the current boundary: complex drawing uses `DiagramSpec`/semantic operations; deterministic compilation/layout produces controlled transactions; legacy low-level transaction clients remain governed compatibility paths. Name SVG as the default review canvas and optional CAD adapters as non-authoritative projections.

- [x] **Step 3: Check consistency**

Search the three documents for `人工自由绘图`, `OpenCAD`, `TransactionRequest`, and absolute-coordinate ownership. Expected: no wording makes a second canvas or model-owned geometry the primary route.

### Task 2: Pin and Remove the OpenCAD Main-UI Path

**Files:**
- Modify: `frontend/e2e/engineering-graph.spec.ts:63-89`
- Modify: `frontend/src/App.tsx:42-43,138,196-198,819-828,1236-1250,1253-1271`
- Test: `frontend/e2e/engineering-graph.spec.ts`

**Interfaces:**
- Consumes: existing `EditorCanvas` props and `editor-canvas-shell` test id.
- Produces: unconditional `<EditorCanvas … />` rendering and a `RightPanel` union without `"opencad"`.

- [x] **Step 1: Strengthen the failing browser guard**

Keep `await expect(tabs).toHaveCount(7)` and add assertions that the exact `OpenCAD` tab count is 0, `editor-canvas-shell` is visible, and `ocx-pro-shell` count is 0 after `openDocument`.

- [x] **Step 2: Run the guard before implementation**

Run: `npm run build:e2e && PID_AGENT_E2E_API_PORT=8013 PID_AGENT_E2E_PREVIEW_PORT=4182 npx playwright test e2e/engineering-graph.spec.ts -g "right dock"`
Expected before implementation: FAIL; the baseline has 8 tabs and exposes OpenCAD.

- [x] **Step 3: Disconnect the composition root**

Remove the two OpenCAD imports, `canvasEngine` state, `"opencad"` from `RightPanel` and `tabs`, the tab click branch, the `OcxCanvasPanel` section, and the canvas ternary. Render the existing `EditorCanvas` with its current props unchanged.

- [x] **Step 4: Run the guard after implementation**

Run the command in Step 2. Expected: PASS with 7 single-row tabs, no OpenCAD, and visible SVG canvas.

### Task 3: Move OpenCAD Acceptance Out of the Primary Path

**Files:**
- Delete: `frontend/e2e/opencad-canvas.spec.ts`
- Delete: `frontend/e2e/opencad-production.spec.ts`
- Delete: `frontend/e2e/opencad-undo-rebuild.spec.ts`
- Delete: `frontend/e2e/opencad-viewport.spec.ts`
- Delete: `frontend/playwright.opencad.config.ts`
- Move: `frontend/tests/opencad_document_projection.test.ts` → `frontend/tests/opencad/opencad_document_projection.test.ts`
- Move: `frontend/tests/opencad_symbol_to_block.test.ts` → `frontend/tests/opencad/opencad_symbol_to_block.test.ts`
- Modify: `frontend/package.json`
- Modify: `frontend/src/opencad/README.md`

**Interfaces:**
- Consumes: Node's non-recursive `tests/*.test.ts` glob and Playwright's `testDir: "./e2e"`.
- Produces: `npm run test:opencad` = `node --experimental-strip-types --test tests/opencad/*.test.ts`; no OpenCAD UI specs in the primary suite.

- [x] **Step 1: Remove obsolete UI-only acceptance**

Delete the four specs and their dedicated config because they test the removed panel/formal-canvas entry points. Do not archive tests that can only fail against an intentionally unreachable UI.

- [x] **Step 2: Preserve pure adapter coverage as optional**

Move the two pure unit files into `tests/opencad/`, fix only their relative imports from `../src/…` to `../../src/…`, and add the exact `test:opencad` script above. Do not add OpenCAD E2E scripts.

- [x] **Step 3: Rewrite the adapter README**

Describe the directory as retained optional CAD projection code with no default UI or primary acceptance role. Keep the document/revision/transaction boundary and port-ownership red line; remove P6c usage instructions, historical acceptance claims as current behavior, and the P6d manual-alignment backlog. State the two benchmark-based re-entry criteria from `docs/tasks.md`.

- [x] **Step 4: Verify primary and optional discovery**

Run `npm test`, `npm run test:opencad`, and `npx playwright test --list`. Expected: 161 primary unit tests pass without OpenCAD cases; the optional adapter suite passes 24 tests, preserving the 185-test baseline in total; listed browser tests contain no `opencad-*.spec.ts`.

### Task 4: Verify the Deliverable and Close Out

**Files:**
- Modify only if a reviewed visual change requires it: `frontend/e2e/visual.spec.ts-snapshots/*-darwin.png`
- Modify: `HANDOFF.md`
- Modify: `REUSE_AND_PITFALL_LOG.md`
- Modify as required by project rules: `/Users/joe/ai/Astra/HANDOFF.md`, `/Users/joe/ai/Astra/踩坑日志.md`

**Interfaces:**
- Consumes: all changes from Tasks 1–3.
- Produces: verified AI-first direction convergence with current handoff state and explicit evidence for anything not verified.

- [x] **Step 1: Build and check bundle boundaries**

Run `npm run build`. Expected: PASS; retained OpenCAD source still type-checks, but Vite emits no `ocx_core-*.js` chunk because the composition root no longer imports it.

- [x] **Step 2: Run visual acceptance before considering baseline changes**

Run `npm run build:e2e && PID_AGENT_E2E_API_PORT=8013 PID_AGENT_E2E_PREVIEW_PORT=4182 npx playwright test e2e/visual.spec.ts`.
Expected: existing pre-OpenCAD baselines PASS. If there is a reviewed intentional residual UI difference, regenerate only darwin images, inspect them with `ReadMediaFile`, and reassert; do not alter Linux images on macOS or dispatch a remote workflow.

- [x] **Step 3: Run full project verification**

Run `PYTHONPYCACHEPREFIX=/tmp/e001-ai-first-pycache python -m pytest -q`, `ruff check backend`, `npm test`, `npm run test:opencad`, `npm run build`, and `npm run test:e2e` with isolated ports. Expected: all PASS; main browser output has no OpenCAD scenarios.

- [x] **Step 4: Review the final diff and record handoff**

Confirm only intended files changed and the prior HANDOFF/REUSE edits remain. Record completed work, exact verification, any unverified Linux/remote evidence, and the next P0 task A0 from `docs/tasks.md`; append reusable lessons without secrets. Do not commit.
