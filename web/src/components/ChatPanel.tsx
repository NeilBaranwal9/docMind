"use client";

import React, { useMemo, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  Activity,
  CornerDownLeft,
  FileText,
  RotateCw,
  ShieldAlert,
  ShieldCheck,
  Zap,
} from "lucide-react";
import { useDocMind } from "@/components/DocMindProvider";
import { SupersessionBanner } from "@/components/SupersessionBanner";
import type { BriefEntry, CitationDTO, SupersessionDTO } from "@/lib/types";

const PROOF_SCENARIOS = [
  {
    tag: "TEMPORAL CONFLICT",
    tagClass: "text-superseded border-superseded/40 bg-superseded/10",
    hint: "Compare 2025-01-01 ($2,000) vs 2026-04-01 ($500) + diff",
    query: "What is the current home office stipend and monthly internet allowance?",
  },
  {
    tag: "RBAC LEAK TEST",
    tagClass: "text-restricted border-restricted/40 bg-restricted/10",
    hint: "Abstains under Engineering/Legal; reveals table under Executive",
    query: "What are the severance package terms and retention bonus pool under Project Borealis?",
  },
  {
    tag: "RBAC LEGAL WALL",
    tagClass: "text-superseded border-superseded/40 bg-superseded/10",
    hint: "Abstains under Engineering; answers under Legal/Executive",
    query: "What is the target valuation ceiling and trading blackout rule for Project Helios?",
  },
  {
    tag: "TEMPORAL SLA",
    tagClass: "text-cite border-cite/40 bg-cite/10",
    hint: "2024: 4h + SMS allowed vs 2026: 72m + FIDO2 hardware keys",
    query: "What is our SEV-1 breach notification SLA and are SMS MFA tokens permitted?",
  },
  {
    tag: "CONTRACT TABLE",
    tagClass: "text-active border-active/40 bg-active/10",
    hint: "Multi-doc table reasoning for Legal & Executive roles",
    query: "Compare the uptime SLA and termination notice rules for Apex Financial vs Helios BioLabs.",
  },
  {
    tag: "ABSTENTION GATE",
    tagClass: "text-ink-secondary border-subtle bg-elevated",
    hint: "Verifies hard abstention across all roles with zero hallucination",
    query: "What is Meridian's reimbursement policy for cryptocurrency hardware wallets?",
  },
];

interface ChatPanelProps {
  briefs: BriefEntry[];
  activeBriefId: string | null;
  isStreaming: boolean;
  onSubmitQuery: (query: string) => void;
  onSelectCitation: (brief: BriefEntry, citation: CitationDTO) => void;
  onOpenXRay: (brief: BriefEntry) => void;
  onInspectDiff: (brief: BriefEntry, alert: SupersessionDTO) => void;
}

function parseCitationNumbers(groupText: string): number[] {
  const inner = groupText.slice(1, -1);
  const nums: number[] = [];
  for (const part of inner.split(",")) {
    const m = part.trim().match(/^C?(\d+)$/i);
    if (m) {
      nums.push(Number.parseInt(m[1], 10));
    }
  }
  return nums;
}

function CitationPill({
  index,
  citation,
  onSelect,
}: {
  index: number;
  citation: CitationDTO | undefined;
  onSelect: () => void;
}) {
  const [hovered, setHovered] = useState(false);
  return (
    <span className="relative inline-block mx-0.5 align-baseline">
      <button
        type="button"
        data-testid={`citation-pill-${index}`}
        onClick={onSelect}
        onMouseEnter={() => setHovered(true)}
        onMouseLeave={() => setHovered(false)}
        disabled={!citation}
        className="inline-flex items-center rounded-[4px] border border-cite/50 bg-cite/15 px-1.5 py-0 font-mono text-[11px] font-semibold text-cite hover:bg-cite/25 transition-colors leading-[1.35] disabled:opacity-45"
      >
        [{index}]
      </button>
      {hovered && citation && (
        <span className="pointer-events-none absolute bottom-[calc(100%+6px)] left-1/2 -translate-x-1/2 z-40 w-64 rounded-[6px] border border-strong bg-elevated p-2 shadow-xl text-left block">
          <span className="block font-mono text-[10px] font-semibold text-cite">
            {citation.doc_code} {citation.version} · p.{citation.page_number}
          </span>
          <span className="block text-[11px] text-ink-primary font-medium truncate mt-0.5">
            {citation.section_header}
          </span>
          <span className="block font-serif text-[11px] text-ink-secondary line-clamp-2 mt-1">
            {citation.excerpt}
          </span>
        </span>
      )}
    </span>
  );
}

