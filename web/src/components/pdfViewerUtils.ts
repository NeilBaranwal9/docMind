import type { BBox, DocumentRecord } from "@/lib/types";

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

export interface PdfActiveMeta {
  docCode: string;
  version: string;
  effectiveFrom: string;
  effectiveTo: string;
  accessRoles: string[];
}

const BENIGN_TEARDOWN_SUBSTRINGS = [
  "Transport destroyed",
  "Worker was destroyed",
  "sendWithPromise",
  "cancelled",
];

export function isBenignPdfTeardownError(err: unknown): boolean {
  const name =
    err && typeof err === "object" && "name" in err
      ? String((err as { name?: unknown }).name)
      : "";
  if (name === "RenderingCancelledException") return true;
  const msg = err instanceof Error ? err.message : String(err);
  return BENIGN_TEARDOWN_SUBSTRINGS.some((sub) => msg.includes(sub));
}

function metaFromSelection(selection: PdfSelection, fromList?: DocumentRecord): PdfActiveMeta {
  return {
    docCode: selection.docCode,
    version: selection.version,
    effectiveFrom: selection.effectiveFrom ?? fromList?.effective_from ?? "",
    effectiveTo: selection.effectiveTo ?? fromList?.effective_to ?? "",
    accessRoles: selection.accessRoles ?? fromList?.access_roles ?? [],
  };
}

export function resolveActivePdfMeta(
  selection: PdfSelection | null,
  visibleDocs: DocumentRecord[],
  activeDocId: string | null,
): PdfActiveMeta | null {
  const fromList = visibleDocs.find((d) => d.id === activeDocId);
  if (selection && selection.documentId === activeDocId) {
    return metaFromSelection(selection, fromList);
  }
  if (!fromList) return null;
  return {
    docCode: fromList.doc_code,
    version: fromList.version,
    effectiveFrom: fromList.effective_from,
    effectiveTo: fromList.effective_to ?? "",
    accessRoles: fromList.access_roles,
  };
}

export function cancelRenderTask(
  taskRef: React.MutableRefObject<import("pdfjs-dist").RenderTask | null>,
): void {
  const task = taskRef.current;
  if (!task) return;
  taskRef.current = null;
  try {
    task.cancel();
  } catch (err) {
    if (!isBenignPdfTeardownError(err)) {
      console.warn("pdf.js render cancel warning:", err);
    }
  }
}

export function destroyProxyDeferred(
  proxy: import("pdfjs-dist").PDFDocumentProxy | null,
): void {
  if (!proxy) return;
  setTimeout(() => {
    void proxy.destroy().catch(() => {});
  }, 0);
}

export function roleChipClass(roleTag: string): string {
  if (roleTag === "executive") return "border-restricted/40 bg-restricted/10 text-restricted";
  if (roleTag === "legal") return "border-superseded/40 bg-superseded/10 text-superseded";
  return "border-subtle bg-elevated text-ink-secondary";
}
