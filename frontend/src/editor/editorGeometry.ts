import type {
  ConnectorElement,
  Element,
  Point,
  SymbolDefinition,
  SymbolElement,
  SymbolPort,
} from "../types";
// Python 3.12 unicodedata 15.0.0, East_Asian_Width=W/F, as inclusive code-point ranges.
const WIDE_CODE_POINT_RANGES: ReadonlyArray<readonly [number, number]> = [
  [0x1100, 0x115F],
  [0x231A, 0x231B],
  [0x2329, 0x232A],
  [0x23E9, 0x23EC],
  [0x23F0, 0x23F0],
  [0x23F3, 0x23F3],
  [0x25FD, 0x25FE],
  [0x2614, 0x2615],
  [0x2648, 0x2653],
  [0x267F, 0x267F],
  [0x2693, 0x2693],
  [0x26A1, 0x26A1],
  [0x26AA, 0x26AB],
  [0x26BD, 0x26BE],
  [0x26C4, 0x26C5],
  [0x26CE, 0x26CE],
  [0x26D4, 0x26D4],
  [0x26EA, 0x26EA],
  [0x26F2, 0x26F3],
  [0x26F5, 0x26F5],
  [0x26FA, 0x26FA],
  [0x26FD, 0x26FD],
  [0x2705, 0x2705],
  [0x270A, 0x270B],
  [0x2728, 0x2728],
  [0x274C, 0x274C],
  [0x274E, 0x274E],
  [0x2753, 0x2755],
  [0x2757, 0x2757],
  [0x2795, 0x2797],
  [0x27B0, 0x27B0],
  [0x27BF, 0x27BF],
  [0x2B1B, 0x2B1C],
  [0x2B50, 0x2B50],
  [0x2B55, 0x2B55],
  [0x2E80, 0x2E99],
  [0x2E9B, 0x2EF3],
  [0x2F00, 0x2FD5],
  [0x2FF0, 0x2FFB],
  [0x3000, 0x303E],
  [0x3041, 0x3096],
  [0x3099, 0x30FF],
  [0x3105, 0x312F],
  [0x3131, 0x318E],
  [0x3190, 0x31E3],
  [0x31F0, 0x321E],
  [0x3220, 0x3247],
  [0x3250, 0x4DBF],
  [0x4E00, 0xA48C],
  [0xA490, 0xA4C6],
  [0xA960, 0xA97C],
  [0xAC00, 0xD7A3],
  [0xF900, 0xFAFF],
  [0xFE10, 0xFE19],
  [0xFE30, 0xFE52],
  [0xFE54, 0xFE66],
  [0xFE68, 0xFE6B],
  [0xFF01, 0xFF60],
  [0xFFE0, 0xFFE6],
  [0x16FE0, 0x16FE4],
  [0x16FF0, 0x16FF1],
  [0x17000, 0x187F7],
  [0x18800, 0x18CD5],
  [0x18D00, 0x18D08],
  [0x1AFF0, 0x1AFF3],
  [0x1AFF5, 0x1AFFB],
  [0x1AFFD, 0x1AFFE],
  [0x1B000, 0x1B122],
  [0x1B132, 0x1B132],
  [0x1B150, 0x1B152],
  [0x1B155, 0x1B155],
  [0x1B164, 0x1B167],
  [0x1B170, 0x1B2FB],
  [0x1F004, 0x1F004],
  [0x1F0CF, 0x1F0CF],
  [0x1F18E, 0x1F18E],
  [0x1F191, 0x1F19A],
  [0x1F200, 0x1F202],
  [0x1F210, 0x1F23B],
  [0x1F240, 0x1F248],
  [0x1F250, 0x1F251],
  [0x1F260, 0x1F265],
  [0x1F300, 0x1F320],
  [0x1F32D, 0x1F335],
  [0x1F337, 0x1F37C],
  [0x1F37E, 0x1F393],
  [0x1F3A0, 0x1F3CA],
  [0x1F3CF, 0x1F3D3],
  [0x1F3E0, 0x1F3F0],
  [0x1F3F4, 0x1F3F4],
  [0x1F3F8, 0x1F43E],
  [0x1F440, 0x1F440],
  [0x1F442, 0x1F4FC],
  [0x1F4FF, 0x1F53D],
  [0x1F54B, 0x1F54E],
  [0x1F550, 0x1F567],
  [0x1F57A, 0x1F57A],
  [0x1F595, 0x1F596],
  [0x1F5A4, 0x1F5A4],
  [0x1F5FB, 0x1F64F],
  [0x1F680, 0x1F6C5],
  [0x1F6CC, 0x1F6CC],
  [0x1F6D0, 0x1F6D2],
  [0x1F6D5, 0x1F6D7],
  [0x1F6DC, 0x1F6DF],
  [0x1F6EB, 0x1F6EC],
  [0x1F6F4, 0x1F6FC],
  [0x1F7E0, 0x1F7EB],
  [0x1F7F0, 0x1F7F0],
  [0x1F90C, 0x1F93A],
  [0x1F93C, 0x1F945],
  [0x1F947, 0x1F9FF],
  [0x1FA70, 0x1FA7C],
  [0x1FA80, 0x1FA88],
  [0x1FA90, 0x1FABD],
  [0x1FABF, 0x1FAC5],
  [0x1FACE, 0x1FADB],
  [0x1FAE0, 0x1FAE8],
  [0x1FAF0, 0x1FAF8],
  [0x20000, 0x2FFFD],
  [0x30000, 0x3FFFD],
];

