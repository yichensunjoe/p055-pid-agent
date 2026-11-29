import type { AgentImagePayload } from "./agent/visionImageTypes";
import type { PortAmbiguity, RequirementLedgerEntry, SemanticDiffView } from "./nlWrite";
import type {
  CadCapabilities,
  CadDryRun,
  CadImportOptions,
  CadImportResult,
} from "./cadImport";
import type {
  DraftingOptions,
  DraftingPreview,
  DraftingReport,
} from "./draftingTypes";
import type { AutoLayoutOptions, AutoLayoutPreview } from "./layoutTypes";
import type { ReleaseReadiness, ValidationResult } from "./validation";
import type {
  AgentPlan,
  AgentTransaction,
  AgentTransactionAssessment,
  Document,
  DocumentSummary,
  HistoryEntry,
  Operation,
  ImportResult,
  ProjectSettings,
  EngineeringGraph,
  EngineeringObjectMatch,
  EngineeringReport,
  EngineeringTraceResult,
  ProjectEngineeringGraph,
  ProjectIndexRebuildReport,
  ReportScope,
  SemanticAgentPlan,
  SemanticAgentPlanResult,
  SymbolDefinition,
  TransactionValidation,
} from "./types";

const API_ROOT = (import.meta as ImportMeta & { env?: { VITE_API_ROOT?: string } }).env?.VITE_API_ROOT ?? "/api/v2";
export const SERVICE_TOKEN_SESSION_KEY = "pid-agent-service-token";
export const EDITOR_SNAP_GRID_SIZE = 5;

let serviceAccessToken = "";
try {
  serviceAccessToken = window.sessionStorage.getItem(SERVICE_TOKEN_SESSION_KEY) ?? "";
} catch {
  serviceAccessToken = "";
}

export function getServiceAccessToken(): string {
  return serviceAccessToken;
}

// TypeSafe's key lives in sessionStorage for the same reason the service token does: it survives a
// reload without outliving the browser session, and it never becomes a file on disk to grep for.
const TYPESAFE_KEY_SESSION_KEY = "pid-agent.typesafe-key";

export function getTypesafeApiKey(): string {
  try {
    return window.sessionStorage.getItem(TYPESAFE_KEY_SESSION_KEY) ?? "";
  } catch {
    return "";
  }
}

export function setTypesafeApiKey(key: string): void {
  try {
    if (key.trim()) {
      window.sessionStorage.setItem(TYPESAFE_KEY_SESSION_KEY, key.trim());
    } else {
      window.sessionStorage.removeItem(TYPESAFE_KEY_SESSION_KEY);
    }
  } catch {
    // A browser that refuses sessionStorage still gets the key for this page's lifetime.
  }
}

// Everything that is not a secret is a preference, and preferences may outlive the session.
const TYPESAFE_PREFERENCE_KEY = "pid-agent.typesafe";

export function readTypesafePreference(field: "baseUrl" | "model" | "enabled", fallback: string): string {
  try {
    const raw = window.localStorage.getItem(TYPESAFE_PREFERENCE_KEY);
    if (!raw) return fallback;
    const parsed = JSON.parse(raw) as Record<string, unknown>;
    const value = parsed?.[field];
    return typeof value === "string" ? value : fallback;
  } catch {
    return fallback;
  }
}

export function writeTypesafePreferences(values: { baseUrl: string; model: string; enabled: boolean }): void {
  try {
    window.localStorage.setItem(
      TYPESAFE_PREFERENCE_KEY,
      JSON.stringify({ baseUrl: values.baseUrl, model: values.model, enabled: String(values.enabled) }),
    );
  } catch {
    // A browser without localStorage simply forgets the preference; nothing here is a secret.
  }
}

export type TypesafeProviderStatus = {
  configured: boolean;
  api_key_present: boolean;
  api_key_source?: string;
  base_url: string;
  model: string;
  error_code?: string | null;
};

export type TypesafeVerifyResult = {
  ok: boolean;
  model: string;
  latency_ms: number;
  usage?: Record<string, number>;
  answer?: Record<string, unknown>;
};

export type TextPlanResult = {
  document_id: string;
  committed: boolean;
  revision: number | null;
  spec: {
    label: string;
    entities: { engineering_id: string; tag: string; name: string; symbol_key: string }[];
    connections: {
      engineering_id: string;
      source_engineering_id: string;
      target_engineering_id: string;
      source_port_id?: string;
      target_port_id?: string;
    }[];
  };
  canonical_layout_digest: string;
  materialization_digest: string;
  notes: string[];
  skipped: string[];
  unknown_tags: string[];
  completeness: string;
  undelivered: string[];
  requirements?: RequirementLedgerEntry[];
  catalog_gaps: Array<Record<string, unknown>>;
  spec_digest: string;
  edited_from_revision: number | null;
  edited_from_spec_digest: string;
  replaced_from_materialization_digest: string;
  model: string;
  latency_ms: number;
  question_count: number;
  judgment_count: number;
  // Task 6 governed write envelope: every response carries the session/approval identity,
  // and a non-dry-run write prepares a 202 pending approval with the exact intent the
  // client must re-send verbatim after an explicit human resolve.
  session_id: string;
  approval_id: string;
  approval_required: boolean;
  approval_intent: Record<string, unknown>;
  // M7-Q2: structured port-ambiguity receipts, on the 200 dry-run and 422 commit paths.
  port_ambiguities: PortAmbiguity[];
  // DI-1-D4 quality gate, present on committed results.
  quality?: Record<string, unknown>;
  semantic_diff?: SemanticDiffView | null;
};

