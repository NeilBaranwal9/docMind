"use client";

import React, { useEffect, useRef, useState } from "react";
import { Cpu, FileText, GitCompareArrows } from "lucide-react";
import { ChatPanel } from "@/components/ChatPanel";
import { useDocMind } from "@/components/DocMindProvider";
import { PdfBoundingViewer } from "@/components/PdfBoundingViewer";
import { PolicyDiffViewer } from "@/components/PolicyDiffViewer";
import { RetrievalXRay } from "@/components/RetrievalXRay";
import { useWorkbenchStream } from "@/components/useWorkbenchStream";
import { fetchDocuments } from "@/lib/api";
import type { BriefEntry, CitationDTO, DocumentRecord, SupersessionDTO, XRayCandidateDTO } from "@/lib/types";

type InspectorTab = "pdf" | "xray" | "diff";

function InspectorTabBar({
  activeTab,
  hasSupersession,
  onSelect,
}: {
  activeTab: InspectorTab;
  hasSupersession: boolean;
  onSelect: (tab: InspectorTab) => void;
}) {
  const tabClass = (tab: InspectorTab) =>
    `inline-flex items-center gap-1.5 rounded-[4px] px-2.5 py-1 text-[12px] font-medium transition-colors ${
      activeTab === tab
        ? "bg-elevated text-ink-primary border border-strong"
        : "text-ink-secondary hover:text-ink-primary border border-transparent"
    }`;

  return (
    <div className="shrink-0 h-[40px] border-b border-subtle bg-surface px-3 flex items-center gap-1">
      <button type="button" data-testid="tab-pdf" onClick={() => onSelect("pdf")} className={tabClass("pdf")}>
        <FileText className="w-3.5 h-3.5 text-cite" />
        <span>1. PDF Source</span>
      </button>
      <button type="button" data-testid="tab-xray" onClick={() => onSelect("xray")} className={tabClass("xray")}>
        <Cpu className="w-3.5 h-3.5 text-active" />
        <span>2. Retrieval X-Ray</span>
      </button>
      <button type="button" data-testid="tab-diff" onClick={() => onSelect("diff")} className={tabClass("diff")}>
        <GitCompareArrows className="w-3.5 h-3.5 text-superseded" />
        <span>3. Policy Diff</span>
        {hasSupersession && <span className="h-1.5 w-1.5 rounded-full bg-superseded" />}
      </button>
    </div>
  );
}