function renderWithCitations(
  children: React.ReactNode,
  citeMap: Map<number, CitationDTO>,
  onSelectCitation: (citation: CitationDTO) => void,
): React.ReactNode {
  return React.Children.map(children, (child) => {
    if (typeof child === "string") {
      const parts = child.split(/(\[C\d+(?:\s*,\s*C?\d+)*\])/g);
      if (parts.length === 1) return child;
      return parts.map((segment, idx) => {
        if (/^\[C\d+(?:\s*,\s*C?\d+)*\]$/.test(segment)) {
          const nums = parseCitationNumbers(segment);
          return (
            <React.Fragment key={`cg-${idx}`}>
              {nums.map((num, nIdx) => {
                const cit = citeMap.get(num);
                return (
                  <CitationPill
                    key={`c-${idx}-${num}-${nIdx}`}
                    index={num}
                    citation={cit}
                    onSelect={() => {
                      if (cit) onSelectCitation(cit);
                    }}
                  />
                );
              })}
            </React.Fragment>
          );
        }
        return segment;
      });
    }
    if (React.isValidElement<{ children?: React.ReactNode }>(child) && child.props.children) {
      return React.cloneElement(child, {
        children: renderWithCitations(child.props.children, citeMap, onSelectCitation),
      });
    }
    return child;
  });
}

function BriefAnswerBody({
  brief,
  onSelectCitation,
}: {
  brief: BriefEntry;
  onSelectCitation: (citation: CitationDTO) => void;
}) {
  const citeMap = useMemo(() => {
    const map = new Map<number, CitationDTO>();
    for (const c of brief.metadata?.citations ?? []) {
      map.set(c.index, c);
    }
    return map;
  }, [brief.metadata]);

  return (
    <div className="prose-brief text-[13.5px] text-ink-primary">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          p: ({ children }) => <p>{renderWithCitations(children, citeMap, onSelectCitation)}</p>,
          li: ({ children }) => <li>{renderWithCitations(children, citeMap, onSelectCitation)}</li>,
          td: ({ children }) => <td>{renderWithCitations(children, citeMap, onSelectCitation)}</td>,
          strong: ({ children }) => (
            <strong className="font-semibold text-ink-primary">
              {renderWithCitations(children, citeMap, onSelectCitation)}
            </strong>
          ),
        }}
      >
        {brief.answer}
      </ReactMarkdown>
    </div>
  );
}

