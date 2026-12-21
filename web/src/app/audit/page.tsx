"use client";

import React, { useCallback } from "react";
import { Activity } from "lucide-react";
import { AuditK6Card, AuditLogsTable, AuditRedisCard } from "@/components/AuditSections";
import { useDocMind } from "@/components/DocMindProvider";
import { ErrorAlert, PageHeader, RefreshButton, useAuthorizedFetch } from "@/components/PageShell";
import { fetchAudit } from "@/lib/api";
import type { AuditResponse } from "@/lib/types";

export default function AuditPage() {
  const { token } = useDocMind();
  const fetcher = useCallback((tok: string) => fetchAudit(tok, 100), []);
  const { data, loading, error, reload } = useAuthorizedFetch<AuditResponse>(
    token,
    fetcher,
    "Failed to load audit telemetry",
  );
  const statsEntries = Object.values(data?.redis?.stats_by_role ?? {});

  return (
    <div className="max-w-[1400px] mx-auto px-4 py-5 space-y-4">
      <PageHeader
        icon={<Activity className="w-4 h-4 text-active" />}
        title="Security Audit, Redis ACL Isolation & k6 Load Telemetry"
        subtitle={
          <>
            Verifies partitioned Redis cache namespaces (zero cross-role bleed) and immutable
            PostgreSQL <code className="font-mono text-[11px]">audit_logs</code>.
          </>
        }
        action={<RefreshButton onClick={() => void reload()} />}
      />
      <ErrorAlert message={error} />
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