// The exact approval object a confirmed prepare returns and the apply re-sends: the intent
// is the approval identity, never the raw sentence.
export type NlApprovalPair = {
  approvalId: string;
  approvalIntent: Record<string, unknown>;
};

// DI-1-D4: the stored NL semantic source's coordinates (GET /documents/{id}/nl-source).
export type NlSourceResult = {
  document_id: string;
  available: boolean;
  revision: number | null;
  spec_digest: string;
};

// The panel can carry a key, but the server may already hold one (``TYPESAFE_API_KEY``). Which of the
// two a blank field falls back to changes what the user has to do, so it is read from the server and
// said out loud instead of guessed at from an empty input.
const TYPESAFE_KEY_PLACEHOLDER = "在 typesafe.ai 控制台申请的 Key；也可由服务端环境变量提供";

export function describeTypesafeKeySource(status: TypesafeProviderStatus | null): {
  tone: "ok" | "warning";
  message: string;
  placeholder: string;
} {
  if (!status) {
    return {
      tone: "warning",
      message: "正在询问服务端的 TypeSafe 配置…",
      placeholder: TYPESAFE_KEY_PLACEHOLDER,
    };
  }
  if (!status.configured) {
    return {
      tone: "warning",
      message: "服务端环境变量里没有 TypeSafe Key：在下面填入，才由本机发起判读。",
      placeholder: TYPESAFE_KEY_PLACEHOLDER,
    };
  }
  if (status.api_key_source === "environment") {
    return {
      tone: "ok",
      message: `服务端环境变量已提供 Key（TYPESAFE_API_KEY）：下面留空就用它 · ${status.base_url} · ${status.model}`,
      placeholder: "留空即用服务端环境变量的 Key",
    };
  }
  return {
    tone: "ok",
    message: `将使用本面板填写的 Key · ${status.base_url} · ${status.model}`,
    placeholder: TYPESAFE_KEY_PLACEHOLDER,
  };
}

export function setServiceAccessToken(token: string, persistForSession = true): void {
  serviceAccessToken = token.trim();
  try {
    if (persistForSession && serviceAccessToken) {
      window.sessionStorage.setItem(SERVICE_TOKEN_SESSION_KEY, serviceAccessToken);
    } else {
      window.sessionStorage.removeItem(SERVICE_TOKEN_SESSION_KEY);
    }
  } catch {
    // Memory-only token use remains available when sessionStorage is blocked.
  }
}

export function clearServiceAccessToken(): void {
  setServiceAccessToken("", false);
}

function withAuthorization(headers?: HeadersInit): Headers {
  const next = new Headers(headers);
  if (serviceAccessToken) next.set("Authorization", `Bearer ${serviceAccessToken}`);
  return next;
}

export function authorizedFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  return fetch(input, { ...init, headers: withAuthorization(init?.headers) });
}

export async function downloadApiResource(path: string, fallbackFilename: string): Promise<void> {
  const response = await authorizedFetch(path);
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const payload = await response.json();
      if (payload && typeof payload.message === "string") detail = payload.message;
    } catch {
      // keep the status text when the body is not JSON
    }
    throw new Error(detail);
  }
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const match = disposition.match(/filename="?([^";]+)"?/i);
  const objectUrl = URL.createObjectURL(await response.blob());
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = match?.[1] ?? fallbackFilename;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}

export type ProviderConfig = {
  base_url?: string;
  model?: string;
  api_key?: string;
  timeout_seconds?: number;
  thinking_enabled?: boolean;
  thinking_level?: "low" | "high" | "max";
};

export type ProviderTestResult = {
  ok: boolean;
  base_url: string;
  model: string;
  method: "models" | "chat_completion";
  latency_ms: number;
  model_available: boolean | null;
  available_model_count: number | null;
  message: string;
};

export type ProviderModelsResult = {
  ok: boolean;
  base_url: string;
  models: Array<{ id: string; owned_by: string | null }>;
  count: number;
  latency_ms: number;
};

export type AgentRuntimeConfig = {
  default_timeout_seconds: number | null;
  max_timeout_seconds: number | null;
};

export type AgentSession = {
  id: string;
  document_id: string;
  actor: string;
  project_id?: string | null;
  provider: string;
  model: string;
  start_revision: number;
  end_revision?: number | null;
  status: "active" | "completed" | "failed" | "cancelled";
  created_at: string;
  updated_at: string;
  metadata: Record<string, unknown>;
};

export type ToolApproval = {
  id: string;
  session_id: string;
  tool_name: string;
  document_id: string;
  intent_hash: string;
  status: "pending" | "approved" | "rejected" | "consumed";
  requested_by: string;
  resolved_by?: string | null;
  reason: string;
  note: string;
  created_at: string;
  resolved_at?: string | null;
  consumed_at?: string | null;
};

export type DocumentStatus = { id: string; revision: number; updated_at: string };
export type AgentPlanResponse = { plan: AgentPlan; document?: Document | null };

export class ApiError extends Error {
  status: number;
  code?: string;
  retryable?: boolean;
  detail?: unknown;
  requestId?: string;

  constructor(
    message: string,
    options: {
      status: number;
      code?: string;
      retryable?: boolean;
      detail?: unknown;
      requestId?: string;
    },
  ) {
    super(options.requestId ? `${message}（request ${options.requestId}）` : message);
    this.name = "ApiError";
    this.status = options.status;
    this.code = options.code;
    this.retryable = options.retryable;
    this.detail = options.detail;
    this.requestId = options.requestId;
  }
}

