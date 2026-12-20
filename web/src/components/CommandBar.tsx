"use client";

import React, { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  CalendarClock,
  Database,
  FlaskConical,
  KeyRound,
  RotateCw,
  ShieldAlert,
  Terminal,
  Zap,
} from "lucide-react";
import { useDocMind } from "@/components/DocMindProvider";
import type { RoleName } from "@/lib/types";

const NAV_ITEMS = [
  { href: "/", label: "Workbench", icon: Terminal },
  { href: "/evals", label: "Eval Lab", icon: FlaskConical },
  { href: "/corpus", label: "Policy Vault", icon: Database },
  { href: "/audit", label: "Security & Cache", icon: Activity },
];

const MILESTONE_TICKS = [
  { date: "2024-06-01", label: "Baseline 2024 Policies ($2k Stipend, 4h SLA)" },
  { date: "2025-08-01", label: "Jul 2025: SOC 2 72m SLA & FIDO2 Hardware Keys" },
  { date: "2025-12-15", label: "Dec 2025: EU AI Act & 45d Subprocessor Notice" },
  { date: "2026-04-01", label: "Mar 2026: Stipend Cut ($500) + Borealis/Helios" },
];

const ROLES: { id: RoleName; label: string; dotClass: string; activeClass: string }[] = [
  {
    id: "engineering",
    label: "Engineering",
    dotClass: "bg-[#38BDF8]",
    activeClass: "border-[#38BDF8]/60 bg-[#38BDF8]/10 text-[#F1F5F9]",
  },
  {
    id: "legal",
    label: "Legal",
    dotClass: "bg-[#F59E0B]",
    activeClass: "border-[#F59E0B]/60 bg-[#F59E0B]/10 text-[#F1F5F9]",
  },
  {
    id: "executive",
    label: "Executive",
    dotClass: "bg-[#EF4444]",
    activeClass: "border-[#EF4444]/60 bg-[#EF4444]/10 text-[#F1F5F9]",
  },
];

