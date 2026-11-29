import { expect, test, type Page } from "@playwright/test";
import { connector, createDocument, openDocument, resetDocuments, symbol, workspaceSnapshot } from "./fixtures";

// The natural-language draw block speaks the governed two-phase M7 write contract:
// 预览 is a dry-run read, 生成图纸/改图 prepare an exact intent and return 202 pending,
// and nothing commits until a human explicitly resolves the approval and the client
// re-sends the exact returned intent. No credential is configured and no judgment call
// is made -- every model-facing request is intercepted.

const SENTENCE = "添加一个缓冲罐 V-101，添加一台燃料盐泵 P-101，把 V-101 接到 P-101";
const DIGEST = (letter: string) => letter.repeat(64);

const SPEC = {
  label: "自然语言生成的图纸",
  entities: [
    { engineering_id: "el_V_101", tag: "V-101", name: "缓冲罐", symbol_key: "buffer_tank" },
    { engineering_id: "el_P_101", tag: "P-101", name: "燃料盐泵", symbol_key: "fuel_salt_pump" },
  ],
  connections: [
    { engineering_id: "cn_1", source_engineering_id: "el_V_101", target_engineering_id: "el_P_101" },
  ],
};

const REQUIREMENTS = [
  {
    requirement_id: "req_add_v101",
    source_requirement: "添加一个缓冲罐 V-101",
    kind: "add",
    status: "fulfilled",
    reason_code: "delivered",
    object_ids: ["el_V_101"],
    evidence: { tag: "V-101", symbol_key: "buffer_tank", delivered: true },
  },
  {
    requirement_id: "req_add_p101",
    source_requirement: "添加一台燃料盐泵 P-101",
    kind: "add",
    status: "fulfilled",
    reason_code: "delivered",
    object_ids: ["el_P_101"],
    evidence: { tag: "P-101", symbol_key: "fuel_salt_pump", delivered: true },
  },
  {
    requirement_id: "req_connect_1",
    source_requirement: "把 V-101 接到 P-101",
    kind: "connect",
    status: "fulfilled",
    reason_code: "delivered",
    object_ids: ["cn_1"],
    evidence: { source_engineering_id: "el_V_101", target_engineering_id: "el_P_101", delivered: true },
  },
];

const PARTIAL_REQUIREMENTS = [
  REQUIREMENTS[0],
  { ...REQUIREMENTS[1], status: "needs_confirmation", reason_code: "symbol_choice_unresolved", evidence: { tag: "P-101", delivered: false } },
  { ...REQUIREMENTS[2], status: "undelivered", reason_code: "no_connection_candidate", evidence: { delivered: false } },
];

const PORT_REQUIREMENT = {
  requirement_id: "req_port_1",
  source_requirement: "把 P-101 接到 V-101",
  kind: "port",
  status: "needs_confirmation",
  reason_code: "port_ambiguity",
  object_ids: ["V-101"],
  evidence: { element_tag: "V-101", role: "target", reason: "missing_selector", candidates: ["in", "top"] },
};

const DRAW_INTENT = {
  schema: "m7-nl-write-intent/1",
  workflow: "nl-text-plan",
  expected_revision: 0,
  transaction: {
    expected_revision: 0,
    operations: [{ op: "clear_document" }, { op: "add_element", element: { id: "el_v_101" } }],
    label: "NL 出图：添加一个缓冲罐 V-101，添加一台燃料盐泵 P-101，把 V-1",
  },
  spec: SPEC,
  requirements: REQUIREMENTS,
  spec_digest: DIGEST("e"),
  canonical_layout_digest: DIGEST("c"),
  materialization_digest: DIGEST("d"),
  layout_contract_version: "m7-layout/1",
  port_selector_contract_version: "",
};

const PREVIEW_RESULT = {
  document_id: "pending",
  committed: false,
  revision: null,
  session_id: "ses_preview",
  approval_id: "",
  approval_required: false,
  approval_intent: {},
  spec: SPEC,
  requirements: REQUIREMENTS,
  canonical_layout_digest: DIGEST("c"),
  materialization_digest: DIGEST("d"),
  notes: ["TypeSafe 判读：2 个判断（2 个设备、1 条连接），代码查找决定 0 个设备。完整度：complete。"],
  skipped: [],
  unknown_tags: [],
  completeness: "complete",
  undelivered: [],
  catalog_gaps: [],
  spec_digest: DIGEST("e"),
  edited_from_revision: null,
  edited_from_spec_digest: "",
  replaced_from_materialization_digest: "",
  port_ambiguities: [],
  model: "judge-stub",
  latency_ms: 3,
  question_count: 2,
  judgment_count: 2,
};

const COMMITTED_RESULT = {
  ...PREVIEW_RESULT,
  committed: true,
  revision: 1,
  session_id: "ses_draw_1",
  approval_id: "ap_draw_1",
  approval_required: false,
  approval_intent: DRAW_INTENT,
};

const PORT_RECEIPT = {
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

const ELEMENTS_R1 = [
  symbol("el_v_101", "buffer_tank", { x: 200, y: 200 }, 90, 140, "V-101"),
  symbol("el_p_101", "fuel_salt_pump", { x: 600, y: 220 }, 80, 70, "P-101"),
];

const ELEMENTS_R2 = [
  ...ELEMENTS_R1,
  symbol("el_v_102", "buffer_tank", { x: 200, y: 500 }, 90, 140, "V-102"),
];

test.beforeEach(async ({ request }) => {
  await resetDocuments(request);
});

async function openProviderSettings(page: Page) {
  await page.getByRole("tab", { name: "Agent" }).click();
  await page.locator(".agent-provider-settings").getByText(/模型服务与高级设置/).click();
  await expect(page.locator(".typesafe-settings")).toBeVisible();
}

function routeDocument(page: Page, seeded: { id: string }, revisions: Map<number, unknown[]>) {
  let current = 0;
  return {
    get revision() {
      return current;
    },
    set revision(value: number) {
      current = value;
    },
    async install() {
      await page.route(`**/documents/${seeded.id}`, async (route) => {
        if (route.request().method() !== "GET") {
          await route.fallback();
          return;
        }
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ ...seeded, revision: current, elements: revisions.get(current) ?? [] }),
        });
      });
    },
  };
}