function errorMessage(detail: unknown, fallback: string): string {
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object") {
    const structured = detail as Record<string, unknown>;
    const message = typeof structured.message === "string" ? structured.message : fallback;
    const code = typeof structured.error === "string"
      ? structured.error
      : typeof structured.code === "string" ? structured.code : undefined;
    if (structured.error === "provider_timeout") {
      const seconds = typeof structured.timeout_seconds === "number" ? structured.timeout_seconds : undefined;
      return seconds ? `模型在 ${seconds} 秒内未完成响应` : "模型未在规定时间内完成响应";
    }
    if (structured.error === "provider_connection_failed") return `无法连接模型服务：${message}`;
    if (structured.error === "provider_url_blocked") return `模型服务地址被网络安全策略阻止：${message}`;
    if (structured.error === "provider_response_too_large") return "模型服务响应超过服务器允许的大小。";
    if (structured.error === "authentication_required") return "此共享部署需要服务访问令牌。";
    if (structured.error === "invalid_access_token") return "服务访问令牌错误，请重新输入。";
    if (structured.error === "provider_authentication_failed") return "API Key 无效，或当前账号没有访问该模型的权限";
    if (structured.error === "provider_not_configured") return "尚未配置模型服务地址和模型名称";
    if (structured.error === "provider_vision_unsupported") return `所选模型或接口不支持图片输入：${message}`;
    if (structured.error === "invalid_agent_plan") return `模型返回的事务未通过校验：${message}`;
    if (code === "port_ambiguity") {
      return "这句话里有一条连接的管口无法唯一确定，图纸未写入。请按下方候选补全句子后重试。";
    }
    if (code === "semantic_source_unavailable") {
      return "这张图纸没有可编辑的语义源：它可能早于语义源存储，或不是由自然语言出图创建。";
    }
    if (code === "semantic_source_stale") return message;
    return message;
  }
  return fallback;
}

function isDocumentPayload(value: unknown): value is Document {
  if (!value || typeof value !== "object") return false;
  const candidate = value as Partial<Document>;
  return typeof candidate.id === "string"
    && typeof candidate.name === "string"
    && typeof candidate.revision === "number"
    && Boolean(candidate.canvas && typeof candidate.canvas === "object")
    && Array.isArray(candidate.layers)
    && Array.isArray(candidate.systems)
    && Array.isArray(candidate.elements);
}

function withEditorSnapGrid(document: Document): Document {
  if (document.canvas.grid_size <= EDITOR_SNAP_GRID_SIZE) return document;
  return {
    ...document,
    canvas: {
      ...document.canvas,
      grid_size: EDITOR_SNAP_GRID_SIZE,
    },
  };
}

function normalizeEditorResponse<T>(payload: T): T {
  if (isDocumentPayload(payload)) return withEditorSnapGrid(payload) as T;
  if (Array.isArray(payload)) {
    return payload.map((item) => isDocumentPayload(item) ? withEditorSnapGrid(item) : item) as T;
  }
  if (!payload || typeof payload !== "object") return payload;

  const record = payload as Record<string, unknown>;
  let normalized: Record<string, unknown> | null = null;
  if (isDocumentPayload(record.document)) {
    normalized = { ...record, document: withEditorSnapGrid(record.document) };
  }
  if (Array.isArray(record.documents)) {
    const documents = record.documents.map((item) => isDocumentPayload(item) ? withEditorSnapGrid(item) : item);
    normalized = { ...(normalized ?? record), documents };
  }
  return (normalized ?? payload) as T;
}

async function readResponse<T>(response: Response): Promise<T> {
  const requestId = response.headers.get("X-PID-Agent-Request-ID") || undefined;
  if (!response.ok) {
    const fallback = `${response.status} ${response.statusText}`;
    try {
      const payload = (await response.json()) as { detail?: unknown };
      const detail = payload.detail;
      const structured = detail && typeof detail === "object" ? detail as Record<string, unknown> : undefined;
      const code = typeof structured?.error === "string"
        ? structured.error
        : typeof structured?.code === "string" ? structured.code : undefined;
      throw new ApiError(errorMessage(detail, fallback), {
        status: response.status,
        code,
        retryable: typeof structured?.retryable === "boolean" ? structured.retryable : undefined,
        detail,
        requestId,
      });
    } catch (error) {
      if (error instanceof ApiError) throw error;
      throw new ApiError(fallback, { status: response.status, requestId });
    }
  }
  if (response.status === 204) return undefined as T;
  return normalizeEditorResponse(await response.json() as T);
}

async function send<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await authorizedFetch(`${API_ROOT}${path}`, init);
  } catch (error) {
    if (error instanceof Error && error.name === "AbortError") {
      throw new ApiError("已手动停止操作", { status: 0, code: "aborted" });
    }
    throw error;
  }
  return readResponse<T>(response);
}

