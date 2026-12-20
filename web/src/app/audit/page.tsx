"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Activity, Gauge, KeyRound, RefreshCw, ShieldCheck } from "lucide-react";
import { fetchAudit } from "@/lib/api";
import { useDocMind } from "@/components/DocMindProvider";
import type { AuditResponse } from "@/lib/types";

export default function AuditPage() {
  const { token } = useDocMind();
  const [data, setData] = useState<AuditResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError(null);
    try {
      const res = await fetchAudit(token, 100);
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load audit telemetry");
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void load();
  }, [load]);

  const statsEntries = Object.values(data?.redis?.stats_by_role ?? {});
  const keys = data?.redis?.active_keys ?? [];
  const k6 = data?.k6_summary;

  return (
    <div className="max-w-[1400px] mx-auto px-4 py-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-subtle pb-3">
        <div>
          <h1 className="text-[16px] font-semibold text-ink-primary flex items-center gap-2">
            <Activity className="w-4 h-4 text-active" />
            <span>Security Audit, Redis ACL Isolation &amp; k6 Load Telemetry</span>
          </h1>
          <p className="text-[12.5px] text-ink-secondary mt-0.5">
            Verifies partitioned Redis cache namespaces (zero cross-role bleed) and immutable
            PostgreSQL <code className="font-mono text-[11px]">audit_logs</code>.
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

      {loading && !data ? (
        <div className="rounded-[6px] border border-subtle bg-surface p-6 font-mono text-[12px] text-ink-muted">
          Fetching Redis namespace metadata and audit logs...
        </div>
      ) : (
        <div className="space-y-4">
          {/* Top Grid: Redis Cache Stats + k6 Benchmark */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {/* Redis Cache Isolation Inspector */}
            <section className="rounded-[6px] border border-subtle bg-surface overflow-hidden">
              <div className="border-b border-subtle px-3.5 py-2.5 flex items-center justify-between">
                <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-ink-primary flex items-center gap-1.5">
                  <KeyRound className="w-3.5 h-3.5 text-cite" />
                  <span>Redis ACL-Partitioned Cache Stats</span>
                </span>
                <span className="font-mono text-[10px] text-active flex items-center gap-1">
                  <ShieldCheck className="w-3 h-3" /> ISOLATED BY ROLE
                </span>
              </div>

              <div className="p-3.5 space-y-3">
                <div className="grid grid-cols-3 gap-2">
                  {statsEntries.map((st) => (
                    <div
                      key={st.role}
                      className="rounded-[4px] border border-subtle bg-canvas p-2.5 font-mono text-[11px]"
                    >
                      <div className="uppercase text-ink-muted text-[10px] mb-1">{st.role}</div>
                      <div className="flex justify-between text-active">
                        <span>Exact:</span>
                        <span className="tabular-nums">{st.exact_hits}</span>
                      </div>
                      <div className="flex justify-between text-cite">
                        <span>Semantic:</span>
                        <span className="tabular-nums">{st.semantic_hits}</span>
                      </div>
                      <div className="flex justify-between text-ink-secondary">
                        <span>Miss:</span>
                        <span className="tabular-nums">{st.misses}</span>
                      </div>
                    </div>
                  ))}
                </div>

                <div className="rounded-[4px] border border-subtle bg-canvas max-h-56 overflow-y-auto">
                  <table className="w-full text-left border-collapse font-mono text-[10.5px]">
                    <thead>
                      <tr className="border-b border-subtle bg-elevated text-ink-muted">
                        <th className="py-1.5 px-2.5">Tier</th>
                        <th className="py-1.5 px-2.5">Role</th>
                        <th className="py-1.5 px-2.5">Partition / Key</th>
                        <th className="py-1.5 px-2.5 text-right">TTL</th>
                      </tr>
                    </thead>
                    <tbody>
                      {keys.length === 0 ? (
                        <tr>
                          <td colSpan={4} className="py-4 text-center text-ink-muted">
                            No active Redis cache keys yet.
                          </td>
                        </tr>
                      ) : (
                        keys.map((k) => (
                          <tr key={k.key} className="border-b border-subtle/50 last:border-b-0">
                            <td className="py-1.5 px-2.5 text-cite">{k.tier}</td>
                            <td className="py-1.5 px-2.5 uppercase text-ink-primary">{k.role}</td>
                            <td className="py-1.5 px-2.5 text-ink-secondary truncate max-w-[240px]">
                              {k.key}
                            </td>
                            <td className="py-1.5 px-2.5 text-right text-ink-muted tabular-nums">
                              {k.ttl_seconds}s
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </section>

            {/* k6 Load Test Summary Panel */}
            <section className="rounded-[6px] border border-subtle bg-surface overflow-hidden">
              <div className="border-b border-subtle px-3.5 py-2.5 flex items-center justify-between">
                <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-ink-primary flex items-center gap-1.5">
                  <Gauge className="w-3.5 h-3.5 text-superseded" />
                  <span>k6 Concurrent Load Benchmark (Cache OFF vs ON)</span>
                </span>
              </div>

              <div className="p-3.5">
                {!k6 ? (
                  <div
                    data-testid="k6-not-run"
                    className="rounded-[4px] border border-subtle bg-canvas p-4 space-y-2 text-[12px]"
                  >
                    <div className="font-mono text-[11px] font-semibold text-superseded">
                      STATUS: NOT_RUN — Awaiting Phase 5 k6 Benchmark
                    </div>
                    <p className="text-ink-secondary">
                      Run <code className="font-mono text-[11px] text-cite">loadtest/k6_rag_benchmark.js</code>{" "}
                      with Cache OFF and Cache ON to populate real concurrent p50/p95/p99 and
                      singleflight metrics in{" "}
                      <code className="font-mono text-[11px]">loadtest/results/k6_summary.json</code>.
                    </p>
                  </div>
                ) : (
                  <div className="grid grid-cols-2 gap-3 font-mono text-[11px]">
                    {[
                      { title: "Cache OFF", m: k6.cache_off, accent: "text-superseded" },
                      { title: "Cache ON", m: k6.cache_on, accent: "text-active" },
                    ].map((col) => (
                      <div
                        key={col.title}
                        className="rounded-[4px] border border-subtle bg-canvas p-3 space-y-1.5"
                      >
                        <div className={`font-semibold uppercase ${col.accent}`}>{col.title}</div>
                        <div className="flex justify-between">
                          <span className="text-ink-muted">VUs / Reqs:</span>
                          <span className="tabular-nums">
                            {col.m ? `${col.m.vus} / ${col.m.total_requests ?? "-"}` : "-"}
                          </span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-ink-muted">RPS:</span>
                          <span className="tabular-nums">{col.m?.rps.toFixed(1) ?? "-"}</span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-ink-muted">p50 / p95 / p99:</span>
                          <span className="tabular-nums">
                            {col.m
                              ? `${col.m.p50_ms.toFixed(1)} / ${col.m.p95_ms.toFixed(1)} / ${col.m.p99_ms.toFixed(1)}ms`
                              : "-"}
                          </span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-ink-muted">Cache Hit Rate:</span>
                          <span className="text-cite tabular-nums">
                            {col.m?.cache_hit_rate !== undefined
                              ? `${(col.m.cache_hit_rate * 100).toFixed(1)}%`
                              : "-"}
                          </span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-ink-muted">Singleflight:</span>
                          <span className="tabular-nums">
                            {col.m?.singleflight_coalesced ?? 0}
                          </span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-ink-muted">Error Rate:</span>
                          <span
                            className={`tabular-nums ${(col.m?.error_rate ?? 0) === 0 ? "text-active" : "text-restricted"}`}
                          >
                            {col.m ? `${(col.m.error_rate * 100).toFixed(2)}%` : "-"}
                          </span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-ink-muted">RLS Leaks:</span>
                          <span
                            className={`tabular-nums ${(col.m?.rls_leak_count ?? 0) === 0 ? "text-active" : "text-restricted"}`}
                          >
                            {col.m?.rls_leak_count ?? 0}
                          </span>
                        </div>
                        {col.m?.benchmark_mode && (
                          <div className="pt-1.5 border-t border-subtle/60 text-[9.5px] text-ink-muted leading-snug">
                            {col.m.benchmark_mode}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </section>
          </div>

          {/* Live PostgreSQL Audit Log Table */}
          <section className="rounded-[6px] border border-subtle bg-surface overflow-hidden">
            <div className="border-b border-subtle px-3.5 py-2.5 flex items-center justify-between">
              <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-ink-primary">
                Live PostgreSQL audit_logs ({data?.audit_logs.length ?? 0} entries)
              </span>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse font-mono text-[11px]">
                <thead>
                  <tr className="border-b border-subtle bg-elevated text-[10px] uppercase text-ink-muted">
                    <th className="py-2 px-3">Timestamp</th>
                    <th className="py-2 px-3">Role</th>
                    <th className="py-2 px-3">Query</th>
                    <th className="py-2 px-3">As Of</th>
                    <th className="py-2 px-3">Cache Tier</th>
                    <th className="py-2 px-3 text-right">Cites</th>
                    <th className="py-2 px-3">Abstained</th>
                    <th className="py-2 px-3 text-right">Latency</th>
                  </tr>
                </thead>
                <tbody>
                  {(data?.audit_logs ?? []).length === 0 ? (
                    <tr>
                      <td colSpan={8} className="py-6 text-center text-ink-muted">
                        No query audit records found yet.
                      </td>
                    </tr>
                  ) : (
                    (data?.audit_logs ?? []).map((entry) => (
                      <tr
                        key={entry.id}
                        data-testid="audit-log-row"
                        className="border-b border-subtle/60 hover:bg-elevated/50"
                      >
                        <td className="py-2 px-3 text-ink-muted whitespace-nowrap tabular-nums">
                          {new Date(entry.created_at).toLocaleTimeString()}
                        </td>
                        <td className="py-2 px-3 uppercase font-semibold text-ink-primary">
                          {entry.user_role}
                        </td>
                        <td className="py-2 px-3 font-sans text-[12px] text-ink-primary max-w-[340px] truncate">
                          {entry.query_text}
                        </td>
                        <td className="py-2 px-3 text-ink-secondary tabular-nums">
                          {entry.as_of_date}
                        </td>
                        <td className="py-2 px-3">
                          <span
                            className={`rounded-[4px] border px-1.5 py-0.5 text-[10px] ${
                              entry.cache_tier === "EXACT_HIT"
                                ? "border-active/40 bg-active/15 text-active"
                                : entry.cache_tier === "SEMANTIC_HIT"
                                  ? "border-cite/40 bg-cite/15 text-cite"
                                  : "border-subtle bg-canvas text-ink-secondary"
                            }`}
                          >
                            {entry.cache_tier}
                          </span>
                        </td>
                        <td className="py-2 px-3 text-right tabular-nums">
                          {entry.chunks_retrieved}
                        </td>
                        <td className="py-2 px-3">
                          <span className={entry.abstained ? "text-restricted" : "text-active"}>
                            {entry.abstained ? "YES" : "NO"}
                          </span>
                        </td>
                        <td className="py-2 px-3 text-right text-ink-primary tabular-nums">
                          {entry.latency_ms.toFixed(1)}ms
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