test("the natural language workflow is the default work area", async ({ page, request }) => {
  const seeded = await createDocument(request, "E2E NL default workspace");
  await openDocument(page, seeded.id);

  await expect(page.getByRole("tab", { name: "Agent", exact: true })).toHaveAttribute("aria-selected", "true");
  await expect(page.locator(".nl-draw")).toBeVisible();
  await expect(page.getByRole("textbox", { name: "自然语言一句话出图" })).toBeVisible();
  await expect(page.getByRole("button", { name: "预览", exact: true })).toBeVisible();
});

test("a person can stop a pending NL generation and ignore its late result", async ({ page, request }) => {
  const seeded = await createDocument(request, "E2E NL stop generation");
  await page.route("**/agent/runtime-config", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ default_timeout_seconds: 37, max_timeout_seconds: 37 }),
    });
  });
  await openDocument(page, seeded.id);

  let releaseResponse: (() => void) | null = null;
  let responded = false;
  const responseGate = new Promise<void>((resolve) => { releaseResponse = resolve; });
  await page.route("**/agent/text-plan", async (route) => {
    await responseGate;
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ ...PREVIEW_RESULT, document_id: seeded.id }),
    });
    responded = true;
  });

  await page.getByRole("textbox", { name: "自然语言一句话出图" }).fill(SENTENCE);
  await page.getByRole("button", { name: "生成图纸", exact: true }).click();
  const stop = page.getByRole("button", { name: "停止生成", exact: true });
  await expect(stop).toBeVisible();
  await expect(page.locator(".nl-draw").getByRole("status")).toContainText("正在生成预览与待确认事务");
  await expect(page.locator(".nl-draw").getByRole("status")).toContainText("服务端上限 37 秒");
  await stop.click();

  await expect(page.locator(".nl-draw .provider-model-status.error")).toContainText("已停止等待");
  await expect(page.getByRole("button", { name: "生成图纸", exact: true })).toBeEnabled();
  releaseResponse?.();
  await expect.poll(() => responded).toBe(true);
  await expect(page.locator(".nl-draw-result")).toHaveCount(0);
  await expect(page.locator(".nl-approval")).toHaveCount(0);
  expect((await workspaceSnapshot(page)).document.revision).toBe(0);
});

test("the NL draw controls keep their own accessible names", async ({ page, request }) => {
  const seeded = await createDocument(request, "E2E NL draw naming");
  await openDocument(page, seeded.id);
  await openProviderSettings(page);

  await expect(page.getByRole("textbox", { name: "自然语言一句话出图" })).toHaveCount(1);
  await expect(page.getByRole("button", { name: "预览", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "生成图纸" })).toBeVisible();
  // The sentence must not collide with the agent prompt field above.
  await expect(page.getByRole("textbox", { name: "自然语言指令" })).toHaveCount(1);
});

test("preview sends the sentence with dry_run and shows nothing was written", async ({
  page,
  request,
}) => {
  const seeded = await createDocument(request, "E2E NL draw preview");
  await openDocument(page, seeded.id);
  await openProviderSettings(page);

  const captured: Array<Record<string, unknown>> = [];
  await page.route("**/agent/text-plan", async (route) => {
    captured.push(route.request().postDataJSON() as Record<string, unknown>);
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ ...PREVIEW_RESULT, document_id: seeded.id }),
    });
  });

  await page.getByRole("textbox", { name: "自然语言一句话出图" }).fill(SENTENCE);
  await page.getByRole("button", { name: "预览", exact: true }).click();

  await expect.poll(() => captured.length).toBe(1);
  expect(captured[0].sentence).toBe(SENTENCE);
  expect(captured[0].dry_run).toBe(true);
  expect(captured[0].api_key).toBeUndefined();
  expect(captured[0].approval_id).toBeUndefined();

  const result = page.locator(".nl-draw-result");
  await expect(result).toContainText("预览（未写入图纸）");
  await expect(result).toContainText("2 台设备");
  await expect(result).toContainText("1 条连接");
  const ledger = result.locator(".nl-requirements");
  await expect(ledger.locator("summary")).toContainText("已兑现 3");
  await ledger.locator("summary").click();
  await expect(ledger).toContainText("添加一个缓冲罐 V-101");
  await expect(ledger).toContainText("el_V_101");
  await expect(ledger).toContainText("delivered");
  await expect(page.locator(".nl-source-badge")).toContainText("无可用语义源");
});

test("a dry-run port ambiguity renders the receipt and writes nothing", async ({
  page,
  request,
}) => {
  const seeded = await createDocument(request, "E2E NL draw ambiguity preview");
  await openDocument(page, seeded.id);
  await openProviderSettings(page);

  await page.route("**/agent/text-plan", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ...PREVIEW_RESULT,
        document_id: seeded.id,
        completeness: "partial",
        undelivered: ["「把 P-101 接到 V-101」没有被兑现。"],
        canonical_layout_digest: "",
        materialization_digest: "",
        port_ambiguities: [PORT_RECEIPT],
        requirements: [...REQUIREMENTS, PORT_REQUIREMENT],
      }),
    });
  });

  await page.getByRole("textbox", { name: "自然语言一句话出图" }).fill(SENTENCE);
  await page.getByRole("button", { name: "预览", exact: true }).click();

  const ledger = page.locator(".nl-draw-result .nl-requirements");
  await expect(ledger.locator("summary")).toContainText("待确认 1");
  await ledger.locator("summary").click();
  await expect(ledger).toContainText("把 P-101 接到 V-101");
  await expect(ledger).toContainText("port_ambiguity");
  await expect(ledger).toContainText("candidates");
  await expect(ledger).toContainText("top");
  const receipt = page.locator(".nl-port-ambiguity");
  await expect(receipt).toContainText("把 P-101 接到 V-101");
  await expect(receipt).toContainText("V-101");
  await expect(receipt).toContainText("终点");
  await expect(receipt).toContainText("进口");
  await expect(receipt).toContainText("顶部管口");
  await expect(receipt).toContainText("唯一");
  await expect(page.locator(".nl-draw-result")).toContainText("完整度 partial");
  await expect(page.locator(".sync-badge")).not.toContainText("已同步至 r1");
});