function isWideCodePoint(codePoint: number): boolean {
  let low = 0;
  let high = WIDE_CODE_POINT_RANGES.length - 1;
  while (low <= high) {
    const middle = (low + high) >> 1;
    const [start, end] = WIDE_CODE_POINT_RANGES[middle];
    if (codePoint < start) high = middle - 1;
    else if (codePoint > end) low = middle + 1;
    else return true;
  }
  return false;
}
const EPSILON = 1e-6;

function dedupePoints(points: Point[]): Point[] {
  return points.filter((point, index) => index === 0 || Math.abs(point.x - points[index - 1].x) > EPSILON || Math.abs(point.y - points[index - 1].y) > EPSILON);
}

export type Rect = { x1: number; y1: number; x2: number; y2: number };
export type AlignmentGuide = { axis: "x" | "y"; value: number; source: "edge" | "center" | "equidistant" };
export type AlignmentMode = "left" | "center" | "right" | "top" | "middle" | "bottom";
export type DistributionAxis = "horizontal" | "vertical";
export type Translation = { id: string; dx: number; dy: number };

export type InlineInsertionPlan = {
  rotation: number;
  position: Point;
  firstPort: SymbolPort;
  secondPort: SymbolPort;
  firstPoint: Point;
  secondPoint: Point;
  segmentIndex: number;
};

export type InlineInsertionResult =
  | { ok: true; plan: InlineInsertionPlan }
  | { ok: false; reason: string };

function rectCenter(rect: Rect): Point {
  return { x: (rect.x1 + rect.x2) / 2, y: (rect.y1 + rect.y2) / 2 };
}