function useSplitResize(containerRef: React.RefObject<HTMLDivElement | null>, draggingRef: React.MutableRefObject<boolean>, setLeftPercent: (pct: number) => void) {
  useEffect(() => {
    const onMove = (e: MouseEvent) => {
      if (!draggingRef.current || !containerRef.current) return;
      const rect = containerRef.current.getBoundingClientRect();
      if (rect.width > 0) setLeftPercent(Math.max(32, Math.min(62, ((e.clientX - rect.left) / rect.width) * 100)));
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
  }, [containerRef, draggingRef, setLeftPercent]);
}

function docToPdfSelection(doc: DocumentRecord) {
  return {
    documentId: doc.id,
    docCode: doc.doc_code,
    version: doc.version,
    title: doc.title,
    effectiveFrom: doc.effective_from,
    effectiveTo: doc.effective_to ?? "",
    accessRoles: doc.access_roles,
    pageNumber: 1,
    bbox: null,
  };
}

export default function WorkbenchPage() {
  const { token, role, asOfDate, bypassCache, recordExecutedQuery, registerRerunHandler } = useDocMind();
  const [leftPercent, setLeftPercent] = useState(44);
  const draggingRef = useRef(false);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [activeTab, setActiveTab] = useState<InspectorTab>("pdf");
  const [visibleDocs, setVisibleDocs] = useState<DocumentRecord[]>([]);
  const wb = useWorkbenchStream({ token, role, asOfDate, bypassCache, recordExecutedQuery });

  useSplitResize(containerRef, draggingRef, setLeftPercent);

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    fetchDocuments(token)
      .then((res) => { if (!cancelled) setVisibleDocs(res.documents); })
      .catch(() => { if (!cancelled) setVisibleDocs([]); });
    return () => { cancelled = true; };
  }, [token, role]);

  useEffect(() => {
    registerRerunHandler((q) => void wb.executeQuery(q));
    return () => registerRerunHandler(null);
  }, [registerRerunHandler, wb.executeQuery]); // eslint-disable-line react-hooks/exhaustive-deps

  const activeBrief = wb.briefs.find((b) => b.id === wb.activeBriefId) ?? wb.briefs[wb.briefs.length - 1] ?? null;
  const activeMetadata = activeBrief?.metadata ?? null;

  const handleSelectCitation = (brief: BriefEntry, cit: CitationDTO) => {
    wb.setActiveBriefId(brief.id);
    wb.setPdfSelection({
      documentId: cit.document_id, docCode: cit.doc_code, version: cit.version, title: cit.title,
      effectiveFrom: cit.effective_from, effectiveTo: cit.effective_to, accessRoles: cit.access_roles,
      pageNumber: cit.page_number, bbox: cit.bbox, citationIndex: cit.index, sectionHeader: cit.section_header,
    });
    setActiveTab("pdf");
  };

  const handleInspectCandidate = (cand: XRayCandidateDTO) => {
    wb.setPdfSelection({
      documentId: cand.document_id, docCode: cand.doc_code, version: cand.version,
      pageNumber: cand.page_number, bbox: cand.bbox, sectionHeader: cand.section_header,
    });
    setActiveTab("pdf");
  };

  const handleInspectDiff = (brief: BriefEntry, alert: SupersessionDTO) => {
    wb.setActiveBriefId(brief.id);
    if (alert.old_doc_id && alert.new_doc_id) wb.setDiffPair({ oldId: alert.old_doc_id, newId: alert.new_doc_id });
    setActiveTab("diff");
  };

  return (
    <div ref={containerRef} className="flex flex-col lg:flex-row w-full lg:h-[calc(100vh-52px)] lg:overflow-hidden">
      <div className="w-full lg:h-full min-w-0 border-b lg:border-b-0 border-subtle flex flex-col" style={{ flexBasis: `${leftPercent}%` }}>
        <ChatPanel
          briefs={wb.briefs}
          activeBriefId={activeBrief?.id ?? null}
          isStreaming={wb.isStreaming}
          onSubmitQuery={(q) => void wb.executeQuery(q)}
          onSelectCitation={handleSelectCitation}
          onOpenXRay={(brief) => { wb.setActiveBriefId(brief.id); setActiveTab("xray"); }}
          onInspectDiff={handleInspectDiff}
        />
      </div>
      <div
        role="separator"
        aria-orientation="vertical"
        onMouseDown={() => { draggingRef.current = true; }}
        className="hidden lg:flex w-[4px] shrink-0 cursor-col-resize bg-subtle hover:bg-cite/70 transition-colors"
        title="Drag to resize split panes"
      />
      <div className="w-full lg:h-full min-w-0 flex flex-col bg-surface" style={{ flexBasis: `${100 - leftPercent}%` }}>
        <InspectorTabBar activeTab={activeTab} hasSupersession={Boolean(activeMetadata?.supersession_alert.detected)} onSelect={setActiveTab} />
        <div className="flex-1 min-h-0">
          {activeTab === "pdf" && (
            <PdfBoundingViewer
              selection={wb.pdfSelection}
              citations={activeMetadata?.citations ?? []}
              visibleDocs={visibleDocs}
              onSelectCitation={(cit) => { if (activeBrief) handleSelectCitation(activeBrief, cit); }}
              onSelectDocument={(doc) => wb.setPdfSelection(docToPdfSelection(doc))}
            />
          )}
          {activeTab === "xray" && <RetrievalXRay metadata={activeMetadata} onInspectCandidate={handleInspectCandidate} />}
          {activeTab === "diff" && <PolicyDiffViewer visibleDocs={visibleDocs} initialOldDocId={wb.diffPair?.oldId} initialNewDocId={wb.diffPair?.newId} />}
        </div>
      </div>
    </div>
  );
}