test("a committed draw waits for human approval and applies the exact intent", async ({
  page,
  request,
}) => {
  const seeded = await createDocument(request, "E2E NL draw commit");
  const doc = routeDocument(page, seeded, new Map([[1, ELEMENTS_R1]]));
  await doc.install();
  await openDocument(page, seeded.id);
  await openProviderSettings(page);

  const planBodies: Array<Record<string, unknown>> = [];
  await page.route("**/agent/text-plan", async (route) => {
    const body = route.request().postDataJSON() as Record<string, unknown>;
    planBodies.push(body);
    if (body.approval_id) {
      doc.revision = 1;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ ...COMMITTED_RESULT, document_id: seeded.id }),
      });
      return;
    }
    await route.fulfill({
      status: 202,
      contentType: "application/json",
      body: JSON.stringify({
        ...PREVIEW_RESULT,
        document_id: seeded.id,
        session_id: "ses_draw_1",
        approval_id: "ap_draw_1",
        approval_required: true,
        approval_intent: DRAW_INTENT,
      }),
    });
  });
  const resolveBodies: Array<Record<string, unknown>> = [];
  await page.route("**/agent/approvals/ap_draw_1/resolve", async (route) => {
    resolveBodies.push(route.request().postDataJSON() as Record<string, unknown>);
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ id: "ap_draw_1", status: "approved" }),
    });
  });
  await page.route(`**/documents/${seeded.id}/nl-source`, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ document_id: seeded.id, available: true, revision: 1, spec_digest: DIGEST("e") }),
    });
  });

  await page.getByRole("textbox", { name: "自然语言一句话出图" }).fill(SENTENCE);
  await page.getByRole("button", { name: "生成图纸" }).click();

  // The pending receipt is human-readable: revision, digests and the engineering change,
  // and nothing has been written yet.
  const pending = page.locator(".nl-approval");
  await expect(pending).toContainText("待确认");
  await expect(pending).toContainText("r0");
  await expect(pending).toContainText("2 台设备");
  await expect(pending).toContainText("1 条连接");
  await expect(pending).toContainText(DIGEST("e").slice(0, 16));
  await expect(pending).toContainText(DIGEST("c").slice(0, 16));
  await expect(pending).toContainText(DIGEST("d").slice(0, 16));
  const pendingLedger = pending.locator(".nl-requirements");
  await expect(pendingLedger.locator("summary")).toContainText("已兑现 3");
  await pendingLedger.locator("summary").click();
  await expect(pendingLedger).toContainText("添加一台燃料盐泵 P-101");
  await expect(pendingLedger).toContainText("el_P_101");
  await expect(page.locator(".sync-badge")).not.toContainText("已同步至 r1");
  expect(planBodies.length).toBe(1);

  await page.getByRole("button", { name: "确认写入" }).click();

  await expect.poll(() => resolveBodies.length).toBe(1);
  expect(resolveBodies[0].approved).toBe(true);
  await expect.poll(() => planBodies.length).toBe(2);
  expect(planBodies[1].approval_id).toBe("ap_draw_1");
  expect(planBodies[1].dry_run).toBe(false);
  expect(planBodies[1].approval_intent).toEqual(DRAW_INTENT);
  expect(planBodies[1].approval_intent).not.toHaveProperty("sentence");

  const result = page.locator(".nl-draw-result");
  await expect(result).toContainText("已画入 r1");
  const committedLedger = result.locator(".nl-requirements");
  await committedLedger.locator("summary").click();
  await expect(committedLedger).toContainText("添加一个缓冲罐 V-101");
  await expect(committedLedger).toContainText("已兑现");
  await expect(committedLedger).toContainText("el_V_101");
  await expect(page.locator(".sync-badge")).toContainText("已同步至 r1");
  await expect.poll(async () => (await workspaceSnapshot(page)).document?.elements?.length).toBe(2);

  // A reload loses in-memory state; the current-source GET restores the edit loop.
  await openDocument(page, seeded.id);
  await openProviderSettings(page);
  await expect(page.locator(".nl-source-badge")).toContainText("语义源 r1");
  await page.getByRole("textbox", { name: "自然语言一句话出图" }).fill(SENTENCE);
  await expect(page.getByRole("button", { name: "改图", exact: true })).toBeEnabled();
});

