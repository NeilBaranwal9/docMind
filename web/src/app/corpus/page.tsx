"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Database, Eye, GitCompareArrows, Plus, Search, X } from "lucide-react";
import { useDocMind } from "@/components/DocMindProvider";
import { PdfBoundingViewer } from "@/components/PdfBoundingViewer";
import { PolicyDiffViewer } from "@/components/PolicyDiffViewer";
import { UploadModal } from "@/components/UploadModal";
import { fetchDocuments } from "@/lib/api";
import type { DocumentRecord } from "@/lib/types";

export default function CorpusVaultPage() {
  const { token, role, asOfDate } = useDocMind();
  const [docs, setDocs] = useState<DocumentRecord[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState<string>("");
  const [categoryFilter, setCategoryFilter] = useState<string>("ALL");

  const [uploadOpen, setUploadOpen] = useState<boolean>(false);
  const [inspectDoc, setInspectDoc] = useState<DocumentRecord | null>(null);
  const [diffDocs, setDiffDocs] = useState<{ oldId: string; newId: string } | null>(null);

  const loadDocs = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError(null);
    try {
      const res = await fetchDocuments(token);
      setDocs(res.documents);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load documents");
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void loadDocs();
  }, [loadDocs, role]);

  const categories = useMemo(() => {
    const unique = Array.from(new Set(docs.map((d) => d.category)));
    return ["ALL", ...unique];
  }, [docs]);

  const supersededIds = useMemo(
    () => new Set(docs.map((d) => d.supersedes_doc_id).filter(Boolean) as string[]),
    [docs],
  );

  const filteredDocs = useMemo(() => {
    const q = search.trim().toLowerCase();
    return docs.filter((d) => {
      if (categoryFilter !== "ALL" && d.category !== categoryFilter) return false;
      if (!q) return true;
      return (
        d.doc_code.toLowerCase().includes(q) ||
        d.title.toLowerCase().includes(q) ||
        d.category.toLowerCase().includes(q)
      );
    });
  }, [docs, search, categoryFilter]);

  const getStatus = (d: DocumentRecord) => {
    if (supersededIds.has(d.id) || (d.effective_to && d.effective_to < asOfDate)) {
      return "SUPERSEDED";
    }
    if (d.effective_from > asOfDate) {
      return "UPCOMING";
    }
    return "ACTIVE";
  };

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
            <span data-testid="corpus-doc-count" className="font-mono text-cite tabular-nums">
              {docs.length}
            </span>{" "}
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

      {/* Filters */}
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

      {/* Registry Table */}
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
              filteredDocs.map((doc) => {
                const status = getStatus(doc);
                return (
                  <tr
                    key={doc.id}
                    data-testid="corpus-doc-row"
                    className="border-b border-subtle/60 hover:bg-elevated/50 transition-colors"
                  >
                    <td className="py-2.5 px-3 font-mono font-semibold text-ink-primary whitespace-nowrap">
                      {doc.doc_code}{" "}
                      <span className="text-cite font-normal">{doc.version}</span>
                    </td>
                    <td className="py-2.5 px-3 max-w-[320px]">
                      <div className="text-ink-primary font-medium truncate">{doc.title}</div>
                      {doc.supersedes_doc_code && (
                        <div className="font-mono text-[10.5px] text-superseded mt-0.5">
                          supersedes {doc.supersedes_doc_code} {doc.supersedes_version}
                        </div>
                      )}
                    </td>
                    <td className="py-2.5 px-3 font-mono text-[11px] text-ink-secondary">
                      {doc.category}
                    </td>
                    <td className="py-2.5 px-3">
                      <div className="flex flex-wrap gap-1">
                        {doc.access_roles.map((r) => (
                          <span
                            key={r}
                            className={`rounded-[4px] border px-1.5 py-0.5 font-mono text-[10px] ${
                              r === "executive"
                                ? "border-restricted/40 bg-restricted/10 text-restricted"
                                : r === "legal"
                                  ? "border-superseded/40 bg-superseded/10 text-superseded"
                                  : r === "engineering"
                                    ? "border-cite/40 bg-cite/10 text-cite"
                                    : "border-subtle bg-canvas text-ink-secondary"
                            }`}
                          >
                            {r}
                          </span>
                        ))}
                      </div>
                    </td>
                    <td className="py-2.5 px-3 font-mono text-[11px] text-ink-secondary whitespace-nowrap tabular-nums">
                      {doc.effective_from} → {doc.effective_to || "Present"}
                    </td>
                    <td className="py-2.5 px-3 font-mono text-[10px] whitespace-nowrap">
                      <span
                        className={`rounded-[4px] border px-1.5 py-0.5 font-semibold ${
                          status === "ACTIVE"
                            ? "border-active/40 bg-active/15 text-active"
                            : status === "SUPERSEDED"
                              ? "border-superseded/40 bg-superseded/15 text-superseded"
                              : "border-subtle bg-canvas text-ink-muted"
                        }`}
                      >
                        {status}
                      </span>
                    </td>
                    <td className="py-2.5 px-3 text-right font-mono text-ink-primary tabular-nums">
                      {doc.chunk_count}
                    </td>
                    <td className="py-2.5 px-3 text-right whitespace-nowrap">
                      <div className="inline-flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => setInspectDoc(doc)}
                          className="inline-flex items-center gap-1 rounded-[4px] border border-subtle bg-elevated px-2 py-1 font-mono text-[10.5px] text-ink-primary hover:border-cite/60"
                        >
                          <Eye className="w-3 h-3 text-cite" />
                          <span>PDF</span>
                        </button>
                        {doc.supersedes_doc_id && (
                          <button
                            type="button"
                            onClick={() =>
                              setDiffDocs({ oldId: doc.supersedes_doc_id!, newId: doc.id })
                            }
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
              })
            )}
          </tbody>
        </table>
      </div>

      {/* Inline PDF Modal */}
      {inspectDoc && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4">
          <div className="w-full max-w-4xl h-[85vh] rounded-[6px] border border-strong bg-surface flex flex-col overflow-hidden">
            <div className="flex items-center justify-between border-b border-subtle bg-elevated px-4 py-2.5">
              <span className="font-mono text-[12px] font-semibold text-ink-primary">
                {inspectDoc.doc_code} {inspectDoc.version} — {inspectDoc.title}
              </span>
              <button
                type="button"
                onClick={() => setInspectDoc(null)}
                className="text-ink-muted hover:text-ink-primary"
              >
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
                onSelectDocument={(d) => setInspectDoc(d)}
              />
            </div>
          </div>
        </div>
      )}

      {/* Inline Diff Modal */}
      {diffDocs && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4">
          <div className="w-full max-w-4xl h-[82vh] rounded-[6px] border border-strong bg-surface flex flex-col overflow-hidden">
            <div className="flex items-center justify-between border-b border-subtle bg-elevated px-4 py-2.5">
              <span className="font-mono text-[12px] font-semibold text-ink-primary">
                Amendment Diff Inspector
              </span>
              <button
                type="button"
                onClick={() => setDiffDocs(null)}
                className="text-ink-muted hover:text-ink-primary"
              >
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

      <UploadModal
        open={uploadOpen}
        existingDocs={docs}
        onClose={() => setUploadOpen(false)}
        onUploaded={() => void loadDocs()}
      />
    </div>
  );
}
