"use client";

import React, { useCallback, useMemo, useState } from "react";
import { Database, Plus, Search } from "lucide-react";
import { CorpusDocRow, CorpusInspectModals } from "@/components/CorpusSections";
import { useDocMind } from "@/components/DocMindProvider";
import { ErrorAlert, FilterChipBar, PageHeader, useAuthorizedFetch } from "@/components/PageShell";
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
  const hay = `${doc.doc_code} ${doc.title} ${doc.category}`.toLowerCase();
  return hay.includes(query);
}

function CorpusFilterBar({
  categories,
  search,
  categoryFilter,
  onSearch,
  onCategory,
}: {
  categories: string[];
  search: string;
  categoryFilter: string;
  onSearch: (v: string) => void;
  onCategory: (v: string) => void;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2.5">
      <div className="relative flex-1 min-w-[220px] max-w-md">
        <Search className="w-3.5 h-3.5 text-ink-muted absolute left-2.5 top-1/2 -translate-y-1/2" />
        <input
          value={search}
          onChange={(e) => onSearch(e.target.value)}
          placeholder="Filter by doc code, title, or category..."
          className="w-full rounded-[4px] border border-subtle bg-surface pl-8 pr-3 py-1.5 text-[12px] text-ink-primary outline-none focus:border-cite"
        />
      </div>
      <FilterChipBar options={categories} selected={categoryFilter} onSelect={onCategory} />
    </div>
  );
}

export default function CorpusVaultPage() {
  const { token, role, asOfDate } = useDocMind();
  const [search, setSearch] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("ALL");
  const [uploadOpen, setUploadOpen] = useState(false);
  const [inspectDoc, setInspectDoc] = useState<DocumentRecord | null>(null);
  const [diffDocs, setDiffDocs] = useState<{ oldId: string; newId: string } | null>(null);

  const fetcher = useCallback(async (tok: string) => (await fetchDocuments(tok)).documents, []);
  const { data: fetchedDocs, loading, error, reload } = useAuthorizedFetch<DocumentRecord[]>(
    token,
    fetcher,
    "Failed to load documents",
    role,
  );
  const docs = useMemo(() => fetchedDocs ?? [], [fetchedDocs]);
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
      <PageHeader
        icon={<Database className="w-4 h-4 text-cite" />}
        title="Policy Vault & Temporal Lineage Registry"
        subtitle={
          <>
            PostgreSQL RLS-filtered view for principal{" "}
            <span className="font-mono font-semibold text-ink-primary uppercase">{role}</span> ·{" "}
            <span data-testid="corpus-doc-count" className="font-mono text-cite tabular-nums">{docs.length}</span>{" "}
            authorized documents visible (out of 14 corpus policies).
          </>
        }
        action={
          <button
            type="button"
            data-testid="open-upload-modal-btn"
            onClick={() => setUploadOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-[4px] border border-cite/50 bg-cite/15 px-3 py-1.5 font-mono text-[11px] font-semibold text-cite hover:bg-cite/25 transition-colors"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>Upload Policy / Amendment</span>
          </button>
        }
      />
      <CorpusFilterBar
        categories={categories}
        search={search}
        categoryFilter={categoryFilter}
        onSearch={setSearch}
        onCategory={setCategoryFilter}
      />
      <ErrorAlert message={error} />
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
        onUploaded={() => void reload()}
      />
    </div>
  );
}