function request<T>(path: string, init?: RequestInit): Promise<T> {
  return send<T>(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
}

/**
 * Upload a file body. A CAD source is sent as-is (raw octet stream) rather than as a
 * multipart form: the backend reads the request body directly, and a browser hands us
 * the ``File`` as a ``Blob`` for free — no encoding step, no base64 blow-up.
 */
function upload<T>(path: string, body: Blob, contentType = "application/octet-stream"): Promise<T> {
  return send<T>(path, {
    method: "POST",
    headers: { "Content-Type": contentType },
    body,
  });
}

/**
 * Query string for a CAD import. Only non-default options are sent, so the request URL
 * records the decisions that were actually made instead of echoing the backend defaults.
 *
 * It lives here rather than in ``cadImport.ts`` because that module is imported by the
 * cad panel helpers as well, and ``api.ts`` must stay loadable as a self-contained module
 * (the unit tests import it directly under node's type stripping).
 */
export function cadImportQuery(filename: string, options: CadImportOptions = {}): string {
  const params = new URLSearchParams();
  params.set("filename", filename || "drawing");
  if (options.name) params.set("name", options.name);
  if (options.frame) params.set("frame", options.frame.join(","));
  if (options.layers?.length) params.set("layers", options.layers.join(","));
  if (options.includeText === false) params.set("include_text", "false");
  if (options.fills === "skip") params.set("fills", "skip");
  if (options.unitScale !== undefined && options.unitScale !== 1) {
    params.set("unit_scale", String(options.unitScale));
  }
  if (options.curveSegments !== undefined && options.curveSegments !== 24) {
    params.set("curve_segments", String(options.curveSegments));
  }
  if (options.preserveColors === false) params.set("preserve_colors", "false");
  return params.toString();
}

function providerPayload(provider?: ProviderConfig): ProviderConfig | undefined {
  if (!provider?.base_url && !provider?.model && !provider?.api_key && !provider?.timeout_seconds && provider?.thinking_enabled === undefined && !provider?.thinking_level) return undefined;
  return {
    base_url: provider.base_url || undefined,
    model: provider.model || undefined,
    api_key: provider.api_key || undefined,
    timeout_seconds: provider.timeout_seconds,
    thinking_enabled: provider.thinking_enabled,
    thinking_level: provider.thinking_level,
  };
}

export const api = {
  listDocuments: () => request<DocumentSummary[]>("/documents"),
  createAgentSession: (
    documentId: string,
    options?: { actor?: string; provider?: string; model?: string; metadata?: Record<string, unknown> },
  ) => request<AgentSession>("/agent/sessions", {
    method: "POST",
    body: JSON.stringify({
      document_id: documentId,
      actor: options?.actor ?? "web-user",
      provider: options?.provider ?? "",
      model: options?.model ?? "",
      metadata: options?.metadata ?? {},
    }),
  }),
  requestToolApproval: (
    sessionId: string,
    toolName: string,
    documentId: string,
    intent: Record<string, unknown>,
    reason = "",
  ) => request<ToolApproval>(`/agent/sessions/${encodeURIComponent(sessionId)}/approvals`, {
    method: "POST",
    body: JSON.stringify({
      tool_name: toolName,
      document_id: documentId,
      intent,
      requested_by: "web-user",
      reason,
    }),
  }),
  resolveToolApproval: (
    approvalId: string,
    approved: boolean,
    note = "",
  ) => request<ToolApproval>(`/agent/approvals/${encodeURIComponent(approvalId)}/resolve`, {
    method: "POST",
    body: JSON.stringify({ approved, actor: "web-user", note }),
  }),
  getAgentRuntimeConfig: () => request<AgentRuntimeConfig>("/agent/runtime-config"),
  createDocument: (name: string, options?: { folder_id?: string; metadata?: Record<string, unknown> }) =>
    request<Document>("/documents", {
      method: "POST",
      body: JSON.stringify({
        name,
        metadata: {
          ...(options?.metadata ?? {}),
          ...(options?.folder_id ? { folder_id: options.folder_id } : {}),
        },
      }),
    }),
  getDocument: (id: string) => request<Document>(`/documents/${id}`),
  getDocumentStatus: (id: string) => request<DocumentStatus>(`/documents/${id}/status`),
  moveDocumentFolder: (id: string, folder_id: string, expectedRevision: number) =>
    request<Document>(`/documents/${id}/folder`, {
      method: "PUT",
      body: JSON.stringify({ folder_id, expected_revision: expectedRevision }),
    }),
  renameDocument: (id: string, name: string, expectedRevision: number) =>
    request<Document>(`/documents/${id}/name`, {
      method: "PUT",
      body: JSON.stringify({ name, expected_revision: expectedRevision }),
    }),
  getEngineeringReport: (id: string, scope: ReportScope = "visible") =>
    request<EngineeringReport>(`/documents/${id}/engineering-report?scope=${encodeURIComponent(scope)}`),
  getEngineeringGraph: (id: string) =>
    request<EngineeringGraph>(`/documents/${id}/engineering-graph`),
  // M4 validation: both are reads. `asOf` is the explicit evaluation time waiver expiry
  // is judged against; leaving it out means "now", which is why the panel shows it back.
  getValidation: (id: string, asOf?: string) =>
    request<ValidationResult>(
      `/validation/documents/${id}${asOf ? `?as_of=${encodeURIComponent(asOf)}` : ""}`,
    ),
  getReleaseReadiness: (id: string, asOf?: string) =>
    request<ReleaseReadiness>(
      `/validation/documents/${id}/release-readiness${asOf ? `?as_of=${encodeURIComponent(asOf)}` : ""}`,
    ),
  getEngineeringTrace: (
    id: string,
    ref: string,
    direction: "upstream" | "downstream" | "both" = "both",
  ) => request<EngineeringTraceResult>(
    `/documents/${encodeURIComponent(id)}/engineering-graph/trace`
    + `?ref=${encodeURIComponent(ref)}&direction=${direction}`,
  ),
  getProjectEngineeringGraph: () =>
    request<ProjectEngineeringGraph>("/project/engineering-graph"),
  findEngineeringObjects: (ref: string, limit = 50) =>
    request<EngineeringObjectMatch[]>(
      `/project/engineering-objects?ref=${encodeURIComponent(ref)}&limit=${limit}`,
    ),
  rebuildProjectIndex: (force = false) =>
    request<ProjectIndexRebuildReport>(`/project/index/rebuild?force=${force ? "true" : "false"}`, {
      method: "POST",
    }),
  engineeringReportCsvUrl: (
    id: string,
    kind: "equipment" | "lines" | "instruments" | "rules",
    scope: ReportScope = "visible",
  ) => `${API_ROOT}/documents/${encodeURIComponent(id)}/engineering-report/${kind}.csv?scope=${encodeURIComponent(scope)}`,
  getHistory: (id: string, limit = 100) => request<HistoryEntry[]>(`/documents/${id}/history?limit=${limit}`),
  deleteDocument: (id: string, expectedRevision: number) =>
    request<void>(
      `/documents/${id}?expected_revision=${encodeURIComponent(expectedRevision)}`,
      { method: "DELETE" },
    ),
  importDocument: (payload: unknown, conflictPolicy: "reject" | "regenerate" = "regenerate") =>
    request<ImportResult>(`/imports/document?conflict_policy=${conflictPolicy}`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  importProjectPackage: (payload: unknown, conflictPolicy: "reject" | "regenerate" = "regenerate") =>
    request<ImportResult>(`/imports/project-package?conflict_policy=${conflictPolicy}`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  cadImportCapabilities: () => request<CadCapabilities>("/imports/cad/capabilities"),
  planCadDrawing: (file: File, options?: CadImportOptions) =>
    upload<CadDryRun>(`/imports/cad/plan?${cadImportQuery(file.name, options)}`, file),
  importCadDrawing: (file: File, options?: CadImportOptions) =>
    upload<CadImportResult>(`/imports/cad?${cadImportQuery(file.name, options)}`, file),
  getProjectSettings: () => request<ProjectSettings>("/project/settings"),
  updateProjectSettings: (settings: ProjectSettings) => request<ProjectSettings>("/project/settings", {
    method: "PUT",
    body: JSON.stringify(settings),
  }),
  transact: (id: string, revision: number, operations: Operation[], label: string) =>
    request<{ document: Document }>(`/documents/${id}/transactions`, {
      method: "POST",
      body: JSON.stringify({ expected_revision: revision, operations, label }),
    }),
  previewAutoLayout: (id: string, options: AutoLayoutOptions) =>
    request<AutoLayoutPreview>(`/documents/${id}/layout/preview`, {
      method: "POST",
      body: JSON.stringify(options),
    }),
  // Deterministic drafting (M3). Both routes are read routes: `previewDrafting` returns
  // an ordinary transaction, and the editor applies it through `transact`.
  getDraftingReport: (id: string, options: DraftingOptions = {}) =>
    request<DraftingReport>(`/documents/${id}/drafting/report`, {
      method: "POST",
      body: JSON.stringify(options),
    }),
  previewDrafting: (id: string, options: DraftingOptions) =>
    request<DraftingPreview>(`/documents/${id}/drafting/preview`, {
      method: "POST",
      body: JSON.stringify(options),
    }),
  validateTransaction: (id: string, transaction: AgentTransaction) =>
    request<TransactionValidation>(`/documents/${id}/transactions/validate`, {
      method: "POST",
      body: JSON.stringify(transaction),
    }),
  analyzeTransaction: (id: string, transaction: AgentTransaction) =>
    request<AgentTransactionAssessment>(`/documents/${id}/transactions/analyze`, {
      method: "POST",
      body: JSON.stringify(transaction),
    }),
  applyAgentPlan: (id: string, transaction: AgentTransaction) =>
    request<{ document: Document; applied_operations: number; label: string }>(`/documents/${id}/agent/apply`, {
      method: "POST",
      body: JSON.stringify(transaction),
    }),
  applySemanticAgentPlan: (
    id: string,
    sessionId: string,
    approvalId: string,
    planId: string,
    parentPlanId: string | null | undefined,
    attempt: number,
    transaction: AgentTransaction,
  ) => request<{ document: Document; applied_operations: number; label: string }>(`/documents/${id}/agent/apply-v2`, {
    method: "POST",
    body: JSON.stringify({
      session_id: sessionId,
      approval_id: approvalId,
      plan_id: planId,
      parent_plan_id: parentPlanId ?? null,
      attempt,
      transaction,
    }),
  }),
  undo: (id: string, revision?: number) => request<Document>(
    `/documents/${id}/undo${revision == null ? "" : `?expected_revision=${encodeURIComponent(revision)}`}`,
    { method: "POST" },
  ),
  redo: (id: string, revision?: number) => request<Document>(
    `/documents/${id}/redo${revision == null ? "" : `?expected_revision=${encodeURIComponent(revision)}`}`,
    { method: "POST" },
  ),
  listSymbols: () => request<SymbolDefinition[]>("/symbols"),
  listProviderModels: (provider: ProviderConfig, signal?: AbortSignal) =>
    request<ProviderModelsResult>("/agent/provider/models", { method: "POST", body: JSON.stringify(provider), signal }),
  testProvider: (provider: ProviderConfig, signal?: AbortSignal) =>
    request<ProviderTestResult>("/agent/provider/test", { method: "POST", body: JSON.stringify(provider), signal }),
  planSemanticAgent: (
    id: string,
    revision: number,
    prompt: string,
    context: string,
    provider?: ProviderConfig,
    images: AgentImagePayload[] = [],
    requireVisibleOutput = false,
    signal?: AbortSignal,
  ) => request<SemanticAgentPlanResult>(`/documents/${id}/agent/plan-v2`, {
    method: "POST",
    body: JSON.stringify({
      prompt,
      context,
      dry_run: true,
      expected_revision: revision,
      provider: providerPayload(provider),
      images,
      require_visible_output: requireVisibleOutput,
    }),
    signal,
  }),
  typesafeStatus: (signal?: AbortSignal) =>
    request<TypesafeProviderStatus>("/provider/typesafe/status", { signal }),
  verifyTypesafe: (
    provider: { base_url?: string; model?: string; api_key?: string },
    signal?: AbortSignal,
  ) =>
    request<TypesafeVerifyResult>("/provider/typesafe/verify", {
      method: "POST",
      body: JSON.stringify(provider),
      signal,
    }),
  planSemanticAgentWithTypesafe: (
    id: string,
    revision: number,
    prompt: string,
    context: string,
    provider: { base_url?: string; model?: string; api_key?: string },
    confidenceFloor?: number,
    requireVisibleOutput = true,
    signal?: AbortSignal,
  ) => request<SemanticAgentPlanResult>(`/documents/${id}/agent/typesafe-plan`, {
    method: "POST",
    body: JSON.stringify({
      prompt,
      context,
      expected_revision: revision,
      require_visible_output: requireVisibleOutput,
      confidence_floor: confidenceFloor,
      base_url: provider.base_url,
      model: provider.model,
      api_key: provider.api_key,
    }),
    signal,
  }),
  planTextDrawing: (
    id: string,
    sentence: string,
    provider: { base_url?: string; model?: string; api_key?: string },
    dryRun: boolean,
    signal?: AbortSignal,
    approval?: NlApprovalPair,
  ) => request<TextPlanResult>(`/documents/${id}/agent/text-plan`, {
    method: "POST",
    body: JSON.stringify({
      sentence,
      dry_run: dryRun,
      base_url: provider.base_url,
      model: provider.model,
      api_key: provider.api_key,
      ...(approval
        ? { approval_id: approval.approvalId, approval_intent: approval.approvalIntent }
        : {}),
    }),
    signal,
  }),
  editTextDrawing: (
    id: string,
    sentence: string,
    expectedRevision: number,
    baseSpecDigest: string,
    provider: { base_url?: string; model?: string; api_key?: string },
    dryRun: boolean,
    signal?: AbortSignal,
    approval?: NlApprovalPair,
  ) => request<TextPlanResult>(`/documents/${id}/agent/text-edit`, {
    method: "POST",
    body: JSON.stringify({
      sentence,
      expected_revision: expectedRevision,
      base_spec_digest: baseSpecDigest,
      dry_run: dryRun,
      base_url: provider.base_url,
      model: provider.model,
      api_key: provider.api_key,
      ...(approval
        ? { approval_id: approval.approvalId, approval_intent: approval.approvalIntent }
        : {}),
    }),
    signal,
  }),
  // DI-1-D4: the stored NL source's coordinates, so a reload can restore the edit loop.
  getNlSource: (id: string, signal?: AbortSignal) =>
    request<NlSourceResult>(`/documents/${id}/nl-source`, { signal }),
  planSemanticAgentStream: async (
    id: string,
    revision: number,
    prompt: string,
    context: string,
    callbacks: {
      onThinking?: (delta: string) => void;
      onContent?: (delta: string) => void;
    },
    provider?: ProviderConfig,
    images: AgentImagePayload[] = [],
    requireVisibleOutput = false,
    signal?: AbortSignal,
  ): Promise<SemanticAgentPlanResult> => {
    const url = `${API_ROOT}/documents/${id}/agent/plan-v2-stream`;
    const response = await authorizedFetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        prompt,
        context,
        dry_run: true,
        expected_revision: revision,
        provider: providerPayload(provider),
        images,
        require_visible_output: requireVisibleOutput,
      }),
      signal,
    });

    if (!response.ok) {
      let detail = `请求失败: HTTP ${response.status}`;
      try {
        const json = await response.json();
        if (json.detail) detail = typeof json.detail === "string" ? json.detail : JSON.stringify(json.detail);
      } catch {
        // use fallback detail
      }
      throw new ApiError(detail, { status: response.status });
    }

    if (!response.body) {
      throw new ApiError("No response stream body", { status: response.status });
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let finalResult: SemanticAgentPlanResult | null = null;
    let errorMessage: string | null = null;

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const normalized = buffer.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
      const blocks = normalized.split("\n\n");
      buffer = blocks.pop() ?? "";

      for (const block of blocks) {
        if (!block.trim()) continue;
        const lines = block.split("\n");
        let eventType = "message";
        const dataLines: string[] = [];

        for (const line of lines) {
          if (line.startsWith("event:")) {
            eventType = line.slice(6).trim();
          } else if (line.startsWith("data:")) {
            dataLines.push(line.slice(5).trim());
          }
        }

        if (!dataLines.length) continue;
        const dataStr = dataLines.join("\n");
        try {
          const dataJson = JSON.parse(dataStr);
          if (eventType === "thinking" && callbacks.onThinking) {
            callbacks.onThinking(dataJson.delta);
          } else if (eventType === "content" && callbacks.onContent) {
            callbacks.onContent(dataJson.delta);
          } else if (eventType === "complete") {
            finalResult = dataJson;
          } else if (eventType === "error") {
            errorMessage = dataJson.message;
          }
        } catch {
          // ignore partial parse error
        }
      }
    }

    if (errorMessage) {
      throw new ApiError(errorMessage, { status: 500 });
    }
    if (!finalResult) {
      throw new ApiError("流式规划未返回有效结果", { status: 500 });
    }
    return finalResult;
  },
  replanSemanticAgent: (
    id: string,
    revision: number,
    prompt: string,
    context: string,
    sessionId: string | undefined,
    failedPlan: SemanticAgentPlan,
    attempt: number,
    provider?: ProviderConfig,
    images: AgentImagePayload[] = [],
    requireVisibleOutput = false,
    signal?: AbortSignal,
  ) => request<SemanticAgentPlanResult>(`/documents/${id}/agent/replan`, {
    method: "POST",
    body: JSON.stringify({
      session_id: sessionId,
      prompt,
      context,
      expected_revision: revision,
      failed_plan: failedPlan,
      attempt,
      provider: providerPayload(provider),
      images,
      require_visible_output: requireVisibleOutput,
    }),
    signal,
  }),
  planAgent: (
    id: string,
    revision: number,
    prompt: string,
    context: string,
    provider?: ProviderConfig,
  ) => request<AgentPlanResponse>(`/documents/${id}/agent/generate`, {
    method: "POST",
    body: JSON.stringify({
      prompt,
      context,
      dry_run: true,
      expected_revision: revision,
      provider: providerPayload(provider),
    }),
  }),
  generate: (
    id: string,
    revision: number,
    prompt: string,
    context: string,
    provider?: ProviderConfig,
  ) => request<{ document: Document; plan: { explanation: string } }>(`/documents/${id}/agent/generate`, {
    method: "POST",
    body: JSON.stringify({
      prompt,
      context,
      expected_revision: revision,
      provider: providerPayload(provider),
    }),
  }),
};