test("a postcommit reconciliation failure synchronizes the committed drawing", async ({
  page,
  request,
}) => {
  const seeded = await createDocument(request, "E2E NL postcommit fact");
  const doc = routeDocument(page, seeded, new Map([[1, ELEMENTS_R1]]));
  await doc.install();
  await openDocument(page, seeded.id);
  await openProviderSettings(page);

  const planBodies: Array<Record<string, unknown>> = [];
  await page.route("**/agent/text-plan", async (route) => {
    const body = route.request().postDataJSON() as Record<string, unknown>;
    planBodies.push(body);
    if (body.approval_id) {
      doc.revision = 1;
      await route.fulfill({
        status: 409,
        contentType: "application/json",
        body: JSON.stringify({
          detail: {
            code: "postcommit_reconciliation_failed",
            message: "committed drawing differs from its layout",
            committed: true,
            document_id: seeded.id,
            revision: 1,
            session_id: "ses_draw_1",
            approval_id: "ap_draw_1",
            approval_required: false,
            spec_digest: DIGEST("e"),
            canonical_layout_digest: DIGEST("c"),
            materialization_digest: DIGEST("d"),
            reconciliation_problems: ["connector route differs"],
            retryable: false,
          },
        }),
      });
      return;
    }
    await route.fulfill({
      status: 202,
      contentType: "application/json",
      body: JSON.stringify({
        ...PREVIEW_RESULT,
        document_id: seeded.id,
        session_id: "ses_draw_1",
        approval_id: "ap_draw_1",
        approval_required: true,
        approval_intent: DRAW_INTENT,
      }),
    });
  });
  await page.route("**/agent/approvals/ap_draw_1/resolve", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ id: "ap_draw_1", status: "approved" }),
    });
  });
  await page.route(`**/documents/${seeded.id}/nl-source`, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ document_id: seeded.id, available: true, revision: 1, spec_digest: DIGEST("e") }),
    });
  });

  await page.getByRole("textbox", { name: "自然语言一句话出图" }).fill(SENTENCE);
  await page.getByRole("button", { name: "生成图纸" }).click();
  await page.getByRole("button", { name: "确认写入" }).click();

  await expect(page.locator(".sync-badge")).toContainText("已同步至 r1");
  await expect(page.locator(".nl-source-badge")).toContainText("语义源 r1");
  await expect(page.locator(".nl-approval")).toHaveCount(0);
  await expect(page.locator(".nl-draw .provider-model-status.error")).toContainText("已提交 r1");
  await expect(page.locator(".nl-draw .provider-model-status.error")).toContainText("对账失败");
  const failureLedger = page.locator(".nl-draw > .nl-requirements");
  await expect(failureLedger).toBeVisible();
  await expect(failureLedger.locator("summary")).toContainText("已兑现 3");
  await failureLedger.locator("summary").click();
  await expect(failureLedger).toContainText("添加一个缓冲罐 V-101");
  await expect(failureLedger).toContainText("添加一台燃料盐泵 P-101");
  await expect(failureLedger).toContainText("把 V-101 接到 P-101");
  await expect(failureLedger).toContainText("el_V_101");
  await expect(failureLedger).toContainText("el_P_101");
  await expect(failureLedger).toContainText("cn_1");
  await expect.poll(async () => (await workspaceSnapshot(page)).document?.elements?.length).toBe(2);
  await expect.poll(() => planBodies.length).toBe(2);
});

test("a human rejection closes the approval without applying anything", async ({
  page,
  request,
}) => {
  const seeded = await createDocument(request, "E2E NL draw reject");
  const doc = routeDocument(page, seeded, new Map([[1, ELEMENTS_R1]]));
  await doc.install();
  await openDocument(page, seeded.id);
  await openProviderSettings(page);

  let planRequests = 0;
  await page.route("**/agent/text-plan", async (route) => {
    planRequests += 1;
    await route.fulfill({
      status: 202,
      contentType: "application/json",
      body: JSON.stringify({
        ...PREVIEW_RESULT,
        document_id: seeded.id,
        approval_id: "ap_reject_1",
        approval_required: true,
        approval_intent: DRAW_INTENT,
      }),
    });
  });
  const resolveBodies: Array<Record<string, unknown>> = [];
  await page.route("**/agent/approvals/ap_reject_1/resolve", async (route) => {
    resolveBodies.push(route.request().postDataJSON() as Record<string, unknown>);
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ id: "ap_reject_1", status: "rejected" }),
    });
  });

  await page.getByRole("textbox", { name: "自然语言一句话出图" }).fill(SENTENCE);
  await page.getByRole("button", { name: "生成图纸" }).click();
  await expect(page.locator(".nl-approval")).toBeVisible();
  await page.getByRole("button", { name: "拒绝写入" }).click();

  await expect.poll(() => resolveBodies.length).toBe(1);
  expect(resolveBodies[0].approved).toBe(false);
  expect(planRequests).toBe(1);
  await expect(page.locator(".nl-draw")).toContainText("已拒绝");
  await expect(page.locator(".nl-approval")).toHaveCount(0);
  await expect(page.locator(".nl-draw-result")).toHaveCount(0);
  await expect(page.locator(".sync-badge")).not.toContainText("已同步至 r1");
});

test("a failed rejection keeps the pending approval for a successful retry", async ({
  page,
  request,
}) => {
  const seeded = await createDocument(request, "E2E NL rejection retry");
  await openDocument(page, seeded.id);
  await openProviderSettings(page);

  let planRequests = 0;
  await page.route("**/agent/text-plan", async (route) => {
    planRequests += 1;
    await route.fulfill({
      status: 202,
      contentType: "application/json",
      body: JSON.stringify({
        ...PREVIEW_RESULT,
        document_id: seeded.id,
        approval_id: "ap_reject_retry",
        approval_required: true,
        approval_intent: DRAW_INTENT,
      }),
    });
  });
  const resolveBodies: Array<Record<string, unknown>> = [];
  await page.route("**/agent/approvals/ap_reject_retry/resolve", async (route) => {
    resolveBodies.push(route.request().postDataJSON() as Record<string, unknown>);
    if (resolveBodies.length === 1) {
      await route.fulfill({
        status: 500,
        contentType: "application/json",
        body: JSON.stringify({ detail: { message: "拒绝请求暂时失败" } }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ id: "ap_reject_retry", status: "rejected" }),
    });
  });

  await page.getByRole("textbox", { name: "自然语言一句话出图" }).fill(SENTENCE);
  await page.getByRole("button", { name: "生成图纸" }).click();
  await page.getByRole("button", { name: "拒绝写入" }).click();

  await expect.poll(() => resolveBodies.length).toBe(1);
  await expect(page.locator(".nl-approval")).toBeVisible();
  await expect(page.locator(".nl-draw .provider-model-status.error")).toContainText("拒绝请求暂时失败");

  await page.getByRole("button", { name: "拒绝写入" }).click();
  await expect.poll(() => resolveBodies.length).toBe(2);
  expect(resolveBodies.every((body) => body.approved === false)).toBe(true);
  await expect(page.locator(".nl-approval")).toHaveCount(0);
  await expect(page.locator(".nl-draw")).toContainText("已拒绝");
  expect(planRequests).toBe(1);
});

