"use client";

import React from "react";
import { CalendarClock, KeyRound, ShieldAlert } from "lucide-react";
import type { DecodedJWT } from "@/components/DocMindProvider";
import type { RoleName } from "@/lib/types";

const MILESTONE_TICKS = [
  { date: "2024-06-01", label: "Baseline 2024 Policies ($2k Stipend, 4h SLA)" },
  { date: "2025-08-01", label: "Jul 2025: SOC 2 72m SLA & FIDO2 Hardware Keys" },
  { date: "2025-12-15", label: "Dec 2025: EU AI Act & 45d Subprocessor Notice" },
  { date: "2026-04-01", label: "Mar 2026: Stipend Cut ($500) + Borealis/Helios" },
];

const ROLES: { id: RoleName; label: string; dotClass: string; activeClass: string }[] = [
  { id: "engineering", label: "Engineering", dotClass: "bg-[#38BDF8]", activeClass: "border-[#38BDF8]/60 bg-[#38BDF8]/10 text-[#F1F5F9]" },
  { id: "legal", label: "Legal", dotClass: "bg-[#F59E0B]", activeClass: "border-[#F59E0B]/60 bg-[#F59E0B]/10 text-[#F1F5F9]" },
  { id: "executive", label: "Executive", dotClass: "bg-[#EF4444]", activeClass: "border-[#EF4444]/60 bg-[#EF4444]/10 text-[#F1F5F9]" },
];

function JwtClaimsPopover({
  role,
  allowedTags,
  decodedJwt,
  onClose,
}: {
  role: RoleName;
  allowedTags: string[];
  decodedJwt: DecodedJWT | null;
  onClose: () => void;
}) {
  return (
    <div data-testid="jwt-popover" className="absolute right-0 top-[calc(100%+6px)] z-50 w-80 rounded-[6px] border border-strong bg-elevated p-3 shadow-xl">
      <div className="flex items-center justify-between border-b border-subtle pb-1.5 mb-2">
        <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-ink-primary">
          Verified HS256 JWT Claims
        </span>
        <button type="button" onClick={onClose} className="font-mono text-[10px] text-ink-muted hover:text-ink-primary">
          ESC
        </button>
      </div>
      <div className="space-y-1.5 font-mono text-[11px]">
        <div className="flex justify-between gap-2">
          <span className="text-ink-muted">role:</span>
          <span className="text-ink-primary font-semibold">{role}</span>
        </div>
        <div className="flex justify-between gap-2">
          <span className="text-ink-muted">tenant_id:</span>
          <span className="text-ink-primary">{decodedJwt?.tenant_id ?? "meridian"}</span>
        </div>
        <div className="flex justify-between gap-2">
          <span className="text-ink-muted">sub:</span>
          <span className="text-ink-secondary truncate">{decodedJwt?.sub ?? "-"}</span>
        </div>
        <div>
          <span className="text-ink-muted block mb-1">allowed_tags (Postgres RLS):</span>
          <div className="flex flex-wrap gap-1">
            {allowedTags.map((tag) => (
              <span key={tag} className="rounded-[4px] border border-subtle bg-surface px-1.5 py-0.5 text-[10px] text-cite">
                {tag}
              </span>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

export function RoleSwitcherControl({
  role,
  allowedTags,
  decodedJwt,
  authLoading,
  open,
  onToggle,
  onClose,
  onSelectRole,
}: {
  role: RoleName;
  allowedTags: string[];
  decodedJwt: DecodedJWT | null;
  authLoading: boolean;
  open: boolean;
  onToggle: () => void;
  onClose: () => void;
  onSelectRole: (role: RoleName) => void;
}) {
  return (
    <div className="relative flex items-center rounded-[4px] border border-subtle bg-canvas p-0.5">
      {ROLES.map((item) => {
        const active = role === item.id;
        return (
          <button
            key={item.id}
            type="button"
            disabled={authLoading}
            data-testid={`role-btn-${item.id}`}
            onClick={() => onSelectRole(item.id)}
            className={`flex items-center gap-1.5 rounded-[3px] border px-2 py-1 text-[11px] font-medium transition-colors ${
              active ? item.activeClass : "border-transparent text-ink-secondary hover:text-ink-primary"
            }`}
          >
            {item.id === "executive" ? (
              <ShieldAlert className="w-3 h-3 text-restricted" />
            ) : (
              <span className={`h-1.5 w-1.5 rounded-full ${item.dotClass}`} />
            )}
            <span>{item.label}</span>
          </button>
        );
      })}
      <button
        type="button"
        onClick={onToggle}
        data-testid="jwt-inspector-btn"
        title="Inspect verified HS256 JWT claims"
        className="ml-0.5 flex items-center gap-1 rounded-[3px] px-1.5 py-1 font-mono text-[10px] text-ink-muted hover:text-ink-primary hover:bg-elevated"
      >
        <KeyRound className="w-3 h-3" />
        <span className="hidden 2xl:inline">JWT</span>
      </button>
      {open && <JwtClaimsPopover role={role} allowedTags={allowedTags} decodedJwt={decodedJwt} onClose={onClose} />}
    </div>
  );
}

export function DateScrubberControl({
  asOfDate,
  open,
  onToggle,
  onClose,
  onChangeDate,
}: {
  asOfDate: string;
  open: boolean;
  onToggle: () => void;
  onClose: () => void;
  onChangeDate: (date: string) => void;
}) {
  return (
    <div className="relative flex items-center rounded-[4px] border border-subtle bg-canvas">
      <button
        type="button"
        onClick={onToggle}
        data-testid="timeline-scrubber-btn"
        title="Select compliance timeline milestone"
        className="flex items-center gap-1 px-2 py-1 text-[11px] font-mono text-ink-secondary hover:text-ink-primary border-r border-subtle"
      >
        <CalendarClock className="w-3.5 h-3.5 text-superseded" />
        <span className="hidden 2xl:inline">As of</span>
      </button>
      <input
        type="date"
        aria-label="As-of effective date"
        data-testid="as-of-date-input"
        value={asOfDate}
        onChange={(e) => {
          if (e.target.value) onChangeDate(e.target.value);
        }}
        className="bg-transparent px-2 py-1 font-mono text-[11px] text-ink-primary outline-none tabular-nums [color-scheme:dark]"
      />
      {open && (
        <div data-testid="timeline-popover" className="absolute right-0 top-[calc(100%+6px)] z-50 w-80 rounded-[6px] border border-strong bg-elevated p-3 shadow-xl">
          <div className="flex items-center justify-between border-b border-subtle pb-1.5 mb-2">
            <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-ink-primary">
              Policy Timeline Milestones
            </span>
            <button type="button" onClick={onClose} className="font-mono text-[10px] text-ink-muted hover:text-ink-primary">
              CLOSE
            </button>
          </div>
          <div className="space-y-1.5">
            {MILESTONE_TICKS.map((tick) => (
              <button
                key={tick.date}
                type="button"
                data-testid={`milestone-${tick.date}`}
                onClick={() => {
                  onChangeDate(tick.date);
                  onClose();
                }}
                className={`w-full text-left rounded-[4px] border px-2.5 py-1.5 transition-colors ${
                  asOfDate === tick.date ? "border-superseded/60 bg-superseded/10" : "border-subtle bg-surface hover:border-strong"
                }`}
              >
                <div className="font-mono text-[11px] font-semibold text-superseded tabular-nums">{tick.date}</div>
                <div className="text-[11px] text-ink-secondary">{tick.label}</div>
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
