"use client";

import React from "react";
import { AlertTriangle, ArrowRight } from "lucide-react";
import type { SupersessionDTO } from "@/lib/types";

interface SupersessionBannerProps {
  alert: SupersessionDTO;
  onInspectDiff: (alert: SupersessionDTO) => void;
}

export function SupersessionBanner({ alert, onInspectDiff }: SupersessionBannerProps) {
  if (!alert.detected) return null;

  return (
    <div
      data-testid="supersession-banner"
      className="my-2.5 rounded-[4px] border border-superseded/35 border-l-2 border-l-superseded bg-superseded/10 px-3 py-2 flex flex-wrap items-center justify-between gap-2"
    >
      <div className="flex items-start gap-2 min-w-0">
        <AlertTriangle className="w-4 h-4 text-superseded shrink-0 mt-0.5" />
        <div className="text-[12px] leading-snug">
          <span className="font-semibold text-superseded">Amended Policy Detected: </span>
          <span className="font-mono text-[11px] text-ink-primary">
            {alert.old_doc_code} {alert.old_version}
          </span>
          <span className="text-ink-secondary"> ({alert.old_effective_range})</span>
          {alert.new_doc_code && (
            <>
              <span className="text-ink-secondary"> was superseded by </span>
              <span className="font-mono text-[11px] text-ink-primary">
                {alert.new_doc_code} {alert.new_version}
              </span>
              <span className="text-ink-secondary"> ({alert.new_effective_range})</span>
            </>
          )}
          <span className="text-ink-secondary">.</span>
        </div>
      </div>

      {alert.old_doc_id && alert.new_doc_id && (
        <button
          type="button"
          data-testid="inspect-diff-btn"
          onClick={() => onInspectDiff(alert)}
          className="inline-flex items-center gap-1 rounded-[4px] border border-superseded/50 bg-superseded/15 px-2.5 py-1 font-mono text-[11px] font-medium text-superseded hover:bg-superseded/25 transition-colors shrink-0"
        >
          <span>Inspect Clause Diff</span>
          <ArrowRight className="w-3 h-3" />
        </button>
      )}
    </div>
  );
}
