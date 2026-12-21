"use client";

import React, { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";

export function useAuthorizedFetch<T>(
  token: string | null,
  fetcher: (tok: string) => Promise<T>,
  errorFallback: string,
  extraDep?: string,
) {
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError(null);
    try {
      setData(await fetcher(token));
    } catch (err) {
      setError(err instanceof Error ? err.message : errorFallback);
    } finally {
      setLoading(false);
    }
  }, [token, fetcher, errorFallback]);

  useEffect(() => {
    void reload();
  }, [reload, extraDep]);

  return { data, loading, error, reload };
}

export function PageHeader({
  icon,
  title,
  subtitle,
  action,
}: {
  icon: React.ReactNode;
  title: string;
  subtitle: React.ReactNode;
  action?: React.ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-b border-subtle pb-3">
      <div>
        <h1 className="text-[16px] font-semibold text-ink-primary flex items-center gap-2">
          {icon}
          <span>{title}</span>
        </h1>
        <p className="text-[12.5px] text-ink-secondary mt-0.5">{subtitle}</p>
      </div>
      {action}
    </div>
  );
}

export function RefreshButton({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="inline-flex items-center gap-1.5 rounded-[4px] border border-subtle bg-elevated px-3 py-1.5 font-mono text-[11px] text-ink-primary hover:border-strong"
    >
      <RefreshCw className="w-3.5 h-3.5" />
      <span>Refresh</span>
    </button>
  );
}

export function FilterChipBar({
  options,
  selected,
  onSelect,
}: {
  options: string[];
  selected: string;
  onSelect: (value: string) => void;
}) {
  return (
    <div className="flex flex-wrap items-center gap-1">
      {options.map((opt) => (
        <button
          key={opt}
          type="button"
          onClick={() => onSelect(opt)}
          className={`rounded-[4px] border px-2.5 py-1 font-mono text-[10.5px] ${
            selected === opt
              ? "border-cite bg-cite/15 text-cite"
              : "border-subtle bg-surface text-ink-secondary hover:text-ink-primary"
          }`}
        >
          {opt}
        </button>
      ))}
    </div>
  );
}

export function ErrorAlert({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <div className="rounded-[6px] border border-restricted/50 bg-restricted/10 p-3 font-mono text-[12px] text-restricted">
      {message}
    </div>
  );
}
