"use client";

import React, { useRef, useState } from "react";
import { CornerDownLeft, RotateCw } from "lucide-react";
import { ChatBriefCard } from "@/components/ChatBriefCard";
import { useDocMind } from "@/components/DocMindProvider";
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

function roleBadgeStyle(role: string): string {
  if (role === "executive") return "border-restricted/40 bg-restricted/10 text-restricted";
  if (role === "legal") return "border-superseded/40 bg-superseded/10 text-superseded";
  return "border-cite/40 bg-cite/10 text-cite";
}

interface ChatPanelProps {
  briefs: BriefEntry[];
  activeBriefId: string | null;
  isStreaming: boolean;
  onSubmitQuery: (query: string) => void;
  onSelectCitation: (brief: BriefEntry, citation: CitationDTO) => void;
  onOpenXRay: (brief: BriefEntry) => void;
  onInspectDiff: (brief: BriefEntry, alert: SupersessionDTO) => void;
}

function ScenarioGrid({
  disabled,
  onSubmitQuery,
}: {
  disabled: boolean;
  onSubmitQuery: (query: string) => void;
}) {
  return (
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
            disabled={disabled}
            data-testid={`scenario-${sc.tag.toLowerCase().replace(/\s+/g, "-")}`}
            onClick={() => onSubmitQuery(sc.query)}
            className="text-left rounded-[6px] border border-subtle bg-surface p-2.5 hover:border-strong hover:bg-elevated/70 transition-colors flex flex-col justify-between gap-1.5 disabled:opacity-50"
          >
            <div className="flex items-center justify-between gap-2">
              <span className={`inline-flex items-center rounded-[4px] border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${sc.tagClass}`}>
                {sc.tag}
              </span>
              <span className="font-mono text-[10px] text-ink-muted">RUN →</span>
            </div>
            <div className="text-[12.5px] font-medium text-ink-primary leading-snug">{sc.query}</div>
            <div className="text-[11px] text-ink-muted leading-tight">{sc.hint}</div>
          </button>
        ))}
      </div>
    </div>
  );
}

function QueryComposer({
  input,
  role,
  asOfDate,
  isStreaming,
  disabled,
  onChange,
  onSubmit,
}: {
  input: string;
  role: string;
  asOfDate: string;
  isStreaming: boolean;
  disabled: boolean;
  onChange: (value: string) => void;
  onSubmit: (e: React.FormEvent) => void;
}) {
  return (
    <form onSubmit={onSubmit} className="shrink-0 border-t border-subtle bg-surface px-3.5 py-2.5">
      <div className="rounded-[6px] border border-strong bg-canvas focus-within:border-cite transition-colors">
        <textarea
          rows={2}
          data-testid="query-input"
          value={input}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              onSubmit(e);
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
            disabled={!input.trim() || disabled}
            className="inline-flex items-center gap-1.5 rounded-[4px] border border-cite/50 bg-cite/15 px-2.5 py-1 font-mono text-[11px] font-semibold text-cite hover:bg-cite/25 transition-colors disabled:opacity-40"
          >
            <span>{isStreaming ? "Running..." : "Execute"}</span>
            <CornerDownLeft className="w-3 h-3" />
          </button>
        </div>
      </div>
    </form>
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
  const { role, allowedTags, asOfDate, contextDirty, lastSnapshot, triggerRerunLastQuery, token } = useDocMind();
  const [input, setInput] = useState("");
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const disabled = isStreaming || !token;

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const q = input.trim();
    if (!q || disabled) return;
    setInput("");
    onSubmitQuery(q);
  };

  return (
    <section className="flex flex-col h-full bg-canvas min-w-0">
      <div
        data-testid="active-principal-strip"
        className="shrink-0 border-b border-subtle bg-surface/80 px-3 py-1.5 flex items-center justify-between gap-2 overflow-x-auto"
      >
        <div className="flex items-center gap-1.5 font-mono text-[10.5px] whitespace-nowrap">
          <span className="text-ink-muted">Principal:</span>
          <span
            data-testid="active-role-label"
            className={`rounded-[4px] border px-1.5 py-0.5 font-semibold uppercase ${roleBadgeStyle(role)}`}
          >
            {role}
          </span>
          <span className="text-ink-muted">·</span>
          <span className="text-ink-secondary">
            RLS: <span className="text-ink-primary">[{allowedTags.join(", ")}]</span>
          </span>
          <span className="text-ink-muted">·</span>
          <span className="text-ink-primary tabular-nums">{asOfDate}</span>
        </div>
      </div>
      {contextDirty && lastSnapshot && (
        <div className="shrink-0 border-b border-cite/30 bg-cite/10 px-4 py-2 flex items-center justify-between gap-2">
          <div className="text-[12px] text-ink-primary truncate">
            Context switched to <span className="font-mono font-semibold text-cite">{role.toUpperCase()}</span>{" "}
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
            <span>Re-run last query as {role} · {asOfDate}</span>
          </button>
        </div>
      )}
      <div ref={scrollRef} className="flex-1 overflow-y-auto px-4 py-4 space-y-4">
        {briefs.length === 0 ? (
          <ScenarioGrid disabled={disabled} onSubmitQuery={onSubmitQuery} />
        ) : (
          briefs.map((brief) => (
            <ChatBriefCard
              key={brief.id}
              brief={brief}
              isActive={brief.id === activeBriefId}
              onSelectCitation={onSelectCitation}
              onOpenXRay={onOpenXRay}
              onInspectDiff={onInspectDiff}
            />
          ))
        )}
      </div>
      <QueryComposer
        input={input}
        role={role}
        asOfDate={asOfDate}
        isStreaming={isStreaming}
        disabled={disabled}
        onChange={setInput}
        onSubmit={handleSubmit}
      />
    </section>
  );
}