export type CableListEntry = { document_id: string; name: string; revision: number; readiness_state: string };
export type CableDetail = {
  document_id: string;
  revision: number;
  schema: string;
  name: string;
  segments: Array<{ id: string; from_node: string; to_node: string; gauge: string }>;
  readiness: {
    state: "eligible" | "not_eligible";
    counts: Record<string, number>;
    reasons: string[];
    result_hash: string;
    profile_id: string;
    profile_version: number;
    profile_fingerprint: string;
  };
};

export async function fetchCableDocuments(): Promise<CableListEntry[]> {
  const response = await authorizedFetch("/api/v2/cable/documents");
  if (!response.ok) throw new Error(`Cable list failed: HTTP ${response.status}`);
  return (await response.json()) as CableListEntry[];
}

export async function fetchCableDetail(documentId: string): Promise<CableDetail> {
  const response = await authorizedFetch(`/api/v2/cable/documents/${documentId}`);
  if (!response.ok) throw new Error(`Cable detail failed: HTTP ${response.status}`);
  return (await response.json()) as CableDetail;
}

export async function downloadCableExport(documentId: string, revision: number): Promise<void> {
  await downloadApiResource(
    `/api/v2/cable/documents/${documentId}/export.zip?expected_revision=${revision}`,
    `${documentId}-r${revision}.zip`,
  );
}


