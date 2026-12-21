"use client";

import React, { useCallback, useMemo } from "react";
import { FlaskConical } from "lucide-react";
import { useDocMind } from "@/components/DocMindProvider";
import {
  EvalAblationSection,
  EvalCaseExplorer,
  EvalEmptyState,
  EvalKpiStrip,
} from "@/components/EvalLabSections";
import { ErrorAlert, PageHeader, RefreshButton, useAuthorizedFetch } from "@/components/PageShell";
import { fetchEvals } from "@/lib/api";
import type { EvalsResponse } from "@/lib/types";

export default function EvalLabPage() {
  const { token } = useDocMind();
  const fetcher = useCallback((tok: string) => fetchEvals(tok), []);
  const { data, loading, error, reload } = useAuthorizedFetch<EvalsResponse>(token, fetcher, "Failed to fetch evals");
  const versions = useMemo(() => data?.summary?.versions ?? [], [data]);
  const isReady = data?.status === "ready" && versions.length > 0;

  return (
    <div className="max-w-[1400px] mx-auto px-4 py-5 space-y-4">
      <PageHeader
        icon={<FlaskConical className="w-4 h-4 text-cite" />}
        title="Eval Lab & v1–v4 Ablation Benchmark"
        subtitle={
          <>
            Live metrics parsed strictly from{" "}
            <code className="font-mono text-[11px] text-ink-primary">evals/results/summary.json</code>{" "}
            and <code className="font-mono text-[11px] text-ink-primary">evals/results/cases.json</code>.
          </>
        }
        action={<RefreshButton onClick={() => void reload()} />}
      />
      <ErrorAlert message={error} />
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
