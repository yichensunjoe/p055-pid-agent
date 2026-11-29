import type { Document } from "./types";

// The governed two-phase NL write contract, as precise TypeScript types and pure helpers.
// The backend (Task 6) prepares a 202 pending approval carrying the exact intent; the
// client renders a human-readable receipt, resolves the approval explicitly, and re-sends
// the exact returned intent verbatim. Nothing here reaches the network.

export type PortAmbiguityCandidate = {
  port_id: string;
  name: string;
  direction: string;
  medium: string;
  side: string;
  selectors: string[];
};

export type PortAmbiguitySelector = {
  raw: string;
  predicates: Array<{ kind: string; value: string }>;
};

export type PortAmbiguity = {
  code: "port_ambiguity";
  reason: string;
  source_requirement: string;
  role: string;
  element_tag: string;
  symbol_key: string;
  selector: PortAmbiguitySelector | null;
  candidates: PortAmbiguityCandidate[];
  port_selector_contract_version?: string;
};

export type RequirementStatus = "fulfilled" | "undelivered" | "needs_confirmation" | "rejected";

export type RequirementLedgerEntry = {
  requirement_id: string;
  source_requirement: string;
  kind: string;
  status: RequirementStatus;
  reason_code: string;
  object_ids: string[];
  evidence: Record<string, unknown>;
};

const REQUIREMENT_STATUS_LABELS: Record<RequirementStatus, string> = {
  fulfilled: "已兑现",
  undelivered: "未兑现",
  needs_confirmation: "待确认",
  rejected: "已拒绝",
};

export type NlApprovalIntent = {
  schema: string;
  workflow: "nl-text-plan" | "nl-text-edit";
  expected_revision: number;
  transaction: Record<string, unknown>;
  spec: Record<string, unknown>;
  spec_digest: string;
  canonical_layout_digest: string;
  materialization_digest: string;
  layout_contract_version?: string;
  port_selector_contract_version?: string;
  edited_from_revision?: number | null;
  edited_from_spec_digest?: string;
  replaced_from_materialization_digest?: string;
};

export type NlWriteSurface = "nl-text-plan" | "nl-text-edit";

export type NlSourceCoordinates = {
  documentId: string;
  revision: number;
  specDigest: string;
};

