"use client";

import React, { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Activity, Database, FlaskConical, RotateCw, Terminal, Zap } from "lucide-react";
import { DateScrubberControl, RoleSwitcherControl } from "@/components/CommandBarControls";
import { useDocMind } from "@/components/DocMindProvider";

const NAV_ITEMS = [
  { href: "/", label: "Workbench", icon: Terminal },
  { href: "/evals", label: "Eval Lab", icon: FlaskConical },
  { href: "/corpus", label: "Policy Vault", icon: Database },
  { href: "/audit", label: "Security & Cache", icon: Activity },
];

function BrandMark() {
  return (
    <Link href="/" className="flex items-center gap-2 shrink-0 group">
      <svg width="22" height="22" viewBox="0 0 24 24" fill="none" className="text-cite shrink-0" aria-hidden="true">
        <path d="M12 2L4 5.2V11.8C4 16.9 7.4 21.4 12 22.8C16.6 21.4 20 16.9 20 11.8V5.2L12 2Z" stroke="currentColor" strokeWidth="1.6" fill="rgba(56, 189, 248, 0.08)" />
        <path d="M8.5 9.5H15.5M8.5 13H13.5M8.5 16.5H11.5" stroke="#F1F5F9" strokeWidth="1.5" strokeLinecap="square" />
      </svg>
      <span className="font-mono text-[13px] font-semibold tracking-[0.14em] text-ink-primary">DOCMIND</span>
      <span className="hidden 2xl:inline-flex items-center rounded-[4px] border border-subtle bg-elevated px-1.5 py-0.5 font-mono text-[10px] text-ink-muted">
        v2.4 · MERIDIAN CORP
      </span>
    </Link>
  );
}

export function CommandBar() {
  const pathname = usePathname();
  const dm = useDocMind();
  const [openMenu, setOpenMenu] = useState<"jwt" | "timeline" | null>(null);

  return (
    <header className="sticky top-0 z-40 h-[52px] w-full border-b border-subtle bg-surface px-3 flex items-center justify-between gap-2 select-none">
      <div className="flex items-center gap-3 min-w-0">
        <BrandMark />
        <div className="h-5 w-[1px] bg-subtle shrink-0" />
        <nav className="flex items-center gap-1" aria-label="Primary sections">
          {NAV_ITEMS.map(({ href, label, icon: Icon }) => (
            <Link
              key={href}
              href={href}
              className={`flex items-center gap-1.5 rounded-[4px] px-2 py-1.5 text-[11.5px] font-medium transition-colors whitespace-nowrap ${
                pathname === href
                  ? "bg-elevated text-ink-primary border border-strong"
                  : "text-ink-secondary hover:text-ink-primary hover:bg-elevated/60 border border-transparent"
              }`}
            >
              <Icon className="w-3.5 h-3.5 shrink-0" />
              <span>{label}</span>
            </Link>
          ))}
        </nav>
      </div>

      <div className="flex items-center gap-2 shrink-0">
        {pathname === "/" && dm.contextDirty && (
          <button
            type="button"
            onClick={dm.triggerRerunLastQuery}
            data-testid="rerun-context-btn"
            className="hidden lg:inline-flex items-center gap-1.5 rounded-[4px] border border-cite/50 bg-cite/10 px-2 py-1 font-mono text-[11px] text-cite hover:bg-cite/20 transition-colors"
            title="Re-run the last query with the new role/effective date"
          >
            <RotateCw className="w-3 h-3" />
            <span>Re-run</span>
          </button>
        )}
        <RoleSwitcherControl
          role={dm.role}
          allowedTags={dm.allowedTags}
          decodedJwt={dm.decodedJwt}
          authLoading={dm.authLoading}
          open={openMenu === "jwt"}
          onToggle={() => setOpenMenu((m) => (m === "jwt" ? null : "jwt"))}
          onClose={() => setOpenMenu(null)}
          onSelectRole={(r) => void dm.selectRole(r)}
        />
        <DateScrubberControl
          asOfDate={dm.asOfDate}
          open={openMenu === "timeline"}
          onToggle={() => setOpenMenu((m) => (m === "timeline" ? null : "timeline"))}
          onClose={() => setOpenMenu(null)}
          onChangeDate={dm.setAsOfDate}
        />
        <button
          type="button"
          data-testid="cache-toggle-btn"
          onClick={() => dm.setBypassCache(!dm.bypassCache)}
          title="Toggle Redis exact + semantic cache"
          className={`flex items-center gap-1 rounded-[4px] border px-2 py-1 font-mono text-[11px] transition-colors ${
            dm.bypassCache ? "border-superseded/50 bg-superseded/10 text-superseded" : "border-active/40 bg-active/10 text-active"
          }`}
        >
          <Zap className="w-3 h-3" />
          <span>{dm.bypassCache ? "Bypass" : "Cache: ON"}</span>
        </button>
      </div>
    </header>
  );
}
