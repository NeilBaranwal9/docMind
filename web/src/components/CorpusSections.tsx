"use client";

import React from "react";
import { Eye, GitCompareArrows, X } from "lucide-react";
import { PdfBoundingViewer } from "@/components/PdfBoundingViewer";
import { PolicyDiffViewer } from "@/components/PolicyDiffViewer";
import type { DocumentRecord } from "@/lib/types";

function roleTagClass(role: string): string {
  if (role === "executive") return "border-restricted/40 bg-restricted/10 text-restricted";
  if (role === "legal") return "border-superseded/40 bg-superseded/10 text-superseded";
  if (role === "engineering") return "border-cite/40 bg-cite/10 text-cite";
  return "border-subtle bg-canvas text-ink-secondary";
}

function statusBadgeClass(status: string): string {
  if (status === "ACTIVE") return "border-active/40 bg-active/15 text-active";
  if (status === "SUPERSEDED") return "border-superseded/40 bg-superseded/15 text-superseded";
  return "border-subtle bg-canvas text-ink-muted";
}

export function CorpusDocRow({
  doc,
  status,
  onInspectPdf,
  onInspectDiff,
}: {
  doc: DocumentRecord;
  status: string;
  onInspectPdf: (doc: DocumentRecord) => void;
  onInspectDiff: (oldId: string, newId: string) => void;
}) {
  return (
    <tr data-testid="corpus-doc-row" className="border-b border-subtle/60 hover:bg-elevated/50 transition-colors">
      <td className="py-2.5 px-3 font-mono font-semibold text-ink-primary whitespace-nowrap">
        {doc.doc_code} <span className="text-cite font-normal">{doc.version}</span>
      </td>
      <td className="py-2.5 px-3 max-w-[320px]">
        <div className="text-ink-primary font-medium truncate">{doc.title}</div>
        {doc.supersedes_doc_code && (
          <div className="font-mono text-[10.5px] text-superseded mt-0.5">
            supersedes {doc.supersedes_doc_code} {doc.supersedes_version}
          </div>
        )}
      </td>
      <td className="py-2.5 px-3 font-mono text-[11px] text-ink-secondary">{doc.category}</td>
      <td className="py-2.5 px-3">
        <div className="flex flex-wrap gap-1">
          {doc.access_roles.map((r) => (
            <span key={r} className={`rounded-[4px] border px-1.5 py-0.5 font-mono text-[10px] ${roleTagClass(r)}`}>
              {r}
            </span>
          ))}
        </div>
      </td>
      <td className="py-2.5 px-3 font-mono text-[11px] text-ink-secondary whitespace-nowrap tabular-nums">
        {doc.effective_from} → {doc.effective_to || "Present"}
      </td>
      <td className="py-2.5 px-3 font-mono text-[10px] whitespace-nowrap">
        <span className={`rounded-[4px] border px-1.5 py-0.5 font-semibold ${statusBadgeClass(status)}`}>
          {status}
        </span>
      </td>
      <td className="py-2.5 px-3 text-right font-mono text-ink-primary tabular-nums">{doc.chunk_count}</td>
      <td className="py-2.5 px-3 text-right whitespace-nowrap">
        <div className="inline-flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => onInspectPdf(doc)}
            className="inline-flex items-center gap-1 rounded-[4px] border border-subtle bg-elevated px-2 py-1 font-mono text-[10.5px] text-ink-primary hover:border-cite/60"
          >
            <Eye className="w-3 h-3 text-cite" />
            <span>PDF</span>
          </button>
          {doc.supersedes_doc_id && (
            <button
              type="button"
              onClick={() => onInspectDiff(doc.supersedes_doc_id!, doc.id)}
              className="inline-flex items-center gap-1 rounded-[4px] border border-superseded/40 bg-superseded/10 px-2 py-1 font-mono text-[10.5px] text-superseded hover:bg-superseded/20"
            >
              <GitCompareArrows className="w-3 h-3" />
              <span>Diff</span>
            </button>
          )}
        </div>
      </td>
    </tr>
  );
}

export function CorpusInspectModals({
  docs,
  inspectDoc,
  diffDocs,
  onClosePdf,
  onSelectPdfDoc,
  onCloseDiff,
}: {
  docs: DocumentRecord[];
  inspectDoc: DocumentRecord | null;
  diffDocs: { oldId: string; newId: string } | null;
  onClosePdf: () => void;
  onSelectPdfDoc: (doc: DocumentRecord) => void;
  onCloseDiff: () => void;
}) {
  return (
    <>
      {inspectDoc && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4">
          <div className="w-full max-w-4xl h-[85vh] rounded-[6px] border border-strong bg-surface flex flex-col overflow-hidden">
            <div className="flex items-center justify-between border-b border-subtle bg-elevated px-4 py-2.5">
              <span className="font-mono text-[12px] font-semibold text-ink-primary">
                {inspectDoc.doc_code} {inspectDoc.version} — {inspectDoc.title}
              </span>
              <button type="button" onClick={onClosePdf} className="text-ink-muted hover:text-ink-primary">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="flex-1 min-h-0">
              <PdfBoundingViewer
                selection={{
                  documentId: inspectDoc.id,
                  docCode: inspectDoc.doc_code,
                  version: inspectDoc.version,
                  title: inspectDoc.title,
                  effectiveFrom: inspectDoc.effective_from,
                  effectiveTo: inspectDoc.effective_to || "",
                  accessRoles: inspectDoc.access_roles,
                  pageNumber: 1,
                  bbox: null,
                }}
                citations={[]}
                visibleDocs={docs}
                onSelectCitation={() => {}}
                onSelectDocument={onSelectPdfDoc}
              />
            </div>
          </div>
        </div>
      )}
      {diffDocs && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4">
          <div className="w-full max-w-4xl h-[82vh] rounded-[6px] border border-strong bg-surface flex flex-col overflow-hidden">
            <div className="flex items-center justify-between border-b border-subtle bg-elevated px-4 py-2.5">
              <span className="font-mono text-[12px] font-semibold text-ink-primary">
                Amendment Diff Inspector
              </span>
              <button type="button" onClick={onCloseDiff} className="text-ink-muted hover:text-ink-primary">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="flex-1 min-h-0">
              <PolicyDiffViewer
                visibleDocs={docs}
                initialOldDocId={diffDocs.oldId}
                initialNewDocId={diffDocs.newId}
              />
            </div>
          </div>
        </div>
      )}
    </>
  );
}