export type ProjectSummary = {
  project_id: string;
  name: string;
  members: Array<{
    document_id: string;
    domain: string;
    revision: number | null;
    added_at: string;
  }>;
};

export type ProjectLinks = {
  project_id: string;
  links: Array<{
    link_id: string;
    relation_type: string;
    source_document_id: string;
    source_object_ref: string;
    source_endpoint: string;
    target_document_id: string;
    target_object_ref: string;
    pinned_source_revision: number;
    pinned_target_revision: number;
  }>;
};

export type ProjectReadiness = {
  project_id: string;
  evaluation_as_of: string;
  state: string;
  issues: Array<{ code: string; severity: string; link_id: string }>;
  members: Array<{
    document_id: string;
    domain: string;
    state: string;
    readiness_hash: string;
    revision: number;
  }>;
  result_hash: string;
  profile_id: string;
  profile_version: number;
  profile_fingerprint: string;
};

export async function fetchProjectSummary(projectId: string): Promise<ProjectSummary> {
  const response = await authorizedFetch(`/api/v2/projects/${encodeURIComponent(projectId)}`);
  if (!response.ok) throw new Error(`Project summary failed: HTTP ${response.status}`);
  return (await response.json()) as ProjectSummary;
}

export async function fetchProjectLinks(projectId: string): Promise<ProjectLinks> {
  const response = await authorizedFetch(`/api/v2/projects/${encodeURIComponent(projectId)}/links`);
  if (!response.ok) throw new Error(`Project links failed: HTTP ${response.status}`);
  return (await response.json()) as ProjectLinks;
}

