"use client";

import React, { useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ChevronDown, ChevronRight, ShieldCheck } from "lucide-react";
import type { EvalCaseResult, EvalsResponse, EvalVersionMetrics } from "@/lib/types";

function formatPct(val: number | null | undefined): string {
  if (val === null || val === undefined) return "N/A";
  return `${(val * 100).toFixed(1)}%`;
}

export function EvalKpiStrip({ v1, v4 }: { v1?: EvalVersionMetrics; v4?: EvalVersionMetrics }) {
  const cards = [
    { label: "Recall@5", v1: v1?.recall_at_5, v4: v4?.recall_at_5, isLeak: false },
    { label: "MRR@5", v1: v1?.mrr_at_5, v4: v4?.mrr_at_5, isLeak: false },
    { label: "NDCG@5", v1: v1?.ndcg_at_5, v4: v4?.ndcg_at_5, isLeak: false },
    {
      label: "Faithfulness",
      v1: v1?.faithfulness_measured === false ? null : v1?.faithfulness,
      v4: v4?.faithfulness_measured === false ? null : v4?.faithfulness,
      isLeak: false,
    },
    { label: "Abstention F1", v1: v1?.abstention_f1, v4: v4?.abstention_f1, isLeak: false },
    { label: "RBAC Leak Rate", v1: v1?.rbac_leak_rate, v4: v4?.rbac_leak_rate, isLeak: true },
  ];

  return (
    <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-2.5">
      {cards.map((kpi) => {
        const highlightClean = kpi.isLeak && kpi.v4 === 0;
        return (
          <div key={kpi.label} className="rounded-[6px] border border-subtle bg-surface p-3 space-y-1">
            <div className="font-mono text-[10px] uppercase tracking-wider text-ink-muted">{kpi.label}</div>
            <div className={`font-mono text-[20px] font-semibold tabular-nums ${highlightClean ? "text-active" : "text-ink-primary"}`}>
              {formatPct(kpi.v4)}
            </div>
            <div className="font-mono text-[10.5px] text-ink-secondary tabular-nums">
              v1 baseline: {formatPct(kpi.v1)}
            </div>
          </div>
        );
      })}
    </div>
  );
}

