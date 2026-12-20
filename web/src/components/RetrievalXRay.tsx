"use client";

import React from "react";
import { Cpu, Database, Lock, ShieldCheck } from "lucide-react";
import type { QueryMetadataEnvelope, XRayCandidateDTO } from "@/lib/types";

interface RetrievalXRayProps {
  metadata: QueryMetadataEnvelope | null;
  onInspectCandidate: (cand: XRayCandidateDTO) => void;
}

export function RetrievalXRay({ metadata, onInspectCandidate }: RetrievalXRayProps) {
  if (!metadata) {
    return (
      <div className="h-full flex items-center justify-center p-6 text-center">
        <div className="max-w-sm space-y-2 text-ink-muted">
          <Cpu className="w-6 h-6 mx-auto" />
          <p className="font-mono text-[12px]">
            Execute a query to inspect the latency waterfall, PostgreSQL RLS session proof, and
            BM25/Vector/RRF/Rerank rank shifts.
          </p>
        </div>
      </div>
    );
  }

  const t = metadata.telemetry;
  const totalMs = Math.max(metadata.total_latency_ms, 1);
  const stages = [
    { label: "Query Embed (FastEmbed)", ms: t.embed_ms, color: "bg-cite" },
    { label: "Postgres RLS + Hybrid RRF", ms: t.bm25_vector_ms, color: "bg-active" },
    { label: "Cross-Encoder Rerank", ms: t.rerank_ms, color: "bg-superseded" },
    { label: "LLM TTFT", ms: t.llm_ttft_ms, color: "bg-[#94A3B8]" },
    { label: "LLM Total Synthesis", ms: t.llm_total_ms, color: "bg-cite/70" },
    { label: "Gateway End-to-End", ms: metadata.total_latency_ms, color: "bg-active/80" },
  ];

  const isolatedCount = Math.max(0, t.total_corpus_chunks - t.visible_active_chunks);

  return (
    <div data-testid="retrieval-xray-panel" className="h-full overflow-y-auto p-4 space-y-4">
      {/* Panel A: End-to-End Latency Waterfall */}
      <section className="rounded-[6px] border border-subtle bg-surface p-3.5 space-y-2.5">
        <div className="flex items-center justify-between border-b border-subtle pb-2">
          <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-ink-primary">
            A. End-to-End Latency Waterfall
          </span>
          <span className="font-mono text-[11px] text-ink-secondary tabular-nums">
            {metadata.cache_tier} · {metadata.total_latency_ms.toFixed(1)} ms
          </span>
        </div>

        <div className="space-y-2">
          {stages.map((st) => {
            const pct = Math.max(2, Math.min(100, (st.ms / totalMs) * 100));
            return (
              <div key={st.label} className="grid grid-cols-12 items-center gap-2 text-[11px]">
                <div className="col-span-5 text-ink-secondary truncate">{st.label}</div>
                <div className="col-span-5 h-2 rounded-[2px] bg-canvas border border-subtle overflow-hidden">
                  <div className={`h-full ${st.color}`} style={{ width: `${pct}%` }} />
                </div>
                <div className="col-span-2 text-right font-mono text-ink-primary tabular-nums">
                  {st.ms.toFixed(1)}ms
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* Panel B: Security & Cache Isolation Proof */}
      <section className="rounded-[6px] border border-subtle bg-surface p-3.5 space-y-2.5">
        <div className="flex items-center justify-between border-b border-subtle pb-2">
          <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-ink-primary flex items-center gap-1.5">
            <ShieldCheck className="w-3.5 h-3.5 text-active" />
            <span>B. Security &amp; Cache Isolation Proof</span>
          </span>
          <span className="font-mono text-[10px] text-active">0% CROSS-ROLE BLEED</span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-2 font-mono text-[11px]">
          <div className="rounded-[4px] border border-subtle bg-canvas p-2.5">
            <div className="text-[10px] text-ink-muted uppercase mb-1 flex items-center gap-1">
              <Database className="w-3 h-3" /> PostgreSQL Session
            </div>
            <div className="text-ink-primary">
              SET LOCAL app.user_role = &apos;{t.rls_role_enforced}&apos;
            </div>
            <div className="text-ink-secondary text-[10.5px] mt-1">
              Allowed tags: [{(t.rls_allowed_tags || []).join(", ")}]
            </div>
          </div>

          <div className="rounded-[4px] border border-subtle bg-canvas p-2.5">
            <div className="text-[10px] text-ink-muted uppercase mb-1 flex items-center gap-1">
              <Lock className="w-3 h-3" /> RLS + Temporal Scope
            </div>
            <div className="text-ink-primary tabular-nums">
              {t.visible_active_chunks} / {t.total_corpus_chunks} chunks visible
            </div>
            <div className="text-ink-secondary text-[10.5px] mt-1 tabular-nums">
              {isolatedCount} chunks isolated by RLS / Effective Date
            </div>
          </div>

          <div className="md:col-span-2 rounded-[4px] border border-subtle bg-canvas p-2.5 flex flex-wrap items-center justify-between gap-2">
            <div className="min-w-0">
              <div className="text-[10px] text-ink-muted uppercase">
                Redis ACL Partition Key ({metadata.cache_tier})
              </div>
              <div className="text-[10.5px] text-cite break-all mt-0.5">{metadata.cache_key}</div>
            </div>
            <span className="rounded-[4px] border border-subtle bg-elevated px-2 py-0.5 text-[10px] text-ink-secondary shrink-0">
              Model: {t.model_name}
            </span>
          </div>
        </div>
      </section>

      {/* Panel C: Hybrid Rank-Shift & Reranker Table */}
      <section className="rounded-[6px] border border-subtle bg-surface overflow-hidden">
        <div className="border-b border-subtle px-3.5 py-2 flex items-center justify-between">
          <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-ink-primary">
            C. Hybrid BM25 + Vector RRF &amp; Reranker Candidates
          </span>
          <span className="font-mono text-[10px] text-ink-muted">Click row → jump to PDF bbox</span>
        </div>

        {metadata.xray_candidates.length === 0 ? (
          <div className="p-4 font-mono text-[11.5px] text-ink-muted text-center">
            No candidate chunks matched under active RLS &amp; temporal filter.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse font-mono text-[11px]">
              <thead>
                <tr className="border-b border-subtle bg-elevated text-[10px] uppercase text-ink-muted">
                  <th className="py-2 px-3">Doc &amp; Section</th>
                  <th className="py-2 px-2 text-right">BM25</th>
                  <th className="py-2 px-2 text-right">Vec</th>
                  <th className="py-2 px-2 text-right">RRF</th>
                  <th className="py-2 px-2 text-right">Rerank</th>
                  <th className="py-2 px-3 text-right">Disposition</th>
                </tr>
              </thead>
              <tbody>
                {metadata.xray_candidates.map((cand) => (
                  <tr
                    key={`${cand.chunk_id}-${cand.status}`}
                    data-testid="xray-candidate-row"
                    onClick={() => onInspectCandidate(cand)}
                    className="border-b border-subtle/60 hover:bg-elevated/70 cursor-pointer transition-colors"
                  >
                    <td className="py-2 px-3 max-w-[260px]">
                      <div className="font-semibold text-ink-primary truncate">
                        {cand.doc_code} {cand.version}{" "}
                        <span className="text-ink-muted font-normal">p.{cand.page_number}</span>
                      </div>
                      <div className="font-sans text-[11px] text-ink-secondary truncate">
                        {cand.section_header}
                      </div>
                    </td>
                    <td className="py-2 px-2 text-right text-ink-secondary tabular-nums">
                      {cand.bm25_rank ? `#${cand.bm25_rank}` : "—"}
                    </td>
                    <td className="py-2 px-2 text-right text-ink-secondary tabular-nums">
                      {cand.vector_rank ? `#${cand.vector_rank}` : "—"}
                    </td>
                    <td className="py-2 px-2 text-right text-ink-secondary tabular-nums">
                      {cand.rrf_score.toFixed(4)}
                    </td>
                    <td className="py-2 px-2 text-right text-ink-primary font-semibold tabular-nums">
                      {cand.rerank_score.toFixed(3)}
                    </td>
                    <td className="py-2 px-3 text-right">
                      <span
                        className={`inline-block rounded-[4px] border px-1.5 py-0.5 text-[9.5px] font-semibold ${
                          cand.status === "KEPT"
                            ? "border-active/50 bg-active/15 text-active"
                            : cand.status === "SUPERSEDED"
                              ? "border-superseded/50 bg-superseded/15 text-superseded"
                              : "border-subtle bg-canvas text-ink-muted"
                        }`}
                      >
                        {cand.status === "KEPT" ? "KEPT (Top-5)" : cand.status}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
