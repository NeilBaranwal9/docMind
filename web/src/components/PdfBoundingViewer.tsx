"use client";

import React, { useEffect, useRef, useState } from "react";
import { useDocMind } from "@/components/DocMindProvider";
import { PdfCanvasStage, PdfCitationBar, PdfHeaderRibbon } from "@/components/PdfViewerChrome";
import { isBenignPdfTeardownError, resolveActivePdfMeta, type PdfSelection } from "@/components/pdfViewerUtils";
import { renderPdfPageToCanvas, usePdfDocumentProxy } from "@/components/usePdfDocument";
import type { CitationDTO, DocumentRecord } from "@/lib/types";

export type { PdfSelection };

interface PdfBoundingViewerProps {
  selection: PdfSelection | null;
  citations: CitationDTO[];
  visibleDocs: DocumentRecord[];
  onSelectCitation: (cit: CitationDTO) => void;
  onSelectDocument: (doc: DocumentRecord) => void;
}

function runPageRenderEffect(
  state: ReturnType<typeof usePdfDocumentProxy>,
  canvas: HTMLCanvasElement,
  highlightRef: React.RefObject<HTMLDivElement | null>,
  pageNumber: number,
  zoom: number,
  isStale: () => boolean,
  onDims: (dims: { width: number; height: number }) => void,
) {
  const doc = state.pdfDoc;
  if (!doc) return;
  renderPdfPageToCanvas({ doc, pageNumber, zoom, canvas, activeRenderTaskRef: state.activeRenderTaskRef, isStale, onDims })
    .then((fresh) => {
      if (fresh && highlightRef.current) highlightRef.current.scrollIntoView({ block: "center", behavior: "smooth" });
    })
    .catch((err) => {
      if (!isStale() && !isBenignPdfTeardownError(err)) {
        state.setPdfError(err instanceof Error ? err.message : "Failed to render PDF page");
      }
    });
}

function isReadyToRender(state: ReturnType<typeof usePdfDocumentProxy>, canvas: HTMLCanvasElement | null): canvas is HTMLCanvasElement {
  if (!state.pdfDoc || !canvas) return false;
  return !state.activeProxyRef.current || state.pdfDoc === state.activeProxyRef.current;
}

function usePdfPageRender(
  state: ReturnType<typeof usePdfDocumentProxy>,
  canvasRef: React.RefObject<HTMLCanvasElement | null>,
  highlightRef: React.RefObject<HTMLDivElement | null>,
  pageNumber: number,
  zoom: number,
  bboxKey: unknown,
  onDims: (dims: { width: number; height: number }) => void,
) {
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!isReadyToRender(state, canvas)) return;
    let cancelled = false;
    const renderGen = state.loadGenRef.current;
    const isStale = () => cancelled || renderGen !== state.loadGenRef.current;
    runPageRenderEffect(state, canvas, highlightRef, pageNumber, zoom, isStale, onDims);
    return () => {
      cancelled = true;
    };
  }, [state.pdfDoc, pageNumber, zoom, bboxKey]); // eslint-disable-line react-hooks/exhaustive-deps
}

export function PdfBoundingViewer({
  selection,
  citations,
  visibleDocs,
  onSelectCitation,
  onSelectDocument,
}: PdfBoundingViewerProps) {
  const { token } = useDocMind();
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const highlightRef = useRef<HTMLDivElement | null>(null);
  const [pageNumber, setPageNumber] = useState(1);
  const [zoom, setZoom] = useState(1.05);
  const [canvasDims, setCanvasDims] = useState({ width: 612, height: 792 });

  const activeDocId = selection?.documentId ?? visibleDocs[0]?.id ?? null;
  const activeMeta = resolveActivePdfMeta(selection, visibleDocs, activeDocId);
  const state = usePdfDocumentProxy(token, activeDocId);

  useEffect(() => {
    setPageNumber(selection?.pageNumber ?? 1);
  }, [selection?.documentId, selection?.pageNumber, selection?.citationIndex]);

  usePdfPageRender(state, canvasRef, highlightRef, pageNumber, zoom, selection?.bbox, setCanvasDims);

  const showHighlight = Boolean(
    selection?.bbox && selection.documentId === activeDocId && selection.pageNumber === pageNumber,
  );

  return (
    <div className="flex flex-col h-full bg-[#07090C] min-w-0">
      <PdfHeaderRibbon
        visibleDocs={visibleDocs}
        activeDocId={activeDocId}
        activeMeta={activeMeta}
        pageNumber={pageNumber}
        pageCount={state.pageCount}
        zoom={zoom}
        onSelectDocument={onSelectDocument}
        onPrevPage={() => setPageNumber((p) => Math.max(1, p - 1))}
        onNextPage={() => setPageNumber((p) => Math.min(state.pageCount, p + 1))}
        onZoomOut={() => setZoom((z) => Math.max(0.65, Number((z - 0.15).toFixed(2))))}
        onZoomIn={() => setZoom((z) => Math.min(2.0, Number((z + 0.15).toFixed(2))))}
      />
      <div className="flex-1 overflow-auto p-4 flex justify-center items-start">
        <PdfCanvasStage
          pdfError={state.pdfError}
          activeDocId={activeDocId}
          loadingPdf={state.loadingPdf}
          canvasDims={canvasDims}
          canvasRef={canvasRef}
          highlightRef={highlightRef}
          showHighlight={showHighlight}
          selection={selection}
          pageNumber={pageNumber}
        />
      </div>
      <PdfCitationBar citations={citations} selection={selection} onSelectCitation={onSelectCitation} />
    </div>
  );
}