export async function fetchProjectReadiness(
  projectId: string,
  evaluationAsOf: string,
): Promise<ProjectReadiness> {
  const response = await authorizedFetch(
    `/api/v2/projects/${encodeURIComponent(projectId)}/readiness?evaluation_as_of=${encodeURIComponent(evaluationAsOf)}`,
  );
  if (!response.ok) throw new Error(`Project readiness failed: HTTP ${response.status}`);
  return (await response.json()) as ProjectReadiness;
}

export type ProjectChangeSet = {
  change_set_id: string;
  project_id: string;
  status: string;
  base_pins: Record<string, number>;
  intent: Record<string, unknown>;
  intent_hash: string;
  impacted: Record<string, unknown>;
  preview: Record<string, unknown>;
  result_pins: Record<string, number>;
  evidence: {
    readiness_result_hash?: string;
    audit_record_ids?: string[];
    before_pins?: Record<string, number>;
    after_pins?: Record<string, number>;
  } & Record<string, unknown>;
  session_id: string | null;
  approval_id: string | null;
  tool_call_id: string | null;
  created_at: string;
  created_by: string;
  updated_at: string;
};

export async function fetchProjectChangeSets(projectId: string): Promise<ProjectChangeSet[]> {
  const response = await authorizedFetch(
    `/api/v2/projects/${encodeURIComponent(projectId)}/change-sets`,
  );
  if (!response.ok) throw new Error(`Project change sets failed: HTTP ${response.status}`);
  const body = (await response.json()) as { change_sets: ProjectChangeSet[] };
  return body.change_sets;
}

