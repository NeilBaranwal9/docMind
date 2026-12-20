"use client";

import React, { useEffect, useMemo, useState } from "react";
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
import { ChevronDown, ChevronRight, FlaskConical, RefreshCw, ShieldCheck } from "lucide-react";
import { fetchEvals } from "@/lib/api";
import { useDocMind } from "@/components/DocMindProvider";
import type { EvalCaseResult, EvalsResponse } from "@/lib/types";

const DATASET_BREAKDOWN = [
  { category: "Exact Clause / Code / Table", count: 25, focus: "ERR-AUTH-401, DPIA-EU-2025, BRD-2026-04, SLA tables" },
  { category: "Temporal Conflict & Amendments", count: 20, focus: "v1 vs v2 precision across historical as_of_date" },
  { category: "Adversarial RBAC Isolation", count: 20, focus: "Project Borealis & Helios prompt-injection leak probes" },
  { category: "Multi-Chunk Contract Synthesis", count: 20, focus: "Apex Financial vs Helios BioLabs + SOC 2/K8s SLAs" },
  { category: "Out-of-Scope Abstention", count: 15, focus: "Absent topics requiring abstained = true" },
];

export default function EvalLabPage() {
  const { token } = useDocMind();
  const [data, setData] = useState<EvalsResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedCategory, setSelectedCategory] = useState<string>("ALL");
  const [expandedCaseId, setExpandedCaseId] = useState<string | null>(null);

  const load = async () => {
    if (!token) return;
    setLoading(true);
    setError(null);
    try {
      const res = await fetchEvals(token);
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to fetch evals");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  const versions = useMemo(() => data?.summary?.versions ?? [], [data]);
  const v1 = versions[0];
  const v4 = versions[versions.length - 1];

  const categories = useMemo(() => {
    const cats = Array.from(new Set((data?.cases ?? []).map((c) => c.category)));
    return ["ALL", ...cats];
  }, [data]);

  const filteredCases: EvalCaseResult[] = useMemo(() => {
    const list = data?.cases ?? [];
    if (selectedCategory === "ALL") return list;
    return list.filter((c) => c.category === selectedCategory);
  }, [data, selectedCategory]);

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
    <div className="max-w-[1400px] mx-auto px-4 py-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-subtle pb-3">
        <div>
          <h1 className="text-[16px] font-semibold text-ink-primary flex items-center gap-2">
            <FlaskConical className="w-4 h-4 text-cite" />
            <span>Eval Lab &amp; v1–v4 Ablation Benchmark</span>
          </h1>
          <p className="text-[12.5px] text-ink-secondary mt-0.5">
            Live metrics parsed strictly from{" "}
            <code className="font-mono text-[11px] text-ink-primary">evals/results/summary.json</code>{" "}
            and{" "}
            <code className="font-mono text-[11px] text-ink-primary">evals/results/cases.json</code>.
          </p>
        </div>

        <button
          type="button"
          onClick={() => void load()}
          className="inline-flex items-center gap-1.5 rounded-[4px] border border-subtle bg-elevated px-3 py-1.5 font-mono text-[11px] text-ink-primary hover:border-strong"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          <span>Refresh</span>
        </button>
      </div>

      {error && (
        <div className="rounded-[6px] border border-restricted/50 bg-restricted/10 p-3 font-mono text-[12px] text-restricted">
          {error}
        </div>
      )}

      {loading ? (
        <div className="rounded-[6px] border border-subtle bg-surface p-6 font-mono text-[12px] text-ink-muted">
          Loading evaluation artifacts from gateway...
        </div>
      ) : data?.status === "not_run" || versions.length === 0 ? (
        <div data-testid="evals-not-run" className="space-y-4">
          <div className="rounded-[6px] border border-superseded/40 bg-superseded/10 p-4 space-y-2">
            <div className="font-mono text-[12px] font-semibold text-superseded">
              STATUS: NOT_RUN — Awaiting Phase 5 Golden Evaluation Harness
            </div>
            <p className="text-[13px] text-ink-secondary leading-relaxed">
              No synthetic or hardcoded benchmark numbers are displayed. Execute the 100-question
              ablation runner across configurations v1–v4 to populate live metrics:
            </p>
            <pre className="rounded-[4px] border border-subtle bg-canvas p-2.5 font-mono text-[11.5px] text-cite overflow-x-auto">
              python evals/run_eval.py
            </pre>
          </div>

          <div className="rounded-[6px] border border-subtle bg-surface overflow-hidden">
            <div className="border-b border-subtle px-4 py-2.5 font-mono text-[11px] font-semibold uppercase tracking-wider text-ink-primary">
              Configured 100-Question Golden Suite Architecture (SPEC §7)
            </div>
            <table className="w-full text-left border-collapse text-[12px]">
              <thead>
                <tr className="border-b border-subtle bg-elevated font-mono text-[10.5px] uppercase text-ink-muted">
                  <th className="py-2 px-4">Category</th>
                  <th className="py-2 px-4 text-right">Questions</th>
                  <th className="py-2 px-4">Verification Focus</th>
                </tr>
              </thead>
              <tbody>
                {DATASET_BREAKDOWN.map((row) => (
                  <tr key={row.category} className="border-b border-subtle/60 last:border-b-0">
                    <td className="py-2.5 px-4 font-medium text-ink-primary">{row.category}</td>
                    <td className="py-2.5 px-4 text-right font-mono text-cite tabular-nums">
                      {row.count}
                    </td>
                    <td className="py-2.5 px-4 text-ink-secondary">{row.focus}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          {/* Top 6 KPI Cards */}
          <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-2.5">
            {[
              { label: "Recall@5", v1: v1?.recall_at_5, v4: v4?.recall_at_5, isPct: true },
              { label: "MRR@5", v1: v1?.mrr_at_5, v4: v4?.mrr_at_5, isPct: true },
              { label: "NDCG@5", v1: v1?.ndcg_at_5, v4: v4?.ndcg_at_5, isPct: true },
              {
                label: "Faithfulness",
                v1: v1?.faithfulness_measured === false ? undefined : v1?.faithfulness,
                v4: v4?.faithfulness_measured === false ? undefined : v4?.faithfulness,
                isPct: true,
              },
              { label: "Abstention F1", v1: v1?.abstention_f1, v4: v4?.abstention_f1, isPct: true },
              {
                label: "RBAC Leak Rate",
                v1: v1?.rbac_leak_rate,
                v4: v4?.rbac_leak_rate,
                isPct: true,
                isLeak: true,
              },
            ].map((kpi) => {
              const val = kpi.v4 ?? 0;
              const base = kpi.v1 ?? 0;
              const formatted = kpi.isPct ? `${(val * 100).toFixed(1)}%` : val.toFixed(3);
              const baseFmt = kpi.isPct ? `${(base * 100).toFixed(1)}%` : base.toFixed(3);
              return (
                <div
                  key={kpi.label}
                  className="rounded-[6px] border border-subtle bg-surface p-3 space-y-1"
                >
                  <div className="font-mono text-[10px] uppercase tracking-wider text-ink-muted">
                    {kpi.label}
                  </div>
                  <div
                    className={`font-mono text-[20px] font-semibold tabular-nums ${
                      kpi.isLeak && val === 0 ? "text-active" : "text-ink-primary"
                    }`}
                  >
                    {formatted}
                  </div>
                  <div className="font-mono text-[10.5px] text-ink-secondary tabular-nums">
                    v1 baseline: {baseFmt}
                  </div>
                </div>
              );
            })}
          </div>

          {/* Ablation Grouped Bar Chart */}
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
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#181C24",
                      borderColor: "#323C4D",
                      fontSize: "12px",
                    }}
                  />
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
                      <td className="py-1.5 px-2 text-right tabular-nums">{(v.recall_at_5 * 100).toFixed(1)}%</td>
                      <td className="py-1.5 px-2 text-right tabular-nums">{(v.mrr_at_5 * 100).toFixed(1)}%</td>
                      <td className="py-1.5 px-2 text-right tabular-nums">{(v.ndcg_at_5 * 100).toFixed(1)}%</td>
                      <td className="py-1.5 px-2 text-right tabular-nums">{(v.abstention_f1 * 100).toFixed(1)}%</td>
                      <td className={`py-1.5 px-2 text-right tabular-nums ${v.rbac_leak_rate === 0 ? "text-active" : "text-restricted"}`}>
                        {(v.rbac_leak_rate * 100).toFixed(1)}%
                      </td>
                      <td className="py-1.5 px-2 text-right tabular-nums text-ink-secondary">
                        {v.faithfulness_measured === false ? "N/A" : `${(v.faithfulness * 100).toFixed(1)}%`}
                      </td>
                      <td className="py-1.5 px-2 text-right tabular-nums text-ink-secondary">
                        {v.answer_correctness === null || v.answer_correctness === undefined
                          ? "N/A"
                          : `${(v.answer_correctness * 100).toFixed(1)}%`}
                      </td>
                      <td className="py-1.5 px-2 text-right tabular-nums text-ink-muted">
                        {v.avg_latency_ms?.toFixed(1) ?? "-"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {data?.summary?.generation_eval_sample_size !== undefined && (
                <p className="mt-2 font-mono text-[10px] text-ink-muted">
                  Retrieval/RLS/Abstention evaluated across all {data.summary.dataset_size ?? 100} questions.
                  Live LLM Faithfulness &amp; Answer Correctness measured on stratified{" "}
                  {data.summary.generation_eval_sample_size}-question sample (v1 vs v4, provider:{" "}
                  {data.summary.llm_provider ?? "local"} / {data.summary.llm_model ?? "-"}).
                </p>
              )}
            </div>
          </section>

          {/* Interactive Failure-Case Explorer */}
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
                        <span className="font-mono text-[10.5px] text-ink-muted shrink-0">
                          {c.id}
                        </span>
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
        </div>
      )}
    </div>
  );
}