test("switching documents rejects the stale pending approval", async ({ page, request }) => {
  const docA = await createDocument(request, "E2E NL pending A");
  const docB = await createDocument(request, "E2E NL pending B");
  await page.route("**/agent/text-plan", async (route) => {
    await route.fulfill({
      status: 202,
      contentType: "application/json",
      body: JSON.stringify({
        ...PREVIEW_RESULT,
        document_id: docA.id,
        approval_id: "ap_stale_pending",
        approval_required: true,
        approval_intent: DRAW_INTENT,
      }),
    });
  });
  const resolveBodies: Array<Record<string, unknown>> = [];
  await page.route("**/agent/approvals/ap_stale_pending/resolve", async (route) => {
    resolveBodies.push(route.request().postDataJSON() as Record<string, unknown>);
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ id: "ap_stale_pending", status: "rejected" }),
    });
  });

  await openDocument(page, docA.id);
  await openProviderSettings(page);
  await page.getByRole("textbox", { name: "自然语言一句话出图" }).fill(SENTENCE);
  await page.getByRole("button", { name: "生成图纸" }).click();
  await expect(page.locator(".nl-approval")).toBeVisible();

  await page.evaluate((documentId) => window.__PID_AGENT_E2E__!.openDocument(documentId), docB.id);
  await expect(page.getByTestId("app-shell")).toHaveAttribute("data-document-id", docB.id);
  await expect.poll(() => resolveBodies.length).toBe(1);
  expect(resolveBodies[0].approved).toBe(false);
  await expect(page.locator(".nl-approval")).toHaveCount(0);
});

test("a delayed prepare is rejected when the document switches before its 202 arrives", async ({
  page,
  request,
}) => {
  const docA = await createDocument(request, "E2E NL delayed prepare A");
  const docB = await createDocument(request, "E2E NL delayed prepare B");
  let prepareStarted: () => void = () => {};
  const prepareStartedPromise = new Promise<void>((resolve) => { prepareStarted = resolve; });
  await page.route("**/agent/text-plan", async (route) => {
    prepareStarted();
    await new Promise((resolve) => setTimeout(resolve, 600));
    await route.fulfill({
      status: 202,
      contentType: "application/json",
      body: JSON.stringify({
        ...PREVIEW_RESULT,
        document_id: docA.id,
        approval_id: "ap_delayed_prepare",
        approval_required: true,
        approval_intent: DRAW_INTENT,
      }),
    });
  });
  const resolveBodies: Array<Record<string, unknown>> = [];
  await page.route("**/agent/approvals/ap_delayed_prepare/resolve", async (route) => {
    resolveBodies.push(route.request().postDataJSON() as Record<string, unknown>);
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ id: "ap_delayed_prepare", status: "rejected" }),
    });
  });

  await openDocument(page, docA.id);
  await openProviderSettings(page);
  await page.getByRole("textbox", { name: "自然语言一句话出图" }).fill(SENTENCE);
  await page.getByRole("button", { name: "生成图纸" }).click();
  await prepareStartedPromise;
  await page.evaluate((documentId) => window.__PID_AGENT_E2E__!.openDocument(documentId), docB.id);
  await expect(page.getByTestId("app-shell")).toHaveAttribute("data-document-id", docB.id);

  await expect.poll(() => resolveBodies.length).toBe(1);
  expect(resolveBodies[0].approved).toBe(false);
  await expect(page.locator(".nl-approval")).toHaveCount(0);
  await expect(page.getByTestId("app-shell")).toHaveAttribute("data-document-id", docB.id);
});

test("late commit reads cannot replace a document selected afterward", async ({ page, request }) => {
  const docA = await createDocument(request, "E2E NL commit A");
  const docB = await createDocument(request, "E2E NL commit B");
  const doc = routeDocument(page, docA, new Map([[1, ELEMENTS_R1]]));
  await doc.install();

  let committed = false;
  let readStarted: () => void = () => {};
  let readFinished: () => void = () => {};
  let listFinished: () => void = () => {};
  const readStartedPromise = new Promise<void>((resolve) => { readStarted = resolve; });
  const readFinishedPromise = new Promise<void>((resolve) => { readFinished = resolve; });
  const listFinishedPromise = new Promise<void>((resolve) => { listFinished = resolve; });

  await page.route(`**/documents/${docA.id}`, async (route) => {
    if (route.request().method() !== "GET") {
      await route.fallback();
      return;
    }
    if (committed) {
      readStarted();
      await new Promise((resolve) => setTimeout(resolve, 700));
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ ...docA, revision: doc.revision, elements: committed ? ELEMENTS_R1 : [] }),
    });
    if (committed) readFinished();
  });
  await page.route("**/documents", async (route) => {
    if (route.request().method() !== "GET" || !committed) {
      await route.fallback();
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([docA, docB]),
    });
    listFinished();
  });
  await page.route("**/agent/text-plan", async (route) => {
    const body = route.request().postDataJSON() as Record<string, unknown>;
    if (body.approval_id) {
      committed = true;
      doc.revision = 1;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ ...COMMITTED_RESULT, document_id: docA.id }),
      });
      return;
    }
    await route.fulfill({
      status: 202,
      contentType: "application/json",
      body: JSON.stringify({
        ...PREVIEW_RESULT,
        document_id: docA.id,
        approval_id: "ap_commit_race",
        approval_required: true,
        approval_intent: DRAW_INTENT,
      }),
    });
  });
  await page.route("**/agent/approvals/ap_commit_race/resolve", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ id: "ap_commit_race", status: "approved" }),
    });
  });

  await openDocument(page, docA.id);
  await openProviderSettings(page);
  await page.getByRole("textbox", { name: "自然语言一句话出图" }).fill(SENTENCE);
  await page.getByRole("button", { name: "生成图纸" }).click();
  await page.getByRole("button", { name: "确认写入" }).click();
  await readStartedPromise;

  await page.evaluate((documentId) => window.__PID_AGENT_E2E__!.openDocument(documentId), docB.id);
  await expect(page.getByTestId("app-shell")).toHaveAttribute("data-document-id", docB.id);
  await readFinishedPromise;
  await listFinishedPromise;
  await expect(page.getByTestId("app-shell")).toHaveAttribute("data-document-id", docB.id);
  await expect.poll(async () => (await workspaceSnapshot(page)).document?.id).toBe(docB.id);
});

