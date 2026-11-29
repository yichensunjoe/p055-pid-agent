import assert from "node:assert/strict";
import test from "node:test";

// The governed NL write contract (Task 6 backend, Task 7 client): a non-dry-run write
// prepares a 202 pending approval with an exact intent; the client may only proceed after
// an explicit human resolve and must re-send the exact returned intent verbatim. A refused
// port binding surfaces a structured port_ambiguity receipt both on the 200 dry-run path
// and on the 422 commit path.

class MemoryStorage {
  values = new Map<string, string>();

  getItem(key: string): string | null {
    return this.values.get(key) ?? null;
  }

  setItem(key: string, value: string): void {
    this.values.set(key, value);
  }

  removeItem(key: string): void {
    this.values.delete(key);
  }
}

Object.defineProperty(globalThis, "window", {
  configurable: true,
  value: { sessionStorage: new MemoryStorage(), localStorage: new MemoryStorage() },
});

const apiModule = await import("../src/api.ts");
const nlWrite = await import("../src/nlWrite.ts");
const { api, ApiError } = apiModule;
const {
  describePortAmbiguity,
  nlReceiptFacts,
  nlSourceFromCommit,
  portAmbiguityRecovery,
  readCommittedNlFailure,
  readPortAmbiguities,
  readRequirements,
  requirementStatusCounts,
  requirementStatusLabel,
} = nlWrite;

const INTENT = {
  schema: "m7-nl-write-intent/1",
  workflow: "nl-text-plan",
  expected_revision: 0,
  transaction: { expected_revision: 0, operations: [{ op: "clear_document" }], label: "NL 出图" },
  spec: { label: "s", entities: [], connections: [] },
  spec_digest: "ab".repeat(32),
  canonical_layout_digest: "cd".repeat(32),
  materialization_digest: "ef".repeat(32),
  layout_contract_version: "m7-layout/1",
  port_selector_contract_version: "",
};

