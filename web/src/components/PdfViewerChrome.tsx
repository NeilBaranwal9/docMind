"use client";

import React from "react";
import { ChevronLeft, ChevronRight, FileSearch, Lock, ZoomIn, ZoomOut } from "lucide-react";
import type { CitationDTO, DocumentRecord } from "@/lib/types";
import {
  roleChipClass,
  type PdfActiveMeta,
  type PdfSelection,
} from "@/components/pdfViewerUtils";

interface PdfHeaderRibbonProps {
  visibleDocs: DocumentRecord[];
  activeDocId: string | null;
  activeMeta: PdfActiveMeta | null;
  pageNumber: number;
  pageCount: number;
  zoom: number;
  onSelectDocument: (doc: DocumentRecord) => void;
  onPrevPage: () => void;
  onNextPage: () => void;
  onZoomOut: () => void;
  onZoomIn: () => void;
}

export function PdfHeaderRibbon({
  visibleDocs,
  activeDocId,
  activeMeta,
  pageNumber,
  pageCount,
  zoom,
  onSelectDocument,
  onPrevPage,
  onNextPage,
  onZoomOut,
  onZoomIn,
}: PdfHeaderRibbonProps) {
  return (
    <div className="shrink-0 border-b border-subtle bg-surface px-3 py-2 flex flex-wrap items-center justify-between gap-2">
      <div className="flex flex-wrap items-center gap-2 min-w-0">
        {visibleDocs.length > 0 ? (
          <select
            aria-label="Select RLS-visible PDF document"
            data-testid="pdf-doc-selector"
            value={activeDocId ?? ""}
            onChange={(e) => {
              const chosen = visibleDocs.find((d) => d.id === e.target.value);
              if (chosen) onSelectDocument(chosen);
            }}
            className="rounded-[4px] border border-subtle bg-elevated px-2 py-1 font-mono text-[11px] text-ink-primary outline-none max-w-[230px]"
          >
            {visibleDocs.map((d) => (
              <option key={d.id} value={d.id}>
                {d.doc_code} {d.version} — {d.title}
              </option>
            ))}
          </select>
        ) : (
          <span className="font-mono text-[11px] text-ink-muted">No document selected</span>
        )}
        {activeMeta && (
          <>
            <span className="font-mono text-[10.5px] text-ink-secondary tabular-nums">
              {activeMeta.effectiveFrom} → {activeMeta.effectiveTo || "Present"}
            </span>
            <div className="flex items-center gap-1">
              {activeMeta.accessRoles.map((r) => (
                <span
                  key={r}
                  className={`rounded-[4px] border px-1.5 py-0.5 font-mono text-[9.5px] ${roleChipClass(r)}`}
                >
                  {r}
                </span>
              ))}
            </div>
          </>
        )}
      </div>
      <div className="flex items-center gap-1.5 font-mono text-[11px] shrink-0">
        <div className="flex items-center rounded-[4px] border border-subtle bg-elevated">
          <button
            type="button"
            onClick={onPrevPage}
            disabled={pageNumber <= 1}
            className="p-1 text-ink-secondary hover:text-ink-primary disabled:opacity-35"
            title="Previous page"
          >
            <ChevronLeft className="w-3.5 h-3.5" />
          </button>
          <span className="px-2 text-[11px] text-ink-primary tabular-nums">
            {pageNumber} / {pageCount}
          </span>
          <button
            type="button"
            onClick={onNextPage}
            disabled={pageNumber >= pageCount}
            className="p-1 text-ink-secondary hover:text-ink-primary disabled:opacity-35"
            title="Next page"
          >
            <ChevronRight className="w-3.5 h-3.5" />
          </button>
        </div>
        <div className="flex items-center rounded-[4px] border border-subtle bg-elevated">
          <button
            type="button"
            onClick={onZoomOut}
            className="p-1 text-ink-secondary hover:text-ink-primary"
            title="Zoom out"
          >
            <ZoomOut className="w-3.5 h-3.5" />
          </button>
          <span className="px-1.5 text-[10.5px] text-ink-secondary tabular-nums">
            {Math.round(zoom * 100)}%
          </span>
          <button
            type="button"
            onClick={onZoomIn}
            className="p-1 text-ink-secondary hover:text-ink-primary"
            title="Zoom in"
          >
            <ZoomIn className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>
    </div>
  );
}

