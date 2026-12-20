"use client";

import React, { useEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, FileSearch, Lock, ZoomIn, ZoomOut } from "lucide-react";
import { fetchDocumentPdfBytes } from "@/lib/api";
import { useDocMind } from "@/components/DocMindProvider";
import type { BBox, CitationDTO, DocumentRecord } from "@/lib/types";

export interface PdfSelection {
  documentId: string;
  docCode: string;
  version: string;
  title?: string;
  effectiveFrom?: string;
  effectiveTo?: string;
  accessRoles?: string[];
  pageNumber: number;
  bbox: BBox | null;
  citationIndex?: number;
  sectionHeader?: string;
}

interface PdfBoundingViewerProps {
  selection: PdfSelection | null;
  citations: CitationDTO[];
  visibleDocs: DocumentRecord[];
  onSelectCitation: (cit: CitationDTO) => void;
  onSelectDocument: (doc: DocumentRecord) => void;
}

function isBenignPdfTeardownError(err: unknown): boolean {
  const name = err && typeof err === "object" && "name" in err ? String((err as { name?: unknown }).name) : "";
  const msg = err instanceof Error ? err.message : String(err);
  return (
    name === "RenderingCancelledException" ||
    msg.includes("Transport destroyed") ||
    msg.includes("Worker was destroyed") ||
    msg.includes("sendWithPromise") ||
    msg.includes("cancelled")
  );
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
  const activeProxyRef = useRef<import("pdfjs-dist").PDFDocumentProxy | null>(null);
  const activeRenderTaskRef = useRef<import("pdfjs-dist").RenderTask | null>(null);
  const loadGenRef = useRef<number>(0);

  const [pdfDoc, setPdfDoc] = useState<import("pdfjs-dist").PDFDocumentProxy | null>(null);
  const [pageCount, setPageCount] = useState<number>(1);
  const [pageNumber, setPageNumber] = useState<number>(1);
  const [zoom, setZoom] = useState<number>(1.05);
  const [canvasDims, setCanvasDims] = useState<{ width: number; height: number }>({
    width: 612,
    height: 792,
  });
  const [loadingPdf, setLoadingPdf] = useState<boolean>(false);
  const [pdfError, setPdfError] = useState<string | null>(null);

  const activeDocId = selection?.documentId ?? visibleDocs[0]?.id ?? null;
  const activeMeta = useMemoMeta(selection, visibleDocs, activeDocId);

  useEffect(() => {
    if (selection?.pageNumber) {
      setPageNumber(selection.pageNumber);
    } else {
      setPageNumber(1);
    }
  }, [selection?.documentId, selection?.pageNumber, selection?.citationIndex]);

  useEffect(() => {
    if (!token || !activeDocId) {
      setPdfDoc(null);
      return;
    }

    const gen = ++loadGenRef.current;
    let cancelled = false;

    async function load() {
      setLoadingPdf(true);
      setPdfError(null);
      try {
        const [pdfjsLib, bytes] = await Promise.all([
          import("pdfjs-dist"),
          fetchDocumentPdfBytes(token!, activeDocId!),
        ]);
        if (cancelled || gen !== loadGenRef.current) return;
        pdfjsLib.GlobalWorkerOptions.workerSrc = "/pdf.worker.min.mjs";

        const loadingTask = pdfjsLib.getDocument({ data: new Uint8Array(bytes) });
        const nextProxy = await loadingTask.promise;
        if (cancelled || gen !== loadGenRef.current) {
          void nextProxy.destroy().catch(() => {});
          return;
        }

        // Cancel any in-flight render before swapping proxies to prevent sendWithPromise races
        if (activeRenderTaskRef.current) {
          try {
            activeRenderTaskRef.current.cancel();
          } catch {
            // ignore already completed task
          }
          activeRenderTaskRef.current = null;
        }

        const prevProxy = activeProxyRef.current;
        activeProxyRef.current = nextProxy;
        setPdfDoc(nextProxy);
        setPageCount(nextProxy.numPages);

        if (prevProxy && prevProxy !== nextProxy) {
          setTimeout(() => {
            void prevProxy.destroy().catch(() => {});
          }, 0);
        }
      } catch (err) {
        if (!cancelled && gen === loadGenRef.current && !isBenignPdfTeardownError(err)) {
          setPdfError(err instanceof Error ? err.message : "Failed to load PDF");
          setPdfDoc(null);
        }
      } finally {
        if (!cancelled && gen === loadGenRef.current) {
          setLoadingPdf(false);
        }
      }
    }

    void load();

    return () => {
      cancelled = true;
    };
  }, [token, activeDocId]);

  useEffect(() => {
    return () => {
      if (activeRenderTaskRef.current) {
        try {
          activeRenderTaskRef.current.cancel();
        } catch {
          // ignore
        }
        activeRenderTaskRef.current = null;
      }
      if (activeProxyRef.current) {
        const proxy = activeProxyRef.current;
        activeProxyRef.current = null;
        setTimeout(() => {
          void proxy.destroy().catch(() => {});
        }, 0);
      }
    };
  }, []);

  useEffect(() => {
    if (!pdfDoc || !canvasRef.current) return;
    if (activeProxyRef.current && pdfDoc !== activeProxyRef.current) return;
    let cancelled = false;
    const renderGen = loadGenRef.current;

    async function renderPage() {
      const clampedPage = Math.max(1, Math.min(pdfDoc!.numPages, pageNumber));
      const page = await pdfDoc!.getPage(clampedPage);
      if (cancelled || renderGen !== loadGenRef.current || !canvasRef.current) return;

      const viewport = page.getViewport({ scale: zoom });
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const canvas = canvasRef.current;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;

      canvas.width = Math.floor(viewport.width * dpr);
      canvas.height = Math.floor(viewport.height * dpr);
      canvas.style.width = `${Math.floor(viewport.width)}px`;
      canvas.style.height = `${Math.floor(viewport.height)}px`;

      setCanvasDims({
        width: Math.floor(viewport.width),
        height: Math.floor(viewport.height),
      });

      if (activeRenderTaskRef.current) {
        try {
          activeRenderTaskRef.current.cancel();
        } catch {
          // ignore
        }
      }

      const renderTask = page.render({
        canvasContext: ctx,
        viewport,
        transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : undefined,
      });
      activeRenderTaskRef.current = renderTask;
      await renderTask.promise;
      if (activeRenderTaskRef.current === renderTask) {
        activeRenderTaskRef.current = null;
      }

      if (!cancelled && highlightRef.current) {
        highlightRef.current.scrollIntoView({ block: "center", behavior: "smooth" });
      }
    }

    void renderPage().catch((err) => {
      if (!cancelled && renderGen === loadGenRef.current && !isBenignPdfTeardownError(err)) {
        setPdfError(err instanceof Error ? err.message : "Failed to render PDF page");
      }
    });

    return () => {
      cancelled = true;
    };
  }, [pdfDoc, pageNumber, zoom, selection?.bbox]);

  const showHighlight =
    Boolean(selection?.bbox) &&
    selection?.documentId === activeDocId &&
    selection?.pageNumber === pageNumber;

  const bbox = selection?.bbox;

  return (
    <div className="flex flex-col h-full bg-[#07090C] min-w-0">
      {/* Document Header Ribbon */}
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
                    className={`rounded-[4px] border px-1.5 py-0.5 font-mono text-[9.5px] ${
                      r === "executive"
                        ? "border-restricted/40 bg-restricted/10 text-restricted"
                        : r === "legal"
                          ? "border-superseded/40 bg-superseded/10 text-superseded"
                          : "border-subtle bg-elevated text-ink-secondary"
                    }`}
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
              onClick={() => setPageNumber((p) => Math.max(1, p - 1))}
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
              onClick={() => setPageNumber((p) => Math.min(pageCount, p + 1))}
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
              onClick={() => setZoom((z) => Math.max(0.65, Number((z - 0.15).toFixed(2))))}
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
              onClick={() => setZoom((z) => Math.min(2.0, Number((z + 0.15).toFixed(2))))}
              className="p-1 text-ink-secondary hover:text-ink-primary"
              title="Zoom in"
            >
              <ZoomIn className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </div>

      {/* Recessed #07090C PDF Stage */}
      <div className="flex-1 overflow-auto p-4 flex justify-center items-start">
        {pdfError ? (
          <div className="my-12 max-w-md rounded-[6px] border border-restricted/40 bg-restricted/10 p-4 text-center space-y-2">
            <Lock className="w-5 h-5 text-restricted mx-auto" />
            <div className="font-mono text-[12px] font-semibold text-restricted">
              PDF Access Blocked / Unavailable
            </div>
            <div className="text-[12px] text-ink-secondary">{pdfError}</div>
          </div>
        ) : !activeDocId ? (
          <div className="my-16 text-center space-y-2 text-ink-muted">
            <FileSearch className="w-6 h-6 mx-auto" />
            <p className="font-mono text-[12px]">
              Run a compliance query and click any [1] citation pill to inspect its bounding box.
            </p>
          </div>
        ) : (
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
        )}
      </div>

      {/* Bottom Citation Quick-Jump Bar */}
      {citations.length > 0 && (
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
      )}
    </div>
  );
}

function useMemoMeta(
  selection: PdfSelection | null,
  visibleDocs: DocumentRecord[],
  activeDocId: string | null,
) {
  const fromList = visibleDocs.find((d) => d.id === activeDocId);
  if (selection && selection.documentId === activeDocId) {
    return {
      docCode: selection.docCode,
      version: selection.version,
      effectiveFrom: selection.effectiveFrom || fromList?.effective_from || "",
      effectiveTo: selection.effectiveTo || fromList?.effective_to || "",
      accessRoles: selection.accessRoles || fromList?.access_roles || [],
    };
  }
  if (!fromList) return null;
  return {
    docCode: fromList.doc_code,
    version: fromList.version,
    effectiveFrom: fromList.effective_from,
    effectiveTo: fromList.effective_to || "",
    accessRoles: fromList.access_roles,
  };
}