export function rectForElement(element: Element): Rect {
  if (element.type === "symbol") {
    const center = { x: element.width / 2, y: element.height / 2 };
    const angle = element.rotation * Math.PI / 180;
    const corners = [
      { x: 0, y: 0 },
      { x: element.width, y: 0 },
      { x: element.width, y: element.height },
      { x: 0, y: element.height },
    ].map((point) => {
      const dx = point.x - center.x;
      const dy = point.y - center.y;
      return {
        x: element.position.x + center.x + dx * Math.cos(angle) - dy * Math.sin(angle),
        y: element.position.y + center.y + dx * Math.sin(angle) + dy * Math.cos(angle),
      };
    });
    const xs = corners.map((point) => point.x);
    const ys = corners.map((point) => point.y);
    return { x1: Math.min(...xs), y1: Math.min(...ys), x2: Math.max(...xs), y2: Math.max(...ys) };
  }
  if (element.type === "junction") {
    return {
      x1: element.position.x - element.radius,
      y1: element.position.y - element.radius,
      x2: element.position.x + element.radius,
      y2: element.position.y + element.radius,
    };
  }
  if (element.type === "text") {
    const lines = element.text.split("\n");
    const width = Math.max(...lines.map((line) => Math.max(element.font_size, Array.from(line).reduce((sum, character) => (
      sum + (isWideCodePoint(character.codePointAt(0) ?? 0) ? element.font_size : element.font_size * 0.6)
    ), 0))));
    const offset = element.anchor === "middle" ? width / 2 : element.anchor === "end" ? width : 0;
    const local = {
      x1: element.position.x - offset,
      y1: element.position.y - element.font_size,
      x2: element.position.x - offset + width,
      y2: element.position.y + element.font_size * (0.3 + (lines.length - 1) * 1.35),
    };
    const rawRotation = element.metadata.rotation;
    if (typeof rawRotation === "number" && Math.abs(rawRotation) > EPSILON) {
      const rad = (rawRotation * Math.PI) / 180;
      const cos = Math.cos(rad);
      const sin = Math.sin(rad);
      const corners = [
        { x: local.x1, y: local.y1 },
        { x: local.x2, y: local.y1 },
        { x: local.x2, y: local.y2 },
        { x: local.x1, y: local.y2 },
      ].map((pt) => {
        const dx = pt.x - element.position.x;
        const dy = pt.y - element.position.y;
        return {
          x: element.position.x + dx * cos - dy * sin,
          y: element.position.y + dx * sin + dy * cos,
        };
      });
      const xs = corners.map((pt) => pt.x);
      const ys = corners.map((pt) => pt.y);
      return { x1: Math.min(...xs), y1: Math.min(...ys), x2: Math.max(...xs), y2: Math.max(...ys) };
    }
    return local;
  }
  if (element.type === "rectangle") {
    return { x1: element.x, y1: element.y, x2: element.x + element.width, y2: element.y + element.height };
  }
  if (element.type === "circle") {
    return {
      x1: element.center.x - element.radius,
      y1: element.center.y - element.radius,
      x2: element.center.x + element.radius,
      y2: element.center.y + element.radius,
    };
  }
  if (element.type === "line") {
    return {
      x1: Math.min(element.start.x, element.end.x),
      y1: Math.min(element.start.y, element.end.y),
      x2: Math.max(element.start.x, element.end.x),
      y2: Math.max(element.start.y, element.end.y),
    };
  }
  const xs = element.points.map((point) => point.x);
  const ys = element.points.map((point) => point.y);
  return { x1: Math.min(...xs), y1: Math.min(...ys), x2: Math.max(...xs), y2: Math.max(...ys) };
}

export function unionRects(rects: Rect[]): Rect | null {
  if (!rects.length) return null;
  return rects.reduce((result, rect) => ({
    x1: Math.min(result.x1, rect.x1),
    y1: Math.min(result.y1, rect.y1),
    x2: Math.max(result.x2, rect.x2),
    y2: Math.max(result.y2, rect.y2),
  }));
}

function shiftedRect(rect: Rect, dx: number, dy: number): Rect {
  return { x1: rect.x1 + dx, y1: rect.y1 + dy, x2: rect.x2 + dx, y2: rect.y2 + dy };
}

function axisAnchors(rect: Rect, axis: "x" | "y"): Array<{ value: number; source: "edge" | "center" }> {
  if (axis === "x") {
    return [
      { value: rect.x1, source: "edge" },
      { value: (rect.x1 + rect.x2) / 2, source: "center" },
      { value: rect.x2, source: "edge" },
    ];
  }
  return [
    { value: rect.y1, source: "edge" },
    { value: (rect.y1 + rect.y2) / 2, source: "center" },
    { value: rect.y2, source: "edge" },
  ];
}