test("an edit prepares, waits for approval and redraws to the next revision", async ({
  page,
  request,
}) => {
  const seeded = await createDocument(request, "E2E NL edit redraw");
  const doc = routeDocument(page, seeded, new Map([[1, ELEMENTS_R1], [2, ELEMENTS_R2]]));
  doc.revision = 1;
  await doc.install();

  let currentRevision = 1;
  // Undo/redo keep the content-history contract: the restored content lands on a NEW
  // revision carrying the restored revision's semantic-source companion.
  let sourceRevision = 1;
  let sourceDigest = DIGEST("e");
  const editBodies: Array<Record<string, unknown>> = [];
  await page.route("**/agent/text-edit", async (route) => {
    const body = route.request().postDataJSON() as Record<string, unknown>;
    editBodies.push(body);
    if (body.approval_id) {
      doc.revision = 2;
      currentRevision = 2;
      sourceRevision = 2;
      sourceDigest = DIGEST("f");
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          ...COMMITTED_RESULT,
          document_id: seeded.id,
          revision: 2,
          spec_digest: DIGEST("f"),
          edited_from_revision: 1,
          edited_from_spec_digest: DIGEST("e"),
          replaced_from_materialization_digest: DIGEST("d"),
          spec: {
            ...SPEC,
            entities: [
              ...SPEC.entities,
              { engineering_id: "el_V_102", tag: "V-102", name: "缓冲罐", symbol_key: "buffer_tank" },
            ],
          },
        }),
      });
      return;
    }
    if (body.dry_run) {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          ...PREVIEW_RESULT,
          document_id: seeded.id,
          edited_from_revision: 1,
          edited_from_spec_digest: DIGEST("e"),
          replaced_from_materialization_digest: DIGEST("d"),
        }),
      });
      return;
    }
    await route.fulfill({
      status: 202,
      contentType: "application/json",
      body: JSON.stringify({
        ...PREVIEW_RESULT,
        document_id: seeded.id,
        approval_id: "ap_edit_1",
        approval_required: true,
        approval_intent: { ...DRAW_INTENT, workflow: "nl-text-edit", expected_revision: 1, edited_from_revision: 1, edited_from_spec_digest: DIGEST("e") },
        edited_from_revision: 1,
        edited_from_spec_digest: DIGEST("e"),
        replaced_from_materialization_digest: DIGEST("d"),
      }),
    });
  });
  await page.route("**/agent/approvals/ap_edit_1/resolve", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ id: "ap_edit_1", status: "approved" }),
    });
  });
  await page.route(`**/documents/${seeded.id}/nl-source`, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        document_id: seeded.id,
        available: true,
        revision: sourceRevision,
        spec_digest: sourceDigest,
      }),
    });
  });
  await page.route(new RegExp(`/documents/${seeded.id}/undo`), async (route) => {
    currentRevision += 1;
    sourceRevision = currentRevision;
    sourceDigest = DIGEST("e");
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ ...seeded, revision: currentRevision, elements: ELEMENTS_R1 }),
    });
  });
  await page.route(new RegExp(`/documents/${seeded.id}/redo`), async (route) => {
    currentRevision += 1;
    sourceRevision = currentRevision;
    sourceDigest = DIGEST("f");
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ ...seeded, revision: currentRevision, elements: ELEMENTS_R2 }),
    });
  });

  await openDocument(page, seeded.id);
  await openProviderSettings(page);

  await expect(page.locator(".nl-source-badge")).toContainText("语义源 r1");
  await page.getByRole("textbox", { name: "自然语言一句话出图" }).fill("再添加一个缓冲罐 V-102");
  await page.getByRole("button", { name: "改图", exact: true }).click();

  const pending = page.locator(".nl-approval");
  await expect(pending).toContainText("改图");
  await expect(pending).toContainText("自 r1 整图重画");
  await expect(pending).toContainText(DIGEST("d").slice(0, 16));

  await page.getByRole("button", { name: "确认写入" }).click();
  await expect.poll(() => editBodies.length).toBe(2);
  expect(editBodies[1].approval_id).toBe("ap_edit_1");
  expect(editBodies[1].expected_revision).toBe(1);
  expect(editBodies[1].base_spec_digest).toBe(DIGEST("e"));

  const result = page.locator(".nl-draw-result");
  await expect(result).toContainText("已画入 r2");
  await expect(result).toContainText("3 台设备");
  await expect(page.locator(".sync-badge")).toContainText("已同步至 r2");
  await expect(page.locator(".nl-source-badge")).toContainText("语义源 r2");
  await expect.poll(async () => (await workspaceSnapshot(page)).document?.elements?.length).toBe(3);

  // Undo refreshes the source to the current revision; the next edit binds those coordinates.
  await page.getByRole("button", { name: "撤销" }).click();
  await expect(page.locator(".nl-source-badge")).toContainText("语义源 r3");
  await page.getByRole("textbox", { name: "自然语言一句话出图" }).fill("把 V-102 改回 V-101 旁边");
  await page.getByRole("button", { name: "预览改图" }).click();
  await expect.poll(() => editBodies.length).toBe(3);
  expect(editBodies[2].expected_revision).toBe(3);
  expect(editBodies[2].base_spec_digest).toBe(DIGEST("e"));
  expect(editBodies[2].dry_run).toBe(true);

  // Redo refreshes again and the source follows the current revision.
  await page.getByRole("button", { name: "重做" }).click();
  await expect(page.locator(".nl-source-badge")).toContainText("语义源 r4");
});

