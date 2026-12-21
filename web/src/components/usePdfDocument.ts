"use client";

import { useEffect, useRef, useState } from "react";
import { fetchDocumentPdfBytes } from "@/lib/api";
import {
  cancelRenderTask,
  destroyProxyDeferred,
  isBenignPdfTeardownError,
} from "@/components/pdfViewerUtils";

export function usePdfDocumentProxy(token: string | null, activeDocId: string | null) {
  const activeProxyRef = useRef<import("pdfjs-dist").PDFDocumentProxy | null>(null);
  const activeRenderTaskRef = useRef<import("pdfjs-dist").RenderTask | null>(null);
  const loadGenRef = useRef<number>(0);

  const [pdfDoc, setPdfDoc] = useState<import("pdfjs-dist").PDFDocumentProxy | null>(null);
  const [pageCount, setPageCount] = useState(1);
  const [loadingPdf, setLoadingPdf] = useState(false);
  const [pdfError, setPdfError] = useState<string | null>(null);

  useEffect(() => {
    if (!token || !activeDocId) {
      setPdfDoc(null);
      return;
    }
    const gen = ++loadGenRef.current;
    let cancelled = false;
    const isStale = () => cancelled || gen !== loadGenRef.current;

    const load = async () => {
      setLoadingPdf(true);
      setPdfError(null);
      try {
        const [pdfjsLib, bytes] = await Promise.all([
          import("pdfjs-dist"),
          fetchDocumentPdfBytes(token, activeDocId),
        ]);
        if (isStale()) return;
        pdfjsLib.GlobalWorkerOptions.workerSrc = "/pdf.worker.min.mjs";
        const nextProxy = await pdfjsLib.getDocument({ data: new Uint8Array(bytes) }).promise;
        if (isStale()) {
          void nextProxy.destroy().catch(() => {});
          return;
        }
        cancelRenderTask(activeRenderTaskRef);
        const prevProxy = activeProxyRef.current;
        activeProxyRef.current = nextProxy;
        setPdfDoc(nextProxy);
        setPageCount(nextProxy.numPages);
        if (prevProxy && prevProxy !== nextProxy) destroyProxyDeferred(prevProxy);
      } catch (err) {
        if (!isStale() && !isBenignPdfTeardownError(err)) {
          setPdfError(err instanceof Error ? err.message : "Failed to load PDF");
          setPdfDoc(null);
        }
      } finally {
        if (!isStale()) setLoadingPdf(false);
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, [token, activeDocId]);

  useEffect(() => {
    return () => {
      cancelRenderTask(activeRenderTaskRef);
      const proxy = activeProxyRef.current;
      activeProxyRef.current = null;
      destroyProxyDeferred(proxy);
    };
  }, []);

  return { pdfDoc, pageCount, loadingPdf, pdfError, setPdfError, activeProxyRef, activeRenderTaskRef, loadGenRef };
}

export async function renderPdfPageToCanvas(params: {
  doc: import("pdfjs-dist").PDFDocumentProxy;
  pageNumber: number;
  zoom: number;
  canvas: HTMLCanvasElement;
  activeRenderTaskRef: React.MutableRefObject<import("pdfjs-dist").RenderTask | null>;
  isStale: () => boolean;
  onDims: (dims: { width: number; height: number }) => void;
}): Promise<boolean> {
  const clamped = Math.max(1, Math.min(params.doc.numPages, params.pageNumber));
  const page = await params.doc.getPage(clamped);
  if (params.isStale()) return false;
  const viewport = page.getViewport({ scale: params.zoom });
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const ctx = params.canvas.getContext("2d");
  if (!ctx) return false;
  const width = Math.floor(viewport.width);
  const height = Math.floor(viewport.height);
  params.canvas.width = Math.floor(viewport.width * dpr);
  params.canvas.height = Math.floor(viewport.height * dpr);
  params.canvas.style.width = `${width}px`;
  params.canvas.style.height = `${height}px`;
  params.onDims({ width, height });

  cancelRenderTask(params.activeRenderTaskRef);
  const task = page.render({ canvasContext: ctx, viewport, transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : undefined });
  params.activeRenderTaskRef.current = task;
  await task.promise;
  if (params.activeRenderTaskRef.current === task) params.activeRenderTaskRef.current = null;
  return !params.isStale();
}