const RECEIPT = {
  code: "port_ambiguity",
  reason: "missing_selector",
  source_requirement: "把 P-101 接到 V-101",
  role: "target",
  element_tag: "V-101",
  symbol_key: "cylinder_vessel",
  selector: null,
  candidates: [
    { port_id: "in", name: "进口", direction: "in", medium: "process", side: "left", selectors: ["进口", "左侧"] },
    { port_id: "top", name: "顶部管口", direction: "in", medium: "process", side: "top", selectors: ["顶部管口", "顶部"] },
  ],
  port_selector_contract_version: "m7-ports/1",
};

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function withFetch(handler: (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>): void {
  const original = globalThis.fetch;
  globalThis.fetch = handler as typeof fetch;
  test.after(() => {
    globalThis.fetch = original;
  });
}

test("apply draw re-sends the exact returned approval pair verbatim", async () => {
  const bodies: Array<Record<string, unknown>> = [];
  withFetch(async (input, init) => {
    bodies.push(JSON.parse(String(init?.body)) as Record<string, unknown>);
    assert.equal(String(input), "/api/v2/documents/doc1/agent/text-plan");
    return jsonResponse(200, { document_id: "doc1", committed: true, revision: 1 });
  });
  await api.planTextDrawing(
    "doc1",
    "添加一个罐 V-101",
    { base_url: "http://127.0.0.1:8999/v1", model: "test-model", api_key: "k" },
    false,
    undefined,
    { approvalId: "ap_1", approvalIntent: INTENT },
  );
  assert.equal(bodies.length, 1);
  assert.equal(bodies[0].approval_id, "ap_1");
  assert.deepEqual(bodies[0].approval_intent, INTENT);
  assert.equal(bodies[0].dry_run, false);
  assert.equal(bodies[0].sentence, "添加一个罐 V-101");
});

test("apply edit keeps the approved lineage coordinates alongside the approval pair", async () => {
  const bodies: Array<Record<string, unknown>> = [];
  withFetch(async (_input, init) => {
    bodies.push(JSON.parse(String(init?.body)) as Record<string, unknown>);
    return jsonResponse(200, { document_id: "doc1", committed: true, revision: 2 });
  });
  await api.editTextDrawing(
    "doc1",
    "再添加一台泵",
    1,
    "aa".repeat(32),
    { base_url: "http://127.0.0.1:8999/v1", model: "test-model", api_key: "k" },
    false,
    undefined,
    { approvalId: "ap_2", approvalIntent: INTENT },
  );
  assert.equal(bodies[0].approval_id, "ap_2");
  assert.deepEqual(bodies[0].approval_intent, INTENT);
  assert.equal(bodies[0].expected_revision, 1);
  assert.equal(bodies[0].base_spec_digest, "aa".repeat(32));
});

test("a prepare without approval does not send approval fields", async () => {
  const bodies: Array<Record<string, unknown>> = [];
  withFetch(async (_input, init) => {
    bodies.push(JSON.parse(String(init?.body)) as Record<string, unknown>);
    return jsonResponse(202, { document_id: "doc1", committed: false, revision: null });
  });
  await api.planTextDrawing(
    "doc1",
    "添加一个罐 V-101",
    { base_url: "http://127.0.0.1:8999/v1", model: "test-model", api_key: "k" },
    false,
  );
  assert.equal("approval_id" in bodies[0], false);
  assert.equal("approval_intent" in bodies[0], false);
});

test("a 422 port_ambiguity keeps its code, readable message and structured detail", async () => {
  withFetch(async () => jsonResponse(422, {
    detail: {
      code: "port_ambiguity",
      completeness: "partial",
      sentence: "添加一台燃料盐泵 P-101，添加一个罐 V-101，把 P-101 接到 V-101",
      skipped: [],
      unknown_tags: [],
      undelivered: ["「把 P-101 接到 V-101」没有被兑现。"],
      catalog_gaps: [],
      port_ambiguities: [RECEIPT],
    },
  }));
  const error = await api.planTextDrawing(
    "doc1",
    "添加一台燃料盐泵 P-101，添加一个罐 V-101，把 P-101 接到 V-101",
    { base_url: "http://127.0.0.1:8999/v1", model: "test-model", api_key: "k" },
    false,
  ).then(() => null, (caught: unknown) => caught);
  assert.ok(error instanceof ApiError);
  assert.equal(error.code, "port_ambiguity");
  assert.match(error.message, /管口/);
  const detail = error.detail as { port_ambiguities: unknown[] };
  assert.equal(detail.port_ambiguities.length, 1);
});

test("readPortAmbiguities validates the frozen receipt shape and drops malformed rows", () => {
  const parsed = readPortAmbiguities([RECEIPT]);
  assert.equal(parsed.length, 1);
  assert.equal(parsed[0].element_tag, "V-101");
  assert.equal(parsed[0].candidates.length, 2);
  assert.equal(parsed[0].candidates[1].selectors.includes("顶部管口"), true);
  assert.deepEqual(readPortAmbiguities(undefined), []);
  assert.deepEqual(readPortAmbiguities([{ code: "port_ambiguity", reason: "x" }]), []);
  assert.deepEqual(readPortAmbiguities("port_ambiguity"), []);
});

test("the receipt says what was asked, which ports qualify and how to recover", () => {
  const [ambiguity] = readPortAmbiguities([RECEIPT]);
  const title = describePortAmbiguity(ambiguity);
  assert.match(title, /把 P-101 接到 V-101/);
  assert.match(title, /V-101/);
  assert.match(title, /终点/);
  const recovery = portAmbiguityRecovery(ambiguity);
  assert.match(recovery, /顶部管口/);
  assert.match(recovery, /唯一/);
});

test("a selector that matched nothing names the phrase it could not resolve", () => {
  const [ambiguity] = readPortAmbiguities([{
    ...RECEIPT,
    reason: "selector_no_match",
    selector: { raw: "右侧管口", predicates: [{ kind: "side", value: "right" }] },
  }]);
  const recovery = portAmbiguityRecovery(ambiguity);
  assert.match(recovery, /右侧管口/);
  assert.match(recovery, /没有匹配/);
});

test("nlSourceFromCommit records the committed coordinates under their document", () => {
  const source = nlSourceFromCommit("doc9", {
    committed: true,
    revision: 3,
    spec_digest: "ff".repeat(32),
  });
  assert.deepEqual(source, { documentId: "doc9", revision: 3, specDigest: "ff".repeat(32) });
  assert.equal(nlSourceFromCommit("doc9", { committed: true, revision: null, spec_digest: "ff".repeat(32) }), null);
  assert.equal(nlSourceFromCommit("doc9", { committed: false, revision: null, spec_digest: "" }), null);
});

test("an interrupted commit is recovered only by an exact revision and semantic-source match", () => {
  const source = {
    document_id: "doc9",
    available: true,
    revision: 3,
    spec_digest: "ff".repeat(32),
  };
  const intent = { expected_revision: 2, spec_digest: "ff".repeat(32) };
  assert.deepEqual(nlWrite.recoveredNlSource("doc9", intent, 3, source), {
    documentId: "doc9",
    revision: 3,
    specDigest: "ff".repeat(32),
  });
  assert.equal(nlWrite.recoveredNlSource("doc9", intent, 2, { ...source, revision: 2 }), null);
  assert.equal(nlWrite.recoveredNlSource("doc9", intent, 4, { ...source, revision: 4 }), null);
  assert.equal(nlWrite.recoveredNlSource("doc9", intent, 3, { ...source, spec_digest: "00".repeat(32) }), null);
  assert.equal(nlWrite.recoveredNlSource("doc9", intent, 3, { ...source, available: false }), null);
  assert.equal(nlWrite.recoveredNlSource("doc9", { expected_revision: 2 }, 3, source), null);
});

test("semantic changes are stated as review actions rather than raw operations", () => {
  assert.equal(nlWrite.semanticChangeText({
    action: "added", entity_kind: "equipment", display_name: "V-101", change_types: [],
  }), "新增设备 V-101");
  assert.equal(nlWrite.semanticChangeText({
    action: "deleted", entity_kind: "instrument", display_name: "PI-101", change_types: [],
  }), "删除仪表 PI-101");
  assert.equal(nlWrite.semanticChangeText({
    action: "updated", entity_kind: "pipeline", display_name: "L-1002", change_types: ["rerouted"],
  }), "重排管线 L-1002");
  assert.equal(nlWrite.semanticChangeText({
    action: "updated", entity_kind: "annotation", display_name: "备注", change_types: ["layout_changed"],
  }), "调整标注位置 备注");
});

test("the pending receipt states revision, digests and the engineering change", () => {
  const facts = nlReceiptFacts({
    intent: INTENT,
    spec: {
      label: "l",
      entities: [
        { tag: "V-101", name: "罐" },
        { tag: "P-101", name: "泵" },
      ],
      connections: [{ source_engineering_id: "e1", target_engineering_id: "e2" }],
    },
    editedFromRevision: null,
    replacedFromMaterializationDigest: "",
  });
  const byLabel = new Map(facts.map((fact) => [fact.label, fact.value]));
  assert.equal(byLabel.get("目标 revision"), "r0");
  assert.equal(byLabel.get("设备"), "2 台设备（V-101、P-101）");
  assert.equal(byLabel.get("连接"), "1 条连接");
  assert.equal(byLabel.get("spec digest"), INTENT.spec_digest);
  assert.equal(byLabel.get("canonical layout"), INTENT.canonical_layout_digest);
  assert.equal(byLabel.get("materialization"), INTENT.materialization_digest);

  const editFacts = nlReceiptFacts({
    intent: { ...INTENT, workflow: "nl-text-edit", expected_revision: 4 },
    spec: { label: "l", entities: [{ tag: "V-101", name: "罐" }], connections: [] },
    editedFromRevision: 3,
    replacedFromMaterializationDigest: "ee".repeat(32),
  });
  const editByLabel = new Map(editFacts.map((fact) => [fact.label, fact.value]));
  assert.equal(editByLabel.get("改图 lineage"), "自 r3 整图重画");
  assert.equal(editByLabel.get("被替换 layout"), "ee".repeat(32));
});

test("a postcommit reconciliation failure is read as a committed fact", () => {
  const detail = {
    code: "postcommit_reconciliation_failed",
    committed: true,
    document_id: "doc9",
    revision: 3,
    session_id: "ses9",
    approval_id: "ap9",
    approval_required: false,
    retryable: false,
    spec_digest: "spec9",
    canonical_layout_digest: "layout9",
    materialization_digest: "material9",
    message: "committed drawing differs from its layout",
    reconciliation_problems: ["connector route differs"],
  };
  assert.deepEqual(readCommittedNlFailure(detail), {
    documentId: "doc9",
    revision: 3,
    sessionId: "ses9",
    approvalId: "ap9",
    message: "committed drawing differs from its layout",
    problems: ["connector route differs"],
  });
  assert.equal(readCommittedNlFailure({ ...detail, committed: false }), null);
  assert.equal(readCommittedNlFailure({ ...detail, code: "revision_conflict" }), null);
  assert.equal(readCommittedNlFailure({ ...detail, revision: null }), null);
  assert.equal(readCommittedNlFailure({ ...detail, revision: 1.5 }), null);
  assert.equal(readCommittedNlFailure({ ...detail, session_id: "" }), null);
  assert.equal(readCommittedNlFailure({ ...detail, approval_id: "" }), null);
  assert.equal(readCommittedNlFailure({ ...detail, approval_required: true }), null);
  assert.equal(readCommittedNlFailure({ ...detail, retryable: true }), null);
  assert.equal(readCommittedNlFailure({ ...detail, spec_digest: "" }), null);
  assert.equal(readCommittedNlFailure({ ...detail, canonical_layout_digest: "" }), null);
  assert.equal(readCommittedNlFailure({ ...detail, materialization_digest: "" }), null);
  assert.equal(readCommittedNlFailure({ ...detail, reconciliation_problems: ["valid", 7] }), null);
  assert.equal(readCommittedNlFailure("plain error"), null);
});


const REQUIREMENT = {
  requirement_id: "req_add_v101",
  source_requirement: "添加一个缓冲罐 V-101",
  kind: "add",
  status: "fulfilled",
  reason_code: "delivered",
  object_ids: ["el_V_101"],
  evidence: { tag: "V-101", delivered: true },
};

test("requirement ledger parsing rejects a malformed whole receipt and allows legacy absence", () => {
  assert.deepEqual(readRequirements(undefined), []);
  assert.equal(readRequirements(null), null);
  assert.equal(readRequirements(REQUIREMENT), null);
  assert.deepEqual(readRequirements([REQUIREMENT]), [REQUIREMENT]);
  for (const malformed of [
    null,
    { ...REQUIREMENT, requirement_id: "" },
    { ...REQUIREMENT, source_requirement: 7 },
    { ...REQUIREMENT, status: "complete" },
    { ...REQUIREMENT, object_ids: ["el_V_101", 7] },
    { ...REQUIREMENT, evidence: null },
  ]) {
    assert.equal(readRequirements([REQUIREMENT, malformed]), null);
  }
  assert.equal(readRequirements([REQUIREMENT, REQUIREMENT]), null);
});

test("requirement ledger labels and counts cover every explicit status", () => {
  const rows = [
    REQUIREMENT,
    { ...REQUIREMENT, requirement_id: "req_add_p101", status: "fulfilled" },
    { ...REQUIREMENT, requirement_id: "req_unknown", status: "undelivered", reason_code: "unsupported_clause" },
    { ...REQUIREMENT, requirement_id: "req_port", status: "needs_confirmation", reason_code: "port_ambiguity" },
    { ...REQUIREMENT, requirement_id: "req_gap", status: "rejected", reason_code: "catalog_gap" },
  ];
  const parsed = readRequirements(rows);
  assert.ok(parsed);
  assert.deepEqual(requirementStatusCounts(parsed), {
    fulfilled: 2,
    undelivered: 1,
    needs_confirmation: 1,
    rejected: 1,
  });
  assert.deepEqual(requirementStatusCounts([]), {
    fulfilled: 0,
    undelivered: 0,
    needs_confirmation: 0,
    rejected: 0,
  });
  assert.equal(requirementStatusLabel("fulfilled"), "已兑现");
  assert.equal(requirementStatusLabel("undelivered"), "未兑现");
  assert.equal(requirementStatusLabel("needs_confirmation"), "待确认");
  assert.equal(requirementStatusLabel("rejected"), "已拒绝");
});


test("impact scope separates direct changes from one-hop connected objects", () => {
  const symbol = (id: string, tag: string) => ({
    id,
    type: "symbol",
    label: tag,
    properties: { tag },
  });
  const connector = (id: string, source: string, target: string, tag = id) => ({
    id,
    type: "connector",
    process_tag: tag,
    source: { element_id: source },
    target: { element_id: target },
  });
  const before = {
    elements: [
      symbol("tank", "V-101"),
      symbol("pump", "P-101"),
      symbol("other", "E-900"),
      connector("line_existing", "tank", "pump", "PL-EXISTING"),
      connector("line_unrelated", "other", "pump", "PL-UNRELATED"),
    ],
  };
  const after = {
    elements: [
      ...before.elements,
      symbol("new_tank", "V-102"),
      connector("line_new", "new_tank", "tank", "PL-NEW"),
    ],
  };
  const diff = {
    change_count: 2,
    truncated: false,
    changes: [
      {
        entity_id: "new_tank",
        entity_kind: "equipment",
        display_name: "V-102",
        action: "added",
      },
      {
        entity_id: "line_existing",
        entity_kind: "pipeline",
        display_name: "PL-EXISTING",
        action: "updated",
      },
    ],
  };

  const scope = nlWrite.nlImpactScope(diff, before, after);
  assert.equal(scope.directCount, 2);
  assert.equal(scope.incomplete, false);
  assert.deepEqual(scope.related, [
    { id: "line_new", label: "PL-NEW", kind: "管线" },
    { id: "pump", label: "P-101", kind: "设备" },
    { id: "tank", label: "V-101", kind: "设备" },
  ]);
  assert.equal(scope.related.some((item: { id: string }) => item.id === "other"), false);
  assert.equal(scope.related.some((item: { id: string }) => item.id === "new_tank"), false);
  assert.equal(scope.related.some((item: { id: string }) => item.id === "line_existing"), false);

  const degradedAfter = {
    elements: after.elements.map((element) => element.id === "line_existing"
      ? {
        ...element,
        source: { point: { x: 0, y: 0 } },
        target: { point: { x: 1, y: 1 } },
      }
      : element),
  };
  assert.deepEqual(
    nlWrite.nlImpactScope(diff, before, degradedAfter).related,
    scope.related,
    "a degraded after-preview must not erase the before connection from impact review",
  );

  assert.equal(nlWrite.nlImpactScope({ ...diff, truncated: true }, before, after).incomplete, true);
});
