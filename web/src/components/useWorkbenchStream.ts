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
    setBriefs((prev) =>
      patchBrief(prev, id, (b) => ({
        ...b,
        answer: b.answer || meta.answer,
        metadata: meta,
        streaming: false,
        stageLabel: "complete",
      })),
    );
    if (meta.citations.length > 0) setPdfSelection(citationToPdfSelection(meta.citations[0]));
    const sup = meta.supersession_alert;
    if (sup.detected && sup.old_doc_id && sup.new_doc_id) {
      setDiffPair({ oldId: sup.old_doc_id, newId: sup.new_doc_id });
    }
  }, []);

  const executeQuery = useCallback(
    async (rawQuery: string) => {
      const query = rawQuery.trim();
      if (!query || !params.token || isStreaming) return;
      activeAbortRef.current?.abort();
      const abort = new AbortController();
      activeAbortRef.current = abort;

      const id = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      const capturedRole = params.role;
      const capturedDate = params.asOfDate;
      setBriefs((prev) => [
        ...prev,
        { id, query, role: capturedRole, asOfDate: capturedDate, answer: "", streaming: true, stageLabel: "connecting", metadata: null, error: null },
      ]);
      setActiveBriefId(id);
      setIsStreaming(true);
      params.recordExecutedQuery(query, capturedRole, capturedDate);

      try {
        await streamQuery(
          { token: params.token, query, asOfDate: capturedDate, bypassCache: params.bypassCache, signal: abort.signal },
          {
            onStage: (st) =>
              setBriefs((prev) =>
                patchBrief(prev, id, (b) => ({ ...b, stageLabel: `${st.stage}${st.detail ? `: ${st.detail}` : ""}` })),
              ),
            onToken: (delta) => setBriefs((prev) => patchBrief(prev, id, (b) => ({ ...b, answer: b.answer + delta }))),
            onMetadata: (meta) => applyMetadata(id, meta),
            onDone: () => setBriefs((prev) => patchBrief(prev, id, (b) => ({ ...b, streaming: false }))),
            onError: (msg) => setBriefs((prev) => patchBrief(prev, id, (b) => ({ ...b, error: msg, streaming: false }))),
          },
        );
      } catch (err) {
        if ((err as Error).name !== "AbortError") {
          const msg = err instanceof Error ? err.message : "Query failed";
          setBriefs((prev) => patchBrief(prev, id, (b) => ({ ...b, error: msg, streaming: false })));
        }
      } finally {
        setIsStreaming(false);
      }
    },
    [params, isStreaming, applyMetadata],
  );

  return {
    briefs,
    activeBriefId,
    setActiveBriefId,
    isStreaming,
    pdfSelection,
    setPdfSelection,
    diffPair,
    setDiffPair,
    executeQuery,
  };
}
