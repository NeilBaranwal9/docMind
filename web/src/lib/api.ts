import type {
  AuditResponse,
  DocumentsListResponse,
  DoneEventPayload,
  EvalsResponse,
  PolicyDiffResponse,
  QueryMetadataEnvelope,
  RoleName,
  StageEventPayload,
  TokenResponse,
  UploadDocumentResponse,
} from "./types";

async function parseErrorMessage(resp: Response): Promise<string> {
  try {
    const data = (await resp.json()) as { error?: string; error_message?: string };
    return data.error || data.error_message || `HTTP ${resp.status}`;
  } catch {
    return `HTTP ${resp.status} ${resp.statusText}`;
  }
}

async function fetchJsonOrThrow<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, init);
  if (!resp.ok) throw new Error(await parseErrorMessage(resp));
  return (await resp.json()) as T;
}

export function switchRole(role: RoleName): Promise<TokenResponse> {
  return fetchJsonOrThrow<TokenResponse>("/api/auth/switch-role", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ role }),
  });
}

export function fetchDocuments(token: string): Promise<DocumentsListResponse> {
  return fetchJsonOrThrow<DocumentsListResponse>("/api/documents", {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  });
}

export async function fetchDocumentPdfBytes(token: string, documentId: string): Promise<ArrayBuffer> {
  const resp = await fetch(`/api/documents/${encodeURIComponent(documentId)}/pdf`, {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  });
  if (!resp.ok) throw new Error(await parseErrorMessage(resp));
  return resp.arrayBuffer();
}

export function fetchPolicyDiff(token: string, oldDocId: string, newDocId: string): Promise<PolicyDiffResponse> {
  const qs = new URLSearchParams({ old_doc_id: oldDocId, new_doc_id: newDocId });
  return fetchJsonOrThrow<PolicyDiffResponse>(`/api/diff?${qs.toString()}`, {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  });
}

export function uploadDocument(token: string, formData: FormData): Promise<UploadDocumentResponse> {
  return fetchJsonOrThrow<UploadDocumentResponse>("/api/documents/upload", {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
    body: formData,
  });
}

export function fetchEvals(token: string): Promise<EvalsResponse> {
  return fetchJsonOrThrow<EvalsResponse>("/api/evals", {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  });
}

export function fetchAudit(token: string, limit = 100): Promise<AuditResponse> {
  return fetchJsonOrThrow<AuditResponse>(`/api/audit?limit=${limit}`, {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  });
}

export interface StreamQueryHandlers {
  onStage?: (stage: StageEventPayload) => void;
  onToken?: (delta: string) => void;
  onMetadata?: (metadata: QueryMetadataEnvelope) => void;
  onDone?: (done: DoneEventPayload) => void;
  onError?: (message: string) => void;
}

function parseSSEFrame(rawFrame: string): { eventName: string; payload: unknown } | null {
  let eventName = "message";
  const dataLines: string[] = [];
  for (const line of rawFrame.split(/\r?\n/)) {
    if (line.startsWith("event:")) eventName = line.slice(6).trim();
    else if (line.startsWith("data:")) dataLines.push(line.slice(5).trimStart());
  }
  if (dataLines.length === 0) return null;
  try {
    return { eventName, payload: JSON.parse(dataLines.join("\n")) as unknown };
  } catch {
    return null;
  }
}

function emitParsedEvent(eventName: string, payload: unknown, handlers: StreamQueryHandlers): void {
  const dispatch: Record<string, (() => void) | undefined> = {
    stage: () => handlers.onStage?.(payload as StageEventPayload),
    token: () => {
      const delta = (payload as { delta?: string }).delta;
      if (delta) handlers.onToken?.(delta);
    },
    metadata: () => handlers.onMetadata?.(payload as QueryMetadataEnvelope),
    done: () => handlers.onDone?.(payload as DoneEventPayload),
    error: () => handlers.onError?.((payload as { error?: string }).error || "Unknown SSE error"),
  };
  dispatch[eventName]?.();
}

function drainSSEBuffer(buffer: string, handlers: StreamQueryHandlers): string {
  let rest = buffer;
  let sepIdx = rest.search(/\r?\n\r?\n/);
  while (sepIdx !== -1) {
    const frame = rest.slice(0, sepIdx);
    const sepLen = rest.slice(sepIdx).match(/^\r?\n\r?\n/)?.[0].length ?? 2;
    rest = rest.slice(sepIdx + sepLen);
    if (frame.trim()) {
      const parsed = parseSSEFrame(frame);
      if (parsed) emitParsedEvent(parsed.eventName, parsed.payload, handlers);
    }
    sepIdx = rest.search(/\r?\n\r?\n/);
  }
  return rest;
}

function emitRemainingBuffer(buffer: string, handlers: StreamQueryHandlers): void {
  if (!buffer.trim()) return;
  const parsed = parseSSEFrame(buffer);
  if (parsed) emitParsedEvent(parsed.eventName, parsed.payload, handlers);
}

async function consumeSSEStream(body: ReadableStream<Uint8Array>, handlers: StreamQueryHandlers): Promise<void> {
  const reader = body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer = drainSSEBuffer(buffer + decoder.decode(value, { stream: true }), handlers);
  }
  emitRemainingBuffer(buffer, handlers);
}

function buildStreamHeaders(token: string, bypassCache: boolean): Record<string, string> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    Authorization: `Bearer ${token}`,
  };
  if (bypassCache) headers["X-DocMind-Bypass-Cache"] = "true";
  return headers;
}

export async function streamQuery(
  params: {
    token: string;
    query: string;
    asOfDate: string;
    bypassCache: boolean;
    topK?: number;
    ablationMode?: string;
    signal?: AbortSignal;
  },
  handlers: StreamQueryHandlers,
): Promise<void> {
  const resp = await fetch("/api/query", {
    method: "POST",
    headers: buildStreamHeaders(params.token, params.bypassCache),
    body: JSON.stringify({
      query: params.query,
      as_of_date: params.asOfDate,
      top_k: params.topK ?? 5,
      ablation_mode: params.ablationMode ?? "full",
      bypass_cache: params.bypassCache,
    }),
    signal: params.signal,
  });
  if (!resp.ok || !resp.body) {
    const msg = resp.ok ? "Empty SSE response stream from gateway" : await parseErrorMessage(resp);
    handlers.onError?.(msg);
    throw new Error(msg);
  }
  await consumeSSEStream(resp.body, handlers);
}