export function CommandBar() {
  const pathname = usePathname();
  const {
    role,
    allowedTags,
    decodedJwt,
    asOfDate,
    bypassCache,
    authLoading,
    contextDirty,
    setAsOfDate,
    setBypassCache,
    selectRole,
    triggerRerunLastQuery,
  } = useDocMind();

  const [showJwtPopover, setShowJwtPopover] = useState(false);
  const [showTimelinePopover, setShowTimelinePopover] = useState(false);

  return (
    <header className="sticky top-0 z-40 h-[52px] w-full border-b border-subtle bg-surface px-3 flex items-center justify-between gap-2 select-none">
      {/* Left: Geometric Brand + Route Tabs */}
      <div className="flex items-center gap-3 min-w-0">
        <Link href="/" className="flex items-center gap-2 shrink-0 group">
          <svg
            width="22"
            height="22"
            viewBox="0 0 24 24"
            fill="none"
            className="text-cite shrink-0"
            aria-hidden="true"
          >
            <path
              d="M12 2L4 5.2V11.8C4 16.9 7.4 21.4 12 22.8C16.6 21.4 20 16.9 20 11.8V5.2L12 2Z"
              stroke="currentColor"
              strokeWidth="1.6"
              fill="rgba(56, 189, 248, 0.08)"
            />
            <path
              d="M8.5 9.5H15.5M8.5 13H13.5M8.5 16.5H11.5"
              stroke="#F1F5F9"
              strokeWidth="1.5"
              strokeLinecap="square"
            />
          </svg>
          <span className="font-mono text-[13px] font-semibold tracking-[0.14em] text-ink-primary">
            DOCMIND
          </span>
          <span className="hidden 2xl:inline-flex items-center rounded-[4px] border border-subtle bg-elevated px-1.5 py-0.5 font-mono text-[10px] text-ink-muted">
            v2.4 · MERIDIAN CORP
          </span>
        </Link>

        <div className="h-5 w-[1px] bg-subtle shrink-0" />

        <nav className="flex items-center gap-1" aria-label="Primary sections">
          {NAV_ITEMS.map((item) => {
            const active = pathname === item.href;
            const Icon = item.icon;
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`flex items-center gap-1.5 rounded-[4px] px-2 py-1.5 text-[11.5px] font-medium transition-colors whitespace-nowrap ${
                  active
                    ? "bg-elevated text-ink-primary border border-strong"
                    : "text-ink-secondary hover:text-ink-primary hover:bg-elevated/60 border border-transparent"
                }`}
              >
                <Icon className="w-3.5 h-3.5 shrink-0" />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>
      </div>

      {/* Right: Role Switcher + As-of Date Scrubber + Cache Toggle */}
      <div className="flex items-center gap-2 shrink-0">
        {pathname === "/" && contextDirty && (
          <button
            type="button"
            onClick={triggerRerunLastQuery}
            data-testid="rerun-context-btn"
            className="hidden lg:inline-flex items-center gap-1.5 rounded-[4px] border border-cite/50 bg-cite/10 px-2 py-1 font-mono text-[11px] text-cite hover:bg-cite/20 transition-colors"
            title="Re-run the last query with the new role/effective date"
          >
            <RotateCw className="w-3 h-3" />
            <span>Re-run</span>
          </button>
        )}

        {/* Role Segmented Control */}
        <div className="relative flex items-center rounded-[4px] border border-subtle bg-canvas p-0.5">
          {ROLES.map((item) => {
            const active = role === item.id;
            return (
              <button
                key={item.id}
                type="button"
                disabled={authLoading}
                data-testid={`role-btn-${item.id}`}
                onClick={() => void selectRole(item.id)}
                className={`flex items-center gap-1.5 rounded-[3px] border px-2 py-1 text-[11px] font-medium transition-colors ${
                  active
                    ? item.activeClass
                    : "border-transparent text-ink-secondary hover:text-ink-primary"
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
            onClick={() => {
              setShowJwtPopover((prev) => !prev);
              setShowTimelinePopover(false);
            }}
            data-testid="jwt-inspector-btn"
            title="Inspect verified HS256 JWT claims"
            className="ml-0.5 flex items-center gap-1 rounded-[3px] px-1.5 py-1 font-mono text-[10px] text-ink-muted hover:text-ink-primary hover:bg-elevated"
          >
            <KeyRound className="w-3 h-3" />
            <span className="hidden 2xl:inline">JWT</span>
          </button>

          {showJwtPopover && (
            <div
              data-testid="jwt-popover"
              className="absolute right-0 top-[calc(100%+6px)] z-50 w-80 rounded-[6px] border border-strong bg-elevated p-3 shadow-xl"
            >
              <div className="flex items-center justify-between border-b border-subtle pb-1.5 mb-2">
                <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-ink-primary">
                  Verified HS256 JWT Claims
                </span>
                <button
                  type="button"
                  onClick={() => setShowJwtPopover(false)}
                  className="font-mono text-[10px] text-ink-muted hover:text-ink-primary"
                >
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
                      <span
                        key={tag}
                        className="rounded-[4px] border border-subtle bg-surface px-1.5 py-0.5 text-[10px] text-cite"
                      >
                        {tag}
                      </span>
                    ))}
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>

        {/* As-of Date Selector + Milestone Scrubber */}
        <div className="relative flex items-center rounded-[4px] border border-subtle bg-canvas">
          <button
            type="button"
            onClick={() => {
              setShowTimelinePopover((prev) => !prev);
              setShowJwtPopover(false);
            }}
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
              if (e.target.value) setAsOfDate(e.target.value);
            }}
            className="bg-transparent px-2 py-1 font-mono text-[11px] text-ink-primary outline-none tabular-nums [color-scheme:dark]"
          />

          {showTimelinePopover && (
            <div
              data-testid="timeline-popover"
              className="absolute right-0 top-[calc(100%+6px)] z-50 w-80 rounded-[6px] border border-strong bg-elevated p-3 shadow-xl"
            >
              <div className="flex items-center justify-between border-b border-subtle pb-1.5 mb-2">
                <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-ink-primary">
                  Policy Timeline Milestones
                </span>
                <button
                  type="button"
                  onClick={() => setShowTimelinePopover(false)}
                  className="font-mono text-[10px] text-ink-muted hover:text-ink-primary"
                >
                  CLOSE
                </button>
              </div>
              <div className="space-y-1.5">
                {MILESTONE_TICKS.map((tick) => {
                  const selected = asOfDate === tick.date;
                  return (
                    <button
                      key={tick.date}
                      type="button"
                      data-testid={`milestone-${tick.date}`}
                      onClick={() => {
                        setAsOfDate(tick.date);
                        setShowTimelinePopover(false);
                      }}
                      className={`w-full text-left rounded-[4px] border px-2.5 py-1.5 transition-colors ${
                        selected
                          ? "border-superseded/60 bg-superseded/10"
                          : "border-subtle bg-surface hover:border-strong"
                      }`}
                    >
                      <div className="font-mono text-[11px] font-semibold text-superseded tabular-nums">
                        {tick.date}
                      </div>
                      <div className="text-[11px] text-ink-secondary">{tick.label}</div>
                    </button>
                  );
                })}
              </div>
            </div>
          )}
        </div>

        {/* Cache Toggle */}
        <button
          type="button"
          data-testid="cache-toggle-btn"
          onClick={() => setBypassCache(!bypassCache)}
          title="Toggle Redis exact + semantic cache"
          className={`flex items-center gap-1 rounded-[4px] border px-2 py-1 font-mono text-[11px] transition-colors ${
            bypassCache
              ? "border-superseded/50 bg-superseded/10 text-superseded"
              : "border-active/40 bg-active/10 text-active"
          }`}
        >
          <Zap className="w-3 h-3" />
          <span>{bypassCache ? "Bypass" : "Cache: ON"}</span>
        </button>
      </div>
    </header>
  );
}
