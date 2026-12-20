"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { Cpu, FileText, GitCompareArrows } from "lucide-react";
import { ChatPanel } from "@/components/ChatPanel";
import { useDocMind } from "@/components/DocMindProvider";
import { PdfBoundingViewer, type PdfSelection } from "@/components/PdfBoundingViewer";
import { PolicyDiffViewer } from "@/components/PolicyDiffViewer";
import { RetrievalXRay } from "@/components/RetrievalXRay";
import { fetchDocuments, streamQuery } from "@/lib/api";
import type {
  BriefEntry,
  CitationDTO,
  DocumentRecord,
  SupersessionDTO,
  XRayCandidateDTO,
} from "@/lib/types";

type InspectorTab = "pdf" | "xray" | "diff";

export default function WorkbenchPage() {
  const {
    token,
    role,
    asOfDate,
    bypassCache,
    recordExecutedQuery,
    registerRerunHandler,
  } = useDocMind();

  const [leftPercent, setLeftPercent] = useState<number>(44);
  const draggingRef = useRef<boolean>(false);
  const containerRef = useRef<HTMLDivElement | null>(null);

  const [briefs, setBriefs] = useState<BriefEntry[]>([]);
  const [activeBriefId, setActiveBriefId] = useState<string | null>(null);
  const [isStreaming, setIsStreaming] = useState<boolean>(false);
  const [activeTab, setActiveTab] = useState<InspectorTab>("pdf");

  const [visibleDocs, setVisibleDocs] = useState<DocumentRecord[]>([]);
  const [pdfSelection, setPdfSelection] = useState<PdfSelection | null>(null);
  const [diffPair, setDiffPair] = useState<{ oldId: string; newId: string } | null>(null);

  const activeAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    void fetchDocuments(token)
      .then((res) => {
        if (!cancelled) {
          setVisibleDocs(res.documents);
        }
      })
      .catch(() => {
        if (!cancelled) setVisibleDocs([]);
      });
    return () => {
      cancelled = true;
    };
  }, [token, role]);

  const executeQuery = useCallback(
    async (rawQuery: string) => {
      const query = rawQuery.trim();
      if (!query || !token || isStreaming) return;

      activeAbortRef.current?.abort();
      const abort = new AbortController();
      activeAbortRef.current = abort;

      const id = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      const capturedRole = role;
      const capturedDate = asOfDate;

      setBriefs((prev) => [
        ...prev,
        {
          id,
          query,
          role: capturedRole,
          asOfDate: capturedDate,
          answer: "",
          streaming: true,
          stageLabel: "connecting",
          metadata: null,
          error: null,
        },
      ]);
      setActiveBriefId(id);
      setIsStreaming(true);
      recordExecutedQuery(query, capturedRole, capturedDate);

      try {
        await streamQuery(
          {
            token,
            query,
            asOfDate: capturedDate,
            bypassCache,
            signal: abort.signal,
          },
          {
            onStage: (st) => {
              setBriefs((prev) =>
                prev.map((b) =>
                  b.id === id ? { ...b, stageLabel: `${st.stage}${st.detail ? `: ${st.detail}` : ""}` } : b,
                ),
              );
            },
            onToken: (delta) => {
              setBriefs((prev) =>
                prev.map((b) => (b.id === id ? { ...b, answer: b.answer + delta } : b)),
              );
            },
            onMetadata: (meta) => {
              setBriefs((prev) =>
                prev.map((b) =>
                  b.id === id
                    ? {
                        ...b,
                        answer: b.answer || meta.answer,
                        metadata: meta,
                        streaming: false,
                        stageLabel: "complete",
                      }
                    : b,
                ),
              );

              if (meta.citations.length > 0) {
                const first = meta.citations[0];
                setPdfSelection({
                  documentId: first.document_id,
                  docCode: first.doc_code,
                  version: first.version,
                  title: first.title,
                  effectiveFrom: first.effective_from,
                  effectiveTo: first.effective_to,
                  accessRoles: first.access_roles,
                  pageNumber: first.page_number,
                  bbox: first.bbox,
                  citationIndex: first.index,
                  sectionHeader: first.section_header,
                });
              }
              if (meta.supersession_alert.detected && meta.supersession_alert.old_doc_id && meta.supersession_alert.new_doc_id) {
                setDiffPair({
                  oldId: meta.supersession_alert.old_doc_id,
                  newId: meta.supersession_alert.new_doc_id,
                });
              }
            },
            onDone: () => {
              setBriefs((prev) =>
                prev.map((b) => (b.id === id ? { ...b, streaming: false } : b)),
              );
            },
            onError: (msg) => {
              setBriefs((prev) =>
                prev.map((b) => (b.id === id ? { ...b, error: msg, streaming: false } : b)),
              );
            },
          },
        );
      } catch (err) {
        if ((err as Error).name !== "AbortError") {
          const msg = err instanceof Error ? err.message : "Query failed";
          setBriefs((prev) =>
            prev.map((b) => (b.id === id ? { ...b, error: msg, streaming: false } : b)),
          );
        }
      } finally {
        setIsStreaming(false);
      }
    },
    [token, role, asOfDate, bypassCache, isStreaming, recordExecutedQuery],
  );

  useEffect(() => {
    registerRerunHandler((q) => {
      void executeQuery(q);
    });
    return () => registerRerunHandler(null);
  }, [registerRerunHandler, executeQuery]);

  // Resizable split-pane mouse handling
  useEffect(() => {
    const onMove = (e: MouseEvent) => {
      if (!draggingRef.current || !containerRef.current) return;
      const rect = containerRef.current.getBoundingClientRect();
      if (rect.width <= 0) return;
      const pct = ((e.clientX - rect.left) / rect.width) * 100;
      setLeftPercent(Math.max(32, Math.min(62, pct)));
    };
    const onUp = () => {
      draggingRef.current = false;
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    return () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
  }, []);

  const activeBrief = briefs.find((b) => b.id === activeBriefId) ?? briefs[briefs.length - 1] ?? null;
  const activeMetadata = activeBrief?.metadata ?? null;

  const handleSelectCitation = (brief: BriefEntry, cit: CitationDTO) => {
    setActiveBriefId(brief.id);
    setPdfSelection({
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
    });
    setActiveTab("pdf");
  };

  const handleInspectCandidate = (cand: XRayCandidateDTO) => {
    setPdfSelection({
      documentId: cand.document_id,
      docCode: cand.doc_code,
      version: cand.version,
      pageNumber: cand.page_number,
      bbox: cand.bbox,
      sectionHeader: cand.section_header,
    });
    setActiveTab("pdf");
  };

  const handleInspectDiff = (brief: BriefEntry, alert: SupersessionDTO) => {
    setActiveBriefId(brief.id);
    if (alert.old_doc_id && alert.new_doc_id) {
      setDiffPair({ oldId: alert.old_doc_id, newId: alert.new_doc_id });
    }
    setActiveTab("diff");
  };

  return (
    <div
      ref={containerRef}
      className="flex flex-col lg:flex-row w-full lg:h-[calc(100vh-52px)] lg:overflow-hidden"
    >
      {/* Left Pane: Compliance Briefs & Query Composer */}
      <div
        className="w-full lg:h-full min-w-0 border-b lg:border-b-0 border-subtle flex flex-col"
        style={{ flexBasis: `${leftPercent}%` }}
      >
        <ChatPanel
          briefs={briefs}
          activeBriefId={activeBrief?.id ?? null}
          isStreaming={isStreaming}
          onSubmitQuery={(q) => void executeQuery(q)}
          onSelectCitation={handleSelectCitation}
          onOpenXRay={(brief) => {
            setActiveBriefId(brief.id);
            setActiveTab("xray");
          }}
          onInspectDiff={handleInspectDiff}
        />
      </div>

      {/* Resizable Divider Handle */}
      <div
        role="separator"
        aria-orientation="vertical"
        onMouseDown={() => {
          draggingRef.current = true;
        }}
        className="hidden lg:flex w-[4px] shrink-0 cursor-col-resize bg-subtle hover:bg-cite/70 transition-colors"
        title="Drag to resize split panes"
      />

      {/* Right Pane: Tri-Mode Glass-Box Inspector */}
      <div
        className="w-full lg:h-full min-w-0 flex flex-col bg-surface"
        style={{ flexBasis: `${100 - leftPercent}%` }}
      >
        <div className="shrink-0 h-[40px] border-b border-subtle bg-surface px-3 flex items-center gap-1">
          <button
            type="button"
            data-testid="tab-pdf"
            onClick={() => setActiveTab("pdf")}
            className={`inline-flex items-center gap-1.5 rounded-[4px] px-2.5 py-1 text-[12px] font-medium transition-colors ${
              activeTab === "pdf"
                ? "bg-elevated text-ink-primary border border-strong"
                : "text-ink-secondary hover:text-ink-primary border border-transparent"
            }`}
          >
            <FileText className="w-3.5 h-3.5 text-cite" />
            <span>1. PDF Source</span>
          </button>

          <button
            type="button"
            data-testid="tab-xray"
            onClick={() => setActiveTab("xray")}
            className={`inline-flex items-center gap-1.5 rounded-[4px] px-2.5 py-1 text-[12px] font-medium transition-colors ${
              activeTab === "xray"
                ? "bg-elevated text-ink-primary border border-strong"
                : "text-ink-secondary hover:text-ink-primary border border-transparent"
            }`}
          >
            <Cpu className="w-3.5 h-3.5 text-active" />
            <span>2. Retrieval X-Ray</span>
          </button>

          <button
            type="button"
            data-testid="tab-diff"
            onClick={() => setActiveTab("diff")}
            className={`inline-flex items-center gap-1.5 rounded-[4px] px-2.5 py-1 text-[12px] font-medium transition-colors ${
              activeTab === "diff"
                ? "bg-elevated text-ink-primary border border-strong"
                : "text-ink-secondary hover:text-ink-primary border border-transparent"
            }`}
          >
            <GitCompareArrows className="w-3.5 h-3.5 text-superseded" />
            <span>3. Policy Diff</span>
            {activeMetadata?.supersession_alert.detected && (
              <span className="h-1.5 w-1.5 rounded-full bg-superseded" />
            )}
          </button>
        </div>

        <div className="flex-1 min-h-0">
          {activeTab === "pdf" && (
            <PdfBoundingViewer
              selection={pdfSelection}
              citations={activeMetadata?.citations ?? []}
              visibleDocs={visibleDocs}
              onSelectCitation={(cit) => {
                if (activeBrief) handleSelectCitation(activeBrief, cit);
              }}
              onSelectDocument={(doc) => {
                setPdfSelection({
                  documentId: doc.id,
                  docCode: doc.doc_code,
                  version: doc.version,
                  title: doc.title,
                  effectiveFrom: doc.effective_from,
                  effectiveTo: doc.effective_to || "",
                  accessRoles: doc.access_roles,
                  pageNumber: 1,
                  bbox: null,
                });
              }}
            />
          )}

          {activeTab === "xray" && (
            <RetrievalXRay
              metadata={activeMetadata}
              onInspectCandidate={handleInspectCandidate}
            />
          )}

          {activeTab === "diff" && (
            <PolicyDiffViewer
              visibleDocs={visibleDocs}
              initialOldDocId={diffPair?.oldId}
              initialNewDocId={diffPair?.newId}
            />
          )}
        </div>
      </div>
    </div>
  );
}