interface PdfCanvasStageProps {
  pdfError: string | null;
  activeDocId: string | null;
  loadingPdf: boolean;
  canvasDims: { width: number; height: number };
  canvasRef: React.RefObject<HTMLCanvasElement | null>;
  highlightRef: React.RefObject<HTMLDivElement | null>;
  showHighlight: boolean;
  selection: PdfSelection | null;
  pageNumber: number;
}

export function PdfCanvasStage({
  pdfError,
  activeDocId,
  loadingPdf,
  canvasDims,
  canvasRef,
  highlightRef,
  showHighlight,
  selection,
  pageNumber,
}: PdfCanvasStageProps) {
  if (pdfError) {
    return (
      <div className="my-12 max-w-md rounded-[6px] border border-restricted/40 bg-restricted/10 p-4 text-center space-y-2">
        <Lock className="w-5 h-5 text-restricted mx-auto" />
        <div className="font-mono text-[12px] font-semibold text-restricted">
          PDF Access Blocked / Unavailable
        </div>
        <div className="text-[12px] text-ink-secondary">{pdfError}</div>
      </div>
    );
  }
  if (!activeDocId) {
    return (
      <div className="my-16 text-center space-y-2 text-ink-muted">
        <FileSearch className="w-6 h-6 mx-auto" />
        <p className="font-mono text-[12px]">
          Run a compliance query and click any [1] citation pill to inspect its bounding box.
        </p>
      </div>
    );
  }
  const bbox = selection?.bbox;
  return (
    <div
      data-testid="pdf-page-container"
      className="relative bg-white shadow-2xl border border-subtle shrink-0"
      style={{ width: canvasDims.width, height: canvasDims.height }}
    >
      {loadingPdf && (
        <div className="absolute inset-0 z-20 flex items-center justify-center bg-canvas/70 font-mono text-[11px] text-cite">
          Streaming authorized PDF bytes...
        </div>
      )}
      <canvas ref={canvasRef} data-testid="pdf-canvas" className="block" />
      {showHighlight && bbox && (
        <div
          ref={highlightRef}
          data-testid="bbox-highlight"
          className="bbox-highlight"
          style={{
            left: `${bbox.x0 * 100}%`,
            top: `${bbox.y0 * 100}%`,
            width: `${(bbox.x1 - bbox.x0) * 100}%`,
            height: `${(bbox.y1 - bbox.y0) * 100}%`,
          }}
        >
          <span className="absolute -top-5 left-0 rounded-[3px] bg-cite px-1.5 py-0.5 font-mono text-[10px] font-semibold text-[#0A0C0F] whitespace-nowrap shadow">
            {selection?.citationIndex ? `C${selection.citationIndex}` : "CHUNK"} ·{" "}
            {selection?.sectionHeader || `p.${pageNumber}`}
          </span>
        </div>
      )}
    </div>
  );
}

export function PdfCitationBar({
  citations,
  selection,
  onSelectCitation,
}: {
  citations: CitationDTO[];
  selection: PdfSelection | null;
  onSelectCitation: (cit: CitationDTO) => void;
}) {
  if (citations.length === 0) return null;
  return (
    <div className="shrink-0 border-t border-subtle bg-surface px-3 py-2 flex items-center gap-1.5 overflow-x-auto">
      <span className="font-mono text-[10px] uppercase tracking-wider text-ink-muted shrink-0 mr-1">
        Citations:
      </span>
      {citations.map((cit) => {
        const active =
          selection?.documentId === cit.document_id &&
          selection?.pageNumber === cit.page_number &&
          selection?.citationIndex === cit.index;
        return (
          <button
            key={cit.chunk_id}
            type="button"
            onClick={() => onSelectCitation(cit)}
            className={`rounded-[4px] border px-2 py-1 font-mono text-[10.5px] whitespace-nowrap transition-colors ${
              active
                ? "border-cite bg-cite/20 text-cite font-semibold"
                : "border-subtle bg-elevated text-ink-secondary hover:border-strong hover:text-ink-primary"
            }`}
          >
            [{cit.index}] {cit.doc_code} {cit.version} p.{cit.page_number}
          </button>
        );
      })}
    </div>
  );
}
