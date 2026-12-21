"use client";

import React from "react";
import { Gauge, KeyRound, ShieldCheck } from "lucide-react";
import type { AuditLogEntry, K6ModeMetrics, K6Summary, RedisKeyMetadata, RoleCacheStats } from "@/lib/types";

export function AuditRedisCard({
  statsEntries,
  activeKeys,
}: {
  statsEntries: RoleCacheStats[];
  activeKeys: RedisKeyMetadata[];
}) {
  return (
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
            <div key={st.role} className="rounded-[4px] border border-subtle bg-canvas p-2.5 font-mono text-[11px]">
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
              {activeKeys.length === 0 ? (
                <tr>
                  <td colSpan={4} className="py-4 text-center text-ink-muted">
                    No active Redis cache keys yet.
                  </td>
                </tr>
              ) : (
                activeKeys.map((k) => (
                  <tr key={k.key} className="border-b border-subtle/50 last:border-b-0">
                    <td className="py-1.5 px-2.5 text-cite">{k.tier}</td>
                    <td className="py-1.5 px-2.5 uppercase text-ink-primary">{k.role}</td>
                    <td className="py-1.5 px-2.5 text-ink-secondary truncate max-w-[240px]">{k.key}</td>
                    <td className="py-1.5 px-2.5 text-right text-ink-muted tabular-nums">{k.ttl_seconds}s</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}

function K6Column({ title, metrics, accent }: { title: string; metrics?: K6ModeMetrics; accent: string }) {
  const errPct = metrics ? `${(metrics.error_rate * 100).toFixed(2)}%` : "-";
  const hitPct = metrics?.cache_hit_rate !== undefined ? `${(metrics.cache_hit_rate * 100).toFixed(1)}%` : "-";
  const latencies = metrics
    ? `${metrics.p50_ms.toFixed(1)} / ${metrics.p95_ms.toFixed(1)} / ${metrics.p99_ms.toFixed(1)}ms`
    : "-";
  const leakOk = (metrics?.rls_leak_count ?? 0) === 0;
  const errOk = (metrics?.error_rate ?? 0) === 0;

  return (
    <div className="rounded-[4px] border border-subtle bg-canvas p-3 space-y-1.5">
      <div className={`font-semibold uppercase ${accent}`}>{title}</div>
      <div className="flex justify-between">
        <span className="text-ink-muted">VUs / Reqs:</span>
        <span className="tabular-nums">{metrics ? `${metrics.vus} / ${metrics.total_requests ?? "-"}` : "-"}</span>
      </div>
      <div className="flex justify-between">
        <span className="text-ink-muted">RPS:</span>
        <span className="tabular-nums">{metrics?.rps.toFixed(1) ?? "-"}</span>
      </div>
      <div className="flex justify-between">
        <span className="text-ink-muted">p50 / p95 / p99:</span>
        <span className="tabular-nums">{latencies}</span>
      </div>
      <div className="flex justify-between">
        <span className="text-ink-muted">Cache Hit Rate:</span>
        <span className="text-cite tabular-nums">{hitPct}</span>
      </div>
      <div className="flex justify-between">
        <span className="text-ink-muted">Singleflight:</span>
        <span className="tabular-nums">{metrics?.singleflight_coalesced ?? 0}</span>
      </div>
      <div className="flex justify-between">
        <span className="text-ink-muted">Error Rate:</span>
        <span className={`tabular-nums ${errOk ? "text-active" : "text-restricted"}`}>{errPct}</span>
      </div>
      <div className="flex justify-between">
        <span className="text-ink-muted">RLS Leaks:</span>
        <span className={`tabular-nums ${leakOk ? "text-active" : "text-restricted"}`}>
          {metrics?.rls_leak_count ?? 0}
        </span>
      </div>
      {metrics?.benchmark_mode && (
        <div className="pt-1.5 border-t border-subtle/60 text-[9.5px] text-ink-muted leading-snug">
          {metrics.benchmark_mode}
        </div>
      )}
    </div>
  );
}

export function AuditK6Card({ k6 }: { k6: K6Summary | null | undefined }) {
  return (
    <section className="rounded-[6px] border border-subtle bg-surface overflow-hidden">
      <div className="border-b border-subtle px-3.5 py-2.5 flex items-center justify-between">
        <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-ink-primary flex items-center gap-1.5">
          <Gauge className="w-3.5 h-3.5 text-superseded" />
          <span>k6 Concurrent Load Benchmark (Cache OFF vs ON)</span>
        </span>
      </div>
      <div className="p-3.5">
        {!k6 ? (
          <div data-testid="k6-not-run" className="rounded-[4px] border border-subtle bg-canvas p-4 space-y-2 text-[12px]">
            <div className="font-mono text-[11px] font-semibold text-superseded">
              STATUS: NOT_RUN — Awaiting k6 Benchmark
            </div>
            <p className="text-ink-secondary">
              Run <code className="font-mono text-[11px] text-cite">loadtest/k6_rag_benchmark.js</code> to
              populate <code className="font-mono text-[11px]">loadtest/results/k6_summary.json</code>.
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-2 gap-3 font-mono text-[11px]">
            <K6Column title="Cache OFF" metrics={k6.cache_off} accent="text-superseded" />
            <K6Column title="Cache ON" metrics={k6.cache_on} accent="text-active" />
          </div>
        )}
      </div>
    </section>
  );
}

function tierBadgeClass(tier: string): string {
  if (tier === "EXACT_HIT") return "border-active/40 bg-active/15 text-active";
  if (tier === "SEMANTIC_HIT") return "border-cite/40 bg-cite/15 text-cite";
  return "border-subtle bg-canvas text-ink-secondary";
}

export function AuditLogsTable({ logs }: { logs: AuditLogEntry[] }) {
  return (
    <section className="rounded-[6px] border border-subtle bg-surface overflow-hidden">
      <div className="border-b border-subtle px-3.5 py-2.5 flex items-center justify-between">
        <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-ink-primary">
          Live PostgreSQL audit_logs ({logs.length} entries)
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
            {logs.length === 0 ? (
              <tr>
                <td colSpan={8} className="py-6 text-center text-ink-muted">
                  No query audit records found yet.
                </td>
              </tr>
            ) : (
              logs.map((entry) => (
                <tr key={entry.id} data-testid="audit-log-row" className="border-b border-subtle/60 hover:bg-elevated/50">
                  <td className="py-2 px-3 text-ink-muted whitespace-nowrap tabular-nums">
                    {new Date(entry.created_at).toLocaleTimeString()}
                  </td>
                  <td className="py-2 px-3 uppercase font-semibold text-ink-primary">{entry.user_role}</td>
                  <td className="py-2 px-3 font-sans text-[12px] text-ink-primary max-w-[340px] truncate">
                    {entry.query_text}
                  </td>
                  <td className="py-2 px-3 text-ink-secondary tabular-nums">{entry.as_of_date}</td>
                  <td className="py-2 px-3">
                    <span className={`rounded-[4px] border px-1.5 py-0.5 text-[10px] ${tierBadgeClass(entry.cache_tier)}`}>
                      {entry.cache_tier}
                    </span>
                  </td>
                  <td className="py-2 px-3 text-right tabular-nums">{entry.chunks_retrieved}</td>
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
  );
}
