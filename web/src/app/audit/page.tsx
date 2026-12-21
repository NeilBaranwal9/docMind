"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Activity, RefreshCw } from "lucide-react";
import { AuditK6Card, AuditLogsTable, AuditRedisCard } from "@/components/AuditSections";
import { useDocMind } from "@/components/DocMindProvider";
import { fetchAudit } from "@/lib/api";
import type { AuditResponse } from "@/lib/types";

export default function AuditPage() {
  const { token } = useDocMind();
  const [data, setData] = useState<AuditResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError(null);
    try {
      setData(await fetchAudit(token, 100));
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
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <AuditRedisCard statsEntries={statsEntries} activeKeys={data?.redis?.active_keys ?? []} />
            <AuditK6Card k6={data?.k6_summary} />
          </div>
          <AuditLogsTable logs={data?.audit_logs ?? []} />
        </div>
      )}
    </div>
  );
}
