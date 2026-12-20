"use client";

import React, { useEffect, useMemo, useState } from "react";
import { GitCompareArrows } from "lucide-react";
import { fetchPolicyDiff } from "@/lib/api";
import { useDocMind } from "@/components/DocMindProvider";
import type { DocumentRecord, PolicyDiffResponse } from "@/lib/types";

interface PolicyDiffViewerProps {
  visibleDocs: DocumentRecord[];
  initialOldDocId?: string;
  initialNewDocId?: string;
}

export function PolicyDiffViewer({
  visibleDocs,
  initialOldDocId,
  initialNewDocId,
}: PolicyDiffViewerProps) {
  const { token, role } = useDocMind();

  const versionPairs = useMemo(() => {
    const byId = new Map(visibleDocs.map((d) => [d.id, d]));
    return visibleDocs
      .filter((d) => d.supersedes_doc_id && byId.has(d.supersedes_doc_id))
      .map((d) => ({
        oldDoc: byId.get(d.supersedes_doc_id!)!,
        newDoc: d,
      }));
  }, [visibleDocs]);

  const [oldDocId, setOldDocId] = useState<string>(initialOldDocId || "");
  const [newDocId, setNewDocId] = useState<string>(initialNewDocId || "");
  const [diff, setDiff] = useState<PolicyDiffResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (initialOldDocId && initialNewDocId) {
      setOldDocId(initialOldDocId);
      setNewDocId(initialNewDocId);
      return;
    }
    if (versionPairs.length > 0 && (!oldDocId || !newDocId)) {
      setOldDocId(versionPairs[0].oldDoc.id);
      setNewDocId(versionPairs[0].newDoc.id);
    }
  }, [initialOldDocId, initialNewDocId, versionPairs, oldDocId, newDocId]);

  useEffect(() => {
    if (!token || !oldDocId || !newDocId) {
      setDiff(null);
      return;
    }
    let cancelled = false;
    async function loadDiff() {
      setLoading(true);
      setError(null);
      try {
        const res = await fetchPolicyDiff(token!, oldDocId, newDocId);
        if (!cancelled) setDiff(res);
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to compute policy diff");
          setDiff(null);
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void loadDiff();
    return () => {
      cancelled = true;
    };
  }, [token, oldDocId, newDocId, role]);

  return (
    <div data-testid="policy-diff-viewer" className="flex flex-col h-full bg-canvas min-w-0">
      {/* Selector Bar */}
      <div className="shrink-0 border-b border-subtle bg-surface px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 font-mono text-[11px] text-ink-primary">
          <GitCompareArrows className="w-4 h-4 text-superseded" />
          <span className="font-semibold">Clause-Level Amendment Diff</span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {versionPairs.length > 0 && (
            <select
              aria-label="Select amendment pair"
              value={`${oldDocId}::${newDocId}`}
              onChange={(e) => {
                const [o, n] = e.target.value.split("::");
                if (o && n) {
                  setOldDocId(o);
                  setNewDocId(n);
                }
              }}
              className="rounded-[4px] border border-subtle bg-elevated px-2 py-1 font-mono text-[11px] text-ink-primary outline-none"
            >
              {versionPairs.map((pair) => (
                <option
                  key={`${pair.oldDoc.id}::${pair.newDoc.id}`}
                  value={`${pair.oldDoc.id}::${pair.newDoc.id}`}
                >
                  {pair.oldDoc.doc_code}: {pair.oldDoc.version} → {pair.newDoc.version}
                </option>
              ))}
            </select>
          )}
        </div>
      </div>

      {/* Diff Content */}
      <div className="flex-1 overflow-y-auto p-4 space-y-3">
        {loading && (
          <div className="font-mono text-[11.5px] text-cite">Computing RLS-authorized diff...</div>
        )}
        {error && (
          <div className="rounded-[4px] border border-restricted/50 bg-restricted/10 p-3 font-mono text-[12px] text-restricted">
            {error}
          </div>
        )}

        {diff && (
          <>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
              <div className="rounded-[6px] border border-restricted/30 bg-restricted/5 p-3">
                <div className="font-mono text-[10px] uppercase tracking-wider text-restricted">
                  Repealed / Superseded
                </div>
                <div className="font-mono text-[12px] font-semibold text-ink-primary mt-0.5">
                  {diff.old_doc_code} {diff.old_version}
                </div>
                <div className="text-[11.5px] text-ink-secondary truncate">{diff.old_title}</div>
                <div className="font-mono text-[10.5px] text-ink-muted mt-1">
                  {diff.old_effective_range}
                </div>
              </div>

              <div className="rounded-[6px] border border-active/30 bg-active/5 p-3">
                <div className="font-mono text-[10px] uppercase tracking-wider text-active">
                  Enacted / Active
                </div>
                <div className="font-mono text-[12px] font-semibold text-ink-primary mt-0.5">
                  {diff.new_doc_code} {diff.new_version}
                </div>
                <div className="text-[11.5px] text-ink-secondary truncate">{diff.new_title}</div>
                <div className="font-mono text-[10.5px] text-ink-muted mt-1">
                  {diff.new_effective_range}
                </div>
              </div>
            </div>

            <div
              data-testid="diff-lines-container"
              className="rounded-[6px] border border-subtle bg-surface overflow-hidden font-mono text-[11.5px]"
            >
              {diff.diff_lines.length === 0 ? (
                <div className="p-4 text-center text-ink-muted">
                  No textual differences found between the selected versions.
                </div>
              ) : (
                diff.diff_lines.map((line, idx) => {
                  const rowClass =
                    line.kind === "removed"
                      ? "bg-restricted/12 text-[#FCA5A5] border-l-2 border-l-restricted"
                      : line.kind === "added"
                        ? "bg-active/12 text-[#6EE7B7] border-l-2 border-l-active"
                        : line.kind === "header"
                          ? "bg-elevated text-ink-muted"
                          : "text-ink-secondary";
                  const prefix =
                    line.kind === "removed" ? "-" : line.kind === "added" ? "+" : " ";

                  return (
                    <div
                      key={idx}
                      data-testid={`diff-line-${line.kind}`}
                      className={`px-3 py-1 flex items-start gap-2 border-b border-subtle/40 last:border-b-0 ${rowClass}`}
                    >
                      <span className="w-8 shrink-0 text-right text-[10px] text-ink-muted select-none tabular-nums">
                        {line.old_line ?? ""}
                      </span>
                      <span className="w-8 shrink-0 text-right text-[10px] text-ink-muted select-none tabular-nums">
                        {line.new_line ?? ""}
                      </span>
                      <span className="w-3 shrink-0 select-none font-bold">{prefix}</span>
                      <span className="whitespace-pre-wrap break-words font-serif text-[12.5px] leading-snug">
                        {line.text}
                      </span>
                    </div>
                  );
                })
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
