"use client";

import { useCallback, useRef, useState } from "react";
import { streamQuery } from "@/lib/api";
import type { PdfSelection } from "@/components/PdfBoundingViewer";
import type { BriefEntry, CitationDTO, QueryMetadataEnvelope, RoleName } from "@/lib/types";

function citationToPdfSelection(cit: CitationDTO): PdfSelection {
  return {
    documentId: cit.document_id,
    docCode: cit.doc_code,
    version: cit.version,
    title: cit.title,
    effectiveFrom: cit.effective_from,
    effectiveTo: cit.effective_to,
    accessRoles: cit.access_roles,
    pageNumber: cit.page_number,
    bbox: cit.bbox,
    citationIndex: cit.index,
    sectionHeader: cit.section_header,
  };
}

function patchBrief(
  list: BriefEntry[],
  id: string,
  updater: (brief: BriefEntry) => BriefEntry,
): BriefEntry[] {
  return list.map((b) => (b.id === id ? updater(b) : b));
}

function makeStreamHandlers(
  id: string,
  setBriefs: React.Dispatch<React.SetStateAction<BriefEntry[]>>,
  applyMetadata: (id: string, meta: QueryMetadataEnvelope) => void,
) {
  return {
    onStage: (st: { stage: string; detail?: string }) =>
      setBriefs((prev) =>
        patchBrief(prev, id, (b) => ({
          ...b,
          stageLabel: st.detail ? `${st.stage}: ${st.detail}` : st.stage,
        })),
      ),
    onToken: (delta: string) =>
      setBriefs((prev) => patchBrief(prev, id, (b) => ({ ...b, answer: b.answer + delta }))),
    onMetadata: (meta: QueryMetadataEnvelope) => applyMetadata(id, meta),
    onDone: () => setBriefs((prev) => patchBrief(prev, id, (b) => ({ ...b, streaming: false }))),
    onError: (msg: string) =>
      setBriefs((prev) => patchBrief(prev, id, (b) => ({ ...b, error: msg, streaming: false }))),
  };
}

function recordStreamFailure(
  err: unknown,
  id: string,
  setBriefs: React.Dispatch<React.SetStateAction<BriefEntry[]>>,
): void {
  if ((err as Error).name === "AbortError") return;
  const msg = err instanceof Error ? err.message : "Query failed";
  setBriefs((prev) => patchBrief(prev, id, (b) => ({ ...b, error: msg, streaming: false })));
}

function makeInitialBrief(query: string, role: RoleName, asOfDate: string): BriefEntry {
  const id = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  return { id, query, role, asOfDate, answer: "", streaming: true, stageLabel: "connecting", metadata: null, error: null };
}

function mergeMetadataIntoBrief(brief: BriefEntry, meta: QueryMetadataEnvelope): BriefEntry {
  return { ...brief, answer: brief.answer || meta.answer, metadata: meta, streaming: false, stageLabel: "complete" };
}

function buildStreamArgs(
  params: { token: string | null; asOfDate: string; bypassCache: boolean },
  query: string,
  signal: AbortSignal,
) {
  return { token: params.token ?? "", query, asOfDate: params.asOfDate, bypassCache: params.bypassCache, signal };
}

function canStartQuery(rawQuery: string, token: string | null, isStreaming: boolean): string | null {
  const query = rawQuery.trim();
  if (!query || !token || isStreaming) return null;
  return query;
}

export function useWorkbenchStream(params: {
  token: string | null;
  role: RoleName;
  asOfDate: string;
  bypassCache: boolean;
  recordExecutedQuery: (query: string, role: RoleName, asOfDate: string) => void;
}) {
  const [briefs, setBriefs] = useState<BriefEntry[]>([]);
  const [activeBriefId, setActiveBriefId] = useState<string | null>(null);
  const [isStreaming, setIsStreaming] = useState(false);
  const [pdfSelection, setPdfSelection] = useState<PdfSelection | null>(null);
  const [diffPair, setDiffPair] = useState<{ oldId: string; newId: string } | null>(null);
  const activeAbortRef = useRef<AbortController | null>(null);

  const applyMetadata = useCallback((id: string, meta: QueryMetadataEnvelope) => {
    setBriefs((prev) => patchBrief(prev, id, (b) => mergeMetadataIntoBrief(b, meta)));
    if (meta.citations.length > 0) setPdfSelection(citationToPdfSelection(meta.citations[0]));
    const { detected, old_doc_id: oldId, new_doc_id: newId } = meta.supersession_alert;
    if (detected && oldId && newId) setDiffPair({ oldId, newId });
  }, []);

  const executeQuery = useCallback(
    async (rawQuery: string) => {
      const query = canStartQuery(rawQuery, params.token, isStreaming);
      if (!query || !params.token) return;
      activeAbortRef.current?.abort();
      const abort = new AbortController();
      activeAbortRef.current = abort;
      const entry = makeInitialBrief(query, params.role, params.asOfDate);
      setBriefs((prev) => [...prev, entry]);
      setActiveBriefId(entry.id);
      setIsStreaming(true);
      params.recordExecutedQuery(query, params.role, params.asOfDate);
      try {
        await streamQuery(
          buildStreamArgs(params, query, abort.signal),
          makeStreamHandlers(entry.id, setBriefs, applyMetadata),
        );
      } catch (err) {
        recordStreamFailure(err, entry.id, setBriefs);
      } finally {
        setIsStreaming(false);
      }
    },
    [params, isStreaming, applyMetadata],
  );

  return { briefs, activeBriefId, setActiveBriefId, isStreaming, pdfSelection, setPdfSelection, diffPair, setDiffPair, executeQuery };
}
