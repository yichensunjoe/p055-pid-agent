import { expect, test } from "@playwright/test";
import { createDocument, getDocument, openDocument, resetDocuments, style, symbol } from "./fixtures";

test("the editor renders a multiline annotation as positioned SVG lines", async ({ page, request }) => {
  await resetDocuments(request);
  const document = await createDocument(request, "Multiline annotation", [
    {
      op: "add_element",
      element: {
        id: "note",
        type: "text",
        position: { x: 240, y: 180 },
        text: "第一行\n第二行",
        font_size: 12,
        anchor: "middle",
        layer_id: "layer_default",
        system_id: "system_default",
        style: { stroke: "#111827", fill: "none", stroke_width: 1.5, opacity: 1, dash: [] },
        name: "",
        metadata: {},
      },
    },
  ]);
  await openDocument(page, document.id);

  const text = page.getByTestId("editor-canvas").locator("text").filter({ hasText: "第一行" });
  await expect(text).toHaveCount(1);
  await expect(text.locator("tspan")).toHaveCount(2);
  await expect(text.locator("tspan").nth(1)).toHaveAttribute("dy", "16.2");
});


function textOperation(
  id: string,
  x: number,
  y: number,
  text: string,
  parentId?: string,
): Record<string, unknown> {
  return {
    op: "add_element",
    element: {
      id,
      type: "text",
      position: { x, y },
      text,
      font_size: 12,
      anchor: parentId ? "middle" : "start",
      layer_id: "layer_default",
      system_id: "system_default",
      style: style(),
      name: "",
      metadata: parentId ? { parent_element_id: parentId } : {},
    },
  };
}

test("drafting keeps long Chinese labels and boundary notes visibly separated", async ({ page, request }) => {
  await resetDocuments(request);
  const document = await createDocument(request, "Long annotation acceptance", [
    { op: "add_element", element: symbol("first", "ball_valve", { x: 160, y: 280 }, 60, 40, "") },
    { op: "add_element", element: symbol("second", "ball_valve", { x: 300, y: 280 }, 60, 40, "") },
    textOperation("first-label", 190, 350, "WQG-A-102A 高温干式过滤", "first"),
    textOperation("second-label", 330, 350, "WQG-A-102B 高温干式过滤（备用列）", "second"),
    textOperation("boundary-note", 100, 890, `底部注释：${"高温干式过滤与放射性包容边界。".repeat(16)}`),
  ]);
  await openDocument(page, document.id);
  await page.getByRole("tab", { name: "整理" }).click();
  await page.getByTestId("drafting-preview").click();
  await expect(page.getByTestId("drafting-preview-result")).toBeVisible();
  await expect(page.getByTestId("drafting-metrics")).toContainText("越界标注");
  await page.getByTestId("drafting-apply").click();
  await expect(page.getByTestId("drafting-preview-result")).toHaveCount(0);

  const applied = await getDocument(request, document.id);
  const textIds = ["first-label", "second-label", "boundary-note"];
  expect(applied.elements.find((item) => item.id === "first-label")?.text).toBe("WQG-A-102A 高温干式过滤");
  for (const id of ["second-label", "boundary-note"]) {
    const element = applied.elements.find((item) => item.id === id);
    expect(element?.text).toContain("\n");
    expect(await page.locator(`[data-element-id="${id}"] > text`).locator("tspan").count()).toBeGreaterThan(1);
  }

  const rendered = await page.getByTestId("editor-canvas").evaluate((svg, ids) => {
    const matrix = svg.getScreenCTM();
    if (!matrix) throw new Error("The editor canvas has no screen transform");
    const topLeft = new DOMPoint(0, 0).matrixTransform(matrix);
    const bottomRight = new DOMPoint(1600, 900).matrixTransform(matrix);
    const boxes = ids.map((id) => {
      const text = svg.querySelector(`[data-element-id="${id}"] > text`);
      if (!(text instanceof SVGGraphicsElement)) throw new Error(`Missing rendered text ${id}`);
      const box = text.getBoundingClientRect();
      return { id, left: box.left, right: box.right, top: box.top, bottom: box.bottom };
    });
    return {
      canvas: {
        left: Math.min(topLeft.x, bottomRight.x),
        right: Math.max(topLeft.x, bottomRight.x),
        top: Math.min(topLeft.y, bottomRight.y),
        bottom: Math.max(topLeft.y, bottomRight.y),
      },
      boxes,
    };
  }, textIds);
  for (const box of rendered.boxes) {
    expect(box.left, `${box.id} crosses the left canvas edge`).toBeGreaterThanOrEqual(rendered.canvas.left - 0.5);
    expect(box.right, `${box.id} crosses the right canvas edge`).toBeLessThanOrEqual(rendered.canvas.right + 0.5);
    expect(box.top, `${box.id} crosses the top canvas edge`).toBeGreaterThanOrEqual(rendered.canvas.top - 0.5);
    expect(box.bottom, `${box.id} crosses the bottom canvas edge`).toBeLessThanOrEqual(rendered.canvas.bottom + 0.5);
  }
  for (const [index, left] of rendered.boxes.entries()) {
    for (const right of rendered.boxes.slice(index + 1)) {
      const disjoint = left.right <= right.left || right.right <= left.left
        || left.bottom <= right.top || right.bottom <= left.top;
      expect(disjoint, `${left.id} overlaps ${right.id}`).toBe(true);
    }
  }

  await page.getByTestId("drafting-preview").click();
  await expect(page.getByTestId("drafting-preview-summary")).toContainText("无需改动");
  await expect(page.getByTestId("drafting-apply")).toBeDisabled();
});