export function snapSelectionToGuides(
  movingRects: Rect[],
  targetRects: Rect[],
  dx: number,
  dy: number,
  tolerance: number,
): { dx: number; dy: number; guides: AlignmentGuide[] } {
  const moving = unionRects(movingRects);
  if (!moving || !targetRects.length) return { dx, dy, guides: [] };
  const shifted = shiftedRect(moving, dx, dy);
  const result = { dx, dy, guides: [] as AlignmentGuide[] };

  for (const axis of ["x", "y"] as const) {
    const movingAnchors = axisAnchors(shifted, axis);
    let best: { correction: number; guide: AlignmentGuide } | null = null;
    for (const target of targetRects) {
      for (const targetAnchor of axisAnchors(target, axis)) {
        for (const movingAnchor of movingAnchors) {
          const correction = targetAnchor.value - movingAnchor.value;
          if (Math.abs(correction) > tolerance) continue;
          if (!best || Math.abs(correction) < Math.abs(best.correction)) {
            best = {
              correction,
              guide: {
                axis,
                value: targetAnchor.value,
                source: targetAnchor.source === "center" || movingAnchor.source === "center" ? "center" : "edge",
              },
            };
          }
        }
      }
    }
    if (!best && targetRects.length >= 2) {
      const movingCenter = axis === "x" ? (shifted.x1 + shifted.x2) / 2 : (shifted.y1 + shifted.y2) / 2;
      const targetCenters = targetRects.map((r) => axis === "x" ? (r.x1 + r.x2) / 2 : (r.y1 + r.y2) / 2).sort((a, b) => a - b);
      for (let i = 0; i < targetCenters.length - 1; i += 1) {
        const c1 = targetCenters[i];
        const c2 = targetCenters[i + 1];
        const dist = c2 - c1;
        const candidates = [c1 - dist, c2 + dist, (c1 + c2) / 2];
        for (const cand of candidates) {
          const correction = cand - movingCenter;
          if (Math.abs(correction) <= tolerance && (!best || Math.abs(correction) < Math.abs(best.correction))) {
            best = {
              correction,
              guide: {
                axis,
                value: cand,
                source: "equidistant",
              },
            };
          }
        }
      }
    }
    if (!best) continue;
    if (axis === "x") result.dx += best.correction;
    else result.dy += best.correction;
    result.guides.push(best.guide);
  }
  return result;
}

export function snapPointToGuides(
  point: Point,
  targetRects: Rect[],
  tolerance: number,
): { point: Point; guides: AlignmentGuide[] } {
  if (!targetRects.length) return { point, guides: [] };
  let px = point.x;
  let py = point.y;
  const guides: AlignmentGuide[] = [];

  for (const axis of ["x", "y"] as const) {
    const val = axis === "x" ? px : py;
    let best: { correction: number; guide: AlignmentGuide } | null = null;
    for (const target of targetRects) {
      for (const targetAnchor of axisAnchors(target, axis)) {
        const correction = targetAnchor.value - val;
        if (Math.abs(correction) > tolerance) continue;
        if (!best || Math.abs(correction) < Math.abs(best.correction)) {
          best = {
            correction,
            guide: {
              axis,
              value: targetAnchor.value,
              source: targetAnchor.source,
            },
          };
        }
      }
    }
    if (best) {
      if (axis === "x") px += best.correction;
      else py += best.correction;
      guides.push(best.guide);
    }
  }
  return { point: { x: px, y: py }, guides };
}

export function alignmentTranslations(elements: Element[], mode: AlignmentMode): Translation[] {
  if (elements.length < 2) return [];
  const entries = elements.map((element) => ({ element, rect: rectForElement(element) }));
  const union = unionRects(entries.map((entry) => entry.rect));
  if (!union) return [];
  return entries.map(({ element, rect }) => {
    let dx = 0;
    let dy = 0;
    if (mode === "left") dx = union.x1 - rect.x1;
    if (mode === "center") dx = (union.x1 + union.x2 - rect.x1 - rect.x2) / 2;
    if (mode === "right") dx = union.x2 - rect.x2;
    if (mode === "top") dy = union.y1 - rect.y1;
    if (mode === "middle") dy = (union.y1 + union.y2 - rect.y1 - rect.y2) / 2;
    if (mode === "bottom") dy = union.y2 - rect.y2;
    return { id: element.id, dx, dy };
  });
}