export async function downloadProjectPackage(
  projectId: string,
  evaluationAsOf: string,
  memberPins: Record<string, number>,
): Promise<void> {
  await downloadApiResource(
    `/api/v2/projects/${encodeURIComponent(projectId)}/package.zip?evaluation_as_of=${encodeURIComponent(evaluationAsOf)}&pins=${encodeURIComponent(JSON.stringify(memberPins))}`,
    `${projectId}-package.zip`,
  );
}

// ---------------------------------------------------------------------------
// M6-2B-D3: the semantic-candidate review queue (read-only list/detail + one
// audited decision route). The reviewer identity is declared by the operator
// and recorded verbatim; the service token only ever authenticates the request.
// ---------------------------------------------------------------------------

export type M6SourceStatus = { available: boolean; code: string; revision: number | null };

export type M6CandidateRow = {
  candidate_id: string;
  candidate_type: string;
  review_status: string;
  proposed_semantics: Record<string, string>;
  region_id: string;
  target_document_id: string;
  producer: { key: string; version: string };
  confidence: number;
  evidence_count: number;
  created_at: string;
};

export type M6CandidateQueue = {
  document_id: string;
  source: M6SourceStatus;
  total: number;
  offset: number;
  limit: number;
  candidates: M6CandidateRow[];
};

export type M6CandidateDetail = {
  candidate: Record<string, unknown> & {
    candidate_id: string;
    candidate_type: string;
    proposed_semantics: Record<string, unknown>;
    evidence: Array<{ kind: string; detail: string; region_id: string; observed_value: string }>;
    region: {
      region_id: string;
      element_refs: string[];
      text_spans: Array<{ text: string }>;
      geometry_selector: { x: number; y: number; width: number; height: number } | null;
    };
  };
  review_status: string;
  decisions: Array<Record<string, unknown>>;
  source: M6SourceStatus;
  evidence_elements: Array<Record<string, unknown>>;
  target: { target_document_id: string; exists: boolean; revision: number | null };
};

export type M6DecisionRequest = {
  action: "confirm" | "reject" | "recheck" | "resolve_conflict" | "reassign";
  reviewer_identity: string;
  reviewer_action?: string;
  note?: string;
  conflict_resolution?: string;
  resolution_choice?: "keep_existing" | "accept_proposed";
  element_refs?: string[];
  equipment_tag?: string;
};

export type M6DecisionOutcome = {
  candidate_id: string;
  action: string;
  changed: boolean;
  review_decision_id: string;
  status: string;
  finding_id: string;
  successor_candidate_id: string;
};

async function readM6Response<T>(response: Response, fallback: string): Promise<T> {
  if (!response.ok) {
    let code = `HTTP ${response.status}`;
    let message = fallback;
    try {
      const body = (await response.json()) as { detail?: { code?: string; message?: string } };
      if (body.detail?.code) code = body.detail.code;
      if (body.detail?.message) message = body.detail.message;
    } catch {
      // keep the fallback
    }
    throw new ApiError(message, { status: response.status, code });
  }
  return (await response.json()) as T;
}

export async function fetchM6Candidates(
  documentId: string,
  options?: { status?: string; offset?: number; limit?: number },
): Promise<M6CandidateQueue> {
  const params = new URLSearchParams();
  if (options?.status) params.set("status", options.status);
  if (options?.offset) params.set("offset", String(options.offset));
  if (options?.limit) params.set("limit", String(options.limit));
  const query = params.size ? `?${params.toString()}` : "";
  const response = await authorizedFetch(
    `/api/v2/documents/${encodeURIComponent(documentId)}/m6/candidates${query}`,
  );
  return readM6Response(response, "候选队列读取失败");
}

export async function fetchM6CandidateDetail(
  documentId: string,
  candidateId: string,
): Promise<M6CandidateDetail> {
  const response = await authorizedFetch(
    `/api/v2/documents/${encodeURIComponent(documentId)}/m6/candidates/${encodeURIComponent(candidateId)}`,
  );
  return readM6Response(response, "候选详情读取失败");
}

export async function postM6Decision(
  documentId: string,
  candidateId: string,
  decision: M6DecisionRequest,
): Promise<M6DecisionOutcome> {
  const response = await authorizedFetch(
    `/api/v2/documents/${encodeURIComponent(documentId)}/m6/candidates/${encodeURIComponent(candidateId)}/decisions`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(decision),
    },
  );
  return readM6Response(response, "决策提交失败");
}
