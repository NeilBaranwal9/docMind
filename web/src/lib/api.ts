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

export async function switchRole(role: RoleName): Promise<TokenResponse> {
  const resp = await fetch("/api/auth/switch-role", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ role }),
  });
  if (!resp.ok) {
    throw new Error(await parseErrorMessage(resp));
  }
  return (await resp.json()) as TokenResponse;
}

export async function fetchDocuments(token: string): Promise<DocumentsListResponse> {
  const resp = await fetch("/api/documents", {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  });
  if (!resp.ok) {
    throw new Error(await parseErrorMessage(resp));
  }
  return (await resp.json()) as DocumentsListResponse;
}

export async function fetchDocumentPdfBytes(token: string, documentId: string): Promise<ArrayBuffer> {
  const resp = await fetch(`/api/documents/${encodeURIComponent(documentId)}/pdf`, {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  });
  if (!resp.ok) {
    throw new Error(await parseErrorMessage(resp));
  }
  return await resp.arrayBuffer();
}

export async function fetchPolicyDiff(
  token: string,
  oldDocId: string,
  newDocId: string,
): Promise<PolicyDiffResponse> {
  const qs = new URLSearchParams({ old_doc_id: oldDocId, new_doc_id: newDocId });
  const resp = await fetch(`/api/diff?${qs.toString()}`, {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  });
  if (!resp.ok) {
    throw new Error(await parseErrorMessage(resp));
  }
  return (await resp.json()) as PolicyDiffResponse;
}

export async function uploadDocument(
  token: string,
  formData: FormData,
): Promise<UploadDocumentResponse> {
  const resp = await fetch("/api/documents/upload", {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
    body: formData,
  });
  if (!resp.ok) {
    throw new Error(await parseErrorMessage(resp));
  }
  return (await resp.json()) as UploadDocumentResponse;
}

export async function fetchEvals(token: string): Promise<EvalsResponse> {
  const resp = await fetch("/api/evals", {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  });
  if (!resp.ok) {
    throw new Error(await parseErrorMessage(resp));
  }
  return (await resp.json()) as EvalsResponse;
}

export async function fetchAudit(token: string, limit = 100): Promise<AuditResponse> {
  const resp = await fetch(`/api/audit?limit=${limit}`, {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  });
  if (!resp.ok) {
    throw new Error(await parseErrorMessage(resp));
  }
  return (await resp.json()) as AuditResponse;
}

export interface StreamQueryHandlers {
  onStage?: (stage: StageEventPayload) => void;
  onToken?: (delta: string) => void;
  onMetadata?: (metadata: QueryMetadataEnvelope) => void;
  onDone?: (done: DoneEventPayload) => void;
  onError?: (message: string) => void;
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
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    Authorization: `Bearer ${params.token}`,
  };
  if (params.bypassCache) {
    headers["X-DocMind-Bypass-Cache"] = "true";
  }

  const resp = await fetch("/api/query", {
    method: "POST",
    headers,
    body: JSON.stringify({
      query: params.query,
      as_of_date: params.asOfDate,
      top_k: params.topK ?? 5,
      ablation_mode: params.ablationMode ?? "full",
      bypass_cache: params.bypassCache,
    }),
    signal: params.signal,
  });

  if (!resp.ok) {
    const msg = await parseErrorMessage(resp);
    handlers.onError?.(msg);
    throw new Error(msg);
  }
  if (!resp.body) {
    const msg = "Empty SSE response stream from gateway";
    handlers.onError?.(msg);
    throw new Error(msg);
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  const dispatchFrame = (rawFrame: string) => {
    const lines = rawFrame.split(/\r?\n/);
    let eventName = "message";
    const dataLines: string[] = [];

    for (const line of lines) {
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trimStart());
      }
    }
    if (dataLines.length === 0) return;

    const rawData = dataLines.join("\n");
    let parsed: unknown;
    try {
      parsed = JSON.parse(rawData);
    } catch {
      return;
    }

    switch (eventName) {
      case "stage":
        handlers.onStage?.(parsed as StageEventPayload);
        break;
      case "token": {
        const tok = parsed as { delta?: string };
        if (tok.delta) {
          handlers.onToken?.(tok.delta);
        }
        break;
      }
      case "metadata":
        handlers.onMetadata?.(parsed as QueryMetadataEnvelope);
        break;
      case "done":
        handlers.onDone?.(parsed as DoneEventPayload);
        break;
      case "error": {
        const errObj = parsed as { error?: string };
        handlers.onError?.(errObj.error || "Unknown SSE error");
        break;
      }
    }
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let sepIndex = buffer.search(/\r?\n\r?\n/);
    while (sepIndex !== -1) {
      const frame = buffer.slice(0, sepIndex);
      const sepMatch = buffer.slice(sepIndex).match(/^\r?\n\r?\n/);
      const skipLen = sepMatch ? sepMatch[0].length : 2;
      buffer = buffer.slice(sepIndex + skipLen);
      if (frame.trim()) {
        dispatchFrame(frame);
      }
      sepIndex = buffer.search(/\r?\n\r?\n/);
    }
  }
  if (buffer.trim()) {
    dispatchFrame(buffer);
  }
}