export function distributionTranslations(elements: Element[], axis: DistributionAxis): Translation[] {
  if (elements.length < 3) return [];
  const entries = elements.map((element) => ({ element, center: rectCenter(rectForElement(element)) }));
  entries.sort((left, right) => axis === "horizontal" ? left.center.x - right.center.x : left.center.y - right.center.y);
  const first = axis === "horizontal" ? entries[0].center.x : entries[0].center.y;
  const last = axis === "horizontal" ? entries[entries.length - 1].center.x : entries[entries.length - 1].center.y;
  const interval = (last - first) / (entries.length - 1);
  return entries.map((entry, index) => {
    const current = axis === "horizontal" ? entry.center.x : entry.center.y;
    const delta = first + interval * index - current;
    return { id: entry.element.id, dx: axis === "horizontal" ? delta : 0, dy: axis === "vertical" ? delta : 0 };
  });
}

export function fitRectToAspect(rect: Rect, aspect: number, padding: number): { x: number; y: number; width: number; height: number } {
  const safeAspect = Math.max(aspect, EPSILON);
  const padded = {
    x1: rect.x1 - padding,
    y1: rect.y1 - padding,
    x2: rect.x2 + padding,
    y2: rect.y2 + padding,
  };
  let width = Math.max(padded.x2 - padded.x1, 1);
  let height = Math.max(padded.y2 - padded.y1, 1);
  const center = rectCenter(padded);
  if (width / height > safeAspect) height = width / safeAspect;
  else width = height * safeAspect;
  return { x: center.x - width / 2, y: center.y - height / 2, width, height };
}

function rotateLocal(point: Point, width: number, height: number, rotation: number): Point {
  const center = { x: width / 2, y: height / 2 };
  const angle = rotation * Math.PI / 180;
  const dx = point.x - center.x;
  const dy = point.y - center.y;
  return {
    x: center.x + dx * Math.cos(angle) - dy * Math.sin(angle),
    y: center.y + dx * Math.sin(angle) + dy * Math.cos(angle),
  };
}

function directionPenalty(first: SymbolPort, second: SymbolPort, connector: ConnectorElement): number {
  if (connector.flow_direction === "none") return 0;
  const expectedFirst = connector.flow_direction === "reverse" ? "out" : "in";
  const expectedSecond = connector.flow_direction === "reverse" ? "in" : "out";
  const portPenalty = (port: SymbolPort, expected: "in" | "out") => (
    port.direction === expected || port.direction === "bidirectional" ? 0 : 1
  );
  return portPenalty(first, expectedFirst) + portPenalty(second, expectedSecond);
}

export function evaluateInlineSymbolInsertion(
  symbol: SymbolElement,
  definition: SymbolDefinition,
  connector: ConnectorElement,
  segmentIndex: number,
  insertionPoint: Point,
  clearance: number,
): InlineInsertionResult {
  const ports = definition.ports.filter((port) => port.direction !== "none");
  if (ports.length !== 2) return { ok: false, reason: "仅支持恰好两个可连接端口的设备" };
  const start = connector.points[segmentIndex];
  const end = connector.points[segmentIndex + 1];
  if (!start || !end) return { ok: false, reason: "找不到目标管段" };
  const horizontal = Math.abs(start.y - end.y) <= EPSILON;
  const vertical = Math.abs(start.x - end.x) <= EPSILON;
  if (!horizontal && !vertical) return { ok: false, reason: "目标管段不是正交线段" };
  const segmentLength = Math.hypot(end.x - start.x, end.y - start.y);
  if (segmentLength <= clearance * 2) return { ok: false, reason: "目标管段过短，无法安全插入设备" };
  const direction = { x: (end.x - start.x) / segmentLength, y: (end.y - start.y) / segmentLength };
  const desiredProjection = (insertionPoint.x - start.x) * direction.x + (insertionPoint.y - start.y) * direction.y;
  const scaled = ports.map((port) => ({
    port,
    point: {
      x: port.x * symbol.width / definition.width,
      y: port.y * symbol.height / definition.height,
    },
  }));
  const candidates: Array<{ penalty: number; plan: InlineInsertionPlan }> = [];

  for (const rotation of [0, 90, 180, 270]) {
    const rotated = scaled.map((entry) => ({ ...entry, point: rotateLocal(entry.point, symbol.width, symbol.height, rotation) }));
    const midpoint = {
      x: (rotated[0].point.x + rotated[1].point.x) / 2,
      y: (rotated[0].point.y + rotated[1].point.y) / 2,
    };
    const relative = rotated.map((entry) => ({
      ...entry,
      projection: (entry.point.x - midpoint.x) * direction.x + (entry.point.y - midpoint.y) * direction.y,
      cross: horizontal ? entry.point.y - midpoint.y : entry.point.x - midpoint.x,
    }));
    if (relative.some((entry) => Math.abs(entry.cross) > EPSILON)) continue;
    relative.sort((left, right) => left.projection - right.projection);
    const minimumCenter = clearance - relative[0].projection;
    const maximumCenter = segmentLength - clearance - relative[1].projection;
    if (minimumCenter > maximumCenter) continue;
    if (desiredProjection < minimumCenter - EPSILON || desiredProjection > maximumCenter + EPSILON) continue;
    const centerPoint = {
      x: start.x + direction.x * desiredProjection,
      y: start.y + direction.y * desiredProjection,
    };
    const position = { x: centerPoint.x - midpoint.x, y: centerPoint.y - midpoint.y };
    const firstPoint = { x: position.x + relative[0].point.x, y: position.y + relative[0].point.y };
    const secondPoint = { x: position.x + relative[1].point.x, y: position.y + relative[1].point.y };
    candidates.push({
      penalty: directionPenalty(relative[0].port, relative[1].port, connector) * 10 + rotation / 90,
      plan: {
        rotation,
        position,
        firstPort: relative[0].port,
        secondPort: relative[1].port,
        firstPoint,
        secondPoint,
        segmentIndex,
      },
    });
  }

  if (!candidates.length) return { ok: false, reason: "设备端口方向与目标管段不兼容，或插入点离端点过近" };
  candidates.sort((left, right) => left.penalty - right.penalty);
  return { ok: true, plan: candidates[0].plan };
}

