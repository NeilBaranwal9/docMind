"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { FlaskConical, RefreshCw } from "lucide-react";
import { useDocMind } from "@/components/DocMindProvider";
import { EvalAblationSection, EvalCaseExplorer, EvalKpiStrip } from "@/components/EvalLabSections";
import { fetchEvals } from "@/lib/api";
import type { EvalsResponse } from "@/lib/types";

const DATASET_BREAKDOWN = [
  { category: "Exact Clause / Code / Table", count: 25, focus: "ERR-AUTH-401, DPIA-EU-2025, BRD-2026-04, SLA tables" },
  { category: "Temporal Conflict & Amendments", count: 20, focus: "v1 vs v2 precision across historical as_of_date" },
  { category: "Adversarial RBAC Isolation", count: 20, focus: "Project Borealis & Helios prompt-injection leak probes" },
  { category: "Multi-Chunk Contract Synthesis", count: 20, focus: "Apex Financial vs Helios BioLabs + SOC 2/K8s SLAs" },
  { category: "Out-of-Scope Abstention", count: 15, focus: "Absent topics requiring abstained = true" },
];

function EvalEmptyState() {
  return (
    <div data-testid="evals-not-run" className="space-y-4">
      <div className="rounded-[6px] border border-superseded/40 bg-superseded/10 p-4 space-y-2">
        <div className="font-mono text-[12px] font-semibold text-superseded">
          STATUS: NOT_RUN — Awaiting Golden Evaluation Harness
        </div>
        <p className="text-[13px] text-ink-secondary leading-relaxed">
          No synthetic or hardcoded benchmark numbers are displayed. Execute the 100-question ablation
          runner across configurations v1–v4 to populate live metrics:
        </p>
        <pre className="rounded-[4px] border border-subtle bg-canvas p-2.5 font-mono text-[11.5px] text-cite overflow-x-auto">
          python evals/run_eval.py
        </pre>
      </div>
      <div className="rounded-[6px] border border-subtle bg-surface overflow-hidden">
        <div className="border-b border-subtle px-4 py-2.5 font-mono text-[11px] font-semibold uppercase tracking-wider text-ink-primary">
          Configured 100-Question Golden Suite Architecture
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
                <td className="py-2.5 px-4 text-right font-mono text-cite tabular-nums">{row.count}</td>
                <td className="py-2.5 px-4 text-ink-secondary">{row.focus}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default function EvalLabPage() {
  const { token } = useDocMind();
  const [data, setData] = useState<EvalsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError(null);
    try {
      setData(await fetchEvals(token));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to fetch evals");
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void load();
  }, [load]);

  const versions = useMemo(() => data?.summary?.versions ?? [], [data]);
  const isReady = data?.status === "ready" && versions.length > 0;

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
            and <code className="font-mono text-[11px] text-ink-primary">evals/results/cases.json</code>.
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
      ) : !isReady ? (
        <EvalEmptyState />
      ) : (
        <div className="space-y-4">
          <EvalKpiStrip v1={versions[0]} v4={versions[versions.length - 1]} />
          <EvalAblationSection versions={versions} summary={data?.summary ?? null} />
          <EvalCaseExplorer cases={data?.cases ?? []} />
        </div>
      )}
    </div>
  );
}
