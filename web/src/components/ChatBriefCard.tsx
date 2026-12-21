"use client";

import React from "react";
import { Activity, FileText, ShieldAlert, ShieldCheck, Zap } from "lucide-react";
import { BriefAnswerBody } from "@/components/CitationPill";
import { SupersessionBanner } from "@/components/SupersessionBanner";
import type { BriefEntry, CitationDTO, QueryMetadataEnvelope, SupersessionDTO } from "@/lib/types";

function cacheBadgeStyle(tier: string | undefined): string {
  if (tier === "EXACT_HIT") return "border-active/50 bg-active/15 text-active hover:bg-active/25";
  if (tier === "SEMANTIC_HIT") return "border-cite/50 bg-cite/15 text-cite hover:bg-cite/25";
  return "border-subtle bg-canvas text-ink-secondary hover:border-strong";
}

function cacheBadgeLabel(meta: QueryMetadataEnvelope): string {
  if (meta.cache_tier === "EXACT_HIT") {
    return `EXACT CACHE HIT · ${meta.total_latency_ms.toFixed(1)}ms`;
  }
  if (meta.cache_tier === "SEMANTIC_HIT") {
    return `SEMANTIC HIT (${meta.semantic_cache_similarity.toFixed(2)}) · ${meta.total_latency_ms.toFixed(1)}ms`;
  }
  return `LIVE RAG · ${meta.total_latency_ms.toFixed(0)}ms`;
}

function shouldShowSupersession(meta: QueryMetadataEnvelope | null, abstained: boolean): boolean {
  if (abstained || !meta?.supersession_alert.detected) return false;
  return meta.citations.some((c) => c.doc_code === meta.supersession_alert.new_doc_code);
}

function faithfulnessTone(abstained: boolean, score: number): string {
  if (abstained) return "text-restricted";
  return score >= 0.8 ? "text-active" : "text-superseded";
}

function AbstentionShield({ brief, meta }: { brief: BriefEntry; meta: QueryMetadataEnvelope | null }) {
  return (
    <div
      data-testid="abstention-shield-card"
      className="rounded-[4px] border border-restricted/40 border-l-2 border-l-restricted bg-restricted/10 p-3 space-y-1.5"
    >
      <div className="flex items-center gap-2 font-mono text-[11px] font-semibold uppercase tracking-wider text-restricted">
        <ShieldAlert className="w-4 h-4 shrink-0" />
        <span>Abstention Shield Active · Zero Hallucination</span>
      </div>
      <p className="text-[13px] text-ink-primary leading-relaxed">{brief.answer}</p>
      <div className="font-mono text-[11px] text-ink-secondary">
        Reason: {meta?.verification.abstention_reason} (top rerank score{" "}
        {meta?.verification.top_rerank_score.toFixed(3)})
      </div>
    </div>
  );
}

function BriefEvidenceFooter({
  brief,
  meta,
  abstained,
  onSelectCitation,
  onOpenXRay,
}: {
  brief: BriefEntry;
  meta: QueryMetadataEnvelope;
  abstained: boolean;
  onSelectCitation: (brief: BriefEntry, citation: CitationDTO) => void;
  onOpenXRay: (brief: BriefEntry) => void;
}) {
  const scorePct = Math.round(meta.verification.faithfulness_score * 100);
  const verdictText = abstained
    ? "Abstained cleanly"
    : `Faithfulness ${scorePct}% (${meta.verification.supported_claims}/${meta.verification.total_claims} claims)`;

  return (
    <div className="border-t border-subtle bg-canvas/60 px-3.5 py-2 flex flex-wrap items-center justify-between gap-2">
      <div className="flex flex-wrap items-center gap-1.5">
        {meta.citations.length === 0 ? (
          <span className="font-mono text-[10.5px] text-ink-muted">0 authorized citations surfaced</span>
        ) : (
          meta.citations.map((cit) => (
            <button
              key={cit.chunk_id}
              type="button"
              data-testid={`footer-citation-${cit.index}`}
              onClick={() => onSelectCitation(brief, cit)}
              className="inline-flex items-center gap-1 rounded-[4px] border border-subtle bg-elevated px-2 py-0.5 font-mono text-[10.5px] text-ink-secondary hover:border-cite/60 hover:text-cite transition-colors"
            >
              <FileText className="w-3 h-3 text-cite" />
              <span>
                [{cit.index}] {cit.doc_code} {cit.version} p.{cit.page_number}
              </span>
            </button>
          ))
        )}
      </div>
      <div className="flex items-center gap-3 font-mono text-[10.5px]">
        <span className={`inline-flex items-center gap-1 ${faithfulnessTone(abstained, meta.verification.faithfulness_score)}`}>
          <ShieldCheck className="w-3.5 h-3.5" />
          <span>{verdictText}</span>
        </span>
        <button
          type="button"
          onClick={() => onOpenXRay(brief)}
          className="text-ink-muted hover:text-ink-primary underline underline-offset-2"
        >
          X-Ray
        </button>
      </div>
    </div>
  );
}