export function splitInlineConnectorPoints(
  connector: ConnectorElement,
  plan: InlineInsertionPlan,
): { first: Point[]; second: Point[] } {
  return {
    first: dedupePoints([...connector.points.slice(0, plan.segmentIndex + 1), plan.firstPoint]),
    second: dedupePoints([plan.secondPoint, ...connector.points.slice(plan.segmentIndex + 1)]),
  };
}

export function shiftPoint(point: Point, dx: number, dy: number): Point {
  return { x: point.x + dx, y: point.y + dy };
}

export function translateElement(element: Element, dx: number, dy: number): Element {
  const clone = structuredClone(element);
  if (clone.type === "line") {
    clone.start = shiftPoint(clone.start, dx, dy);
    clone.end = shiftPoint(clone.end, dx, dy);
  } else if (clone.type === "rectangle") {
    clone.x += dx;
    clone.y += dy;
  } else if (clone.type === "circle") {
    clone.center = shiftPoint(clone.center, dx, dy);
  } else if (clone.type === "text" || clone.type === "symbol" || clone.type === "junction") {
    clone.position = shiftPoint(clone.position, dx, dy);
  } else {
    clone.points = clone.points.map((point) => shiftPoint(point, dx, dy));
    if (clone.type === "connector") {
      if (clone.source && !clone.source.element_id) clone.source.point = shiftPoint(clone.source.point, dx, dy);
      if (clone.target && !clone.target.element_id) clone.target.point = shiftPoint(clone.target.point, dx, dy);
      const locked = clone.metadata.locked_route_points;
      if (Array.isArray(locked)) {
        clone.metadata = {
          ...clone.metadata,
          locked_route_points: locked.map((value) => {
            if (!value || typeof value !== "object") return value;
            const point = value as { x?: unknown; y?: unknown };
            return typeof point.x === "number" && typeof point.y === "number"
              ? shiftPoint({ x: point.x, y: point.y }, dx, dy)
              : value;
          }),
        };
      }
    }
  }
  return clone;
}

export function updatePatch(element: Element): Record<string, unknown> {
  if (element.type === "line") return { start: element.start, end: element.end };
  if (element.type === "rectangle") return { x: element.x, y: element.y };
  if (element.type === "circle") return { center: element.center };
  if (element.type === "text" || element.type === "symbol" || element.type === "junction") return { position: element.position };
  if (element.type === "connector") return { points: element.points, source: element.source, target: element.target, routing: element.routing, metadata: element.metadata };
  return { points: element.points };
}
