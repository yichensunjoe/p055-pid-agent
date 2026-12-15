import { expect, test } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { API_ROOT, openDocument, resetDocuments } from "./fixtures";

test.use({
  viewport: { width: 1800, height: 1120 },
  deviceScaleFactor: 2,
});

test.beforeEach(async ({ request }) => {
  await resetDocuments(request);
});

test("renders a full DTTN A0 off-gas P&ID sheet cleanly in the interactive Web Canvas", async ({
  page,
  request,
}) => {
  let documentId = "";
  const prebuiltSpecPath = process.env.DTTN_SHOWCASE_DRAW_SPEC_JSON;
  const drawSpecPayload = prebuiltSpecPath
    ? JSON.parse(await readFile(prebuiltSpecPath, "utf-8"))
    : {
        name: "反应堆尾气处理系统管道和仪表流程图（P&ID，初设版）（第1/2张）",
        task_id: "e2e-dttn-offgas-a0",
        paper_size: "A0",
        title_block: {
          project_name: "300 MWe 双流体钍基熔盐堆核能示范工程",
          project_code: "DTTN-300",
          sub_item_code: "OGS",
          specialty: "工艺/仪表",
          stage: "初步设计",
          drawing_number: "DTTN-300-OGS-PID-001",
          revision: "A",
          sheet_number: "1",
          sheet_total: "2",
          scale: "N/A",
          confidentiality: "无",
        },
        revisions: [
          {
            rev: "A",
            date: "2026.12",
            status: "PRE",
            qc: "—",
            description: "初设版院标化重构发布",
            approved_by: "—",
          },
        ],
        general_notes: [
          "空心白阀表示常开（NO），实心黑阀表示常闭排凝或旁路阀（NC）。",
        ],
        skid_groups: [
          {
            group_id: "pk_101",
            title: "PK-101 无油膜式压缩增压成套撬块",
            member_ids: ["hv_no", "comp"],
          },
        ],
        interfaces: [
          { entity_id: "opc_in", direction: "in", destination: "燃料盐气空间来气 /000.16K" },
          { entity_id: "opc_out", direction: "out", destination: "去加压衰变箱组 /002.15K" },
        ],
        pipe_notes: {
          c_in: "双层套管（E-1）电伴热（H1）来气总管",
          c_v_scb: "洗涤塔进气主干管",
          c_scb_pica: "洗涤塔顶DCS压力调节测点",
          c_scb_dv: "洗涤塔底常闭排凝阀支管",
          c_scb_comp: "膜压机组吸气主干管",
          c_comp_out: "膜压机组高压排气总管",
        },
        spec: {
          systems: [{ system_id: "ogs", name: "尾气前段" }],
          entities: [
            { engineering_id: "opc_in", kind: "equipment", system_id: "ogs", tag: "IN-101", name: "来气口", symbol_key: "off_page_connector_in" },
            { engineering_id: "hv_no", kind: "equipment", system_id: "ogs", tag: "HV-101", name: "常开隔离阀", symbol_key: "globe_valve" },
            { engineering_id: "scb", kind: "equipment", system_id: "ogs", tag: "C-101", name: "熔融碱洗涤塔", symbol_key: "separator_vessel" },
            { engineering_id: "pica", kind: "instrument", system_id: "ogs", tag: "PICA-105", name: "塔顶压力调节", symbol_key: "pressure_indicator" },
            { engineering_id: "dv_nc", kind: "equipment", system_id: "ogs", tag: "DV-101", name: "常闭排凝阀NC", symbol_key: "globe_valve" },
            { engineering_id: "comp", kind: "equipment", system_id: "ogs", tag: "K-101A", name: "无油膜式压缩机", symbol_key: "dwg_gas_membrane_compressor" },
            { engineering_id: "opc_out", kind: "equipment", system_id: "ogs", tag: "OUT-101", name: "出气口", symbol_key: "off_page_connector_out" },
          ],
          connections: [
            { engineering_id: "c_in", source_engineering_id: "opc_in", source_port_id: "process", target_engineering_id: "hv_no", target_port_id: "in", nominal_diameter: "DN65", tag: "PL-101 E-1 H1" },
            { engineering_id: "c_v_scb", source_engineering_id: "hv_no", source_port_id: "out", target_engineering_id: "scb", target_port_id: "feed", tag: "PL-101A" },
            { engineering_id: "c_scb_pica", source_engineering_id: "scb", source_port_id: "gas_out", target_engineering_id: "pica", target_port_id: "process" },
            { engineering_id: "c_scb_dv", source_engineering_id: "scb", source_port_id: "liquid_out", target_engineering_id: "dv_nc", target_port_id: "in", medium: "drain", tag: "DR-101" },
            { engineering_id: "c_scb_comp", source_engineering_id: "scb", source_port_id: "side_out", target_engineering_id: "comp", target_port_id: "connection_1", nominal_diameter: "DN50", tag: "PL-102" },
            { engineering_id: "c_comp_out", source_engineering_id: "comp", source_port_id: "connection_2", target_engineering_id: "opc_out", target_port_id: "process", nominal_diameter: "DN50", tag: "PL-103" },
          ],
          layout_intent: { primary_flow_direction: "left_to_right" },
        },
      };

  const created = await request.post(`${API_ROOT}/agent/draw-spec`, {
    data: drawSpecPayload,
  });
  expect(created.ok(), await created.text()).toBeTruthy();
  documentId = ((await created.json()) as { document_id: string }).document_id;

  expect(documentId).toBeTruthy();
  await openDocument(page, documentId);
  await page.getByRole("button", { name: "适应全部" }).click();

  const canvas = page.getByTestId("editor-canvas");
  await expect(canvas).toContainText("国家电投 SPIC");
  await expect(canvas).toContainText("电投钍能 DTTN");
  await expect(canvas).toContainText("PICA");
  await expect(canvas.locator("[data-double-walled='true']").first()).toBeAttached();
  await expect(canvas.locator("[data-heat-traced-for]").first()).toBeAttached();

  const screenshotOut = process.env.DTTN_WEB_CANVAS_SCREENSHOT_PATH;
  if (screenshotOut) {
    const collapseMinimap = canvas.getByRole("button", { name: "折叠" });
    if (await collapseMinimap.count()) {
      await collapseMinimap.first().click();
    }
    await page.screenshot({ path: screenshotOut, fullPage: false });
  }
});