test("a partial plan is refused with its receipt and changes nothing", async ({ page, request }) => {
  const seeded = await createDocument(request, "E2E NL draw partial");
  await openDocument(page, seeded.id);
  await openProviderSettings(page);

  await page.route("**/agent/text-plan", async (route) => {
    await route.fulfill({
      status: 422,
      contentType: "application/json",
      body: JSON.stringify({
        detail: {
          code: "typesafe_spec_partial",
          completeness: "partial",
          sentence: SENTENCE,
          skipped: [],
          unknown_tags: [],
          undelivered: [
            "「燃料盐泵」（位号 P-101）没有被兑现。",
            "「把 V-101 接到 P-101」没有被兑现。",
          ],
          requirements: PARTIAL_REQUIREMENTS,
        },
      }),
    });
  });

  await page.getByRole("textbox", { name: "自然语言一句话出图" }).fill(SENTENCE);
  await page.getByRole("button", { name: "生成图纸" }).click();

  const error = page.locator(".nl-draw .provider-model-status.error");
  await expect(error).toContainText("只兑现了一部分");
  await expect(error).toContainText("P-101");
  const ledger = page.locator(".nl-draw .nl-requirements");
  await expect(ledger.locator("summary")).toContainText("待确认 1");
  await ledger.locator("summary").click();
  await expect(ledger).toContainText("添加一台燃料盐泵 P-101");
  await expect(ledger).toContainText("symbol_choice_unresolved");
  await expect(ledger).toContainText("no_connection_candidate");
  await expect(ledger).toContainText("未兑现");
  await expect(page.locator(".nl-draw-result")).toHaveCount(0);
  await expect(page.locator(".sync-badge")).not.toContainText("已同步至 r1");
});

test("a refused draw says why and changes nothing", async ({ page, request }) => {
  const seeded = await createDocument(request, "E2E NL draw refused");
  await openDocument(page, seeded.id);
  await openProviderSettings(page);

  await page.route("**/agent/text-plan", async (route) => {
    await route.fulfill({
      status: 409,
      contentType: "application/json",
      body: JSON.stringify({
        detail:
          "document already holds 4 element(s) and this layout did not decide them: " +
          "an add-only materialization appends a whole drawing, so a non-empty target " +
          "would be a merge that only shows up later",
      }),
    });
  });

  await page.getByRole("textbox", { name: "自然语言一句话出图" }).fill(SENTENCE);
  await page.getByRole("button", { name: "生成图纸" }).click();

  const error = page.locator(".nl-draw .provider-model-status.error");
  await expect(error).toContainText("non-empty target");
  await expect(page.locator(".nl-draw-result")).toHaveCount(0);
});

test("a commit-time port ambiguity renders the receipt and changes nothing", async ({
  page,
  request,
}) => {
  const seeded = await createDocument(request, "E2E NL draw ambiguity commit");
  await openDocument(page, seeded.id);
  await openProviderSettings(page);

  await page.route("**/agent/text-plan", async (route) => {
    await route.fulfill({
      status: 422,
      contentType: "application/json",
      body: JSON.stringify({
        detail: {
          code: "port_ambiguity",
          completeness: "partial",
          sentence: SENTENCE,
          skipped: [],
          unknown_tags: [],
          undelivered: ["「把 P-101 接到 V-101」没有被兑现。"],
          catalog_gaps: [],
          port_ambiguities: [PORT_RECEIPT],
          requirements: [...REQUIREMENTS, PORT_REQUIREMENT],
        },
      }),
    });
  });

  await page.getByRole("textbox", { name: "自然语言一句话出图" }).fill(SENTENCE);
  await page.getByRole("button", { name: "生成图纸" }).click();

  const error = page.locator(".nl-draw .provider-model-status.error");
  await expect(error).toContainText("管口");
  const ledger = page.locator(".nl-draw .nl-requirements");
  await expect(ledger.locator("summary")).toContainText("待确认 1");
  await ledger.locator("summary").click();
  await expect(ledger).toContainText("把 P-101 接到 V-101");
  await expect(ledger).toContainText("port_ambiguity");
  await expect(ledger).toContainText("V-101");
  const receipt = page.locator(".nl-port-ambiguity");
  await expect(receipt).toContainText("把 P-101 接到 V-101");
  await expect(receipt).toContainText("V-101");
  await expect(receipt).toContainText("进口");
  await expect(receipt).toContainText("顶部管口");
  await expect(receipt).toContainText("唯一");
  await expect(page.locator(".nl-approval")).toHaveCount(0);
  await expect(page.locator(".nl-draw-result")).toHaveCount(0);
  await expect(page.locator(".sync-badge")).not.toContainText("已同步至 r1");
});