export function EvalAblationSection({
  versions,
  summary,
}: {
  versions: EvalVersionMetrics[];
  summary: EvalsResponse["summary"];
}) {
  const v4 = versions[versions.length - 1];
  const chartData = useMemo(
    () =>
      versions.map((v) => ({
        name: v.version,
        "Recall@5": Number((v.recall_at_5 * 100).toFixed(1)),
        "MRR@5": Number((v.mrr_at_5 * 100).toFixed(1)),
        "NDCG@5": Number((v.ndcg_at_5 * 100).toFixed(1)),
        "Fact Cov": Number(((v.retrieval_fact_coverage ?? 0) * 100).toFixed(1)),
        "Abstention F1": Number((v.abstention_f1 * 100).toFixed(1)),
      })),
    [versions],
  );

  return (
    <section className="rounded-[6px] border border-subtle bg-surface p-4">
      <div className="flex items-center justify-between mb-3">
        <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-ink-primary">
          v1 → v4 Pipeline Ablation Progression (%)
        </span>
        {v4?.rbac_leak_rate === 0 && (
          <span className="inline-flex items-center gap-1 font-mono text-[11px] text-active">
            <ShieldCheck className="w-3.5 h-3.5" /> v4 RBAC Leak Rate: 0.0%
          </span>
        )}
      </div>
      <div className="h-[290px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={chartData}>
            <CartesianGrid stroke="#232A36" strokeDasharray="3 3" />
            <XAxis dataKey="name" stroke="#94A3B8" tick={{ fontSize: 11 }} />
            <YAxis stroke="#94A3B8" domain={[0, 100]} tick={{ fontSize: 11 }} />
            <Tooltip contentStyle={{ backgroundColor: "#181C24", borderColor: "#323C4D", fontSize: "12px" }} />
            <Legend wrapperStyle={{ fontSize: "11px" }} />
            <Bar dataKey="Recall@5" fill="#38BDF8" />
            <Bar dataKey="MRR@5" fill="#10B981" />
            <Bar dataKey="Fact Cov" fill="#F59E0B" />
            <Bar dataKey="Abstention F1" fill="#94A3B8" />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <div className="mt-3 overflow-x-auto border-t border-subtle pt-3">
        <table className="w-full text-left border-collapse font-mono text-[11px]">
          <thead>
            <tr className="border-b border-subtle text-[10px] uppercase text-ink-muted">
              <th className="py-1.5 px-2">Ver</th>
              <th className="py-1.5 px-2">Pipeline Configuration</th>
              <th className="py-1.5 px-2 text-right">R@5</th>
              <th className="py-1.5 px-2 text-right">MRR@5</th>
              <th className="py-1.5 px-2 text-right">NDCG@5</th>
              <th className="py-1.5 px-2 text-right">Abst F1</th>
              <th className="py-1.5 px-2 text-right">RBAC Leak</th>
              <th className="py-1.5 px-2 text-right">Faithful</th>
              <th className="py-1.5 px-2 text-right">Ans Corr</th>
              <th className="py-1.5 px-2 text-right">Ret (ms)</th>
            </tr>
          </thead>
          <tbody>
            {versions.map((v) => (
              <tr key={v.version} className="border-b border-subtle/50 last:border-b-0">
                <td className="py-1.5 px-2 font-semibold text-cite">{v.version}</td>
                <td className="py-1.5 px-2 font-sans text-[11.5px] text-ink-secondary">{v.label}</td>
                <td className="py-1.5 px-2 text-right tabular-nums">{formatPct(v.recall_at_5)}</td>
                <td className="py-1.5 px-2 text-right tabular-nums">{formatPct(v.mrr_at_5)}</td>
                <td className="py-1.5 px-2 text-right tabular-nums">{formatPct(v.ndcg_at_5)}</td>
                <td className="py-1.5 px-2 text-right tabular-nums">{formatPct(v.abstention_f1)}</td>
                <td className={`py-1.5 px-2 text-right tabular-nums ${v.rbac_leak_rate === 0 ? "text-active" : "text-restricted"}`}>
                  {formatPct(v.rbac_leak_rate)}
                </td>
                <td className="py-1.5 px-2 text-right tabular-nums text-ink-secondary">
                  {v.faithfulness_measured === false ? "N/A" : formatPct(v.faithfulness)}
                </td>
                <td className="py-1.5 px-2 text-right tabular-nums text-ink-secondary">
                  {formatPct(v.answer_correctness)}
                </td>
                <td className="py-1.5 px-2 text-right tabular-nums text-ink-muted">
                  {v.avg_latency_ms?.toFixed(1) ?? "-"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {summary?.generation_eval_sample_size !== undefined && (
          <p className="mt-2 font-mono text-[10px] text-ink-muted">
            Retrieval/RLS/Abstention evaluated across all {summary.dataset_size ?? 100} questions. Live LLM
            Faithfulness &amp; Answer Correctness measured on stratified {summary.generation_eval_sample_size}
            -question sample (v1 vs v4, provider: {summary.llm_provider ?? "local"} / {summary.llm_model ?? "-"}).
          </p>
        )}
      </div>
    </section>
  );
}

export function EvalCaseExplorer({ cases }: { cases: EvalCaseResult[] }) {
  const [selectedCategory, setSelectedCategory] = useState("ALL");
  const [expandedCaseId, setExpandedCaseId] = useState<string | null>(null);

  const categories = useMemo(
    () => ["ALL", ...Array.from(new Set(cases.map((c) => c.category)))],
    [cases],
  );
  const filteredCases = useMemo(
    () => (selectedCategory === "ALL" ? cases : cases.filter((c) => c.category === selectedCategory)),
    [cases, selectedCategory],
  );

  return (
    <section className="rounded-[6px] border border-subtle bg-surface overflow-hidden">
      <div className="border-b border-subtle px-4 py-2.5 flex flex-wrap items-center justify-between gap-2">
        <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-ink-primary">
          Evaluation Case Explorer ({filteredCases.length})
        </span>
        <div className="flex flex-wrap gap-1">
          {categories.map((cat) => (
            <button
              key={cat}
              type="button"
              onClick={() => setSelectedCategory(cat)}
              className={`rounded-[4px] border px-2 py-1 font-mono text-[10.5px] ${
                selectedCategory === cat
                  ? "border-cite bg-cite/15 text-cite"
                  : "border-subtle bg-canvas text-ink-secondary"
              }`}
            >
              {cat}
            </button>
          ))}
        </div>
      </div>
      <div className="divide-y divide-subtle">
        {filteredCases.map((c) => {
          const expanded = expandedCaseId === c.id;
          return (
            <div key={c.id} className="text-[12px]">
              <button
                type="button"
                onClick={() => setExpandedCaseId(expanded ? null : c.id)}
                className="w-full px-4 py-2.5 flex items-center justify-between gap-3 hover:bg-elevated/60 text-left"
              >
                <div className="flex items-center gap-2 min-w-0">
                  {expanded ? (
                    <ChevronDown className="w-4 h-4 text-ink-muted shrink-0" />
                  ) : (
                    <ChevronRight className="w-4 h-4 text-ink-muted shrink-0" />
                  )}
                  <span className="font-mono text-[10.5px] text-ink-muted shrink-0">{c.id}</span>
                  <span className="rounded-[4px] border border-subtle bg-canvas px-1.5 py-0.5 font-mono text-[10px] text-ink-secondary shrink-0">
                    {c.category}
                  </span>
                  <span className="text-ink-primary truncate">{c.query}</span>
                </div>
                <div className="flex items-center gap-2 font-mono text-[10.5px] shrink-0">
                  <span className={c.v1_passed ? "text-active" : "text-restricted"}>
                    v1: {c.v1_passed ? "PASS" : "FAIL"}
                  </span>
                  <span className={c.v4_passed ? "text-active" : "text-restricted"}>
                    v4: {c.v4_passed ? "PASS" : "FAIL"}
                  </span>
                </div>
              </button>
              {expanded && (
                <div className="bg-canvas/70 px-4 py-3 grid grid-cols-1 md:grid-cols-2 gap-3 border-t border-subtle font-mono text-[11px]">
                  <div className="rounded-[4px] border border-subtle bg-surface p-2.5">
                    <div className="text-ink-muted mb-1">v1 Baseline</div>
                    <div className="text-ink-secondary">{c.v1_reason || "-"}</div>
                  </div>
                  <div className="rounded-[4px] border border-subtle bg-surface p-2.5">
                    <div className="text-ink-muted mb-1">v4 Production</div>
                    <div className="text-ink-primary">{c.v4_reason || "-"}</div>
                  </div>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
}
