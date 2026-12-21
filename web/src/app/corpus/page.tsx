"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Database, Plus, Search } from "lucide-react";
import { CorpusDocRow, CorpusInspectModals } from "@/components/CorpusSections";
import { useDocMind } from "@/components/DocMindProvider";
import { UploadModal } from "@/components/UploadModal";
import { fetchDocuments } from "@/lib/api";
import type { DocumentRecord } from "@/lib/types";

function resolveDocStatus(doc: DocumentRecord, supersededIds: Set<string>, asOfDate: string): string {
  if (supersededIds.has(doc.id) || (doc.effective_to && doc.effective_to < asOfDate)) return "SUPERSEDED";
  if (doc.effective_from > asOfDate) return "UPCOMING";
  return "ACTIVE";
}

function matchesFilter(doc: DocumentRecord, category: string, query: string): boolean {
  if (category !== "ALL" && doc.category !== category) return false;
  if (!query) return true;
  return (
    doc.doc_code.toLowerCase().includes(query) ||
    doc.title.toLowerCase().includes(query) ||
    doc.category.toLowerCase().includes(query)
  );
}

export default function CorpusVaultPage() {
  const { token, role, asOfDate } = useDocMind();
  const [docs, setDocs] = useState<DocumentRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("ALL");
  const [uploadOpen, setUploadOpen] = useState(false);
  const [inspectDoc, setInspectDoc] = useState<DocumentRecord | null>(null);
  const [diffDocs, setDiffDocs] = useState<{ oldId: string; newId: string } | null>(null);

  const loadDocs = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError(null);
    try {
      setDocs((await fetchDocuments(token)).documents);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load documents");
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void loadDocs();
  }, [loadDocs, role]);

  const categories = useMemo(() => ["ALL", ...Array.from(new Set(docs.map((d) => d.category)))], [docs]);
  const supersededIds = useMemo(
    () => new Set(docs.map((d) => d.supersedes_doc_id).filter(Boolean) as string[]),
    [docs],
  );
  const filteredDocs = useMemo(() => {
    const q = search.trim().toLowerCase();
    return docs.filter((d) => matchesFilter(d, categoryFilter, q));
  }, [docs, search, categoryFilter]);

  return (
    <div className="max-w-[1400px] mx-auto px-4 py-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-subtle pb-3">
        <div>
          <h1 className="text-[16px] font-semibold text-ink-primary flex items-center gap-2">
            <Database className="w-4 h-4 text-cite" />
            <span>Policy Vault &amp; Temporal Lineage Registry</span>
          </h1>
          <p className="text-[12.5px] text-ink-secondary mt-0.5">
            PostgreSQL RLS-filtered view for principal{" "}
            <span className="font-mono font-semibold text-ink-primary uppercase">{role}</span> ·{" "}
            <span data-testid="corpus-doc-count" className="font-mono text-cite tabular-nums">{docs.length}</span>{" "}
            authorized documents visible (out of 14 corpus policies).
          </p>
        </div>
        <button
          type="button"
          data-testid="open-upload-modal-btn"
          onClick={() => setUploadOpen(true)}
          className="inline-flex items-center gap-1.5 rounded-[4px] border border-cite/50 bg-cite/15 px-3 py-1.5 font-mono text-[11px] font-semibold text-cite hover:bg-cite/25 transition-colors"
        >
          <Plus className="w-3.5 h-3.5" />
          <span>Upload Policy / Amendment</span>
        </button>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2.5">
        <div className="relative flex-1 min-w-[220px] max-w-md">
          <Search className="w-3.5 h-3.5 text-ink-muted absolute left-2.5 top-1/2 -translate-y-1/2" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter by doc code, title, or category..."
            className="w-full rounded-[4px] border border-subtle bg-surface pl-8 pr-3 py-1.5 text-[12px] text-ink-primary outline-none focus:border-cite"
          />
        </div>
        <div className="flex flex-wrap items-center gap-1">
          {categories.map((cat) => (
            <button
              key={cat}
              type="button"
              onClick={() => setCategoryFilter(cat)}
              className={`rounded-[4px] border px-2.5 py-1 font-mono text-[11px] ${
                categoryFilter === cat
                  ? "border-cite bg-cite/15 text-cite"
                  : "border-subtle bg-surface text-ink-secondary hover:text-ink-primary"
              }`}
            >
              {cat}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div className="rounded-[6px] border border-restricted/50 bg-restricted/10 p-3 font-mono text-[12px] text-restricted">
          {error}
        </div>
      )}

      <div className="rounded-[6px] border border-subtle bg-surface overflow-x-auto">
        <table className="w-full text-left border-collapse text-[12px]">
          <thead>
            <tr className="border-b border-subtle bg-elevated font-mono text-[10px] uppercase tracking-wider text-ink-muted">
              <th className="py-2.5 px-3">Doc Code</th>
              <th className="py-2.5 px-3">Title &amp; Lineage</th>
              <th className="py-2.5 px-3">Category</th>
              <th className="py-2.5 px-3">Access Roles</th>
              <th className="py-2.5 px-3">Effective Window</th>
              <th className="py-2.5 px-3">Status</th>
              <th className="py-2.5 px-3 text-right">Chunks</th>
              <th className="py-2.5 px-3 text-right">Actions</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr>
                <td colSpan={8} className="py-6 text-center font-mono text-ink-muted">
                  Querying RLS-filtered documents...
                </td>
              </tr>
            ) : (
              filteredDocs.map((doc) => (
                <CorpusDocRow
                  key={doc.id}
                  doc={doc}
                  status={resolveDocStatus(doc, supersededIds, asOfDate)}
                  onInspectPdf={setInspectDoc}
                  onInspectDiff={(oldId, newId) => setDiffDocs({ oldId, newId })}
                />
              ))
            )}
          </tbody>
        </table>
      </div>

      <CorpusInspectModals
        docs={docs}
        inspectDoc={inspectDoc}
        diffDocs={diffDocs}
        onClosePdf={() => setInspectDoc(null)}
        onSelectPdfDoc={setInspectDoc}
        onCloseDiff={() => setDiffDocs(null)}
      />
      <UploadModal
        open={uploadOpen}
        existingDocs={docs}
        onClose={() => setUploadOpen(false)}
        onUploaded={() => void loadDocs()}
      />
    </div>
  );
}