test("switching documents drops the old source immediately and never adopts its late response", async ({
  page,
  request,
}) => {
  const docA = await createDocument(request, "E2E NL source A");
  const docB = await createDocument(request, "E2E NL source B");
  const revisionsA = new Map([[1, ELEMENTS_R1]]);
  let revisionA = 1;
  await page.route(`**/documents/${docA.id}`, async (route) => {
    if (route.request().method() !== "GET") {
      await route.fallback();
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ ...docA, revision: revisionA, elements: revisionsA.get(revisionA) ?? [] }),
    });
  });
  // Document A's source answers slowly; if the client leaks it into document B the
  // edit buttons under B would light up after the delay.
  await page.route(`**/documents/${docA.id}/nl-source`, async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 900));
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ document_id: docA.id, available: true, revision: 1, spec_digest: DIGEST("e") }),
    });
  });
  await page.route(`**/documents/${docB.id}/nl-source`, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ document_id: docB.id, available: false, revision: null, spec_digest: "" }),
    });
  });

  // Switch through the bridge without a reload: loadWorkspace auto-opens documents[0]
  // on every page load, which would race a second goto-based open.
  const switchDocument = async (id: string) => {
    await page.evaluate((documentId) => window.__PID_AGENT_E2E__!.openDocument(documentId), id);
    await expect(page.getByTestId("app-shell")).toHaveAttribute("data-document-id", id);
  };

  await openDocument(page, docA.id);
  await openProviderSettings(page);
  await switchDocument(docB.id);

  const editButton = page.getByRole("button", { name: "改图", exact: true });
  const previewEditButton = page.getByRole("button", { name: "预览改图" });
  await expect(editButton).toBeDisabled();
  await expect(previewEditButton).toBeDisabled();
  await expect(page.locator(".nl-source-badge")).toContainText("无可用语义源");
  // Still disabled after document A's slow response has landed: no cross-document source.
  await page.waitForTimeout(1200);
  await expect(editButton).toBeDisabled();
  await expect(page.locator(".nl-source-badge")).toContainText("无可用语义源");

  await switchDocument(docA.id);
  await expect(page.locator(".nl-source-badge")).toContainText("语义源 r1");
  await page.getByRole("textbox", { name: "自然语言一句话出图" }).fill(SENTENCE);
  await expect(editButton).toBeEnabled();
});


test("a malformed requirement ledger is visibly rejected instead of partially displayed", async ({
  page,
  request,
}) => {
  const seeded = await createDocument(request, "E2E NL malformed requirements");
  await openDocument(page, seeded.id);
  await openProviderSettings(page);
  await page.route("**/agent/text-plan", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ...PREVIEW_RESULT,
        document_id: seeded.id,
        requirements: [REQUIREMENTS[0], { ...REQUIREMENTS[1], status: "complete" }],
      }),
    });
  });

  await page.getByRole("textbox", { name: "自然语言一句话出图" }).fill(SENTENCE);
  await page.getByRole("button", { name: "预览", exact: true }).click();

  const warning = page.locator(".nl-requirements-invalid");
  await expect(warning).toContainText("格式异常");
  await expect(warning).toContainText("可信");
  await expect(page.locator(".nl-requirements summary")).toHaveCount(0);
  await expect(page.locator("[data-requirement-id]")).toHaveCount(0);
});


test("a pending edit separates direct changes from one-hop connected equipment", async ({ page, request }) => {
  const seeded = await createDocument(request, "E2E NL impact scope");
  const connected = [
    ELEMENTS_R1[0],
    symbol("el_p_101", "centrifugal_pump", { x: 600, y: 220 }, 80, 70, "P-101"),
    connector(
      "line_1",
      [{ x: 290, y: 270 }, { x: 600, y: 270 }],
      { element_id: "el_v_101", port_id: "out", point: { x: 290, y: 270 } },
      { element_id: "el_p_101", port_id: "suction", point: { x: 600, y: 270 } },
    ),
    symbol("el_unrelated", "buffer_tank", { x: 900, y: 500 }, 90, 140, "V-999"),
  ];
  const doc = routeDocument(page, seeded, new Map([[1, connected]]));
  doc.revision = 1;
  await doc.install();
  await page.route(`**/documents/${seeded.id}/nl-source`, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        document_id: seeded.id,
        available: true,
        revision: 1,
        spec_digest: DIGEST("e"),
      }),
    });
  });
  await page.route("**/agent/text-edit", async (route) => {
    await route.fulfill({
      status: 202,
      contentType: "application/json",
      body: JSON.stringify({
        ...PREVIEW_RESULT,
        document_id: seeded.id,
        approval_id: "ap_impact",
        approval_required: true,
        approval_intent: {
          ...DRAW_INTENT,
          workflow: "nl-text-edit",
          expected_revision: 1,
          transaction: {
            expected_revision: 1,
            operations: [{
              op: "update_element",
              element_id: "line_1",
              patch: { points: [{ x: 290, y: 300 }, { x: 600, y: 300 }] },
            }],
          },
        },
        semantic_diff: {
          schema: "pid-agent.semantic-diff",
          version: 1,
          document_id: seeded.id,
          base_revision: 1,
          result_revision: 2,
          change_count: 1,
          engineering_change_count: 0,
          critical_change_count: 0,
          draft_edit_count: 1,
          truncated: false,
          changes: [{
            entity_kind: "pipeline",
            entity_id: "line_1",
            display_name: "L-LINE_1",
            action: "updated",
            change_types: ["rerouted"],
            summary: "Rerouted pipeline L-LINE_1",
            risk_hint: "draft_edit",
          }],
        },
      }),
    });
  });

  await openDocument(page, seeded.id);
  await openProviderSettings(page);
  await page.getByRole("textbox", { name: "自然语言一句话出图" }).fill("调整这条管线");
  await page.getByRole("button", { name: "改图", exact: true }).click();

  const impact = page.locator(".nl-impact-scope");
  await expect(impact).toBeVisible();
  await expect(impact.locator("summary")).toContainText("直接影响 1 项");
  await expect(impact.locator("summary")).toContainText("一跳关联 2 项");
  await impact.locator("summary").click();
  await expect(impact).toContainText("V-101");
  await expect(impact).toContainText("P-101");
  await expect(impact).not.toContainText("V-999");
  await expect(page.locator(".sync-badge")).not.toContainText("已同步至 r2");
});