interface ChatBriefCardProps {
  brief: BriefEntry;
  isActive: boolean;
  onSelectCitation: (brief: BriefEntry, citation: CitationDTO) => void;
  onOpenXRay: (brief: BriefEntry) => void;
  onInspectDiff: (brief: BriefEntry, alert: SupersessionDTO) => void;
}

function BriefCardHeader({
  brief,
  meta,
  onOpenXRay,
}: {
  brief: BriefEntry;
  meta: QueryMetadataEnvelope | null;
  onOpenXRay: (brief: BriefEntry) => void;
}) {
  return (
    <div className="border-b border-subtle bg-elevated/60 px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2">
      <div className="min-w-0 flex-1">
        <h2 className="text-[13.5px] font-semibold text-ink-primary leading-snug">{brief.query}</h2>
      </div>
      <div className="flex flex-wrap items-center gap-1.5 shrink-0 font-mono text-[10px]">
        <span className="rounded-[4px] border border-subtle bg-canvas px-1.5 py-0.5 uppercase text-ink-secondary">
          {brief.role}
        </span>
        <span className="rounded-[4px] border border-subtle bg-canvas px-1.5 py-0.5 text-ink-secondary tabular-nums">
          AS OF {brief.asOfDate}
        </span>
        {meta ? (
          <button
            type="button"
            data-testid="cache-latency-badge"
            onClick={() => onOpenXRay(brief)}
            title="Open Retrieval X-Ray & Latency Waterfall"
            className={`inline-flex items-center gap-1 rounded-[4px] border px-2 py-0.5 font-semibold tabular-nums transition-colors ${cacheBadgeStyle(meta.cache_tier)}`}
          >
            <Zap className="w-3 h-3" />
            <span>{cacheBadgeLabel(meta)}</span>
          </button>
        ) : (
          <span className="inline-flex items-center gap-1 rounded-[4px] border border-cite/40 bg-cite/10 px-2 py-0.5 text-cite">
            <Activity className="w-3 h-3 animate-pulse" />
            <span>{brief.stageLabel || "streaming"}</span>
          </span>
        )}
      </div>
    </div>
  );
}

export function ChatBriefCard({
  brief,
  isActive,
  onSelectCitation,
  onOpenXRay,
  onInspectDiff,
}: ChatBriefCardProps) {
  const meta = brief.metadata;
  const abstained = meta?.verification.abstained ?? false;

  return (
    <article
      data-testid="compliance-brief-card"
      className={`rounded-[6px] border bg-surface overflow-hidden transition-colors ${
        isActive ? "border-strong" : "border-subtle"
      }`}
    >
      <BriefCardHeader brief={brief} meta={meta} onOpenXRay={onOpenXRay} />
      <div className="px-3.5 py-3">
        {brief.error && (
          <div className="rounded-[4px] border border-restricted/50 bg-restricted/10 px-3 py-2 text-[12px] text-restricted font-mono">
            Gateway error: {brief.error}
          </div>
        )}
        {shouldShowSupersession(meta, abstained) && meta && (
          <SupersessionBanner
            alert={meta.supersession_alert}
            onInspectDiff={(alert) => onInspectDiff(brief, alert)}
          />
        )}
        {abstained ? (
          <AbstentionShield brief={brief} meta={meta} />
        ) : brief.answer ? (
          <BriefAnswerBody brief={brief} onSelectCitation={(cit) => onSelectCitation(brief, cit)} />
        ) : (
          <div className="py-2 font-mono text-[11.5px] text-ink-muted">
            Executing RLS retrieval and grounded verification ({brief.stageLabel})...
          </div>
        )}
      </div>

      {meta && (
        <BriefEvidenceFooter
          brief={brief}
          meta={meta}
          abstained={abstained}
          onSelectCitation={onSelectCitation}
          onOpenXRay={onOpenXRay}
        />
      )}
    </article>
  );
}