const AMBIGUITY_REASON_LABELS: Record<string, string> = {
  missing_selector: "这句话没有指明管口",
  selector_no_match: "句子指明的管口没有匹配到兼容管口",
  selector_still_ambiguous: "句子指明的管口仍然对应多个候选",
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

export function readRequirements(value: unknown): RequirementLedgerEntry[] | null {
  if (value === undefined) return [];
  if (!Array.isArray(value)) return null;
  const parsed: RequirementLedgerEntry[] = [];
  const requirementIds = new Set<string>();
  for (const item of value) {
    if (!isRecord(item)) return null;
    if (typeof item.requirement_id !== "string" || !item.requirement_id.trim()) return null;
    if (requirementIds.has(item.requirement_id)) return null;
    if (typeof item.source_requirement !== "string" || !item.source_requirement.trim()) return null;
    if (typeof item.kind !== "string" || !item.kind.trim()) return null;
    if (typeof item.status !== "string" || !Object.hasOwn(REQUIREMENT_STATUS_LABELS, item.status)) return null;
    if (typeof item.reason_code !== "string") return null;
    if (!Array.isArray(item.object_ids) || !item.object_ids.every((id) => typeof id === "string")) return null;
    if (!isRecord(item.evidence)) return null;
    requirementIds.add(item.requirement_id);
    parsed.push({
      requirement_id: item.requirement_id,
      source_requirement: item.source_requirement,
      kind: item.kind,
      status: item.status as RequirementStatus,
      reason_code: item.reason_code,
      object_ids: [...item.object_ids],
      evidence: item.evidence,
    });
  }
  return parsed;
}

export function requirementStatusLabel(status: RequirementStatus): string {
  return REQUIREMENT_STATUS_LABELS[status];
}

export function requirementStatusCounts(
  requirements: RequirementLedgerEntry[],
): Record<RequirementStatus, number> {
  const counts: Record<RequirementStatus, number> = {
    fulfilled: 0,
    undelivered: 0,
    needs_confirmation: 0,
    rejected: 0,
  };
  for (const requirement of requirements) counts[requirement.status] += 1;
  return counts;
}

function readCandidate(value: unknown): PortAmbiguityCandidate | null {
  if (!isRecord(value)) return null;
  if (typeof value.port_id !== "string" || typeof value.name !== "string") return null;
  return {
    port_id: value.port_id,
    name: value.name,
    direction: typeof value.direction === "string" ? value.direction : "",
    medium: typeof value.medium === "string" ? value.medium : "",
    side: typeof value.side === "string" ? value.side : "",
    selectors: Array.isArray(value.selectors)
      ? value.selectors.filter((item): item is string => typeof item === "string")
      : [],
  };
}

// The receipt validates row by row: a malformed row is dropped, never half-rendered. The
// frozen backend schema guarantees every field; the guard only decides *whether* to show.
export function readPortAmbiguities(value: unknown): PortAmbiguity[] {
  if (!Array.isArray(value)) return [];
  const parsed: PortAmbiguity[] = [];
  for (const item of value) {
    if (!isRecord(item)) continue;
    if (item.code !== "port_ambiguity") continue;
    if (typeof item.reason !== "string" || typeof item.role !== "string") continue;
    if (!Array.isArray(item.candidates) || item.candidates.length === 0) continue;
    const candidates = item.candidates
      .map(readCandidate)
      .filter((candidate): candidate is PortAmbiguityCandidate => candidate !== null);
    if (candidates.length === 0) continue;
    const selector = isRecord(item.selector) && typeof item.selector.raw === "string"
      ? {
        raw: item.selector.raw,
        predicates: Array.isArray(item.selector.predicates)
          ? item.selector.predicates.filter(
            (predicate): predicate is { kind: string; value: string } => isRecord(predicate)
              && typeof predicate.kind === "string"
              && typeof predicate.value === "string",
          )
          : [],
      }
      : null;
    parsed.push({
      code: "port_ambiguity",
      reason: item.reason,
      source_requirement: typeof item.source_requirement === "string" ? item.source_requirement : "",
      role: item.role,
      element_tag: typeof item.element_tag === "string" ? item.element_tag : "",
      symbol_key: typeof item.symbol_key === "string" ? item.symbol_key : "",
      selector,
      candidates,
      port_selector_contract_version:
        typeof item.port_selector_contract_version === "string"
          ? item.port_selector_contract_version
          : undefined,
    });
  }
  return parsed;
}

const ROLE_LABELS: Record<string, string> = {
  source: "起点",
  target: "终点",
};

export function describePortAmbiguity(ambiguity: PortAmbiguity): string {
  const role = ROLE_LABELS[ambiguity.role] ?? ambiguity.role;
  const clause = ambiguity.source_requirement || "这条连接";
  const element = ambiguity.element_tag || ambiguity.symbol_key || "设备";
  const reason = AMBIGUITY_REASON_LABELS[ambiguity.reason] ?? ambiguity.reason;
  return `连接「${clause}」的${role}（${element}）：${reason}。`;
}

export function describePortCandidate(candidate: PortAmbiguityCandidate): string {
  const selectors = candidate.selectors.length ? ` · 可用指向：${candidate.selectors.join("、")}` : "";
  return `${candidate.port_id}${candidate.name ? `（${candidate.name}）` : ""} · ${candidate.direction}${selectors}`;
}

export function portAmbiguityRecovery(ambiguity: PortAmbiguity): string {
  const examples = ambiguity.candidates
    .flatMap((candidate) => candidate.selectors)
    .filter((selector, index, all) => all.indexOf(selector) === index)
    .slice(0, 3);
  if (ambiguity.reason === "selector_no_match" && ambiguity.selector?.raw) {
    return `句子中的管口指向「${ambiguity.selector.raw}」没有匹配到任何兼容管口，请换成候选支持的指向后重试。`;
  }
  if (ambiguity.reason === "selector_still_ambiguous" && ambiguity.selector?.raw) {
    return `句子中的管口指向「${ambiguity.selector.raw}」仍然对应多个候选，请换成更唯一的指向后重试。`;
  }
  const hint = examples.length ? `例如「${examples.join("」「")}」` : "";
  return `请在该连接短语中补全一个能确定唯一管口的指向${hint}，然后重新生成。`;
}

// The committed write's coordinates for the edit loop, always bound to the document they
// came from. A response that did not commit carries no coordinates at all.
export function nlSourceFromCommit(
  documentId: string,
  result: { committed: boolean; revision: number | null; spec_digest?: string },
): NlSourceCoordinates | null {
  if (!result.committed || typeof result.revision !== "number") return null;
  if (typeof result.spec_digest !== "string" || !result.spec_digest) return null;
  return { documentId, revision: result.revision, specDigest: result.spec_digest };
}

export function recoveredNlSource(
  documentId: string,
  intent: Record<string, unknown>,
  documentRevision: number,
  source: { document_id: string; available: boolean; revision: number | null; spec_digest: string },
): NlSourceCoordinates | null {
  const expected = intent.expected_revision;
  const digest = intent.spec_digest;
  if (!Number.isInteger(expected) || (expected as number) < 0) return null;
  if (!Number.isInteger(documentRevision) || documentRevision !== (expected as number) + 1) return null;
  if (typeof digest !== "string" || !digest) return null;
  if (
    source.document_id !== documentId
    || !source.available
    || source.revision !== documentRevision
    || source.spec_digest !== digest
  ) {
    return null;
  }
  return { documentId, revision: documentRevision, specDigest: digest };
}

export type SemanticChangeView = {
  entity_kind: string;
  entity_id: string;
  display_name: string;
  action: "added" | "deleted" | "updated";
  change_types: string[];
  summary: string;
  risk_hint: string;
};

export type SemanticDiffView = {
  schema: string;
  document_id: string;
  base_revision: number;
  result_revision: number;
  change_count: number;
  engineering_change_count: number;
  critical_change_count: number;
  draft_edit_count: number;
  truncated: boolean;
  changes: SemanticChangeView[];
};

export type NlImpactObject = {
  id: string;
  label: string;
  kind: string;
};

function impactObject(element: Document["elements"][number]): NlImpactObject {
  let label = element.name || element.id;
  let kind = "图形";
  if (element.type === "symbol") {
    const tag = element.properties.tag;
    label = (typeof tag === "string" && tag) || element.label || element.name || element.id;
    kind = "设备";
  } else if (element.type === "connector") {
    label = element.process_tag || element.name || element.id;
    kind = "管线";
  } else if (element.type === "junction") {
    label = element.label || element.name || element.id;
    kind = "连接点";
  } else if (element.type === "text") {
    label = element.text || element.name || element.id;
    kind = "标注";
  }
  return { id: element.id, label, kind };
}

export function nlImpactScope(
  diff: {
    change_count: number;
    truncated: boolean;
    changes: Array<{ entity_id: string }>;
  },
  before: Pick<Document, "elements"> | null,
  after: Pick<Document, "elements"> | null,
): { directCount: number; related: NlImpactObject[]; incomplete: boolean } {
  const direct = new Set(diff.changes.map((change) => change.entity_id));
  const versions = [...(before?.elements ?? []), ...(after?.elements ?? [])];
  const elements = new Map<string, Document["elements"][number]>();
  for (const element of versions) elements.set(element.id, element);
  const related = new Map<string, NlImpactObject>();

  for (const element of versions) {
    if (element.type !== "connector" || direct.has(element.id)) continue;
    const endpoints = [element.source?.element_id, element.target?.element_id];
    if (endpoints.some((id) => typeof id === "string" && direct.has(id))) {
      const item = impactObject(element);
      related.set(item.id, item);
    }
  }
  for (const element of versions) {
    if (element.type !== "connector" || !direct.has(element.id)) continue;
    for (const id of [element.source?.element_id, element.target?.element_id]) {
      if (typeof id !== "string" || direct.has(id)) continue;
      const connected = elements.get(id);
      if (!connected) continue;
      const item = impactObject(connected);
      related.set(item.id, item);
    }
  }

  return {
    directCount: Math.max(diff.change_count, diff.changes.length),
    related: [...related.values()].sort((left, right) => left.id.localeCompare(right.id)),
    incomplete: diff.truncated || diff.change_count > diff.changes.length,
  };
}

export function semanticChangeText(change: Pick<SemanticChangeView, "action" | "entity_kind" | "display_name" | "change_types">): string {
  const kinds: Record<string, string> = {
    equipment: "设备",
    valve: "阀门",
    instrument: "仪表",
    pipeline: "管线",
    junction: "连接点",
    annotation: "标注",
    graphic: "图形",
    layer: "图层",
    system: "系统",
    symbol: "符号",
    unknown: "对象",
  };
  const kind = kinds[change.entity_kind] ?? "对象";
  if (change.action === "added") return `新增${kind} ${change.display_name}`;
  if (change.action === "deleted") return `删除${kind} ${change.display_name}`;
  if (change.change_types.includes("rerouted")) return `重排${kind} ${change.display_name}`;
  if (change.change_types.includes("layout_changed")) {
    return `调整${kind}位置 ${change.display_name}`;
  }
  return `修改${kind} ${change.display_name}`;
}

export function readCommittedNlFailure(detail: unknown): {
  documentId: string;
  revision: number;
  sessionId: string;
  approvalId: string;
  message: string;
  problems: string[];
} | null {
  if (!isRecord(detail)) return null;
  if (detail.code !== "postcommit_reconciliation_failed" || detail.committed !== true) return null;
  if (typeof detail.document_id !== "string" || !detail.document_id.trim()) return null;
  if (!Number.isInteger(detail.revision) || (detail.revision as number) < 0) return null;
  if (typeof detail.session_id !== "string" || !detail.session_id.trim()) return null;
  if (typeof detail.approval_id !== "string" || !detail.approval_id.trim()) return null;
  if (detail.approval_required !== false || detail.retryable !== false) return null;
  for (const key of ["spec_digest", "canonical_layout_digest", "materialization_digest"]) {
    if (typeof detail[key] !== "string" || !(detail[key] as string).trim()) return null;
  }
  if (typeof detail.message !== "string") return null;
  if (!Array.isArray(detail.reconciliation_problems) || detail.reconciliation_problems.length === 0) {
    return null;
  }
  if (!detail.reconciliation_problems.every((item) => typeof item === "string")) return null;
  return {
    documentId: detail.document_id,
    revision: detail.revision as number,
    sessionId: detail.session_id,
    approvalId: detail.approval_id,
    message: detail.message,
    problems: detail.reconciliation_problems,
  };
}

export type NlReceiptFact = { label: string; value: string };

type NlSpecSummary = {
  entities: Array<{ tag: string; name?: string }>;
  connections: Array<Record<string, unknown>>;
};

type NlReceiptIntent = {
  expected_revision?: unknown;
  spec_digest?: unknown;
  canonical_layout_digest?: unknown;
  materialization_digest?: unknown;
};

function digestFact(label: string, value: unknown): NlReceiptFact | null {
  return typeof value === "string" && value ? { label, value } : null;
}

// The pending-approval receipt: what revision the intent binds, which digests identify it,
// and what engineering change a human is about to approve.
export function nlReceiptFacts(input: {
  intent: NlReceiptIntent;
  spec: NlSpecSummary;
  editedFromRevision: number | null;
  replacedFromMaterializationDigest: string;
}): NlReceiptFact[] {
  const facts: NlReceiptFact[] = [];
  const expected = input.intent.expected_revision;
  facts.push({
    label: "目标 revision",
    value: typeof expected === "number" ? `r${expected}` : "—",
  });
  const tags = input.spec.entities.map((entity) => entity.tag || entity.name || "?");
  facts.push({
    label: "设备",
    value: tags.length ? `${tags.length} 台设备（${tags.join("、")}）` : "0 台设备",
  });
  facts.push({
    label: "连接",
    value: `${input.spec.connections.length} 条连接`,
  });
  const digests: Array<NlReceiptFact | null> = [
    digestFact("spec digest", input.intent.spec_digest),
    digestFact("canonical layout", input.intent.canonical_layout_digest),
    digestFact("materialization", input.intent.materialization_digest),
  ];
  for (const fact of digests) {
    if (fact) facts.push(fact);
  }
  if (typeof input.editedFromRevision === "number") {
    facts.push({ label: "改图 lineage", value: `自 r${input.editedFromRevision} 整图重画` });
  }
  if (input.replacedFromMaterializationDigest) {
    facts.push({ label: "被替换 layout", value: input.replacedFromMaterializationDigest });
  }
  return facts;
}