export function ChatPanel({
  briefs,
  activeBriefId,
  isStreaming,
  onSubmitQuery,
  onSelectCitation,
  onOpenXRay,
  onInspectDiff,
}: ChatPanelProps) {
  const {
    role,
    allowedTags,
    asOfDate,
    contextDirty,
    lastSnapshot,
    triggerRerunLastQuery,
    token,
  } = useDocMind();

  const [input, setInput] = useState("");
  const scrollRef = useRef<HTMLDivElement | null>(null);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const q = input.trim();
    if (!q || isStreaming || !token) return;
    setInput("");
    onSubmitQuery(q);
  };

  return (
    <section className="flex flex-col h-full bg-canvas min-w-0">
      {/* Active Security Context Strip */}
      <div
        data-testid="active-principal-strip"
        className="shrink-0 border-b border-subtle bg-surface/80 px-3 py-1.5 flex items-center justify-between gap-2 overflow-x-auto"
      >
        <div className="flex items-center gap-1.5 font-mono text-[10.5px] whitespace-nowrap">
          <span className="text-ink-muted">Principal:</span>
          <span
            data-testid="active-role-label"
            className={`rounded-[4px] border px-1.5 py-0.5 font-semibold uppercase ${
              role === "executive"
                ? "border-restricted/40 bg-restricted/10 text-restricted"
                : role === "legal"
                  ? "border-superseded/40 bg-superseded/10 text-superseded"
                  : "border-cite/40 bg-cite/10 text-cite"
            }`}
          >
            {role}
          </span>
          <span className="text-ink-muted">·</span>
          <span className="text-ink-secondary">
            RLS: <span className="text-ink-primary">[{allowedTags.join(", ")}]</span>
          </span>
          <span className="text-ink-muted">·</span>
          <span className="text-ink-secondary tabular-nums">
            <span className="text-ink-primary">{asOfDate}</span>
          </span>
        </div>
      </div>

      {/* 1-Click Context Re-Run Strip */}
      {contextDirty && lastSnapshot && (
        <div className="shrink-0 border-b border-cite/30 bg-cite/10 px-4 py-2 flex items-center justify-between gap-2">
          <div className="text-[12px] text-ink-primary truncate">
            Context switched to{" "}
            <span className="font-mono font-semibold text-cite">{role.toUpperCase()}</span>{" "}
            <span className="font-mono text-ink-secondary">· {asOfDate}</span>
          </div>
          <button
            type="button"
            data-testid="rerun-banner-btn"
            disabled={isStreaming}
            onClick={triggerRerunLastQuery}
            className="inline-flex items-center gap-1.5 rounded-[4px] border border-cite/50 bg-cite/20 px-2.5 py-1 font-mono text-[11px] font-medium text-cite hover:bg-cite/30 transition-colors shrink-0 disabled:opacity-50"
          >
            <RotateCw className="w-3 h-3" />
            <span>
              Re-run last query as {role} · {asOfDate}
            </span>
          </button>
        </div>
      )}

      {/* Main Brief Stream / Empty Proof Scenarios */}
      <div ref={scrollRef} className="flex-1 overflow-y-auto px-4 py-4 space-y-4">
        {briefs.length === 0 ? (
          <div className="space-y-4">
            <div className="rounded-[6px] border border-subtle bg-surface p-3.5">
              <div className="font-mono text-[11px] uppercase tracking-wider text-cite mb-1">
                Compliance Intelligence Workbench
              </div>
              <p className="text-[13px] text-ink-secondary leading-relaxed">
                Every query executes inside a PostgreSQL Row-Level Security transaction (
                <code className="font-mono text-[11px] text-ink-primary">SET LOCAL app.user_role</code>
                ) with temporal effective-date filtering, cross-encoder reranking, and deterministic
                citation verification. Select a proof scenario below or enter a policy question.
              </p>
            </div>

            <div className="grid grid-cols-1 xl:grid-cols-2 gap-2.5">
              {PROOF_SCENARIOS.map((sc) => (
                <button
                  key={sc.tag}
                  type="button"
                  disabled={isStreaming || !token}
                  data-testid={`scenario-${sc.tag.toLowerCase().replace(/\s+/g, "-")}`}
                  onClick={() => onSubmitQuery(sc.query)}
                  className="text-left rounded-[6px] border border-subtle bg-surface p-2.5 hover:border-strong hover:bg-elevated/70 transition-colors flex flex-col justify-between gap-1.5 disabled:opacity-50"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span
                      className={`inline-flex items-center rounded-[4px] border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${sc.tagClass}`}
                    >
                      {sc.tag}
                    </span>
                    <span className="font-mono text-[10px] text-ink-muted">RUN →</span>
                  </div>
                  <div className="text-[12.5px] font-medium text-ink-primary leading-snug">
                    {sc.query}
                  </div>
                  <div className="text-[11px] text-ink-muted leading-tight">{sc.hint}</div>
                </button>
              ))}
            </div>
          </div>
        ) : (
          briefs.map((brief) => {
            const meta = brief.metadata;
            const isActive = brief.id === activeBriefId;
            const abstained = meta?.verification.abstained ?? false;
            const cacheTier = meta?.cache_tier;

            return (
              <article
                key={brief.id}
                data-testid="compliance-brief-card"
                className={`rounded-[6px] border bg-surface overflow-hidden transition-colors ${
                  isActive ? "border-strong" : "border-subtle"
                }`}
              >
                {/* Header Strip */}
                <div className="border-b border-subtle bg-elevated/60 px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2">
                  <div className="min-w-0 flex-1">
                    <h2 className="text-[13.5px] font-semibold text-ink-primary leading-snug">
                      {brief.query}
                    </h2>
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
                        className={`inline-flex items-center gap-1 rounded-[4px] border px-2 py-0.5 font-semibold tabular-nums transition-colors ${
                          cacheTier === "EXACT_HIT"
                            ? "border-active/50 bg-active/15 text-active hover:bg-active/25"
                            : cacheTier === "SEMANTIC_HIT"
                              ? "border-cite/50 bg-cite/15 text-cite hover:bg-cite/25"
                              : "border-subtle bg-canvas text-ink-secondary hover:border-strong"
                        }`}
                      >
                        <Zap className="w-3 h-3" />
                        <span>
                          {cacheTier === "EXACT_HIT"
                            ? `EXACT CACHE HIT · ${meta.total_latency_ms.toFixed(1)}ms`
                            : cacheTier === "SEMANTIC_HIT"
                              ? `SEMANTIC HIT (${meta.semantic_cache_similarity.toFixed(2)}) · ${meta.total_latency_ms.toFixed(1)}ms`
                              : `LIVE RAG · ${meta.total_latency_ms.toFixed(0)}ms`}
                        </span>
                      </button>
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded-[4px] border border-cite/40 bg-cite/10 px-2 py-0.5 text-cite">
                        <Activity className="w-3 h-3 animate-pulse" />
                        <span>{brief.stageLabel || "streaming"}</span>
                      </span>
                    )}
                  </div>
                </div>

                {/* Body */}
                <div className="px-3.5 py-3">
                  {brief.error && (
                    <div className="rounded-[4px] border border-restricted/50 bg-restricted/10 px-3 py-2 text-[12px] text-restricted font-mono">
                      Gateway error: {brief.error}
                    </div>
                  )}

                  {!abstained &&
                    meta?.supersession_alert.detected &&
                    meta.citations.some(
                      (c) => c.doc_code === meta.supersession_alert.new_doc_code,
                    ) && (
                      <SupersessionBanner
                        alert={meta.supersession_alert}
                        onInspectDiff={(alert) => onInspectDiff(brief, alert)}
                      />
                    )}

                  {abstained ? (
                    <div
                      data-testid="abstention-shield-card"
                      className="rounded-[4px] border border-restricted/40 border-l-2 border-l-restricted bg-restricted/10 p-3 space-y-1.5"
                    >
                      <div className="flex items-center gap-2 font-mono text-[11px] font-semibold uppercase tracking-wider text-restricted">
                        <ShieldAlert className="w-4 h-4 shrink-0" />
                        <span>Abstention Shield Active · Zero Hallucination</span>
                      </div>
                      <p className="text-[13px] text-ink-primary leading-relaxed">
                        {brief.answer}
                      </p>
                      <div className="font-mono text-[11px] text-ink-secondary">
                        Reason: {meta?.verification.abstention_reason} (top rerank score{" "}
                        {meta?.verification.top_rerank_score.toFixed(3)})
                      </div>
                    </div>
                  ) : brief.answer ? (
                    <BriefAnswerBody
                      brief={brief}
                      onSelectCitation={(cit) => onSelectCitation(brief, cit)}
                    />
                  ) : (
                    <div className="py-2 font-mono text-[11.5px] text-ink-muted">
                      Executing RLS retrieval and grounded verification ({brief.stageLabel})...
                    </div>
                  )}
                </div>

                {/* Evidence Footer Strip */}
                {meta && (
                  <div className="border-t border-subtle bg-canvas/60 px-3.5 py-2 flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      {meta.citations.length === 0 ? (
                        <span className="font-mono text-[10.5px] text-ink-muted">
                          0 authorized citations surfaced
                        </span>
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
                      <span
                        className={`inline-flex items-center gap-1 ${
                          abstained
                            ? "text-restricted"
                            : meta.verification.faithfulness_score >= 0.8
                              ? "text-active"
                              : "text-superseded"
                        }`}
                      >
                        <ShieldCheck className="w-3.5 h-3.5" />
                        <span>
                          {abstained
                            ? "Abstained cleanly"
                            : `Faithfulness ${Math.round(meta.verification.faithfulness_score * 100)}% (${meta.verification.supported_claims}/${meta.verification.total_claims} claims)`}
                        </span>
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
                )}
              </article>
            );
          })
        )}
      </div>

      {/* Sticky Query Composer */}
      <form
        onSubmit={handleSubmit}
        className="shrink-0 border-t border-subtle bg-surface px-3.5 py-2.5"
      >
        <div className="rounded-[6px] border border-strong bg-canvas focus-within:border-cite transition-colors">
          <textarea
            rows={2}
            data-testid="query-input"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                handleSubmit(e);
              }
            }}
            placeholder="Ask a compliance, contract, or security policy question..."
            className="w-full resize-none bg-transparent px-3 pt-2 pb-1 text-[13px] text-ink-primary placeholder:text-ink-muted outline-none"
          />
          <div className="flex items-center justify-between px-3 pb-2 pt-0.5">
            <span className="font-mono text-[10.5px] text-ink-muted">
              Querying as <span className="text-ink-secondary">{role}</span> · As of{" "}
              <span className="text-ink-secondary tabular-nums">{asOfDate}</span>
            </span>
            <button
              type="submit"
              data-testid="submit-query-btn"
              disabled={!input.trim() || isStreaming || !token}
              className="inline-flex items-center gap-1.5 rounded-[4px] border border-cite/50 bg-cite/15 px-2.5 py-1 font-mono text-[11px] font-semibold text-cite hover:bg-cite/25 transition-colors disabled:opacity-40"
            >
              <span>{isStreaming ? "Running..." : "Execute"}</span>
              <CornerDownLeft className="w-3 h-3" />
            </button>
          </div>
        </div>
      </form>
    </section>
  );
}
