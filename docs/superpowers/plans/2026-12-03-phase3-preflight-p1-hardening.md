# Phase 3 Preflight P1 Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the four reviewed P1 defects in one independent hardening commit before Phase 3.

**Architecture:** Preserve the existing M6 governance chain, layout pipeline and read-only pagination API. Fix extraction at the XML tree/index boundary, keep layout changes local to the existing post-processing/routing steps, and prove every behavior with a regression that fails on `main` first.

**Tech Stack:** Python 3.11+, stdlib `xml.etree.ElementTree`, Pydantic, pytest, Ruff, existing SVG/PDF/DXF exporters.

**Spec:** `docs/superpowers/plans/2026-11-29-e001-governance-and-cad-harness-master-plan.md` and the Owner's 2026-12-03 four-item P1 request.

## Global Constraints

- One independent hardening commit, pushed to `origin/main`, followed by CI 4/4 before Phase 3.
- Every production behavior change has a RED→GREEN regression observed in that order.
- All candidates remain `proposed`; DEXPI evaluation targets stay at revision 0 with no elements.
- No database migration, no new engineering write path, no change to formal approval authority.
- The live `data/pid-agent.db` remains at 148 documents and `integrity_check=ok`; tests use temporary SQLite files.
- Do not copy openpidl/LGPL source; only public sample XML is inspected.

## Review Focus

- Duplicate or missing XML IDs: deterministic tree paths must keep region identities distinct.
- Shape catalogue definitions: never ingest them as placed engineering objects.
- Main equipment with mixed process/relief or process/utility edges: only explicit symbol matches or all-matching media may move it.
- Zone ticks: no segment may enter the inner drawing rectangle or title block.
- Connection-only density: page count must be at least two, bounded by node count, with reciprocal OPC pairs.

---

### Task 1: Recursive DEXPI extraction and safe verification

**Files:**
- Modify: `backend/agentcad/m6_dexpi_adapter.py`
- Modify: `backend/agentcad/dexpi_mapping.py`
- Modify: `backend/agentcad/dexpi_export.py`
- Test: `backend/tests/test_m6_dexpi_adapter.py`
- Test: `backend/tests/test_dexpi_export.py`

**Interfaces:**
- Consumes: `parse_dexpi_xml(xml_bytes: bytes) -> ET.Element` and `DexpiImportError(code=...)`.
- Produces: recursive placed-object extraction, deterministic path fallback IDs, nested segment export with standard `Connection FromID/ToID`, and typed verification failures.

- [ ] Add nested system/segment/component/equipment/nozzle fixtures; assert real `FromID/ToID` connections resolve and path-fallback regions are unique.
- [ ] Run the new tests on unfixed code and record expected failures.
- [ ] Traverse non-`ShapeCatalogue` subtrees, build a complete ID index, and use deterministic tree paths when IDs are absent.
- [ ] Add only unambiguous reverse mappings, including `PositiveDisplacementPump`, `SwingCheckValve`, and `SpringLoadedAngleGlobeSafetyValve`; retain unresolved Tank/Vessel/ProcessColumn behavior.
- [ ] Nest exported segments under their owning systems, emit standard endpoint connections, and make `verify_dexpi_xml` call `parse_dexpi_xml` and raise `DexpiImportError` instead of assertions.
- [ ] Run both DEXPI test modules and confirm GREEN.
- [ ] Run `scripts/eval_dexpi_roundtrip.py` twice; require byte-identical `reports/dexpi-roundtrip-eval.json`, nine samples, and target r0.

### Task 2: Border-only engineering zone ticks

**Files:**
- Modify: `backend/agentcad/engineering_sheet_composer.py`
- Test: `backend/tests/test_engineering_sheet_composer.py`

**Interfaces:**
- Consumes: `engineering_frame(paper_size, *, drawing_name, title_block=None) -> list[Operation]`.
- Produces: A–D ticks in top/bottom border bands and 1–6 ticks in left/right border bands only.

- [ ] Add a regression that inspects every `zone_line_*` segment and rejects intersection with the inner drawing rectangle.
- [ ] Run it and confirm the existing full-height/full-width lines fail.
- [ ] Replace crossing lines with short ticks confined between outer=12 and inner=28; retain labels and title block behavior.
- [ ] Run the sheet composer tests and confirm GREEN.

### Task 3: Conservative bands, port alignment and local corridor slots

**Files:**
- Modify: `backend/agentcad/layout_bands.py`
- Modify: `backend/agentcad/auto_layout_geometry.py`
- Test: `backend/tests/test_layout_bands.py`

**Interfaces:**
- Consumes: existing `SemanticLayoutPlan`, `_align_horizontal_endpoint_ports`, and `_first_clear_route(..., corridor_index=...)`.
- Produces: conservative relief/utility membership, horizontal utility stacking, and a `top_corridor_slot` counter incremented only for eligible corridor edges.

- [ ] Add mixed-media vessel and heat-exchanger regressions proving main-spine positions and port-center alignment remain unchanged while the actual relief/utility device moves.
- [ ] Add a routing regression with preceding ordinary edges proving the first actual corridor uses slot 0 and the next uses slot 1.
- [ ] Run the new tests and confirm each fails for its named defect.
- [ ] Restrict medium-based membership to nodes whose complete incident process-edge set matches that band; remove main-row top-edge flattening; lay utility nodes out horizontally below the spine.
- [ ] Replace global `connection_index` corridor numbering with local `top_corridor_slot` numbering.
- [ ] Run layout band, materialization, layout identity and routing regressions; confirm GREEN.

### Task 4: Connection-density pagination

**Files:**
- Modify: `backend/agentcad/sheet_pagination.py`
- Test: `backend/tests/test_sheet_pagination.py`

**Interfaces:**
- Consumes: `plan_sheet_pagination(plan, *, max_nodes=24, max_connections=32) -> SheetPagination`.
- Produces: `page_count = min(len(ordered), max(2, ceil(nodes/max_nodes), ceil(connections/max_connections)))` whenever dense.

- [ ] Add a node-count-compliant, connection-only over-density fixture; assert at least two non-empty sheets and symmetric OUT/IN pairs.
- [ ] Run it and confirm the one-page result fails.
- [ ] Implement the bounded page-count formula without changing split ordering or OPC identity rules.
- [ ] Run pagination tests and confirm GREEN.

### Task 5: Independent review and full hardening gate

- [ ] Run Ruff, full backend pytest, offline quality harness and M5 deterministic gates.
- [ ] Run frontend unit tests, production build, E2E build, isolated local/shared Playwright and secret scan.
- [ ] Recheck live document count/integrity and remove only artifacts created by this run that are not deliverables.
- [ ] Obtain an independent reviewer pass; close all Critical/Important findings with RED→GREEN tests.
- [ ] Commit the complete hardening change once, push `origin/main`, and watch all four GitHub Actions jobs to success.
